"""Platform admin endpoints — cross-tenant operations.

Distinct from ``admin_router`` (tenant-scoped). Every route here:

  · authenticates the caller via the standard JWT flow
  · authorises against the ``platform:*`` action vocabulary using
    the IAM-1 evaluator
  · runs on a session WITHOUT tenant RLS pinned (the platform actor
    needs cross-tenant visibility)

Resource ARN convention: ``v2d:platform:global:platform:tenant/{id}``
or ``.../licensing/*`` etc. The literal ``platform`` in the tenant
segment marks the request as platform-scoped; the IAM evaluator's
guardrails ensure only the ``platform.super-admin`` policy matches.
"""

from __future__ import annotations

from typing import Iterator
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Header
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.deps import Principal, _decode_principal
from app.modules.base.service import DuplicateError, NotFoundError
from app.modules.core_.models import Tenant, User
from app.modules.iam import arn as arnmod
from app.modules.iam import evaluator as eval_mod
from app.modules.iam import models as M
from app.modules.iam import platform_service as plat
from app.modules.iam.schemas import (
    PolicyOut as _PolicyOut,  # noqa: F401 — re-exported via shared schemas
)


# Local schemas (kept close to the router to avoid bloating
# ``schemas.py`` with platform-only DTOs).
from datetime import date, datetime
from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID as _UUID


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class TenantOut(_Base):
    id: _UUID
    code: str
    name: str
    is_active: bool
    settings: dict
    created_at: datetime
    updated_at: datetime


class TenantCreateIn(_Base):
    code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Z][A-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=200)
    settings: dict = Field(default_factory=dict)
    # Phase MMI-BIZTYPE — subset of {"textile","fishnet","kitchen"}.
    # Folded into ``settings["business_types"]`` (normalized server-
    # side) and drives the per-vertical item-category seed.
    business_types: list[str] = Field(default_factory=list)
    # Phase MMI-BIZTYPE — opt-in opinionated sample data (e.g.
    # ``["south_indian"]`` pre-loads 37 ingredients + 10 dishes + 6
    # BoMs). Off by default; only fires when the operator explicitly
    # asks via the create modal or the API body.
    demo_catalogs: list[str] = Field(default_factory=list)


class TenantPatchIn(_Base):
    name: str | None = None
    is_active: bool | None = None
    # Phase MMI-BIZTYPE — re-set the tenant's business types. None =
    # leave unchanged; [] = clear (back to open mode).
    business_types: list[str] | None = None


class BootstrapAdminIn(_Base):
    email: str = Field(min_length=3, max_length=320)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=12, max_length=128)


class BootstrapAdminOut(_Base):
    user_id: _UUID
    email: str
    created: bool


class ModuleLicenseEntry(_Base):
    enabled: bool
    expires_on: date | None = None


class LicensingOut(_Base):
    licensed_modules: dict[str, ModuleLicenseEntry]


class LicensingUpdateIn(_Base):
    licensed_modules: dict[str, ModuleLicenseEntry]


class PlatformAuditOut(_Base):
    id: _UUID
    evaluation_trace_id: str
    tenant_id: _UUID | None
    principal_id: _UUID | None
    principal_type: str
    action: str
    resource: str
    allowed: bool
    decision_type: str
    matched_policy_ids: list
    matched_statement_sids: list
    failed_conditions: list
    boundary_id: _UUID | None
    context_json: dict
    latency_ms: int | None
    created_at: datetime


# ---------------------------------------------------------------------------
# Cross-tenant session dep + platform-action guard
# ---------------------------------------------------------------------------


def get_platform_session(
    authorization: str | None = Header(default=None),
) -> Iterator[tuple[Session, Principal]]:
    """Authenticate the caller + yield a Session WITHOUT a tenant RLS
    binding. The caller's authority to operate cross-tenant is checked
    via the IAM evaluator on each endpoint."""
    principal = _decode_principal(authorization)
    with SessionLocal() as session:
        try:
            # Explicitly clear app.tenant_id so any leftover GUC from
            # a previous request can't leak through. We do *not* want
            # RLS-scoped reads here.
            session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
            yield session, principal
        except Exception:
            session.rollback()
            raise


