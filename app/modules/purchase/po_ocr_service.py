"""Phase MMI-I — PO OCR orchestrator.

Takes a PO file (image / PDF page), runs it through the Gemini
vision extractor, then resolves the extracted codes
(supplier, variants, UoMs) against the tenant's masters.
Returns a **proposed PO** body the operator reviews + edits in
the UI before saving as DRAFT.

The orchestrator never creates rows on its own — that's an
explicit second step (``create_po_from_proposed``) the operator
fires after review.
"""

from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base import models as BM
from app.genai import extract as genai_extract
from app.modules.master import models as MM
from app.modules.purchase import models as PM


class PoOcrError(ValueError):
    """OCR or downstream resolution problem."""


def _lookup_supplier(
    db: Session, *, tenant_id: UUID, code: str | None, name: str | None,
) -> tuple[UUID | None, str | None]:
    """Exact-code match first; fuzzy on name as a fallback. Returns
    ``(supplier_id, supplier_code)`` — supplier_id is None when no
    match was found so the operator can pick one in the review UI."""
    from app.modules.base.models import Supplier  # late import — circular

    if code:
        row = db.execute(
            select(Supplier).where(
                Supplier.tenant_id == tenant_id,
                Supplier.code == code,
            )
        ).scalar_one_or_none()
        if row is not None:
            return row.id, row.code

    if name:
        # ILIKE matches partial / case-insensitive — operator
        # finalises in the review UI.
        row = db.execute(
            select(Supplier).where(
                Supplier.tenant_id == tenant_id,
                Supplier.name.ilike(f"%{name}%"),
            ).limit(1)
        ).scalar_one_or_none()
        if row is not None:
            return row.id, row.code

    return None, None


def _lookup_variant(
    db: Session, *, tenant_id: UUID, code: str | None,
    supplier_id: UUID | None, supplier_part_number: str | None,
) -> tuple[UUID | None, str | None]:
    """Resolve a line's variant:
      1. Exact ``ProductVariant.code`` if printed.
      2. Else: ``MaterialSupplier.supplier_part_number`` lookup
         scoped to the resolved supplier (uses the MI-1 M:N table).

    Returns ``(variant_id, variant_code)`` or ``(None, None)``.
    """
    if code:
        v = db.execute(
            select(MM.ProductVariant).where(
                MM.ProductVariant.tenant_id == tenant_id,
                MM.ProductVariant.code == code,
            )
        ).scalar_one_or_none()
        if v is not None:
            return v.id, v.code

    if supplier_id and supplier_part_number:
        ms = db.execute(
            select(MM.MaterialSupplier).where(
                MM.MaterialSupplier.tenant_id == tenant_id,
                MM.MaterialSupplier.supplier_id == supplier_id,
                MM.MaterialSupplier.supplier_part_number == supplier_part_number,
            )
        ).scalar_one_or_none()
        if ms is not None:
            v = db.get(MM.ProductVariant, ms.product_variant_id)
            if v is not None:
                return v.id, v.code

    return None, None


def _lookup_uom(db: Session, *, tenant_id: UUID, code: str | None) -> UUID | None:
    if not code:
        return None
    u = db.execute(
        select(BM.Uom).where(
            BM.Uom.tenant_id == tenant_id,
            BM.Uom.code == code.upper(),
        )
    ).scalar_one_or_none()
    return u.id if u else None


