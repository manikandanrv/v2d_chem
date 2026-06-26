"""Phase MMI-INVOICE — scan a supplier invoice → receive stock → AP.

End-to-end floor flow built on top of the existing GRN-OCR extractor:

  1. The mobile app uploads the invoice image to ``/purchasing/grn/
     ocr-scan`` (existing) which runs Gemini Vision and returns a
     *proposed* body (supplier + lines, with masters resolved where a
     match was found).
  2. The operator confirms the receiving store, then this service
     **commits** the proposed body:
       · the supplier is matched to an existing ``partner.supplier``,
         or created from the scanned name/phone (``auto_create``);
       · each line's item is matched to the item master, or created;
       · the quantity is RECEIPTed into the chosen store via
         ``inventory.service.post_movement`` (so composite/pack UoMs
         convert to base and the tenant-level balance is adjusted);
       · a ``finance.VendorInvoice`` (+ lines) is created so the bill
         lands in Accounts Payable.

Unlike the strict ``create_grn_from_proposed`` (which refuses to save
with unresolved masters), this path is built for the shop floor: with
``auto_create`` it always completes and reports exactly what it created.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base import models as BM
from app.modules.finance import service as finance_service
from app.modules.inventory import models as IM
from app.modules.inventory import service as inv_service
from app.modules.master import models as MM
from app.modules.purchase import grn_ocr_service as ocr


class InvoiceReceiptError(ValueError):
    """Bad input the operator can fix (e.g. unknown store)."""


def _slug_code(prefix: str, name: str) -> str:
    base = "".join(c for c in (name or "").upper() if c.isalnum())[:10] or "ITEM"
    return f"{prefix}-{base}-{uuid4().hex[:5].upper()}"


def _resolve_or_create_supplier(
    db: Session, *, tenant_id: UUID, proposed: dict, auto_create: bool,
) -> tuple[UUID, bool]:
    """Return ``(supplier_id, created)``."""
    sid = proposed.get("supplier_id")
    if sid:
        return UUID(sid), False
    s_id, _ = ocr._lookup_supplier(
        db, tenant_id=tenant_id,
        code=proposed.get("supplier_code"), name=proposed.get("supplier_name"),
    )
    if s_id is not None:
        return s_id, False
    name = (proposed.get("supplier_name") or "").strip()
    if not name or not auto_create:
        raise InvoiceReceiptError(
            "supplier could not be matched — pick a supplier or enable auto-create"
        )
    sup = BM.Supplier(
        tenant_id=tenant_id,
        code=_slug_code("SUP", name),
        name=name[:200],
        contact={"phone": proposed.get("supplier_phone")} if proposed.get("supplier_phone") else {},
        address={},
        is_active=True,
    )
    db.add(sup)
    db.flush()
    return sup.id, True


def _resolve_uom(db: Session, *, tenant_id: UUID, code: str | None, fallback: UUID) -> UUID:
    uid = ocr._lookup_uom(db, tenant_id=tenant_id, code=code)
    return uid or fallback


def _default_uom(db: Session, *, tenant_id: UUID) -> UUID:
    """A sane fallback UoM (KG if present, else any base unit, else any)."""
    row = db.execute(
        select(BM.Uom).where(BM.Uom.tenant_id == tenant_id, BM.Uom.code == "KG")
    ).scalar_one_or_none()
    if row is not None:
        return row.id
    row = db.execute(
        select(BM.Uom).where(BM.Uom.tenant_id == tenant_id).order_by(BM.Uom.is_base.desc())
    ).scalars().first()
    if row is None:
        raise InvoiceReceiptError("no unit of measure configured for this tenant")
    return row.id


def _resolve_or_create_variant(
    db: Session, *, tenant_id: UUID, supplier_id: UUID, line: dict,
    uom_id: UUID, auto_create: bool,
) -> tuple[UUID, bool]:
    """Return ``(variant_id, created)``."""
    vid = line.get("product_variant_id")
    if vid:
        return UUID(vid), False
    v_id, _ = ocr._lookup_variant(
        db, tenant_id=tenant_id,
        code=line.get("variant_code"), description=line.get("description"),
        supplier_id=supplier_id, supplier_part_number=line.get("supplier_part_number"),
    )
    if v_id is not None:
        return v_id, False
    name = (line.get("description") or line.get("variant_code") or "").strip()
    if not name or not auto_create:
        raise InvoiceReceiptError(
            f"item {name or '(unnamed)'!r} could not be matched — pick an item or enable auto-create"
        )
    product = MM.Product(
        tenant_id=tenant_id,
        code=_slug_code("ITM", name),
        name=name[:240],
        type="RAW",
        base_uom_id=uom_id,
        usable_as_raw_material=True,
    )
    db.add(product)
    db.flush()
    variant = MM.ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        code=_slug_code("V", name),
        name=name[:240],
        base_uom_id=uom_id,
    )
    db.add(variant)
    db.flush()
    return variant.id, True


def scan_receive(
    db: Session,
    *,
    tenant_id: UUID,
    proposed: dict,
    location_code: str,
    auto_create: bool = True,
) -> dict:
    """Commit a scanned invoice: match/create supplier + items, receive
    the quantities into ``location_code``, and record a vendor invoice
    in Accounts Payable. Returns a structured summary."""
    if not location_code:
        raise InvoiceReceiptError("a receiving store (location_code) is required")
    location = db.execute(
        select(IM.Location).where(
            IM.Location.tenant_id == tenant_id, IM.Location.code == location_code,
        )
    ).scalar_one_or_none()
    if location is None:
        raise InvoiceReceiptError(f"store {location_code!r} not found")

    lines = proposed.get("lines") or []
    if not lines:
        raise InvoiceReceiptError("the invoice has no line items")

    supplier_id, supplier_created = _resolve_or_create_supplier(
        db, tenant_id=tenant_id, proposed=proposed, auto_create=auto_create,
    )

    fallback_uom = _default_uom(db, tenant_id=tenant_id)

    # ── Resolve every line (match or create) up front so the vendor
    #    invoice can be created with concrete variant/uom ids. ──
    plan: list[dict] = []
    created_items: list[dict] = []
    for idx, ln in enumerate(lines, start=1):
        qty = Decimal(str(ln.get("qty") or "0"))
        if qty <= 0:
            continue  # skip non-quantified rows (e.g. summary lines)
        uom_id = _resolve_uom(
            db, tenant_id=tenant_id, code=ln.get("uom_code"), fallback=fallback_uom,
        )
        variant_id, created = _resolve_or_create_variant(
            db, tenant_id=tenant_id, supplier_id=supplier_id, line=ln,
            uom_id=uom_id, auto_create=auto_create,
        )
        variant = db.get(MM.ProductVariant, variant_id)
        unit_price = (
            Decimal(str(ln["unit_price"])) if ln.get("unit_price") not in (None, "") else Decimal("0")
        )
        plan.append({
            "sequence": idx,
            "variant_id": variant_id,
            "variant_code": variant.code if variant else None,
            "description": ln.get("description"),
            "qty": qty,
            "uom_id": uom_id,
            "unit_price": unit_price,
        })
        if created:
            created_items.append({
                "variant_id": str(variant_id),
                "variant_code": variant.code if variant else None,
                "name": variant.name if variant else None,
            })

    if not plan:
        raise InvoiceReceiptError("no receivable line items found on the invoice")

    # ── Accounts Payable: create the vendor invoice (totals + 3-way
    #    match are computed inside finance.create_vendor_invoice). ──
    from app.modules.finance import models as FM

    number = (proposed.get("dc_invoice_no") or "").strip() or f"VINV-{uuid4().hex[:8].upper()}"
    clash = db.execute(
        select(FM.VendorInvoice.id).where(
            FM.VendorInvoice.tenant_id == tenant_id,
            FM.VendorInvoice.number == number,
        )
    ).first()
    if clash:
        number = f"{number}-{uuid4().hex[:4].upper()}"
    invoice = finance_service.create_vendor_invoice(
        db, tenant_id=tenant_id, payload={
            "number": number,
            "supplier_id": supplier_id,
            "invoice_date": _parse_date(proposed.get("invoice_date")),
            "ocr_source_ref": proposed.get("document_id") or proposed.get("number"),
            "notes": proposed.get("notes"),
            "lines": [
                {
                    "sequence": p["sequence"],
                    "product_variant_id": p["variant_id"],
                    "description": p["description"],
                    "qty": p["qty"],
                    "uom_id": p["uom_id"],
                    "unit_price": p["unit_price"],
                    "tax_rate": Decimal("0"),
                }
                for p in plan
            ],
        },
    )
    db.flush()

    # ── Receive each line into the store (post_movement converts to the
    #    item's base UoM and adjusts the tenant-level balance). ──
    received: list[dict] = []
    for p in plan:
        res = inv_service.post_movement(
            db, tenant_id=tenant_id, payload={
                "kind": "RECEIPT",
                "product_variant_id": p["variant_id"],
                "location_id": location.id,
                "qty_primary": p["qty"],
                "primary_uom_id": p["uom_id"],
                "unit_cost": p["unit_price"],
                "reference_type": "vendor_invoice",
                "reference_id": str(invoice.id),
                "note": f"invoice receipt · {invoice.number}",
            },
        )
        received.append({
            "sequence": p["sequence"],
            "variant_code": p["variant_code"],
            "description": p["description"],
            "qty": str(p["qty"]),
            "txn_id": str(res["txn_id"]),
        })

    db.commit()
    return {
        "vendor_invoice_id": str(invoice.id),
        "invoice_number": invoice.number,
        "supplier_id": str(supplier_id),
        "supplier_created": supplier_created,
        "status": invoice.status,
        "store_code": location.code,
        "subtotal": str(invoice.subtotal),
        "tax_total": str(invoice.tax_total),
        "total": str(invoice.total),
        "received": received,
        "created_items": created_items,
    }


def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except (ValueError, TypeError):
        return None
