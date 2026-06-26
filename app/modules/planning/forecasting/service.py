"""Demand forecasting service.

Builds a weekly time series from the same 5-source demand mix the
collector v2 uses (SO + customer schedule + inquiry + quote + manual)
*for historical periods*, then fits a model and writes future forecasts
into ``planning.forecast``. The MRP collector picks them up in the next
``run_mrp`` call exactly like any other forecast row.

Model selection is conservative:
  - History < 8 weekly buckets   -> seasonal-naive (period 1, just the last value)
  - History 8..24 buckets        -> Holt-Winters (additive)
  - History >= 24 buckets        -> ARIMA via statsmodels.tsa
The choice trades accuracy for predictability; tenants who want richer
models can supply an embedding-style override later.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.planning import models as M


def _require_extras():
    """Lazy import: raise a clean error if the ``forecasting`` extras
    aren't installed."""
    try:
        import pandas  # noqa: F401
        import numpy  # noqa: F401
        import statsmodels  # noqa: F401
        return True
    except ImportError as e:
        raise RuntimeError(
            "forecasting extras not installed. Run: "
            "pip install -e '.[forecasting]'"
        ) from e


def _historical_weighted_demand(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    lookback_weeks: int,
):
    """Return a list of (week_start_date, qty) tuples for the given
    variant covering the last ``lookback_weeks`` weeks. Pulls from
    sales_order_line + customer_schedule_bucket + inquiry, applying the
    same weights as the MRP collector v2."""
    from app.modules.base import models as BM
    from app.modules.sales import models as SLM
    from app.modules.planning.service import _active_weight_policy

    weights = _active_weight_policy(session, tenant_id=tenant_id)
    today = date.today()
    cutoff = today - timedelta(weeks=lookback_weeks)

    # SO: realised demand at line.created_at level (use updated_at proxy).
    so_rows = session.execute(
        select(SLM.SalesOrderLine, SLM.SalesOrder).join(
            SLM.SalesOrder, SLM.SalesOrder.id == SLM.SalesOrderLine.sales_order_id
        ).where(
            SLM.SalesOrderLine.tenant_id == tenant_id,
            SLM.SalesOrderLine.product_variant_id == variant_id,
        )
    ).all()
    weekly: dict[date, Decimal] = {}
    for ln, so in so_rows:
        # Bucket by SO requested_delivery if present, else creation date.
        bucket_dt = so.requested_delivery or (so.created_at.date() if so.created_at else today)
        if bucket_dt < cutoff or bucket_dt > today:
            continue
        wk = bucket_dt - timedelta(days=bucket_dt.weekday())
        weekly[wk] = weekly.get(wk, Decimal("0")) + (ln.qty_ordered or Decimal("0"))

    # Customer schedule buckets (historical; tier-weighted).
    cs_rows = session.execute(
        select(SLM.CustomerScheduleBucket, SLM.CustomerSchedule).join(
            SLM.CustomerSchedule,
            SLM.CustomerSchedule.id == SLM.CustomerScheduleBucket.customer_schedule_id,
        ).where(
            SLM.CustomerScheduleBucket.tenant_id == tenant_id,
            SLM.CustomerSchedule.product_variant_id == variant_id,
        )
    ).all()
    for bucket, _sched in cs_rows:
        bucket_dt = bucket.delivery_date or bucket.period_start
        if bucket_dt < cutoff or bucket_dt > today:
            continue
        weight = weights.get(f"CUSTOMER_SCHEDULE_{bucket.tier}", Decimal("0"))
        wk = bucket_dt - timedelta(days=bucket_dt.weekday())
        weekly[wk] = weekly.get(wk, Decimal("0")) + (bucket.qty or Decimal("0")) * weight

    # Inquiries (historical only — closed/won inquiries aren't
    # double-counted via SO because we only credit the SO above).
    inq_rows = session.execute(
        select(SLM.Inquiry, BM.Customer).join(
            BM.Customer, BM.Customer.id == SLM.Inquiry.customer_id
        ).where(
            SLM.Inquiry.tenant_id == tenant_id,
            SLM.Inquiry.product_variant_id == variant_id,
            SLM.Inquiry.expected_qty.isnot(None),
        )
    ).all()
    for inq, customer in inq_rows:
        bucket_dt = inq.target_delivery or (inq.created_at.date() if inq.created_at else today)
        if bucket_dt < cutoff or bucket_dt > today:
            continue
        if inq.probability_pct is not None:
            prob = Decimal(str(inq.probability_pct)) / Decimal("100")
        elif customer.default_win_rate_pct is not None:
            prob = Decimal(str(customer.default_win_rate_pct)) / Decimal("100")
        else:
            prob = weights.get("INQUIRY", Decimal("0.3"))
        wk = bucket_dt - timedelta(days=bucket_dt.weekday())
        weekly[wk] = weekly.get(wk, Decimal("0")) + (inq.expected_qty or Decimal("0")) * prob

    series: list[tuple[date, Decimal]] = []
    cur = cutoff - timedelta(days=cutoff.weekday())  # align to Monday
    while cur <= today:
        series.append((cur, weekly.get(cur, Decimal("0"))))
        cur = cur + timedelta(weeks=1)
    return series


