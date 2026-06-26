"""Phase IAM-1 — authorization kernel tests.

Covers:
- Action catalog endpoint enumerates the full vocabulary.
- Bootstrap seeds 5 system roles per tenant + attaches TENANT_ADMIN
  to the bootstrap admin user.
- ``POST /authorize`` evaluator: explicit deny precedence, implicit
  deny when no allow matches, wildcards, condition operators.
- ``POST /simulate`` returns decision without writing audit.
- Tenant escape blocked: a policy with a wildcard tenant segment
  can't match another tenant's resource.
- Policy validator rejects unknown actions, malformed ARNs,
  cross-tenant references, duplicate Sids.
"""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text

from app.config import get_settings
from app.modules.iam import arn as arnmod
from app.modules.iam import policy as policy_mod


# ---------------------------------------------------------------------------
# Helpers — direct DB hops to inspect IAM state (the authed client
# already sets the RLS tenant context for us).
# ---------------------------------------------------------------------------


def _seeded_roles(authed) -> list[dict]:
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.connect() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        rows = c.execute(text(
            "SELECT code, is_system FROM core.role "
            "WHERE tenant_id = :tid ORDER BY code"
        ), {"tid": authed.tenant_id}).all()
    return [{"code": r[0], "is_system": r[1]} for r in rows]


def _attach_tenant_admin(authed) -> None:
    """Attach the TENANT_ADMIN system role to the authed user. The
    bootstrap helper does this only when called via ``scripts.bootstrap``;
    the test fixture's ``bootstrap()`` shortcut also calls it but the
    truncate-and-reseed test fixture doesn't, so this helper covers
    that gap when individual tests need the engine to see the
    platform.super-admin or tenant.admin policies."""
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        c.execute(text("""
            INSERT INTO core.user_role (id, tenant_id, user_id, role_id)
            SELECT gen_random_uuid(), :tid, :uid, r.id FROM core.role r
            WHERE r.tenant_id = :tid AND r.code = 'TENANT_ADMIN'
            ON CONFLICT (user_id, role_id) DO NOTHING
        """), {"tid": authed.tenant_id, "uid": authed.user_id})


def _attach_role(authed, role_code: str) -> None:
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        c.execute(text("""
            INSERT INTO core.user_role (id, tenant_id, user_id, role_id)
            SELECT gen_random_uuid(), :tid, :uid, r.id FROM core.role r
            WHERE r.tenant_id = :tid AND r.code = :code
            ON CONFLICT (user_id, role_id) DO NOTHING
        """), {"tid": authed.tenant_id, "uid": authed.user_id, "code": role_code})


def _custom_policy(authed, *, name: str, document: dict) -> str:
    """Create a tenant-scoped policy + a v1 version in one shot via
    raw SQL. Returns the policy id."""
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    import hashlib, json
    doc_json = json.dumps(document, sort_keys=True)
    checksum = hashlib.sha256(doc_json.encode("utf-8")).hexdigest()[:32]
    with eng.begin() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        pol_id = c.execute(text("""
            INSERT INTO iam.policy
                (id, tenant_id, name, description, policy_type, status,
                 is_system, created_at, updated_at)
            VALUES (gen_random_uuid(), :tid, :name, NULL, 'managed', 'active',
                    FALSE, NOW(), NOW())
            RETURNING id
        """), {"tid": authed.tenant_id, "name": name}).scalar_one()
        ver_id = c.execute(text("""
            INSERT INTO iam.policy_version
                (id, policy_id, version_label, document_json, checksum,
                 published_at, created_at, updated_at)
            VALUES (gen_random_uuid(), :pid, 'v1', CAST(:doc AS JSON),
                    :sum, NOW(), NOW(), NOW())
            RETURNING id
        """), {"pid": pol_id, "doc": doc_json, "sum": checksum}).scalar_one()
        c.execute(text(
            "UPDATE iam.policy SET current_version_id = :vid WHERE id = :pid"
        ), {"vid": ver_id, "pid": pol_id})
    return str(pol_id)


def _attach_policy_to_role(authed, *, policy_id: str, role_code: str) -> None:
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        c.execute(text("""
            INSERT INTO iam.role_policy (id, tenant_id, role_id, policy_id)
            SELECT gen_random_uuid(), :tid, r.id, :pid FROM core.role r
            WHERE r.tenant_id = :tid AND r.code = :code
            ON CONFLICT (role_id, policy_id) DO NOTHING
        """), {"tid": authed.tenant_id, "pid": policy_id, "code": role_code})


