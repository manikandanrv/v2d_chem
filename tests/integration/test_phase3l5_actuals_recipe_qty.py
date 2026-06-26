"""Phase 3l.5 — planning sophistication.

Three deliverables, one test file:

1. ``GET /production/orders/{id}/route-critical-path`` enriches each
   step with ``actual_minutes`` / ``variance_minutes`` / ``is_actual``
   sourced from ``prod_op_log``.
2. ``GET /production/orders/{id}/material-flow`` emits an additional
   ``kind="recipe"`` edge for every routing op that binds a master
   recipe — so chemicals/dyes show up alongside BOM/issued edges.
3. ``GET /inventory/traceability/{lot_id}`` decorates each node with
   ``qty_on_hand`` (sum of inventory_balance.qty_primary) so the
   lineage sankey can label nodes by current stock.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal


def _bootstrap_minimal_mo(authed):
    """Org/plant/work-centers/products/routing/BOM/MO scaffold reused
    by the route-CP and material-flow tests."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"P5-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"P5-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wh = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": f"WH-{uuid.uuid4().hex[:5]}", "name": "WH"},
    ).json()
    loc = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": f"LOC-{uuid.uuid4().hex[:5]}", "name": "L", "kind": "BIN"},
    ).json()
    wcs = {}
    for fam in ("DYE", "PACK"):
        wc = authed.post(
            "/api/v1/base/work-centers",
            json={
                "plant_id": plant["id"],
                "code": f"WC-{fam}-{uuid.uuid4().hex[:4]}",
                "name": fam,
                "process_family": fam,
            },
        ).json()
        wcs[fam] = wc

    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"FB-{uuid.uuid4().hex[:5]}", "name": "Fabric", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    fab = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "Fabric", "base_uom_id": uoms["M"]},
    ).json()
    gp = authed.post(
        "/api/v1/master/products",
        json={"code": f"GR-{uuid.uuid4().hex[:5]}", "name": "Garment", "type": "GARMENT", "base_uom_id": uoms["PCS"]},
    ).json()
    gv = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": gp["id"], "code": gp["code"], "name": "Garment", "base_uom_id": uoms["PCS"]},
    ).json()
    # Chemical variant (off-BOM) for the recipe edges
    cp = authed.post(
        "/api/v1/master/products",
        json={"code": f"CHEM-{uuid.uuid4().hex[:5]}", "name": "Dye", "type": "CHEMICAL", "base_uom_id": uoms["KG"]},
    ).json()
    chem = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": cp["id"], "code": cp["code"], "name": "Dye", "base_uom_id": uoms["KG"]},
    ).json()

    rt = authed.post(
        "/api/v1/master/routings",
        json={
            "code": f"RT-{uuid.uuid4().hex[:5]}",
            "name": "RT",
            "product_id": gp["id"],
            "product_variant_id": gv["id"],
            "is_default": True,
        },
    ).json()
    return {
        "uoms": uoms,
        "org": org,
        "plant": plant,
        "loc": loc,
        "wcs": wcs,
        "fab": fab,
        "gv": gv,
        "gp": gp,
        "chem": chem,
        "rt": rt,
    }


