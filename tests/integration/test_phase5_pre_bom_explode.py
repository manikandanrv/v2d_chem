"""Phase 5 C-pre — recursive BOM explode + where-used.

Covers:
1. Explode a single-level BOM with scrap → qty_extended carries scrap
2. Explode a 2-level BOM (garment → fabric → yarn) recurses correctly
3. Cycle detection raises 400 when variant references itself
4. max_depth=1 stops at the first level even with sub-BOMs available
5. where-used returns every BOM consuming a given component
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _bootstrap(authed):
    """Org/plant + 3 product variants (yarn, fabric, garment) so we
    can wire 2-level BOMs."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"BX-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    authed.post(
        "/api/v1/base/plants",
        json={"code": f"BX-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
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
        json={"code": f"F-{uuid.uuid4().hex[:5]}", "name": "Fabric", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    fab = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    gp = authed.post(
        "/api/v1/master/products",
        json={"code": f"G-{uuid.uuid4().hex[:5]}", "name": "Garment", "type": "GARMENT", "base_uom_id": uoms["PCS"]},
    ).json()
    grm = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": gp["id"], "code": gp["code"], "name": "G", "base_uom_id": uoms["PCS"]},
    ).json()
    return {"uoms": uoms, "yarn": yarn, "fabric": fab, "garment": grm,
            "yp": yp, "fp": fp, "gp": gp}


def _bom(authed, *, code, product, variant, lines):
    """Helper: create BOM + lines with is_default=True so explode picks
    them up."""
    bom = authed.post(
        "/api/v1/master/boms",
        json={
            "code": code,
            "name": code,
            "product_id": product["id"],
            "product_variant_id": variant["id"],
            "output_qty": "1",
            "is_default": True,
        },
    ).json()
    for i, ln in enumerate(lines, start=1):
        authed.post(
            "/api/v1/master/bom-lines",
            json={
                "bom_id": bom["id"],
                "sequence": i,
                "component_variant_id": ln["component_variant_id"],
                "qty": ln["qty"],
                "uom_id": ln["uom_id"],
                "scrap_pct": ln.get("scrap_pct", "0"),
            },
        )
    return bom


def test_single_level_explode_applies_scrap(authed):
    ctx = _bootstrap(authed)
    bom = _bom(
        authed,
        code=f"BOM-G-{uuid.uuid4().hex[:5]}",
        product=ctx["gp"],
        variant=ctx["garment"],
        lines=[
            {
                "component_variant_id": ctx["fabric"]["id"],
                "qty": "1.4",
                "uom_id": ctx["uoms"]["M"],
                "scrap_pct": "10",  # 10% scrap → extended × 1.10
            }
        ],
    )
    body = authed.post(
        f"/api/v1/master/boms/{bom['id']}/explode",
        json={"qty": "100", "max_depth": 6},
    )
    assert body.status_code == 200, body.text
    data = body.json()
    # 100 garments × 1.4 m fabric × 1.10 (scrap) = 154 m
    assert len(data["lines"]) == 1
    line = data["lines"][0]
    assert Decimal(line["qty_extended"]) == Decimal("154.000000")
    assert line["sub_bom"] is None  # fabric has no BOM yet


def test_two_level_explode_recurses(authed):
    """Garment → 1.4 m fabric → 0.5 kg yarn per metre.
    100 garments should explode to 70 kg yarn (100 × 1.4 × 0.5)."""
    ctx = _bootstrap(authed)
    fabric_bom = _bom(
        authed,
        code=f"BOM-F-{uuid.uuid4().hex[:5]}",
        product=ctx["fp"],
        variant=ctx["fabric"],
        lines=[
            {
                "component_variant_id": ctx["yarn"]["id"],
                "qty": "0.5",
                "uom_id": ctx["uoms"]["KG"],
            }
        ],
    )
    garment_bom = _bom(
        authed,
        code=f"BOM-G-{uuid.uuid4().hex[:5]}",
        product=ctx["gp"],
        variant=ctx["garment"],
        lines=[
            {
                "component_variant_id": ctx["fabric"]["id"],
                "qty": "1.4",
                "uom_id": ctx["uoms"]["M"],
            }
        ],
    )
    body = authed.post(
        f"/api/v1/master/boms/{garment_bom['id']}/explode",
        json={"qty": "100", "max_depth": 6},
    ).json()
    fab_line = body["lines"][0]
    assert Decimal(fab_line["qty_extended"]) == Decimal("140.000000")
    assert fab_line["sub_bom"] is not None
    assert fab_line["sub_bom"]["bom_id"] == fabric_bom["id"]
    yarn_line = fab_line["sub_bom"]["lines"][0]
    # 140 m × 0.5 kg/m = 70 kg
    assert Decimal(yarn_line["qty_extended"]) == Decimal("70.000000")


def test_max_depth_1_stops_at_first_level(authed):
    """Same 2-level setup but ask for depth=1 → fabric line shows
    sub_bom = null (we didn't recurse)."""
    ctx = _bootstrap(authed)
    _bom(
        authed,
        code=f"BOM-F-{uuid.uuid4().hex[:5]}",
        product=ctx["fp"],
        variant=ctx["fabric"],
        lines=[
            {"component_variant_id": ctx["yarn"]["id"], "qty": "0.5", "uom_id": ctx["uoms"]["KG"]}
        ],
    )
    grm_bom = _bom(
        authed,
        code=f"BOM-G-{uuid.uuid4().hex[:5]}",
        product=ctx["gp"],
        variant=ctx["garment"],
        lines=[
            {"component_variant_id": ctx["fabric"]["id"], "qty": "1.4", "uom_id": ctx["uoms"]["M"]}
        ],
    )
    data = authed.post(
        f"/api/v1/master/boms/{grm_bom['id']}/explode",
        json={"qty": "100", "max_depth": 1},
    ).json()
    assert data["lines"][0]["sub_bom"] is None


def test_cycle_detection_raises_400(authed):
    """Build A→B and B→A on the same variant tree; explode rejects."""
    ctx = _bootstrap(authed)
    # Fabric BOM consuming garment (nonsense, but valid for cycle test)
    _bom(
        authed,
        code=f"BOM-F-{uuid.uuid4().hex[:5]}",
        product=ctx["fp"],
        variant=ctx["fabric"],
        lines=[
            {"component_variant_id": ctx["garment"]["id"], "qty": "0.1", "uom_id": ctx["uoms"]["PCS"]}
        ],
    )
    grm_bom = _bom(
        authed,
        code=f"BOM-G-{uuid.uuid4().hex[:5]}",
        product=ctx["gp"],
        variant=ctx["garment"],
        lines=[
            {"component_variant_id": ctx["fabric"]["id"], "qty": "1.4", "uom_id": ctx["uoms"]["M"]}
        ],
    )
    r = authed.post(
        f"/api/v1/master/boms/{grm_bom['id']}/explode",
        json={"qty": "10", "max_depth": 6},
    )
    assert r.status_code == 400, r.text
    assert "cycle" in r.json()["detail"].lower()


def test_where_used_returns_every_consuming_bom(authed):
    """Yarn used in two different fabric BOMs → where-used returns 2."""
    ctx = _bootstrap(authed)
    # Second fabric variant (so we have two BOMs that consume yarn)
    fp2 = authed.post(
        "/api/v1/master/products",
        json={"code": f"F2-{uuid.uuid4().hex[:5]}", "name": "Fabric2", "type": "FABRIC", "base_uom_id": ctx["uoms"]["M"]},
    ).json()
    fab2 = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp2["id"], "code": fp2["code"], "name": "F2", "base_uom_id": ctx["uoms"]["M"]},
    ).json()
    _bom(
        authed,
        code=f"BOM-F1-{uuid.uuid4().hex[:5]}",
        product=ctx["fp"],
        variant=ctx["fabric"],
        lines=[
            {"component_variant_id": ctx["yarn"]["id"], "qty": "0.5", "uom_id": ctx["uoms"]["KG"]}
        ],
    )
    _bom(
        authed,
        code=f"BOM-F2-{uuid.uuid4().hex[:5]}",
        product=fp2,
        variant=fab2,
        lines=[
            {"component_variant_id": ctx["yarn"]["id"], "qty": "0.7", "uom_id": ctx["uoms"]["KG"]}
        ],
    )
    r = authed.get(
        f"/api/v1/master/bom-where-used?component_variant_id={ctx['yarn']['id']}"
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["row_count"] == 2
    parent_codes = sorted(row["parent_variant_code"] for row in data["rows"])
    assert parent_codes == sorted([ctx["fabric"]["code"], fab2["code"]])
