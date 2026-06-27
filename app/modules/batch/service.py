"""BMF business logic — batch creation from an approved formula, ticket
execution + step sign-off, and batch close (output lot, retained sample,
genealogy, and the QA-release hand-off)."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.core_.models import OutboxEvent
from app.modules.batch import models as M
from app.modules.formulation import models as FM
from app.modules.inventory.models import Lot, TraceabilityLink


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _get_order(session: Session, order_id: UUID, *, tenant_id: UUID) -> M.BatchOrder:
    o = session.get(M.BatchOrder, order_id)
    if o is None or o.tenant_id != tenant_id:
        raise NotFoundError("BatchOrder not found")
    return o


def _get_ticket(session: Session, ticket_id: UUID, *, tenant_id: UUID) -> M.BatchTicket:
    t = session.get(M.BatchTicket, ticket_id)
    if t is None or t.tenant_id != tenant_id:
        raise NotFoundError("BatchTicket not found")
    return t


def create_from_formula(session: Session, *, tenant_id: UUID, payload: dict) -> M.BatchOrder:
    """Create a batch order from an APPROVED formula revision. Rejects
    non-approved revisions — approval is what authorises manufacturing."""
    rev = session.get(FM.FormulaRevision, payload["formula_revision_id"])
    if rev is None or rev.tenant_id != tenant_id:
        raise NotFoundError("FormulaRevision not found")
    if rev.status != "APPROVED":
        raise ValueError(
            f"formula revision is {rev.status}; only APPROVED revisions can drive a batch"
        )
    master = session.get(FM.FormulaMaster, rev.formula_master_id)
    variant_id = master.product_variant_id if master else None

    order = M.BatchOrder(
        tenant_id=tenant_id,
        number=payload["number"],
        formula_revision_id=rev.id,
        product_variant_id=variant_id,
        target_qty=payload["target_qty"],
        target_uom_id=payload.get("target_uom_id") or rev.base_uom_id,
        source=payload.get("source", "REPLENISH"),
        sales_order_id=payload.get("sales_order_id"),
        equipment_label=payload.get("equipment_label"),
        status="PLANNED",
    )
    session.add(order)
    session.commit()
    return order


def release_order(session: Session, *, tenant_id: UUID, order_id: UUID) -> M.BatchOrder:
    o = _get_order(session, order_id, tenant_id=tenant_id)
    if o.status != "PLANNED":
        raise ValueError(f"order is {o.status}; only PLANNED can be released")
    o.status = "RELEASED"
    session.commit()
    return o


def start_ticket(session: Session, *, tenant_id: UUID, payload: dict) -> M.BatchTicket:
    order = _get_order(session, payload["batch_order_id"], tenant_id=tenant_id)
    ticket = M.BatchTicket(
        tenant_id=tenant_id,
        batch_order_id=order.id,
        status="IN_PROGRESS",
        started_at=_now(),
        notes=payload.get("notes"),
    )
    session.add(ticket)
    if order.status in ("PLANNED", "RELEASED"):
        order.status = "IN_PROGRESS"
    session.commit()
    return ticket


def sign_step(
    session: Session, *, tenant_id: UUID, step_id: UUID,
    user_id: UUID | None, result: str | None,
) -> M.BatchStepLog:
    step = session.get(M.BatchStepLog, step_id)
    if step is None or step.tenant_id != tenant_id:
        raise NotFoundError("BatchStepLog not found")
    step.signed_by_user_id = user_id
    step.signed_at = _now()
    if result is not None:
        step.result = result
    session.commit()
    return step


def close_batch(
    session: Session, *, tenant_id: UUID, order_id: UUID, payload: dict,
) -> M.BatchOrder:
    """Close a batch: materialise the output lot (in QUARANTINE pending QA),
    write raw-lot → output-lot genealogy, draw a retained sample, and open a
    QA-release record. The output lot is NOT shippable until QA approves it."""
    order = _get_order(session, order_id, tenant_id=tenant_id)
    if order.status in ("CLOSED", "CANCELLED"):
        raise ValueError(f"order already {order.status}")
    if order.product_variant_id is None:
        raise ValueError("batch order has no product variant; cannot create an output lot")

    today = date.today()
    shelf = payload.get("shelf_life_days")
    out_code = payload.get("output_lot_code") or f"LOT-{order.number}"
    output = Lot(
        tenant_id=tenant_id,
        code=out_code,
        product_variant_id=order.product_variant_id,
        is_quarantined=True,
        lot_status="QUARANTINE",
        manufactured_at=today,
        expiry_date=(today + timedelta(days=shelf)) if shelf else None,
        retest_date=(today + timedelta(days=shelf)) if shelf else None,
        attributes={"batch_order": order.number},
    )
    session.add(output)
    session.flush()

    # Genealogy: every distinct charged lot derives the output lot.
    charged_lots = session.execute(
        select(M.BatchMaterialCharge.lot_id)
        .join(M.BatchTicket, M.BatchTicket.id == M.BatchMaterialCharge.batch_ticket_id)
        .where(
            M.BatchMaterialCharge.tenant_id == tenant_id,
            M.BatchTicket.batch_order_id == order.id,
            M.BatchMaterialCharge.lot_id.isnot(None),
        )
    ).scalars().all()
    for src_lot in {lid for lid in charged_lots if lid is not None}:
        session.add(TraceabilityLink(
            tenant_id=tenant_id,
            from_lot_id=src_lot,
            to_lot_id=output.id,
            relation="DERIVED_FROM",
        ))

    # Retained sample drawn automatically on close.
    retained = M.RetainedSample(
        tenant_id=tenant_id,
        batch_order_id=order.id,
        code=f"RS-{order.number}",
        qty=payload.get("retained_sample_qty"),
        location_id=payload.get("output_location_id"),
        retain_until=(today + timedelta(days=shelf)) if shelf else None,
        status="STORED",
    )
    session.add(retained)

    order.output_lot_id = output.id
    order.actual_yield_qty = payload.get("actual_yield_qty")
    order.status = "COMPLETED"

    # Mark any open tickets complete.
    for t in session.execute(
        select(M.BatchTicket).where(
            M.BatchTicket.tenant_id == tenant_id,
            M.BatchTicket.batch_order_id == order.id,
            M.BatchTicket.status.in_(("OPEN", "IN_PROGRESS")),
        )
    ).scalars().all():
        t.status = "COMPLETED"
        t.finished_at = _now()

    # Hand off to QA — open a release record in QUARANTINE.
    from app.modules.qa_release import service as qar_service
    qar_service.open_release_for_batch(
        session, tenant_id=tenant_id, batch_order_id=order.id, lot_id=output.id,
    )

    session.add(OutboxEvent(
        tenant_id=tenant_id,
        event_type="batch.order.completed",
        aggregate_type="BatchOrder",
        aggregate_id=str(order.id),
        payload={"output_lot_id": str(output.id), "number": order.number},
    ))
    session.commit()
    return order


def get_genealogy(session: Session, *, tenant_id: UUID, order_id: UUID) -> dict:
    order = _get_order(session, order_id, tenant_id=tenant_id)
    inputs: list[dict] = []
    output_code = None
    if order.output_lot_id:
        out = session.get(Lot, order.output_lot_id)
        output_code = out.code if out else None
        links = session.execute(
            select(TraceabilityLink).where(
                TraceabilityLink.tenant_id == tenant_id,
                TraceabilityLink.to_lot_id == order.output_lot_id,
            )
        ).scalars().all()
        for link in links:
            src = session.get(Lot, link.from_lot_id)
            inputs.append({
                "lot_id": link.from_lot_id,
                "code": src.code if src else "",
                "relation": link.relation,
            })
    return {
        "batch_order_id": order.id,
        "output_lot_id": order.output_lot_id,
        "output_lot_code": output_code,
        "inputs": inputs,
    }