def _release_mo(authed, ctx, *, qty_planned="100"):
    bom = authed.post(
        "/api/v1/master/boms",
        json={
            "code": f"BOM-{uuid.uuid4().hex[:5]}",
            "name": "BOM",
            "product_id": ctx["gp"]["id"],
            "product_variant_id": ctx["gv"]["id"],
            "output_qty": "1",
            "is_default": True,
        },
    ).json()
    authed.post(
        "/api/v1/master/bom-lines",
        json={
            "bom_id": bom["id"],
            "sequence": 10,
            "component_variant_id": ctx["fab"]["id"],
            "qty": "1.4",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    po = authed.post(
        "/api/v1/production/orders",
        json={
            "number": f"MO-P5-{uuid.uuid4().hex[:5]}",
            "product_variant_id": ctx["gv"]["id"],
            "qty_planned": qty_planned,
            "uom_id": ctx["uoms"]["PCS"],
            "planned_start": date.today().isoformat(),
            "planned_end": (date.today() + timedelta(days=2)).isoformat(),
        },
    ).json()
    authed.post(f"/api/v1/production/orders/{po['id']}/release")
    return po


# ---------------------------------------------------------------------------
# 1) Route-CP actuals
# ---------------------------------------------------------------------------


def test_route_cp_emits_actual_minutes_after_complete(authed):
    """After completing the first op, the route-CP response carries
    a final ``actual_minutes`` for that step (``is_actual=True``)
    and the variance reflects the gap from authored.

    Phase 1f only logs OP_END today; the service derives the start
    from the MO's ``planned_start`` for op #1. So actual_minutes is
    a function of (now - planned_start) in minutes — we just assert
    the field is populated and finite.
    """
    ctx = _bootstrap_minimal_mo(authed)
    for seq, fam, run in [(10, "DYE", "0.10"), (20, "PACK", "0.05")]:
        authed.post(
            "/api/v1/master/routing-operations",
            json={
                "routing_id": ctx["rt"]["id"],
                "sequence": seq,
                "code": fam,
                "name": fam,
                "work_center_id": ctx["wcs"][fam]["id"],
                "process_family": fam,
                "run_minutes_per_uom": run,
            },
        )
    po = _release_mo(authed, ctx, qty_planned="100")

    ops = authed.get(f"/api/v1/production/orders/{po['id']}/operations").json()
    assert [o["code"] for o in ops] == ["DYE", "PACK"]

    # Pre-completion: actuals are absent for both ops.
    pre = authed.get(f"/api/v1/production/orders/{po['id']}/route-critical-path").json()
    assert pre["steps"][0]["actual_minutes"] is None
    assert pre["steps"][0]["is_actual"] is False
    assert pre["steps"][0]["variance_minutes"] is None

    # Complete op #1.
    r = authed.post(
        "/api/v1/production/operations/complete",
        json={"production_operation_id": ops[0]["id"], "qty_good": "100"},
    )
    assert r.status_code == 200, r.text

    post = authed.get(f"/api/v1/production/orders/{po['id']}/route-critical-path").json()
    s0 = post["steps"][0]
    assert s0["actual_minutes"] is not None, s0
    assert s0["is_actual"] is True
    assert Decimal(s0["actual_minutes"]) >= Decimal("0")
    # Variance == actual - authored (10 minutes for op #1: 100 × 0.10).
    assert Decimal(s0["variance_minutes"]) == (
        Decimal(s0["actual_minutes"]) - Decimal(s0["duration_minutes"])
    ).quantize(Decimal("0.01"))

    # Op #2 still pending — no actuals.
    s1 = post["steps"][1]
    assert s1["actual_minutes"] is None
    assert s1["is_actual"] is False


# ---------------------------------------------------------------------------
# 2) Material-flow recipe edges
# ---------------------------------------------------------------------------


def test_material_flow_emits_recipe_edges_for_recipe_bound_ops(authed):
    """Routing ops with ``recipe_id`` add one edge per recipe step
    (with ``kind="recipe"``) so dyes/chemicals show up on the sankey
    even when they aren't on the BOM.

    Setup: a DYE op bound to a recipe with one step consuming
    ``0.05 KG`` of dye per unit. With qty_planned=100, we expect a
    5 KG recipe edge from chem → DYE.
    """
    ctx = _bootstrap_minimal_mo(authed)

    # Recipe with one chemical step.
    recipe = authed.post(
        "/api/v1/master/recipes",
        json={
            "code": f"REC-{uuid.uuid4().hex[:5]}",
            "name": "REC",
            "kind": "DYEING",
            "product_id": ctx["gp"]["id"],
            "product_variant_id": ctx["gv"]["id"],
            "is_default": True,
        },
    ).json()
    authed.post(
        "/api/v1/master/recipe-steps",
        json={
            "recipe_id": recipe["id"],
            "sequence": 10,
            "code": "DOSE",
            "name": "DOSE",
            "duration_minutes": "30",
            "component_variant_id": ctx["chem"]["id"],
            "qty_per_unit": "0.05",
            "uom_id": ctx["uoms"]["KG"],
        },
    )

    # Routing op binds the recipe.
    authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": ctx["rt"]["id"],
            "sequence": 10,
            "code": "DYE",
            "name": "DYE",
            "work_center_id": ctx["wcs"]["DYE"]["id"],
            "process_family": "DYE",
            "run_minutes_per_uom": "0.20",
            "recipe_id": recipe["id"],
        },
    )
    authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": ctx["rt"]["id"],
            "sequence": 20,
            "code": "PACK",
            "name": "PACK",
            "work_center_id": ctx["wcs"]["PACK"]["id"],
            "process_family": "PACK",
            "run_minutes_per_uom": "0.05",
        },
    )

    po = _release_mo(authed, ctx, qty_planned="100")
    body = authed.get(f"/api/v1/production/orders/{po['id']}/material-flow").json()

    recipe_edges = [e for e in body["edges"] if e["kind"] == "recipe"]
    assert len(recipe_edges) == 1, body["edges"]
    e = recipe_edges[0]
    # 100 units × 0.05 KG/unit = 5 KG
    assert Decimal(e["qty"]) == Decimal("5.00")
    assert e["uom_code"] == "KG"
    assert e["lot_id"] is None  # recipe consumption isn't lot-tracked here
    # Targeted at the DYE step
    step_targets = {n["id"]: n["label"] for n in body["nodes"] if n["kind"] == "step"}
    assert step_targets[e["target"]] == "DYE"


