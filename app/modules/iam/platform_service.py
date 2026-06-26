"""Platform administration service (cross-tenant operations).

Every function here is intended to be invoked by a principal whose
attached role carries the ``platform.super-admin`` policy. The router
layer enforces that via ``require_action("platform:...", ...)``; the
service layer assumes the gate has already passed and does the
mechanical work — tenant CRUD, bootstrap-admin user creation, per-
module licensing toggles.

Caller contract: pass a SQLAlchemy ``Session`` that has *no* tenant
RLS context set (platform reads must see every tenant), or set the
context to a benign sentinel before calling. The functions issue
``SELECT set_config('app.tenant_id', ...)`` themselves where they
need to manipulate a specific tenant's tenant-scoped rows.
"""

from __future__ import annotations

import re
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.modules.base.service import DuplicateError, NotFoundError
from app.modules.core_.models import Role, Tenant, User, UserRole
from app.modules.iam import models as M


_TENANT_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_-]{1,31}$")
_VALID_SKUS = frozenset({
    "V2D-PPQ", "V2D-MMI", "V2D-ANC", "V2D-HRM",
    "V2D-SNM", "V2D-AAI", "V2D-AID",
})


# ---------------------------------------------------------------------------
# Tenant CRUD
# ---------------------------------------------------------------------------


def list_tenants(session: Session, *, include_disabled: bool = True) -> list[Tenant]:
    q = select(Tenant).order_by(Tenant.code)
    if not include_disabled:
        q = q.where(Tenant.is_active.is_(True))
    return list(session.execute(q).scalars().all())


def get_tenant(session: Session, tenant_id: UUID) -> Tenant:
    row = session.get(Tenant, tenant_id)
    if row is None:
        raise NotFoundError("Tenant not found")
    return row


def create_tenant(
    session: Session, *,
    code: str, name: str, settings: dict | None = None,
    demo_catalogs: list[str] | None = None,
) -> Tenant:
    """Create a tenant + bootstrap the standard per-tenant seed
    (UoMs, voucher types, fabric defect catalog, IAM system roles).
    The caller MUST follow up with ``bootstrap_admin`` to create the
    first admin user, or the tenant has no operator."""
    if not _TENANT_CODE_RE.match(code):
        raise ValueError(
            "code must be uppercase alphanumeric (with - or _), "
            "2-32 chars, starting with a letter"
        )
    existing = session.execute(
        select(Tenant).where(Tenant.code == code)
    ).scalar_one_or_none()
    if existing is not None:
        raise DuplicateError(f"tenant code {code!r} already in use")

    # Phase MMI-BIZTYPE — normalize the requested business types
    # (dropped unknowns / de-duped) before they're persisted on
    # ``settings`` so the rest of the system can trust the value.
    from app.modules.master.biztype import normalize_business_types

    settings = dict(settings or {})
    biz = normalize_business_types(settings.get("business_types"))
    if biz:
        settings["business_types"] = biz
    else:
        settings.pop("business_types", None)

    tenant = Tenant(code=code, name=name, is_active=True, settings=settings)
    session.add(tenant)
    session.flush()

    # Move to the new tenant's RLS scope so the seed inserts land
    # under the correct row-level policy.
    session.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"),
        {"t": str(tenant.id)},
    )

    # Lazy-import bootstrap so importing platform_service doesn't drag
    # the bootstrap-only deps (Argon2 hash params etc.) into request
    # latency paths.
    from scripts.bootstrap import (
        seed_textile_uoms,
        seed_tally_lite_voucher_types,
        seed_fabric_defect_catalog,
    )

    seed_textile_uoms(session, tenant_id=tenant.id)
    seed_tally_lite_voucher_types(session, tenant_id=tenant.id)
    seed_fabric_defect_catalog(session, tenant_id=tenant.id)
    _seed_iam_roles(session, tenant_id=tenant.id)

    # Phase MMI-BIZTYPE — seed item categories for the chosen
    # business types (+ always the cross-vertical ``common`` set).
    from app.modules.master.biztype import seed_item_categories

    seed_item_categories(
        session, tenant_id=tenant.id, business_types=biz,
    )
    session.flush()

    # Phase MMI-BIZTYPE — opt-in demo catalogues. Each catalogue's
    # seeder opens its own session (it needs the just-committed
    # framework rows to be visible), so we have to commit our work
    # first. Re-runs are idempotent, so a half-applied catalogue
    # left by a crash can be re-applied later via
    # ``POST /platform/tenants/{id}/seed-demo-catalog``.
    if demo_catalogs:
        session.commit()
        from app.modules.master.demo_catalogs import seed_many

        seed_many(demo_catalogs, tenant_code=tenant.code)
    return tenant


