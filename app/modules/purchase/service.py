"""Phase 1d services.

The non-trivial logic is in :func:`post_grn`: when a GRN is posted, each
line creates an ``inventory.lot`` (if one was not already linked), posts a
RECEIPT inventory movement at the GRN's destination location, and bumps
``po_line.qty_received``. Postgres-side RLS means we never reach across
tenants; service-layer raises feed the FastAPI handlers.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as IM
from app.modules.inventory import service as inv_service
from app.modules.purchase import models as M


def post_grn(session: Session, *, tenant_id: UUID, grn_id: UUID) -> dict:
    grn = session.get(M.Grn, grn_id)
    if grn is None or grn.tenant_id != tenant_id:
        raise NotFoundError("GRN not found")
    if grn.status == "POSTED":
        raise ValueError("GRN already posted")
    if grn.status == "CANCELLED":
        raise ValueError("GRN cancelled")

    lines = session.execute(
        select(M.GrnLine).where(
            M.GrnLine.tenant_id == tenant_id,
            M.GrnLine.grn_id == grn_id,
        ).order_by(M.GrnLine.sequence)
    ).scalars().all()
    if not lines:
        raise ValueError("GRN has no lines")

    lot_ids: list[UUID] = []
    txn_ids: list[UUID] = []

    for line in lines:
        if line.lot_id is None:
            lot_code = f"LOT-{grn.number}-L{line.sequence}-{uuid4().hex[:6].upper()}"
            lot = IM.Lot(
                tenant_id=tenant_id,
                code=lot_code,
                product_variant_id=line.product_variant_id,
                supplier_id=grn.supplier_id,
                supplier_batch=line.supplier_batch,
                shade=line.shade,
                is_quarantined=line.needs_incoming_qc,
                attributes={},
            )
            session.add(lot)
            session.flush()
            line.lot_id = lot.id

        lot_ids.append(line.lot_id)

        txn = IM.InventoryTxn(
            tenant_id=tenant_id,
            kind="RECEIPT",
            product_variant_id=line.product_variant_id,
            lot_id=line.lot_id,
            location_id=grn.received_at_location_id,
            qty_primary=line.qty_primary,
            primary_uom_id=line.primary_uom_id,
            qty_weight_kg=line.qty_weight_kg,
            qty_length_m=line.qty_length_m,
            qty_pieces=line.qty_pieces,
            reference_type="GRN",
            reference_id=str(grn.id),
        )
        session.add(txn)

        sign = Decimal("1")
        inv_service._apply_balance(  # noqa: SLF001 - shared internal helper
            session,
            tenant_id=tenant_id,
            variant_id=line.product_variant_id,
            lot_id=line.lot_id,
            location_id=grn.received_at_location_id,
            primary_uom_id=line.primary_uom_id,
            delta_primary=sign * line.qty_primary,
            delta_weight=sign * (line.qty_weight_kg or Decimal("0")),
            delta_length=sign * (line.qty_length_m or Decimal("0")),
            delta_pieces=sign * (line.qty_pieces or Decimal("0")),
        )
        session.flush()
        txn_ids.append(txn.id)

        po_line = session.get(M.PoLine, line.po_line_id)
        if po_line is not None and po_line.tenant_id == tenant_id:
            po_line.qty_received = (po_line.qty_received or Decimal("0")) + line.qty_primary

    grn.status = "POSTED"
    po = session.get(M.PurchaseOrder, grn.purchase_order_id)
    if po is not None and po.tenant_id == tenant_id and po.status in ("CONFIRMED", "DRAFT"):
        po.status = "RECEIVING"

    # Auto-spawn incoming QC inspection lots for any line that requested it.
    # Late import keeps purchase/quality coupling at module-call boundary
    # rather than at import time.
    from app.modules.quality import service as quality_service

    for line in lines:
        if line.needs_incoming_qc:
            quality_service.spawn_inspection_for_grn_line(
                session, tenant_id=tenant_id, grn_line_id=line.id
            )

    # Phase 2h: post finance journal (DR Inventory, CR AP-accrual)
    # *before* commit so the auto-post rides on the same transaction
    # (the tenant_id GUC is bound here; a fresh post-commit transaction
    # would be empty and RLS would hide everything).
    try:
        from datetime import date as _date_2h

        from app.modules.finance import service as finance_service

        total_amount = Decimal("0")
        for line in lines:
            po_line = session.get(M.PoLine, line.po_line_id)
            if po_line is None:
                continue
            unit_price = po_line.unit_price or Decimal("0")
            total_amount += unit_price * (line.qty_primary or Decimal("0"))
        if total_amount > 0:
            finance_service.post_grn_received(
                session,
                tenant_id=tenant_id,
                entry_date=grn.received_date or _date_2h.today(),
                grn_id=grn.id,
                total_amount=total_amount,
                plant_id=po.plant_id if po else None,
            )
    except Exception:
        pass

    session.commit()

    # Phase 2c.7: a posted GRN changes on-hand stock; request a replan so
    # MRP plans nets against the fresh balance. Best-effort and isolated:
    # any failure here doesn't unwind the GRN posting.
    try:
        from app.modules.planning import service as planning_service

        planning_service.request_replan(
            session,
            tenant_id=tenant_id,
            reason="grn.posted",
            source_event="purchase.grn.posted",
            source_entity_id=str(grn.id),
            run_now=False,
        )
    except Exception:
        pass

    return {
        "grn_id": grn.id,
        "posted_lines": len(lines),
        "lot_ids": lot_ids,
        "inventory_txn_ids": txn_ids,
    }
