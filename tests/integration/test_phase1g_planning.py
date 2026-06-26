"""Phase 1g integration tests: Planning (APS-lite).

Covers:
- MRP run aggregates open SO + active forecast into demand_bucket rows.
- Material plans: PRODUCE for variants with a BOM, PURCHASE otherwise.
- BOM is exploded one level so component shortages produce their own
  PURCHASE plans linked back via parent_plan_id.
- Re-running MRP is idempotent (deletes prior PROPOSED plans).
- ATP returns ON_HAND when stock covers it; PLAN promise otherwise.
"""

from __future__ import annotations

from datetime import date, timedelta


def _bootstrap(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "PLN-CO", "name": "Pln Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "PLN-P1", "name": "Pln Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "PLN-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "FG-1", "name": "FG", "kind": "BIN"},
    )
    fg = r.json()
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "CUST-PLN", "name": "Customer Pln"},
    )
    customer = r.json()

    # Yarn (no BOM -> PURCHASE)
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y", "name": "Yarn", "type": "YARN", "base_uom_id": uoms["KG"]},
    )
    yarn_p = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": yarn_p["id"],
            "code": "Y-NAT",
            "name": "Yarn natural",
            "base_uom_id": uoms["KG"],
        },
    )
    yarn = r.json()

    # Fabric (with BOM -> PRODUCE)
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "F", "name": "Fabric", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    fabric_p = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fabric_p["id"],
            "code": "F-NAT",
            "name": "Fabric natural",
            "base_uom_id": uoms["M"],
            "weight_uom_id": uoms["KG"],
        },
    )
    fabric = r.json()
    r = authed.post(
        "/api/v1/master/boms",
        json={
            "code": "BOM-F-NAT",
            "name": "BOM F NAT",
            "product_id": fabric_p["id"],
            "product_variant_id": fabric["id"],
            "is_default": True,
        },
    )
    assert r.status_code == 201, r.text
    bom = r.json()
    r = authed.post(
        "/api/v1/master/bom-lines",
        json={
            "bom_id": bom["id"],
            "sequence": 1,
            "component_variant_id": yarn["id"],
            "qty": "0.2",
            "uom_id": uoms["KG"],
        },
    )
    assert r.status_code == 201

    return {
        "uoms": uoms,
        "plant": plant,
        "fg": fg,
        "customer": customer,
        "yarn": yarn,
        "fabric": fabric,
    }


def test_mrp_explodes_so_into_produce_and_purchase_plans(authed):
    ctx = _bootstrap(authed)

    # SO for 1000 m fabric
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-PLN-1",
            "customer_id": ctx["customer"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": (date.today() + timedelta(days=30)).isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["fabric"]["id"],
            "qty_ordered": "1000",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    assert r.status_code == 201

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["demand_buckets_created"] >= 1
    # Two plans: 1 PRODUCE (fabric) + 1 PURCHASE (yarn)
    assert body["plans_created"] == 2

    r = authed.get("/api/v1/planning/material-plans")
    plans = r.json()
    by_kind = {p["kind"]: p for p in plans}
    assert by_kind["PRODUCE"]["product_variant_id"] == ctx["fabric"]["id"]
    assert by_kind["PRODUCE"]["qty"] in ("1000", "1000.000000")
    assert by_kind["PURCHASE"]["product_variant_id"] == ctx["yarn"]["id"]
    # 1000 m * 0.2 kg/m = 200 kg
    assert by_kind["PURCHASE"]["qty"] in ("200.0", "200.000000", "200")
    assert by_kind["PURCHASE"]["parent_plan_id"] == by_kind["PRODUCE"]["id"]


def test_mrp_idempotent_on_rerun(authed):
    ctx = _bootstrap(authed)
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-PLN-2",
            "customer_id": ctx["customer"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": (date.today() + timedelta(days=15)).isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["fabric"]["id"],
            "qty_ordered": "500",
            "uom_id": ctx["uoms"]["M"],
        },
    )

    r1 = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 30})
    assert r1.status_code == 200
    r2 = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 30})
    assert r2.status_code == 200
    assert r2.json()["plans_created"] == r1.json()["plans_created"]

    r = authed.get("/api/v1/planning/material-plans")
    assert len(r.json()) == r2.json()["plans_created"]


def test_atp_on_hand_vs_plan(authed):
    ctx = _bootstrap(authed)

    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "FG-LOT-ATP", "product_variant_id": ctx["fabric"]["id"]},
    )
    fg_lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "PRODUCE",
            "product_variant_id": ctx["fabric"]["id"],
            "lot_id": fg_lot["id"],
            "location_id": ctx["fg"]["id"],
            "qty_primary": "300",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "300",
        },
    )
    assert r.status_code == 201

    today = date.today()
    requested = (today + timedelta(days=10)).isoformat()

    # 200 m needed, 300 on hand -> ON_HAND
    r = authed.post(
        "/api/v1/planning/atp",
        json={
            "product_variant_id": ctx["fabric"]["id"],
            "qty": "200",
            "requested_date": requested,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["promise_basis"] == "ON_HAND"
    assert body["feasible_date"] == requested

    # 1000 m needed, only 300 on hand -> needs MRP plan -> PLAN basis
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-ATP",
            "customer_id": ctx["customer"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": (today + timedelta(days=20)).isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["fabric"]["id"],
            "qty_ordered": "1000",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    assert r.status_code == 201
    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    assert r.status_code == 200

    r = authed.post(
        "/api/v1/planning/atp",
        json={
            "product_variant_id": ctx["fabric"]["id"],
            "qty": "1000",
            "requested_date": requested,
        },
    )
    body = r.json()
    assert body["promise_basis"] in ("PLAN", "FALLBACK")
    assert body["shortage"] in ("700", "700.000000")
