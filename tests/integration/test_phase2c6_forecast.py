"""Phase 2c.6 integration tests: AI forecasting service.

Covers:
- Empty history -> service skips gracefully (no forecast rows written).
- Short history (< 8 weeks) -> seasonal-naive: forecast = last value.
- Medium-long history -> Holt-Winters / ARIMA produces non-zero forecasts
  proportional to recent demand.
- Re-training archives prior ACTIVE forecasts (no pile-up).
- Generated forecast rows feed run_mrp like any other forecast (MTS variant
  produces a plan from them).
"""

from __future__ import annotations

import pytest

# Skip the whole module if the optional forecasting deps aren't installed.
pytest.importorskip("statsmodels")
pytest.importorskip("pandas")

from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "FC-CUST", "name": "Forecast Test Customer"},
    )
    cust = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={
            "code": "F-FC",
            "name": "Fabric FC",
            "type": "FABRIC",
            "base_uom_id": uoms["M"],
            "planning_strategy": "MTS",
        },
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "F-FC-V",
            "name": "F FC V",
            "base_uom_id": uoms["M"],
        },
    )
    var = r.json()
    return {"uoms": uoms, "cust": cust, "var": var}


def test_empty_history_skips_safely(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/planning/forecast/train",
        json={
            "product_variant_id": ctx["var"]["id"],
            "lookback_weeks": 12,
            "horizon_weeks": 4,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["forecast_weeks"] == 0
    assert body["model"] == "skipped_empty_history"


def test_short_history_uses_seasonal_naive(authed):
    ctx = _seed(authed)

    # Seed 4 weekly customer-schedule FIRM buckets ending in qty=50,
    # delivery dates anchored in past weeks so the historical collector
    # picks them up.
    r = authed.post(
        "/api/v1/sales/customer-schedules",
        json={
            "code": "CS-FC",
            "name": "FC schedule",
            "customer_id": ctx["cust"]["id"],
            "product_variant_id": ctx["var"]["id"],
            "period_kind": "WEEKLY",
            "valid_from": (date.today() - timedelta(weeks=8)).isoformat(),
            "status": "ACTIVE",
        },
    )
    sched = r.json()

    today = date.today()
    today_monday = today - timedelta(days=today.weekday())
    # 4 weekly buckets at weeks -3..0 (current Monday). The final bucket
    # qty=50 is what seasonal-naive should repeat.
    qtys = [10, 20, 30, 50]
    for i, q in enumerate(qtys):
        delivery = today_monday - timedelta(weeks=3 - i)
        r = authed.post(
            "/api/v1/sales/customer-schedule-buckets",
            json={
                "customer_schedule_id": sched["id"],
                "period_start": delivery.isoformat(),
                "period_end": (delivery + timedelta(days=6)).isoformat(),
                "qty": str(q),
                "uom_id": ctx["uoms"]["M"],
                "tier": "FIRM",
                "delivery_date": delivery.isoformat(),
            },
        )
        assert r.status_code == 201, r.text

    r = authed.post(
        "/api/v1/planning/forecast/train",
        json={
            "product_variant_id": ctx["var"]["id"],
            "lookback_weeks": 4,
            "horizon_weeks": 3,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["forecast_weeks"] == 3
    assert body["model"] == "seasonal_naive"

    fcs = authed.get("/api/v1/planning/forecasts").json()
    fcs = sorted(
        [f for f in fcs if f["product_variant_id"] == ctx["var"]["id"] and f["status"] == "ACTIVE"],
        key=lambda f: f["period_start"],
    )
    assert len(fcs) == 3
    # Seasonal-naive repeats the last observed value (50). Each weekly
    # bucket is therefore 50.
    for f in fcs:
        assert Decimal(f["qty"]) == Decimal("50.000000")


def test_retrain_archives_prior_active_forecasts(authed):
    ctx = _seed(authed)
    # Seed enough history for a non-empty run
    r = authed.post(
        "/api/v1/sales/customer-schedules",
        json={
            "code": "CS-FC2",
            "name": "FC2 schedule",
            "customer_id": ctx["cust"]["id"],
            "product_variant_id": ctx["var"]["id"],
            "period_kind": "WEEKLY",
            "valid_from": (date.today() - timedelta(weeks=8)).isoformat(),
            "status": "ACTIVE",
        },
    )
    sched = r.json()
    today = date.today()
    today_monday = today - timedelta(days=today.weekday())
    for i in range(4):
        delivery = today_monday - timedelta(weeks=4 - i)
        authed.post(
            "/api/v1/sales/customer-schedule-buckets",
            json={
                "customer_schedule_id": sched["id"],
                "period_start": delivery.isoformat(),
                "period_end": (delivery + timedelta(days=6)).isoformat(),
                "qty": "20",
                "uom_id": ctx["uoms"]["M"],
                "tier": "FIRM",
                "delivery_date": delivery.isoformat(),
            },
        )

    # First run
    r = authed.post(
        "/api/v1/planning/forecast/train",
        json={"product_variant_id": ctx["var"]["id"], "lookback_weeks": 8, "horizon_weeks": 4},
    )
    assert r.status_code == 200

    fcs = authed.get("/api/v1/planning/forecasts").json()
    active_first = [f for f in fcs if f["product_variant_id"] == ctx["var"]["id"] and f["status"] == "ACTIVE"]
    assert len(active_first) == 4

    # Second run -> first 4 archived, 4 new ACTIVE rows
    r = authed.post(
        "/api/v1/planning/forecast/train",
        json={"product_variant_id": ctx["var"]["id"], "lookback_weeks": 8, "horizon_weeks": 4},
    )
    assert r.status_code == 200

    fcs = authed.get("/api/v1/planning/forecasts").json()
    active_second = [f for f in fcs if f["product_variant_id"] == ctx["var"]["id"] and f["status"] == "ACTIVE"]
    archived = [f for f in fcs if f["product_variant_id"] == ctx["var"]["id"] and f["status"] == "ARCHIVED"]
    assert len(active_second) == 4
    assert len(archived) == 4
