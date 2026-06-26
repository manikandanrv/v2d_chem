"""Phase IAM-3 — Platform Admin backend.

Covers:
- ``/platform/tenants`` CRUD + bootstrap-admin.
- ``/platform/tenants/{id}/licensing`` round-trip with per-module
  enabled/expires_on flags.
- license_gate adapter: licensed_modules dict beats legacy
  licensed_suites list; expired modules drop out.
- platform endpoints require the ``platform.super-admin`` role —
  tenant.admin can't reach them.
- ``/platform/audit/decisions`` cross-tenant listing.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import create_engine, text

from app.config import get_settings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _attach_platform_super_admin(authed) -> None:
    """Make the authed user a *platform* principal:

    1. Strip TENANT_ADMIN + ADMIN — those carry a ``Deny platform:*``
       statement that would beat the platform.super-admin allow under
       AWS-IAM evaluation rules (explicit deny wins).
    2. Attach PLATFORM_SUPER_ADMIN.
    """
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        c.execute(text("""
            DELETE FROM core.user_role
            WHERE user_id = :uid AND role_id IN (
                SELECT id FROM core.role WHERE tenant_id = :tid
                  AND code IN ('TENANT_ADMIN','ADMIN','TENANT_SECURITY_ADMIN')
            )
        """), {"uid": authed.user_id, "tid": authed.tenant_id})
        c.execute(text("""
            INSERT INTO core.user_role (id, tenant_id, user_id, role_id)
            SELECT gen_random_uuid(), :tid, :uid, r.id FROM core.role r
            WHERE r.tenant_id = :tid AND r.code = 'PLATFORM_SUPER_ADMIN'
            ON CONFLICT (user_id, role_id) DO NOTHING
        """), {"tid": authed.tenant_id, "uid": authed.user_id})


def _set_tenant_setting(tenant_id: str, key: str, value) -> None:
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    import json as _json
    with eng.begin() as c:
        c.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        c.execute(
            text(
                """
                UPDATE core.tenant
                SET settings = jsonb_set(
                    coalesce(settings, '{}')::jsonb,
                    CAST('{' || :key || '}' AS text[]),
                    CAST(:value AS jsonb),
                    true
                )
                WHERE id = :tid
                """
            ),
            {"key": key, "value": _json.dumps(value), "tid": tenant_id},
        )


# ---------------------------------------------------------------------------
# Tenants CRUD
# ---------------------------------------------------------------------------


def test_platform_admin_lists_tenants(authed):
    _attach_platform_super_admin(authed)
    r = authed.get("/api/v1/platform/tenants")
    assert r.status_code == 200, r.text
    tenants = r.json()
    # At least the authed tenant + any seeded ones
    assert any(t["id"] == authed.tenant_id for t in tenants)


def test_tenant_admin_blocked_from_platform_endpoints(authed):
    """A user with only TENANT_ADMIN — no PLATFORM_SUPER_ADMIN — must
    get 403 on platform endpoints. tenant.admin's deny statement
    blocks ``platform:*`` outright."""
    r = authed.get("/api/v1/platform/tenants")
    assert r.status_code == 403, r.text
    detail = r.json()["detail"]
    assert detail["error_code"] == "iam.forbidden"
    assert detail["action"].startswith("platform:")


def test_platform_creates_tenant_and_bootstraps_admin(authed):
    _attach_platform_super_admin(authed)
    code = f"PLT{uuid.uuid4().hex[:6].upper()}"

    r = authed.post("/api/v1/platform/tenants", json={
        "code": code, "name": "Demo Provisioned Tenant",
    })
    assert r.status_code == 201, r.text
    new_tenant = r.json()
    assert new_tenant["code"] == code
    new_tid = new_tenant["id"]

    r = authed.post(
        f"/api/v1/platform/tenants/{new_tid}/bootstrap-admin",
        json={
            "email": "newadmin@plt.local",
            "full_name": "New Admin",
            "password": "Bootstrap-Pwd-12345",
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == "newadmin@plt.local"
    assert body["created"] is True

    # Re-running bootstrap is idempotent (created=False).
    r = authed.post(
        f"/api/v1/platform/tenants/{new_tid}/bootstrap-admin",
        json={
            "email": "newadmin@plt.local",
            "full_name": "New Admin",
            "password": "Bootstrap-Pwd-12345",
        },
    )
    assert r.status_code == 201
    assert r.json()["created"] is False


def test_platform_create_rejects_bad_tenant_code(authed):
    _attach_platform_super_admin(authed)
    r = authed.post("/api/v1/platform/tenants", json={
        "code": "lowercase", "name": "Bad",
    })
    assert r.status_code == 422, r.text  # Pydantic pattern


def test_platform_create_rejects_duplicate_code(authed):
    _attach_platform_super_admin(authed)
    # The authed tenant's code already exists
    r = authed.get("/api/v1/platform/tenants").json()
    existing_code = r[0]["code"]
    r = authed.post("/api/v1/platform/tenants", json={
        "code": existing_code, "name": "Dup",
    })
    assert r.status_code == 409, r.text


def test_platform_updates_tenant_name_and_disables(authed):
    _attach_platform_super_admin(authed)
    code = f"UP{uuid.uuid4().hex[:6].upper()}"
    new = authed.post("/api/v1/platform/tenants", json={
        "code": code, "name": "Initial",
    }).json()

    r = authed.patch(f"/api/v1/platform/tenants/{new['id']}",
                     json={"name": "Renamed"})
    assert r.status_code == 200
    assert r.json()["name"] == "Renamed"

    r = authed.post(f"/api/v1/platform/tenants/{new['id']}/disable")
    assert r.status_code == 200
    assert r.json()["is_active"] is False


# ---------------------------------------------------------------------------
# Licensing
# ---------------------------------------------------------------------------


def test_licensing_round_trip(authed):
    _attach_platform_super_admin(authed)

    # Initial — synthesised from empty settings
    r = authed.get(f"/api/v1/platform/tenants/{authed.tenant_id}/licensing")
    assert r.status_code == 200
    assert r.json()["licensed_modules"] == {}

    # Set richer licensing.
    future = (date.today() + timedelta(days=365)).isoformat()
    r = authed.patch(
        f"/api/v1/platform/tenants/{authed.tenant_id}/licensing",
        json={
            "licensed_modules": {
                "V2D-PPQ": {"enabled": True, "expires_on": future},
                "V2D-ANC": {"enabled": True, "expires_on": None},
                "V2D-AID": {"enabled": False, "expires_on": None},
            },
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()["licensed_modules"]
    assert body["V2D-PPQ"]["enabled"] is True
    assert body["V2D-PPQ"]["expires_on"] == future
    assert body["V2D-ANC"]["expires_on"] is None
    assert body["V2D-AID"]["enabled"] is False

    # Re-read confirms.
    r = authed.get(f"/api/v1/platform/tenants/{authed.tenant_id}/licensing")
    assert r.json()["licensed_modules"]["V2D-PPQ"]["enabled"] is True


def test_licensing_rejects_unknown_sku(authed):
    _attach_platform_super_admin(authed)
    r = authed.patch(
        f"/api/v1/platform/tenants/{authed.tenant_id}/licensing",
        json={"licensed_modules": {
            "V2D-NONEXISTENT": {"enabled": True, "expires_on": None},
        }},
    )
    assert r.status_code == 400, r.text
    assert "unknown v2d sku" in r.json()["detail"].lower()


def test_licensing_legacy_flat_list_still_resolves(authed):
    """A tenant on the legacy ``licensed_suites`` list shape should
    have its modules surfaced via the synthesised licensed_modules
    block. Then a single PATCH migrates them to the new shape and
    drops the legacy key."""
    # Pin the legacy shape directly.
    _set_tenant_setting(authed.tenant_id, "licensed_suites", ["V2D-PPQ", "V2D-MMI"])

    _attach_platform_super_admin(authed)
    r = authed.get(f"/api/v1/platform/tenants/{authed.tenant_id}/licensing")
    body = r.json()["licensed_modules"]
    assert body["V2D-PPQ"]["enabled"] is True
    assert body["V2D-MMI"]["enabled"] is True
    assert body["V2D-PPQ"]["expires_on"] is None

    # PATCH writes the new shape + drops the legacy key.
    r = authed.patch(
        f"/api/v1/platform/tenants/{authed.tenant_id}/licensing",
        json={"licensed_modules": {
            "V2D-PPQ": {"enabled": True, "expires_on": None},
        }},
    )
    assert r.status_code == 200, r.text


def test_license_gate_honours_expires_on(authed):
    """A module with ``expires_on`` in the past should be filtered out
    by the gate adapter."""
    from app.middleware.license_gate import _licensed_suites_for, _invalidate_cache
    import uuid as _uuid

    yesterday = (date.today() - timedelta(days=1)).isoformat()
    _attach_platform_super_admin(authed)
    authed.patch(
        f"/api/v1/platform/tenants/{authed.tenant_id}/licensing",
        json={"licensed_modules": {
            "V2D-PPQ": {"enabled": True, "expires_on": yesterday},  # expired
            "V2D-ANC": {"enabled": True, "expires_on": None},
        }},
    )

    _invalidate_cache(_uuid.UUID(authed.tenant_id))
    resolved = _licensed_suites_for(_uuid.UUID(authed.tenant_id))
    assert resolved == ["V2D-ANC"]


# ---------------------------------------------------------------------------
# Platform audit
# ---------------------------------------------------------------------------


def test_platform_audit_shows_cross_tenant_decisions(authed):
    _attach_platform_super_admin(authed)
    # The PLATFORM_SUPER_ADMIN attach + endpoint call above all wrote
    # decisions. Pull them via the platform audit surface.
    r = authed.get("/api/v1/platform/audit/decisions?limit=20")
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) >= 1
    # At least one decision came from the platform endpoint surface.
    actions = {row["action"] for row in rows}
    assert any(a.startswith("platform:") for a in actions)


def test_platform_audit_filtered_by_action(authed):
    _attach_platform_super_admin(authed)
    authed.get("/api/v1/platform/tenants")
    r = authed.get("/api/v1/platform/audit/decisions?action=platform:tenant.list")
    assert r.status_code == 200
    rows = r.json()
    assert all(row["action"] == "platform:tenant.list" for row in rows)
    assert len(rows) >= 1
