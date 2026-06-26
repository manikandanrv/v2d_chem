from collections.abc import Iterator
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.errors import CodedHTTPException
from app.core.security import JWT_KIND_DEVICE, JWT_KIND_OPERATOR, JWT_KIND_USER, decode_token
from app.db import SessionLocal


class Principal:
    def __init__(
        self,
        user_id: UUID,
        tenant_id: UUID,
        scopes: list[str],
        kind: str = JWT_KIND_USER,
        device_id: UUID | None = None,
    ):
        self.user_id = user_id
        self.tenant_id = tenant_id
        self.scopes = scopes
        self.kind = kind
        self.device_id = device_id


def _decode_principal(authorization: str | None) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise CodedHTTPException(401, "auth.missing_token")
    token = authorization.split(" ", 1)[1]
    try:
        claims = decode_token(token)
    except ValueError as e:
        raise CodedHTTPException(401, "auth.invalid_token") from e
    kind = claims.get("kind", JWT_KIND_USER)
    if kind == JWT_KIND_DEVICE:
        # Device-only tokens cannot stand in for an operator session.
        raise CodedHTTPException(401, "auth.token_kind_mismatch")
    did = claims.get("did")
    return Principal(
        user_id=UUID(claims["sub"]),
        tenant_id=UUID(claims["tid"]),
        scopes=claims.get("scopes", []),
        kind=kind,
        device_id=UUID(did) if did else None,
    )


def get_db() -> Iterator[Session]:
    """Plain DB session (no tenant scope). Use only on unauthenticated endpoints
    such as token issuance and health checks."""
    with SessionLocal() as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise


def get_principal(authorization: str | None = Header(default=None)) -> Principal:
    return _decode_principal(authorization)


def get_scoped_session(
    authorization: str | None = Header(default=None),
) -> Iterator[tuple[Session, Principal]]:
    """Auth dep that yields a Session pre-scoped to the principal's tenant.

    The GUC ``app.tenant_id`` is bound on every transaction via a SQLAlchemy
    after_begin event hook so RLS evaluates correctly for all queries on this
    session, including those within nested SAVEPOINTs.
    """
    principal = _decode_principal(authorization)
    with SessionLocal() as session:
        # Stamp the acting user on the session so services (post_movement)
        # can record who performed an action — survives the threadpool
        # boundary that a contextvar would not.
        session.info["actor_user_id"] = principal.user_id
        from sqlalchemy import event as _event

        @_event.listens_for(session, "after_begin")
        def _set_tenant(_session, _transaction, connection):  # noqa: ARG001
            connection.execute(
                text("SELECT set_config('app.tenant_id', :v, true)"),
                {"v": str(principal.tenant_id)},
            )

        try:
            yield session, principal
        except Exception:
            session.rollback()
            raise


def require_scope(scope: str):
    def _checker(principal: Principal = Depends(get_principal)) -> Principal:
        if scope not in principal.scopes and "*" not in principal.scopes:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"missing scope: {scope}")
        return principal

    return _checker


def get_capture_session(
    authorization: str | None = Header(default=None),
    x_device_token: str | None = Header(default=None, alias="X-Device-Token"),
) -> Iterator[tuple[Session, Principal]]:
    """Phase 3a dual-token dep for shop-floor capture endpoints.

    Verifies both:
      * operator/user session JWT (Authorization header)
      * device fleet JWT (X-Device-Token header)

    Asserts the device row is ACTIVE and (when the session is
    ``kind=operator``) that the operator token's ``did`` matches the
    device JWT's subject — so an operator token leaked from one
    handheld cannot be replayed on another. Yields a session scoped
    to the principal's tenant, same as :func:`get_scoped_session`.
    """
    from app.modules.mes import device_service  # local import: avoids cycles at import time

    principal = _decode_principal(authorization)
    if not x_device_token:
        raise CodedHTTPException(401, "device.missing_header")

    with SessionLocal() as session:
        session.info["actor_user_id"] = principal.user_id
        from sqlalchemy import event as _event

        @_event.listens_for(session, "after_begin")
        def _set_tenant(_session, _transaction, connection):  # noqa: ARG001
            connection.execute(
                text("SELECT set_config('app.tenant_id', :v, true)"),
                {"v": str(principal.tenant_id)},
            )

        # Touch the tenant binding so the device verify query runs
        # under RLS (mes.device is tenant-scoped).
        session.execute(text("SELECT 1"))

        dev = device_service._verify_device_token(session, x_device_token)
        if dev.tenant_id != principal.tenant_id:
            raise CodedHTTPException(401, "auth.token_kind_mismatch")
        if principal.kind == JWT_KIND_OPERATOR and principal.device_id != dev.id:
            raise CodedHTTPException(401, "auth.token_kind_mismatch")
        # Pin the device id onto the principal so capture services
        # can stamp every event with the resolved fleet device.
        principal.device_id = dev.id

        try:
            yield session, principal
        except Exception:
            session.rollback()
            raise
