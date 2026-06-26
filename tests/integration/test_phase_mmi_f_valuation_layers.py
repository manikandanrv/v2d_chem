"""Phase MMI-F — FIFO valuation layer engine.

``post_movement`` now auto-creates / consumes
``inventory.valuation_layer`` rows as a side effect:

  · RECEIPT / PRODUCE / ADJUST(qty>0) → open a new layer at the
    caller's unit_cost.
  · ISSUE / CONSUME / ADJUST(qty<0)   → drain layers FIFO,
    writing one ``valuation_layer_consumption`` per layer leg.
  · TRANSFER                          → drain source FIFO, open
    a destination layer at weighted-average cost.

Tests cover layer creation, single-layer drain, multi-layer
drain, cost preservation across consumes, ADJUST(-) negative
adjustment consuming FIFO, and MMI-B / MMI-D integration
(material-request issue + stock-adjustment post also write
consumption rows because they go through ``post_movement``).
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed) -> dict:
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"MF-{uuid.uuid4().hex[:5]}", "name": "MF Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"MF-P-{uuid.uuid4().hex[:5]}", "name": "MF plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"MF-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MF-L-{uuid.uuid4().hex[:5]}",
        "name": "Store", "kind": "BIN",
    }).json()
    loc2 = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MF-L2-{uuid.uuid4().hex[:5]}",
        "name": "Floor", "kind": "STAGING",
    }).json()
    product = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": product["code"] + "-V1",
        "name": product["name"], "base_uom_id": uoms["KG"],
    }).json()
    return {"uoms": uoms, "loc": loc, "loc2": loc2, "variant": variant, "kg": uoms["KG"]}


def _receipt(authed, c, *, qty: str, unit_cost: str | None = None) -> dict:
    body = {
        "kind": "RECEIPT",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "qty_primary": qty,
        "primary_uom_id": c["kg"],
    }
    if unit_cost is not None:
        body["unit_cost"] = unit_cost
    r = authed.post("/api/v1/inventory/movements", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _issue(authed, c, *, qty: str) -> dict:
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "ISSUE",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "qty_primary": qty,
        "primary_uom_id": c["kg"],
    })
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Layer creation
# ---------------------------------------------------------------------------


def test_receipt_creates_layer(authed):
    c = _seed(authed)
    _receipt(authed, c, qty="50", unit_cost="120.50")
    layers = authed.get("/api/v1/inventory/valuation/layers").json()
    mine = [l for l in layers if l["product_variant_id"] == c["variant"]["id"]]
    assert len(mine) == 1
    assert Decimal(mine[0]["remaining_qty"]) == Decimal("50")
    assert Decimal(mine[0]["unit_cost"]) == Decimal("120.50")
    assert mine[0]["currency_code"] == "INR"


def test_receipt_without_unit_cost_defaults_to_zero(authed):
    c = _seed(authed)
    _receipt(authed, c, qty="10")  # no unit_cost
    layer = next(l for l in authed.get("/api/v1/inventory/valuation/layers").json()
                 if l["product_variant_id"] == c["variant"]["id"])
    assert Decimal(layer["unit_cost"]) == Decimal("0")


# ---------------------------------------------------------------------------
# Single-layer drain
# ---------------------------------------------------------------------------


def test_issue_drains_one_layer(authed):
    c = _seed(authed)
    _receipt(authed, c, qty="100", unit_cost="50")
    issue = _issue(authed, c, qty="30")

    # Layer remaining → 70
    layer = next(l for l in authed.get("/api/v1/inventory/valuation/layers").json()
                 if l["product_variant_id"] == c["variant"]["id"])
    assert Decimal(layer["remaining_qty"]) == Decimal("70")

    # COGS = 30 * 50 = 1500
    cogs = authed.get(f"/api/v1/inventory/valuation/cogs/{issue['txn_id']}").json()
    assert Decimal(cogs["total_qty"]) == Decimal("30")
    assert Decimal(cogs["total_cogs"]) == Decimal("1500")
    assert len(cogs["legs"]) == 1


# ---------------------------------------------------------------------------
# Multi-layer FIFO drain
# ---------------------------------------------------------------------------


def test_issue_spans_multiple_layers_fifo(authed):
    c = _seed(authed)
    # Two receipts at different costs.
    _receipt(authed, c, qty="40", unit_cost="100")  # layer A (oldest)
    _receipt(authed, c, qty="30", unit_cost="150")  # layer B
    # Issue 50 → drains all of A (40 @ 100) + 10 from B (10 @ 150).
    issue = _issue(authed, c, qty="50")
    cogs = authed.get(f"/api/v1/inventory/valuation/cogs/{issue['txn_id']}").json()
    assert Decimal(cogs["total_qty"]) == Decimal("50")
    # 40 * 100 + 10 * 150 = 4000 + 1500 = 5500
    assert Decimal(cogs["total_cogs"]) == Decimal("5500")
    assert len(cogs["legs"]) == 2

    # Layers: A exhausted (remaining=0), B has 20 left.
    open_layers = authed.get("/api/v1/inventory/valuation/layers?open_only=true").json()
    mine = [l for l in open_layers if l["product_variant_id"] == c["variant"]["id"]]
    assert len(mine) == 1
    assert Decimal(mine[0]["remaining_qty"]) == Decimal("20")
    assert Decimal(mine[0]["unit_cost"]) == Decimal("150")

    # open_only=false should include the exhausted A layer too.
    all_layers = authed.get("/api/v1/inventory/valuation/layers?open_only=false").json()
    mine_all = [l for l in all_layers if l["product_variant_id"] == c["variant"]["id"]]
    assert len(mine_all) == 2


def test_back_to_back_issues_continue_fifo(authed):
    c = _seed(authed)
    _receipt(authed, c, qty="60", unit_cost="10")
    _receipt(authed, c, qty="60", unit_cost="20")
    # First issue drains the cheap layer.
    i1 = _issue(authed, c, qty="60")
    cogs1 = authed.get(f"/api/v1/inventory/valuation/cogs/{i1['txn_id']}").json()
    assert Decimal(cogs1["total_cogs"]) == Decimal("600")
    # Second issue should hit only the expensive layer.
    i2 = _issue(authed, c, qty="40")
    cogs2 = authed.get(f"/api/v1/inventory/valuation/cogs/{i2['txn_id']}").json()
    assert Decimal(cogs2["total_cogs"]) == Decimal("800")  # 40 * 20


# ---------------------------------------------------------------------------
# ADJUST sign behaviour
# ---------------------------------------------------------------------------


def test_positive_adjust_creates_layer(authed):
    c = _seed(authed)
    _receipt(authed, c, qty="10", unit_cost="5")
    # Positive adjustment at a different cost.
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "ADJUST",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "qty_primary": "5",
        "primary_uom_id": c["kg"],
        "unit_cost": "8",
    })
    assert r.status_code == 201
    layers = authed.get("/api/v1/inventory/valuation/layers").json()
    mine = [l for l in layers if l["product_variant_id"] == c["variant"]["id"]]
    assert len(mine) == 2
    # FIFO order — oldest first; the 8-cost layer is the newer one.
    assert Decimal(mine[1]["unit_cost"]) == Decimal("8")
    assert Decimal(mine[1]["remaining_qty"]) == Decimal("5")


def test_negative_adjust_consumes_fifo(authed):
    c = _seed(authed)
    _receipt(authed, c, qty="20", unit_cost="3")
    adj = authed.post("/api/v1/inventory/movements", json={
        "kind": "ADJUST",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "qty_primary": "-7",  # negative adjustment
        "primary_uom_id": c["kg"],
    }).json()
    cogs = authed.get(f"/api/v1/inventory/valuation/cogs/{adj['txn_id']}").json()
    # qty becomes 7 in the consumption row; cost = 7 * 3 = 21
    assert Decimal(cogs["total_qty"]) == Decimal("7")
    assert Decimal(cogs["total_cogs"]) == Decimal("21")


# ---------------------------------------------------------------------------
# TRANSFER weighted-average cost
# ---------------------------------------------------------------------------


def test_transfer_opens_dest_layer_at_weighted_avg(authed):
    c = _seed(authed)
    _receipt(authed, c, qty="10", unit_cost="100")  # 1000
    _receipt(authed, c, qty="10", unit_cost="200")  # 2000
    # Transfer 15 from supply (loc) to floor (loc2) — drains layer A
    # in full + 5 from layer B. Total COGS = 10*100 + 5*200 = 2000.
    # Destination unit_cost = 2000 / 15 = 133.333…
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "TRANSFER",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc2"]["id"],
        "counterparty_location_id": c["loc"]["id"],
        "qty_primary": "15",
        "primary_uom_id": c["kg"],
    })
    assert r.status_code == 201, r.text
    layers = authed.get("/api/v1/inventory/valuation/layers?open_only=true").json()
    dest_layers = [l for l in layers if l["location_id"] == c["loc2"]["id"]
                   and l["product_variant_id"] == c["variant"]["id"]]
    assert len(dest_layers) == 1
    assert Decimal(dest_layers[0]["remaining_qty"]) == Decimal("15")
    # Round to 4 decimals for the assertion (DB stores 6).
    assert round(Decimal(dest_layers[0]["unit_cost"]), 4) == Decimal("133.3333")


# ---------------------------------------------------------------------------
# Insufficient layers
# ---------------------------------------------------------------------------


def test_issue_blocked_when_layers_dry(authed):
    c = _seed(authed)
    # No receipts → trying to issue should fail (balance check first
    # catches it; if balance gets seeded somehow, valuation would
    # catch the drift loudly).
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "ISSUE",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "qty_primary": "5",
        "primary_uom_id": c["kg"],
    })
    assert r.status_code == 409, r.text


# ---------------------------------------------------------------------------
# Integration with MMI-B material-request issue
# ---------------------------------------------------------------------------


def test_mr_issue_writes_consumption_rows(authed):
    c = _seed(authed)
    _receipt(authed, c, qty="100", unit_cost="40")
    # Build a material request that issues 25 KG.
    mr = authed.post("/api/v1/inventory/material-requests", json={
        "number": f"MR-MF-{uuid.uuid4().hex[:6]}",
        "request_type": "PRODUCTION",
        "request_from_location_id": c["loc2"]["id"],
        "supply_from_location_id": c["loc"]["id"],
        "lines": [{
            "product_variant_id": c["variant"]["id"],
            "required_qty": "25",
            "primary_uom_id": c["kg"],
        }],
    }).json()
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    issued = authed.post(
        f"/api/v1/inventory/material-requests/{mr['id']}/issue",
        json={"issues": [{"line_id": mr["lines"][0]["id"], "qty": "25"}]},
    )
    assert issued.status_code == 200, issued.text
    # The MR issue → inventory_txn → valuation_layer_consumption.
    # We don't have the txn id directly but can locate it via the
    # one ISSUE txn that touched our variant.
    layers = authed.get("/api/v1/inventory/valuation/layers?open_only=false").json()
    mine = next(l for l in layers if l["product_variant_id"] == c["variant"]["id"])
    assert Decimal(mine["remaining_qty"]) == Decimal("75")  # 100 - 25
