"""Phase MMI-GRN-OCR — GRN document upload + Gemini-Vision extraction.

Mirrors the MMI-I PO-OCR pipeline but for the *receiving* side:

  1. Store / inventory personnel upload a supplier-printed document
     (invoice, packing list, delivery challan).
  2. Bytes are persisted via ``app.object_storage`` (MinIO when
     configured, else local-fs); a ``purchase.grn_document`` row is
     stamped with the URL + metadata.
  3. ``extract_and_resolve`` runs Gemini Vision against the file,
     resolves codes (supplier, variant, UoM) against the tenant's
     masters, and returns a **proposed-GRN body** the operator
     reviews + edits in the UI.
  4. ``create_grn_from_proposed`` persists the (possibly edited)
     body as a DRAFT GRN + grn_line rows. Required-field validation
     blocks save when any line lacks ``product_variant_id`` /
     ``uom_id`` / qty (per the user's spec — no auto-create of
     master rows, no save-with-null variants).

The orchestrator never creates rows on its own — that's an
explicit two-step flow the operator drives.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import object_storage
from app.genai import extract as genai_extract
from app.modules.base import models as BM
from app.modules.master import models as MM
from app.modules.purchase import models as PM


class GrnOcrError(ValueError):
    """OCR or downstream resolution problem. Mapped to 422 / 503
    by the router depending on cause."""


# ---------------------------------------------------------------------------
# Code resolution — shared shape with po_ocr_service, kept separate so
# the two flows can evolve independently (e.g. GRN-side might add a
# packing-list-only line shape that doesn't carry a price).
# ---------------------------------------------------------------------------


def _lookup_supplier(
    db: Session, *, tenant_id: UUID, code: str | None, name: str | None,
) -> tuple[UUID | None, str | None]:
    from app.modules.base.models import Supplier  # late: avoid circular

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
    db: Session, *, tenant_id: UUID,
    code: str | None,
    description: str | None,
    supplier_id: UUID | None,
    supplier_part_number: str | None,
) -> tuple[UUID | None, str | None]:
    """1) exact ``variant_code``; 2) ``MaterialSupplier`` lookup
    against the resolved supplier; 3) fuzzy name match on the
    Item master (``product.name`` or ``product_variant.name``).
    Returns ``(variant_id, variant_code)`` or ``(None, None)``."""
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

    if description:
        # Fuzzy ILIKE — pick the first hit, operator finalises in UI.
        v = db.execute(
            select(MM.ProductVariant).where(
                MM.ProductVariant.tenant_id == tenant_id,
                MM.ProductVariant.name.ilike(f"%{description.strip()[:80]}%"),
            ).limit(1)
        ).scalar_one_or_none()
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


# ---------------------------------------------------------------------------
# Upload — persists bytes via object_storage + stamps a grn_document row.
# ---------------------------------------------------------------------------


_ALLOWED_MIMES = (
    "image/png", "image/jpeg", "image/webp", "image/heic",
    "application/pdf",
)


def upload_document(
    db: Session,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    grn_id: UUID | None,
    gate_entry_id: UUID | None,
    kind: str,
    file_name: str,
    mime_type: str,
    data: bytes,
) -> PM.GrnDocument:
    """Persist an uploaded file and stamp a ``GrnDocument`` row.
    Either ``grn_id`` or ``gate_entry_id`` may be supplied; the
    document floats until it's later attached on GRN creation."""
    if mime_type not in _ALLOWED_MIMES:
        raise GrnOcrError(
            f"unsupported media type {mime_type!r} — use PDF / PNG / JPEG / WEBP / HEIC"
        )
    if not data:
        raise GrnOcrError("empty upload")
    if kind not in PM.GRN_DOCUMENT_KINDS:
        raise GrnOcrError(f"unknown document kind {kind!r}")

    scope = "grn" if grn_id else "gate-entry"
    scope_id = grn_id or gate_entry_id or uuid4()  # standalone bucketing if neither
    stored = object_storage.put(
        tenant_id=tenant_id, scope=scope, scope_id=scope_id,
        kind=kind, file_name=file_name, data=data, mime_type=mime_type,
    )

    doc = PM.GrnDocument(
        tenant_id=tenant_id,
        grn_id=grn_id, gate_entry_id=gate_entry_id,
        kind=kind, file_name=file_name, mime_type=mime_type,
        size_bytes=stored.size_bytes,
        bucket=stored.bucket, object_key=stored.object_key, url=stored.url,
        uploaded_by_user_id=user_id,
        ocr_status="NOT_REQUESTED",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


# ---------------------------------------------------------------------------
# Extract + resolve — Gemini vision pass + code resolution.
# ---------------------------------------------------------------------------


def extract_and_resolve(
    db: Session,
    *,
    tenant_id: UUID,
    image_bytes: bytes,
    mime_type: str,
    document_id: UUID | None = None,
    hint_supplier_id: UUID | None = None,
) -> dict:
    """Run Gemini vision against the uploaded document, then
    resolve supplier / variant / UoM codes against the tenant's
    masters. Returns a proposed-GRN dict the UI reviews.

    ``hint_supplier_id`` (when supplied) skips the supplier lookup
    — useful when the GRN is already linked to a gate entry whose
    supplier is known."""
    parsed = genai_extract.parse_grn_image(image_bytes, mime_type)
    if parsed is None:
        if document_id is not None:
            doc = db.get(PM.GrnDocument, document_id)
            if doc is not None and doc.tenant_id == tenant_id:
                doc.ocr_status = "FAILED"
                db.commit()
        raise GrnOcrError(
            "GRN OCR is unavailable — Gemini API key missing or "
            "google-genai not installed."
        )

    if hint_supplier_id is not None:
        from app.modules.base.models import Supplier
        s = db.get(Supplier, hint_supplier_id)
        supplier_id = s.id if s and s.tenant_id == tenant_id else None
        supplier_code = s.code if s and s.tenant_id == tenant_id else None
    else:
        supplier_id, supplier_code = _lookup_supplier(
            db, tenant_id=tenant_id,
            code=parsed.supplier_code, name=parsed.supplier_name,
        )

    needs: list[str] = []
    if supplier_id is None:
        needs.append("supplier")

    resolved_lines: list[dict] = []
    for idx, ln in enumerate(parsed.lines, start=1):
        variant_id, variant_code = _lookup_variant(
            db, tenant_id=tenant_id,
            code=ln.variant_code, description=ln.description,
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
            "qty": str(ln.qty) if ln.qty is not None else None,
            "uom_id": str(uom_id) if uom_id else None,
            "uom_code": ln.uom_code,
            "unit_price": str(ln.unit_price) if ln.unit_price is not None else None,
            "line_total": str(ln.line_total) if ln.line_total is not None else None,
        })

    confidence = 0.0 if needs else 0.85

    # Stamp the source-doc row with OCR outcome for audit.
    if document_id is not None:
        doc = db.get(PM.GrnDocument, document_id)
        if doc is not None and doc.tenant_id == tenant_id:
            doc.ocr_status = "DONE"
            doc.ocr_confidence = Decimal(str(confidence))
            doc.ocr_raw = asdict(parsed) if parsed else None
            db.commit()

    return {
        "proposed": {
            "number": f"GRN-OCR-{uuid4().hex[:8].upper()}",
            "supplier_id": str(supplier_id) if supplier_id else None,
            "supplier_code": supplier_code,
            "supplier_name": parsed.supplier_name,
            "dc_invoice_no": parsed.dc_invoice_no,
            "invoice_date": parsed.invoice_date,
            "received_at_location_id": None,
            "notes": parsed.notes,
            "extracted_total": (
                str(parsed.extracted_total) if parsed.extracted_total is not None else None
            ),
            "lines": resolved_lines,
        },
        "needs": needs,
        "confidence": confidence,
        "raw": asdict(parsed) if parsed else None,
        "document_id": str(document_id) if document_id else None,
    }


