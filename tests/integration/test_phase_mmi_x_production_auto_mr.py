"""Phase MMI-X — Production Order → auto Material Request.

Walks the PO's BoM and emits a DRAFT MR with one line per
component, qty scaled by ``qty_planned × (1 + scrap_pct/100)``.
The resulting MR is identical to one created by hand and runs
through the MMI-B workflow unchanged.
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed) -> dict:
    """Tenant + plant + 2 locations + a garment FG variant + a
    yarn raw variant + a default BoM (1 garment = 0.5 KG yarn,
    10% scrap)."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"MX-{uuid.uuid4().hex[:5]}", "name": "MX Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"MX-P-{uuid.uuid4().hex[:5]}", "name": "MX plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"MX-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    supply = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MX-S-{uuid.uuid4().hex[:5]}",
        "name": "Supply", "kind": "BIN",
    }).json()
    consume = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MX-C-{uuid.uuid4().hex[:5]}",
        "name": "Floor", "kind": "STAGING",
    }).json()
    # Finished garment.
    fg_p = authed.post("/api/v1/master/products", json={
        "code": f"FG-{uuid.uuid4().hex[:5]}", "name": "Garment",
        "type": "GARMENT", "base_uom_id": uoms["PCS"],
    }).json()
    fg_v = authed.post("/api/v1/master/product-variants", json={
        "product_id": fg_p["id"], "code": fg_p["code"] + "-V1",
        "name": "Garment v1", "base_uom_id": uoms["PCS"],
    }).json()
    # Yarn raw.
    yarn_p = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    yarn_v = authed.post("/api/v1/master/product-variants", json={
        "product_id": yarn_p["id"], "code": yarn_p["code"] + "-V1",
        "name": "Yarn v1", "base_uom_id": uoms["KG"],
    }).json()
    # Default BoM: 1 garment = 0.5 KG yarn + 10% scrap.
    bom = authed.post("/api/v1/master/boms", json={
        "code": f"BOM-{uuid.uuid4().hex[:6]}",
        "name": "Garment BoM",
        "product_id": fg_p["id"],
        "product_variant_id": fg_v["id"],
        "is_default": True,
    }).json()
    authed.post("/api/v1/master/bom-lines", json={
        "bom_id": bom["id"],
        "sequence": 1,
        "component_variant_id": yarn_v["id"],
        "qty": "0.5",
        "uom_id": uoms["KG"],
        "scrap_pct": "10",
    })
    return {
        "uoms": uoms, "supply": supply, "consume": consume,
        "fg_v": fg_v, "yarn_v": yarn_v,
        "fg_uom": uoms["PCS"], "yarn_uom": uoms["KG"],
        "bom": bom, "fg_product": fg_p,
    }


def _create_po(authed, c, *, qty_planned: str = "100") -> dict:
    r = authed.post("/api/v1/production/orders", json={
        "number": f"PO-MX-{uuid.uuid4().hex[:6]}",
        "product_variant_id": c["fg_v"]["id"],
        "qty_planned": qty_planned,
        "uom_id": c["fg_uom"],
        "bom_id": c["bom"]["id"],
    })
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_request_materials_creates_draft_mr(authed):
    c = _seed(authed)
    po = _create_po(authed, c, qty_planned="100")  # 100 garments

    r = authed.post(
        f"/api/v1/production/orders/{po['id']}/request-materials",
        json={
            "request_from_location_id": c["consume"]["id"],
            "supply_from_location_id": c["supply"]["id"],
        },
    )
    assert r.status_code == 200, r.text
    mr = r.json()

    assert mr["status"] == "DRAFT"
    assert mr["request_type"] == "PRODUCTION"
    assert mr["source_doc_type"] == "production_order"
    assert mr["source_doc_id"] == po["id"]
    assert mr["production_order_id"] == po["id"]
    assert mr["supply_from_location_id"] == c["supply"]["id"]
    assert mr["request_from_location_id"] == c["consume"]["id"]
    assert mr["requested_by_user_id"] is not None

    # One line per BoM component. qty = 100 × 0.5 × 1.10 = 55 KG.
    assert len(mr["lines"]) == 1
    line = mr["lines"][0]
    assert line["product_variant_id"] == c["yarn_v"]["id"]
    assert line["primary_uom_id"] == c["yarn_uom"]
    assert Decimal(line["required_qty"]) == Decimal("55.000000")
    # Notes carry the audit breadcrumb.
    assert po["number"] in (line["notes"] or "")


