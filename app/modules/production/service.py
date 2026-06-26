"""Phase 1f services.

Heavy lifters:

- ``create_production_order`` resolves BOM/routing if not supplied (via
  master.service.resolve_bom/resolve_routing), creates one
  ``ProductionOperation`` per routing operation, and writes a
  ``production.order.created`` outbox event.
- ``release_production_order`` flips DRAFT -> RELEASED.
- ``issue_material`` posts a CONSUME inventory movement and writes a
  ``ProdMaterialIssue`` row.
- ``declare_output`` creates the FG lot if needed, posts a PRODUCE
  movement, writes a ``ProdOutput`` row, and emits ``DERIVED_FROM``
  traceability_link rows from each input lot to the output lot.
- ``complete_operation`` updates qty_good/qty_scrap, flips status to
  COMPLETED, writes a ProdOpLog row, emits
  ``production.operation.completed`` outbox event, and bumps the parent
  PO's ``qty_produced`` and status when all operations are complete.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.core_.models import OutboxEvent
from app.modules.inventory import models as IM
from app.modules.inventory import service as inv_service
from app.modules.master import models as MM
from app.modules.master import service as master_service
from app.modules.production import models as M


def _emit_outbox(
    session: Session,
    *,
    tenant_id: UUID,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    payload: dict,
) -> None:
    session.add(
        OutboxEvent(
            tenant_id=tenant_id,
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload=payload,
        )
    )


def create_production_order(session: Session, *, tenant_id: UUID, payload: dict) -> M.ProductionOrder:
    bom_id = payload.get("bom_id")
    routing_id = payload.get("routing_id")
    variant_id = payload["product_variant_id"]

    if bom_id is None:
        try:
            bom = master_service.resolve_bom(
                session, tenant_id=tenant_id, product_variant_id=variant_id
            )
            bom_id = bom.id
        except NotFoundError:
            bom_id = None
    if routing_id is None:
        try:
            routing = master_service.resolve_routing(
                session, tenant_id=tenant_id, product_variant_id=variant_id
            )
            routing_id = routing.id
        except NotFoundError:
            routing_id = None

    po = M.ProductionOrder(
        tenant_id=tenant_id,
        number=payload["number"],
        demand_id=payload.get("demand_id"),
        product_variant_id=variant_id,
        qty_planned=payload["qty_planned"],
        uom_id=payload["uom_id"],
        bom_id=bom_id,
        routing_id=routing_id,
        plant_id=payload.get("plant_id"),
        planned_start=payload.get("planned_start"),
        planned_end=payload.get("planned_end"),
        status="DRAFT",
    )
    session.add(po)
    session.flush()

    if routing_id is not None:
        ops = session.execute(
            select(MM.RoutingOperation).where(
                MM.RoutingOperation.tenant_id == tenant_id,
                MM.RoutingOperation.routing_id == routing_id,
            ).order_by(MM.RoutingOperation.sequence)
        ).scalars().all()
        for ro in ops:
            session.add(
                M.ProductionOperation(
                    tenant_id=tenant_id,
                    production_order_id=po.id,
                    routing_operation_id=ro.id,
                    sequence=ro.sequence,
                    code=ro.code,
                    name=ro.name,
                    work_center_id=ro.work_center_id,
                    qty_planned=po.qty_planned,
                    status="PLANNED",
                    qc_required=ro.qc_required,
                )
            )

    _emit_outbox(
        session,
        tenant_id=tenant_id,
        event_type="production.order.created",
        aggregate_type="production.production_order",
        aggregate_id=str(po.id),
        payload={
            "production_order_id": str(po.id),
            "number": po.number,
            "product_variant_id": str(po.product_variant_id),
            "qty_planned": str(po.qty_planned),
            "bom_id": str(bom_id) if bom_id else None,
            "routing_id": str(routing_id) if routing_id else None,
        },
    )

    if po.demand_id:
        demand = session.get(M.ProductionDemand, po.demand_id)
        if demand is not None and demand.tenant_id == tenant_id and demand.status == "NEW":
            demand.status = "FIRMED"

    session.commit()
    return po


def release_production_order(session: Session, *, tenant_id: UUID, po_id: UUID) -> dict:
    po = session.get(M.ProductionOrder, po_id)
    if po is None or po.tenant_id != tenant_id:
        raise NotFoundError("ProductionOrder not found")
    if po.status not in ("DRAFT",):
        raise ValueError(f"cannot release from status {po.status}")
    po.status = "RELEASED"
    session.commit()
    return {"production_order_id": po.id, "status": po.status}


def delete_production_order(
    session: Session, *, tenant_id: UUID, po_id: UUID
) -> None:
    """Delete a DRAFT MO + its exploded ProductionOperation rows.

    Status-gated: only DRAFT orders can be deleted because RELEASED
    or later may have material issues, op logs, outputs, or capture
    events referencing it. Tenants who want to cancel a released MO
    should flip it to CANCELLED instead (separate action)."""
    po = session.get(M.ProductionOrder, po_id)
    if po is None or po.tenant_id != tenant_id:
        raise NotFoundError("ProductionOrder not found")
    if po.status != "DRAFT":
        raise ValueError(
            f"cannot delete MO in status {po.status} — only DRAFT MOs may be "
            "deleted. Cancel a non-draft MO instead."
        )
    # Cascade-clear operations (FK ondelete=CASCADE on production_operation),
    # then drop the order itself.
    session.execute(
        select(M.ProductionOperation).where(
            M.ProductionOperation.tenant_id == tenant_id,
            M.ProductionOperation.production_order_id == po_id,
        )
    )
    session.delete(po)
    session.commit()


def issue_material(session: Session, *, tenant_id: UUID, payload: dict) -> M.ProdMaterialIssue:
    po = session.get(M.ProductionOrder, payload["production_order_id"])
    if po is None or po.tenant_id != tenant_id:
        raise NotFoundError("ProductionOrder not found")
    if po.status not in ("RELEASED", "IN_PROGRESS"):
        raise ValueError(f"cannot issue material against PO status {po.status}")

    qty_primary = Decimal(str(payload["qty_primary"]))
    qty_weight = Decimal(str(payload.get("qty_weight_kg") or "0"))
    qty_length = Decimal(str(payload.get("qty_length_m") or "0"))
    qty_pieces = Decimal(str(payload.get("qty_pieces") or "0"))

    txn = IM.InventoryTxn(
        tenant_id=tenant_id,
        kind="CONSUME",
        product_variant_id=payload["product_variant_id"],
        lot_id=payload.get("lot_id"),
        location_id=payload["location_id"],
        qty_primary=qty_primary,
        primary_uom_id=payload["primary_uom_id"],
        qty_weight_kg=payload.get("qty_weight_kg"),
        qty_length_m=payload.get("qty_length_m"),
        qty_pieces=payload.get("qty_pieces"),
        reference_type="PROD_ISSUE",
        reference_id=str(po.id),
    )
    session.add(txn)
    session.flush()

    inv_service._apply_balance(  # noqa: SLF001
        session,
        tenant_id=tenant_id,
        variant_id=payload["product_variant_id"],
        lot_id=payload.get("lot_id"),
        location_id=payload["location_id"],
        primary_uom_id=payload["primary_uom_id"],
        delta_primary=-qty_primary,
        delta_weight=-qty_weight,
        delta_length=-qty_length,
        delta_pieces=-qty_pieces,
    )

    issue = M.ProdMaterialIssue(
        tenant_id=tenant_id,
        production_order_id=po.id,
        production_operation_id=payload.get("production_operation_id"),
        product_variant_id=payload["product_variant_id"],
        lot_id=payload.get("lot_id"),
        location_id=payload["location_id"],
        qty_primary=qty_primary,
        primary_uom_id=payload["primary_uom_id"],
        qty_weight_kg=payload.get("qty_weight_kg"),
        qty_length_m=payload.get("qty_length_m"),
        inventory_txn_id=txn.id,
    )
    session.add(issue)

    if po.status == "RELEASED":
        po.status = "IN_PROGRESS"

    session.commit()
    return issue


def declare_output(session: Session, *, tenant_id: UUID, payload: dict) -> M.ProdOutput:
    po = session.get(M.ProductionOrder, payload["production_order_id"])
    if po is None or po.tenant_id != tenant_id:
        raise NotFoundError("ProductionOrder not found")
    if po.status not in ("RELEASED", "IN_PROGRESS"):
        raise ValueError(f"cannot declare output against PO status {po.status}")

    lot_id = payload.get("lot_id")
    if lot_id is None:
        code = payload.get("output_lot_code") or f"FG-{po.number}-{uuid4().hex[:6].upper()}"
        lot = IM.Lot(
            tenant_id=tenant_id,
            code=code,
            product_variant_id=payload["product_variant_id"],
            attributes={},
        )
        session.add(lot)
        session.flush()
        lot_id = lot.id

    qty_primary = Decimal(str(payload["qty_primary"]))
    qty_weight = Decimal(str(payload.get("qty_weight_kg") or "0"))
    qty_length = Decimal(str(payload.get("qty_length_m") or "0"))
    qty_pieces = Decimal(str(payload.get("qty_pieces") or "0"))

    txn = IM.InventoryTxn(
        tenant_id=tenant_id,
        kind="PRODUCE",
        product_variant_id=payload["product_variant_id"],
        lot_id=lot_id,
        location_id=payload["location_id"],
        qty_primary=qty_primary,
        primary_uom_id=payload["primary_uom_id"],
        qty_weight_kg=payload.get("qty_weight_kg"),
        qty_length_m=payload.get("qty_length_m"),
        qty_pieces=payload.get("qty_pieces"),
        reference_type="PROD_OUTPUT",
        reference_id=str(po.id),
    )
    session.add(txn)
    session.flush()

    inv_service._apply_balance(  # noqa: SLF001
        session,
        tenant_id=tenant_id,
        variant_id=payload["product_variant_id"],
        lot_id=lot_id,
        location_id=payload["location_id"],
        primary_uom_id=payload["primary_uom_id"],
        delta_primary=qty_primary,
        delta_weight=qty_weight,
        delta_length=qty_length,
        delta_pieces=qty_pieces,
    )

    for input_lot_id in payload.get("input_lot_ids") or []:
        session.add(
            IM.TraceabilityLink(
                tenant_id=tenant_id,
                from_lot_id=input_lot_id,
                to_lot_id=lot_id,
                relation="DERIVED_FROM",
            )
        )

    output = M.ProdOutput(
        tenant_id=tenant_id,
        production_order_id=po.id,
        production_operation_id=payload.get("production_operation_id"),
        product_variant_id=payload["product_variant_id"],
        lot_id=lot_id,
        location_id=payload["location_id"],
        qty_primary=qty_primary,
        primary_uom_id=payload["primary_uom_id"],
        qty_weight_kg=payload.get("qty_weight_kg"),
        qty_length_m=payload.get("qty_length_m"),
        qty_pieces=payload.get("qty_pieces"),
        inventory_txn_id=txn.id,
    )
    session.add(output)

    po.qty_produced = (po.qty_produced or Decimal("0")) + qty_primary
    if po.status == "RELEASED":
        po.status = "IN_PROGRESS"

    # Phase 2h: post finance WIP transfer. Best-effort. Amount = qty *
    # placeholder unit cost (1.0) until Phase 1i hookup feeds actual
    # rolled-up unit cost. Tenants can override with a real cost-version
    # lookup later.
    try:
        from datetime import date as _date2

        from app.modules.finance import service as finance_service

        wip_amount = qty_primary * Decimal("1.0")
        if wip_amount > 0:
            finance_service.post_production_output(
                session,
                tenant_id=tenant_id,
                entry_date=_date2.today(),
                production_order_id=po.id,
                wip_amount=wip_amount,
                plant_id=po.plant_id,
            )
    except Exception:
        pass

    session.commit()
    return output


def complete_operation(session: Session, *, tenant_id: UUID, payload: dict) -> dict:
    op = session.get(M.ProductionOperation, payload["production_operation_id"])
    if op is None or op.tenant_id != tenant_id:
        raise NotFoundError("ProductionOperation not found")
    if op.status == "COMPLETED":
        raise ValueError("operation already completed")
    if op.status == "SKIPPED":
        raise ValueError("operation was skipped; cannot complete")

    # Phase 2g: opt-in operator authorization gate.
    if payload.get("enforce_hr_auth"):
        operator_user_id = payload.get("operator_user_id")
        if operator_user_id is None:
            raise ValueError("enforce_hr_auth=True requires operator_user_id")
        from app.modules.hr import service as hr_service

        decision = hr_service.is_authorized(
            session,
            tenant_id=tenant_id,
            user_id=operator_user_id,
            work_center_id=op.work_center_id,
        )
        if not decision["is_authorized"]:
            raise ValueError(f"operator not authorized: {decision['reason']}")

    op.qty_good = (op.qty_good or Decimal("0")) + Decimal(str(payload["qty_good"]))
    op.qty_scrap = (op.qty_scrap or Decimal("0")) + Decimal(str(payload.get("qty_scrap") or "0"))
    op.status = "COMPLETED"

    occurred_at = payload.get("occurred_at") or datetime.now(timezone.utc)
    log = M.ProdOpLog(
        tenant_id=tenant_id,
        production_operation_id=op.id,
        occurred_at=occurred_at,
        kind="OP_END",
        operator_user_id=payload.get("operator_user_id"),
        qty=Decimal(str(payload["qty_good"])),
        note=payload.get("note"),
    )
    session.add(log)
    session.flush()

    _emit_outbox(
        session,
        tenant_id=tenant_id,
        event_type="production.operation.completed",
        aggregate_type="production.production_operation",
        aggregate_id=str(op.id),
        payload={
            "production_operation_id": str(op.id),
            "production_order_id": str(op.production_order_id),
            "qty_good": str(op.qty_good),
            "qty_scrap": str(op.qty_scrap),
        },
    )

    pending = session.execute(
        select(M.ProductionOperation).where(
            M.ProductionOperation.tenant_id == tenant_id,
            M.ProductionOperation.production_order_id == op.production_order_id,
            M.ProductionOperation.status.in_(("PLANNED", "IN_PROGRESS")),
        )
    ).scalars().all()
    if not pending:
        po = session.get(M.ProductionOrder, op.production_order_id)
        if po is not None and po.tenant_id == tenant_id:
            po.status = "COMPLETED"

    # If the operation required QC, spawn an in-process inspection lot.
    if op.qc_required:
        from app.modules.quality import service as quality_service

        quality_service.spawn_inspection_for_operation(
            session, tenant_id=tenant_id, operation_id=op.id, kind="IN_PROCESS"
        )

    session.commit()

    return {
        "production_operation_id": op.id,
        "status": op.status,
        "qty_good": op.qty_good,
        "qty_scrap": op.qty_scrap,
        "log_id": log.id,
    }


def dispatch_subcontract(
    session: Session, *, tenant_id: UUID, subcontract_id: UUID
) -> dict:
    """Move ``dispatch_qty`` from ``dispatch_location_id`` to the
    supplier-owned ``subcontract_location_id`` (a virtual inventory
    location set up per supplier). Status PLANNED -> DISPATCHED."""
    from decimal import Decimal as _D

    from app.modules.inventory import models as IM2
    from app.modules.inventory import service as inv2

    job = session.get(M.SubcontractJob, subcontract_id)
    if job is None or job.tenant_id != tenant_id:
        raise NotFoundError("SubcontractJob not found")
    if job.status != "PLANNED":
        raise ValueError(f"cannot dispatch from status {job.status}")
    if not (
        job.product_variant_id
        and job.dispatch_location_id
        and job.subcontract_location_id
        and job.primary_uom_id
    ):
        raise ValueError(
            "dispatch requires product_variant_id, dispatch_location_id, "
            "subcontract_location_id, primary_uom_id on the job"
        )

    txn = IM2.InventoryTxn(
        tenant_id=tenant_id,
        kind="TRANSFER",
        product_variant_id=job.product_variant_id,
        lot_id=job.lot_id,
        location_id=job.subcontract_location_id,
        counterparty_location_id=job.dispatch_location_id,
        qty_primary=job.dispatch_qty,
        primary_uom_id=job.primary_uom_id,
        reference_type="SUBCON_DISPATCH",
        reference_id=str(job.id),
    )
    session.add(txn)
    session.flush()

    inv2._apply_balance(  # noqa: SLF001
        session,
        tenant_id=tenant_id,
        variant_id=job.product_variant_id,
        lot_id=job.lot_id,
        location_id=job.dispatch_location_id,
        primary_uom_id=job.primary_uom_id,
        delta_primary=-job.dispatch_qty,
        delta_weight=_D("0"),
        delta_length=_D("0"),
        delta_pieces=_D("0"),
    )
    inv2._apply_balance(  # noqa: SLF001
        session,
        tenant_id=tenant_id,
        variant_id=job.product_variant_id,
        lot_id=job.lot_id,
        location_id=job.subcontract_location_id,
        primary_uom_id=job.primary_uom_id,
        delta_primary=job.dispatch_qty,
        delta_weight=_D("0"),
        delta_length=_D("0"),
        delta_pieces=_D("0"),
    )

    job.status = "DISPATCHED"
    session.commit()
    return {
        "subcontract_id": job.id,
        "status": job.status,
        "txn_id": txn.id,
    }


def return_subcontract(
    session: Session, *, tenant_id: UUID, subcontract_id: UUID, return_qty
) -> dict:
    """Move ``return_qty`` back from ``subcontract_location_id`` to
    ``dispatch_location_id``. Bumps job ``return_qty``; flips to RETURNED
    when the cumulative return >= dispatch_qty."""
    from decimal import Decimal as _D

    from app.modules.inventory import models as IM2
    from app.modules.inventory import service as inv2

    job = session.get(M.SubcontractJob, subcontract_id)
    if job is None or job.tenant_id != tenant_id:
        raise NotFoundError("SubcontractJob not found")
    if job.status not in ("DISPATCHED",):
        raise ValueError(f"cannot return from status {job.status}")

    qty = _D(str(return_qty))
    if qty <= 0:
        raise ValueError("return_qty must be positive")

    txn = IM2.InventoryTxn(
        tenant_id=tenant_id,
        kind="TRANSFER",
        product_variant_id=job.product_variant_id,
        lot_id=job.lot_id,
        location_id=job.dispatch_location_id,
        counterparty_location_id=job.subcontract_location_id,
        qty_primary=qty,
        primary_uom_id=job.primary_uom_id,
        reference_type="SUBCON_RETURN",
        reference_id=str(job.id),
    )
    session.add(txn)
    session.flush()

    inv2._apply_balance(  # noqa: SLF001
        session,
        tenant_id=tenant_id,
        variant_id=job.product_variant_id,
        lot_id=job.lot_id,
        location_id=job.subcontract_location_id,
        primary_uom_id=job.primary_uom_id,
        delta_primary=-qty,
        delta_weight=_D("0"),
        delta_length=_D("0"),
        delta_pieces=_D("0"),
    )
    inv2._apply_balance(  # noqa: SLF001
        session,
        tenant_id=tenant_id,
        variant_id=job.product_variant_id,
        lot_id=job.lot_id,
        location_id=job.dispatch_location_id,
        primary_uom_id=job.primary_uom_id,
        delta_primary=qty,
        delta_weight=_D("0"),
        delta_length=_D("0"),
        delta_pieces=_D("0"),
    )

    job.return_qty = (job.return_qty or _D("0")) + qty
    if job.return_qty >= job.dispatch_qty:
        job.status = "RETURNED"

    # SC2 — auto-spawn INCOMING inspection on full return. Idempotent:
    # only when the job has not already been inspected.
    inspection_id: UUID | None = job.inspection_lot_id
    if job.status == "RETURNED" and job.inspection_lot_id is None:
        from app.modules.quality import service as quality_service

        insp = quality_service.spawn_inspection_for_subcontract(
            session, tenant_id=tenant_id, subcontract_id=job.id
        )
        job.inspection_lot_id = insp.id
        inspection_id = insp.id

    session.commit()
    return {
        "subcontract_id": job.id,
        "status": job.status,
        "return_qty_total": job.return_qty,
        "txn_id": txn.id,
        "inspection_lot_id": inspection_id,
    }


# ---------------------------------------------------------------------------
# SC1 — rate cards, charge computation, AP-invoice draft, close action
# ---------------------------------------------------------------------------


class NoRateCardError(ValueError):
    """Raised when no active rate card matches the supplier × process_family
    × variant for a subcontract job."""


def _resolve_rate_card(
    session: Session,
    *,
    tenant_id: UUID,
    supplier_id: UUID,
    process_family: str | None,
    product_variant_id: UUID | None,
    on_date,
) -> "M.SubcontractRateCard | None":
    """Most-specific match: variant+family > variant > family > supplier-only.
    All candidates must be active and on_date in [valid_from, valid_to]."""
    rows = session.execute(
        select(M.SubcontractRateCard).where(
            M.SubcontractRateCard.tenant_id == tenant_id,
            M.SubcontractRateCard.supplier_id == supplier_id,
            M.SubcontractRateCard.is_active.is_(True),
            M.SubcontractRateCard.valid_from <= on_date,
        )
    ).scalars().all()
    rows = [
        r for r in rows
        if r.valid_to is None or r.valid_to >= on_date
    ]

    def _pick(predicate) -> "M.SubcontractRateCard | None":
        return next((r for r in rows if predicate(r)), None)

    if product_variant_id and process_family:
        match = _pick(
            lambda r: r.product_variant_id == product_variant_id
            and r.process_family == process_family
        )
        if match:
            return match
    if product_variant_id:
        match = _pick(
            lambda r: r.product_variant_id == product_variant_id
            and r.process_family is None
        )
        if match:
            return match
    if process_family:
        match = _pick(
            lambda r: r.product_variant_id is None
            and r.process_family == process_family
        )
        if match:
            return match
    return _pick(
        lambda r: r.product_variant_id is None and r.process_family is None
    )


def _job_process_family(session: Session, *, tenant_id: UUID, job: M.SubcontractJob) -> str | None:
    """Pull the process_family of the job's pinned operation (via
    routing_operation). Used as the lookup key for the rate card."""
    if job.production_operation_id is None:
        return None
    op = session.get(M.ProductionOperation, job.production_operation_id)
    if op is None or op.tenant_id != tenant_id:
        return None
    if op.routing_operation_id is None:
        return None
    ro = session.get(MM.RoutingOperation, op.routing_operation_id)
    if ro is None or ro.tenant_id != tenant_id:
        return None
    return ro.process_family


def compute_subcontract_charge(
    session: Session,
    *,
    tenant_id: UUID,
    job: M.SubcontractJob,
    on_date=None,
) -> dict:
    """Look up the rate card and compute the billable charge.

    Billable qty = ``return_qty`` when the job has returned, else
    ``dispatch_qty`` (used for milestone advance billing). Charge =
    qty × rate. Currency comes from the rate card.

    Returns ``{rate_card_id, billable_qty, rate, charge, currency,
    process_family}``. Raises ``NoRateCardError`` when nothing matches.
    """
    from datetime import date as _date

    on_date = on_date or _date.today()
    process_family = _job_process_family(session, tenant_id=tenant_id, job=job)
    card = _resolve_rate_card(
        session,
        tenant_id=tenant_id,
        supplier_id=job.supplier_id,
        process_family=process_family,
        product_variant_id=job.product_variant_id,
        on_date=on_date,
    )
    if card is None:
        raise NoRateCardError(
            f"no active subcontract rate card for supplier={job.supplier_id} "
            f"process_family={process_family} variant={job.product_variant_id}"
        )
    billable_qty = job.return_qty if job.return_qty and job.return_qty > 0 else job.dispatch_qty
    charge = (billable_qty or Decimal("0")) * card.rate
    return {
        "rate_card_id": card.id,
        "billable_qty": billable_qty or Decimal("0"),
        "rate": card.rate,
        "charge": charge,
        "currency": card.currency,
        "process_family": process_family,
    }


def draft_ap_invoice_from_subcontract(
    session: Session,
    *,
    tenant_id: UUID,
    subcontract_id: UUID,
    invoice_number: str | None = None,
    invoice_date=None,
) -> dict:
    """Idempotent: if ``job.invoice_id`` is already set, return the
    existing invoice. Otherwise compute the charge, create a draft
    ``finance.vendor_invoice`` with one line, and stash the id back
    on the job."""
    from app.modules.finance import models as FM
    from app.modules.finance import service as finance_service

    job = session.get(M.SubcontractJob, subcontract_id)
    if job is None or job.tenant_id != tenant_id:
        raise NotFoundError("SubcontractJob not found")
    if job.invoice_id is not None:
        inv = session.get(FM.VendorInvoice, job.invoice_id)
        return {
            "subcontract_id": job.id,
            "invoice_id": job.invoice_id,
            "status": inv.status if inv else None,
            "total": inv.total if inv else None,
            "created": False,
        }

    charge = compute_subcontract_charge(
        session, tenant_id=tenant_id, job=job, on_date=invoice_date
    )
    if charge["charge"] <= 0:
        raise ValueError("computed charge must be positive")

    number = invoice_number or f"VINV-SUB-{uuid4().hex[:8].upper()}"
    description = (
        f"Subcontract {job.number}"
        + (f" · {charge['process_family']}" if charge["process_family"] else "")
    )
    inv = finance_service.create_vendor_invoice(
        session,
        tenant_id=tenant_id,
        payload={
            "number": number,
            "supplier_id": job.supplier_id,
            "invoice_date": invoice_date,
            "currency": charge["currency"],
            "notes": f"Auto-drafted from subcontract job {job.number}",
            "lines": [
                {
                    "sequence": 1,
                    "product_variant_id": job.product_variant_id,
                    "description": description,
                    "qty": charge["billable_qty"],
                    "uom_id": job.primary_uom_id,
                    "unit_price": charge["rate"],
                    "tax_rate": Decimal("0"),
                }
            ],
        },
    )
    # Re-fetch the job in case create_vendor_invoice committed and
    # detached our reference.
    job = session.get(M.SubcontractJob, subcontract_id)
    job.invoice_id = inv.id
    session.commit()
    return {
        "subcontract_id": job.id,
        "invoice_id": inv.id,
        "status": inv.status,
        "total": inv.total,
        "created": True,
    }


def close_subcontract(
    session: Session,
    *,
    tenant_id: UUID,
    subcontract_id: UUID,
    draft_invoice: bool = True,
    invoice_number: str | None = None,
) -> dict:
    """Flip RETURNED -> CLOSED. Optionally draft the AP invoice as a
    side effect (idempotent on ``job.invoice_id``)."""
    job = session.get(M.SubcontractJob, subcontract_id)
    if job is None or job.tenant_id != tenant_id:
        raise NotFoundError("SubcontractJob not found")
    if job.status not in ("RETURNED",):
        raise ValueError(f"cannot close from status {job.status}")

    job.status = "CLOSED"
    job.closed_at = datetime.now(timezone.utc)
    session.commit()

    invoice_payload: dict = {}
    if draft_invoice:
        invoice_payload = draft_ap_invoice_from_subcontract(
            session,
            tenant_id=tenant_id,
            subcontract_id=subcontract_id,
            invoice_number=invoice_number,
        )

    return {
        "subcontract_id": subcontract_id,
        "status": "CLOSED",
        "closed_at": job.closed_at,
        "invoice_id": invoice_payload.get("invoice_id"),
        "invoice_total": invoice_payload.get("total"),
    }


# ---------------------------------------------------------------------------
# Phase 3n — landing-page dashboard summary
# ---------------------------------------------------------------------------


def dashboard_summary(session: Session, *, tenant_id: UUID) -> dict:
    """Cheap counts for the ``/`` landing tiles. One query per metric;
    no aggregation that would force a long scan."""
    from datetime import date as _date, datetime as _dt, time as _time, timezone as _tz
    from sqlalchemy import func as _f
    from app.modules.mes import models as MESM

    # MO status breakdown (single grouped query)
    rows = session.execute(
        select(M.ProductionOrder.status, _f.count())
        .where(M.ProductionOrder.tenant_id == tenant_id)
        .group_by(M.ProductionOrder.status)
    ).all()
    by_status = {s: int(n) for s, n in rows}
    draft = by_status.get("DRAFT", 0)
    released = by_status.get("RELEASED", 0)
    in_progress = by_status.get("IN_PROGRESS", 0)
    open_mos = draft + released + in_progress

    # Today's captures — mes.capture_event since today UTC midnight.
    start_of_day = _dt.combine(_date.today(), _time.min, tzinfo=_tz.utc)
    today_captures = int(
        session.execute(
            select(_f.count(MESM.CaptureEvent.id)).where(
                MESM.CaptureEvent.tenant_id == tenant_id,
                MESM.CaptureEvent.occurred_at >= start_of_day,
            )
        ).scalar_one()
    )

    # Devices: ACTIVE = currently usable; enrolled total covers
    # ACTIVE + LOST + REVOKED so admins can see fleet size at a glance.
    dev_rows = session.execute(
        select(MESM.Device.status, _f.count())
        .where(MESM.Device.tenant_id == tenant_id)
        .group_by(MESM.Device.status)
    ).all()
    dev_by_status = {s: int(n) for s, n in dev_rows}
    active_devices = dev_by_status.get("ACTIVE", 0)
    enrolled_devices = sum(dev_by_status.values())

    return {
        "open_mos": open_mos,
        "draft_mos": draft,
        "released_mos": released,
        "in_progress_mos": in_progress,
        "today_captures": today_captures,
        "active_devices": active_devices,
        "enrolled_devices": enrolled_devices,
    }


# ---------------------------------------------------------------------------
# Phase 3l.2 — per-MO route critical path
# ---------------------------------------------------------------------------


def material_flow(
    session: Session,
    *,
    tenant_id: UUID,
    po_id: UUID,
) -> dict:
    """Phase 3l.4 — sankey-shaped material-flow graph for a single MO.

    Nodes:
      ``input:<variant_id>``  — material variants flowing in
      ``step:<op_id>``        — production operation
      ``output:<lot_id>``     — output lot produced

    Edges:
      issue   variant → step  (from ``prod_material_issue`` if any
                                exist; else from the BOM as planned
                                consumption so the chart is useful
                                pre-issue)
      output  step → lot      (from ``prod_output`` rows)

    Edge weights are ``qty_primary`` so the bar widths reflect mass
    / length / count for that variant. Mixed UoMs across edges are
    fine — d3-sankey scales them per-node.
    """
    po = session.get(M.ProductionOrder, po_id)
    if po is None or po.tenant_id != tenant_id:
        raise NotFoundError("ProductionOrder not found")

    ops = session.execute(
        select(M.ProductionOperation).where(
            M.ProductionOperation.tenant_id == tenant_id,
            M.ProductionOperation.production_order_id == po_id,
        ).order_by(M.ProductionOperation.sequence)
    ).scalars().all()

    op_by_id: dict[UUID, M.ProductionOperation] = {op.id: op for op in ops}
    fallback_op = ops[0] if ops else None  # for txns without an op pin

    # Pull every issue + output for the MO. Group by op for the
    # sankey "step" column.
    issues = session.execute(
        select(M.ProdMaterialIssue).where(
            M.ProdMaterialIssue.tenant_id == tenant_id,
            M.ProdMaterialIssue.production_order_id == po_id,
        )
    ).scalars().all()
    outputs = session.execute(
        select(M.ProdOutput).where(
            M.ProdOutput.tenant_id == tenant_id,
            M.ProdOutput.production_order_id == po_id,
        )
    ).scalars().all()

    # Resolve label data for variants, lots, uoms in a few targeted queries.
    referenced_variant_ids: set[UUID] = set()
    referenced_lot_ids: set[UUID] = set()
    referenced_uom_ids: set[UUID] = set()
    referenced_variant_ids.add(po.product_variant_id)
    for r in issues:
        referenced_variant_ids.add(r.product_variant_id)
        if r.lot_id:
            referenced_lot_ids.add(r.lot_id)
        if r.primary_uom_id:
            referenced_uom_ids.add(r.primary_uom_id)
    for r in outputs:
        referenced_variant_ids.add(r.product_variant_id)
        if r.lot_id:
            referenced_lot_ids.add(r.lot_id)
        if r.primary_uom_id:
            referenced_uom_ids.add(r.primary_uom_id)

    variant_codes = {
        v.id: v.code
        for v in session.execute(
            select(MM.ProductVariant).where(
                MM.ProductVariant.tenant_id == tenant_id,
                MM.ProductVariant.id.in_(referenced_variant_ids),
            )
        ).scalars().all()
    }
    lot_codes = {
        l.id: l.code
        for l in session.execute(
            select(IM.Lot).where(
                IM.Lot.tenant_id == tenant_id,
                IM.Lot.id.in_(referenced_lot_ids),
            )
        ).scalars().all()
    } if referenced_lot_ids else {}
    uom_codes: dict[UUID, str] = {}
    if referenced_uom_ids:
        from app.modules.base import models as BM
        uom_codes = {
            u.id: u.code
            for u in session.execute(
                select(BM.Uom).where(
                    BM.Uom.tenant_id == tenant_id,
                    BM.Uom.id.in_(referenced_uom_ids),
                )
            ).scalars().all()
        }

    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def _node(node_id: str, kind: str, label: str, sublabel: str | None = None) -> str:
        if node_id not in nodes:
            nodes[node_id] = {"id": node_id, "kind": kind, "label": label, "sublabel": sublabel}
        return node_id

    # Step nodes for every op; planner sees the chain even if no
    # actuals are flowing yet.
    for op in ops:
        _node(
            f"step:{op.id}",
            "step",
            op.code,
            f"#{op.sequence} · {op.name}",
        )

    # Issued inputs.
    for r in issues:
        op = op_by_id.get(r.production_operation_id) if r.production_operation_id else fallback_op
        if op is None:
            continue
        v_label = variant_codes.get(r.product_variant_id, str(r.product_variant_id)[:8])
        sub = f"lot {lot_codes.get(r.lot_id, '?')}" if r.lot_id else "no lot"
        src = _node(f"input:{r.product_variant_id}", "input", v_label, sub)
        tgt = _node(f"step:{op.id}", "step", op.code, f"#{op.sequence}")
        edges.append({
            "source": src,
            "target": tgt,
            "qty": r.qty_primary,
            "uom_code": uom_codes.get(r.primary_uom_id, ""),
            "kind": "issued",
            "lot_id": r.lot_id,
        })

    # If no actuals on a given op, show planned consumption from the BOM.
    issued_op_ids = {r.production_operation_id for r in issues if r.production_operation_id}
    if not issues or any(op.id not in issued_op_ids for op in ops):
        bom = None
        if po.bom_id:
            bom = session.get(MM.Bom, po.bom_id)
        if bom is not None:
            bom_lines = session.execute(
                select(MM.BomLine).where(
                    MM.BomLine.tenant_id == tenant_id,
                    MM.BomLine.bom_id == bom.id,
                )
            ).scalars().all()
            for ln in bom_lines:
                # Pin the line to its operation_sequence when set; else
                # to op #1 as a sensible default.
                target_op = None
                if ln.operation_sequence is not None:
                    for op in ops:
                        if op.sequence == ln.operation_sequence:
                            target_op = op
                            break
                target_op = target_op or fallback_op
                if target_op is None:
                    continue
                if target_op.id in issued_op_ids:
                    continue  # actuals already cover this op
                # Pull the variant code lazily.
                variant = session.get(MM.ProductVariant, ln.component_variant_id)
                if variant is None:
                    continue
                v_label = variant.code
                src = _node(f"input:{variant.id}", "input", v_label, "(planned)")
                tgt = _node(
                    f"step:{target_op.id}",
                    "step",
                    target_op.code,
                    f"#{target_op.sequence}",
                )
                # Planned qty per unit × MO qty_planned
                planned_qty = (ln.qty or Decimal("0")) * (po.qty_planned or Decimal("0"))
                # Resolve uom code via base module. ln.uom_id is on
                # core.uom; reuse the uom_codes cache.
                uom_id = ln.uom_id
                uom_code = uom_codes.get(uom_id, "")
                if uom_id and uom_id not in uom_codes:
                    from app.modules.base import models as BM2
                    u = session.get(BM2.Uom, uom_id)
                    if u is not None:
                        uom_code = u.code
                        uom_codes[uom_id] = u.code
                edges.append({
                    "source": src,
                    "target": tgt,
                    "qty": planned_qty,
                    "uom_code": uom_code,
                    "kind": "planned",
                    "lot_id": None,
                })

    # Phase 3l.5 — recipe-driven consumption. Routing operations with
    # ``recipe_id`` set bind to a master.recipe whose ``recipe_step``
    # rows enumerate chemicals / dyes / accessories with a per-unit
    # qty. Emit one ``kind="recipe"`` edge per step so dyes that
    # don't appear on the BOM still surface on the chart.
    routing_op_ids = [op.routing_operation_id for op in ops if op.routing_operation_id]
    routing_op_rows: dict[UUID, MM.RoutingOperation] = {}
    if routing_op_ids:
        routing_op_rows = {
            r.id: r
            for r in session.execute(
                select(MM.RoutingOperation).where(
                    MM.RoutingOperation.tenant_id == tenant_id,
                    MM.RoutingOperation.id.in_(routing_op_ids),
                )
            ).scalars().all()
        }
    recipe_ids = sorted({
        ro.recipe_id for ro in routing_op_rows.values() if ro.recipe_id is not None
    })
    recipe_steps_by_recipe: dict[UUID, list[MM.RecipeStep]] = {}
    if recipe_ids:
        for rs in session.execute(
            select(MM.RecipeStep).where(
                MM.RecipeStep.tenant_id == tenant_id,
                MM.RecipeStep.recipe_id.in_(recipe_ids),
            ).order_by(MM.RecipeStep.sequence)
        ).scalars().all():
            recipe_steps_by_recipe.setdefault(rs.recipe_id, []).append(rs)

    for op in ops:
        ro = routing_op_rows.get(op.routing_operation_id) if op.routing_operation_id else None
        if ro is None or ro.recipe_id is None:
            continue
        for rs in recipe_steps_by_recipe.get(ro.recipe_id, []):
            if rs.component_variant_id is None or rs.qty_per_unit is None:
                continue
            variant = session.get(MM.ProductVariant, rs.component_variant_id)
            if variant is None:
                continue
            v_id = variant.id
            v_label = variant.code
            if v_id not in variant_codes:
                variant_codes[v_id] = v_label
            uom_id = rs.uom_id
            uom_code = uom_codes.get(uom_id, "")
            if uom_id and uom_id not in uom_codes:
                from app.modules.base import models as BM3
                u = session.get(BM3.Uom, uom_id)
                if u is not None:
                    uom_code = u.code
                    uom_codes[uom_id] = u.code
            consumed = (rs.qty_per_unit or Decimal("0")) * (po.qty_planned or Decimal("0"))
            src = _node(f"input:{v_id}", "input", v_label, "(recipe)")
            tgt = _node(f"step:{op.id}", "step", op.code, f"#{op.sequence}")
            edges.append({
                "source": src,
                "target": tgt,
                "qty": consumed,
                "uom_code": uom_code,
                "kind": "recipe",
                "lot_id": None,
            })

    # Declared outputs.
    for r in outputs:
        op = op_by_id.get(r.production_operation_id) if r.production_operation_id else fallback_op
        if op is None:
            continue
        v_label = variant_codes.get(r.product_variant_id, str(r.product_variant_id)[:8])
        lot_label = lot_codes.get(r.lot_id, str(r.lot_id)[:8]) if r.lot_id else v_label
        sub = f"variant {v_label}"
        src = _node(f"step:{op.id}", "step", op.code, f"#{op.sequence}")
        tgt = _node(f"output:{r.lot_id or r.id}", "output", lot_label, sub)
        edges.append({
            "source": src,
            "target": tgt,
            "qty": r.qty_primary,
            "uom_code": uom_codes.get(r.primary_uom_id, ""),
            "kind": "output",
            "lot_id": r.lot_id,
        })

    # Phase 5a.3+ UX — synthesise step→step transition edges so the
    # sankey reads as a connected chain even when no material has been
    # issued / no output declared yet. Width = 1 (decorative); kind
    # ``transition`` so the front-end renders it dimmed.
    if len(ops) >= 2:
        # Sort ops by sequence to honour the routing order.
        ordered_ops = sorted(ops, key=lambda o: o.sequence)
        for prev, nxt in zip(ordered_ops, ordered_ops[1:]):
            edges.append({
                "source": f"step:{prev.id}",
                "target": f"step:{nxt.id}",
                "qty": Decimal("1"),
                "uom_code": "",
                "kind": "transition",
                "lot_id": None,
            })

    return {
        "production_order_id": po.id,
        "number": po.number,
        "nodes": list(nodes.values()),
        "edges": edges,
    }


def route_critical_path(
    session: Session,
    *,
    tenant_id: UUID,
    po_id: UUID,
) -> dict:
    """Walk a single MO's ``production_operation`` rows in sequence
    and compute the per-step critical-path strip the production
    board renders. Each operation depends on the previous one
    (linear chain — Phase 1f doesn't model parallel routes), so
    the critical path is just the chain itself; ``slack_minutes``
    per step is the gap between the operation's planned end and
    the MO's ``planned_end`` (or 0 when no MO end is set).

    Authored duration per step uses the parent ``RoutingOperation``'s
    ``setup_minutes`` + ``run_minutes_per_uom * qty_planned``. We
    join through ``master.routing_operation`` so the answer
    reflects the routing as authored, not just the snapshot copy
    on ``production_operation``.

    Phase 3l.5: also resolves *actual* per-step durations from
    ``prod_op_log``. Phase 1f only writes ``OP_END`` rows today, so
    actual-start for op N is approximated as the latest ``OP_END``
    of ops with sequence < N (or the MO's ``planned_start`` for
    op #1). ``actual_minutes`` is then the difference; ``variance``
    = actual - authored. The drawer renders both side-by-side so
    the planner can spot drift before the MO ships.
    """
    po = session.get(M.ProductionOrder, po_id)
    if po is None or po.tenant_id != tenant_id:
        raise NotFoundError("ProductionOrder not found")

    ops = session.execute(
        select(M.ProductionOperation).where(
            M.ProductionOperation.tenant_id == tenant_id,
            M.ProductionOperation.production_order_id == po_id,
        ).order_by(M.ProductionOperation.sequence)
    ).scalars().all()

    routing_op_ids = [op.routing_operation_id for op in ops if op.routing_operation_id]
    routing_ops: dict[UUID, MM.RoutingOperation] = {}
    if routing_op_ids:
        rows = session.execute(
            select(MM.RoutingOperation).where(
                MM.RoutingOperation.tenant_id == tenant_id,
                MM.RoutingOperation.id.in_(routing_op_ids),
            )
        ).scalars().all()
        routing_ops = {r.id: r for r in rows}

    # Phase 3l.5 — pull every prod_op_log row for these ops in one
    # query, group by (op_id, kind). When Phase 1f writes only
    # OP_END today, derive a synthetic start for op #N as the latest
    # OP_END of any op with sequence < N. The MO's ``planned_start``
    # anchors op #1 when no prior end exists.
    op_ids = [op.id for op in ops]
    logs_by_op: dict[UUID, list[M.ProdOpLog]] = {oid: [] for oid in op_ids}
    if op_ids:
        log_rows = session.execute(
            select(M.ProdOpLog).where(
                M.ProdOpLog.tenant_id == tenant_id,
                M.ProdOpLog.production_operation_id.in_(op_ids),
            ).order_by(M.ProdOpLog.occurred_at)
        ).scalars().all()
        for r in log_rows:
            logs_by_op.setdefault(r.production_operation_id, []).append(r)

    def _earliest(op_id: UUID, kind: str) -> datetime | None:
        return next(
            (r.occurred_at for r in logs_by_op.get(op_id, []) if r.kind == kind),
            None,
        )

    def _latest(op_id: UUID, kind: str) -> datetime | None:
        return next(
            (r.occurred_at for r in reversed(logs_by_op.get(op_id, [])) if r.kind == kind),
            None,
        )

    mo_anchor = (
        datetime.combine(po.planned_start, datetime.min.time(), tzinfo=timezone.utc)
        if po.planned_start
        else None
    )
    prev_end: datetime | None = mo_anchor

    total_minutes = Decimal("0")
    steps: list[dict] = []
    for op in ops:
        ro = routing_ops.get(op.routing_operation_id) if op.routing_operation_id else None
        run = (ro.run_minutes_per_uom if ro else Decimal("0")) or Decimal("0")
        setup = (ro.setup_minutes if ro else Decimal("0")) or Decimal("0")
        duration = setup + (run * (op.qty_planned or Decimal("0")))

        # Actual start: explicit OP_START log if present, else the
        # previous op's OP_END timestamp (best estimate from a
        # linear chain).
        actual_start = _earliest(op.id, "OP_START") or prev_end
        actual_end = _latest(op.id, "OP_END")
        if actual_start is None and actual_end is not None:
            # Edge case: only OP_END exists for op #1 with no MO
            # planned_start — best we can do is treat duration as 0.
            actual_start = actual_end

        actual_minutes: Decimal | None = None
        is_actual = False
        if actual_start is not None and actual_end is not None:
            secs = (actual_end - actual_start).total_seconds()
            if secs >= 0:
                actual_minutes = Decimal(secs / 60.0).quantize(Decimal("0.01"))
                is_actual = True
        elif actual_start is not None and op.status == "IN_PROGRESS":
            # Running step — clock against now() for live drift.
            secs = (datetime.now(timezone.utc) - actual_start).total_seconds()
            actual_minutes = Decimal(secs / 60.0).quantize(Decimal("0.01"))
            is_actual = False  # incomplete, surface as in-progress not final

        variance_minutes = (
            (actual_minutes - duration).quantize(Decimal("0.01"))
            if actual_minutes is not None
            else None
        )

        steps.append(
            {
                "production_operation_id": op.id,
                "sequence": op.sequence,
                "code": op.code,
                "name": op.name,
                "process_family": ro.process_family if ro else None,
                "work_center_id": op.work_center_id,
                "duration_minutes": duration,
                "actual_minutes": actual_minutes,
                "variance_minutes": variance_minutes,
                "is_actual": is_actual,
                "qty_planned": op.qty_planned,
                "qty_good": op.qty_good,
                "status": op.status,
                "qc_required": op.qc_required,
            }
        )
        total_minutes += duration

        # Roll the cursor to the latest OP_END so subsequent ops
        # estimate their start correctly when explicit OP_START rows
        # are missing.
        if actual_end is not None:
            prev_end = actual_end

    # Slack per step — distance from each step's *cumulative end* to
    # the MO's ``planned_end``. When no end is set, slack is 0.
    if po.planned_end is None or po.planned_start is None:
        for s in steps:
            s["slack_minutes"] = Decimal("0")
    else:
        window_min = Decimal(
            ((datetime.combine(po.planned_end, datetime.min.time())
              - datetime.combine(po.planned_start, datetime.min.time()))
             .total_seconds() / 60.0)
        )
        cumulative = Decimal("0")
        for s in steps:
            cumulative += s["duration_minutes"]
            s["slack_minutes"] = max(Decimal("0"), window_min - cumulative)

    return {
        "production_order_id": po.id,
        "number": po.number,
        "total_minutes": total_minutes,
        "planned_start": po.planned_start,
        "planned_end": po.planned_end,
        "steps": steps,
    }
