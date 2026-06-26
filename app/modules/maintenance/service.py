"""Phase 2f Plant Maintenance services.

Three non-trivial flows:

1. ``schedule_preventive_work_orders`` walks active maintenance_plans
   whose next_due_date <= through_date and creates a SCHEDULED WO per
   plan if one isn't already pending. Idempotent.
2. ``post_breakdown`` reads a breakdown_event, reduces
   ``planning.pcm_capacity.available_minutes`` on the affected machine
   for the day(s) covering the expected downtime, and spawns a
   BREAKDOWN-kind work_order. The capacity reduction shows up in the
   PCM heatmap immediately and gets respected by the next MRP / PSM
   re-run.
3. ``consume_part`` posts a CONSUME inventory_txn against spare-parts
   stock at the location and stamps the part_usage row with the txn id
   for traceability.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as IM
from app.modules.inventory import service as inv_service
from app.modules.maintenance import models as M


def schedule_preventive_work_orders(
    session: Session,
    *,
    tenant_id: UUID,
    through_date: date,
    plant_id: UUID | None = None,
) -> dict:
    """Idempotent: a SCHEDULED WO already pointing at a given
    maintenance_plan won't be re-created."""
    plans = session.execute(
        select(M.MaintenancePlan).where(
            M.MaintenancePlan.tenant_id == tenant_id,
            M.MaintenancePlan.is_active.is_(True),
            M.MaintenancePlan.next_due_date.isnot(None),
            M.MaintenancePlan.next_due_date <= through_date,
        )
    ).scalars().all()

    work_orders_created = 0
    for plan in plans:
        # Skip if there's already a pending WO for this plan
        existing = session.execute(
            select(M.WorkOrder).where(
                M.WorkOrder.tenant_id == tenant_id,
                M.WorkOrder.maintenance_plan_id == plan.id,
                M.WorkOrder.status.in_(("DRAFT", "SCHEDULED", "IN_PROGRESS")),
            )
        ).scalar_one_or_none()
        if existing is not None:
            continue

        scheduled_start = datetime.combine(plan.next_due_date, datetime.min.time(), tzinfo=timezone.utc)
        scheduled_end = scheduled_start + timedelta(minutes=float(plan.duration_minutes or 60))
        wo_number = f"WO-PM-{plan.code}-{plan.next_due_date.isoformat()}"
        session.add(
            M.WorkOrder(
                tenant_id=tenant_id,
                number=wo_number,
                asset_id=plan.asset_id,
                kind="PREVENTIVE",
                maintenance_plan_id=plan.id,
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
                status="SCHEDULED",
                description=f"Preventive maintenance per plan {plan.code}",
            )
        )
        work_orders_created += 1
    session.commit()
    return {"work_orders_created": work_orders_created, "plans_examined": len(plans)}


