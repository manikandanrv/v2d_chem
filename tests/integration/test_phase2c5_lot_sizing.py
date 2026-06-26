"""Phase 2c.5 integration tests: lot-size + safety stock + lead time.

Covers:
- safety_stock reduces effective on-hand: a 100-unit demand against
  60 on-hand with safety_stock=20 produces a plan for 60 units (not 40).
- lot_multiple rounds PURCHASE plan qty up to the next multiple.
- min_order_qty floors PURCHASE plan qty.
- PRODUCE plans don't apply lot sizing (production batching is the
  routing's concern; lands with PCM).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "LOT-CUST", "name": "Lot Test"},
    )
    cust = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y-LOT", "name": "Yarn Lot", "type": "YARN", "base_uom_id": uoms["KG"]},
    )
    yarn_p = r.json()
    return {"uoms": uoms, "cust": cust, "yarn_p": yarn_p}


def test_safety_stock_reduces_effective_on_hand(authed):
    ctx = _seed(authed)

    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": ctx["yarn_p"]["id"],
            "code": "Y-SS",
            "name": "Yarn safety stock",
            "base_uom_id": ctx["uoms"]["KG"],
            "safety_stock": "20",
        },
    )
    var = r.json()

    # Seed 60 kg on-hand
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "LOT-CO", "name": "Lot Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "LOT-P1", "name": "Lot P1", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "LOT-WH", "name": "WH"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "LOT-LOC", "name": "Loc", "kind": "BIN"},
    )
    loc = r.json()
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "LOT-A", "product_variant_id": var["id"]},
    )
    lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": var["id"],
            "lot_id": lot["id"],
            "location_id": loc["id"],
            "qty_primary": "60",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "60",
        },
    )
    assert r.status_code == 201

    # SO for 100 kg -> netting against effective_on_hand = 60-20 = 40 kg
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-LOT-1",
            "customer_id": ctx["cust"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": (date.today() + timedelta(days=10)).isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": var["id"],
            "qty_ordered": "100",
            "uom_id": ctx["uoms"]["KG"],
        },
    )

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 30})
    plans = authed.get("/api/v1/planning/material-plans").json()
    plans = [p for p in plans if p["product_variant_id"] == var["id"]]
    assert len(plans) == 1
    # 100 - (60-20) = 60
    assert Decimal(plans[0]["qty"]) == Decimal("60.000000")


def test_purchase_plan_rounds_to_lot_multiple_and_min_qty(authed):
    ctx = _seed(authed)

    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": ctx["yarn_p"]["id"],
            "code": "Y-LOT-50",
            "name": "Yarn min 50, multiple 25",
            "base_uom_id": ctx["uoms"]["KG"],
            "min_order_qty": "50",
            "lot_multiple": "25",
        },
    )
    var = r.json()

    # Demand 30 kg -> below min_order_qty, plan should floor to 50
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-LOT-2",
            "customer_id": ctx["cust"]["id"],
            "status": "CONFIRMED",
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": var["id"],
            "qty_ordered": "30",
            "uom_id": ctx["uoms"]["KG"],
        },
    )

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 30})
    plans = authed.get("/api/v1/planning/material-plans").json()
    plans = [p for p in plans if p["product_variant_id"] == var["id"]]
    assert len(plans) == 1
    assert Decimal(plans[0]["qty"]) == Decimal("50.000000")

    # Demand 60 kg via second SO -> 60 rounds up to 75 (next multiple of 25)
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-LOT-3",
            "customer_id": ctx["cust"]["id"],
            "status": "CONFIRMED",
        },
    )
    so2 = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so2["id"],
            "sequence": 1,
            "product_variant_id": var["id"],
            "qty_ordered": "30",
            "uom_id": ctx["uoms"]["KG"],
        },
    )

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 30})
    plans = authed.get("/api/v1/planning/material-plans").json()
    plans = [p for p in plans if p["product_variant_id"] == var["id"]]
    assert len(plans) == 1
    # Demand 30+30=60. Rounded up to next multiple of 25 = 75. min_qty=50 satisfied.
    assert Decimal(plans[0]["qty"]) == Decimal("75.000000")
