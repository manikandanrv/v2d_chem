"""Phase 1g services.

``run_mrp`` is the planning brain. Steps:

1. Truncate prior PROPOSED demand_bucket + material_plan rows so reruns are
   idempotent.
2. Aggregate demand: open sales_order_line.qty_ordered (qty_shipped reduces
   it) + active forecast rows whose period intersects the horizon.
3. For each (variant, plant, period) bucket, write a DemandBucket row.
4. Net against current inventory_balance (sum across locations).
5. Where shortage > 0, create a PROPOSED MaterialPlan. Variants with a
   resolvable BOM -> PRODUCE; otherwise PURCHASE.
6. For PRODUCE plans, recursively explode bom_lines so component shortages
   become their own PRODUCE/PURCHASE plans (one level per recursion call,
   bounded by ``max_explosion_depth``).

``compute_atp`` returns the earliest feasible date for a request:
- on_hand >= qty -> requested_date is feasible.
- otherwise the latest needed_by across the relevant plans is the promise.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as IM
from app.modules.master import models as MM
from app.modules.master import service as master_service
from app.modules.planning import models as M
from app.modules.sales import models as SM


MAX_EXPLOSION_DEPTH = 6

# Default weights when no DemandWeightPolicy is ACTIVE for the tenant.
# Tier-aware keys for customer schedules let a single record carry the
# right confidence without needing 3 separate fields per source.
DEFAULT_DEMAND_WEIGHTS: dict[str, Decimal] = {
    "SALES_ORDER": Decimal("1.0"),
    "CUSTOMER_SCHEDULE_FIRM": Decimal("1.0"),
    "CUSTOMER_SCHEDULE_FORECAST": Decimal("0.7"),
    "CUSTOMER_SCHEDULE_TENTATIVE": Decimal("0.3"),
    "QUOTE": Decimal("0.5"),
    "INQUIRY": Decimal("0.3"),  # used as fallback when customer.win_rate is null
    "FORECAST": Decimal("1.0"),
}


def _resolve_strategy(session: Session, *, tenant_id: UUID, variant_id: UUID) -> str:
    """Return the planning strategy for a variant. Precedence:
    Style override -> ProductVariant override -> Product default. Returns
    ``MTO`` as the implicit default if nothing is set."""
    variant = session.get(MM.ProductVariant, variant_id)
    if variant is None or variant.tenant_id != tenant_id:
        return "MTO"
    if getattr(variant, "planning_strategy_override", None):
        return variant.planning_strategy_override

    style_sku = session.execute(
        select(MM.StyleSku).where(
            MM.StyleSku.tenant_id == tenant_id,
            MM.StyleSku.product_variant_id == variant_id,
        )
    ).scalar_one_or_none()
    if style_sku is not None:
        style = session.get(MM.Style, style_sku.style_id)
        if style is not None and style.tenant_id == tenant_id and getattr(style, "planning_strategy_override", None):
            return style.planning_strategy_override

    product = session.get(MM.Product, variant.product_id)
    if product is None or product.tenant_id != tenant_id:
        return "MTO"
    return getattr(product, "planning_strategy", "MTO") or "MTO"


def _on_hand(session: Session, *, tenant_id: UUID, variant_id: UUID) -> Decimal:
    total = session.execute(
        select(func.coalesce(func.sum(IM.InventoryBalance.qty_primary), 0)).where(
            IM.InventoryBalance.tenant_id == tenant_id,
            IM.InventoryBalance.product_variant_id == variant_id,
        )
    ).scalar()
    return Decimal(total or 0)


def _effective_on_hand(session: Session, *, tenant_id: UUID, variant_id: UUID) -> Decimal:
    """On-hand minus the variant's ``safety_stock`` (Phase 2c.5). Safety
    stock is treated as an unavailable buffer the planner shouldn't dip
    into — net demand = total demand - (on_hand - safety_stock)."""
    on_hand = _on_hand(session, tenant_id=tenant_id, variant_id=variant_id)
    variant = session.get(MM.ProductVariant, variant_id)
    if variant is None or variant.tenant_id != tenant_id:
        return on_hand
    ss = getattr(variant, "safety_stock", None) or Decimal("0")
    return max(on_hand - ss, Decimal("0"))


def _round_to_lot(qty: Decimal, *, min_qty: Decimal | None, multiple: Decimal | None) -> Decimal:
    """Round ``qty`` up to the next ``multiple`` and apply ``min_qty`` floor.
    Returns ``qty`` unchanged if neither rule is set."""
    out = qty
    if multiple is not None and multiple > 0:
        # Ceiling division by multiple
        n = (out / multiple).quantize(Decimal("1"), rounding=__import__("decimal").ROUND_CEILING)
        out = n * multiple
    if min_qty is not None and min_qty > 0 and out < min_qty:
        out = min_qty
    return out


def _open_so_demand(session: Session, *, tenant_id: UUID) -> list[tuple[UUID, UUID | None, date | None, Decimal, UUID, str]]:
    rows = session.execute(
        select(
            SM.SalesOrderLine.product_variant_id,
            SM.SalesOrder.plant_id,
            SM.SalesOrder.requested_delivery,
            SM.SalesOrderLine.qty_ordered,
            SM.SalesOrderLine.qty_shipped,
            SM.SalesOrderLine.uom_id,
            SM.SalesOrder.id,
        ).join(SM.SalesOrder, SM.SalesOrder.id == SM.SalesOrderLine.sales_order_id).where(
            SM.SalesOrderLine.tenant_id == tenant_id,
            SM.SalesOrder.status.in_(("CONFIRMED", "IN_PROGRESS")),
        )
    ).all()
    out = []
    for variant_id, plant_id, req_date, ord_qty, shipped, uom_id, so_id in rows:
        net = (ord_qty or Decimal("0")) - (shipped or Decimal("0"))
        if net > 0:
            out.append((variant_id, plant_id, req_date, net, uom_id, str(so_id)))
    return out


def _active_forecast_demand(
    session: Session, *, tenant_id: UUID, horizon_end: date
) -> list[tuple[UUID, UUID | None, date | None, Decimal, UUID, str]]:
    rows = session.execute(
        select(M.Forecast).where(
            M.Forecast.tenant_id == tenant_id,
            M.Forecast.status == "ACTIVE",
            M.Forecast.period_start <= horizon_end,
        )
    ).scalars().all()
    return [
        (f.product_variant_id, f.plant_id, f.period_end, f.qty, f.uom_id, str(f.id))
        for f in rows
    ]


def _active_weight_policy(session: Session, *, tenant_id: UUID) -> dict[str, Decimal]:
    """Return the tenant's ACTIVE DemandWeightPolicy weights overlaid on
    DEFAULT_DEMAND_WEIGHTS, so a tenant only has to override the keys
    they want to change."""
    row = session.execute(
        select(M.DemandWeightPolicy).where(
            M.DemandWeightPolicy.tenant_id == tenant_id,
            M.DemandWeightPolicy.is_active.is_(True),
        )
    ).scalar_one_or_none()
    weights = {**DEFAULT_DEMAND_WEIGHTS}
    if row and isinstance(row.weights, dict):
        for k, v in row.weights.items():
            try:
                weights[k] = Decimal(str(v))
            except Exception:
                continue
    return weights


def _customer_schedule_demand(
    session: Session, *, tenant_id: UUID, horizon_end: date, weights: dict[str, Decimal]
) -> list[tuple[UUID, UUID | None, date | None, Decimal, UUID, str, str]]:
    """Pull bucket rows from ACTIVE customer schedules whose period
    overlaps the horizon. Returns 7-tuples with the source-key string
    appended so the caller can apply the correct tier weight."""
    from app.modules.sales import models as SLM

    rows = session.execute(
        select(SLM.CustomerScheduleBucket, SLM.CustomerSchedule).join(
            SLM.CustomerSchedule,
            SLM.CustomerSchedule.id == SLM.CustomerScheduleBucket.customer_schedule_id,
        ).where(
            SLM.CustomerScheduleBucket.tenant_id == tenant_id,
            SLM.CustomerSchedule.status == "ACTIVE",
            SLM.CustomerScheduleBucket.period_start <= horizon_end,
        )
    ).all()
    out: list[tuple] = []
    for bucket, sched in rows:
        if sched.product_variant_id is None:
            # Style-bound schedules are out-of-scope for the variant-level
            # MRP path here; Phase 2c.4+ will explode style-level schedules
            # into their style_sku rows. For 2c.3 we skip them safely.
            continue
        net_qty = (bucket.qty or Decimal("0")) - (bucket.consumed_qty or Decimal("0"))
        if net_qty <= 0:
            continue
        weight_key = f"CUSTOMER_SCHEDULE_{bucket.tier}"
        weight = weights.get(weight_key, Decimal("0"))
        weighted = net_qty * weight
        if weighted <= 0:
            continue
        out.append(
            (
                sched.product_variant_id,
                None,  # plant_id - schedules are usually plant-agnostic
                bucket.delivery_date or bucket.period_end,
                weighted,
                bucket.uom_id,
                str(bucket.id),
                weight_key,
            )
        )
    return out


def _inquiry_demand(
    session: Session, *, tenant_id: UUID, horizon_end: date, weights: dict[str, Decimal]
) -> list[tuple[UUID, UUID | None, date | None, Decimal, UUID, str, str]]:
    """Active sales.inquiry rows with a product_variant_id and qty,
    weighted by inquiry.probability_pct or the customer's win-rate
    fallback or the policy default."""
    from app.modules.base import models as BM
    from app.modules.sales import models as SLM

    rows = session.execute(
        select(SLM.Inquiry, BM.Customer).join(
            BM.Customer, BM.Customer.id == SLM.Inquiry.customer_id
        ).where(
            SLM.Inquiry.tenant_id == tenant_id,
            SLM.Inquiry.status.in_(("NEW", "QUOTED")),
            SLM.Inquiry.product_variant_id.isnot(None),
            SLM.Inquiry.expected_qty.isnot(None),
        )
    ).all()
    today = date.today()
    out: list[tuple] = []
    for inquiry, customer in rows:
        if inquiry.expires_at and inquiry.expires_at < today:
            continue
        if inquiry.target_delivery and inquiry.target_delivery > horizon_end:
            continue
        if inquiry.probability_pct is not None:
            prob = (Decimal(str(inquiry.probability_pct)) / Decimal("100"))
        elif customer.default_win_rate_pct is not None:
            prob = (Decimal(str(customer.default_win_rate_pct)) / Decimal("100"))
        else:
            prob = weights.get("INQUIRY", Decimal("0.3"))
        weighted = (inquiry.expected_qty or Decimal("0")) * prob
        if weighted <= 0:
            continue
        out.append(
            (
                inquiry.product_variant_id,
                None,
                inquiry.target_delivery,
                weighted,
                inquiry.expected_uom_id,
                str(inquiry.id),
                "INQUIRY",
            )
        )
    return out


def _quote_demand(
    session: Session, *, tenant_id: UUID, horizon_end: date, weights: dict[str, Decimal]
) -> list[tuple[UUID, UUID | None, date | None, Decimal, UUID, str, str]]:
    """SENT quotes contribute weighted demand based on the policy weight.
    Reads quote -> sales_order_line if a quote was already converted to
    avoid double-counting (a quote covered by a confirmed SO is no
    longer demand on its own)."""
    from app.modules.sales import models as SLM

    quotes = session.execute(
        select(SLM.Quote).where(
            SLM.Quote.tenant_id == tenant_id,
            SLM.Quote.status == "SENT",
        )
    ).scalars().all()
    if not quotes:
        return []

    # If a confirmed/in_progress SO references this quote_id, treat the
    # quote as covered (no contribution).
    so_quote_ids = {
        so.quote_id
        for so in session.execute(
            select(SLM.SalesOrder).where(
                SLM.SalesOrder.tenant_id == tenant_id,
                SLM.SalesOrder.status.in_(("CONFIRMED", "IN_PROGRESS")),
                SLM.SalesOrder.quote_id.isnot(None),
            )
        ).scalars().all()
    }

    weight = weights.get("QUOTE", Decimal("0"))
    if weight <= 0:
        return []

    out: list[tuple] = []
    for q in quotes:
        if q.id in so_quote_ids:
            continue
        if q.valid_until and q.valid_until > horizon_end:
            # Beyond horizon -> ignore for this MRP run
            continue
        # We don't yet have a quote_line table; the quote header carries
        # total_amount but no per-variant breakdown. Until quote_line
        # exists (Phase 2 enhancement), we skip header-only quotes from
        # MRP demand input. Document this gap here.
        continue
    return out


def _has_bom(session: Session, *, tenant_id: UUID, variant_id: UUID) -> bool:
    try:
        master_service.resolve_bom(session, tenant_id=tenant_id, product_variant_id=variant_id)
        return True
    except NotFoundError:
        return False


def _bom_lines_for(session: Session, *, tenant_id: UUID, variant_id: UUID) -> list[MM.BomLine]:
    try:
        bom = master_service.resolve_bom(session, tenant_id=tenant_id, product_variant_id=variant_id)
    except NotFoundError:
        return []
    return session.execute(
        select(MM.BomLine).where(
            MM.BomLine.tenant_id == tenant_id,
            MM.BomLine.bom_id == bom.id,
        ).order_by(MM.BomLine.sequence)
    ).scalars().all()


def run_mrp(session: Session, *, tenant_id: UUID, horizon_days: int = 60, plant_id: UUID | None = None) -> dict:
    today = date.today()
    horizon_end = today + timedelta(days=horizon_days)

    session.execute(
        delete(M.MaterialPlan).where(
            M.MaterialPlan.tenant_id == tenant_id,
            M.MaterialPlan.status == "PROPOSED",
        )
    )
    session.execute(delete(M.DemandBucket).where(M.DemandBucket.tenant_id == tenant_id))

    weights = _active_weight_policy(session, tenant_id=tenant_id)

    # Phase 2c.3: collect demand from 6 sources. Each entry carries the
    # source kind so per-variant strategy filtering can decide whether to
    # admit it. Hard sources (SO, schedule FIRM tier) are unweighted at
    # collection time; soft sources are pre-weighted (qty already reduced
    # by probability or tier weight) so the aggregator just sums them.
    so_demand = _open_so_demand(session, tenant_id=tenant_id)
    fc_demand = _active_forecast_demand(session, tenant_id=tenant_id, horizon_end=horizon_end)
    cs_demand = _customer_schedule_demand(
        session, tenant_id=tenant_id, horizon_end=horizon_end, weights=weights
    )
    inq_demand = _inquiry_demand(
        session, tenant_id=tenant_id, horizon_end=horizon_end, weights=weights
    )
    qt_demand = _quote_demand(
        session, tenant_id=tenant_id, horizon_end=horizon_end, weights=weights
    )

    bucket_count = 0
    plans: list[M.MaterialPlan] = []
    aggregated: dict[tuple[UUID, UUID | None], tuple[Decimal, date | None, UUID]] = {}

    def _admit(source_label: str, soft: bool):
        """Closure that returns a per-variant filter respecting the
        product strategy. Hard sources are admitted for MTO/MTS/ATO and
        rejected for ETO; soft sources (forecast/schedule/inquiry/quote)
        only apply to MTS today."""
        def f(strategy: str) -> bool:
            if strategy == "ETO":
                return False
            if soft and strategy in ("MTO", "ATO"):
                return False
            return True
        return f

    streams = [
        (so_demand, "SALES_ORDER", _admit("SALES_ORDER", soft=False)),
        (fc_demand, "FORECAST", _admit("FORECAST", soft=True)),
        (inq_demand, "INQUIRY", _admit("INQUIRY", soft=True)),
        (qt_demand, "QUOTE", _admit("QUOTE", soft=True)),
        (cs_demand, "CUSTOMER_SCHEDULE", _admit("CUSTOMER_SCHEDULE", soft=False)),
    ]

    for stream, default_label, admit in streams:
        for tup in stream:
            # Streams may be 6-tuples (so/fc) or 7-tuples (cs/inq/qt with
            # explicit weight_key). Normalize.
            if len(tup) == 7:
                variant_id, p_id, period_end, qty, uom_id, ref, _wk = tup
            else:
                variant_id, p_id, period_end, qty, uom_id, ref = tup
            if plant_id is not None and p_id is not None and p_id != plant_id:
                continue
            if uom_id is None:
                continue  # rare: an inquiry with no expected_uom_id; skip
            strategy = _resolve_strategy(session, tenant_id=tenant_id, variant_id=variant_id)
            if not admit(strategy):
                continue

            session.add(
                M.DemandBucket(
                    tenant_id=tenant_id,
                    product_variant_id=variant_id,
                    plant_id=p_id,
                    period_start=today,
                    period_end=period_end or horizon_end,
                    qty=qty,
                    uom_id=uom_id,
                    source=default_label,
                    source_ref=ref,
                )
            )
            bucket_count += 1

            key = (variant_id, p_id)
            prev = aggregated.get(key)
            if prev is None:
                aggregated[key] = (qty, period_end, uom_id)
            else:
                prev_qty, prev_end, prev_uom = prev
                new_end = (
                    period_end
                    if (prev_end is None or (period_end and period_end < prev_end))
                    else prev_end
                )
                aggregated[key] = (prev_qty + qty, new_end, prev_uom)
    session.flush()

    for (variant_id, p_id), (qty, period_end, uom_id) in aggregated.items():
        on_hand = _effective_on_hand(session, tenant_id=tenant_id, variant_id=variant_id)
        shortage = qty - on_hand
        if shortage <= 0:
            continue
        plan = _create_plan(
            session,
            tenant_id=tenant_id,
            variant_id=variant_id,
            qty=shortage,
            uom_id=uom_id,
            plant_id=p_id,
            needed_by=period_end,
            parent_plan_id=None,
        )
        plans.append(plan)
        _explode(
            session,
            tenant_id=tenant_id,
            parent=plan,
            depth=1,
            collected=plans,
        )

    session.commit()

    return {
        "demand_buckets_created": bucket_count,
        "plans_created": len(plans),
        "plan_ids": [p.id for p in plans],
    }


def _create_plan(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    qty: Decimal,
    uom_id: UUID,
    plant_id: UUID | None,
    needed_by: date | None,
    parent_plan_id: UUID | None,
) -> M.MaterialPlan:
    kind = "PRODUCE" if _has_bom(session, tenant_id=tenant_id, variant_id=variant_id) else "PURCHASE"

    # Phase 2c.5: PURCHASE plans honor variant.min_order_qty + lot_multiple.
    # PRODUCE plans intentionally don't apply lot sizing here — production
    # batch sizing is a routing/recipe-level concern, not a variant flag,
    # and lands with Phase 2d PCM.
    final_qty = qty
    if kind == "PURCHASE":
        variant = session.get(MM.ProductVariant, variant_id)
        if variant is not None and variant.tenant_id == tenant_id:
            final_qty = _round_to_lot(
                qty,
                min_qty=getattr(variant, "min_order_qty", None),
                multiple=getattr(variant, "lot_multiple", None),
            )

    plan = M.MaterialPlan(
        tenant_id=tenant_id,
        kind=kind,
        product_variant_id=variant_id,
        qty=final_qty,
        uom_id=uom_id,
        plant_id=plant_id,
        needed_by=needed_by,
        parent_plan_id=parent_plan_id,
        status="PROPOSED",
    )
    session.add(plan)
    session.flush()
    return plan


def _explode(
    session: Session,
    *,
    tenant_id: UUID,
    parent: M.MaterialPlan,
    depth: int,
    collected: list[M.MaterialPlan],
) -> None:
    if parent.kind != "PRODUCE":
        return
    if depth > MAX_EXPLOSION_DEPTH:
        return
    lines = _bom_lines_for(session, tenant_id=tenant_id, variant_id=parent.product_variant_id)
    for ln in lines:
        gross = parent.qty * ln.qty
        if ln.scrap_pct and ln.scrap_pct > 0:
            gross = gross * (Decimal("1") + ln.scrap_pct)
        on_hand = _effective_on_hand(
            session, tenant_id=tenant_id, variant_id=ln.component_variant_id
        )
        shortage = gross - on_hand
        if shortage <= 0:
            continue
        sub = _create_plan(
            session,
            tenant_id=tenant_id,
            variant_id=ln.component_variant_id,
            qty=shortage,
            uom_id=ln.uom_id,
            plant_id=parent.plant_id,
            needed_by=parent.needed_by,
            parent_plan_id=parent.id,
        )
        collected.append(sub)
        _explode(session, tenant_id=tenant_id, parent=sub, depth=depth + 1, collected=collected)


def _bind_tenant(session: Session, tenant_id: UUID) -> None:
    """Pin ``app.tenant_id`` on the current transaction so RLS lets the
    session see the tenant's rows. Each commit ends the transaction and
    a fresh one starts without the GUC, so callers crossing commit
    boundaries must re-bind."""
    from sqlalchemy import text as _text

    session.execute(
        _text("SELECT set_config('app.tenant_id', :v, true)"),
        {"v": str(tenant_id)},
    )


def drain_pending_replans(
    session: Session,
    *,
    tenant_id: UUID,
    limit: int = 50,
    debounce_window_seconds: int = 60,
) -> dict:
    """Drain PENDING ``replan_request`` rows for the tenant: a single MRP
    run satisfies all of them (the planner is idempotent, so collapsing
    the queue into one run is correct).

    Debouncing: rows whose ``created_at`` is newer than ``now -
    debounce_window_seconds`` stay PENDING and are picked up on the next
    drain pass. This gives a burst of events the configured window to
    settle before MRP fires, matching the typical Datatex-NOW replan
    cadence.

    Bulk-update statements are used for the status transitions so the
    function survives ``run_mrp``'s mid-flow commit (which would expire
    ORM objects and re-bind the tenant GUC at zero). Each step explicitly
    re-binds ``app.tenant_id`` since RLS would otherwise hide the rows
    on the new transaction.

    Returns counts of drained / debounced / failed requests."""
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    from sqlalchemy import update as _update

    _bind_tenant(session, tenant_id)
    now = _dt.now(_tz.utc)
    cutoff = now - _td(seconds=debounce_window_seconds)

    pending = session.execute(
        select(M.ReplanRequest).where(
            M.ReplanRequest.tenant_id == tenant_id,
            M.ReplanRequest.status == "PENDING",
        ).order_by(M.ReplanRequest.created_at).limit(limit)
    ).scalars().all()
    if not pending:
        return {"drained": 0, "debounced": 0, "failed": 0, "ran_mrp": False}

    drainable_ids: list[UUID] = []
    debounced = 0
    for r in pending:
        # `created_at` is timezone-aware (TIMESTAMPTZ via TimestampMixin)
        if r.created_at and r.created_at > cutoff:
            debounced += 1
            continue
        drainable_ids.append(r.id)

    if not drainable_ids:
        return {"drained": 0, "debounced": debounced, "failed": 0, "ran_mrp": False}

    # Claim the rows up-front so a second worker sees them PROCESSING.
    session.execute(
        _update(M.ReplanRequest)
        .where(
            M.ReplanRequest.tenant_id == tenant_id,
            M.ReplanRequest.id.in_(drainable_ids),
        )
        .values(status="PROCESSING")
    )
    session.commit()

    summary = None
    try:
        _bind_tenant(session, tenant_id)
        summary = run_mrp(session, tenant_id=tenant_id)
    except Exception as e:
        _bind_tenant(session, tenant_id)
        session.execute(
            _update(M.ReplanRequest)
            .where(
                M.ReplanRequest.tenant_id == tenant_id,
                M.ReplanRequest.id.in_(drainable_ids),
            )
            .values(status="FAILED", summary={"error": str(e)})
        )
        session.commit()
        return {
            "drained": 0,
            "debounced": debounced,
            "failed": len(drainable_ids),
            "ran_mrp": False,
            "error": str(e),
        }

    digest = {
        "demand_buckets_created": summary.get("demand_buckets_created"),
        "plans_created": summary.get("plans_created"),
        "collapsed_request_count": len(drainable_ids),
    }
    _bind_tenant(session, tenant_id)
    session.execute(
        _update(M.ReplanRequest)
        .where(
            M.ReplanRequest.tenant_id == tenant_id,
            M.ReplanRequest.id.in_(drainable_ids),
        )
        .values(status="COMPLETED", summary=digest)
    )
    session.commit()
    return {
        "drained": len(drainable_ids),
        "debounced": debounced,
        "failed": 0,
        "ran_mrp": True,
        "summary": digest,
    }


def list_tenants_with_pending_replans(session: Session) -> list[UUID]:
    """Cross-tenant helper for the worker: return distinct tenant_ids
    that currently have PENDING replan_request rows. The session must be
    a non-tenant-scoped (admin) session because RLS would otherwise
    filter by ``app.tenant_id``."""
    rows = session.execute(
        select(M.ReplanRequest.tenant_id).where(
            M.ReplanRequest.status == "PENDING"
        ).distinct()
    ).all()
    return [r[0] for r in rows]


def request_replan(
    session: Session,
    *,
    tenant_id: UUID,
    reason: str,
    source_event: str | None = None,
    source_entity_id: str | None = None,
    run_now: bool = True,
) -> dict:
    """Record a replan request and (optionally) run MRP inline.

    Phase 2c.7 keeps the worker path optional: ``run_now=True`` (the
    default) makes the call behave like a synchronous trigger so other
    services can wire it inline. Async Arq worker drains PENDING rows
    when it lands."""
    req = M.ReplanRequest(
        tenant_id=tenant_id,
        reason=reason,
        source_event=source_event,
        source_entity_id=source_entity_id,
        status="PENDING",
    )
    session.add(req)
    session.flush()

    if not run_now:
        session.commit()
        return {
            "replan_request_id": req.id,
            "status": req.status,
            "summary": None,
        }

    req.status = "PROCESSING"
    session.flush()
    try:
        summary = run_mrp(session, tenant_id=tenant_id)
        req.summary = {
            "demand_buckets_created": summary.get("demand_buckets_created"),
            "plans_created": summary.get("plans_created"),
        }
        req.status = "COMPLETED"
    except Exception as e:
        req.status = "FAILED"
        req.summary = {"error": str(e)}
        session.commit()
        raise
    session.commit()
    return {
        "replan_request_id": req.id,
        "status": req.status,
        "summary": req.summary,
    }


def firm_plans(
    session: Session, *, tenant_id: UUID, plan_ids: list[UUID]
) -> dict:
    """Promote PROPOSED MaterialPlans into actual artifacts:
    PRODUCE -> ``production.production_demand`` (status NEW)
    PURCHASE -> ``purchase.requisition`` + ``requisition_line``

    Plan status flips PROPOSED -> FIRMED. Already-FIRMED plans are
    skipped silently. Idempotent on retry — the FIRMED guard means a
    second call is a no-op for the same ids.
    """
    from datetime import datetime as _dt
    from app.modules.production import models as PRDM2
    from app.modules.purchase import models as PURM2

    plans = session.execute(
        select(M.MaterialPlan).where(
            M.MaterialPlan.tenant_id == tenant_id,
            M.MaterialPlan.id.in_(plan_ids),
        )
    ).scalars().all()
    if not plans:
        raise NotFoundError("no plans matched the given ids")

    produce_demand_ids: list[UUID] = []
    requisition_ids: list[UUID] = []
    skipped: list[UUID] = []

    suffix = _dt.utcnow().strftime("%Y%m%d%H%M%S")

    for i, plan in enumerate(plans, start=1):
        if plan.status != "PROPOSED":
            skipped.append(plan.id)
            continue

        if plan.kind == "PRODUCE":
            demand = PRDM2.ProductionDemand(
                tenant_id=tenant_id,
                source="PLANNING",
                product_variant_id=plan.product_variant_id,
                qty=plan.qty,
                uom_id=plan.uom_id,
                needed_by=plan.needed_by,
                plant_id=plan.plant_id,
                status="NEW",
            )
            session.add(demand)
            session.flush()
            produce_demand_ids.append(demand.id)
        else:  # PURCHASE
            req = PURM2.Requisition(
                tenant_id=tenant_id,
                number=f"PR-PLN-{suffix}-{i:03d}",
                plant_id=plan.plant_id,
                needed_by=plan.needed_by,
                status="DRAFT",
                notes=f"auto-firmed from material_plan {plan.id}",
            )
            session.add(req)
            session.flush()
            session.add(
                PURM2.RequisitionLine(
                    tenant_id=tenant_id,
                    requisition_id=req.id,
                    sequence=1,
                    product_variant_id=plan.product_variant_id,
                    qty=plan.qty,
                    uom_id=plan.uom_id,
                    notes=f"auto-firmed from material_plan {plan.id}",
                )
            )
            session.flush()
            requisition_ids.append(req.id)

        plan.status = "FIRMED"

    session.commit()
    return {
        "firmed_count": len(produce_demand_ids) + len(requisition_ids),
        "production_demand_ids": produce_demand_ids,
        "requisition_ids": requisition_ids,
        "skipped_plan_ids": skipped,
    }


def compute_atp(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    qty: Decimal,
    requested_date: date,
    plant_id: UUID | None = None,
) -> dict:
    on_hand = _on_hand(session, tenant_id=tenant_id, variant_id=variant_id)
    if on_hand >= qty:
        return {
            "feasible_date": requested_date,
            "on_hand": on_hand,
            "shortage": Decimal("0"),
            "promise_basis": "ON_HAND",
        }

    shortage = qty - on_hand
    plans = session.execute(
        select(M.MaterialPlan).where(
            M.MaterialPlan.tenant_id == tenant_id,
            M.MaterialPlan.product_variant_id == variant_id,
            M.MaterialPlan.status.in_(("PROPOSED", "FIRMED")),
        ).order_by(M.MaterialPlan.needed_by.is_(None), M.MaterialPlan.needed_by)
    ).scalars().all()
    if plant_id is not None:
        plans = [p for p in plans if p.plant_id == plant_id or p.plant_id is None]

    accumulated = Decimal("0")
    for p in plans:
        accumulated += p.qty or Decimal("0")
        if accumulated >= shortage and p.needed_by is not None:
            promise = p.needed_by if p.needed_by > requested_date else requested_date
            return {
                "feasible_date": promise,
                "on_hand": on_hand,
                "shortage": shortage,
                "promise_basis": "PLAN",
            }

    return {
        "feasible_date": requested_date + timedelta(days=14),
        "on_hand": on_hand,
        "shortage": shortage,
        "promise_basis": "FALLBACK",
    }
