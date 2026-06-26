"""Phase MMI-D — Stock Adjustment + Wastage Declaration workflow.

One physical doc, two API surfaces:

  · ``/api/v1/inventory/adjustments``           — any type
  · ``/api/v1/inventory/wastage-declarations``  — type=WASTAGE only

State machine:

    DRAFT → SUBMITTED → APPROVED → POSTED
              │
              ├─reject─▶ REJECTED
              │
    (DRAFT|SUBMITTED|APPROVED) ─cancel─▶ CANCELLED

The ``post`` transition is side-effecting: writes one
``inventory_txn(kind=ADJUST, qty_primary=line.qty_delta)`` per
line and updates ``inventory_balance`` at the doc's location.
"""

from __future__ import annotations

import uuid


def _ctx(authed) -> dict:
    """Seed: tenant + plant + warehouse + location + variant +
    100 KG initial stock at the location (so negative-qty
    adjustments don't trip the non-neg balance check)."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"MD-{uuid.uuid4().hex[:5]}", "name": "MD Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"MD-P-{uuid.uuid4().hex[:5]}", "name": "MD plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"MD-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MD-L-{uuid.uuid4().hex[:5]}",
        "name": "Adj store", "kind": "BIN",
    }).json()
    product = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": product["code"] + "-V1",
        "name": product["name"], "base_uom_id": uoms["KG"],
    }).json()
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": variant["id"],
        "location_id": loc["id"],
        "qty_primary": "100",
        "primary_uom_id": uoms["KG"],
    })
    assert r.status_code == 201, r.text
    return {"uoms": uoms, "location": loc, "variant": variant, "kg": uoms["KG"]}


def _create_adj(authed, c, *, type_: str = "STOCK_VARIANCE",
                qty_delta: str = "-3", path: str = "adjustments") -> dict:
    r = authed.post(f"/api/v1/inventory/{path}", json={
        "number": f"ADJ-{uuid.uuid4().hex[:6]}",
        "adjustment_type": type_,
        "location_id": c["location"]["id"],
        "reason_code": "TEST",
        "lines": [{
            "product_variant_id": c["variant"]["id"],
            "qty_delta": qty_delta,
            "primary_uom_id": c["kg"],
        }],
    })
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Happy path (general adjustments surface)
# ---------------------------------------------------------------------------


def test_full_workflow_draft_to_posted(authed):
    c = _ctx(authed)
    doc = _create_adj(authed, c, qty_delta="-3")
    assert doc["status"] == "DRAFT"
    assert doc["adjustment_type"] == "STOCK_VARIANCE"

    submitted = authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/submit").json()
    assert submitted["status"] == "SUBMITTED"
    assert submitted["requested_at"] is not None

    approved = authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/approve").json()
    assert approved["status"] == "APPROVED"
    assert approved["approved_by_user_id"] is not None

    posted = authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/post").json()
    assert posted["status"] == "POSTED"
    assert posted["posted_at"] is not None
    # The line should now reference an inventory_txn.
    assert posted["lines"][0]["inventory_txn_id"] is not None


def test_post_decrements_balance(authed):
    c = _ctx(authed)  # 100 KG on hand
    doc = _create_adj(authed, c, qty_delta="-7")
    authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/submit")
    authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/approve")
    authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/post")
    bals = authed.get("/api/v1/inventory/balances").json()
    at_loc = [b for b in bals if b["location_id"] == c["location"]["id"]]
    assert len(at_loc) == 1
    assert at_loc[0]["qty_primary"] == "93.000000"


def test_post_can_add_stock(authed):
    c = _ctx(authed)  # 100 KG
    doc = _create_adj(authed, c, type_="EXCESS", qty_delta="5")
    authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/submit")
    authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/approve")
    authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/post")
    bals = authed.get("/api/v1/inventory/balances").json()
    at_loc = [b for b in bals if b["location_id"] == c["location"]["id"]]
    assert at_loc[0]["qty_primary"] == "105.000000"


def test_post_blocked_when_balance_would_go_negative(authed):
    c = _ctx(authed)  # 100 KG
    doc = _create_adj(authed, c, qty_delta="-500")
    authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/submit")
    authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/approve")
    r = authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/post")
    assert r.status_code == 409, r.text
    assert "insufficient stock" in r.json()["detail"].lower() or "post failed" in r.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Wastage surface
# ---------------------------------------------------------------------------


def test_wastage_surface_creates_with_forced_type(authed):
    c = _ctx(authed)
    # Even though we don't pass adjustment_type, it should land as WASTAGE.
    r = authed.post("/api/v1/inventory/wastage-declarations", json={
        "number": f"WST-{uuid.uuid4().hex[:6]}",
        "location_id": c["location"]["id"],
        "reason_code": "SPOILED",
        "lines": [{
            "product_variant_id": c["variant"]["id"],
            "qty_delta": "-2",
            "primary_uom_id": c["kg"],
        }],
    })
    assert r.status_code == 201, r.text
    assert r.json()["adjustment_type"] == "WASTAGE"


def test_wastage_surface_rejects_other_types(authed):
    c = _ctx(authed)
    r = authed.post("/api/v1/inventory/wastage-declarations", json={
        "number": f"WST-{uuid.uuid4().hex[:6]}",
        "adjustment_type": "EXPIRY",  # not WASTAGE
        "location_id": c["location"]["id"],
        "lines": [{
            "product_variant_id": c["variant"]["id"],
            "qty_delta": "-1",
            "primary_uom_id": c["kg"],
        }],
    })
    assert r.status_code == 400, r.text


def test_wastage_list_filters_to_wastage_only(authed):
    c = _ctx(authed)
    var = _create_adj(authed, c, type_="STOCK_VARIANCE", path="adjustments")
    wst = _create_adj(authed, c, type_="WASTAGE", path="wastage-declarations")
    rows = authed.get("/api/v1/inventory/wastage-declarations").json()
    ids = {r["id"] for r in rows}
    assert wst["id"] in ids
    assert var["id"] not in ids
    # The general /adjustments surface sees everything.
    all_rows = authed.get("/api/v1/inventory/adjustments").json()
    all_ids = {r["id"] for r in all_rows}
    assert var["id"] in all_ids
    assert wst["id"] in all_ids


def test_wastage_get_returns_404_for_non_wastage(authed):
    c = _ctx(authed)
    var = _create_adj(authed, c, type_="STOCK_VARIANCE", path="adjustments")
    r = authed.get(f"/api/v1/inventory/wastage-declarations/{var['id']}")
    assert r.status_code == 404, r.text


# ---------------------------------------------------------------------------
# Negative paths
# ---------------------------------------------------------------------------


def test_cannot_post_without_approval(authed):
    c = _ctx(authed)
    doc = _create_adj(authed, c)
    r = authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/post")
    assert r.status_code == 409, r.text


def test_cannot_submit_empty_doc(authed):
    c = _ctx(authed)
    r = authed.post("/api/v1/inventory/adjustments", json={
        "number": f"ADJ-EMPTY-{uuid.uuid4().hex[:5]}",
        "location_id": c["location"]["id"],
        "lines": [],
    })
    assert r.status_code == 201, r.text
    doc = r.json()
    r = authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/submit")
    assert r.status_code == 409, r.text


def test_cannot_post_zero_delta_line(authed):
    c = _ctx(authed)
    r = authed.post("/api/v1/inventory/adjustments", json={
        "number": f"ADJ-Z-{uuid.uuid4().hex[:5]}",
        "location_id": c["location"]["id"],
        "lines": [{
            "product_variant_id": c["variant"]["id"],
            "qty_delta": "0",
            "primary_uom_id": c["kg"],
        }],
    })
    # The service rejects zero before insertion; the CHECK
    # constraint is a backstop.
    assert r.status_code == 409, r.text


def test_cancel_terminal_states_rejected(authed):
    c = _ctx(authed)
    doc = _create_adj(authed, c)
    cancelled = authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/cancel").json()
    assert cancelled["status"] == "CANCELLED"
    fail = authed.post(f"/api/v1/inventory/adjustments/{doc['id']}/cancel")
    assert fail.status_code == 409, fail.text


def test_action_catalog_includes_mmi_d_vocabulary(authed):
    ids = {a["action"] for a in authed.get("/api/v1/iam/actions").json()["actions"]}
    for must_have in [
        "inventory:stock-adjustment-doc.submit",
        "inventory:stock-adjustment-doc.approve",
        "inventory:stock-adjustment-doc.post",
        "inventory:stock-adjustment-doc.cancel",
        "inventory:wastage-declaration.submit",
        "inventory:wastage-declaration.approve",
        "inventory:wastage-declaration.post",
        "inventory:wastage-declaration.cancel",
    ]:
        assert must_have in ids, f"missing {must_have}"
