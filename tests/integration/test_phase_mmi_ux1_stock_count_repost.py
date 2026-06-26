"""Phase MMI-UX1 — Stock-count reopen + variance posting on post.

After this phase:
  · `post` emits one ``inventory_txn(kind=ADJUST, qty_primary=variance)``
    per counted line at the count's location and updates the
    balance. Each line carries ``posted_variance_qty`` so a
    re-post after ``reopen`` writes only the delta since the
    last posting (no double counting).
  · `reopen` flips POSTED → VARIANCE_REVIEW so the operator can
    correct a wrong reading and re-post.
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed) -> dict:
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"UX-{uuid.uuid4().hex[:5]}", "name": "UX Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"UX-P-{uuid.uuid4().hex[:5]}", "name": "UX plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"UX-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"UX-L-{uuid.uuid4().hex[:5]}",
        "name": "Store", "kind": "BIN",
    }).json()
    product = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": product["code"] + "-V1",
        "name": product["name"], "base_uom_id": uoms["KG"],
    }).json()
    # 100 KG on hand at the location.
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": variant["id"],
        "location_id": loc["id"],
        "qty_primary": "100",
        "primary_uom_id": uoms["KG"],
        "unit_cost": "10",
    })
    return {"uoms": uoms, "loc": loc, "variant": variant, "kg": uoms["KG"]}


def _full_post(authed, c, *, system: str, counted: str) -> dict:
    sc = authed.post("/api/v1/inventory/stock-counts", json={
        "number": f"SC-UX-{uuid.uuid4().hex[:6]}",
        "location_id": c["loc"]["id"],
        "scope": "CYCLE",
    }).json()
    authed.post("/api/v1/inventory/stock-count-lines", json={
        "stock_count_id": sc["id"],
        "product_variant_id": c["variant"]["id"],
        "system_qty": system,
        "counted_qty": counted,
        "primary_uom_id": c["kg"],
    })
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/review")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/approve")
    posted = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/post").json()
    return posted


def _balance(authed, c) -> Decimal:
    bals = authed.get("/api/v1/inventory/balances").json()
    row = next(b for b in bals if b["location_id"] == c["loc"]["id"]
               and b["product_variant_id"] == c["variant"]["id"])
    return Decimal(row["qty_primary"])


def test_post_emits_variance_adjust(authed):
    c = _seed(authed)  # 100 KG
    # System says 100, physical count finds 95 → −5 variance.
    posted = _full_post(authed, c, system="100", counted="95")
    assert posted["status"] == "POSTED"
    # Balance should now be 95 (the 5 KG variance was posted).
    assert _balance(authed, c) == Decimal("95")


def test_positive_variance_adds_stock(authed):
    c = _seed(authed)  # 100 KG
    _full_post(authed, c, system="100", counted="108")
    assert _balance(authed, c) == Decimal("108")


def test_zero_variance_no_movement(authed):
    c = _seed(authed)  # 100 KG
    _full_post(authed, c, system="100", counted="100")
    # No new ADJUST txn → balance unchanged.
    assert _balance(authed, c) == Decimal("100")


def test_uncounted_lines_skipped(authed):
    c = _seed(authed)  # 100 KG
    sc = authed.post("/api/v1/inventory/stock-counts", json={
        "number": f"SC-NULL-{uuid.uuid4().hex[:6]}",
        "location_id": c["loc"]["id"],
    }).json()
    # Line added but counted_qty omitted.
    authed.post("/api/v1/inventory/stock-count-lines", json={
        "stock_count_id": sc["id"],
        "product_variant_id": c["variant"]["id"],
        "system_qty": "100",
        "primary_uom_id": c["kg"],
    })
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/review")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/approve")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/post")
    assert _balance(authed, c) == Decimal("100")  # nothing posted


# ---------------------------------------------------------------------------
# Reopen + re-post
# ---------------------------------------------------------------------------


def test_reopen_then_repost_emits_delta_only(authed):
    c = _seed(authed)  # 100 KG
    posted = _full_post(authed, c, system="100", counted="95")
    sc_id = posted["id"]
    assert _balance(authed, c) == Decimal("95")  # −5 posted

    # Operator realises the actual count was 93 (not 95). Reopen.
    r = authed.post(f"/api/v1/inventory/stock-counts/{sc_id}/reopen")
    assert r.status_code == 200, r.text
    reopened = r.json()
    assert reopened["status"] == "VARIANCE_REVIEW"

    # Fix the count: patch the line to counted_qty=93 + recompute variance.
    line = next(ln for ln in authed.get("/api/v1/inventory/stock-count-lines").json()
                if ln["stock_count_id"] == sc_id)
    authed.patch(f"/api/v1/inventory/stock-count-lines/{line['id']}", json={
        "counted_qty": "93",
        "variance_qty": "-7",  # new total variance = -7
    })

    # Re-walk APPROVED → POST. The next post should emit only the
    # delta (-7 − -5 = -2), so balance lands at 95 − 2 = 93.
    authed.post(f"/api/v1/inventory/stock-counts/{sc_id}/approve")
    authed.post(f"/api/v1/inventory/stock-counts/{sc_id}/post")
    assert _balance(authed, c) == Decimal("93")


def test_reopen_with_no_change_is_idempotent(authed):
    c = _seed(authed)
    posted = _full_post(authed, c, system="100", counted="95")
    # Reopen + re-post without changing anything → no new ADJUST.
    authed.post(f"/api/v1/inventory/stock-counts/{posted['id']}/reopen")
    authed.post(f"/api/v1/inventory/stock-counts/{posted['id']}/approve")
    authed.post(f"/api/v1/inventory/stock-counts/{posted['id']}/post")
    assert _balance(authed, c) == Decimal("95")


def test_cannot_reopen_a_non_posted_count(authed):
    c = _seed(authed)
    sc = authed.post("/api/v1/inventory/stock-counts", json={
        "number": f"SC-NR-{uuid.uuid4().hex[:6]}",
        "location_id": c["loc"]["id"],
    }).json()
    r = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/reopen")
    assert r.status_code == 409, r.text


def test_action_catalog_includes_reopen(authed):
    ids = {a["action"] for a in authed.get("/api/v1/iam/actions").json()["actions"]}
    assert "inventory:stock-count.reopen" in ids
