"""Idempotently seed a bootstrap tenant + admin user.

Usage:
    python -m scripts.bootstrap            # against the configured DB
    V2DTEX_USE_TEST_DB=1 python -m scripts.bootstrap   # against test DB
"""

from __future__ import annotations

import argparse
import os
import sys
from uuid import UUID

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from decimal import Decimal

from app.config import get_settings
from app.core.security import hash_password
from app.modules.base.models import Uom, UomConversion
from app.modules.core_.models import Role, Tenant, User, UserRole


def _engine():
    s = get_settings()
    url = s.database_url_test if os.environ.get("V2DTEX_USE_TEST_DB") == "1" else s.database_url
    return create_engine(url, future=True)


def bootstrap(
    *,
    code: str,
    name: str,
    admin_email: str,
    admin_password: str,
    business_types: list[str] | None = None,
    demo_catalogs: list[str] | None = None,
) -> dict:
    """Idempotently create a tenant + admin + per-tenant seed.

    Phase MMI-BIZTYPE: ``business_types`` is a subset of
    ``{"textile","fishnet","kitchen"}``. It is stored on
    ``tenant.settings["business_types"]`` and drives which
    ``inventory.item_category`` rows the tenant is seeded with
    (always plus the cross-vertical ``common`` bucket). Omitting
    it leaves the tenant in *open mode* (no vertical categories
    pre-seeded; every domain visible in lists).

    ``demo_catalogs`` (e.g. ``["south_indian"]``) are *opinionated*
    sample packs — items + BoMs + recipes for a specific cuisine /
    vertical — applied **after** the framework seed. Off by
    default; pass only when the operator explicitly opted in
    (CLI ``--demo-catalog south_indian`` or platform-create body).
    Each catalogue's seeder is idempotent."""
    from app.modules.master.biztype import (
        normalize_business_types,
        seed_item_categories,
    )

    business_types = normalize_business_types(business_types)
    demo_catalogs = list(demo_catalogs or [])
    engine = _engine()
    with Session(engine, expire_on_commit=False) as session:
        existing = session.execute(select(Tenant).where(Tenant.code == code)).scalar_one_or_none()
        if existing:
            tenant_id = existing.id
            session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            user = session.execute(
                select(User).where(User.tenant_id == tenant_id, User.email == admin_email)
            ).scalar_one_or_none()
            if user is None:
                user = User(
                    tenant_id=tenant_id,
                    email=admin_email,
                    full_name="Admin",
                    password_hash=hash_password(admin_password),
                    is_active=True,
                    is_superuser=True,
                )
                session.add(user)
                session.flush()
            # Idempotent re-run: backfill business_types + categories
            # if they were requested but the tenant predates them.
            if business_types:
                settings = dict(existing.settings or {})
                if not settings.get("business_types"):
                    settings["business_types"] = business_types
                    existing.settings = settings
                seed_item_categories(
                    session, tenant_id=tenant_id, business_types=business_types,
                )
            session.commit()
            # Demo catalogues run in their own session — they need the
            # framework rows (categories, UoMs) already committed.
            _apply_demo_catalogs(code, demo_catalogs)
            return {"tenant_id": str(tenant_id), "user_id": str(user.id), "created": False}

        tenant = Tenant(
            code=code, name=name, is_active=True,
            settings={"business_types": business_types} if business_types else {},
        )
        session.add(tenant)
        session.flush()
        tenant_id: UUID = tenant.id

        session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})

        admin_role = Role(
            tenant_id=tenant_id,
            code="ADMIN",
            name="Administrator",
            permissions=["*"],
        )
        session.add(admin_role)
        session.flush()

        user = User(
            tenant_id=tenant_id,
            email=admin_email,
            full_name="Admin",
            password_hash=hash_password(admin_password),
            is_active=True,
            is_superuser=True,
        )
        session.add(user)
        session.flush()

        session.add(UserRole(tenant_id=tenant_id, user_id=user.id, role_id=admin_role.id))

        seed_textile_uoms(session, tenant_id=tenant_id)
        seed_tally_lite_voucher_types(session, tenant_id=tenant_id)
        seed_fabric_defect_catalog(session, tenant_id=tenant_id)
        seed_iam_system_roles(
            session, tenant_id=tenant_id, admin_user_id=user.id,
        )
        # Phase MMI-BIZTYPE — seed the item categories for the chosen
        # business types (+ always the cross-vertical ``common`` set).
        seed_item_categories(
            session, tenant_id=tenant_id, business_types=business_types,
        )

        session.commit()
        # Phase MMI-BIZTYPE — opt-in demo catalogues (south_indian
        # etc.) run after the main commit so the framework rows are
        # visible to the catalogue seeder.
        _apply_demo_catalogs(code, demo_catalogs)
        return {"tenant_id": str(tenant_id), "user_id": str(user.id), "created": True}