# ---------------------------------------------------------------------------
# 3) Lineage qty-on-hand per node
# ---------------------------------------------------------------------------


def test_traceability_decorates_nodes_with_qty_on_hand(authed):
    """Every traceability node carries ``qty_on_hand`` summed from
    ``inventory_balance``. Lots with no balance row report ``None``;
    lots with stock report the number and a UoM code."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"TR5-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"TR5-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wh = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": f"WH-{uuid.uuid4().hex[:5]}", "name": "WH"},
    ).json()
    loc = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": f"LOC-{uuid.uuid4().hex[:5]}", "name": "L", "kind": "BIN"},
    ).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"TR5-F-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    fv = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    parent = authed.post(
        "/api/v1/inventory/lots",
        json={"code": f"PARENT-{uuid.uuid4().hex[:5]}", "product_variant_id": fv["id"]},
    ).json()
    child = authed.post(
        "/api/v1/inventory/lots",
        json={"code": f"CHILD-{uuid.uuid4().hex[:5]}", "product_variant_id": fv["id"]},
    ).json()
    # Parent has 75 m on hand at loc; child has none.
    authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": fv["id"],
            "lot_id": parent["id"],
            "location_id": loc["id"],
            "qty_primary": "75",
            "primary_uom_id": uoms["M"],
            "qty_length_m": "75",
        },
    )
    authed.post(
        "/api/v1/inventory/traceability-links",
        json={"from_lot_id": parent["id"], "to_lot_id": child["id"], "relation": "DERIVED_FROM"},
    )

    body = authed.get(f"/api/v1/inventory/traceability/{child['id']}?direction=BACKWARD").json()
    by_lot = {n["lot_id"]: n for n in body["nodes"]}
    parent_node = by_lot[parent["id"]]
    child_node = by_lot[child["id"]]

    assert Decimal(parent_node["qty_on_hand"]) == Decimal("75")
    assert parent_node["uom_code"] == "M"
    assert child_node["qty_on_hand"] is None
    assert child_node["uom_code"] is None
