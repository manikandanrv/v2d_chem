"""Phase MI-4 / MMI-X — Production Order → auto Material Request.

The shop-floor flow: a supervisor releases a production order
for N units. Each operation needs material at the line side
(yarn at the cutting bench, fabric at the sewing station,
etc.). Instead of typing every line by hand, this service
walks the production order's BoM and creates a DRAFT material
request with one line per BoM component, qty scaled to the
order's ``qty_planned`` with the per-line scrap factor.

The resulting MR plugs into the existing MMI-B workflow —
Submit → Approve → Reserve → Issue → Close, with reservation
+ FIFO valuation + scan-issue all working unchanged because
the MR is identical to one created by hand. The only marker
is ``source_doc_type='production_order'`` + ``production_order_id``
so the operator (and reports) can see where it came from.

This is a **single-level** explosion: only the first-level BoM
components are requested. Sub-assemblies that have their own
BoM are listed verbatim — the floor requests *those* via the
sub-assembly's own production order. Multi-level material
planning is the BoM-explosion-run job (MMI-E); MR is for the
"I'm starting this PO tomorrow, gimme the yarn" flow.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import material_request_service as mr_service
from app.modules.master import models as MM
from app.modules.production import models as PM


class AutoMrError(ValueError):
    """No BoM, no qty, etc."""


def _resolve_bom(
    db: Session, *, tenant_id: UUID, po: PM.ProductionOrder,
) -> MM.Bom | None:
    """Same priority order as the BoM explosion engine:
      1. ``po.bom_id`` explicit binding.
      2. Exact variant match (``Bom.product_variant_id == po.product_variant_id``).
      3. Default BoM for the product (variant-NULL, is_default=True).
    """
    if po.bom_id is not None:
        bom = db.get(MM.Bom, po.bom_id)
        if bom and bom.tenant_id == tenant_id and bom.is_active:
            return bom

    variant = db.get(MM.ProductVariant, po.product_variant_id)
    if variant is None:
        return None

    bom = db.execute(
        select(MM.Bom).where(
            MM.Bom.tenant_id == tenant_id,
            MM.Bom.product_variant_id == po.product_variant_id,
            MM.Bom.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if bom is not None:
        return bom

    return db.execute(
        select(MM.Bom).where(
            MM.Bom.tenant_id == tenant_id,
            MM.Bom.product_id == variant.product_id,
            MM.Bom.product_variant_id.is_(None),
            MM.Bom.is_default.is_(True),
            MM.Bom.is_active.is_(True),
        )
    ).scalar_one_or_none()


def create_mr_from_production_order(
    db: Session,
    po_id: UUID,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    supply_from_location_id: UUID | None = None,
    request_from_location_id: UUID | None = None,
    machine_id: UUID | None = None,
    number: str | None = None,
):
    """Walks the PO's BoM, emits a DRAFT ``MaterialRequest`` with
    one line per BoM component. Returns the persisted request.

    Sign / scaling:
      qty_required = (line.qty / bom.output_qty) * po.qty_planned
                     * (1 + scrap_pct / 100)

    Constraints:
      · PO must exist.
      · A BoM must be resolvable (po.bom_id / variant-match /
        default). Otherwise → AutoMrError.
      · qty_planned must be > 0.
      · A ``request_from_location_id`` is required somewhere —
        either passed in, or picked up from the PO's plant /
        default consume location. We require it explicitly here
        so the operator can't accidentally create headless MRs.
    """
    po = db.get(PM.ProductionOrder, po_id)
    if po is None or po.tenant_id != tenant_id:
        raise NotFoundError(f"ProductionOrder {po_id} not found")
    if Decimal(str(po.qty_planned)) <= 0:
        raise AutoMrError(f"production order {po.number} has qty_planned={po.qty_planned}")
    if request_from_location_id is None:
        raise AutoMrError(
            "request_from_location_id is required — pick the consuming location"
        )

    bom = _resolve_bom(db, tenant_id=tenant_id, po=po)
    if bom is None:
        raise AutoMrError(
            f"no active BoM found for production order {po.number} "
            f"(variant={po.product_variant_id}); "
            "set production_order.bom_id, attach a variant-bound BoM, "
            "or mark a default BoM on the product."
        )

    bom_lines = list(db.execute(
        select(MM.BomLine).where(
            MM.BomLine.tenant_id == tenant_id,
            MM.BomLine.bom_id == bom.id,
        ).order_by(MM.BomLine.sequence)
    ).scalars().all())
    if not bom_lines:
        raise AutoMrError(
            f"BoM {bom.code} for production order {po.number} has no lines"
        )

    output_qty = Decimal(str(bom.output_qty)) or Decimal("1")
    po_qty = Decimal(str(po.qty_planned))

    lines_payload: list[dict] = []
    for line in bom_lines:
        scrap = Decimal(str(line.scrap_pct or 0)) / Decimal("100")
        required = (
            (Decimal(str(line.qty)) / output_qty) * po_qty * (Decimal("1") + scrap)
        )
        if required <= 0:
            continue
        lines_payload.append({
            "product_variant_id": line.component_variant_id,
            "required_qty": required,
            "primary_uom_id": line.uom_id,
            "notes": (
                f"PO {po.number} · BoM {bom.code} · seq {line.sequence}"
                + (f" · scrap {line.scrap_pct}%" if line.scrap_pct else "")
            ),
        })

    if not lines_payload:
        raise AutoMrError(
            f"BoM {bom.code} produced no positive-qty lines for "
            f"PO {po.number} (qty_planned={po.qty_planned})"
        )

    mr_payload: dict = {
        "number": number or f"MR-PO-{po.number}-{uuid4().hex[:6].upper()}",
        "request_type": "PRODUCTION",
        "request_from_location_id": request_from_location_id,
        "supply_from_location_id": supply_from_location_id,
        "machine_id": machine_id,
        "production_order_id": po.id,
        "source_doc_type": "production_order",
        "source_doc_id": po.id,
        "notes": (
            f"Auto-generated from production order {po.number}. "
            f"BoM {bom.code}, output_qty={bom.output_qty}, "
            f"qty_planned={po.qty_planned}."
        ),
        "lines": lines_payload,
    }

    return mr_service.create_request(
        db, mr_payload, tenant_id=tenant_id, user_id=user_id,
    )
