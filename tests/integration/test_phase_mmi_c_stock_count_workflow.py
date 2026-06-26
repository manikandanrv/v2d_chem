"""Phase MMI-C — Stock Count workflow state transitions.

Tables + status enum landed in MMI-A (CRUD-only). This phase
wires the transitions:

    PLANNED → IN_COUNT → VARIANCE_REVIEW → APPROVED → POSTED → CLOSED
                                                                │
    (any non-terminal pre-POSTED) ──cancel──▶ CANCELLED

Per MMI-C scope: FROZEN unused this phase, ``post`` is a
status flip + ``posted_at`` only (variance-adjustment txns
ship later). The ``review`` transition stamps each line's
``variance_qty := counted_qty - system_qty`` so the review
screen has the deltas pre-computed.
"""

from __future__ import annotations

import uuid


def _seed(authed) -> dict:
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"MC-{uuid.uuid4().hex[:5]}", "name": "MC Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"MC-P-{uuid.uuid4().hex[:5]}", "name": "MC plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"MC-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MC-L-{uuid.uuid4().hex[:5]}",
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
    return {"uoms": uoms, "location": loc, "variant": variant, "kg": uoms["KG"]}


def _create_count(authed, c, *, scope: str = "CYCLE") -> dict:
    r = authed.post("/api/v1/inventory/stock-counts", json={
        "number": f"SC-{uuid.uuid4().hex[:6]}",
        "location_id": c["location"]["id"],
        "scope": scope,
    })
    assert r.status_code == 201, r.text
    return r.json()


def _add_line(authed, c, sc_id: str, *, system: str, counted: str | None = None) -> dict:
    body = {
        "stock_count_id": sc_id,
        "product_variant_id": c["variant"]["id"],
        "system_qty": system,
        "primary_uom_id": c["kg"],
    }
    if counted is not None:
        body["counted_qty"] = counted
    r = authed.post("/api/v1/inventory/stock-count-lines", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_full_workflow_planned_to_closed(authed):
    c = _seed(authed)
    # MMI-UX1: post now emits ADJUST txns for variances, so the
    # location needs enough on-hand to absorb the −2 KG variance.
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["location"]["id"],
        "qty_primary": "100",
        "primary_uom_id": c["kg"],
        "unit_cost": "10",
    })
    sc = _create_count(authed, c)
    assert sc["status"] == "PLANNED"

    _add_line(authed, c, sc["id"], system="100", counted="98")

    started = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start").json()
    assert started["status"] == "IN_COUNT"

    reviewed = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/review").json()
    assert reviewed["status"] == "VARIANCE_REVIEW"
    assert reviewed["counted_at"] is not None
    # ``review`` should have stamped variance_qty on the line.
    lines = authed.get("/api/v1/inventory/stock-count-lines").json()
    sc_lines = [ln for ln in lines if ln["stock_count_id"] == sc["id"]]
    assert sc_lines[0]["variance_qty"] == "-2.000000"

    approved = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/approve").json()
    assert approved["status"] == "APPROVED"

    posted = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/post").json()
    assert posted["status"] == "POSTED"
    assert posted["posted_at"] is not None

    closed = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/close").json()
    assert closed["status"] == "CLOSED"


# ---------------------------------------------------------------------------
# Variance recompute
# ---------------------------------------------------------------------------


def test_review_recomputes_variance_for_multiple_lines(authed):
    c = _seed(authed)
    # A second variant so we can have two distinct (variant, lot) keys
    # on the count without tripping the per-line uniqueness.
    p2 = authed.post("/api/v1/master/products", json={
        "code": f"P2-{uuid.uuid4().hex[:5]}", "name": "P2",
        "type": "YARN", "base_uom_id": c["kg"],
    }).json()
    v2 = authed.post("/api/v1/master/product-variants", json={
        "product_id": p2["id"], "code": p2["code"] + "-V1",
        "name": "P2 v1", "base_uom_id": c["kg"],
    }).json()
    sc = _create_count(authed, c)
    _add_line(authed, c, sc["id"], system="50", counted="55")  # +5
    # Second line uses v2.
    authed.post("/api/v1/inventory/stock-count-lines", json={
        "stock_count_id": sc["id"],
        "product_variant_id": v2["id"],
        "system_qty": "30",
        "counted_qty": "25",
        "primary_uom_id": c["kg"],
    })

    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/review")

    rows = authed.get("/api/v1/inventory/stock-count-lines").json()
    deltas = sorted(
        ln["variance_qty"]
        for ln in rows
        if ln["stock_count_id"] == sc["id"]
    )
    assert deltas == ["-5.000000", "5.000000"]


def test_review_leaves_uncounted_lines_at_null_variance(authed):
    c = _seed(authed)
    sc = _create_count(authed, c)
    _add_line(authed, c, sc["id"], system="20")  # counted_qty omitted

    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/review")

    rows = authed.get("/api/v1/inventory/stock-count-lines").json()
    sc_lines = [ln for ln in rows if ln["stock_count_id"] == sc["id"]]
    assert sc_lines[0]["counted_qty"] is None
    assert sc_lines[0]["variance_qty"] is None


# ---------------------------------------------------------------------------
# Negative paths
# ---------------------------------------------------------------------------


def test_cannot_approve_in_count(authed):
    c = _seed(authed)
    sc = _create_count(authed, c)
    _add_line(authed, c, sc["id"], system="10", counted="9")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start")
    r = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/approve")
    assert r.status_code == 409, r.text


def test_cannot_post_before_approve(authed):
    c = _seed(authed)
    sc = _create_count(authed, c)
    _add_line(authed, c, sc["id"], system="10", counted="10")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/review")
    r = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/post")
    # VARIANCE_REVIEW → POSTED is illegal; must go via APPROVED.
    assert r.status_code == 409, r.text


def test_cancel_from_planned(authed):
    c = _seed(authed)
    sc = _create_count(authed, c)
    cancelled = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/cancel").json()
    assert cancelled["status"] == "CANCELLED"


def test_cannot_cancel_after_post(authed):
    c = _seed(authed)
    sc = _create_count(authed, c)
    _add_line(authed, c, sc["id"], system="10", counted="10")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/review")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/approve")
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/post")
    r = authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/cancel")
    assert r.status_code == 409, r.text


def test_unknown_count_returns_404(authed):
    r = authed.post(f"/api/v1/inventory/stock-counts/{uuid.uuid4()}/start")
    assert r.status_code == 404, r.text