# ---------------------------------------------------------------------------
# Action catalog
# ---------------------------------------------------------------------------


def test_actions_endpoint_returns_catalog(authed):
    r = authed.get("/api/v1/iam/actions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["actions"]) > 100  # full catalog is ~300+ actions
    # Spot-check a representative verb from every major service.
    action_ids = {a["action"] for a in body["actions"]}
    for must_have in [
        "admin:user.create", "finance:invoice.post", "master:product.read",
        "inventory:lot.read", "inventory:movement.transfer",
        "sales:order.confirm", "purchase:po.approve", "platform:tenant.create",
        "production:order.release", "quality:qc-plan.create",
    ]:
        assert must_have in action_ids, f"missing {must_have}"


def test_actions_lists_every_service(authed):
    body = authed.get("/api/v1/iam/actions").json()
    for s in ("admin", "platform", "finance", "inventory", "sales",
              "master", "production", "planning", "quality", "costing",
              "cutting", "hr", "maintenance", "analytics", "aid", "mes",
              "workflow", "purchase", "ai"):
        assert s in body["services"], f"service {s} not in catalog"


# ---------------------------------------------------------------------------
# Bootstrap seeded the 5 system roles + attached TENANT_ADMIN
# ---------------------------------------------------------------------------


def test_bootstrap_seeded_five_system_roles(authed):
    roles = _seeded_roles(authed)
    by_code = {r["code"]: r for r in roles}
    for code in ("PLATFORM_SUPER_ADMIN", "TENANT_ADMIN",
                 "TENANT_SECURITY_ADMIN", "TENANT_AUDITOR", "TENANT_USER"):
        assert code in by_code, f"system role {code} not seeded"
        assert by_code[code]["is_system"] is True


def test_bootstrap_attaches_tenant_admin_to_admin_user(authed):
    """The bootstrap fixture (``scripts.bootstrap.bootstrap``) attaches
    TENANT_ADMIN to the admin user; the test fixture exercises that
    path so the auth principal can actually pass the evaluator."""
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.connect() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        roles = c.execute(text("""
            SELECT r.code FROM core.role r
            JOIN core.user_role ur ON ur.role_id = r.id
            WHERE ur.user_id = :uid ORDER BY r.code
        """), {"uid": authed.user_id}).all()
    codes = {r[0] for r in roles}
    assert "TENANT_ADMIN" in codes


# ---------------------------------------------------------------------------
# Authorize — happy path + explicit deny
# ---------------------------------------------------------------------------


def test_authorize_allows_tenant_admin_on_tenant_resource(authed):
    """The bootstrap admin has TENANT_ADMIN which carries
    ``tenant.admin`` policy. That policy allows ``admin:user.create``
    on tenant-scoped resources."""
    r = authed.post("/api/v1/iam/authorize", json={
        "action": "admin:user.create",
        "resource": f"v2d:admin:in-south-1:{authed.tenant_id}:user/*",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["allowed"] is True
    assert body["decision"] == "Allow"


def test_authorize_denies_platform_action_via_boundary(authed):
    """``tenant.admin`` explicitly denies ``platform:*``. Even though
    the user has TENANT_ADMIN, this must fail with ExplicitDeny."""
    r = authed.post("/api/v1/iam/authorize", json={
        "action": "platform:tenant.create",
        "resource": "v2d:platform:global:platform:tenant/*",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["allowed"] is False
    assert body["decision"] == "ExplicitDeny"


def test_authorize_implicit_deny_when_no_role_grants_action(authed):
    """Strip the user's roles, then attempt an action — engine should
    return ImplicitDeny."""
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        c.execute(text("DELETE FROM core.user_role WHERE user_id = :uid"),
                  {"uid": authed.user_id})

    r = authed.post("/api/v1/iam/authorize", json={
        "action": "finance:invoice.post",
        "resource": f"v2d:finance:in-south-1:{authed.tenant_id}:invoice/*",
    })
    body = r.json()
    assert body["allowed"] is False
    assert body["decision"] == "ImplicitDeny"


# ---------------------------------------------------------------------------
# Tenant escape blocked
# ---------------------------------------------------------------------------


def test_authorize_blocks_cross_tenant_resource_match(authed):
    """A tenant-scoped policy with a wildcard tenant ARN must not
    match a request whose resource ARN names a different tenant."""
    foreign_tenant = str(uuid.uuid4())
    pol_id = _custom_policy(authed, name="custom.wildcard-tenant", document={
        "Version": "2026-01-01",
        "Statement": [{
            "Sid": "AllowAnyTenant",
            "Effect": "Allow",
            "Action": ["sales:order.read"],
            "Resource": "v2d:sales:*:*:order/*",
        }],
    })
    _attach_policy_to_role(authed, policy_id=pol_id, role_code="TENANT_ADMIN")

    r = authed.post("/api/v1/iam/authorize", json={
        "action": "sales:order.read",
        "resource": f"v2d:sales:in-south-1:{foreign_tenant}:order/abc",
    })
    body = r.json()
    assert body["allowed"] is False
    # ImplicitDeny — no policy matched the foreign-tenant request.
    assert body["decision"] in ("ImplicitDeny", "ExplicitDeny")

    # And the same action against the principal's own tenant works.
    r2 = authed.post("/api/v1/iam/authorize", json={
        "action": "sales:order.read",
        "resource": f"v2d:sales:in-south-1:{authed.tenant_id}:order/abc",
    })
    assert r2.json()["allowed"] is True


# ---------------------------------------------------------------------------
# Condition operators
# ---------------------------------------------------------------------------


def test_authorize_string_equals_condition(authed):
    pol_id = _custom_policy(authed, name="custom.dept-procurement", document={
        "Version": "2026-01-01",
        "Statement": [{
            "Sid": "AllowProcurement",
            "Effect": "Allow",
            "Action": ["purchase:po.read"],
            "Resource": "v2d:purchase:*:*:po/*",
            "Condition": {
                "StringEquals": {
                    "v2d:user.department": "procurement",
                },
            },
        }],
    })
    _attach_policy_to_role(authed, policy_id=pol_id, role_code="TENANT_USER")

    # Strip TENANT_ADMIN so the evaluator must rely on TENANT_USER + the
    # custom policy (TENANT_ADMIN's broad grant would shadow the test).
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
    _attach_role(authed, "TENANT_USER")

    # Without the user.department context, the condition fails.
    r = authed.post("/api/v1/iam/authorize", json={
        "action": "purchase:po.read",
        "resource": f"v2d:purchase:in-south-1:{authed.tenant_id}:po/po-1",
    })
    assert r.json()["allowed"] is False

    # With the matching department, allow.
    r = authed.post("/api/v1/iam/authorize", json={
        "action": "purchase:po.read",
        "resource": f"v2d:purchase:in-south-1:{authed.tenant_id}:po/po-1",
        "context": {"attributes": {"department": "procurement"}},
    })
    assert r.json()["allowed"] is True


def test_authorize_bool_mfa_condition(authed):
    pol_id = _custom_policy(authed, name="custom.mfa-only", document={
        "Version": "2026-01-01",
        "Statement": [{
            "Sid": "AllowOnlyWithMFA",
            "Effect": "Allow",
            "Action": ["finance:invoice.post"],
            "Resource": "v2d:finance:*:*:invoice/*",
            "Condition": {
                "Bool": {"v2d:request.mfa": True},
            },
        }],
    })
    _attach_policy_to_role(authed, policy_id=pol_id, role_code="TENANT_USER")
    _attach_role(authed, "TENANT_USER")
    # Strip the broader admin grants so only the MFA-conditional policy is in play.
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

    # No MFA → deny.
    r = authed.post("/api/v1/iam/authorize", json={
        "action": "finance:invoice.post",
        "resource": f"v2d:finance:in-south-1:{authed.tenant_id}:invoice/x",
        "context": {"mfa": False},
    })
    assert r.json()["allowed"] is False

    # MFA → allow.
    r = authed.post("/api/v1/iam/authorize", json={
        "action": "finance:invoice.post",
        "resource": f"v2d:finance:in-south-1:{authed.tenant_id}:invoice/x",
        "context": {"mfa": True},
    })
    assert r.json()["allowed"] is True


# ---------------------------------------------------------------------------
# Simulate — verbose trace, no audit row
# ---------------------------------------------------------------------------


def test_simulate_does_not_write_audit(authed):
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.connect() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        before = c.execute(text("SELECT COUNT(*) FROM iam.authz_audit")).scalar_one()

    r = authed.post("/api/v1/iam/simulate", json={
        "action": "admin:user.read",
        "resource": f"v2d:admin:in-south-1:{authed.tenant_id}:user/*",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert "context" in body
    assert body["context"]["v2d:action"] == "admin:user.read"
    assert body["evaluationTraceId"]

    with eng.connect() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        after = c.execute(text("SELECT COUNT(*) FROM iam.authz_audit")).scalar_one()
    assert after == before  # simulate doesn't persist


def test_authorize_writes_audit_row(authed):
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.connect() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        before = c.execute(text("SELECT COUNT(*) FROM iam.authz_audit")).scalar_one()

    r = authed.post("/api/v1/iam/authorize", json={
        "action": "admin:user.read",
        "resource": f"v2d:admin:in-south-1:{authed.tenant_id}:user/*",
    })
    trace_id = r.json()["evaluationTraceId"]

    with eng.connect() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        after = c.execute(text("SELECT COUNT(*) FROM iam.authz_audit")).scalar_one()
        row = c.execute(text(
            "SELECT decision_type FROM iam.authz_audit "
            "WHERE evaluation_trace_id = :t"
        ), {"t": trace_id}).fetchone()
    assert after == before + 1
    assert row is not None
    assert row[0] in ("Allow", "ExplicitDeny", "ImplicitDeny")


# ---------------------------------------------------------------------------
# Policy validation
# ---------------------------------------------------------------------------


def test_validate_policy_rejects_unknown_action(authed):
    r = authed.post("/api/v1/iam/policies/validate", json={
        "document": {
            "Version": "2026-01-01",
            "Statement": [{
                "Effect": "Allow",
                "Action": ["does-not-exist:thing.do"],
                "Resource": f"v2d:admin:in-south-1:{authed.tenant_id}:user/*",
            }],
        },
        "tenant_id": authed.tenant_id,
    })
    body = r.json()
    assert body["valid"] is False
    assert "unknown action" in body["error"].lower()


def test_validate_policy_rejects_cross_tenant_reference(authed):
    foreign = str(uuid.uuid4())
    r = authed.post("/api/v1/iam/policies/validate", json={
        "document": {
            "Version": "2026-01-01",
            "Statement": [{
                "Effect": "Allow",
                "Action": ["admin:user.read"],
                "Resource": f"v2d:admin:in-south-1:{foreign}:user/*",
            }],
        },
        "tenant_id": authed.tenant_id,
    })
    body = r.json()
    assert body["valid"] is False
    assert "foreign tenant" in body["error"].lower()


def test_validate_policy_accepts_clean_document(authed):
    r = authed.post("/api/v1/iam/policies/validate", json={
        "document": {
            "Version": "2026-01-01",
            "Statement": [{
                "Sid": "TestAllow",
                "Effect": "Allow",
                "Action": ["admin:user.read", "admin:group.read"],
                "Resource": f"v2d:admin:in-south-1:{authed.tenant_id}:user/*",
            }],
        },
        "tenant_id": authed.tenant_id,
    })
    body = r.json()
    assert body["valid"] is True
    assert body["statementCount"] == 1


def test_validate_policy_rejects_duplicate_sid(authed):
    r = authed.post("/api/v1/iam/policies/validate", json={
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {"Sid": "Dup", "Effect": "Allow",
                 "Action": "admin:user.read",
                 "Resource": f"v2d:admin:in-south-1:{authed.tenant_id}:user/*"},
                {"Sid": "Dup", "Effect": "Allow",
                 "Action": "admin:group.read",
                 "Resource": f"v2d:admin:in-south-1:{authed.tenant_id}:group/*"},
            ],
        },
        "tenant_id": authed.tenant_id,
    })
    body = r.json()
    assert body["valid"] is False
    assert "duplicate sid" in body["error"].lower()


# ---------------------------------------------------------------------------
# Pure-function units (no HTTP)
# ---------------------------------------------------------------------------


def test_arn_parser_round_trip():
    a = arnmod.parse("v2d:finance:in-south-1:tenant-42:invoice/inv-1")
    assert a.service == "finance"
    assert a.tenant_id == "tenant-42"
    assert a.resource_type == "invoice"
    assert a.resource_id == "inv-1"


def test_arn_wildcard_doesnt_cross_tenants():
    pol = "v2d:finance:*:*:invoice/*"
    own = "v2d:finance:in-south-1:tenant-42:invoice/x"
    foreign = "v2d:finance:in-south-1:tenant-99:invoice/x"
    assert arnmod.matches(pol, own, principal_tenant_id="tenant-42") is True
    assert arnmod.matches(pol, foreign, principal_tenant_id="tenant-42") is False


def test_policy_action_wildcard_matches():
    assert policy_mod.action_matches("inventory:*", "inventory:item.read") is True
    assert policy_mod.action_matches("inventory:item.*", "inventory:item.update") is True
    assert policy_mod.action_matches("inventory:item.read", "inventory:item.update") is False
    assert policy_mod.action_matches("*", "anything:whatever") is True