def _apply_demo_catalogs(tenant_code: str, names: list[str] | None) -> None:
    """Run each requested demo catalogue against the fresh tenant.
    Lazy-imports the registry so we don't drag scripts.* into module
    load if no catalogue is requested. Idempotent re-runs are fine
    — each catalogue seeder checks per-row before insert."""
    if not names:
        return
    from app.modules.master.demo_catalogs import seed_many

    seed_many(names, tenant_code=tenant_code)


def seed_textile_uoms(session: Session, *, tenant_id: UUID) -> None:
    """Seed the standard textile UoMs and a baseline set of conversions.

    Conversions are intentionally generic: kg<->m and rolls<->m must be
    refined per-variant later (GSM-aware) via UomConversion rows that carry
    a non-NULL ``product_variant_id``.
    """
    defs = [
        ("KG", "Kilogram", "MASS", True),
        ("G", "Gram", "MASS", False),
        ("LB", "Pound", "MASS", False),
        ("M", "Meter", "LENGTH", True),
        ("YD", "Yard", "LENGTH", False),
        ("CM", "Centimeter", "LENGTH", False),
        ("PCS", "Pieces", "COUNT", True),
        ("ROLL", "Roll", "COUNT", False),
        ("CONE", "Cone", "COUNT", False),
        ("PALLET", "Pallet", "COUNT", False),
        ("CARTON", "Carton", "COUNT", False),
        ("HR", "Hour", "TIME", True),
        ("MIN", "Minute", "TIME", False),
    ]
    by_code: dict[str, Uom] = {}
    for code, name, dim, is_base in defs:
        u = Uom(tenant_id=tenant_id, code=code, name=name, dimension=dim, is_base=is_base)
        session.add(u)
        session.flush()
        by_code[code] = u

    conversions = [
        ("KG", "G", Decimal("1000")),
        ("KG", "LB", Decimal("2.2046226")),
        ("M", "CM", Decimal("100")),
        ("M", "YD", Decimal("1.0936133")),
        ("HR", "MIN", Decimal("60")),
    ]
    for f, t, factor in conversions:
        session.add(
            UomConversion(
                tenant_id=tenant_id,
                from_uom_id=by_code[f].id,
                to_uom_id=by_code[t].id,
                factor=factor,
            )
        )


SYSTEM_VOUCHER_TYPES = [
    # (code, name, nature, numbering_prefix)
    ("SALES",          "Sales",          "BOTH",       "S/{FY}/{seq:04d}"),
    ("PURCHASE",       "Purchase",       "BOTH",       "P/{FY}/{seq:04d}"),
    ("RECEIPT",        "Receipt",        "ACCOUNTING", "R/{FY}/{seq:04d}"),
    ("PAYMENT",        "Payment",        "ACCOUNTING", "PMT/{FY}/{seq:04d}"),
    ("CONTRA",         "Contra",         "ACCOUNTING", "C/{FY}/{seq:04d}"),
    ("JOURNAL",        "Journal",        "ACCOUNTING", "J/{FY}/{seq:04d}"),
    ("DEBIT_NOTE",     "Debit Note",     "BOTH",       "DN/{FY}/{seq:04d}"),
    ("CREDIT_NOTE",    "Credit Note",    "BOTH",       "CN/{FY}/{seq:04d}"),
    ("STOCK_JOURNAL",  "Stock Journal",  "INVENTORY",  "SJ/{FY}/{seq:04d}"),
    ("PHYSICAL_STOCK", "Physical Stock", "INVENTORY",  "PS/{FY}/{seq:04d}"),
    ("MATERIAL_IN",    "Material In",    "INVENTORY",  "MI/{FY}/{seq:04d}"),
    ("MATERIAL_OUT",   "Material Out",   "INVENTORY",  "MO/{FY}/{seq:04d}"),
]


def seed_tally_lite_voucher_types(session: Session, *, tenant_id: UUID) -> None:
    """Seed the 12 Tally-Prime-style system voucher types for a new tenant.

    The alembic migration backfills this for tenants that exist at upgrade
    time; new tenants created via :func:`bootstrap` get the same set here.
    ``ON CONFLICT DO NOTHING`` keeps the call idempotent.
    """
    for (code, name, nature, prefix) in SYSTEM_VOUCHER_TYPES:
        session.execute(
            text(
                """
                INSERT INTO finance.voucher_type
                    (id, tenant_id, code, name, nature,
                     numbering_prefix, is_system, is_active,
                     created_at, updated_at)
                VALUES
                    (gen_random_uuid(), :tid, :code, :name, :nature,
                     :prefix, TRUE, TRUE, NOW(), NOW())
                ON CONFLICT (tenant_id, code) DO NOTHING
                """
            ),
            {"tid": str(tenant_id), "code": code, "name": name,
             "nature": nature, "prefix": prefix},
        )


