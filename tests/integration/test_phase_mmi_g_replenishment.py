"""Phase MMI-G — Replenishment suggestion engine.

Walks active ``inventory.reorder_policy`` rows and emits
``inventory.replenishment_suggestion`` rows when available drops
below ``min + safety``. Refresh is idempotent per policy:

  · existing NEW row → update in place.
  · shortage gone    → delete the NEW row (counted as resolved).
  · sticky statuses  → ACKNOWLEDGED / CONVERTED / SUPPRESSED
                       survive refresh.

Available formula: ``on_hand − active_reservations``.
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed) -> dict:
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"MG-{uuid.uuid4().hex[:5]}", "name": "MG Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"MG-P-{uuid.uuid4().hex[:5]}", "name": "MG plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"MG-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MG-L-{uuid.uuid4().hex[:5]}",
        "name": "Store", "kind": "BIN",
    }).json()
    consume_loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MG-C-{uuid.uuid4().hex[:5]}",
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
    return {
        "uoms": uoms, "loc": loc, "consume_loc": consume_loc,
        "variant": variant, "kg": uoms["KG"],
    }


def _policy(authed, c, *, min_qty: str, max_qty: str | None = None,
            reorder: str = "50", safety: str = "0") -> dict:
    body = {
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "min_qty": min_qty,
        "reorder_qty": reorder,
        "safety_stock_qty": safety,
        "reorder_uom_id": c["kg"],
        "replenishment_type": "PURCHASE",
    }
    if max_qty is not None:
        body["max_qty"] = max_qty
    r = authed.post("/api/v1/inventory/reorder-policies", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _receipt(authed, c, *, qty: str, unit_cost: str = "10") -> None:
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "qty_primary": qty,
        "primary_uom_id": c["kg"],
        "unit_cost": unit_cost,
    })
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------------------
# Engine: emit / no-emit / resolve
# ---------------------------------------------------------------------------


def test_engine_emits_when_below_min(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="100", max_qty="500", reorder="100")
    _receipt(authed, c, qty="30")  # below min

    summary = authed.post("/api/v1/inventory/replenishment/refresh").json()
    assert summary["policies_evaluated"] == 1
    assert summary["suggestions_created"] == 1
    assert summary["suggestions_resolved"] == 0

    rows = authed.get("/api/v1/inventory/replenishment/suggestions").json()
    assert len(rows) == 1
    s = rows[0]
    assert s["status"] == "NEW"
    assert s["urgency"] == "HIGH"  # below min, not yet ≤ 0
    assert Decimal(s["available_qty"]) == Decimal("30")
    # target = max(500); suggested = max(100, 500 - 30) = 470
    assert Decimal(s["target_qty"]) == Decimal("500")
    assert Decimal(s["suggested_qty"]) == Decimal("470")


def test_engine_skips_when_above_trigger(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="50", safety="10", reorder="100")  # trigger=60
    _receipt(authed, c, qty="100")  # well above trigger
    summary = authed.post("/api/v1/inventory/replenishment/refresh").json()
    assert summary["suggestions_created"] == 0
    assert authed.get("/api/v1/inventory/replenishment/suggestions").json() == []


def test_engine_resolved_when_stock_restored(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="100", reorder="100")
    _receipt(authed, c, qty="20")
    s1 = authed.post("/api/v1/inventory/replenishment/refresh").json()
    assert s1["suggestions_created"] == 1
    # Top up stock above min+safety.
    _receipt(authed, c, qty="200")
    s2 = authed.post("/api/v1/inventory/replenishment/refresh").json()
    assert s2["suggestions_resolved"] == 1
    assert authed.get("/api/v1/inventory/replenishment/suggestions").json() == []


def test_engine_idempotent_updates_in_place(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="100", reorder="100")
    _receipt(authed, c, qty="30")
    s1 = authed.post("/api/v1/inventory/replenishment/refresh").json()
    assert s1["suggestions_created"] == 1
    # Re-run without changing anything → 0 created, 1 updated.
    s2 = authed.post("/api/v1/inventory/replenishment/refresh").json()
    assert s2["suggestions_created"] == 0
    assert s2["suggestions_updated"] == 1
    rows = authed.get("/api/v1/inventory/replenishment/suggestions").json()
    assert len(rows) == 1


def test_engine_urgency_critical_when_negative_available(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="50", safety="5", reorder="100")
    # 10 on hand, but reserve 15 via a material request → available = -5.
    _receipt(authed, c, qty="10")
    # Create + approve a material request reserving 15.
    mr = authed.post("/api/v1/inventory/material-requests", json={
        "number": f"MR-MG-{uuid.uuid4().hex[:6]}",
        "request_type": "PRODUCTION",
        "request_from_location_id": c["consume_loc"]["id"],
        "supply_from_location_id": c["loc"]["id"],
        "lines": [{
            "product_variant_id": c["variant"]["id"],
            "required_qty": "15",
            "primary_uom_id": c["kg"],
        }],
    }).json()
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/reserve")

    authed.post("/api/v1/inventory/replenishment/refresh")
    rows = authed.get("/api/v1/inventory/replenishment/suggestions").json()
    assert len(rows) == 1
    s = rows[0]
    assert s["urgency"] == "CRITICAL"
    assert Decimal(s["available_qty"]) == Decimal("-5")
    assert Decimal(s["reserved_qty"]) == Decimal("15")


def test_engine_urgency_medium_when_below_safety_only(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="50", safety="20", reorder="100")  # trigger=70
    _receipt(authed, c, qty="55")  # between min(50) and trigger(70)
    authed.post("/api/v1/inventory/replenishment/refresh")
    rows = authed.get("/api/v1/inventory/replenishment/suggestions").json()
    assert rows[0]["urgency"] == "MEDIUM"


def test_engine_target_falls_back_to_min_plus_reorder_when_no_max(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="50", reorder="80")  # no max_qty → target=130
    _receipt(authed, c, qty="20")
    authed.post("/api/v1/inventory/replenishment/refresh")
    rows = authed.get("/api/v1/inventory/replenishment/suggestions").json()
    s = rows[0]
    assert Decimal(s["target_qty"]) == Decimal("130")
    # suggested = max(80, 130 - 20) = 110
    assert Decimal(s["suggested_qty"]) == Decimal("110")


# ---------------------------------------------------------------------------
# Status workflow
# ---------------------------------------------------------------------------


def test_acknowledge_then_convert(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="50", reorder="50")
    _receipt(authed, c, qty="10")
    authed.post("/api/v1/inventory/replenishment/refresh")
    rows = authed.get("/api/v1/inventory/replenishment/suggestions").json()
    sid = rows[0]["id"]

    ack = authed.post(f"/api/v1/inventory/replenishment/suggestions/{sid}/acknowledge").json()
    assert ack["status"] == "ACKNOWLEDGED"
    assert ack["acknowledged_by_user_id"] is not None

    conv = authed.post(
        f"/api/v1/inventory/replenishment/suggestions/{sid}/convert",
        json={
            "converted_to_doc_type": "purchase_order",
            "converted_to_doc_id": str(uuid.uuid4()),
            "notes": "Raised PO #1234",
        },
    ).json()
    assert conv["status"] == "CONVERTED"
    assert conv["converted_to_doc_type"] == "purchase_order"


def test_suppress_keeps_row_on_refresh(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="100", reorder="50")
    _receipt(authed, c, qty="20")
    authed.post("/api/v1/inventory/replenishment/refresh")
    sid = authed.get("/api/v1/inventory/replenishment/suggestions").json()[0]["id"]
    sup = authed.post(f"/api/v1/inventory/replenishment/suggestions/{sid}/suppress").json()
    assert sup["status"] == "SUPPRESSED"
    # Refresh again — partial unique index now allows a fresh NEW row
    # because the existing one is SUPPRESSED (not NEW).
    s = authed.post("/api/v1/inventory/replenishment/refresh").json()
    assert s["suggestions_created"] == 1
    all_rows = authed.get("/api/v1/inventory/replenishment/suggestions").json()
    statuses = {r["status"] for r in all_rows}
    assert statuses == {"NEW", "SUPPRESSED"}


def test_cannot_acknowledge_after_convert(authed):
    c = _seed(authed)
    _policy(authed, c, min_qty="50", reorder="50")
    _receipt(authed, c, qty="10")
    authed.post("/api/v1/inventory/replenishment/refresh")
    sid = authed.get("/api/v1/inventory/replenishment/suggestions").json()[0]["id"]
    authed.post(
        f"/api/v1/inventory/replenishment/suggestions/{sid}/convert",
        json={
            "converted_to_doc_type": "po", "converted_to_doc_id": str(uuid.uuid4()),
        },
    )
    fail = authed.post(f"/api/v1/inventory/replenishment/suggestions/{sid}/acknowledge")
    assert fail.status_code == 409, fail.text


def test_list_filters(authed):
    c = _seed(authed)
    p1 = _policy(authed, c, min_qty="50", reorder="50")
    # Add a second policy at the same location for a different variant.
    p2_variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": c["variant"]["product_id"],
        "code": c["variant"]["code"] + "-V2",
        "name": "v2",
        "base_uom_id": c["kg"],
    }).json()
    authed.post("/api/v1/inventory/reorder-policies", json={
        "product_variant_id": p2_variant["id"],
        "location_id": c["loc"]["id"],
        "min_qty": "100", "reorder_qty": "100",
        "reorder_uom_id": c["kg"],
    })
    # Stock first variant slightly below min → MEDIUM (under safety=0 means HIGH).
    _receipt(authed, c, qty="40")
    authed.post("/api/v1/inventory/replenishment/refresh")
    rows = authed.get("/api/v1/inventory/replenishment/suggestions").json()
    # Both policies should have suggestions (second variant has 0 on hand → CRITICAL).
    assert len(rows) == 2
    crit = authed.get("/api/v1/inventory/replenishment/suggestions?urgency=CRITICAL").json()
    assert all(r["urgency"] == "CRITICAL" for r in crit)
    assert len(crit) == 1


def test_action_catalog_includes_mmi_g_vocabulary(authed):
    ids = {a["action"] for a in authed.get("/api/v1/iam/actions").json()["actions"]}
    for must_have in [
        "inventory:replenishment.refresh",
        "inventory:replenishment.acknowledge",
        "inventory:replenishment.convert",
        "inventory:replenishment.suppress",
    ]:
        assert must_have in ids, f"missing {must_have}"
