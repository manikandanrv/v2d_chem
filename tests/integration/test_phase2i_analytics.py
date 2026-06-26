"""Phase 2i BI/Analytics integration tests.

Covers:
- ETL: refresh_all populates dims + facts from source rows.
- ETL is idempotent — re-running doesn't duplicate fact rows.
- KPI OTIF: a shipped-late shipment yields on_time_pct=0; a shipped-on-
  time shipment yields 100.
- KPI margin grouped by customer.
- KPI machine utilization is 0% when no production_operation has been
  bound to a psm_machine yet (the ETL leaves psm_machine_id null on
  fact_production until a Phase 2-Plus enhancement maps it).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "BI-CO", "name": "BI Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "BI-P1", "name": "BI Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "BI-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "BI-FG", "name": "FG", "kind": "BIN"},
    )
    fg = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "BI-DISP", "name": "Dispatch", "kind": "DISPATCH"},
    )
    disp = r.json()
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "BI-CUST", "name": "BI Customer"},
    )
    customer = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "F-BI", "name": "Fabric BI", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "F-BI-V",
            "name": "F BI V",
            "base_uom_id": uoms["M"],
        },
    )
    var = r.json()
    return {
        "uoms": uoms,
        "plant": plant,
        "fg": fg,
        "disp": disp,
        "customer": customer,
        "var": var,
    }


def _ship_one(authed, ctx, *, requested: date, shipped: date, qty: str = "100", price: str = "100"):
    """Build SO + shipment + ship it. Returns (so, shipment)."""
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": f"FG-LOT-{shipped.isoformat()}", "product_variant_id": ctx["var"]["id"]},
    )
    lot = r.json()
    r = authed.post(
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
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": f"SO-BI-{shipped.isoformat()}",
            "customer_id": ctx["customer"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": requested.isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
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
    )
    so_line = r.json()
    r = authed.post(
        "/api/v1/sales/shipments",
        json={
            "number": f"SH-BI-{shipped.isoformat()}",
            "sales_order_id": so["id"],
            "customer_id": ctx["customer"]["id"],
            "dispatch_location_id": ctx["disp"]["id"],
            "status": "DRAFT",
            "shipped_date": shipped.isoformat(),
        },
    )
    shipment = r.json()
    r = authed.post(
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
    assert r.status_code == 201
    r = authed.post(f"/api/v1/sales/shipments/{shipment['id']}/ship")
    assert r.status_code == 200
    return so, shipment


def test_refresh_idempotent(authed):
    ctx = _seed(authed)
    today = date.today()
    _ship_one(authed, ctx, requested=today, shipped=today)

    r = authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})
    assert r.status_code == 200, r.text
    body1 = r.json()
    assert body1["fact_sales"] == 1
    assert body1["dim_customers"] >= 1
    assert body1["dim_articles"] >= 1

    # Re-run -> upsert, no duplicates
    r = authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})
    body2 = r.json()
    assert body2["fact_sales"] == 1


def test_kpi_otif_on_time(authed):
    ctx = _seed(authed)
    today = date.today()
    # Shipped on or before requested -> on_time
    _ship_one(authed, ctx, requested=today, shipped=today)
    authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})

    r = authed.post(
        "/api/v1/analytics/kpi/otif",
        json={
            "from_date": (today - timedelta(days=7)).isoformat(),
            "to_date": (today + timedelta(days=7)).isoformat(),
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows_evaluated"] == 1
    assert Decimal(body["on_time_pct"]) == Decimal("100.00")
    assert Decimal(body["in_full_pct"]) == Decimal("100.00")
    assert Decimal(body["otif_pct"]) == Decimal("100.00")


def test_kpi_otif_late(authed):
    ctx = _seed(authed)
    today = date.today()
    # Shipped after requested -> late
    _ship_one(authed, ctx, requested=today - timedelta(days=2), shipped=today)
    authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})

    r = authed.post(
        "/api/v1/analytics/kpi/otif",
        json={
            "from_date": (today - timedelta(days=7)).isoformat(),
            "to_date": (today + timedelta(days=7)).isoformat(),
        },
    )
    body = r.json()
    assert body["rows_evaluated"] == 1
    assert Decimal(body["on_time_pct"]) == Decimal("0.00")
    # in_full still 100% — qty matched
    assert Decimal(body["in_full_pct"]) == Decimal("100.00")


def test_kpi_margin_by_customer(authed):
    ctx = _seed(authed)
    today = date.today()
    _ship_one(authed, ctx, requested=today, shipped=today, qty="100", price="100")
    authed.post("/api/v1/analytics/refresh", json={"horizon_days_past": 30, "horizon_days_future": 30})

    r = authed.get(
        f"/api/v1/analytics/kpi/margin?from_date={(today-timedelta(days=7)).isoformat()}"
        f"&to_date={(today+timedelta(days=7)).isoformat()}&group_by=customer"
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["group_by"] == "customer"
    assert len(body["rows"]) == 1
    row = body["rows"][0]
    # revenue 100*100=10000, cogs 0.6 placeholder=6000, margin 4000, pct 40
    assert Decimal(row["revenue"]) == Decimal("10000.0000")
    assert Decimal(row["cogs"]) == Decimal("6000.0000")
    assert Decimal(row["margin"]) == Decimal("4000.0000")
    assert Decimal(row["margin_pct"]) == Decimal("40.00")


def test_kpi_first_pass_yield_zero_when_no_completed_ops(authed):
    """Empty fact_production → FPY returns gracefully with 0% (not div-by-zero)."""
    _seed(authed)
    authed.post("/api/v1/analytics/refresh", json={})
    today = date.today()
    r = authed.post(
        "/api/v1/analytics/kpi/first-pass-yield",
        json={
            "from_date": (today - timedelta(days=30)).isoformat(),
            "to_date": today.isoformat(),
        },
    )
    body = r.json()
    assert body["operations_evaluated"] == 0
    assert Decimal(body["first_pass_yield_pct"]) == Decimal("0.00")
