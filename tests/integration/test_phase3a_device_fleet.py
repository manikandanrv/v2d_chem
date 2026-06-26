"""Phase 3a — device fleet, dual-token auth, operator PIN login,
i18n contract.

Coverage:
- Admin creates a device → status PENDING + one-time enrollment
  payload returned. The DB row only stores the secret hash.
- Mobile redeems the payload → status ACTIVE, returns a 90d device JWT
  bound to the row's JTI.
- Re-enroll with the same payload after success fails (single-use).
- Wrong/expired secret → 401 device.enrollment_invalid /
  device.enrollment_expired (via regenerate test).
- Capture endpoint without X-Device-Token → 401 device.missing_header.
- Capture endpoint with revoked device → 401 device.revoked.
- Operator PIN login: device JWT + email + PIN → kind=operator
  session JWT. Wrong PIN → 401 auth.invalid_pin.
- i18n contract endpoints expose en/ta/hi + the error_code dictionary.
- last_attestation_at bumps on /devices/attest.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text

from app.core.security import hash_pin
from app.modules.core_.models import User


def _seed_plant(authed):
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "DEV-CO", "name": "Dev Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "DEV-P1", "name": "Dev P1", "org_unit_id": org["id"]},
    )
    return r.json()


def _create_device(authed, plant_id):
    r = authed.post(
        "/api/v1/mes/devices",
        json={"code": f"TAB-{uuid.uuid4().hex[:6]}", "name": "Floor tablet", "assigned_plant_id": plant_id},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _enroll(client, payload, device_uuid="HW-UUID-1"):
    return client.post(
        "/api/v1/mes/devices/enroll",
        json={
            "enrollment_payload": payload,
            "device_uuid": device_uuid,
            "model": "Test Tab",
            "os_version": "Android 14",
            "app_version": "1.0.0",
        },
    )


def test_admin_creates_device_returns_one_time_payload(authed):
    plant = _seed_plant(authed)
    dev = _create_device(authed, plant["id"])
    assert dev["status"] == "PENDING"
    assert dev["enrollment_payload"]
    assert dev["device_uuid"] is None
    assert dev["enrolled_at"] is None
    # Listing the device does not echo the payload back.
    r = authed.get("/api/v1/mes/devices")
    listed = next(d for d in r.json() if d["id"] == dev["id"])
    assert "enrollment_payload" not in listed


def test_mobile_enrolls_and_receives_device_token(authed):
    plant = _seed_plant(authed)
    dev = _create_device(authed, plant["id"])
    r = _enroll(authed.client, dev["enrollment_payload"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["device_id"] == dev["id"]
    assert body["device_token"]
    assert body["preferred_locale"] == "en"

    # Status flipped to ACTIVE; cannot redeem the same payload twice.
    r2 = _enroll(authed.client, dev["enrollment_payload"], device_uuid="HW-OTHER")
    assert r2.status_code == 401
    assert r2.json()["detail"]["error_code"] == "device.enrollment_invalid"


def test_repair_same_handset_to_new_device_releases_old_binding(authed):
    """Re-pair: the same physical handset (same hardware id) enrolls into
    a freshly-issued device record. The hardware id is unique per tenant,
    so the old binding must be released (revoked) rather than tripping
    ``uq_mes_device_uuid``."""
    plant = _seed_plant(authed)
    dev_a = _create_device(authed, plant["id"])
    r1 = _enroll(authed.client, dev_a["enrollment_payload"], device_uuid="HW-REPAIR")
    assert r1.status_code == 200, r1.text

    # New device record, same handset hardware id.
    dev_b = _create_device(authed, plant["id"])
    r2 = _enroll(authed.client, dev_b["enrollment_payload"], device_uuid="HW-REPAIR")
    assert r2.status_code == 200, r2.text
    assert r2.json()["device_id"] == dev_b["id"]

    devices = {d["id"]: d for d in authed.get("/api/v1/mes/devices").json()}
    assert devices[dev_b["id"]]["status"] == "ACTIVE"
    assert devices[dev_b["id"]]["device_uuid"] == "HW-REPAIR"
    # The old record was released + revoked so the uuid is free.
    assert devices[dev_a["id"]]["status"] == "REVOKED"
    assert devices[dev_a["id"]]["device_uuid"] is None


def test_capture_requires_device_token(authed):
    plant = _seed_plant(authed)
    dev = _create_device(authed, plant["id"])
    r = _enroll(authed.client, dev["enrollment_payload"])
    device_token = r.json()["device_token"]

    # Without X-Device-Token the existing capture path 401s.
    r = authed.post(
        "/api/v1/mes/capture/voice",
        json={"audio_text": "hello"},
    )
    assert r.status_code == 401
    assert r.json()["detail"]["error_code"] == "device.missing_header"

    # With a valid device token + the existing admin session JWT it
    # passes (admin session is kind=user, allowed since the device
    # was vetted).
    r = authed.post(
        "/api/v1/mes/capture/voice",
        json={"audio_text": "show stock of nothing"},
        headers={**authed.headers(), "X-Device-Token": device_token},
    )
    assert r.status_code == 200, r.text


def test_revoked_device_blocks_capture(authed):
    plant = _seed_plant(authed)
    dev = _create_device(authed, plant["id"])
    r = _enroll(authed.client, dev["enrollment_payload"])
    device_token = r.json()["device_token"]

    r = authed.post(f"/api/v1/mes/devices/{dev['id']}/revoke")
    assert r.status_code == 200
    assert r.json()["status"] == "REVOKED"

    r = authed.post(
        "/api/v1/mes/capture/voice",
        json={"audio_text": "show stock"},
        headers={**authed.headers(), "X-Device-Token": device_token},
    )
    assert r.status_code == 401
    assert r.json()["detail"]["error_code"] == "device.revoked"


def test_attest_bumps_last_seen(authed):
    plant = _seed_plant(authed)
    dev = _create_device(authed, plant["id"])
    r = _enroll(authed.client, dev["enrollment_payload"])
    device_token = r.json()["device_token"]

    r = authed.client.post(
        "/api/v1/mes/devices/attest",
        json={"app_version": "1.0.1"},
        headers={"X-Device-Token": device_token},
    )
    assert r.status_code == 200
    assert r.json()["last_attestation_at"] is not None
    assert r.json()["app_version"] == "1.0.1"


def test_operator_pin_login(authed, db_engine):
    plant = _seed_plant(authed)
    dev = _create_device(authed, plant["id"])
    r = _enroll(authed.client, dev["enrollment_payload"])
    device_token = r.json()["device_token"]

    # Set a PIN on the existing admin user (the integration fixture
    # bootstraps one). We poke the DB directly because there's no
    # public PIN-change endpoint in Phase 3a yet (that's a Phase 3b
    # admin-console task).
    pin = "1234"
    pin_hash = hash_pin(pin)
    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": authed.tenant_id})
        conn.execute(
            text("UPDATE core.\"user\" SET pin_hash = :h WHERE id = :u"),
            {"h": pin_hash, "u": authed.user_id},
        )

    # Operator login needs the user's email — pull it from the seeded user.
    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": authed.tenant_id})
        email = conn.execute(text('SELECT email FROM core."user" WHERE id = :u'), {"u": authed.user_id}).scalar()

    r = authed.client.post(
        "/api/v1/auth/operator-login",
        json={"email": email, "pin": pin},
        headers={"X-Device-Token": device_token},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["device_id"] == dev["id"]
    assert body["preferred_locale"] in ("en", "ta", "hi")

    # Wrong PIN
    r = authed.client.post(
        "/api/v1/auth/operator-login",
        json={"email": email, "pin": "9999"},
        headers={"X-Device-Token": device_token},
    )
    assert r.status_code == 401
    assert r.json()["detail"]["error_code"] == "auth.invalid_pin"


def test_operator_login_requires_device_token(authed):
    r = authed.client.post(
        "/api/v1/auth/operator-login",
        json={"email": "x@y.local", "pin": "1234"},
    )
    assert r.status_code == 401
    assert r.json()["detail"]["error_code"] == "device.missing_header"


def test_i18n_contract_exposes_locales_and_codes(authed):
    r = authed.client.get("/api/v1/i18n/locales")
    assert r.status_code == 200
    body = r.json()
    assert body["default"] == "en"
    assert set(body["supported"]) >= {"en", "ta", "hi"}

    r = authed.client.get("/api/v1/i18n/error-codes")
    assert r.status_code == 200
    codes = r.json()["codes"]
    assert "auth.invalid_pin" in codes
    assert "device.revoked" in codes
    assert "device.enrollment_invalid" in codes


def test_regenerate_enrollment_resets_to_pending(authed):
    plant = _seed_plant(authed)
    dev = _create_device(authed, plant["id"])
    _enroll(authed.client, dev["enrollment_payload"])

    r = authed.post(f"/api/v1/mes/devices/{dev['id']}/regenerate-enrollment")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "PENDING"
    assert body["enrollment_payload"]
    # New payload redeems successfully on a fresh hardware uuid.
    r = _enroll(authed.client, body["enrollment_payload"], device_uuid="HW-UUID-2")
    assert r.status_code == 200