def require_platform_action(action: str, resource_fn):
    """Variant of ``require_action`` that uses the platform session
    rather than the tenant-scoped one."""

    def _dep(
        request: Request,
        scope=Depends(get_platform_session),
    ):
        db, principal = scope
        # Set the GUC to the caller's tenant for the evaluator's role
        # lookup (RLS on iam.role_policy needs it), then clear after.
        db.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(principal.tenant_id) if principal.tenant_id else ""},
        )
        resource = resource_fn(request, principal)
        decision = eval_mod.authorize(
            db,
            principal=eval_mod.PrincipalRef(
                user_id=principal.user_id,
                tenant_id=principal.tenant_id,
            ),
            action=action,
            resource=resource,
            context={"channel": "platform"},
            write_audit=True,
        )
        # Clear scope post-check so the downstream handler runs
        # cross-tenant.
        db.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        if not decision.allowed:
            raise HTTPException(
                status_code=403,
                detail={
                    "error_code": "iam.forbidden",
                    "message": decision.reason,
                    "action": action,
                    "resource": resource,
                    "decision": decision.decision_type,
                    "trace": decision.evaluation_trace_id,
                },
            )
        return decision

    return Depends(_dep)


def _tenant_arn(req, principal):
    tid = req.path_params.get("tenant_id", "*")
    return arnmod.build(
        service="platform", tenant_id="platform",
        resource_type="tenant", resource_id=tid, region="global",
    )


def _licensing_arn(req, principal):
    tid = req.path_params.get("tenant_id", "*")
    return arnmod.build(
        service="platform", tenant_id="platform",
        resource_type="licensing", resource_id=tid, region="global",
    )


def _platform_audit_arn(req, principal):
    return arnmod.build(
        service="platform", tenant_id="platform",
        resource_type="audit", resource_id="*", region="global",
    )


router = APIRouter(prefix="/api/v1/platform")


# ---------------------------------------------------------------------------
# Tenants
# ---------------------------------------------------------------------------


@router.get(
    "/tenants", response_model=list[TenantOut], tags=["platform.tenants"],
    dependencies=[require_platform_action("platform:tenant.list", _tenant_arn)],
)
def list_tenants(
    include_disabled: bool = Query(default=True),
    scope=Depends(get_platform_session),
):
    db, _principal = scope
    return plat.list_tenants(db, include_disabled=include_disabled)


@router.post(
    "/tenants", response_model=TenantOut, status_code=201,
    tags=["platform.tenants"],
    dependencies=[require_platform_action("platform:tenant.create", _tenant_arn)],
)
def create_tenant(body: TenantCreateIn, scope=Depends(get_platform_session)):
    db, _principal = scope
    try:
        # Fold the explicit business_types field into settings so
        # create_tenant has a single normalization path.
        settings = dict(body.settings or {})
        if body.business_types:
            settings["business_types"] = body.business_types
        # Validate catalogue names early so a typo lands as 400 here
        # instead of a partial-seed inside create_tenant.
        from app.modules.master.demo_catalogs import is_known
        bad = [c for c in body.demo_catalogs if not is_known(c)]
        if bad:
            raise HTTPException(
                status_code=400,
                detail=f"unknown demo_catalogs: {bad}",
            )
        tenant = plat.create_tenant(
            db, code=body.code, name=body.name, settings=settings,
            demo_catalogs=body.demo_catalogs,
        )
        db.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except DuplicateError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return tenant