def post_breakdown(session: Session, *, tenant_id: UUID, breakdown_event_id: UUID) -> dict:
    """Reduce PCM capacity on the affected machine for the days the
    breakdown straddles. Spawns a BREAKDOWN work_order. The capacity
    reduction is picked up by the next ``planning.pcm_service.heatmap``
    /``recompute_load`` and the next MRP / PSM re-run."""
    from app.modules.planning import models as PLM

    event = session.get(M.BreakdownEvent, breakdown_event_id)
    if event is None or event.tenant_id != tenant_id:
        raise NotFoundError("BreakdownEvent not found")
    asset = session.get(M.Asset, event.asset_id)
    if asset is None or asset.tenant_id != tenant_id:
        raise NotFoundError("Asset not found")

    minutes_to_subtract = event.expected_downtime_minutes or Decimal("0")
    occurred_day = event.occurred_at.date()
    end_day = (event.occurred_at + timedelta(minutes=float(minutes_to_subtract))).date()

    buckets_adjusted = 0
    if asset.work_center_id is not None and minutes_to_subtract > 0:
        # Find PCM buckets in the affected window for the work_center
        buckets = session.execute(
            select(PLM.PcmCapacity).where(
                PLM.PcmCapacity.tenant_id == tenant_id,
                PLM.PcmCapacity.work_center_id == asset.work_center_id,
                PLM.PcmCapacity.period_start >= occurred_day,
                PLM.PcmCapacity.period_start <= end_day,
            ).order_by(PLM.PcmCapacity.period_start)
        ).scalars().all()
        remaining = minutes_to_subtract
        for bucket in buckets:
            if remaining <= 0:
                break
            day_capacity = bucket.available_minutes or Decimal("0")
            cut = min(remaining, day_capacity)
            bucket.available_minutes = day_capacity - cut
            remaining -= cut
            buckets_adjusted += 1

    # Spawn a BREAKDOWN work order
    wo = M.WorkOrder(
        tenant_id=tenant_id,
        number=f"WO-BD-{event.number}",
        asset_id=asset.id,
        kind="BREAKDOWN",
        breakdown_event_id=event.id,
        scheduled_start=event.occurred_at,
        scheduled_end=event.occurred_at + timedelta(minutes=float(minutes_to_subtract)),
        status="SCHEDULED",
        description=f"Breakdown response — severity {event.severity}",
    )
    session.add(wo)
    session.flush()

    # Best-effort: trigger a replan request so the planner re-MRPs against
    # the reduced capacity (Phase 2c.7 + worker drain it asynchronously).
    try:
        from app.modules.planning import service as planning_service

        planning_service.request_replan(
            session,
            tenant_id=tenant_id,
            reason="maintenance.breakdown",
            source_event="maintenance.breakdown.posted",
            source_entity_id=str(event.id),
            run_now=False,
        )
    except Exception:
        pass

    session.commit()
    return {
        "breakdown_event_id": event.id,
        "pcm_capacity_buckets_adjusted": buckets_adjusted,
        "work_order_id": wo.id,
        "minutes_subtracted": minutes_to_subtract,
    }


def consume_part(session: Session, *, tenant_id: UUID, part_usage_id: UUID) -> dict:
    """Post a CONSUME inventory_txn for the part, reducing balance at
    the location, and stamp the part_usage row with the txn id."""
    pu = session.get(M.PartUsage, part_usage_id)
    if pu is None or pu.tenant_id != tenant_id:
        raise NotFoundError("PartUsage not found")
    if pu.inventory_txn_id is not None:
        raise ValueError("part already consumed")
    if pu.location_id is None:
        raise ValueError("part_usage requires location_id to consume from")

    txn = IM.InventoryTxn(
        tenant_id=tenant_id,
        kind="CONSUME",
        product_variant_id=pu.product_variant_id,
        location_id=pu.location_id,
        qty_primary=pu.qty,
        primary_uom_id=pu.uom_id,
        reference_type="MAINT_WO",
        reference_id=str(pu.work_order_id),
    )
    session.add(txn)
    session.flush()

    inv_service._apply_balance(  # noqa: SLF001
        session,
        tenant_id=tenant_id,
        variant_id=pu.product_variant_id,
        lot_id=None,
        location_id=pu.location_id,
        primary_uom_id=pu.uom_id,
        delta_primary=-pu.qty,
        delta_weight=Decimal("0"),
        delta_length=Decimal("0"),
        delta_pieces=Decimal("0"),
    )

    pu.inventory_txn_id = txn.id

    # Phase 2h: post finance journal (DR Repair-expense, CR Inventory).
    # Amount placeholder = qty × 1.0 until Phase 1i actual unit-cost
    # lookup is wired (same pattern as production WIP posting).
    try:
        from datetime import date as _date

        from app.modules.finance import service as finance_service

        amount = (pu.qty or Decimal("0")) * Decimal("1.0")
        if amount > 0:
            finance_service.post_part_consumed(
                session,
                tenant_id=tenant_id,
                entry_date=_date.today(),
                work_order_id=pu.work_order_id,
                amount=amount,
            )
    except Exception:
        pass

    session.commit()
    return {"part_usage_id": pu.id, "inventory_txn_id": txn.id}
