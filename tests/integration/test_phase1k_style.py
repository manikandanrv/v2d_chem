"""Phase 1k integration tests: Style Master (apparel).

Covers:
- Create Style header + axes (COLOR, SIZE) + axis values; explode the
  matrix into ProductVariants + StyleSku rows. Variant codes follow
  ``{style_number}-{COLOR}-{SIZE}``.
- Re-explode is idempotent.
- Adding a new axis value and re-exploding adds only the new cells.
- Consumption rules: universal default + per-size override; resolver
  picks the most-specific predicate per component.
- ``generate_bom_from_consumption`` writes a Bom + BomLine rows reachable
  by the existing ``master_service.resolve_bom`` resolver, so MRP/costing
  flow against a garment SKU works unchanged.
- 9-key catalog CRUD.
"""

from __future__ import annotations

from decimal import Decimal


def _bootstrap(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    return {"uoms": uoms}


def _make_fabric_component(authed, ctx):
    """A fabric component the style consumes."""
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "FB-CMP", "name": "Fabric component", "type": "FABRIC", "base_uom_id": ctx["uoms"]["M"]},
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "FB-CMP-NAT",
            "name": "Fabric NAT",
            "base_uom_id": ctx["uoms"]["M"],
        },
    )
    return r.json()


def _make_trim_component(authed, ctx):
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "TR-LBL", "name": "Trim label", "type": "ACCESSORY", "base_uom_id": ctx["uoms"]["PCS"]},
    )
    tp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": tp["id"],
            "code": "TR-LBL-1",
            "name": "Label 1",
            "base_uom_id": ctx["uoms"]["PCS"],
        },
    )
    return r.json()


def test_explode_style_matrix_creates_variants_and_skus(authed):
    ctx = _bootstrap(authed)

    r = authed.post(
        "/api/v1/master/styles",
        json={
            "style_number": "SS26-TS001",
            "name": "SS26 Tee 001",
            "season": "SS26",
            "brand": "ACME",
            "garment_type": "T-SHIRT",
            "fabric_type": "JERSEY-180",
            "gender": "MEN",
            "age_group": "ADULT",
            "fit": "REGULAR",
            "collection": "ESSENTIALS",
            "lifecycle": "DRAFT",
            "base_uom_code": "PCS",
        },
    )
    assert r.status_code == 201, r.text
    style = r.json()

    # 2 axes
    r = authed.post(
        "/api/v1/master/style-axes",
        json={"style_id": style["id"], "kind": "COLOR", "code": "COLOR", "name": "Color", "sequence": 1},
    )
    color_axis = r.json()
    r = authed.post(
        "/api/v1/master/style-axes",
        json={"style_id": style["id"], "kind": "SIZE", "code": "SIZE", "name": "Size", "sequence": 2},
    )
    size_axis = r.json()

    for code, name, seq in [("NAVY", "Navy", 1), ("WHITE", "White", 2)]:
        r = authed.post(
            "/api/v1/master/style-axis-values",
            json={"style_axis_id": color_axis["id"], "code": code, "name": name, "sequence": seq},
        )
        assert r.status_code == 201, r.text
    for code, name, seq in [("S", "Small", 1), ("M", "Medium", 2), ("L", "Large", 3)]:
        r = authed.post(
            "/api/v1/master/style-axis-values",
            json={"style_axis_id": size_axis["id"], "code": code, "name": name, "sequence": seq},
        )
        assert r.status_code == 201, r.text

    # Explode -> 2 colors x 3 sizes = 6 cells
    r = authed.post(f"/api/v1/master/styles/{style['id']}/explode")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created_variants"] == 6
    assert body["created_skus"] == 6

    r = authed.get(f"/api/v1/master/styles/{style['id']}/skus")
    skus = r.json()
    assert len(skus) == 6
    codes_by_axes = {(s["axis_values"]["COLOR"], s["axis_values"]["SIZE"]) for s in skus}
    assert codes_by_axes == {
        ("NAVY", "S"), ("NAVY", "M"), ("NAVY", "L"),
        ("WHITE", "S"), ("WHITE", "M"), ("WHITE", "L"),
    }

    # Variant codes shape: SS26-TS001-{COLOR}-{SIZE}
    r = authed.get("/api/v1/master/product-variants")
    variants = {v["code"]: v for v in r.json()}
    assert "SS26-TS001-NAVY-M" in variants
    assert variants["SS26-TS001-NAVY-M"]["product_id"] == style["product_id"]

    # Re-explode is idempotent
    r = authed.post(f"/api/v1/master/styles/{style['id']}/explode")
    assert r.status_code == 200
    assert r.json()["created_skus"] == 0

    # Add BLACK -> re-explode adds 3 cells
    r = authed.post(
        "/api/v1/master/style-axis-values",
        json={"style_axis_id": color_axis["id"], "code": "BLACK", "name": "Black", "sequence": 3},
    )
    assert r.status_code == 201
    r = authed.post(f"/api/v1/master/styles/{style['id']}/explode")
    assert r.status_code == 200
    assert r.json()["created_skus"] == 3

    r = authed.get(f"/api/v1/master/styles/{style['id']}/skus")
    assert len(r.json()) == 9


