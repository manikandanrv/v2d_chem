"""Phase MMI-A — Stores & Inventory foundation.

Covers the new master + doc tables from
``docs/mmi/02.v2d-erp-mmi-stores-inventory-architecture.md``:

- ``inventory.item_category`` CRUD + hierarchy round-trip.
- ``inventory.reorder_policy`` CRUD + unique (variant, location).
- ``inventory.stock_count`` CRUD + state pattern validation.
- IAM action catalog enumerates the MMI-A vocabulary.

Workflow state transitions for StockCount land in MMI-C; this file
verifies only the CRUD surface.
"""

from __future__ import annotations

import uuid


def _seed_variant(authed) -> dict:
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    product = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": product["code"] + "-V1",
        "name": product["name"], "base_uom_id": uoms["KG"],
    }).json()
    return {"product": product, "variant": variant, "uoms": uoms}


def _seed_location(authed) -> dict:
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"MMI-{uuid.uuid4().hex[:5]}", "name": "MMI Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"MMI-P-{uuid.uuid4().hex[:5]}", "name": "MMI plant",
        "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"MMI-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    location = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MMI-L-{uuid.uuid4().hex[:5]}",
        "name": "Main store", "kind": "BIN",
    }).json()
    return {"plant": plant, "warehouse": wh, "location": location}


# ---------------------------------------------------------------------------
# Item Category
# ---------------------------------------------------------------------------


def test_item_category_hierarchy(authed):
    parent = authed.post("/api/v1/inventory/item-categories", json={
        "code": "RAW", "name": "Raw materials",
        "industry_domain": "textile",
    }).json()
    assert parent["default_issue_mode"] == "MANUAL"

    child = authed.post("/api/v1/inventory/item-categories", json={
        "code": "RAW-YRN", "name": "Yarn",
        "industry_domain": "textile",
        "parent_id": parent["id"],
        "default_rotation_policy": "FIFO",
    })
    assert child.status_code == 201, child.text
    assert child.json()["parent_id"] == parent["id"]

    rows = authed.get("/api/v1/inventory/item-categories").json()
    codes = {c["code"] for c in rows}
    assert {"RAW", "RAW-YRN"}.issubset(codes)


def test_item_category_rejects_invalid_enum(authed):
    r = authed.post("/api/v1/inventory/item-categories", json={
        "code": "BAD", "name": "Bad",
        "default_issue_mode": "TELEPORTATION",
    })
    assert r.status_code == 422, r.text


# ---------------------------------------------------------------------------
# Reorder Policy
# ---------------------------------------------------------------------------


def test_reorder_policy_round_trip(authed):
    ctx = _seed_variant(authed)
    loc = _seed_location(authed)

    r = authed.post("/api/v1/inventory/reorder-policies", json={
        "product_variant_id": ctx["variant"]["id"],
        "location_id": loc["location"]["id"],
        "min_qty": "100", "max_qty": "500", "reorder_qty": "200",
        "reorder_uom_id": ctx["uoms"]["KG"],
        "safety_stock_qty": "50", "lead_time_days": 14,
        "replenishment_type": "PURCHASE",
    })
    assert r.status_code == 201, r.text
    policy = r.json()
    assert policy["replenishment_type"] == "PURCHASE"


def test_reorder_policy_unique_per_variant_location(authed):
    ctx = _seed_variant(authed)
    loc = _seed_location(authed)
    body = {
        "product_variant_id": ctx["variant"]["id"],
        "location_id": loc["location"]["id"],
        "min_qty": "10", "reorder_qty": "50",
    }
    r = authed.post("/api/v1/inventory/reorder-policies", json=body)
    assert r.status_code == 201, r.text
    r = authed.post("/api/v1/inventory/reorder-policies", json=body)
    assert r.status_code in (400, 409, 422), r.text


# ---------------------------------------------------------------------------
# Stock Count
# ---------------------------------------------------------------------------


def test_stock_count_crud(authed):
    loc = _seed_location(authed)

    r = authed.post("/api/v1/inventory/stock-counts", json={
        "number": f"SC-{uuid.uuid4().hex[:6]}",
        "location_id": loc["location"]["id"],
        "scope": "CYCLE",
    })
    assert r.status_code == 201, r.text
    sc = r.json()
    assert sc["status"] == "PLANNED"

    # PATCH workflow state (MMI-C will run transitions through a
    # service; for now CRUD allows direct status edits).
    r = authed.patch(f"/api/v1/inventory/stock-counts/{sc['id']}", json={
        "status": "IN_COUNT",
    })
    assert r.status_code == 200, r.text


def test_stock_count_invalid_scope_rejected(authed):
    loc = _seed_location(authed)
    r = authed.post("/api/v1/inventory/stock-counts", json={
        "number": f"SC-BAD-{uuid.uuid4().hex[:5]}",
        "location_id": loc["location"]["id"],
        "scope": "UNIVERSE",
    })
    assert r.status_code == 422, r.text


def test_stock_count_line_round_trip(authed):
    loc = _seed_location(authed)
    ctx = _seed_variant(authed)
    sc = authed.post("/api/v1/inventory/stock-counts", json={
        "number": f"SC-L-{uuid.uuid4().hex[:5]}",
        "location_id": loc["location"]["id"],
    }).json()
    r = authed.post("/api/v1/inventory/stock-count-lines", json={
        "stock_count_id": sc["id"],
        "product_variant_id": ctx["variant"]["id"],
        "system_qty": "120.5",
        "counted_qty": "118.0",
        "variance_qty": "-2.5",
        "primary_uom_id": ctx["uoms"]["KG"],
    })
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------------------
# IAM catalog
# ---------------------------------------------------------------------------


def test_action_catalog_includes_mmi_a_vocabulary(authed):
    body = authed.get("/api/v1/iam/actions").json()
    ids = {a["action"] for a in body["actions"]}
    for must_have in [
        "inventory:item-category.read",
        "inventory:item-category.create",
        "inventory:reorder-policy.create",
        "inventory:stock-count.read",
        "inventory:stock-count.start",
        "inventory:stock-count.freeze",
        "inventory:stock-count.approve",
        "inventory:stock-count.post",
        "inventory:stock-adjustment-doc.approve",
        "inventory:wastage-declaration.create",
        "inventory:reservation.release",
        "inventory:bom-explosion-run.run",
        "inventory:qr-label.scan",
    ]:
        assert must_have in ids, f"missing {must_have}"
