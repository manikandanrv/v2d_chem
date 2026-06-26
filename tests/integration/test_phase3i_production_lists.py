"""Phase 3i: production secondary list endpoints.

The Phase 1f mutation paths (issue material, declare output) didn't
ship list endpoints — they were one-shot operations the AI/MES layer
called. The web Production page now needs history surfaces, so we
expose ``GET /production/material-issues`` and ``GET /production/outputs``.
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed_basic(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"P3I-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"P3I-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wh = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": f"WH-{uuid.uuid4().hex[:5]}", "name": "WH"},
    ).json()
    loc = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": f"LOC-{uuid.uuid4().hex[:5]}", "name": "L", "kind": "BIN"},
    ).json()
    yarn_p = authed.post(
        "/api/v1/master/products",
        json={"code": f"Y-{uuid.uuid4().hex[:5]}", "name": "Y", "type": "YARN", "base_uom_id": uoms["KG"]},
    ).json()
    yarn = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": yarn_p["id"], "code": yarn_p["code"], "name": "Y", "base_uom_id": uoms["KG"]},
    ).json()
    fab_p = authed.post(
        "/api/v1/master/products",
        json={"code": f"F-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    fab = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fab_p["id"], "code": fab_p["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    # Receive yarn so the issue can succeed.
    lot = authed.post(
        "/api/v1/inventory/lots",
        json={"code": f"LOT-{uuid.uuid4().hex[:5]}", "product_variant_id": yarn["id"]},
    ).json()
    authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": yarn["id"],
            "lot_id": lot["id"],
            "location_id": loc["id"],
            "qty_primary": "100",
            "primary_uom_id": uoms["KG"],
            "qty_weight_kg": "100",
        },
    )
    po = authed.post(
        "/api/v1/production/orders",
        json={
            "number": f"MO-{uuid.uuid4().hex[:5]}",
            "product_variant_id": fab["id"],
            "qty_planned": "50",
            "uom_id": uoms["M"],
        },
    ).json()
    authed.post(f"/api/v1/production/orders/{po['id']}/release")
    return {"po": po, "yarn": yarn, "fab": fab, "lot": lot, "loc": loc, "uoms": uoms}


def test_list_material_issues_returns_history(authed):
    ctx = _seed_basic(authed)
    r = authed.post(
        "/api/v1/production/material-issues",
        json={
            "production_order_id": ctx["po"]["id"],
            "product_variant_id": ctx["yarn"]["id"],
            "lot_id": ctx["lot"]["id"],
            "location_id": ctx["loc"]["id"],
            "qty_primary": "10",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "10",
        },
    )
    assert r.status_code == 201, r.text

    r = authed.get("/api/v1/production/material-issues")
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) >= 1
    issued = next(
        x for x in rows if x["production_order_id"] == ctx["po"]["id"]
    )
    assert Decimal(issued["qty_primary"]) == Decimal("10")
    assert issued["lot_id"] == ctx["lot"]["id"]


def test_list_outputs_returns_history(authed):
    ctx = _seed_basic(authed)
    r = authed.post(
        "/api/v1/production/outputs",
        json={
            "production_order_id": ctx["po"]["id"],
            "product_variant_id": ctx["fab"]["id"],
            "location_id": ctx["loc"]["id"],
            "qty_primary": "20",
            "primary_uom_id": ctx["uoms"]["M"],
            "output_lot_code": f"OUT-{uuid.uuid4().hex[:5]}",
        },
    )
    assert r.status_code == 201, r.text

    r = authed.get("/api/v1/production/outputs")
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) >= 1
    out = next(x for x in rows if x["production_order_id"] == ctx["po"]["id"])
    assert Decimal(out["qty_primary"]) == Decimal("20")
    assert out["lot_id"] is not None  # auto-created by the output_lot_code


def test_list_subcontract_jobs_returns_history(authed):
    """Sanity check that the existing /subcontract-jobs CRUD list
    still works — the web page binds to it."""
    ctx = _seed_basic(authed)
    supplier = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": f"S-{uuid.uuid4().hex[:5]}", "name": "Supplier"},
    ).json()
    r = authed.post(
        "/api/v1/production/subcontract-jobs",
        json={
            "number": f"SC-{uuid.uuid4().hex[:5]}",
            "production_order_id": ctx["po"]["id"],
            "supplier_id": supplier["id"],
            "dispatch_qty": "5",
            "status": "PLANNED",
        },
    )
    assert r.status_code == 201, r.text

    r = authed.get("/api/v1/production/subcontract-jobs")
    assert r.status_code == 200
    rows = r.json()
    assert any(j["production_order_id"] == ctx["po"]["id"] for j in rows)