def test_consumption_resolver_picks_most_specific_predicate(authed):
    ctx = _bootstrap(authed)
    fabric = _make_fabric_component(authed, ctx)
    trim = _make_trim_component(authed, ctx)

    # Build a style with SIZE axis only
    r = authed.post(
        "/api/v1/master/styles",
        json={
            "style_number": "SS26-PT002",
            "name": "Pants 002",
            "garment_type": "PANTS",
            "base_uom_code": "PCS",
        },
    )
    style = r.json()
    r = authed.post(
        "/api/v1/master/style-axes",
        json={"style_id": style["id"], "kind": "SIZE", "code": "SIZE", "name": "Size"},
    )
    axis = r.json()
    for code in ("S", "M", "L"):
        authed.post(
            "/api/v1/master/style-axis-values",
            json={"style_axis_id": axis["id"], "code": code, "name": code},
        )
    r = authed.post(f"/api/v1/master/styles/{style['id']}/explode")
    assert r.status_code == 200

    # Universal fabric rule: 1.5 m + 5% scrap; per-size override for L: 1.7 m
    authed.post(
        "/api/v1/master/consumption-rules",
        json={
            "style_id": style["id"],
            "component_variant_id": fabric["id"],
            "axis_predicate": {},
            "qty_per_garment": "1.5",
            "uom_id": ctx["uoms"]["M"],
            "scrap_pct": "0.05",
        },
    )
    authed.post(
        "/api/v1/master/consumption-rules",
        json={
            "style_id": style["id"],
            "component_variant_id": fabric["id"],
            "axis_predicate": {"SIZE": "L"},
            "qty_per_garment": "1.7",
            "uom_id": ctx["uoms"]["M"],
            "scrap_pct": "0.05",
        },
    )
    # Trim: 1 label per garment, no override
    authed.post(
        "/api/v1/master/consumption-rules",
        json={
            "style_id": style["id"],
            "component_variant_id": trim["id"],
            "axis_predicate": {},
            "qty_per_garment": "1",
            "uom_id": ctx["uoms"]["PCS"],
            "scrap_pct": "0",
        },
    )

    # Size M, qty 10 -> fabric: 1.5 * 1.05 * 10 = 15.75; trim: 10 pcs
    r = authed.post(
        f"/api/v1/master/styles/{style['id']}/resolve-consumption",
        json={"axis_values": {"SIZE": "M"}, "qty": "10"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    by_var = {ln["component_variant_id"]: Decimal(ln["qty"]) for ln in body["lines"]}
    assert by_var[fabric["id"]] == Decimal("15.750000")
    assert by_var[trim["id"]] == Decimal("10.000000")

    # Size L, qty 10 -> fabric: 1.7 * 1.05 * 10 = 17.85
    r = authed.post(
        f"/api/v1/master/styles/{style['id']}/resolve-consumption",
        json={"axis_values": {"SIZE": "L"}, "qty": "10"},
    )
    body = r.json()
    by_var = {ln["component_variant_id"]: Decimal(ln["qty"]) for ln in body["lines"]}
    assert by_var[fabric["id"]] == Decimal("17.850000")


def test_generate_bom_from_consumption_resolves_via_existing_resolver(authed):
    ctx = _bootstrap(authed)
    fabric = _make_fabric_component(authed, ctx)

    r = authed.post(
        "/api/v1/master/styles",
        json={
            "style_number": "SS26-DR003",
            "name": "Dress 003",
            "garment_type": "DRESS",
            "base_uom_code": "PCS",
        },
    )
    style = r.json()
    r = authed.post(
        "/api/v1/master/style-axes",
        json={"style_id": style["id"], "kind": "SIZE", "code": "SIZE", "name": "Size"},
    )
    axis = r.json()
    for code in ("M", "L"):
        authed.post(
            "/api/v1/master/style-axis-values",
            json={"style_axis_id": axis["id"], "code": code, "name": code},
        )
    authed.post(f"/api/v1/master/styles/{style['id']}/explode")
    authed.post(
        "/api/v1/master/consumption-rules",
        json={
            "style_id": style["id"],
            "component_variant_id": fabric["id"],
            "axis_predicate": {},
            "qty_per_garment": "2.0",
            "uom_id": ctx["uoms"]["M"],
            "scrap_pct": "0.05",
        },
    )

    # Generate the BOM for SIZE=M and mark it default for that variant
    r = authed.post(
        f"/api/v1/master/styles/{style['id']}/generate-bom",
        json={
            "code": "BOM-DR003-M",
            "name": "BOM Dress 003 M",
            "axis_values": {"SIZE": "M"},
            "is_default": True,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["line_count"] == 1

    # Find the SKU's variant and call the existing resolver -> our new BOM
    r = authed.get(f"/api/v1/master/styles/{style['id']}/skus")
    sku_m = next(s for s in r.json() if s["axis_values"]["SIZE"] == "M")

    r = authed.post(
        "/api/v1/master/resolve/bom",
        json={"product_variant_id": sku_m["product_variant_id"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["code"] == "BOM-DR003-M"


def test_secondary_key_catalog_crud(authed):
    keys = [
        ("KEY1", "Season", 1, "season", True),
        ("KEY2", "Brand", 2, "brand", True),
        ("KEY3", "Garment Type", 3, "garment_type", True),
        ("KEY4", "Fabric Type", 4, "fabric_type", False),
        ("KEY5", "Style Number", 5, "style_number", True),
        ("KEY6", "Gender", 6, "gender", False),
        ("KEY7", "Age Group", 7, "age_group", False),
        ("KEY8", "Fit", 8, "fit", False),
        ("KEY9", "Collection", 9, "collection", False),
    ]
    for code, name, seq, col, req in keys:
        r = authed.post(
            "/api/v1/master/style-secondary-keys",
            json={
                "code": code,
                "name": name,
                "sequence": seq,
                "column_name": col,
                "is_required": req,
            },
        )
        assert r.status_code == 201, r.text

    r = authed.get("/api/v1/master/style-secondary-keys")
    catalog = sorted(r.json(), key=lambda k: k["sequence"])
    assert [k["column_name"] for k in catalog] == [
        "season", "brand", "garment_type", "fabric_type", "style_number",
        "gender", "age_group", "fit", "collection",
    ]
