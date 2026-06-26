"""Idempotently provision a PLATFORM_SUPER_ADMIN user.

The standard ``bootstrap`` flow creates a *tenant admin* only — the
platform-super-admin role is seeded as a row but deliberately left
unassigned, so platform-level endpoints stay locked until an
operator explicitly promotes someone. This script closes that gap.

What it does (idempotent — re-runs are safe):

  1. Resolves the target tenant by ``code`` (defaults to ``DEMO``;
     the platform admin lives *inside* a tenant since ``user_role``
     is tenant-scoped — picking the demo tenant is the convention).
  2. Upserts a user with the supplied email + password. If the
     user exists, the password is **rotated** to the supplied
     value (handy for resetting forgotten dev creds).
  3. Strips ``TENANT_ADMIN`` / ``ADMIN`` / ``TENANT_SECURITY_ADMIN``
     from that user — those roles carry an explicit deny on
     ``platform:*`` and would beat the platform allow under the
     IAM evaluator's "explicit deny wins" rule.
  4. Attaches the ``PLATFORM_SUPER_ADMIN`` role.

Default credentials (LOCAL DEV ONLY — same convention as the
existing ``demo-admin-pass``):

    tenant code   DEMO
    email         platform@demo.local
    password      platform-admin-pass

CLI usage::

    # Default: provision platform@demo.local on DEMO
    python -m scripts.bootstrap_platform_admin

    # Custom env (production-bound — supply a real password):
    python -m scripts.bootstrap_platform_admin \\
        --tenant-code ACME \\
        --email super@v2d.local \\
        --password "$(openssl rand -base64 24)"

This script is a tool of last resort — anyone with platform
super-admin access can create/disable tenants, set licensing, and
read cross-tenant audit. Treat the password like the JWT secret.
"""

from __future__ import annotations

import argparse
import os
import sys

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.security import hash_password
from app.modules.core_.models import Tenant, User


def _engine():
    s = get_settings()
    url = s.database_url_test if os.environ.get("V2DTEX_USE_TEST_DB") == "1" else s.database_url
    return create_engine(url, future=True)


def bootstrap_platform_admin(
    *,
    tenant_code: str = "DEMO",
    email: str = "platform@demo.local",
    password: str = "platform-admin-pass",
    full_name: str = "Platform Super Admin",
) -> dict:
    engine = _engine()
    with Session(engine, expire_on_commit=False) as session:
        tenant = session.execute(
            select(Tenant).where(Tenant.code == tenant_code)
        ).scalar_one_or_none()
        if tenant is None:
            raise SystemExit(
                f"tenant {tenant_code!r} not found — run "
                "`python -m scripts.bootstrap` first."
            )
        session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant.id)},
        )

        # ── 1 / 2 — upsert user + rotate password ──
        user = session.execute(
            select(User).where(
                User.tenant_id == tenant.id, User.email == email,
            )
        ).scalar_one_or_none()
        created = user is None
        if user is None:
            user = User(
                tenant_id=tenant.id,
                email=email,
                full_name=full_name,
                password_hash=hash_password(password),
                is_active=True,
                # is_superuser is the *legacy* per-user flag (bypasses
                # row checks at the SQLAlchemy layer). The IAM role is
                # what actually gates ``/platform/*`` endpoints. We
                # leave is_superuser=False here on purpose so this
                # user's behaviour matches what a real customer's
                # platform-super-admin would look like.
                is_superuser=False,
            )
            session.add(user)
            session.flush()
        else:
            user.password_hash = hash_password(password)
            user.is_active = True

        # ── 3 — strip platform-denying roles ──
        # TENANT_ADMIN / ADMIN / TENANT_SECURITY_ADMIN all carry
        # an explicit Deny on ``platform:*`` to keep tenant-side
        # admins out of cross-tenant endpoints. They'd beat the
        # platform allow under "explicit deny wins" — so they have
        # to go.
        session.execute(
            text("""
                DELETE FROM core.user_role
                WHERE user_id = :uid AND role_id IN (
                    SELECT id FROM core.role
                    WHERE tenant_id = :tid
                      AND code IN (
                          'TENANT_ADMIN', 'ADMIN', 'TENANT_SECURITY_ADMIN'
                      )
                )
            """),
            {"uid": str(user.id), "tid": str(tenant.id)},
        )

        # ── 4 — attach PLATFORM_SUPER_ADMIN ──
        attached = session.execute(
            text("""
                INSERT INTO core.user_role (id, tenant_id, user_id, role_id)
                SELECT gen_random_uuid(), :tid, :uid, r.id
                FROM core.role r
                WHERE r.tenant_id = :tid
                  AND r.code = 'PLATFORM_SUPER_ADMIN'
                ON CONFLICT (user_id, role_id) DO NOTHING
                RETURNING id
            """),
            {"tid": str(tenant.id), "uid": str(user.id)},
        ).scalar_one_or_none()

        if attached is None:
            # Already attached on a prior run — verify the link is
            # actually there so an inconsistent DB doesn't pass
            # silently.
            check = session.execute(
                text("""
                    SELECT 1 FROM core.user_role ur
                    JOIN core.role r ON r.id = ur.role_id
                    WHERE ur.user_id = :uid
                      AND r.code = 'PLATFORM_SUPER_ADMIN'
                """),
                {"uid": str(user.id)},
            ).scalar_one_or_none()
            if check is None:
                raise SystemExit(
                    "PLATFORM_SUPER_ADMIN role not found for this "
                    f"tenant ({tenant_code}). Was bootstrap run "
                    "successfully?"
                )

        session.commit()
        return {
            "tenant_id": str(tenant.id),
            "tenant_code": tenant_code,
            "user_id": str(user.id),
            "email": email,
            "created": created,
            "password_rotated": not created,
            "role": "PLATFORM_SUPER_ADMIN",
        }


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        description="Provision a PLATFORM_SUPER_ADMIN user. The "
        "standard bootstrap flow leaves the platform locked; "
        "this script unlocks it for one named user.",
    )
    p.add_argument("--tenant-code", default="DEMO",
                   help="Tenant the user lives under (default: DEMO).")
    p.add_argument("--email", default="platform@demo.local")
    p.add_argument("--password", default="platform-admin-pass")
    p.add_argument("--full-name", default="Platform Super Admin")
    args = p.parse_args(argv)
    print(bootstrap_platform_admin(
        tenant_code=args.tenant_code,
        email=args.email,
        password=args.password,
        full_name=args.full_name,
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
