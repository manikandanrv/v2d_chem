"""Phase 2d PCM (Production Capacity Planning) services.

Naming note: internally renamed from "MCM" (Datatex's Machine Capacity
Management) to PCM. The mechanics are unchanged.

Behavior summary:

- ``seed_capacity`` populates daily buckets per work-center for the next
  N days; idempotent — re-seeding overrides ``available_minutes`` and
  ``mode`` but preserves the FK identity of the row.
- ``recompute_load`` re-derives ``committed_minutes`` and
  ``planned_minutes`` from production_order + material_plan rows by
  walking the routing operations.
- ``heatmap`` returns a (work_center × date) matrix with utilization
  percentages and overload minutes per cell.
- ``overloads`` / ``slack`` are the two pivots most planners want.
- ``balance_multi_plant`` picks the plant whose work centers have the
  most aggregate slack across the variant's resolved routing — the
  simplest reasonable load balancer for Phase 2d. ILP/MILP comes later.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.modules.base import models as BM
from app.modules.base.service import NotFoundError
from app.modules.master import models as MM
from app.modules.master import service as master_service
from app.modules.planning import models as M
from app.modules.production import models as PRDM


def _routing_ops_minutes(
    session: Session, *, tenant_id: UUID, routing_id: UUID, qty: Decimal
) -> dict[UUID, Decimal]:
    """Return ``{work_center_id: minutes}`` for the given routing + qty.
    Sums setup + run_minutes_per_uom × qty per operation. Operations
    without a work_center are silently skipped (no capacity to charge)."""
    ops = session.execute(
        select(MM.RoutingOperation).where(
            MM.RoutingOperation.tenant_id == tenant_id,
            MM.RoutingOperation.routing_id == routing_id,
        )
    ).scalars().all()
    out: dict[UUID, Decimal] = {}
    for op in ops:
        if op.work_center_id is None:
            continue
        minutes = (op.setup_minutes or Decimal("0")) + (
            (op.run_minutes_per_uom or Decimal("0")) * qty
        )
        out[op.work_center_id] = out.get(op.work_center_id, Decimal("0")) + minutes
    return out


def seed_capacity(
    session: Session,
    *,
    tenant_id: UUID,
    work_center_id: UUID,
    from_date: date,
    days: int,
    available_minutes_per_day: Decimal,
    mode: str = "FINITE",
) -> dict:
    """Idempotent seed of daily buckets. Existing rows for the same
    ``(work_center, period_start)`` are updated with the new
    available_minutes + mode but committed/planned are preserved."""
    wc = session.get(BM.WorkCenter, work_center_id)
    if wc is None or wc.tenant_id != tenant_id:
        raise NotFoundError("WorkCenter not found")

    created = 0
    updated = 0
    for i in range(days):
        d = from_date + timedelta(days=i)
        existing = session.execute(
            select(M.PcmCapacity).where(
                M.PcmCapacity.tenant_id == tenant_id,
                M.PcmCapacity.work_center_id == work_center_id,
                M.PcmCapacity.period_start == d,
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                M.PcmCapacity(
                    tenant_id=tenant_id,
                    work_center_id=work_center_id,
                    period_start=d,
                    period_end=d,
                    available_minutes=available_minutes_per_day,
                    committed_minutes=Decimal("0"),
                    planned_minutes=Decimal("0"),
                    mode=mode,
                )
            )
            created += 1
        else:
            existing.available_minutes = available_minutes_per_day
            existing.mode = mode
            updated += 1
    session.commit()
    return {
        "work_center_id": work_center_id,
        "buckets_created": created,
        "buckets_updated": updated,
    }


def recompute_load(
    session: Session,
    *,
    tenant_id: UUID,
    plant_id: UUID | None = None,
    days_ahead: int = 30,
) -> dict:
    """Reset committed + planned minutes and re-walk the source data.

    Committed = sum from production_order rows in RELEASED / IN_PROGRESS,
    distributed onto ``planned_start`` (or today if missing).
    Planned   = sum from material_plan rows in PROPOSED / FIRMED with
    a resolvable routing, distributed onto ``needed_by`` (or today)."""
    today = date.today()
    horizon_end = today + timedelta(days=days_ahead)

    # Find candidate work centers: those with capacity buckets in range.
    cap_q = select(M.PcmCapacity).where(
        M.PcmCapacity.tenant_id == tenant_id,
        M.PcmCapacity.period_start >= today,
        M.PcmCapacity.period_start <= horizon_end,
    )
    if plant_id is not None:
        cap_q = cap_q.join(BM.WorkCenter, BM.WorkCenter.id == M.PcmCapacity.work_center_id).where(
            BM.WorkCenter.plant_id == plant_id
        )
    buckets = session.execute(cap_q).scalars().all()
    by_key: dict[tuple[UUID, date], M.PcmCapacity] = {
        (b.work_center_id, b.period_start): b for b in buckets
    }
    if not by_key:
        return {"days_ahead": days_ahead, "work_centers_touched": 0, "buckets_updated": 0}

    # Reset all buckets in range.
    bucket_ids = [b.id for b in buckets]
    session.execute(
        update(M.PcmCapacity)
        .where(
            M.PcmCapacity.tenant_id == tenant_id,
            M.PcmCapacity.id.in_(bucket_ids),
        )
        .values(committed_minutes=Decimal("0"), planned_minutes=Decimal("0"))
    )
    session.flush()

    touched_wcs: set[UUID] = set()

    def _add_minutes(field: str, key: tuple[UUID, date], minutes: Decimal):
        bucket = by_key.get(key)
        if bucket is None:
            return
        if field == "committed_minutes":
            bucket.committed_minutes = (bucket.committed_minutes or Decimal("0")) + minutes
        else:
            bucket.planned_minutes = (bucket.planned_minutes or Decimal("0")) + minutes
        touched_wcs.add(key[0])

    # Committed: production_order rows that are live.
    pos = session.execute(
        select(PRDM.ProductionOrder).where(
            PRDM.ProductionOrder.tenant_id == tenant_id,
            PRDM.ProductionOrder.status.in_(("RELEASED", "IN_PROGRESS")),
            PRDM.ProductionOrder.routing_id.isnot(None),
        )
    ).scalars().all()
    for po in pos:
        if plant_id is not None and po.plant_id != plant_id:
            continue
        load_day = po.planned_start or today
        if load_day < today:
            load_day = today
        if load_day > horizon_end:
            continue
        wc_minutes = _routing_ops_minutes(
            session, tenant_id=tenant_id, routing_id=po.routing_id, qty=po.qty_planned
        )
        for wc_id, minutes in wc_minutes.items():
            _add_minutes("committed_minutes", (wc_id, load_day), minutes)

    # Planned: material_plan PROPOSED+FIRMED with a resolvable routing.
    plans = session.execute(
        select(M.MaterialPlan).where(
            M.MaterialPlan.tenant_id == tenant_id,
            M.MaterialPlan.kind == "PRODUCE",
            M.MaterialPlan.status.in_(("PROPOSED", "FIRMED")),
        )
    ).scalars().all()
    for plan in plans:
        if plant_id is not None and plan.plant_id is not None and plan.plant_id != plant_id:
            continue
        try:
            routing = master_service.resolve_routing(
                session, tenant_id=tenant_id, product_variant_id=plan.product_variant_id
            )
        except NotFoundError:
            continue
        load_day = plan.needed_by or today
        if load_day < today:
            load_day = today
        if load_day > horizon_end:
            continue
        wc_minutes = _routing_ops_minutes(
            session, tenant_id=tenant_id, routing_id=routing.id, qty=plan.qty
        )
        for wc_id, minutes in wc_minutes.items():
            _add_minutes("planned_minutes", (wc_id, load_day), minutes)

    session.commit()
    return {
        "days_ahead": days_ahead,
        "work_centers_touched": len(touched_wcs),
        "buckets_updated": len(buckets),
    }


def heatmap(
    session: Session, *, tenant_id: UUID, plant_id: UUID | None = None, days_ahead: int = 14
) -> dict:
    today = date.today()
    horizon_end = today + timedelta(days=days_ahead)

    q = (
        select(M.PcmCapacity, BM.WorkCenter)
        .join(BM.WorkCenter, BM.WorkCenter.id == M.PcmCapacity.work_center_id)
        .where(
            M.PcmCapacity.tenant_id == tenant_id,
            M.PcmCapacity.period_start >= today,
            M.PcmCapacity.period_start <= horizon_end,
        )
        .order_by(BM.WorkCenter.code, M.PcmCapacity.period_start)
    )
    if plant_id is not None:
        q = q.where(BM.WorkCenter.plant_id == plant_id)

    rows: dict[UUID, dict] = {}
    for cap, wc in session.execute(q).all():
        committed = cap.committed_minutes or Decimal("0")
        planned = cap.planned_minutes or Decimal("0")
        avail = cap.available_minutes or Decimal("0")
        loaded = committed + planned
        utilization = (loaded / avail * Decimal("100")) if avail > 0 else Decimal("0")
        overload = max(loaded - avail, Decimal("0"))
        cell = {
            "period_start": cap.period_start,
            "available_minutes": avail,
            "committed_minutes": committed,
            "planned_minutes": planned,
            "utilization_pct": utilization,
            "overload_minutes": overload,
        }
        if wc.id not in rows:
            rows[wc.id] = {
                "work_center_id": wc.id,
                "work_center_code": wc.code,
                "plant_id": wc.plant_id,
                "mode": cap.mode,
                "cells": [],
            }
        rows[wc.id]["cells"].append(cell)
    return {
        "plant_id": plant_id,
        "days_ahead": days_ahead,
        "rows": list(rows.values()),
    }


def overloads(
    session: Session, *, tenant_id: UUID, plant_id: UUID | None = None, days_ahead: int = 30
) -> dict:
    today = date.today()
    horizon_end = today + timedelta(days=days_ahead)

    q = (
        select(M.PcmCapacity, BM.WorkCenter)
        .join(BM.WorkCenter, BM.WorkCenter.id == M.PcmCapacity.work_center_id)
        .where(
            M.PcmCapacity.tenant_id == tenant_id,
            M.PcmCapacity.period_start >= today,
            M.PcmCapacity.period_start <= horizon_end,
            M.PcmCapacity.mode == "FINITE",
        )
    )
    if plant_id is not None:
        q = q.where(BM.WorkCenter.plant_id == plant_id)

    out: list[dict] = []
    for cap, wc in session.execute(q).all():
        loaded = (cap.committed_minutes or Decimal("0")) + (cap.planned_minutes or Decimal("0"))
        if loaded > (cap.available_minutes or Decimal("0")):
            out.append(
                {
                    "work_center_id": wc.id,
                    "work_center_code": wc.code,
                    "period_start": cap.period_start,
                    "overload_minutes": loaded - (cap.available_minutes or Decimal("0")),
                    "available_minutes": cap.available_minutes or Decimal("0"),
                    "committed_minutes": cap.committed_minutes or Decimal("0"),
                    "planned_minutes": cap.planned_minutes or Decimal("0"),
                }
            )
    return {"plant_id": plant_id, "entries": out}


def slack(
    session: Session, *, tenant_id: UUID, plant_id: UUID | None = None, days_ahead: int = 30
) -> dict:
    today = date.today()
    horizon_end = today + timedelta(days=days_ahead)

    q = (
        select(M.PcmCapacity, BM.WorkCenter)
        .join(BM.WorkCenter, BM.WorkCenter.id == M.PcmCapacity.work_center_id)
        .where(
            M.PcmCapacity.tenant_id == tenant_id,
            M.PcmCapacity.period_start >= today,
            M.PcmCapacity.period_start <= horizon_end,
        )
    )
    if plant_id is not None:
        q = q.where(BM.WorkCenter.plant_id == plant_id)

    out: list[dict] = []
    for cap, wc in session.execute(q).all():
        loaded = (cap.committed_minutes or Decimal("0")) + (cap.planned_minutes or Decimal("0"))
        slack_min = (cap.available_minutes or Decimal("0")) - loaded
        if slack_min <= 0:
            continue  # don't report negatives here; that's the overloads view
        out.append(
            {
                "work_center_id": wc.id,
                "work_center_code": wc.code,
                "period_start": cap.period_start,
                "slack_minutes": slack_min,
            }
        )
    return {"plant_id": plant_id, "entries": out}


def balance_multi_plant(
    session: Session,
    *,
    tenant_id: UUID,
    product_variant_id: UUID,
    qty: Decimal,
    needed_by: date | None = None,
) -> dict:
    """Pick the plant whose work centers have the most aggregate slack
    over the load this variant + qty would impose. Returns per-plant
    scores and the chosen plant.

    Resolution path: variant -> resolve_routing -> sum routing op
    minutes per work_center -> for each plant that has all those work
    centers, sum (slack - required) on the relevant date bucket. Plant
    with the highest non-negative aggregate slack wins; ties broken by
    plant code."""
    try:
        routing = master_service.resolve_routing(
            session, tenant_id=tenant_id, product_variant_id=product_variant_id
        )
    except NotFoundError:
        return {
            "chosen_plant_id": None,
            "reasoning": "no routing resolves for this variant",
            "scores": [],
        }

    today = date.today()
    target_day = needed_by or today
    if target_day < today:
        target_day = today

    # Required minutes per process_family (so we can compare across plants
    # whose work-centers share family).
    ops = session.execute(
        select(MM.RoutingOperation).where(
            MM.RoutingOperation.tenant_id == tenant_id,
            MM.RoutingOperation.routing_id == routing.id,
        )
    ).scalars().all()
    family_minutes: dict[str, Decimal] = {}
    total_required = Decimal("0")
    for op in ops:
        m = (op.setup_minutes or Decimal("0")) + (
            (op.run_minutes_per_uom or Decimal("0")) * qty
        )
        family_minutes[op.process_family] = family_minutes.get(op.process_family, Decimal("0")) + m
        total_required += m

    if not family_minutes:
        return {
            "chosen_plant_id": None,
            "reasoning": "routing has no work-centered operations",
            "scores": [],
        }

    plants = session.execute(
        select(BM.Plant).where(BM.Plant.tenant_id == tenant_id)
    ).scalars().all()

    scores: list[dict] = []
    for plant in plants:
        plant_wcs = session.execute(
            select(BM.WorkCenter).where(
                BM.WorkCenter.tenant_id == tenant_id,
                BM.WorkCenter.plant_id == plant.id,
            )
        ).scalars().all()
        if not plant_wcs:
            continue
        # Aggregate slack on target_day across the WCs whose
        # process_family matches what the routing needs.
        wc_by_family: dict[str, list[BM.WorkCenter]] = {}
        for wc in plant_wcs:
            wc_by_family.setdefault(wc.process_family, []).append(wc)
        feasible = True
        agg_slack = Decimal("0")
        for fam, needed in family_minutes.items():
            cands = wc_by_family.get(fam, [])
            if not cands:
                feasible = False
                break
            # sum slack across all WCs in this family on target_day
            cap_rows = session.execute(
                select(M.PcmCapacity).where(
                    M.PcmCapacity.tenant_id == tenant_id,
                    M.PcmCapacity.work_center_id.in_([c.id for c in cands]),
                    M.PcmCapacity.period_start == target_day,
                )
            ).scalars().all()
            family_slack = Decimal("0")
            for cap in cap_rows:
                loaded = (cap.committed_minutes or Decimal("0")) + (
                    cap.planned_minutes or Decimal("0")
                )
                family_slack += (cap.available_minutes or Decimal("0")) - loaded
            agg_slack += family_slack - needed
            if family_slack < needed:
                feasible = False
        scores.append(
            {
                "plant_id": plant.id,
                "plant_code": plant.code,
                "aggregate_slack_minutes": agg_slack,
                "required_minutes": total_required,
                "feasible": feasible,
            }
        )

    feasible_scores = [s for s in scores if s["feasible"]]
    chosen = None
    reasoning = "no plant has sufficient capacity for the required minutes"
    if feasible_scores:
        chosen = sorted(
            feasible_scores,
            key=lambda s: (-s["aggregate_slack_minutes"], s["plant_code"]),
        )[0]
        reasoning = (
            f"plant {chosen['plant_code']} has highest aggregate slack "
            f"{chosen['aggregate_slack_minutes']} on {target_day.isoformat()}"
        )
    elif scores:
        # fall back: best of the infeasible ones (highest slack even if negative)
        best = sorted(
            scores, key=lambda s: (-s["aggregate_slack_minutes"], s["plant_code"])
        )[0]
        reasoning = (
            f"all plants overloaded on {target_day.isoformat()}; "
            f"least-bad is {best['plant_code']} "
            f"(aggregate_slack={best['aggregate_slack_minutes']})"
        )
    return {
        "chosen_plant_id": chosen["plant_id"] if chosen else None,
        "reasoning": reasoning,
        "scores": scores,
    }
