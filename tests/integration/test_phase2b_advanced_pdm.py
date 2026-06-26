"""Phase 2b integration tests: Advanced PDM.

Covers:
- Spec sheet + version creation + DRAFT → APPROVED transition. Approving
  V2 supersedes V1 and updates the parent's ``current_version_id``.
- Recipe + recipe steps; resolver picks the most specific matching
  recipe by selector (variant-specific beats family default; numeric
  ``gte``/``lte`` predicates work).
- Predicate engine v2: a routing/recipe selector with ``{GSM: {gte: 180}}``
  matches a variant with ``GSM=200`` and rejects ``GSM=120``.
- A routing_operation can attach a recipe via the new ``recipe_id`` FK.
"""

from __future__ import annotations


def _bootstrap(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "PDM-CO", "name": "PDM Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "PDM-P1", "name": "PDM Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "WC-DYE",
            "name": "Dye House",
            "process_family": "DYE",
        },
    )
    wc = r.json()

    r = authed.post(
        "/api/v1/master/products",
        json={"code": "F-PDM", "name": "Fabric PDM", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "F-PDM-180",
            "name": "Fabric 180",
            "base_uom_id": uoms["M"],
            "weight_uom_id": uoms["KG"],
            "gsm": "180",
        },
    )
    fab_180 = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "F-PDM-120",
            "name": "Fabric 120",
            "base_uom_id": uoms["M"],
            "weight_uom_id": uoms["KG"],
            "gsm": "120",
        },
    )
    fab_120 = r.json()
    return {"uoms": uoms, "plant": plant, "wc": wc, "product": fp, "fab_180": fab_180, "fab_120": fab_120}


