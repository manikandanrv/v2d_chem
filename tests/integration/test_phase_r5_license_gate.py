"""R5 — per-suite licensing gate integration tests.

Covers:
- Tenants with no ``licensed_suites`` setting (open mode) — every
  endpoint behaves exactly as before.
- Tenants with an explicit list — endpoints whose owning suite is
  in the list pass; others 403 with a structured envelope.
- Suite-prefixed alias paths are gated identically to legacy paths.
- Shared-platform paths (auth, base, i18n, healthz) bypass the gate.
"""

from __future__ import annotations

from sqlalchemy import text


def _set_licensed_suites(db_engine, tenant_id: str, suites: list[str] | None) -> None:
    """Mutate the tenant's settings JSON and clear the gate cache."""
    from app.middleware.license_gate import _invalidate_cache
    from uuid import UUID

    with db_engine.begin() as conn:
        # No tenant set required — Tenant table has no RLS (tenant
        # itself is the boundary).
        if suites is None:
            conn.execute(
                text(
                    "UPDATE core.tenant "
                    "SET settings = CAST(settings AS jsonb) - 'licensed_suites' "
                    "WHERE id = :tid"
                ),
                {"tid": tenant_id},
            )
        else:
            import json
            conn.execute(
                text(
                    "UPDATE core.tenant "
                    "SET settings = jsonb_set(CAST(settings AS jsonb), "
                    "                         '{licensed_suites}', "
                    "                         CAST(:v AS jsonb)) "
                    "WHERE id = :tid"
                ),
                {"tid": tenant_id, "v": json.dumps(suites)},
            )
    _invalidate_cache(UUID(tenant_id))


def test_open_mode_lets_every_suite_through(authed, db_engine):
    """A tenant with no licensed_suites key sees every endpoint."""
    _set_licensed_suites(db_engine, authed.tenant_id, None)
    r = authed.get("/api/v1/production/orders")
    assert r.status_code == 200, r.text
    r = authed.get("/api/v1/inventory/locations")
    assert r.status_code == 200
    r = authed.get("/api/v1/sales/orders")
    assert r.status_code == 200


def test_empty_list_is_open_mode_too(authed, db_engine):
    """An explicit empty list is treated as open (backward compat)."""
    _set_licensed_suites(db_engine, authed.tenant_id, [])
    r = authed.get("/api/v1/production/orders")
    assert r.status_code == 200


def test_only_licensed_suites_pass(authed, db_engine):
    """Tenant licensed for MMI + ANC; other suites return 403 with envelope."""
    _set_licensed_suites(db_engine, authed.tenant_id, ["V2D-MMI", "V2D-ANC"])

    # MMI — allowed
    r = authed.get("/api/v1/inventory/locations")
    assert r.status_code == 200, r.text
    # ANC — allowed
    r = authed.get("/api/v1/finance/customer-invoices")
    assert r.status_code in (200, 404)  # endpoint may legitimately 404; not 403
    # PPQ — blocked
    r = authed.get("/api/v1/production/orders")
    assert r.status_code == 403, r.text
    body = r.json()["detail"]
    assert body["error_code"] == "license.suite_not_licensed"
    assert body["suite"] == "V2D-PPQ"
    assert body["licensed_suites"] == ["V2D-MMI", "V2D-ANC"]
    # SNM — blocked
    r = authed.get("/api/v1/sales/orders")
    assert r.status_code == 403


def test_suite_alias_paths_are_gated_identically(authed, db_engine):
    """The /api/v1/<suite>/<module>/... paths follow the same rule."""
    _set_licensed_suites(db_engine, authed.tenant_id, ["V2D-MMI"])

    # Both alias and legacy MMI paths pass
    r = authed.get("/api/v1/inventory/locations")
    assert r.status_code == 200
    r = authed.get("/api/v1/mmi/inventory/locations")
    assert r.status_code == 200

    # Both alias and legacy PPQ paths block
    r = authed.get("/api/v1/production/orders")
    assert r.status_code == 403
    r = authed.get("/api/v1/ppq/production/orders")
    assert r.status_code == 403


def test_shared_platform_endpoints_bypass_gate(authed, db_engine, client):
    """Auth, base, i18n, healthz endpoints work even with no licences."""
    _set_licensed_suites(db_engine, authed.tenant_id, ["V2D-AAI"])  # nothing else

    # Healthz: anonymous + always allowed
    r = client.get("/api/v1/healthz")
    assert r.status_code == 200

    # Base: tenant licensed for AAI only, but base is shared platform
    r = authed.get("/api/v1/base/uoms")
    assert r.status_code == 200

    # Partners is shared (referenced by both MMI suppliers + SNM customers)
    r = authed.get("/api/v1/partners/customers")
    assert r.status_code == 200
