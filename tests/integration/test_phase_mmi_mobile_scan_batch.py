"""Phase MMI-MOBILE — Scan batch endpoint with per-item idempotency.

The Flutter mobile shell's offline queue (sqflite-backed)
drains pending scan actions on every connectivity tick. A
flaky network can cause the same row to be POSTed twice; the
batch handler dedups via ``(tenant, idempotency_key)`` and
replays the cached response without re-executing the
underlying action.

Coverage:
  · happy-path batch with 3 mixed actions writes all 3.
  · replay returns ``replayed=true`` + same response shape.
  · error response is cached too (so retries don't accidentally
    re-execute a known-bad request).
  · mixed-success batch counts accepted / failed correctly.
  · unknown action returns 422 status_code per item without
    breaking the batch.
"""

from __future__ import annotations

import uuid


def _seed(authed) -> dict:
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
    loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MB-L-{uuid.uuid4().hex[:5]}",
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
    label = authed.post("/api/v1/inventory/qr-labels/generate", json={
        "kind": "LOCATION", "entity_ids": [loc["id"]],
    }).json()[0]
    return {
        "uoms": uoms, "loc": loc, "variant": variant,
        "kg_code": "KG", "label_code": label["code"],
    }


def _key() -> str:
    return f"mb-{uuid.uuid4().hex[:12]}"


def test_batch_dispatches_each_item(authed):
    c = _seed(authed)
    items = [
        {
            "idempotency_key": _key(),
            "action": "resolve",
            "parameters": {"code": c["label_code"]},
        },
        {
            "idempotency_key": _key(),
            "action": "receive",
            "parameters": {
                "location_code": c["loc"]["code"],
                "variant_code": c["variant"]["code"],
                "qty": "10",
                "primary_uom_code": c["kg_code"],
            },
        },
        {
            "idempotency_key": _key(),
            "action": "receive",
            "parameters": {
                "location_code": c["loc"]["code"],
                "variant_code": c["variant"]["code"],
                "qty": "5",
                "primary_uom_code": c["kg_code"],
            },
        },
    ]
    r = authed.post("/api/v1/inventory/scan/batch", json=items)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["accepted"] == 3
    assert body["replayed"] == 0
    assert body["failed"] == 0
    assert len(body["results"]) == 3
    for result in body["results"]:
        assert result["status_code"] == 200
        assert result["replayed"] is False


def test_replay_returns_cached_response(authed):
    c = _seed(authed)
    key = _key()
    item = {
        "idempotency_key": key,
        "action": "receive",
        "parameters": {
            "location_code": c["loc"]["code"],
            "variant_code": c["variant"]["code"],
            "qty": "7",
            "primary_uom_code": c["kg_code"],
        },
    }
    first = authed.post("/api/v1/inventory/scan/batch", json=[item]).json()
    assert first["accepted"] == 1
    txn_id_first = first["results"][0]["response"]["txn_id"]

    # Re-POST the same key → replay.
    second = authed.post("/api/v1/inventory/scan/batch", json=[item]).json()
    assert second["accepted"] == 0
    assert second["replayed"] == 1
    assert second["results"][0]["replayed"] is True
    assert second["results"][0]["response"]["txn_id"] == txn_id_first

    # Balance reflects ONE receipt of 7 KG, not two.
    bal = next(
        b for b in authed.get("/api/v1/inventory/balances").json()
        if b["location_id"] == c["loc"]["id"]
        and b["product_variant_id"] == c["variant"]["id"]
    )
    assert bal["qty_primary"] == "7.000000"


def test_failed_response_is_cached(authed):
    """A known-bad request (bad variant code) should cache the
    400 response so a retry doesn't re-roll the lookup."""
    c = _seed(authed)
    key = _key()
    item = {
        "idempotency_key": key,
        "action": "receive",
        "parameters": {
            "location_code": c["loc"]["code"],
            "variant_code": "BOGUS-CODE",
            "qty": "1",
            "primary_uom_code": c["kg_code"],
        },
    }
    first = authed.post("/api/v1/inventory/scan/batch", json=[item]).json()
    assert first["failed"] == 1
    assert first["results"][0]["status_code"] == 400
    assert "BOGUS" in first["results"][0]["response"]["detail"]

    second = authed.post("/api/v1/inventory/scan/batch", json=[item]).json()
    assert second["replayed"] == 1
    assert second["results"][0]["status_code"] == 400


def test_mixed_success_batch_counts(authed):
    c = _seed(authed)
    items = [
        # ok
        {
            "idempotency_key": _key(),
            "action": "receive",
            "parameters": {
                "location_code": c["loc"]["code"],
                "variant_code": c["variant"]["code"],
                "qty": "3",
                "primary_uom_code": c["kg_code"],
            },
        },
        # bad variant
        {
            "idempotency_key": _key(),
            "action": "receive",
            "parameters": {
                "location_code": c["loc"]["code"],
                "variant_code": "BAD-1",
                "qty": "3",
                "primary_uom_code": c["kg_code"],
            },
        },
        # unknown action
        {
            "idempotency_key": _key(),
            "action": "fly-to-mars",
            "parameters": {},
        },
    ]
    body = authed.post("/api/v1/inventory/scan/batch", json=items).json()
    assert body["accepted"] == 1
    assert body["failed"] == 2
    statuses = sorted(r["status_code"] for r in body["results"])
    assert statuses == [200, 400, 422]


def test_each_item_independently_cached(authed):
    """Replaying one key shouldn't touch another."""
    c = _seed(authed)
    key_a = _key()
    key_b = _key()
    items = [
        {
            "idempotency_key": key_a,
            "action": "receive",
            "parameters": {
                "location_code": c["loc"]["code"],
                "variant_code": c["variant"]["code"],
                "qty": "2",
                "primary_uom_code": c["kg_code"],
            },
        },
        {
            "idempotency_key": key_b,
            "action": "receive",
            "parameters": {
                "location_code": c["loc"]["code"],
                "variant_code": c["variant"]["code"],
                "qty": "4",
                "primary_uom_code": c["kg_code"],
            },
        },
    ]
    first = authed.post("/api/v1/inventory/scan/batch", json=items).json()
    assert first["accepted"] == 2

    # Replay only key_a; key_b absent — only one row processed.
    second = authed.post(
        "/api/v1/inventory/scan/batch", json=[items[0]],
    ).json()
    assert second["replayed"] == 1
    bal = next(
        b for b in authed.get("/api/v1/inventory/balances").json()
        if b["location_id"] == c["loc"]["id"]
        and b["product_variant_id"] == c["variant"]["id"]
    )
    # 2 + 4 from the first batch; replay didn't add anything.
    assert bal["qty_primary"] == "6.000000"


def test_action_catalog_includes_batch(authed):
    ids = {a["action"] for a in authed.get("/api/v1/iam/actions").json()["actions"]}
    assert "inventory:scan.batch" in ids
