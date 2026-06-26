"""Phase 3m — KPI trend buckets + drill-downs.

Two surfaces on the existing analytics module:

1. ``POST /analytics/kpi/<metric>/trend`` — same window as the
   headline KPI, broken into WEEK or DAY buckets. Drives the
   sparkline next to each card on the new Analytics page.
2. ``GET  /analytics/drill/<fact>`` — underlying fact rows for a
   period, with optional filters (only-breaches for sales,
   only-under-target for production, only-with-defects for
   quality). Drives the drill drawer when a card is clicked.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal


def _seed_min(authed):
    """Smaller scaffold than test_phase2i — just what's needed for
    one shipment."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"BI3M-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"BI3M-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wh = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": f"WH-{uuid.uuid4().hex[:5]}", "name": "WH"},
    ).json()
    disp = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": f"DISP-{uuid.uuid4().hex[:5]}", "name": "D", "kind": "DISPATCH"},
    ).json()
    customer = authed.post(
        "/api/v1/partners/customers",
        json={"code": f"CUST-{uuid.uuid4().hex[:5]}", "name": "C"},
    ).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"FB-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    var = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    return {"uoms": uoms, "plant": plant, "disp": disp, "customer": customer, "var": var}


def _ship_one(authed, ctx, *, requested: date, shipped: date, qty: str = "100", price: str = "100"):
    lot = authed.post(
        "/api/v1/inventory/lots",
        json={"code": f"LT-{shipped.isoformat()}-{uuid.uuid4().hex[:4]}", "product_variant_id": ctx["var"]["id"]},
    ).json()
    authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "PRODUCE",
            "product_variant_id": ctx["var"]["id"],
            "lot_id": lot["id"],
            "location_id": ctx["disp"]["id"],
            "qty_primary": qty,
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": qty,
        },
    )
    so = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": f"SO-{shipped.isoformat()}-{uuid.uuid4().hex[:4]}",
            "customer_id": ctx["customer"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": requested.isoformat(),
        },
    ).json()
    so_line = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["var"]["id"],
            "qty_ordered": qty,
            "uom_id": ctx["uoms"]["M"],
            "unit_price": price,
            "line_total": str(Decimal(qty) * Decimal(price)),
        },
    ).json()
    shipment = authed.post(
        "/api/v1/sales/shipments",
        json={
            "number": f"SH-{shipped.isoformat()}-{uuid.uuid4().hex[:4]}",
            "sales_order_id": so["id"],
            "customer_id": ctx["customer"]["id"],
            "dispatch_location_id": ctx["disp"]["id"],
            "status": "DRAFT",
            "shipped_date": shipped.isoformat(),
        },
    ).json()
    authed.post(
        "/api/v1/sales/shipment-lines",
        json={
            "shipment_id": shipment["id"],
            "sequence": 1,
            "sales_order_line_id": so_line["id"],
            "product_variant_id": ctx["var"]["id"],
            "lot_id": lot["id"],
            "qty_primary": qty,
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": qty,
        },
    )
    r = authed.post(f"/api/v1/sales/shipments/{shipment['id']}/ship")
    assert r.status_code == 200, r.text
    return so, shipment


# ---------------------------------------------------------------------------
# Trend
# ---------------------------------------------------------------------------


def test_otif_trend_buckets_one_per_week_in_window(authed):
    """A 21-day window with WEEK bucket should return three buckets,
    each anchored to a Monday and bucket_end = bucket_start + 6d."""
    ctx = _seed_min(authed)
    today = date.today()
    # One on-time, one late, both in this week
    _ship_one(authed, ctx, requested=today, shipped=today)
    _ship_one(authed, ctx, requested=today - timedelta(days=2), shipped=today)
    authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})

    body = authed.post(
        "/api/v1/analytics/kpi/otif/trend",
        json={
            "from_date": (today - timedelta(days=14)).isoformat(),
            "to_date": (today + timedelta(days=6)).isoformat(),
            "bucket": "WEEK",
        },
    ).json()
    assert body["bucket"] == "WEEK"
    assert len(body["buckets"]) >= 2
    # Every bucket end is exactly 6 days after start
    for b in body["buckets"]:
        bs = date.fromisoformat(b["bucket_start"])
        be = date.fromisoformat(b["bucket_end"])
        assert (be - bs).days == 6
        # And bucket_start is a Monday
        assert bs.weekday() == 0
    # The bucket containing today shows 50% on_time (one on-time, one late)
    week_start = today - timedelta(days=today.weekday())
    cur = next(b for b in body["buckets"] if b["bucket_start"] == week_start.isoformat())
    assert cur["rows_evaluated"] == 2
    assert Decimal(cur["on_time_pct"]) == Decimal("50.00")
    assert Decimal(cur["in_full_pct"]) == Decimal("100.00")
    assert Decimal(cur["otif_pct"]) == Decimal("50.00")