def update_tenant(
    session: Session, *, tenant_id: UUID, payload: dict,
) -> Tenant:
    tenant = get_tenant(session, tenant_id)
    for k in ("name", "is_active"):
        if k in payload:
            setattr(tenant, k, payload[k])
    # ``code`` is immutable after create — too many FKs reference it
    # via tenant_id but we treat the human label as the renameable
    # surface for now.

    # Phase MMI-BIZTYPE — re-set business types. ``None`` = leave
    # alone; ``[]`` = clear (open mode). Changing them additively
    # seeds any newly-enabled vertical's categories; we never delete
    # categories already in use, so de-selecting a type just stops
    # *new* seeding (existing rows stay — safest for live data).
    if payload.get("business_types") is not None:
        from app.modules.master.biztype import (
            normalize_business_types,
            seed_item_categories,
        )

        biz = normalize_business_types(payload["business_types"])
        settings = dict(tenant.settings or {})
        if biz:
            settings["business_types"] = biz
        else:
            settings.pop("business_types", None)
        tenant.settings = settings
        # SQLAlchemy needs the JSON column reassigned to track the
        # mutation (plain dict mutation isn't auto-detected).
        from sqlalchemy.orm.attributes import flag_modified

        flag_modified(tenant, "settings")
        if biz:
            session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"),
                {"t": str(tenant.id)},
            )
            seed_item_categories(
                session, tenant_id=tenant.id, business_types=biz,
            )
    session.flush()
    return tenant


def disable_tenant(session: Session, *, tenant_id: UUID) -> Tenant:
    tenant = get_tenant(session, tenant_id)
    tenant.is_active = False
    session.flush()
    return tenant


def bootstrap_admin(
    session: Session, *,
    tenant_id: UUID, email: str, full_name: str, password: str,
) -> User:
    """Create the first admin user for a tenant + attach
    ``TENANT_ADMIN``. Idempotent: if a user with this email already
    exists in the tenant, returns the existing row + ensures the
    role link is present."""
    tenant = get_tenant(session, tenant_id)
    if len(password) < 12:
        raise ValueError("password must be at least 12 characters")

    session.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"),
        {"t": str(tenant.id)},
    )

    existing = session.execute(
        select(User).where(
            User.tenant_id == tenant.id,
            User.email == email.lower().strip(),
        )
    ).scalar_one_or_none()
    if existing is not None:
        user = existing
    else:
        user = User(
            tenant_id=tenant.id,
            email=email.lower().strip(),
            full_name=full_name,
            password_hash=hash_password(password),
            is_active=True,
            is_superuser=True,
        )
        session.add(user)
        session.flush()

    # Attach TENANT_ADMIN role (idempotent).
    tenant_admin = session.execute(
        select(Role).where(
            Role.tenant_id == tenant.id, Role.code == "TENANT_ADMIN",
        )
    ).scalar_one_or_none()
    if tenant_admin is None:
        # First-time bootstrap into an existing tenant that pre-dates
        # IAM-1 — seed the system roles too.
        _seed_iam_roles(session, tenant_id=tenant.id)
        tenant_admin = session.execute(
            select(Role).where(
                Role.tenant_id == tenant.id, Role.code == "TENANT_ADMIN",
            )
        ).scalar_one_or_none()
    if tenant_admin is not None:
        existing_link = session.execute(
            select(UserRole).where(
                UserRole.user_id == user.id,
                UserRole.role_id == tenant_admin.id,
            )
        ).scalar_one_or_none()
        if existing_link is None:
            session.add(UserRole(
                tenant_id=tenant.id,
                user_id=user.id, role_id=tenant_admin.id,
            ))
            session.flush()
    return user


# ---------------------------------------------------------------------------
# Licensing
# ---------------------------------------------------------------------------


def read_licensing(
    session: Session, *, tenant_id: UUID,
) -> dict:
    """Return the tenant's licensing block. Always returns a dict with
    ``licensed_modules`` populated — synthesises from the legacy flat
    list when the tenant hasn't been migrated yet."""
    tenant = get_tenant(session, tenant_id)
    settings = tenant.settings or {}
    modules = settings.get("licensed_modules") if isinstance(settings, dict) else None
    if isinstance(modules, dict) and modules:
        return {"licensed_modules": modules}
    # Synthesise from the legacy flat list.
    legacy = settings.get("licensed_suites") if isinstance(settings, dict) else None
    if legacy:
        return {
            "licensed_modules": {
                sku: {"enabled": True, "expires_on": None}
                for sku in legacy
            },
        }
    return {"licensed_modules": {}}