def test_multi_line_bom_creates_multi_line_mr(authed):
    c = _seed(authed)
    # Add a second BoM line — fabric trim.
    trim_p = authed.post("/api/v1/master/products", json={
        "code": f"TRM-{uuid.uuid4().hex[:5]}", "name": "Trim",
        "type": "ACCESSORY", "base_uom_id": c["uoms"]["PCS"],
    }).json()
    trim_v = authed.post("/api/v1/master/product-variants", json={
        "product_id": trim_p["id"], "code": trim_p["code"] + "-V1",
        "name": "Trim v1", "base_uom_id": c["uoms"]["PCS"],
    }).json()
    authed.post("/api/v1/master/bom-lines", json={
        "bom_id": c["bom"]["id"],
        "sequence": 2,
        "component_variant_id": trim_v["id"],
        "qty": "2",       # 2 trims per garment, no scrap
        "uom_id": c["uoms"]["PCS"],
    })

    po = _create_po(authed, c, qty_planned="50")
    mr = authed.post(
        f"/api/v1/production/orders/{po['id']}/request-materials",
        json={"request_from_location_id": c["consume"]["id"]},
    ).json()

    assert len(mr["lines"]) == 2
    by_variant = {ln["product_variant_id"]: ln for ln in mr["lines"]}
    assert Decimal(by_variant[c["yarn_v"]["id"]]["required_qty"]) == Decimal("27.500000")  # 50 * 0.5 * 1.1
    assert Decimal(by_variant[trim_v["id"]]["required_qty"]) == Decimal("100.000000")     # 50 * 2 * 1.0


def test_falls_back_to_default_bom_when_po_bom_id_unset(authed):
    c = _seed(authed)
    # Create the PO WITHOUT bom_id — the resolver should walk to the
    # variant-bound default BoM.
    po = authed.post("/api/v1/production/orders", json={
        "number": f"PO-NB-{uuid.uuid4().hex[:6]}",
        "product_variant_id": c["fg_v"]["id"],
        "qty_planned": "10",
        "uom_id": c["fg_uom"],
        # bom_id omitted on purpose
    }).json()

    r = authed.post(
        f"/api/v1/production/orders/{po['id']}/request-materials",
        json={"request_from_location_id": c["consume"]["id"]},
    )
    assert r.status_code == 200, r.text
    mr = r.json()
    assert len(mr["lines"]) == 1
    assert Decimal(mr["lines"][0]["required_qty"]) == Decimal("5.500000")  # 10 * 0.5 * 1.1


# ---------------------------------------------------------------------------
# Optional supply / machine propagation
# ---------------------------------------------------------------------------


def test_machine_id_propagates_to_mr_header(authed):
    """If the supervisor selects a machine, the MR header carries
    it so the issue records back to that machine."""
    c = _seed(authed)
    # Need a work_center first (machine FK).
    org = authed.get("/api/v1/base/org-units").json()[0]
    plants = authed.get("/api/v1/base/plants").json()
    plant = plants[0]
    wc = authed.post("/api/v1/base/work-centers", json={
        "code": f"WC-{uuid.uuid4().hex[:5]}", "name": "WC",
        "plant_id": plant["id"], "process_family": "CUT",
    }).json()
    machine = authed.post("/api/v1/base/machines", json={
        "code": f"M-{uuid.uuid4().hex[:5]}", "name": "Loom 12",
        "plant_id": plant["id"], "work_center_id": wc["id"],
    }).json()
    po = _create_po(authed, c)
    mr = authed.post(
        f"/api/v1/production/orders/{po['id']}/request-materials",
        json={
            "request_from_location_id": c["consume"]["id"],
            "machine_id": machine["id"],
        },
    ).json()
    assert mr["machine_id"] == machine["id"]


def test_omitting_supply_from_location_is_ok(authed):
    c = _seed(authed)
    po = _create_po(authed, c)
    mr = authed.post(
        f"/api/v1/production/orders/{po['id']}/request-materials",
        json={"request_from_location_id": c["consume"]["id"]},
    ).json()
    assert mr["supply_from_location_id"] is None
    # The MMI-B workflow won't allow Reserve until supply_from is
    # patched in; the auto-create call still succeeds.


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


