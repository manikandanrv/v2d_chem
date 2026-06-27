"""R5 — per-suite licensing gate.

Reads ``tenant.settings.licensed_suites`` (a list of V2D SKU codes
like ``["V2D-PPQ", "V2D-MMI"]``) and rejects requests to endpoints
whose owning suite is not in the list.

Backward-compat rules:
- Tenant has no ``licensed_suites`` key in ``settings`` → all suites allowed.
- ``licensed_suites`` is the empty list → all suites allowed.
- Anonymous requests pass through (auth dep will 401 them downstream).
- Health, auth, base, i18n, and core_ paths bypass the gate (shared platform).

The gate runs *after* auth dependencies have been declared but before
they execute, by reading the JWT itself out of the ``Authorization``
header. Tenant settings are fetched once per request via a lightweight
DB call; a process-local TTL cache (60 s) keeps the hot path cheap.
"""

from __future__ import annotations

import time
from typing import Awaitable, Callable
from uuid import UUID

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.middleware.base import BaseHTTPMiddleware

from app.branding import Suite, suite_for_module
from app.core.security import JWT_KIND_DEVICE, decode_token
from app.db import SessionLocal
from app.modules.core_.models import Tenant


# Modules that are always allowed regardless of licensed_suites — they
# constitute the shared platform every tenant needs.
_ALWAYS_ALLOWED_MODULES: frozenset[str] = frozenset(
    {"healthz", "auth", "base", "i18n", "partners"}
)

# Lower-case suite codes accepted in the path (the alias scheme).
_SUITE_PATH_CODES: frozenset[str] = frozenset(
    {"ppq", "mmi", "anc", "hrm", "snm", "aai", "aid", "chm"}
)

_PATH_PREFIX = "/api/v1/"

# Process-local cache of tenant.settings so we don't hit Postgres on
# every request. TTL is short (60 s) so license changes propagate
# without a redeploy.
_TENANT_CACHE: dict[UUID, tuple[float, list[str] | None]] = {}
_CACHE_TTL_SECONDS = 60.0


def _resolve_suite_from_path(path: str) -> Suite | None:
    """Return the Suite that owns the URL, or ``None`` to bypass the gate.

    - ``/api/v1/ppq/production/orders`` → Suite.PPQ (extracted from path)
    - ``/api/v1/production/orders``    → Suite.PPQ (via suite_for_module)
    - ``/api/v1/healthz``              → None (shared)
    - any non-/api/v1 path              → None (bypass)
    """
    if not path.startswith(_PATH_PREFIX):
        return None
    tail = path[len(_PATH_PREFIX):]
    parts = tail.split("/", 2)
    if not parts or not parts[0]:
        return None

    head = parts[0].lower()
    if head in _ALWAYS_ALLOWED_MODULES:
        return None

    # Suite-prefixed alias path: /api/v1/ppq/production/orders
    if head in _SUITE_PATH_CODES:
        return Suite(f"V2D-{head.upper()}")

    # Legacy module path: /api/v1/production/orders
    suite = suite_for_module(head)
    # Suite.ERP is the "I don't know which suite owns this" sentinel —
    # treat as shared platform and bypass.
    if suite == Suite.ERP:
        return None
    return suite


def _licensed_suites_for(tenant_id: UUID) -> list[str] | None:
    """Look up the tenant's licensed suites (cached).

    Resolves both the legacy flat-list shape and the richer per-module
    shape introduced in IAM-3:

    - Legacy: ``settings.licensed_suites = ["V2D-PPQ", "V2D-MMI"]``.
    - New:    ``settings.licensed_modules = {
                  "V2D-PPQ": {"enabled": True, "expires_on": "2027-03-31"},
                  "V2D-ANC": {"enabled": True, "expires_on": null}
              }``

    For the new shape, a suite is considered licensed when
    ``enabled is True`` AND ``expires_on`` is either ``None`` or in
    the future. Expired entries are dropped from the returned list.

    Returns:
      - ``None`` when neither key is set or the resolved list is empty
        (open mode — every suite allowed).
      - A list of SKU codes otherwise.
    """
    from datetime import date as _date

    now = time.monotonic()
    cached = _TENANT_CACHE.get(tenant_id)
    if cached is not None and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    suites: list[str] | None = None
    with SessionLocal() as session:
        tenant = session.execute(
            select(Tenant).where(Tenant.id == tenant_id)
        ).scalar_one_or_none()
        settings = (tenant.settings or {}) if tenant else {}

        # Prefer the new licensed_modules shape when present.
        modules = settings.get("licensed_modules") if isinstance(settings, dict) else None
        if isinstance(modules, dict) and modules:
            today = _date.today()
            active: list[str] = []
            for sku, cfg in modules.items():
                if not isinstance(cfg, dict) or not cfg.get("enabled"):
                    continue
                exp = cfg.get("expires_on")
                if exp:
                    try:
                        if _date.fromisoformat(str(exp)) < today:
                            continue
                    except ValueError:
                        pass  # treat unparseable as never-expires
                active.append(sku)
            suites = active or None
        else:
            raw = settings.get("licensed_suites") if isinstance(settings, dict) else None
            suites = list(raw) if raw else None
    _TENANT_CACHE[tenant_id] = (now, suites)
    return suites


def _invalidate_cache(tenant_id: UUID) -> None:
    """Clear the cached licensed_suites entry for a tenant. Callers that
    mutate ``tenant.settings`` should invoke this so the gate sees the
    new licence within milliseconds rather than the 60 s TTL."""
    _TENANT_CACHE.pop(tenant_id, None)


def _decode_tenant_from_authz(authorization: str | None) -> UUID | None:
    """Best-effort tenant_id extraction from a JWT. Returns ``None`` if
    the header is missing/invalid — the auth dep on the handler will
    raise the proper 401 in that case."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1]
    try:
        claims = decode_token(token)
    except ValueError:
        return None
    if claims.get("kind") == JWT_KIND_DEVICE:
        # Device tokens carry tid too — gate them the same way.
        pass
    tid = claims.get("tid")
    if not tid:
        return None
    try:
        return UUID(tid)
    except (TypeError, ValueError):
        return None


class LicenseGateMiddleware(BaseHTTPMiddleware):
    """Reject requests when the tenant's ``licensed_suites`` doesn't
    cover the endpoint's owning suite. See module docstring for the
    full backward-compat rules."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable],
    ):
        suite = _resolve_suite_from_path(request.url.path)
        if suite is None:
            # Health, auth, shared platform, or non-/api/v1 — bypass.
            return await call_next(request)

        tenant_id = _decode_tenant_from_authz(request.headers.get("authorization"))
        if tenant_id is None:
            # Anonymous (no/invalid token) — let the auth dependency 401
            # downstream rather than masking it as 403.
            return await call_next(request)

        licensed = _licensed_suites_for(tenant_id)
        if not licensed:
            # Open mode — no licence list set, every suite allowed.
            return await call_next(request)

        if suite.value not in licensed:
            return JSONResponse(
                status_code=403,
                content={
                    "detail": {
                        "error_code": "license.suite_not_licensed",
                        "message": (
                            f"This tenant is not licensed for {suite.value}. "
                            f"Contact your account manager to add it."
                        ),
                        "suite": suite.value,
                        "licensed_suites": licensed,
                    },
                },
            )
        return await call_next(request)


__all__ = [
    "LicenseGateMiddleware",
    "_invalidate_cache",
]
