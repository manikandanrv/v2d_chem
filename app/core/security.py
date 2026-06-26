from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from uuid import UUID

import bcrypt
from jose import JWTError, jwt

from app.config import get_settings

# JWT ``kind`` discriminators. ``user`` is the legacy session token
# minted by /auth/token. ``device`` is the long-lived (90d) token
# bound to a row in ``mes.device``. ``operator`` is the dual-bound
# session minted by /auth/operator-login (carries both user+device).
JWT_KIND_USER = "user"
JWT_KIND_DEVICE = "device"
JWT_KIND_OPERATOR = "operator"


def _truncate(plain: str) -> bytes:
    return plain.encode("utf-8")[:72]


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(_truncate(plain), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_truncate(plain), hashed.encode("utf-8"))
    except ValueError:
        return False


# PIN follows the same bcrypt path. We keep a separate name so the
# call sites read clearly and so we can tighten PIN rules (length,
# rate-limiting) without touching password code.
def hash_pin(plain: str) -> str:
    return hash_password(plain)


def verify_pin(plain: str, hashed: str) -> bool:
    return verify_password(plain, hashed)


def issue_token(*, user_id: UUID, tenant_id: UUID, scopes: list[str] | None = None) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "kind": JWT_KIND_USER,
        "scopes": scopes or [],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=s.jwt_expire_min)).timestamp()),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def issue_device_token(*, device_id: UUID, tenant_id: UUID, jti: str | None = None) -> tuple[str, str]:
    """Long-lived (90d default) token bound to a single mes.device row.
    Returns ``(jwt, jti)``. The caller persists ``jti`` on the device
    row so revoking the row invalidates the token even if ``exp`` is
    far in the future."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    jti = jti or token_urlsafe(24)
    payload = {
        "sub": str(device_id),
        "tid": str(tenant_id),
        "kind": JWT_KIND_DEVICE,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=s.device_jwt_expire_days)).timestamp()),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm), jti


def issue_operator_token(
    *,
    user_id: UUID,
    tenant_id: UUID,
    device_id: UUID,
    scopes: list[str] | None = None,
) -> str:
    """Short-lived (default 8h) session minted after PIN login. Both
    user and device IDs are baked in so the capture endpoints can
    cross-check that the operator hasn't roamed onto an unenrolled
    handheld."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "did": str(device_id),
        "kind": JWT_KIND_OPERATOR,
        "scopes": scopes or [],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=s.operator_jwt_expire_min)).timestamp()),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_token(token: str) -> dict:
    s = get_settings()
    try:
        return jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
    except JWTError as exc:
        raise ValueError("invalid token") from exc
