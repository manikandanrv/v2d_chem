"""Phase MI-1 — Materials & Inventory foundation.

Covers the schema + endpoints from
``docs/design/materials_inventory_plan.md`` §4:

- ``core.machine`` CRUD + unique-code-per-tenant.
- ``master.material_supplier`` M:N round-trip + helper lookups.
- IAM action catalog enumerates the new vocabulary.

Workflow phases (MI-2 / MI-3 / MI-4) ship later; this test file
just protects the foundation.
"""

from __future__ import annotations

import uuid


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _bootstrap_plant_wc(authed) -> dict:
    """Create one plant + one work center we can attach a Machine to."""
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"MI-O-{uuid.uuid4().hex[:5]}", "name": "MI org", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"MI-P-{uuid.uuid4().hex[:5]}", "name": "MI plant",
        "org_unit_id": org["id"],
    }).json()
    wc = authed.post("/api/v1/base/work-centers", json={
        "plant_id": plant["id"],
        "code": f"MI-W-{uuid.uuid4().hex[:5]}",
        "name": "MI work centre",
        "process_family": "KNITTING",
    }).json()
    return {"org": org, "plant": plant, "wc": wc}


def _bootstrap_material_and_supplier(authed) -> dict:
    """Create a YARN product + variant + a supplier we can bind."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    product = authed.post("/api/v1/master/products", json={
        "code": f"MAT-{uuid.uuid4().hex[:5]}", "name": "30s combed cotton",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"],
        "code": product["code"] + "-V1",
        "name": product["name"] + " · V1",
        "base_uom_id": uoms["KG"],
    }).json()
    supplier = authed.post("/api/v1/partners/suppliers", json={
        "code": f"SUP-{uuid.uuid4().hex[:5]}", "name": "Mill A",
        "payment_terms_days": 30,
    }).json()
    return {"product": product, "variant": variant, "supplier": supplier}


# ---------------------------------------------------------------------------
# Machine CRUD
# ---------------------------------------------------------------------------


def test_machine_crud_round_trip(authed):
    ctx = _bootstrap_plant_wc(authed)

    r = authed.post("/api/v1/base/machines", json={
        "plant_id": ctx["plant"]["id"],
        "work_center_id": ctx["wc"]["id"],
        "code": "LOOM-01", "name": "Loom 01",
        "machine_type": "AIR_JET_LOOM",
        "capacity_per_hour": "120",
        "capacity_uom": "M",
    })
    assert r.status_code == 201, r.text
    machine = r.json()
    assert machine["status"] == "ACTIVE"

    # Patch the status + capacity.
    r = authed.patch(f"/api/v1/base/machines/{machine['id']}", json={
        "status": "MAINTENANCE", "capacity_per_hour": "100",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "MAINTENANCE"

    # List endpoint shows the machine.
    r = authed.get("/api/v1/base/machines")
    assert any(m["code"] == "LOOM-01" for m in r.json())


def test_machine_unique_code_per_tenant(authed):
    ctx = _bootstrap_plant_wc(authed)
    base = {
        "plant_id": ctx["plant"]["id"],
        "work_center_id": ctx["wc"]["id"],
        "code": "DUP-CODE", "name": "First",
    }
    r = authed.post("/api/v1/base/machines", json=base)
    assert r.status_code == 201, r.text
    r = authed.post("/api/v1/base/machines", json={**base, "name": "Second"})
    assert r.status_code in (400, 409, 422), r.text


def test_machine_status_pattern_validated(authed):
    ctx = _bootstrap_plant_wc(authed)
    r = authed.post("/api/v1/base/machines", json={
        "plant_id": ctx["plant"]["id"],
        "work_center_id": ctx["wc"]["id"],
        "code": "BAD-STAT", "name": "Bad",
        "status": "RUNNING",
    })
    assert r.status_code == 422, r.text


# ---------------------------------------------------------------------------
# MaterialSupplier M:N
# ---------------------------------------------------------------------------


def test_material_supplier_round_trip(authed):
    ctx = _bootstrap_material_and_supplier(authed)

    r = authed.post("/api/v1/master/material-suppliers", json={
        "product_variant_id": ctx["variant"]["id"],
        "supplier_id": ctx["supplier"]["id"],
        "supplier_part_number": "30S-CMB-001",
        "last_unit_price": "4.80",
        "currency": "USD",
        "lead_time_days": 21,
        "is_preferred": True,
    })
    assert r.status_code == 201, r.text
    link = r.json()
    assert link["is_preferred"] is True

    # Lookup: suppliers for this material.
    r = authed.get(f"/api/v1/master/materials/{ctx['variant']['id']}/suppliers")
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["supplier_id"] == ctx["supplier"]["id"]

    # Inverse: materials this supplier carries.
    r = authed.get(f"/api/v1/master/materials/by-supplier/{ctx['supplier']['id']}")
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["product_variant_id"] == ctx["variant"]["id"]


def test_material_supplier_unique_pair_per_tenant(authed):
    ctx = _bootstrap_material_and_supplier(authed)
    body = {
        "product_variant_id": ctx["variant"]["id"],
        "supplier_id": ctx["supplier"]["id"],
    }
    r = authed.post("/api/v1/master/material-suppliers", json=body)
    assert r.status_code == 201, r.text
    r = authed.post("/api/v1/master/material-suppliers", json=body)
    assert r.status_code in (400, 409, 422), r.text


def test_material_supplier_orders_preferred_first(authed):
    ctx = _bootstrap_material_and_supplier(authed)
    # Second supplier
    sup2 = authed.post("/api/v1/partners/suppliers", json={
        "code": f"SUP-{uuid.uuid4().hex[:5]}", "name": "Mill B",
    }).json()

    authed.post("/api/v1/master/material-suppliers", json={
        "product_variant_id": ctx["variant"]["id"],
        "supplier_id": ctx["supplier"]["id"],
        "is_preferred": False, "last_unit_price": "5.00",
    })
    authed.post("/api/v1/master/material-suppliers", json={
        "product_variant_id": ctx["variant"]["id"],
        "supplier_id": sup2["id"],
        "is_preferred": True, "last_unit_price": "4.50",
    })

    r = authed.get(f"/api/v1/master/materials/{ctx['variant']['id']}/suppliers")
    rows = r.json()
    assert rows[0]["supplier_id"] == sup2["id"]  # preferred first


# ---------------------------------------------------------------------------
# IAM action catalog
# ---------------------------------------------------------------------------


def test_action_catalog_includes_mi1_vocabulary(authed):
    r = authed.get("/api/v1/iam/actions")
    assert r.status_code == 200
    ids = {a["action"] for a in r.json()["actions"]}
    for must_have in [
        "inventory:material.read", "inventory:material.create",
        "inventory:material-supplier.create",
        "core:machine.read", "core:machine.create", "core:machine.disable",
        "production:material-request.create",
        "production:material-request.approve",
        "production:material-request.issue",
        "production:material-return.create",
        "purchase:po.ocr-scan",
    ]:
        assert must_have in ids, f"missing {must_have}"
