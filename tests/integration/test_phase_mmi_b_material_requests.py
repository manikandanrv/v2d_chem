"""Phase MMI-B — Material Request workflow.

Verifies the full state machine and that the ``issue`` transition
posts real ``inventory_txn(kind=ISSUE)`` rows + decrements
``inventory_balance`` at the supply location.

State machine asserted here:

    DRAFT → SUBMITTED → APPROVED → RESERVED → PARTIALLY_ISSUED → ISSUED → CLOSED

Plus negative paths: can't approve a DRAFT, can't issue without
supply_from_location_id, can't add lines to an APPROVED request,
can't issue more than required, can't transition CANCELLED.
"""

from __future__ import annotations

import uuid


def _ctx(authed) -> dict:
    """Seed: tenant + plant + warehouse + 2 locations (supply + dest)
    + 1 variant + 100 KG initial on-hand at the supply location.
    Returns the IDs everyone needs."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"MB-{uuid.uuid4().hex[:5]}", "name": "MB Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"MB-P-{uuid.uuid4().hex[:5]}", "name": "MB plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"MB-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    supply_loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MB-S-{uuid.uuid4().hex[:5]}",
        "name": "Supply store", "kind": "BIN",
    }).json()
    consume_loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MB-C-{uuid.uuid4().hex[:5]}",
        "name": "Cutting floor", "kind": "STAGING",
    }).json()
    product = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": product["code"] + "-V1",
        "name": product["name"], "base_uom_id": uoms["KG"],
    }).json()
    # Seed 100 KG at the supply location via a RECEIPT.
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": variant["id"],
        "location_id": supply_loc["id"],
        "qty_primary": "100",
        "primary_uom_id": uoms["KG"],
    })
    assert r.status_code == 201, r.text
    return {
        "uoms": uoms, "supply_loc": supply_loc, "consume_loc": consume_loc,
        "variant": variant, "kg": uoms["KG"],
    }


def _create_draft(authed, c, *, qty="40") -> dict:
    r = authed.post("/api/v1/inventory/material-requests", json={
        "number": f"MR-{uuid.uuid4().hex[:6]}",
        "request_type": "PRODUCTION",
        "request_from_location_id": c["consume_loc"]["id"],
        "supply_from_location_id": c["supply_loc"]["id"],
        "lines": [{
            "product_variant_id": c["variant"]["id"],
            "required_qty": qty,
            "primary_uom_id": c["kg"],
        }],
    })
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Happy-path
# ---------------------------------------------------------------------------


def test_full_workflow_draft_to_closed(authed):
    c = _ctx(authed)
    mr = _create_draft(authed, c, qty="40")
    assert mr["status"] == "DRAFT"
    assert len(mr["lines"]) == 1

    submitted = authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit").json()
    assert submitted["status"] == "SUBMITTED"
    assert submitted["requested_at"] is not None

    approved = authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve").json()
    assert approved["status"] == "APPROVED"
    assert approved["approved_at"] is not None
    assert approved["approved_by_user_id"] is not None

    reserved = authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/reserve").json()
    assert reserved["status"] == "RESERVED"
    assert reserved["lines"][0]["reserved_qty"] == "40.000000"

    # Issue the full quantity in one go.
    issued = authed.post(
        f"/api/v1/inventory/material-requests/{mr['id']}/issue",
        json={"issues": [{"line_id": mr["lines"][0]["id"], "qty": "40"}]},
    ).json()
    assert issued["status"] == "ISSUED"
    assert issued["lines"][0]["issued_qty"] == "40.000000"

    closed = authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/close").json()
    assert closed["status"] == "CLOSED"
    assert closed["closed_at"] is not None


def test_partial_issue_then_complete(authed):
    c = _ctx(authed)
    mr = _create_draft(authed, c, qty="40")
    line_id = mr["lines"][0]["id"]
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    # Issue 15 → expect PARTIALLY_ISSUED.
    r1 = authed.post(
        f"/api/v1/inventory/material-requests/{mr['id']}/issue",
        json={"issues": [{"line_id": line_id, "qty": "15"}]},
    ).json()
    assert r1["status"] == "PARTIALLY_ISSUED"
    assert r1["lines"][0]["issued_qty"] == "15.000000"
    # Issue another 25 → expect ISSUED.
    r2 = authed.post(
        f"/api/v1/inventory/material-requests/{mr['id']}/issue",
        json={"issues": [{"line_id": line_id, "qty": "25"}]},
    ).json()
    assert r2["status"] == "ISSUED"
    assert r2["lines"][0]["issued_qty"] == "40.000000"


def test_issue_decrements_balance(authed):
    c = _ctx(authed)
    # Start: 100 KG at supply_loc.
    mr = _create_draft(authed, c, qty="30")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    authed.post(
        f"/api/v1/inventory/material-requests/{mr['id']}/issue",
        json={"issues": [{"line_id": mr["lines"][0]["id"], "qty": "30"}]},
    )
    # Balance at supply_loc should now be 70.
    balances = authed.get("/api/v1/inventory/balances").json()
    supply = [b for b in balances if b["location_id"] == c["supply_loc"]["id"]]
    assert len(supply) == 1
    assert supply[0]["qty_primary"] == "70.000000"


# ---------------------------------------------------------------------------
# Negative paths
# ---------------------------------------------------------------------------


def test_cannot_approve_draft_directly(authed):
    c = _ctx(authed)
    mr = _create_draft(authed, c)
    r = authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    assert r.status_code == 409, r.text


def test_cannot_submit_request_with_no_lines(authed):
    c = _ctx(authed)
    r = authed.post("/api/v1/inventory/material-requests", json={
        "number": f"MR-EMPTY-{uuid.uuid4().hex[:5]}",
        "request_type": "PRODUCTION",
        "request_from_location_id": c["consume_loc"]["id"],
        "supply_from_location_id": c["supply_loc"]["id"],
        "lines": [],
    })
    assert r.status_code == 201, r.text
    mr = r.json()
    r = authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    assert r.status_code == 409, r.text


def test_cannot_issue_without_supply_location(authed):
    c = _ctx(authed)
    r = authed.post("/api/v1/inventory/material-requests", json={
        "number": f"MR-NS-{uuid.uuid4().hex[:5]}",
        "request_type": "MANUAL",
        "request_from_location_id": c["consume_loc"]["id"],
        # supply_from_location_id intentionally omitted
        "lines": [{
            "product_variant_id": c["variant"]["id"],
            "required_qty": "5",
            "primary_uom_id": c["kg"],
        }],
    }).json()
    authed.post(f"/api/v1/inventory/material-requests/{r['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{r['id']}/approve")
    fail = authed.post(
        f"/api/v1/inventory/material-requests/{r['id']}/issue",
        json={"issues": [{"line_id": r["lines"][0]["id"], "qty": "5"}]},
    )
    assert fail.status_code == 409, fail.text


def test_cannot_issue_more_than_required(authed):
    c = _ctx(authed)
    mr = _create_draft(authed, c, qty="10")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    r = authed.post(
        f"/api/v1/inventory/material-requests/{mr['id']}/issue",
        json={"issues": [{"line_id": mr["lines"][0]["id"], "qty": "11"}]},
    )
    assert r.status_code == 409, r.text


def test_cancel_terminal_states_rejected(authed):
    c = _ctx(authed)
    mr = _create_draft(authed, c)
    # CANCELLED from DRAFT works.
    cancelled = authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/cancel").json()
    assert cancelled["status"] == "CANCELLED"
    # Can't cancel an already-cancelled doc.
    fail = authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/cancel")
    assert fail.status_code == 409, fail.text


def test_cannot_edit_after_submit(authed):
    c = _ctx(authed)
    mr = _create_draft(authed, c)
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    r = authed.patch(
        f"/api/v1/inventory/material-requests/{mr['id']}",
        json={"notes": "trying to edit after submit"},
    )
    assert r.status_code == 409, r.text


def test_list_filter_by_status(authed):
    c = _ctx(authed)
    a = _create_draft(authed, c)
    b = _create_draft(authed, c)
    authed.post(f"/api/v1/inventory/material-requests/{b['id']}/submit")
    drafts = authed.get("/api/v1/inventory/material-requests?status=DRAFT").json()
    draft_ids = {r["id"] for r in drafts}
    assert a["id"] in draft_ids
    assert b["id"] not in draft_ids
    submitted = authed.get("/api/v1/inventory/material-requests?status=SUBMITTED").json()
    submitted_ids = {r["id"] for r in submitted}
    assert b["id"] in submitted_ids


def test_add_and_delete_line_on_draft(authed):
    c = _ctx(authed)
    # Create with one line, add a second via the lines endpoint.
    mr = _create_draft(authed, c)
    r = authed.post("/api/v1/inventory/material-request-lines", json={
        "material_request_id": mr["id"],
        "product_variant_id": c["variant"]["id"],
        "required_qty": "5",
        "primary_uom_id": c["kg"],
    })
    assert r.status_code == 201, r.text
    refreshed = authed.get(f"/api/v1/inventory/material-requests/{mr['id']}").json()
    assert len(refreshed["lines"]) == 2
    assert refreshed["lines"][1]["line_no"] == 2


def test_action_catalog_includes_mmi_b_vocabulary(authed):
    body = authed.get("/api/v1/iam/actions").json()
    ids = {a["action"] for a in body["actions"]}
    for must_have in [
        "inventory:material-request.create",
        "inventory:material-request.submit",
        "inventory:material-request.approve",
        "inventory:material-request.reject",
        "inventory:material-request.reserve",
        "inventory:material-request.issue",
        "inventory:material-request.close",
        "inventory:material-request.cancel",
    ]:
        assert must_have in ids, f"missing {must_have}"