def _fit_and_forecast(values, horizon_weeks: int):
    """Pick a model based on series length and return a list of
    horizon_weeks float forecasts.

    Pure scalar / numpy in/out; no DB or session involvement."""
    _require_extras()
    import numpy as np

    arr = np.asarray([float(v) for v in values], dtype=float)
    n = len(arr)
    if n == 0 or arr.sum() == 0:
        return [0.0] * horizon_weeks

    if n < 8:
        # Seasonal-naive of period 1: repeat the last observed value.
        last = float(arr[-1])
        return [last] * horizon_weeks

    if n < 24:
        try:
            from statsmodels.tsa.holtwinters import ExponentialSmoothing
            model = ExponentialSmoothing(arr, trend="add", seasonal=None).fit(disp=False)
            preds = model.forecast(horizon_weeks)
            return [max(float(p), 0.0) for p in preds]
        except Exception:
            return [float(arr.mean())] * horizon_weeks

    try:
        from statsmodels.tsa.arima.model import ARIMA
        # Conservative ARIMA(1,1,1); auto-arima would be nicer but adds
        # a heavy dep. Falls back to the mean if ARIMA fails to converge.
        model = ARIMA(arr, order=(1, 1, 1)).fit()
        preds = model.forecast(horizon_weeks)
        return [max(float(p), 0.0) for p in preds]
    except Exception:
        return [float(arr.mean())] * horizon_weeks


def train_forecast(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    lookback_weeks: int = 52,
    horizon_weeks: int = 12,
) -> dict:
    """Train on historical weighted demand and write ``planning.forecast``
    rows for the next ``horizon_weeks``. Existing ACTIVE forecasts on the
    same variant whose period overlaps the new horizon are ARCHIVED so
    successive runs don't pile up."""
    from app.modules.master import models as MM2

    variant = session.get(MM2.ProductVariant, variant_id)
    if variant is None or variant.tenant_id != tenant_id:
        raise NotFoundError("ProductVariant not found")

    series = _historical_weighted_demand(
        session, tenant_id=tenant_id, variant_id=variant_id, lookback_weeks=lookback_weeks
    )
    history_qty = [v for _, v in series]

    if not history_qty or all(v == 0 for v in history_qty):
        return {
            "variant_id": variant_id,
            "history_weeks": len(history_qty),
            "forecast_weeks": 0,
            "forecast_ids": [],
            "model": "skipped_empty_history",
        }

    preds = _fit_and_forecast(history_qty, horizon_weeks)

    # Pick model label for telemetry
    n = len(history_qty)
    if n < 8:
        model_label = "seasonal_naive"
    elif n < 24:
        model_label = "holt_winters"
    else:
        model_label = "arima"

    # Archive overlapping ACTIVE forecasts
    today = date.today()
    horizon_end = today + timedelta(weeks=horizon_weeks)
    overlapping = session.execute(
        select(M.Forecast).where(
            M.Forecast.tenant_id == tenant_id,
            M.Forecast.product_variant_id == variant_id,
            M.Forecast.status == "ACTIVE",
            M.Forecast.period_start <= horizon_end,
            M.Forecast.period_end >= today,
        )
    ).scalars().all()
    for f in overlapping:
        f.status = "ARCHIVED"
    session.flush()

    # Write new forecast rows, one per future week
    forecast_ids: list[UUID] = []
    run_tag = uuid4().hex[:6].upper()
    cur = today - timedelta(days=today.weekday())  # this Monday
    for i, p in enumerate(preds, start=1):
        cur = cur + timedelta(weeks=1)
        period_start = cur
        period_end = cur + timedelta(days=6)
        f = M.Forecast(
            tenant_id=tenant_id,
            code=f"AI-{variant.code}-{period_start.isoformat()}-{run_tag}",
            name=f"AI {model_label} forecast {variant.code} {period_start.isoformat()}",
            product_variant_id=variant_id,
            period_start=period_start,
            period_end=period_end,
            qty=Decimal(str(round(p, 6))),
            uom_id=variant.base_uom_id,
            status="ACTIVE",
        )
        session.add(f)
        session.flush()
        forecast_ids.append(f.id)

    session.commit()
    return {
        "variant_id": variant_id,
        "history_weeks": n,
        "forecast_weeks": len(preds),
        "forecast_ids": forecast_ids,
        "model": model_label,
    }