@router.get(
    "/tenants/{tenant_id}", response_model=TenantOut, tags=["platform.tenants"],
    dependencies=[require_platform_action("platform:tenant.read", _tenant_arn)],
)
def get_tenant(tenant_id: UUID, scope=Depends(get_platform_session)):
    db, _principal = scope
    try:
        return plat.get_tenant(db, tenant_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.patch(
    "/tenants/{tenant_id}", response_model=TenantOut, tags=["platform.tenants"],
    dependencies=[require_platform_action("platform:tenant.update", _tenant_arn)],
)
def update_tenant(
    tenant_id: UUID, body: TenantPatchIn,
    scope=Depends(get_platform_session),
):
    db, _principal = scope
    try:
        tenant = plat.update_tenant(
            db, tenant_id=tenant_id,
            payload=body.model_dump(exclude_unset=True),
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return tenant


@router.post(
    "/tenants/{tenant_id}/disable", response_model=TenantOut,
    tags=["platform.tenants"],
    dependencies=[require_platform_action("platform:tenant.disable", _tenant_arn)],
)
def disable_tenant(tenant_id: UUID, scope=Depends(get_platform_session)):
    db, _principal = scope
    try:
        tenant = plat.disable_tenant(db, tenant_id=tenant_id)
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return tenant


# ---------------------------------------------------------------------------
# Phase MMI-BIZTYPE — opt-in demo catalogues.
# ---------------------------------------------------------------------------


class SeedDemoCatalogIn(_Base):
    """Body for ``POST /platform/tenants/{id}/seed-demo-catalog``.
    One catalogue per call; the seeder is idempotent so re-runs are
    safe and re-applying after the catalogue has been revised is the
    upgrade path."""

    catalog: str = Field(min_length=1, max_length=64)


class SeedDemoCatalogOut(_Base):
    tenant_id: UUID
    catalog: str
    result: dict


@router.get(
    "/demo-catalogs",
    tags=["platform.tenants"],
    dependencies=[require_platform_action(
        "platform:tenant.read", _tenant_arn,
    )],
)
def list_demo_catalogs():
    """List opinionated sample catalogues available for seeding.
    Each entry carries a human label + the business type it's most
    aligned with so the web picker can default the visibility."""
    from app.modules.master.demo_catalogs import list_catalogs

    return {"catalogs": list_catalogs()}


@router.post(
    "/tenants/{tenant_id}/seed-demo-catalog",
    response_model=SeedDemoCatalogOut,
    tags=["platform.tenants"],
    dependencies=[require_platform_action(
        "platform:tenant.create", _tenant_arn,
    )],
)
def seed_demo_catalog(
    tenant_id: UUID, body: SeedDemoCatalogIn,
    scope=Depends(get_platform_session),
):
    """Apply a demo catalogue against an existing tenant. Idempotent
    — re-running on a tenant that's already been seeded reports
    ``boms_created_this_run: 0`` etc. and is safe."""
    db, _principal = scope
    tenant = plat.get_tenant(db, tenant_id)  # raises NotFoundError → 404 via existing handler

    from app.modules.master.demo_catalogs import (
        DemoCatalogError, is_known, seed as seed_catalog,
    )

    if not is_known(body.catalog):
        raise HTTPException(
            status_code=400,
            detail=f"unknown catalog {body.catalog!r}",
        )
    try:
        # Seeder opens its own session; tenant.code is the contract.
        result = seed_catalog(body.catalog, tenant_code=tenant.code)
    except DemoCatalogError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return SeedDemoCatalogOut(
        tenant_id=tenant.id, catalog=body.catalog, result=result,
    )


class TenantUserOut(_Base):
    """One user inside a tenant + the codes of the IAM roles they
    hold. Used by the platform Tenants screen to show who has
    admin in each tenant; ``roles`` lets the UI badge a row as
    'TENANT_ADMIN' or 'PLATFORM_SUPER_ADMIN'."""

    id: UUID
    email: str
    full_name: str
    is_active: bool
    roles: list[str]
    created_at: datetime


@router.get(
    "/tenants/{tenant_id}/users",
    response_model=list[TenantUserOut],
    tags=["platform.tenants"],
    dependencies=[require_platform_action(
        "platform:tenant.read", _tenant_arn,
    )],
)
def list_tenant_users(
    tenant_id: UUID, scope=Depends(get_platform_session),
):
    """List every user in a specific tenant + the role codes they
    hold. The platform Tenants screen uses this to render a
    "Users / admins" section per tenant (otherwise platform
    super-admins have no cross-tenant way to see who's in there)."""
    db, _principal = scope
    plat.get_tenant(db, tenant_id)  # 404 if missing

    from app.modules.core_.models import Role, User, UserRole

    # RLS on core.user requires app.tenant_id to match the row's
    # tenant_id; the platform session clears the GUC by default
    # (so the tenant list works cross-tenant), so we have to set
    # it to the target before reading users + roles, then clear.
    db.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"),
        {"t": str(tenant_id)},
    )
    try:
        rows = db.execute(
            select(
                User.id, User.email, User.full_name, User.is_active,
                User.created_at, Role.code,
            )
            .select_from(User)
            .outerjoin(UserRole, UserRole.user_id == User.id)
            .outerjoin(Role, Role.id == UserRole.role_id)
            .where(User.tenant_id == tenant_id)
            .order_by(User.email)
        ).all()
    finally:
        db.execute(text("SELECT set_config('app.tenant_id', '', true)"))

    grouped: dict[UUID, dict] = {}
    for uid, email, full_name, is_active, created_at, role_code in rows:
        rec = grouped.setdefault(uid, {
            "id": uid, "email": email, "full_name": full_name,
            "is_active": is_active, "created_at": created_at,
            "roles": [],
        })
        if role_code:
            rec["roles"].append(role_code)
    return list(grouped.values())


@router.post(
    "/tenants/{tenant_id}/bootstrap-admin",
    response_model=BootstrapAdminOut, status_code=201,
    tags=["platform.tenants"],
    dependencies=[require_platform_action(
        "platform:tenant.bootstrap-admin", _tenant_arn,
    )],
)
def bootstrap_admin(
    tenant_id: UUID, body: BootstrapAdminIn,
    scope=Depends(get_platform_session),
):
    db, _principal = scope
    try:
        # Look up existing user inside the tenant's RLS scope so the
        # check survives the commit boundary cleanly.
        db.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_id)},
        )
        existed_before = db.execute(
            select(User).where(
                User.tenant_id == tenant_id,
                User.email == body.email.lower().strip(),
            )
        ).scalar_one_or_none()
        existed_before_flag = existed_before is not None
        user = plat.bootstrap_admin(
            db, tenant_id=tenant_id,
            email=body.email, full_name=body.full_name,
            password=body.password,
        )
        # Capture the values we need for the response BEFORE commit —
        # after commit the session expires attribute access and a
        # subsequent refresh runs under whatever RLS context is set
        # at that moment, which can return ObjectDeletedError.
        out = BootstrapAdminOut(
            user_id=user.id, email=user.email,
            created=(not existed_before_flag),
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return out


# ---------------------------------------------------------------------------
# Licensing
# ---------------------------------------------------------------------------


@router.get(
    "/tenants/{tenant_id}/licensing", response_model=LicensingOut,
    tags=["platform.licensing"],
    dependencies=[require_platform_action(
        "platform:licensing.read", _licensing_arn,
    )],
)
def read_licensing(tenant_id: UUID, scope=Depends(get_platform_session)):
    db, _principal = scope
    try:
        return plat.read_licensing(db, tenant_id=tenant_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.patch(
    "/tenants/{tenant_id}/licensing", response_model=LicensingOut,
    tags=["platform.licensing"],
    dependencies=[require_platform_action(
        "platform:licensing.update", _licensing_arn,
    )],
)
def update_licensing(
    tenant_id: UUID, body: LicensingUpdateIn,
    scope=Depends(get_platform_session),
):
    db, _principal = scope
    try:
        out = plat.update_licensing(
            db, tenant_id=tenant_id,
            modules={
                sku: cfg.model_dump() for sku, cfg in body.licensed_modules.items()
            },
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return out


# ---------------------------------------------------------------------------
# Platform-wide audit
# ---------------------------------------------------------------------------


@router.get(
    "/audit/decisions", response_model=list[PlatformAuditOut],
    tags=["platform.audit"],
    dependencies=[require_platform_action(
        "platform:audit.read", _platform_audit_arn,
    )],
)
def list_audit(
    tenant_id: UUID | None = Query(default=None),
    action: str | None = Query(default=None),
    decision_type: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=2000),
    scope=Depends(get_platform_session),
):
    db, _principal = scope
    return plat.list_platform_audit(
        db, tenant_id=tenant_id, action=action,
        decision_type=decision_type, limit=limit,
    )
