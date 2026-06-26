"""Phase 3l.4 — material-flow sankey + lot lineage edges."""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"MF-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"MF-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wh = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": f"WH-{uuid.uuid4().hex[:5]}", "name": "WH"},
    ).json()
    loc = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": f"LOC-{uuid.uuid4().hex[:5]}", "name": "L", "kind": "BIN"},
    ).json()
    for fam in ("CUT", "SEW", "PACK"):
        authed.post(
            "/api/v1/base/work-centers",
            json={
                "plant_id": plant["id"],
                "code": f"WC-{fam}-{uuid.uuid4().hex[:4]}",
                "name": fam,
                "process_family": fam,
            },
        )
    yp = authed.post(
        "/api/v1/master/products",
        json={"code": f"Y-{uuid.uuid4().hex[:5]}", "name": "Yarn", "type": "YARN", "base_uom_id": uoms["KG"]},
    ).json()
    yarn = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": yp["id"], "code": yp["code"], "name": "Y", "base_uom_id": uoms["KG"]},
    ).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"F-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    fab = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    gp = authed.post(
        "/api/v1/master/products",
        json={"code": f"G-{uuid.uuid4().hex[:5]}", "name": "G", "type": "GARMENT", "base_uom_id": uoms["PCS"]},
    ).json()
    gv = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": gp["id"], "code": gp["code"], "name": "G", "base_uom_id": uoms["PCS"]},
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
    wcs = authed.get("/api/v1/base/work-centers").json()
    wc_by_fam = {w["process_family"]: w for w in wcs}
    for seq, code in [(10, "CUT"), (20, "SEW"), (30, "PACK")]:
        authed.post(
            "/api/v1/master/routing-operations",
            json={
                "routing_id": rt["id"],
                "sequence": seq,
                "code": code,
                "name": code,
                "work_center_id": wc_by_fam[code]["id"],
                "process_family": code,
                "run_minutes_per_uom": "0.10",
            },
        )

    bom = authed.post(
        "/api/v1/master/boms",
        json={
            "code": f"BOM-{uuid.uuid4().hex[:5]}",
            "name": "BOM",
            "product_id": gp["id"],
            "product_variant_id": gv["id"],
            "output_qty": "1",
            "is_default": True,
        },
    ).json()
    authed.post(
        "/api/v1/master/bom-lines",
        json={
            "bom_id": bom["id"],
            "sequence": 10,
            "component_variant_id": fab["id"],
            "qty": "1.4",
            "uom_id": uoms["M"],
            "operation_sequence": 10,
        },
    )

    # Receive 100 m of fabric so material can be issued.
    lot_in = authed.post(
        "/api/v1/inventory/lots",
        json={"code": f"FAB-IN-{uuid.uuid4().hex[:5]}", "product_variant_id": fab["id"]},
    ).json()
    authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": fab["id"],
            "lot_id": lot_in["id"],
            "location_id": loc["id"],
            "qty_primary": "200",
            "primary_uom_id": uoms["M"],
            "qty_length_m": "200",
        },
    )

    po = authed.post(
        "/api/v1/production/orders",
        json={
            "number": f"MO-MF-{uuid.uuid4().hex[:5]}",
            "product_variant_id": gv["id"],
            "qty_planned": "100",
            "uom_id": uoms["PCS"],
        },
    ).json()
    authed.post(f"/api/v1/production/orders/{po['id']}/release")
    return {"po": po, "fab": fab, "yarn": yarn, "gv": gv, "loc": loc, "lot_in": lot_in, "uoms": uoms}


def test_material_flow_falls_back_to_bom_when_no_actuals(authed):
    """Pre-issue, the sankey shows planned consumption from the BOM
    so the planner can preview the chain even before MES captures."""
    ctx = _seed(authed)
    r = authed.get(f"/api/v1/production/orders/{ctx['po']['id']}/material-flow")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["number"] == ctx["po"]["number"]
    # Step nodes for every routing op
    step_nodes = [n for n in body["nodes"] if n["kind"] == "step"]
    assert sorted(n["label"] for n in step_nodes) == ["CUT", "PACK", "SEW"]
    # Planned input edge: 100 PCS × 1.4 m/PCS = 140 m of fabric on op 10 (CUT)
    planned = [e for e in body["edges"] if e["kind"] == "planned"]
    assert len(planned) == 1
    e = planned[0]
    assert Decimal(e["qty"]) == Decimal("140")
    assert e["uom_code"] == "M"


def test_material_flow_uses_actuals_when_issued(authed):
    """Once a material issue lands, the sankey uses the issued
    quantity (and the lot id) instead of the BOM-planned edge."""
    ctx = _seed(authed)
    issue = authed.post(
        "/api/v1/production/material-issues",
        json={
            "production_order_id": ctx["po"]["id"],
            "product_variant_id": ctx["fab"]["id"],
            "lot_id": ctx["lot_in"]["id"],
            "location_id": ctx["loc"]["id"],
            "qty_primary": "120",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "120",
        },
    )
    assert issue.status_code == 201, issue.text

    r = authed.get(f"/api/v1/production/orders/{ctx['po']['id']}/material-flow")
    assert r.status_code == 200
    body = r.json()
    issued = [e for e in body["edges"] if e["kind"] == "issued"]
    assert len(issued) == 1
    e = issued[0]
    assert Decimal(e["qty"]) == Decimal("120")
    assert e["lot_id"] == ctx["lot_in"]["id"]


def test_traceability_returns_edges_for_sankey(authed):
    """Phase 3l.4 — traceability response now also returns explicit
    DAG edges so the front-end sankey can render without inferring
    topology from depth alone."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"TR-F-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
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
    authed.post(
        "/api/v1/inventory/traceability-links",
        json={"from_lot_id": parent["id"], "to_lot_id": child["id"], "relation": "DERIVED_FROM"},
    )
    r = authed.get(f"/api/v1/inventory/traceability/{child['id']}?direction=BACKWARD")
    assert r.status_code == 200, r.text
    body = r.json()
    assert any(e["from_lot_id"] == parent["id"] and e["to_lot_id"] == child["id"] for e in body["edges"])
