"""Phase 1i integration tests: Costing.

Covers:
- Standard cost rollup walks BOM + routing and produces MATERIAL/LABOR/
  OVERHEAD rows for the variant.
- Actual cost accumulation reads prod_material_issue and prod_op_log to
  produce ActualCostComponent rows.
- Variance computes std vs actual deltas per cost_kind for a PO.
"""

from __future__ import annotations

from decimal import Decimal


def _bootstrap(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "CST-CO", "name": "Cst Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "CST-P1", "name": "Cst Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "WC-K",
            "name": "Knit",
            "process_family": "KNIT",
        },
    )
    wc = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "CST-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "RM-1", "name": "RM 1", "kind": "BIN"},
    )
    rm_loc = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "FG-1", "name": "FG 1", "kind": "BIN"},
    )
    fg_loc = r.json()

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
            "weight_uom_id": uoms["KG"],
        },
    )
    yarn = r.json()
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
            "code": "BOM-F-CST",
            "name": "BOM",
            "product_id": fabric_p["id"],
            "product_variant_id": fabric["id"],
            "is_default": True,
        },
    )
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
    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-F-CST",
            "name": "Routing",
            "product_id": fabric_p["id"],
            "product_variant_id": fabric["id"],
            "is_default": True,
        },
    )
    routing = r.json()
    r = authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": routing["id"],
            "sequence": 10,
            "code": "KNIT",
            "name": "Knitting",
            "work_center_id": wc["id"],
            "process_family": "KNIT",
            "setup_minutes": "0",
            "run_minutes_per_uom": "0.05",
        },
    )
    assert r.status_code == 201

    return {
        "uoms": uoms,
        "plant": plant,
        "rm_loc": rm_loc,
        "fg_loc": fg_loc,
        "yarn": yarn,
        "fabric": fabric,
    }


def _seed_yarn_lot(authed, ctx, qty: str = "300"):
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "Y-LOT-1", "product_variant_id": ctx["yarn"]["id"]},
    )
    yarn_lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": ctx["yarn"]["id"],
            "lot_id": yarn_lot["id"],
            "location_id": ctx["rm_loc"]["id"],
            "qty_primary": qty,
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": qty,
        },
    )
    assert r.status_code == 201
    return yarn_lot


def test_rollup_accumulate_and_variance(authed):
    ctx = _bootstrap(authed)

    # Cost version: labor 10 / minute, overhead 20%
    r = authed.post(
        "/api/v1/costing/cost-versions",
        json={
            "code": "STD-2026",
            "name": "Std 2026",
            "currency": "INR",
            "labor_rate_per_minute": "10",
            "overhead_pct": "20",
            "status": "ACTIVE",
        },
    )
    assert r.status_code == 201, r.text
    version = r.json()

    # Yarn purchase price 200 / kg
    r = authed.post(
        "/api/v1/costing/std-cost-components",
        json={
            "cost_version_id": version["id"],
            "product_variant_id": ctx["yarn"]["id"],
            "cost_kind": "PURCHASE_PRICE",
            "qty_per_unit": "1",
            "rate": "200",
            "amount": "200",
            "uom_id": ctx["uoms"]["KG"],
        },
    )
    assert r.status_code == 201

    # Roll up fabric: 0.2 kg yarn × 200 = 40 material, 0.05 min × 10 = 0.5 labor,
    # 0.5 × 20% = 0.1 overhead.
    r = authed.post(
        "/api/v1/costing/rollup",
        json={
            "cost_version_id": version["id"],
            "product_variant_id": ctx["fabric"]["id"],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert Decimal(body["material"]) == Decimal("40.000000")
    assert Decimal(body["labor"]) == Decimal("0.500000")
    assert Decimal(body["overhead"]) == Decimal("0.100000")

    # Run a 1000 m order
    yarn_lot = _seed_yarn_lot(authed, ctx, qty="300")
    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-CST",
            "product_variant_id": ctx["fabric"]["id"],
            "qty_planned": "1000",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    po = r.json()
    r = authed.post(f"/api/v1/production/orders/{po['id']}/release")
    assert r.status_code == 200
    r = authed.get(f"/api/v1/production/orders/{po['id']}/operations")
    op = r.json()[0]

    # Issued 220 kg yarn (target 200, scrap of 10%)
    r = authed.post(
        "/api/v1/production/material-issues",
        json={
            "production_order_id": po["id"],
            "production_operation_id": op["id"],
            "product_variant_id": ctx["yarn"]["id"],
            "lot_id": yarn_lot["id"],
            "location_id": ctx["rm_loc"]["id"],
            "qty_primary": "220",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "220",
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/production/outputs",
        json={
            "production_order_id": po["id"],
            "production_operation_id": op["id"],
            "product_variant_id": ctx["fabric"]["id"],
            "location_id": ctx["fg_loc"]["id"],
            "qty_primary": "1000",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "1000",
            "output_lot_code": "FG-CST",
            "input_lot_ids": [yarn_lot["id"]],
        },
    )
    assert r.status_code == 201

    # Complete the op with 1000 m good
    r = authed.post(
        "/api/v1/production/operations/complete",
        json={"production_operation_id": op["id"], "qty_good": "1000"},
    )
    assert r.status_code == 200

    # Accumulate actuals
    r = authed.post(
        "/api/v1/costing/accumulate",
        json={"production_order_id": po["id"], "cost_version_id": version["id"]},
    )
    assert r.status_code == 200, r.text
    actuals = r.json()
    # Material actual: 220 kg × 200 = 44000
    assert Decimal(actuals["material"]) == Decimal("44000.000000")
    # Labor actual: 1000 m × 0.05 min × 10 = 500
    assert Decimal(actuals["labor"]) == Decimal("500.000000")
    # Overhead: 500 × 20% = 100
    assert Decimal(actuals["overhead"]) == Decimal("100.000000")

    # Variance: std for 1000 m = (40 + 0.5 + 0.1) × 1000 = 40600;
    # actual = 44000 + 500 + 100 = 44600;
    # variance = +4000 (material 4000, labor 0, overhead 0)
    r = authed.post(
        "/api/v1/costing/variance",
        json={"production_order_id": po["id"], "cost_version_id": version["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    by_kind = {row["cost_kind"]: row for row in body["rows"]}
    assert Decimal(by_kind["MATERIAL"]["std_amount"]) == Decimal("40000.000000")
    assert Decimal(by_kind["MATERIAL"]["actual_amount"]) == Decimal("44000.000000")
    assert Decimal(by_kind["MATERIAL"]["variance_amount"]) == Decimal("4000.000000")
    assert Decimal(by_kind["LABOR"]["variance_amount"]) == Decimal("0.000000")
    assert Decimal(by_kind["OVERHEAD"]["variance_amount"]) == Decimal("0.000000")
    assert Decimal(body["total_variance"]) == Decimal("4000.000000")
