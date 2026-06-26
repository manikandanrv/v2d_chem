"""Phase 3a — device fleet enrollment + attest + operator login.

Two tokens travel together on shop-floor calls:

  1. ``Authorization: Bearer <session_jwt>`` — operator (kind=operator
     or kind=user). PIN-login mints kind=operator with both ``sub``
     (user_id) and ``did`` (device_id).
  2. ``X-Device-Token: <device_jwt>`` — long-lived device token
     (kind=device, 90d). Bound to a row in ``mes.device``. Revoking
     the row by flipping status=REVOKED makes the next request 401.

Enrollment path:
  admin: POST /mes/devices       → (PENDING, returns one-time payload)
  mobile: POST /mes/devices/enroll  → (ACTIVE, returns device JWT)
  mobile: POST /mes/devices/attest  → bumps last_attestation_at

Operator login (PIN):
  mobile: POST /auth/operator-login  → kind=operator session JWT
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.errors import CodedHTTPException
from app.core.security import (
    JWT_KIND_DEVICE,
    JWT_KIND_OPERATOR,
    JWT_KIND_USER,
    decode_token,
    hash_password,
    issue_device_token,
    issue_operator_token,
    verify_password,
    verify_pin,
)
from app.modules.core_.models import Tenant, User
from app.modules.mes import models as M

ENROLLMENT_SECRET_BYTES = 24


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _encode_payload(tenant_id: UUID, device_id: UUID, secret: str) -> str:
    """One-time pairing string the admin shows the mobile via QR. We
    base64url-encode a small JSON object so the wire format is opaque
    + URL-safe + easy for the mobile to parse. Tenant id is included
    so the unauthenticated enroll endpoint can bind RLS before looking
    up the device row."""
    raw = json.dumps(
        {"t": str(tenant_id), "d": str(device_id), "s": secret},
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode_payload(payload: str) -> tuple[UUID, UUID, str]:
    pad = "=" * (-len(payload) % 4)
    try:
        raw = base64.urlsafe_b64decode((payload + pad).encode("ascii"))
        obj = json.loads(raw)
        return UUID(obj["t"]), UUID(obj["d"]), str(obj["s"])
    except Exception as e:
        raise CodedHTTPException(401, "device.enrollment_invalid") from e


# --- admin -----------------------------------------------------------------

def create_device(session: Session, *, tenant_id: UUID, payload: dict) -> dict:
    settings = get_settings()
    secret = token_urlsafe(ENROLLMENT_SECRET_BYTES)
    expires_at = _now() + timedelta(hours=settings.enrollment_secret_ttl_hours)

    dev = M.Device(
        tenant_id=tenant_id,
        code=payload["code"],
        name=payload["name"],
        assigned_plant_id=payload.get("assigned_plant_id"),
        assigned_work_center_id=payload.get("assigned_work_center_id"),
        preferred_locale=payload.get("preferred_locale") or settings.default_locale,
        status="PENDING",
        enrollment_secret_hash=hash_password(secret),
        enrollment_expires_at=expires_at,
    )
    session.add(dev)
    session.flush()
    enroll_payload = _encode_payload(dev.tenant_id, dev.id, secret)
    view = _device_view(dev, enrollment_payload=enroll_payload)
    session.commit()
    return view


def list_devices(session: Session, *, tenant_id: UUID) -> list[dict]:
    rows = session.execute(
        select(M.Device).where(M.Device.tenant_id == tenant_id).order_by(M.Device.code)
    ).scalars().all()
    return [_device_view(d) for d in rows]


def revoke_device(session: Session, *, tenant_id: UUID, device_id: UUID) -> dict:
    dev = _get_device(session, tenant_id, device_id)
    dev.status = "REVOKED"
    dev.device_jwt_jti = None
    session.flush()
    view = _device_view(dev)
    session.commit()
    return view


def regenerate_enrollment(session: Session, *, tenant_id: UUID, device_id: UUID) -> dict:
    settings = get_settings()
    dev = _get_device(session, tenant_id, device_id)
    secret = token_urlsafe(ENROLLMENT_SECRET_BYTES)
    dev.enrollment_secret_hash = hash_password(secret)
    dev.enrollment_expires_at = _now() + timedelta(hours=settings.enrollment_secret_ttl_hours)
    dev.status = "PENDING"
    dev.device_jwt_jti = None
    dev.enrolled_at = None
    session.flush()
    view = _device_view(dev, enrollment_payload=_encode_payload(dev.tenant_id, dev.id, secret))
    session.commit()
    return view


# --- mobile ----------------------------------------------------------------

def enroll_device(session: Session, *, payload: dict) -> dict:
    """Unauthenticated enrollment — the secret + tenant id baked into
    the QR are the auth factors. We bind RLS to the encoded tenant
    before looking up the device so the FORCE ROW LEVEL SECURITY
    policy lets us see the row.
    """
    from sqlalchemy import text

    tenant_id, device_id, secret = _decode_payload(payload["enrollment_payload"])
    session.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": str(tenant_id)})
    dev = session.get(M.Device, device_id)
    if dev is not None and dev.tenant_id != tenant_id:
        # Defence in depth: payload tenant must match the row.
        raise CodedHTTPException(401, "device.enrollment_invalid")
    if dev is None:
        raise CodedHTTPException(401, "device.enrollment_invalid")
    if dev.status not in ("PENDING",):
        # Already enrolled or revoked; require admin regenerate.
        raise CodedHTTPException(401, "device.enrollment_invalid")
    if dev.enrollment_expires_at is None or dev.enrollment_expires_at < _now():
        raise CodedHTTPException(401, "device.enrollment_expired")
    if not dev.enrollment_secret_hash or not verify_password(secret, dev.enrollment_secret_hash):
        raise CodedHTTPException(401, "device.enrollment_invalid")

    # The same physical handset (same hardware id) may already be bound to
    # a different device record — a re-pair after reinstall, or the admin
    # issued a fresh device row. ``device_uuid`` is unique per tenant, so
    # release it from any other row first (revoke the stale binding),
    # otherwise the bind below trips ``uq_mes_device_uuid``.
    from sqlalchemy import select as _select

    for other in session.execute(
        _select(M.Device).where(
            M.Device.tenant_id == tenant_id,
            M.Device.device_uuid == payload["device_uuid"],
            M.Device.id != dev.id,
        )
    ).scalars().all():
        other.device_uuid = None
        other.status = "REVOKED"
        other.device_jwt_jti = None
    session.flush()

    # Pin to the supplied hardware id.
    dev.device_uuid = payload["device_uuid"]
    dev.model = payload.get("model")
    dev.os_version = payload.get("os_version")
    dev.app_version = payload.get("app_version")
    dev.status = "ACTIVE"
    dev.enrolled_at = _now()
    dev.enrollment_secret_hash = None
    dev.enrollment_expires_at = None

    token, jti = issue_device_token(device_id=dev.id, tenant_id=dev.tenant_id)
    dev.device_jwt_jti = jti
    dev.last_attestation_at = _now()
    session.flush()
    expires_at = _now() + timedelta(days=get_settings().device_jwt_expire_days)
    response = {
        "device_id": dev.id,
        "device_token": token,
        "expires_at": expires_at,
        "preferred_locale": dev.preferred_locale,
        "tenant_id": dev.tenant_id,
    }
    session.commit()
    return response


def attest_device(session: Session, *, device_token: str, payload: dict) -> dict:
    dev = _verify_device_token(session, device_token)
    if payload.get("app_version"):
        dev.app_version = payload["app_version"]
    if payload.get("os_version"):
        dev.os_version = payload["os_version"]
    if payload.get("model"):
        dev.model = payload["model"]
    dev.last_attestation_at = _now()
    session.flush()
    view = _device_view(dev)
    session.commit()
    return view


def operator_login(session: Session, *, device_token: str, payload: dict) -> dict:
    """PIN-based operator login. The device token authenticates the
    handheld; PIN authenticates the person. We mint a kind=operator
    session bound to both ids."""
    dev = _verify_device_token(session, device_token)
    user = session.execute(
        select(User).where(
            User.tenant_id == dev.tenant_id, User.email == payload["email"]
        )
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise CodedHTTPException(401, "auth.invalid_credentials")
    if not user.pin_hash or not verify_pin(payload["pin"], user.pin_hash):
        raise CodedHTTPException(401, "auth.invalid_pin")

    token = issue_operator_token(
        user_id=user.id,
        tenant_id=dev.tenant_id,
        device_id=dev.id,
        scopes=["*"],
    )
    settings = get_settings()
    expires_at = _now() + timedelta(minutes=settings.operator_jwt_expire_min)
    return {
        "access_token": token,
        "user_id": user.id,
        "device_id": dev.id,
        "tenant_id": dev.tenant_id,
        "preferred_locale": user.preferred_locale or dev.preferred_locale,
        "expires_at": expires_at,
    }


# --- helpers ---------------------------------------------------------------

def _get_device(session: Session, tenant_id: UUID, device_id: UUID) -> M.Device:
    dev = session.get(M.Device, device_id)
    if dev is None or dev.tenant_id != tenant_id:
        raise CodedHTTPException(404, "device.not_found")
    return dev


def _verify_device_token(session: Session, token: str) -> M.Device:
    """Decode a device JWT, look up the row, assert ACTIVE + JTI matches.
    Used by both ``/devices/attest`` (device-only) and the dual-token
    middleware (alongside an operator token)."""
    from sqlalchemy import text

    try:
        claims = decode_token(token)
    except ValueError as e:
        raise CodedHTTPException(401, "auth.invalid_token") from e
    if claims.get("kind") != JWT_KIND_DEVICE:
        raise CodedHTTPException(401, "auth.token_kind_mismatch")
    try:
        device_id = UUID(claims["sub"])
        tenant_id = UUID(claims["tid"])
    except Exception as e:
        raise CodedHTTPException(401, "auth.invalid_token") from e
    # Bind RLS to the token's tenant before the lookup. Verifying the
    # row matches that tenant is a downstream check.
    session.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": str(tenant_id)})
    dev = session.get(M.Device, device_id)
    if dev is None or dev.tenant_id != tenant_id:
        raise CodedHTTPException(401, "device.not_found")
    if dev.status != "ACTIVE":
        raise CodedHTTPException(401, "device.revoked" if dev.status == "REVOKED" else "device.pending")
    if not dev.device_jwt_jti or dev.device_jwt_jti != claims.get("jti"):
        # Token outdated (re-enrolled or revoked).
        raise CodedHTTPException(401, "device.revoked")
    return dev


def _device_view(dev: M.Device, *, enrollment_payload: str | None = None) -> dict:
    out = {
        "id": dev.id,
        "code": dev.code,
        "name": dev.name,
        "device_uuid": dev.device_uuid,
        "assigned_plant_id": dev.assigned_plant_id,
        "assigned_work_center_id": dev.assigned_work_center_id,
        "status": dev.status,
        "enrollment_expires_at": dev.enrollment_expires_at,
        "enrolled_at": dev.enrolled_at,
        "last_attestation_at": dev.last_attestation_at,
        "app_version": dev.app_version,
        "os_version": dev.os_version,
        "model": dev.model,
        "preferred_locale": dev.preferred_locale,
    }
    if enrollment_payload is not None:
        out["enrollment_payload"] = enrollment_payload
    return out