def extract_and_resolve(
    db: Session,
    *,
    tenant_id: UUID,
    image_bytes: bytes,
    mime_type: str,
) -> dict:
    """Run the vision extractor then resolve codes. Returns the
    proposed-PO dict structure the UI reviews + the raw extracted
    payload for audit."""
    parsed = genai_extract.parse_po_image(image_bytes, mime_type)
    if parsed is None:
        raise PoOcrError(
            "PO OCR is unavailable — Gemini API key missing or "
            "google-genai not installed."
        )

    supplier_id, supplier_code = _lookup_supplier(
        db, tenant_id=tenant_id,
        code=parsed.supplier_code, name=parsed.supplier_name,
    )

    resolved_lines: list[dict] = []
    needs: list[str] = []
    if supplier_id is None:
        needs.append("supplier")

    for idx, ln in enumerate(parsed.lines, start=1):
        variant_id, variant_code = _lookup_variant(
            db, tenant_id=tenant_id, code=ln.variant_code,
            supplier_id=supplier_id,
            supplier_part_number=ln.supplier_part_number,
        )
        uom_id = _lookup_uom(db, tenant_id=tenant_id, code=ln.uom_code)

        if variant_id is None:
            needs.append(f"line {idx} variant")
        if uom_id is None:
            needs.append(f"line {idx} UoM")

        resolved_lines.append({
            "sequence": ln.sequence or idx,
            "product_variant_id": str(variant_id) if variant_id else None,
            "variant_code": variant_code or ln.variant_code,
            "supplier_part_number": ln.supplier_part_number,
            "description": ln.description,
            "qty_ordered": str(ln.qty) if ln.qty is not None else None,
            "uom_id": str(uom_id) if uom_id else None,
            "uom_code": ln.uom_code,
            "unit_price": str(ln.unit_price) if ln.unit_price is not None else None,
            "line_total": str(ln.line_total) if ln.line_total is not None else None,
        })

    return {
        "proposed": {
            "number": parsed.number or f"PO-OCR-{uuid4().hex[:8].upper()}",
            "supplier_id": str(supplier_id) if supplier_id else None,
            "supplier_code": supplier_code,
            "supplier_name": parsed.supplier_name,
            "currency": parsed.currency or "INR",
            "order_date": parsed.order_date,
            "expected_delivery": parsed.expected_delivery,
            "notes": parsed.notes,
            "extracted_total": (
                str(parsed.extracted_total) if parsed.extracted_total is not None else None
            ),
            "lines": resolved_lines,
        },
        "needs": needs,
        "confidence": 0.0 if needs else 0.85,
        "raw": asdict(parsed) if parsed else None,
    }


def create_po_from_proposed(
    db: Session,
    payload: dict,
    *,
    tenant_id: UUID,
) -> PM.PurchaseOrder:
    """Persist the operator-edited proposed body as a DRAFT
    ``PurchaseOrder`` + ``PoLine`` rows. Validates that every line
    has the required FKs resolved (operator must pick values for
    anything OCR couldn't auto-resolve)."""
    if not payload.get("supplier_id"):
        raise PoOcrError("supplier_id is required to create the PO")

    lines = payload.get("lines") or []
    if not lines:
        raise PoOcrError("at least one line is required")

    for idx, ln in enumerate(lines, start=1):
        if not ln.get("product_variant_id"):
            raise PoOcrError(f"line {idx}: product_variant_id is required")
        if not ln.get("uom_id"):
            raise PoOcrError(f"line {idx}: uom_id is required")
        if ln.get("qty_ordered") in (None, "", "0", "0.0"):
            raise PoOcrError(f"line {idx}: qty_ordered must be > 0")

    po = PM.PurchaseOrder(
        tenant_id=tenant_id,
        number=payload["number"],
        supplier_id=UUID(payload["supplier_id"]),
        currency=payload.get("currency") or "INR",
        status="DRAFT",
        expected_delivery=payload.get("expected_delivery"),
        notes=payload.get("notes"),
    )
    db.add(po)
    db.flush()

    total = Decimal("0")
    for idx, ln in enumerate(lines, start=1):
        qty = Decimal(str(ln["qty_ordered"]))
        unit_price = Decimal(str(ln.get("unit_price") or "0"))
        line_total = (
            Decimal(str(ln["line_total"]))
            if ln.get("line_total") not in (None, "")
            else qty * unit_price
        )
        db.add(PM.PoLine(
            tenant_id=tenant_id,
            purchase_order_id=po.id,
            sequence=ln.get("sequence") or idx,
            product_variant_id=UUID(ln["product_variant_id"]),
            qty_ordered=qty,
            uom_id=UUID(ln["uom_id"]),
            unit_price=unit_price,
            line_total=line_total,
        ))
        total += line_total

    po.total_amount = total
    db.commit()
    db.refresh(po)
    return po