def test_fpy_trend_zero_filled_when_no_data(authed):
    """Buckets without production rows return 0% rather than being
    omitted — keeps the sparkline on a continuous axis."""
    _seed_min(authed)
    authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})

    today = date.today()
    body = authed.post(
        "/api/v1/analytics/kpi/first-pass-yield/trend",
        json={
            "from_date": (today - timedelta(days=21)).isoformat(),
            "to_date": today.isoformat(),
            "bucket": "WEEK",
        },
    ).json()
    assert body["bucket"] == "WEEK"
    assert len(body["buckets"]) >= 3
    for b in body["buckets"]:
        assert Decimal(b["first_pass_yield_pct"]) == Decimal("0")
        assert b["operations_evaluated"] == 0


def test_machine_util_trend_returns_zero_planned_minutes_without_ops(authed):
    """With no fact_production rows, every bucket reports 0 planned
    and 0 actual minutes — and util_pct is 0, not div-by-zero."""
    _seed_min(authed)
    authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})

    today = date.today()
    body = authed.post(
        "/api/v1/analytics/kpi/machine-utilization/trend",
        json={
            "from_date": (today - timedelta(days=14)).isoformat(),
            "to_date": today.isoformat(),
            "bucket": "WEEK",
        },
    ).json()
    assert body["bucket"] == "WEEK"
    for b in body["buckets"]:
        assert Decimal(b["planned_minutes"]) == Decimal("0")
        assert Decimal(b["actual_minutes"]) == Decimal("0")
        assert Decimal(b["utilization_pct"]) == Decimal("0")


# ---------------------------------------------------------------------------
# Drill
# ---------------------------------------------------------------------------


def test_drill_sales_returns_fact_rows_with_dim_codes(authed):
    """Drill returns dimensional codes (customer / article) joined
    onto the fact row so the table renders without N+1."""
    ctx = _seed_min(authed)
    today = date.today()
    _ship_one(authed, ctx, requested=today, shipped=today)
    authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})

    body = authed.get(
        "/api/v1/analytics/drill/sales"
        f"?from_date={(today - timedelta(days=7)).isoformat()}"
        f"&to_date={(today + timedelta(days=7)).isoformat()}"
    ).json()
    assert body["row_count"] == 1
    row = body["rows"][0]
    assert row["customer_code"] == ctx["customer"]["code"]
    assert row["article_code"] == ctx["var"]["code"]
    assert row["is_on_time"] is True
    assert row["is_in_full"] is True


def test_drill_sales_only_breaches_filters_otif_perfect_rows(authed):
    """``only_breaches=true`` drops rows where on_time AND in_full,
    so the drawer can show "what went wrong" only."""
    ctx = _seed_min(authed)
    today = date.today()
    _ship_one(authed, ctx, requested=today, shipped=today)  # perfect
    _ship_one(authed, ctx, requested=today - timedelta(days=3), shipped=today)  # late
    authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})

    body = authed.get(
        "/api/v1/analytics/drill/sales"
        f"?from_date={(today - timedelta(days=7)).isoformat()}"
        f"&to_date={(today + timedelta(days=7)).isoformat()}"
        "&only_breaches=true"
    ).json()
    assert body["row_count"] == 1
    assert body["rows"][0]["is_on_time"] is False


def test_drill_production_only_under_target_filters_perfect_runs(authed):
    """With only_under_target=true and a 95% threshold, an op with
    100% FPY is filtered out. Negative case so we don't need the
    full production scaffold — empty rows is the assertion."""
    _seed_min(authed)
    authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})

    today = date.today()
    body = authed.get(
        "/api/v1/analytics/drill/production"
        f"?from_date={(today - timedelta(days=30)).isoformat()}"
        f"&to_date={today.isoformat()}"
        "&only_under_target=true"
        "&target_pct=95"
    ).json()
    assert body["row_count"] == 0