def update_licensing(
    session: Session, *, tenant_id: UUID, modules: dict,
) -> dict:
    """Replace the tenant's ``licensed_modules`` block. Drops the
    legacy ``licensed_suites`` list once the new shape is committed so
    the gate has a single source of truth.

    Validates:
      - every SKU is in the supported set (V2D-PPQ etc.)
      - each value is ``{enabled: bool, expires_on: ISO date or null}``
      - expired-on dates parse correctly
    """
    cleaned: dict[str, dict] = {}
    for sku, cfg in (modules or {}).items():
        if sku not in _VALID_SKUS:
            raise ValueError(
                f"unknown V2D SKU {sku!r}; valid: {sorted(_VALID_SKUS)}"
            )
        if not isinstance(cfg, dict):
            raise ValueError(f"module config for {sku} must be an object")
        enabled = bool(cfg.get("enabled"))
        expires_on = cfg.get("expires_on")
        if expires_on is not None:
            # Accept ``date`` instances + ISO strings; normalise to ISO
            # before persisting so the JSON column round-trips cleanly.
            if isinstance(expires_on, date):
                expires_on = expires_on.isoformat()
            else:
                try:
                    date.fromisoformat(str(expires_on))
                    expires_on = str(expires_on)
                except ValueError as e:
                    raise ValueError(
                        f"module {sku} expires_on {expires_on!r} not ISO date"
                    ) from e
        cleaned[sku] = {"enabled": enabled, "expires_on": expires_on}

    tenant = get_tenant(session, tenant_id)
    current = dict(tenant.settings or {})
    current["licensed_modules"] = cleaned
    # Drop the legacy key now that the structured one carries the
    # truth — license_gate's adapter already prefers the new shape.
    current.pop("licensed_suites", None)
    tenant.settings = current
    session.flush()

    # Bust the in-process license cache so the next request sees the
    # change immediately rather than at the 60s TTL.
    try:
        from app.middleware.license_gate import _invalidate_cache
        _invalidate_cache(tenant.id)
    except Exception:  # pragma: no cover — defensive
        pass
    return {"licensed_modules": cleaned}


# ---------------------------------------------------------------------------
# Platform audit
# ---------------------------------------------------------------------------


def list_platform_audit(
    session: Session, *,
    tenant_id: UUID | None = None,
    action: str | None = None,
    decision_type: str | None = None,
    limit: int = 200,
) -> list[M.AuthzAudit]:
    """Cross-tenant audit listing. Filters in service rather than SQL
    on the RLS-disabled connection so callers see every decision row
    regardless of which tenant they belong to.

    Pre-condition: the caller already holds the
    ``platform.super-admin`` policy. The RLS policy on
    ``iam.authz_audit`` lets the platform principal through via the
    ``tenant_id IS NULL OR tenant_id::text = ...`` predicate when the
    app.tenant_id GUC matches; this function temporarily clears the
    GUC so a true cross-tenant scan works.
    """
    session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
    q = select(M.AuthzAudit)
    if tenant_id is not None:
        q = q.where(M.AuthzAudit.tenant_id == tenant_id)
    if action is not None:
        q = q.where(M.AuthzAudit.action == action)
    if decision_type is not None:
        q = q.where(M.AuthzAudit.decision_type == decision_type)
    q = q.order_by(M.AuthzAudit.created_at.desc()).limit(min(limit, 2000))
    return list(session.execute(q).scalars().all())


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _seed_iam_roles(session: Session, *, tenant_id: UUID) -> None:
    """Mirror the migration's per-tenant IAM seed for new tenants
    provisioned at runtime."""
    SYSTEM_ROLES = [
        ("PLATFORM_SUPER_ADMIN",  "Platform Super Admin",
         ["platform.super-admin"], None),
        ("TENANT_ADMIN",          "Tenant Admin",
         ["tenant.admin"], "boundary.tenant-admin.standard"),
        ("TENANT_SECURITY_ADMIN", "Tenant Security Admin",
         ["tenant.security-admin"], "boundary.tenant-admin.standard"),
        ("TENANT_AUDITOR",        "Tenant Auditor",
         ["tenant.auditor"], None),
        ("TENANT_USER",           "Tenant User",
         ["tenant.user"], None),
    ]
    for code, role_name, policy_names, boundary_name in SYSTEM_ROLES:
        boundary_id = None
        if boundary_name:
            boundary_id = session.execute(
                text("SELECT id FROM iam.policy "
                     "WHERE tenant_id IS NULL AND name = :name"),
                {"name": boundary_name},
            ).scalar_one_or_none()
        role_id = session.execute(
            text(
                """
                INSERT INTO core.role
                    (id, tenant_id, code, name, permissions,
                     is_system, boundary_policy_id,
                     created_at, updated_at)
                VALUES
                    (gen_random_uuid(), :tid, :code, :name,
                     '[]'::jsonb, TRUE, :boundary,
                     NOW(), NOW())
                ON CONFLICT (tenant_id, code) DO UPDATE
                    SET is_system = TRUE,
                        boundary_policy_id = EXCLUDED.boundary_policy_id
                RETURNING id
                """
            ),
            {"tid": str(tenant_id), "code": code, "name": role_name,
             "boundary": str(boundary_id) if boundary_id else None},
        ).scalar_one()
        for pname in policy_names:
            pol_id = session.execute(
                text("SELECT id FROM iam.policy "
                     "WHERE tenant_id IS NULL AND name = :name"),
                {"name": pname},
            ).scalar_one_or_none()
            if pol_id is None:
                continue
            session.execute(
                text(
                    """
                    INSERT INTO iam.role_policy
                        (id, tenant_id, role_id, policy_id)
                    VALUES (gen_random_uuid(), :tid, :rid, :pid)
                    ON CONFLICT (role_id, policy_id) DO NOTHING
                    """
                ),
                {"tid": str(tenant_id), "rid": str(role_id),
                 "pid": str(pol_id)},
            )