# ---------------------------------------------------------------------------
# Persist the operator-reviewed proposed body as a DRAFT GRN.
# ---------------------------------------------------------------------------


def create_grn_from_proposed(
    db: Session,
    *,
    tenant_id: UUID,
    proposed: dict,
    gate_entry_id: UUID | None = None,
    source_document_id: UUID | None = None,
) -> PM.Grn:
    """Persist the (possibly edited) proposed body. Blocks save
    when supplier / receiving-location / per-line variant / UoM /
    qty are missing — the OCR review UI is expected to surface
    these as ``needs`` before the operator submits."""
    if not proposed.get("supplier_id"):
        raise GrnOcrError("supplier_id is required to create the GRN")
    if not proposed.get("received_at_location_id"):
        raise GrnOcrError("received_at_location_id is required to create the GRN")

    lines = proposed.get("lines") or []
    if not lines:
        raise GrnOcrError("at least one line is required")
    for idx, ln in enumerate(lines, start=1):
        if not ln.get("product_variant_id"):
            raise GrnOcrError(f"line {idx}: product_variant_id is required")
        if not ln.get("uom_id"):
            raise GrnOcrError(f"line {idx}: uom_id is required")
        if ln.get("qty") in (None, "", "0", "0.0"):
            raise GrnOcrError(f"line {idx}: qty must be > 0")

    grn = PM.Grn(
        tenant_id=tenant_id,
        number=proposed["number"],
        supplier_id=UUID(proposed["supplier_id"]),
        received_at_location_id=UUID(proposed["received_at_location_id"]),
        gate_entry_id=gate_entry_id,
        ocr_source_doc_id=source_document_id,
        dc_invoice_no=proposed.get("dc_invoice_no"),
        invoice_date=_parse_date(proposed.get("invoice_date")),
        notes=proposed.get("notes"),
        status="DRAFT",
    )
    db.add(grn)
    db.flush()

    for idx, ln in enumerate(lines, start=1):
        unit_price_str = ln.get("unit_price")
        # Build a notes-style description carrying the OCR breadcrumbs
        # so an auditor can trace back to what Gemini saw.
        desc = ln.get("description")
        if ln.get("supplier_part_number"):
            tag = f"[{ln['supplier_part_number']}]"
            desc = f"{tag} {desc}" if desc else tag
        db.add(PM.GrnLine(
            tenant_id=tenant_id,
            grn_id=grn.id,
            sequence=ln.get("sequence") or idx,
            product_variant_id=UUID(ln["product_variant_id"]),
            qty_primary=Decimal(str(ln["qty"])),
            primary_uom_id=UUID(ln["uom_id"]),
            description=desc[:200] if desc else None,
            # unit_price isn't stored on the line — it carries forward
            # at QA-approve time via ``payload['unit_cost']`` to open
            # the FIFO valuation layer. We persist it on the OCR raw
            # blob so the review UI / auditor can see it.
        ))
        _ = unit_price_str  # noqa: F841 (kept for the docstring above)

    # If the GRN was created against a gate entry, advance the gate
    # to GRN_CREATED in the same call.
    if gate_entry_id is not None:
        from app.modules.purchase import grn_workflow_service
        grn_workflow_service.attach_grn_to_gate(
            db, tenant_id=tenant_id, grn=grn, gate_entry_id=gate_entry_id,
        )

    # Backfill the source document with grn_id so it's listable
    # under the GRN's attachments tab.
    if source_document_id is not None:
        doc = db.get(PM.GrnDocument, source_document_id)
        if doc is not None and doc.tenant_id == tenant_id and doc.grn_id is None:
            doc.grn_id = grn.id

    db.commit()
    db.refresh(grn)
    return grn


def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except (ValueError, TypeError):
        return None
