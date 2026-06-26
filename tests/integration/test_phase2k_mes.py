"""Phase 2k MES integration tests.

Covers:
- Voice capture: a "stock of Y-MES" command writes a CaptureEvent +
  PROPOSED ai.intent and returns the confirmation token. Confirming
  via /ai/confirm executes the QUERY_STOCK reader.
- QR capture: scanning a known lot code resolves the entity, writes
  a SCAN_LOT intent, and confirm returns the lot's balance.
- QR capture for a known PO number returns a START_OP-style intent.
- QR capture for an unknown code records FAILED.
- Vision capture with hint=defect logs a defect; confirming spawns a
  NonConformance and quarantines the lot.
- A device_session's last_seen_at bumps on each capture.
"""

from __future__ import annotations

from datetime import datetime, timezone


def _seed(authed):
    # Phase 3a: capture endpoints require a device token. Enroll once
    # per test so the existing flow works under the dual-token guard.
    authed.enroll_device()
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "MES-CO", "name": "MES Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "MES-P1", "name": "MES Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={"plant_id": plant["id"], "code": "WC-MES", "name": "WC MES", "process_family": "DYE"},
    )
    wc = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "MES-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "MES-LOC", "name": "Loc", "kind": "BIN"},
    )
    loc = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y-MES", "name": "Yarn MES", "type": "YARN", "base_uom_id": uoms["KG"]},
    )
    yp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": yp["id"],
            "code": "Y-MES",
            "name": "Yarn MES",
            "base_uom_id": uoms["KG"],
        },
    )
    yarn = r.json()
    return {"uoms": uoms, "plant": plant, "wc": wc, "loc": loc, "yarn": yarn}


def test_voice_capture_threads_through_ai_intent(authed):
    ctx = _seed(authed)
    # Seed 50 kg of yarn so QUERY_STOCK has something to return
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "Y-MES-LOT", "product_variant_id": ctx["yarn"]["id"]},
    )
    lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": ctx["yarn"]["id"],
            "lot_id": lot["id"],
            "location_id": ctx["loc"]["id"],
            "qty_primary": "50",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "50",
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/mes/capture/voice",
        json={"audio_text": "show stock of Y-MES"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["intent_kind"] == "QUERY_STOCK"
    assert body["requires_confirmation"] is True
    assert body["status"] == "INTERPRETED"
    intent_id = body["intent_id"]
    token = body["confirmation_token"]

    # Confirm to execute
    r = authed.post(
        "/api/v1/ai/confirm",
        json={"intent_id": intent_id, "confirmation_token": token},
    )
    assert r.status_code == 200, r.text
    body2 = r.json()
    assert body2["status"] == "EXECUTED"
    assert body2["result"]["qty_primary"] in ("50", "50.000000")


def test_qr_capture_resolves_lot_and_returns_balance(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "QR-LOT-1", "product_variant_id": ctx["yarn"]["id"]},
    )
    lot = r.json()
    authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": ctx["yarn"]["id"],
            "lot_id": lot["id"],
            "location_id": ctx["loc"]["id"],
            "qty_primary": "30",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "30",
        },
    )

    r = authed.post(
        "/api/v1/mes/capture/qr",
        json={"raw_qr": "QR-LOT-1"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["intent_kind"] == "SCAN_LOT"
    assert body["resolved_entity_kind"] == "LOT"
    assert body["resolved_entity_id"] == lot["id"]

    r = authed.post(
        "/api/v1/ai/confirm",
        json={"intent_id": body["intent_id"], "confirmation_token": body["confirmation_token"]},
    )
    assert r.status_code == 200
    result = r.json()["result"]
    assert result["lot_code"] == "QR-LOT-1"
    assert result["qty_primary"] in ("30", "30.000000")


def test_qr_capture_unknown_code_returns_failed(authed):
    _seed(authed)
    r = authed.post(
        "/api/v1/mes/capture/qr",
        json={"raw_qr": "DOES-NOT-EXIST"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "FAILED"
    assert body["intent_id"] is None


def test_vision_capture_defect_quarantines_lot(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "VIS-LOT", "product_variant_id": ctx["yarn"]["id"]},
    )
    lot = r.json()
    # The vision pipeline frames "defect on lot VIS-LOT" → REPORT_DEFECT
    r = authed.post(
        "/api/v1/mes/capture/vision",
        json={
            "image_ref": "s3://images/vis-1.jpg",
            "hint": "defect",
            "extracted_text": "VIS-LOT",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["intent_kind"] == "REPORT_DEFECT"

    r = authed.post(
        "/api/v1/ai/confirm",
        json={"intent_id": body["intent_id"], "confirmation_token": body["confirmation_token"]},
    )
    assert r.status_code == 200
    result = r.json()["result"]
    assert result["non_conformance_id"] is not None
    assert result["quarantined"] is True

    # Lot is now quarantined
    r = authed.get(f"/api/v1/inventory/lots/{lot['id']}")
    assert r.json()["is_quarantined"] is True


def test_device_session_last_seen_bumps(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/mes/device-sessions",
        json={
            "device_code": "TABLET-01",
            "user_id": authed.user_id,
            "work_center_id": ctx["wc"]["id"],
            "status": "ACTIVE",
        },
    )
    assert r.status_code == 201
    dev = r.json()
    assert dev["last_seen_at"] is None

    r = authed.post(
        "/api/v1/mes/capture/voice",
        json={
            "device_session_id": dev["id"],
            "audio_text": "show stock of Y-MES",
        },
    )
    assert r.status_code == 200

    r = authed.get(f"/api/v1/mes/device-sessions/{dev['id']}")
    assert r.json()["last_seen_at"] is not None


def test_end_op_voice_command_completes_operation(authed):
    """Operator says 'end operation MO-MES-1/10 qty 100' — the
    capture pipeline writes an END_OP intent; confirming it threads
    through production.complete_operation."""
    ctx = _seed(authed)

    # Build an MO with a qc-not-required op so it can be completed.
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "F-MES", "name": "Fabric MES", "type": "FABRIC", "base_uom_id": ctx["uoms"]["M"]},
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "F-MES-V",
            "name": "F MES V",
            "base_uom_id": ctx["uoms"]["M"],
        },
    )
    var = r.json()
    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-MES",
            "name": "RT",
            "product_id": fp["id"],
            "product_variant_id": var["id"],
            "is_default": True,
        },
    )
    rt = r.json()
    r = authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": rt["id"],
            "sequence": 10,
            "code": "WEAVE",
            "name": "Weave",
            "work_center_id": ctx["wc"]["id"],
            "process_family": "DYE",
            "run_minutes_per_uom": "0.1",
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-MES-1",
            "product_variant_id": var["id"],
            "qty_planned": "100",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    po = r.json()
    r = authed.post(f"/api/v1/production/orders/{po['id']}/release")
    assert r.status_code == 200

    r = authed.post(
        "/api/v1/mes/capture/voice",
        json={"audio_text": "end operation MO-MES-1/10 qty 100"},
    )
    body = r.json()
    assert body["intent_kind"] == "END_OP"

    r = authed.post(
        "/api/v1/ai/confirm",
        json={"intent_id": body["intent_id"], "confirmation_token": body["confirmation_token"]},
    )
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    assert res["qty_good"] == "100"

    # Op flipped to COMPLETED
    r = authed.get(f"/api/v1/production/orders/{po['id']}/operations")
    op = r.json()[0]
    assert op["status"] == "COMPLETED"