def test_spec_sheet_versioning_publish_and_supersede(authed):
    ctx = _bootstrap(authed)

    r = authed.post(
        "/api/v1/master/spec-sheets",
        json={
            "code": "POM-FAB-180",
            "name": "POM Fabric 180gsm",
            "kind": "POM",
            "product_id": ctx["product"]["id"],
            "status": "DRAFT",
        },
    )
    assert r.status_code == 201, r.text
    sheet = r.json()
    assert sheet["current_version_id"] is None

    # Version 1 (DRAFT)
    r = authed.post(
        "/api/v1/master/spec-versions",
        json={
            "spec_sheet_id": sheet["id"],
            "content": {"chest": 50, "length": 70, "tolerance_cm": 0.5},
            "change_note": "initial draft",
        },
    )
    assert r.status_code == 201, r.text
    v1 = r.json()
    assert v1["version_no"] == 1
    assert v1["status"] == "DRAFT"

    # Approve v1 -> sheet ACTIVE, current_version_id set
    r = authed.post(
        "/api/v1/master/spec-versions/approve",
        json={"spec_version_id": v1["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["superseded_version_ids"] == []

    r = authed.get(f"/api/v1/master/spec-sheets/{sheet['id']}")
    assert r.json()["status"] == "ACTIVE"
    assert r.json()["current_version_id"] == v1["id"]

    # Version 2 (DRAFT)
    r = authed.post(
        "/api/v1/master/spec-versions",
        json={
            "spec_sheet_id": sheet["id"],
            "content": {"chest": 51, "length": 70.5, "tolerance_cm": 0.4},
            "change_note": "revised chest +1cm",
        },
    )
    v2 = r.json()
    assert v2["version_no"] == 2
    assert v2["status"] == "DRAFT"

    # Approve v2 -> v1 SUPERSEDED, sheet's current_version_id flips
    r = authed.post(
        "/api/v1/master/spec-versions/approve",
        json={"spec_version_id": v2["id"]},
    )
    body = r.json()
    assert v1["id"] in body["superseded_version_ids"]

    r = authed.get(f"/api/v1/master/spec-versions/{v1['id']}")
    assert r.json()["status"] == "SUPERSEDED"
    r = authed.get(f"/api/v1/master/spec-versions/{v2['id']}")
    assert r.json()["status"] == "APPROVED"
    r = authed.get(f"/api/v1/master/spec-sheets/{sheet['id']}")
    assert r.json()["current_version_id"] == v2["id"]

    # Re-approving v2 -> 409
    r = authed.post(
        "/api/v1/master/spec-versions/approve",
        json={"spec_version_id": v2["id"]},
    )
    assert r.status_code == 409


def test_recipe_resolver_picks_variant_specific_over_family(authed):
    ctx = _bootstrap(authed)

    # Family default DYEING recipe (no variant binding)
    r = authed.post(
        "/api/v1/master/recipes",
        json={
            "code": "DYE-DEFAULT",
            "name": "Default dyeing",
            "kind": "DYEING",
            "product_id": ctx["product"]["id"],
            "is_default": True,
            "status": "ACTIVE",
        },
    )
    family = r.json()
    # Variant-specific recipe for the 180gsm fabric
    r = authed.post(
        "/api/v1/master/recipes",
        json={
            "code": "DYE-180",
            "name": "Heavy dyeing for 180gsm",
            "kind": "DYEING",
            "product_id": ctx["product"]["id"],
            "product_variant_id": ctx["fab_180"]["id"],
            "selector": {},
            "status": "ACTIVE",
        },
    )
    specific = r.json()

    # 180gsm variant -> picks the variant-specific recipe
    r = authed.post(
        "/api/v1/master/resolve/recipe",
        json={
            "product_variant_id": ctx["fab_180"]["id"],
            "kind": "DYEING",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["id"] == specific["id"]

    # 120gsm variant -> falls back to the family default
    r = authed.post(
        "/api/v1/master/resolve/recipe",
        json={
            "product_variant_id": ctx["fab_120"]["id"],
            "kind": "DYEING",
        },
    )
    assert r.json()["id"] == family["id"]


def test_predicate_v2_operators_for_resolver(authed):
    ctx = _bootstrap(authed)

    # Two FINISHING recipes: heavy for GSM>=180, light otherwise
    r = authed.post(
        "/api/v1/master/recipes",
        json={
            "code": "FIN-HEAVY",
            "name": "Heavy finishing",
            "kind": "FINISHING",
            "product_id": ctx["product"]["id"],
            "selector": {"GSM": {"gte": 180}},
            "status": "ACTIVE",
        },
    )
    heavy = r.json()
    r = authed.post(
        "/api/v1/master/recipes",
        json={
            "code": "FIN-LIGHT",
            "name": "Light finishing",
            "kind": "FINISHING",
            "product_id": ctx["product"]["id"],
            "selector": {"GSM": {"lt": 180}},
            "status": "ACTIVE",
        },
    )
    light = r.json()

    # The resolver reads variant attributes via `get_variant_attributes`,
    # which consults `product_attribute_value` rows. We need to seed an
    # attribute "GSM" on each variant; the variant-level gsm column is a
    # denormalization, not surfaced to the rule engine.
    r = authed.post(
        "/api/v1/master/product-attributes",
        json={
            "product_id": ctx["product"]["id"],
            "code": "GSM",
            "name": "GSM",
            "data_type": "NUMBER",
        },
    )
    gsm_attr = r.json()
    authed.post(
        "/api/v1/master/product-attribute-values",
        json={
            "product_variant_id": ctx["fab_180"]["id"],
            "attribute_id": gsm_attr["id"],
            "value_number": "180",
        },
    )
    authed.post(
        "/api/v1/master/product-attribute-values",
        json={
            "product_variant_id": ctx["fab_120"]["id"],
            "attribute_id": gsm_attr["id"],
            "value_number": "120",
        },
    )

    r = authed.post(
        "/api/v1/master/resolve/recipe",
        json={
            "product_variant_id": ctx["fab_180"]["id"],
            "kind": "FINISHING",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["id"] == heavy["id"]

    r = authed.post(
        "/api/v1/master/resolve/recipe",
        json={
            "product_variant_id": ctx["fab_120"]["id"],
            "kind": "FINISHING",
        },
    )
    assert r.json()["id"] == light["id"]


def test_routing_operation_attaches_recipe(authed):
    ctx = _bootstrap(authed)

    r = authed.post(
        "/api/v1/master/recipes",
        json={
            "code": "DYE-PROC",
            "name": "Dye process",
            "kind": "DYEING",
            "product_id": ctx["product"]["id"],
            "is_default": True,
            "status": "ACTIVE",
        },
    )
    recipe = r.json()
    for seq, code, name in [(1, "BLEACH", "Bleach"), (2, "DYE", "Dye"), (3, "RINSE", "Rinse")]:
        r = authed.post(
            "/api/v1/master/recipe-steps",
            json={
                "recipe_id": recipe["id"],
                "sequence": seq,
                "code": code,
                "name": name,
                "work_center_id": ctx["wc"]["id"],
                "duration_minutes": "30",
                "temperature_c": "85",
            },
        )
        assert r.status_code == 201

    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-DYE",
            "name": "Dyeing routing",
            "product_id": ctx["product"]["id"],
            "is_default": True,
        },
    )
    routing = r.json()
    r = authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": routing["id"],
            "sequence": 10,
            "code": "DYE-OP",
            "name": "Dye operation",
            "work_center_id": ctx["wc"]["id"],
            "process_family": "DYE",
            "setup_minutes": "10",
            "run_minutes_per_uom": "0.10",
            "recipe_id": recipe["id"],
        },
    )
    assert r.status_code == 201, r.text
    op = r.json()
    assert op["recipe_id"] == recipe["id"]
