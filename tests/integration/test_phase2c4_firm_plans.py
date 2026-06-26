"""Phase 2c.4 integration tests: auto-promote PROPOSED plans.

Covers:
- A PRODUCE plan promoted to a production_demand row.
- A PURCHASE plan promoted to a requisition + requisition_line.
- PROPOSED -> FIRMED status transition; re-firming is a no-op (skipped).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "FIRM-CUST", "name": "Firm Test"},
    )
    cust = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y-FIRM", "name": "Yarn Firm", "type": "YARN", "base_uom_id": uoms["KG"]},
    )
    yarn_p = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": yarn_p["id"],
            "code": "Y-FIRM-V",
            "name": "Yarn Firm V",
            "base_uom_id": uoms["KG"],
        },
    )
    yarn = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "F-FIRM", "name": "Fabric Firm", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "F-FIRM-V",
            "name": "Fabric Firm V",
            "base_uom_id": uoms["M"],
        },
    )
    fabric = r.json()
    r = authed.post(
        "/api/v1/master/boms",
        json={
            "code": "BOM-FIRM",
            "name": "Bom Firm",
            "product_id": fp["id"],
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

    return {"uoms": uoms, "cust": cust, "yarn": yarn, "fabric": fabric}


def test_firm_promotes_produce_to_demand_and_purchase_to_requisition(authed):
    ctx = _seed(authed)

    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-FIRM",
            "customer_id": ctx["cust"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": (date.today() + timedelta(days=21)).isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["fabric"]["id"],
            "qty_ordered": "100",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    assert r.status_code == 201

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    plans = authed.get("/api/v1/planning/material-plans").json()
    plan_ids = [p["id"] for p in plans]
    by_kind = {p["kind"]: p for p in plans}
    assert "PRODUCE" in by_kind
    assert "PURCHASE" in by_kind

    r = authed.post("/api/v1/planning/material-plans/firm", json={"plan_ids": plan_ids})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["firmed_count"] == 2
    assert len(body["production_demand_ids"]) == 1
    assert len(body["requisition_ids"]) == 1

    # PRODUCE -> production_demand for fabric variant
    r = authed.get("/api/v1/production/demands")
    demands = [d for d in r.json() if d["product_variant_id"] == ctx["fabric"]["id"]]
    assert len(demands) == 1
    assert demands[0]["source"] == "PLANNING"
    assert Decimal(demands[0]["qty"]) == Decimal("100.000000")

    # PURCHASE -> requisition + line for yarn variant (1000 m * 0.2 kg = 20 kg)
    r = authed.get("/api/v1/purchasing/requisitions")
    reqs = r.json()
    assert len(reqs) == 1
    req = reqs[0]
    r = authed.get("/api/v1/purchasing/requisition-lines")
    lines = [ln for ln in r.json() if ln["requisition_id"] == req["id"]]
    assert len(lines) == 1
    assert lines[0]["product_variant_id"] == ctx["yarn"]["id"]
    assert Decimal(lines[0]["qty"]) == Decimal("20.000000")

    # Plans flipped to FIRMED
    r = authed.get("/api/v1/planning/material-plans")
    statuses = {p["status"] for p in r.json()}
    assert statuses == {"FIRMED"}

    # Re-firming is a no-op (skipped count == 2, no new artifacts)
    r = authed.post("/api/v1/planning/material-plans/firm", json={"plan_ids": plan_ids})
    assert r.status_code == 200
    body = r.json()
    assert body["firmed_count"] == 0
    assert len(body["skipped_plan_ids"]) == 2

    r = authed.get("/api/v1/purchasing/requisitions")
    assert len(r.json()) == 1  # unchanged