def test_po_without_bom_409(authed):
    c = _seed(authed)
    # Create a product + variant with NO BoM at all.
    orphan_p = authed.post("/api/v1/master/products", json={
        "code": f"ORP-{uuid.uuid4().hex[:5]}", "name": "Orphan",
        "type": "GARMENT", "base_uom_id": c["uoms"]["PCS"],
    }).json()
    orphan_v = authed.post("/api/v1/master/product-variants", json={
        "product_id": orphan_p["id"], "code": orphan_p["code"] + "-V1",
        "name": "Orphan v1", "base_uom_id": c["uoms"]["PCS"],
    }).json()
    po = authed.post("/api/v1/production/orders", json={
        "number": f"PO-OR-{uuid.uuid4().hex[:6]}",
        "product_variant_id": orphan_v["id"],
        "qty_planned": "5",
        "uom_id": c["uoms"]["PCS"],
    }).json()

    r = authed.post(
        f"/api/v1/production/orders/{po['id']}/request-materials",
        json={"request_from_location_id": c["consume"]["id"]},
    )
    assert r.status_code == 409, r.text
    assert "no active BoM" in r.json()["detail"].lower() or "bom" in r.json()["detail"].lower()


def test_unknown_po_404(authed):
    r = authed.post(
        f"/api/v1/production/orders/{uuid.uuid4()}/request-materials",
        json={"request_from_location_id": str(uuid.uuid4())},
    )
    assert r.status_code == 404, r.text


def test_request_from_location_required(authed):
    c = _seed(authed)
    po = _create_po(authed, c)
    r = authed.post(
        f"/api/v1/production/orders/{po['id']}/request-materials",
        json={},  # missing
    )
    # Pydantic body validation → 422.
    assert r.status_code == 422, r.text


# ---------------------------------------------------------------------------
# Idempotency note: calling twice creates two MRs (intentional)
# ---------------------------------------------------------------------------


def test_calling_twice_creates_two_distinct_mrs(authed):
    """Operator might re-request after the first one was Cancelled.
    We don't dedup at the service layer; the unique constraint is on
    the MR ``number`` which we generate with a random suffix."""
    c = _seed(authed)
    po = _create_po(authed, c)
    body = {"request_from_location_id": c["consume"]["id"]}
    a = authed.post(f"/api/v1/production/orders/{po['id']}/request-materials", json=body).json()
    b = authed.post(f"/api/v1/production/orders/{po['id']}/request-materials", json=body).json()
    assert a["id"] != b["id"]
    assert a["number"] != b["number"]


# ---------------------------------------------------------------------------
# Full integration: auto-create → submit → approve → issue
# ---------------------------------------------------------------------------


def test_auto_mr_runs_through_mmi_b_workflow(authed):
    """Smoke test: the generated MR works the same as a hand-built
    one — submit / approve / issue all succeed against it."""
    c = _seed(authed)
    # Seed stock so the issue can land.
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": c["yarn_v"]["id"],
        "location_id": c["supply"]["id"],
        "qty_primary": "100",
        "primary_uom_id": c["yarn_uom"],
        "unit_cost": "10",
    })
    po = _create_po(authed, c, qty_planned="20")  # 20 garments → 11 KG yarn needed
    mr = authed.post(
        f"/api/v1/production/orders/{po['id']}/request-materials",
        json={
            "request_from_location_id": c["consume"]["id"],
            "supply_from_location_id": c["supply"]["id"],
        },
    ).json()
    # 20 × 0.5 × 1.10 = 11
    assert Decimal(mr["lines"][0]["required_qty"]) == Decimal("11.000000")

    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    issued = authed.post(
        f"/api/v1/inventory/material-requests/{mr['id']}/issue",
        json={"issues": [{"line_id": mr["lines"][0]["id"], "qty": "11"}]},
    ).json()
    assert issued["status"] == "ISSUED"

    # Yarn balance at supply: 100 − 11 = 89.
    bal = next(b for b in authed.get("/api/v1/inventory/balances").json()
               if b["location_id"] == c["supply"]["id"]
               and b["product_variant_id"] == c["yarn_v"]["id"])
    assert Decimal(bal["qty_primary"]) == Decimal("89")


def test_action_catalog_includes_request_materials(authed):
    ids = {a["action"] for a in authed.get("/api/v1/iam/actions").json()["actions"]}
    assert "production:order.request-materials" in ids