FABRIC_DEFECT_CATALOG = [
    # (code, name, default_severity, points_override)
    ("SLUB",         "Slub",                  "MINOR",    None),
    ("BROKEN_END",   "Broken end (warp)",     "MAJOR",    None),
    ("BROKEN_PICK",  "Broken pick (weft)",    "MAJOR",    None),
    ("OIL_STAIN",    "Oil stain",             "MAJOR",    None),
    ("KNOT",         "Knot",                  "MINOR",    None),
    ("HOLE",         "Hole",                  "CRITICAL", 4),
    ("MISSING_PICK", "Missing pick",          "MAJOR",    None),
    ("SHADE_BAR",    "Shade bar",             "MAJOR",    None),
    ("BIRDSEYE",     "Birdseye / pinhole",    "MINOR",    None),
    ("SLOUGH_OFF",   "Slough-off",            "MAJOR",    None),
]


def seed_fabric_defect_catalog(session: Session, *, tenant_id: UUID) -> None:
    """Seed the 4-Point Annex A fabric defect catalog for a new tenant.

    The alembic migration backfills this for tenants that exist at
    upgrade time; new tenants created via :func:`bootstrap` get the
    same baseline here. ``ON CONFLICT DO NOTHING`` keeps the call
    idempotent if a tenant rerun lands twice."""
    for code, name, severity, pts in FABRIC_DEFECT_CATALOG:
        session.execute(
            text(
                """
                INSERT INTO quality.fabric_defect_catalog
                    (id, tenant_id, code, name, default_severity,
                     points_override, is_active, created_at, updated_at)
                VALUES
                    (gen_random_uuid(), :tid, :code, :name, :sev,
                     :pts, TRUE, NOW(), NOW())
                ON CONFLICT (tenant_id, code) DO NOTHING
                """
            ),
            {"tid": str(tenant_id), "code": code, "name": name,
             "sev": severity, "pts": pts},
        )


IAM_SYSTEM_ROLES = [
    # (code, name, [policy_names], boundary_name or None)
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


def seed_iam_system_roles(
    session: Session, *, tenant_id: UUID, admin_user_id: UUID,
) -> None:
    """Seed the five IAM system roles for a brand-new tenant + attach
    ``TENANT_ADMIN`` to the bootstrap admin user. Idempotent: re-runs
    refresh the role rows but don't duplicate role-policy attachments.

    The platform-scoped policies + boundary already exist (migration
    seeds them once globally with ``tenant_id IS NULL``); this
    function just creates the per-tenant ``core.role`` rows and the
    m:n ``iam.role_policy`` attachments.
    """
    tenant_admin_role_id = None
    for code, name, policy_names, boundary_name in IAM_SYSTEM_ROLES:
        boundary_id = None
        if boundary_name:
            boundary_id = session.execute(
                text(
                    "SELECT id FROM iam.policy "
                    "WHERE tenant_id IS NULL AND name = :name"
                ),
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
            {"tid": str(tenant_id), "code": code, "name": name,
             "boundary": str(boundary_id) if boundary_id else None},
        ).scalar_one()

        if code == "TENANT_ADMIN":
            tenant_admin_role_id = role_id

        for pname in policy_names:
            policy_id = session.execute(
                text(
                    "SELECT id FROM iam.policy "
                    "WHERE tenant_id IS NULL AND name = :name"
                ),
                {"name": pname},
            ).scalar_one_or_none()
            if policy_id is None:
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
                 "pid": str(policy_id)},
            )

    # Attach TENANT_ADMIN to the bootstrap admin user. They already
    # have the legacy ADMIN role with ``permissions=["*"]`` — adding
    # TENANT_ADMIN makes them visible to the policy evaluator. We
    # keep both for the transition window; IAM-2 will drop the
    # legacy ADMIN once every endpoint is gated by the new engine.
    if tenant_admin_role_id is not None:
        session.execute(
            text(
                """
                INSERT INTO core.user_role
                    (id, tenant_id, user_id, role_id)
                VALUES (gen_random_uuid(), :tid, :uid, :rid)
                ON CONFLICT (user_id, role_id) DO NOTHING
                """
            ),
            {"tid": str(tenant_id), "uid": str(admin_user_id),
             "rid": str(tenant_admin_role_id)},
        )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", default="DEMO")
    parser.add_argument("--name", default="Demo Tenant")
    parser.add_argument("--admin-email", default="admin@demo.local")
    parser.add_argument("--admin-password", default="demo-admin-pass")
    parser.add_argument(
        "--business-types", default="",
        help="comma-separated subset of textile,fishnet,kitchen "
        "(Phase MMI-BIZTYPE). Empty = open mode.",
    )
    parser.add_argument(
        "--demo-catalog", default="",
        help="comma-separated opt-in demo catalogues to seed after "
        "the framework rows are in (e.g. 'south_indian'). Off by "
        "default. Each catalogue's seeder is idempotent.",
    )
    args = parser.parse_args(argv)

    result = bootstrap(
        code=args.code,
        name=args.name,
        admin_email=args.admin_email,
        admin_password=args.admin_password,
        business_types=[
            t for t in (args.business_types or "").split(",") if t.strip()
        ],
        demo_catalogs=[
            t for t in (args.demo_catalog or "").split(",") if t.strip()
        ],
    )
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
