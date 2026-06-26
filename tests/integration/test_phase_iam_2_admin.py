"""Phase IAM-2 — tenant admin CRUD + require_action enforcement.

Covers:
- Users CRUD + role assignment + password reset.
- Groups CRUD + membership + role assignment.
- Roles CRUD (custom only — system roles are protected).
- Policies CRUD + version publishing.
- ``require_action`` blocks unauthorised callers with 403.
- System role / system policy protection (409 on edit/delete).
- Audit log surface lists decisions written by every gated endpoint.
"""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text

from app.config import get_settings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _strip_admin_role(authed) -> None:
    """Strip TENANT_ADMIN + legacy ADMIN from the authed user so we
    can assert require_action blocks the call. TENANT_USER stays."""
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        c.execute(text("""
            DELETE FROM core.user_role
            WHERE user_id = :uid AND role_id IN (
                SELECT id FROM core.role WHERE tenant_id = :tid
                  AND code IN ('TENANT_ADMIN','ADMIN','PLATFORM_SUPER_ADMIN')
            )
        """), {"uid": authed.user_id, "tid": authed.tenant_id})


def _attach_role_code(authed, code: str) -> None:
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        c.execute(text("""
            INSERT INTO core.user_role (id, tenant_id, user_id, role_id)
            SELECT gen_random_uuid(), :tid, :uid, r.id FROM core.role r
            WHERE r.tenant_id = :tid AND r.code = :code
            ON CONFLICT (user_id, role_id) DO NOTHING
        """), {"tid": authed.tenant_id, "uid": authed.user_id, "code": code})


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


def test_admin_can_list_users(authed):
    r = authed.get("/api/v1/iam/users")
    assert r.status_code == 200, r.text
    # At least the bootstrap admin
    assert any(u["email"] == "admin@v2d.local" or "@" in u["email"]
               for u in r.json())


def test_admin_creates_user(authed):
    r = authed.post("/api/v1/iam/users", json={
        "email": "alice@v2d.local",
        "full_name": "Alice Walker",
        "password": "S3cure-Password-9!",
        "is_active": True,
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == "alice@v2d.local"
    assert body["is_active"] is True


def test_admin_creates_user_with_initial_role(authed):
    r = authed.post("/api/v1/iam/users", json={
        "email": "bob@v2d.local",
        "full_name": "Bob Builder",
        "password": "Builder-1234567",
        "initial_role_codes": ["TENANT_AUDITOR"],
    })
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    roles = authed.get(f"/api/v1/iam/users/{uid}/roles").json()
    codes = {r["code"] for r in roles}
    assert "TENANT_AUDITOR" in codes


def test_admin_user_create_rejects_short_password(authed):
    r = authed.post("/api/v1/iam/users", json={
        "email": "short@v2d.local",
        "full_name": "Short Password",
        "password": "too-short",
    })
    assert r.status_code == 422, r.text  # Pydantic min_length=12


def test_admin_assigns_and_revokes_role(authed):
    new = authed.post("/api/v1/iam/users", json={
        "email": "carol@v2d.local", "full_name": "Carol Cook",
        "password": "Strong-Password-1",
    }).json()
    auditor = next(r for r in authed.get("/api/v1/iam/roles").json()
                   if r["code"] == "TENANT_AUDITOR")

    r = authed.post(f"/api/v1/iam/users/{new['id']}/assign-role",
                    json={"role_id": auditor["id"]})
    assert r.status_code == 201, r.text

    assert any(r["id"] == auditor["id"]
               for r in authed.get(f"/api/v1/iam/users/{new['id']}/roles").json())

    r = authed.delete(f"/api/v1/iam/users/{new['id']}/roles/{auditor['id']}")
    assert r.status_code == 204
    assert not any(r["id"] == auditor["id"]
                   for r in authed.get(f"/api/v1/iam/users/{new['id']}/roles").json())


def test_admin_disables_user(authed):
    new = authed.post("/api/v1/iam/users", json={
        "email": "danny@v2d.local", "full_name": "Danny Done",
        "password": "Strong-Password-1",
    }).json()
    r = authed.post(f"/api/v1/iam/users/{new['id']}/disable")
    assert r.status_code == 200, r.text
    assert r.json()["is_active"] is False


def test_admin_resets_password(authed):
    new = authed.post("/api/v1/iam/users", json={
        "email": "eve@v2d.local", "full_name": "Eve Editor",
        "password": "Original-Password-1",
    }).json()
    r = authed.post(f"/api/v1/iam/users/{new['id']}/reset-password",
                    json={"new_password": "Brand-New-Password-2"})
    assert r.status_code == 200, r.text
    assert r.json()["rotated"] is True


def test_admin_sets_and_clears_mobile_pin(authed):
    new = authed.post("/api/v1/iam/users", json={
        "email": "pat@v2d.local", "full_name": "Pat Picker",
        "password": "Original-Password-1",
    }).json()
    uid = new["id"]
    # No PIN initially.
    assert new["has_pin"] is False

    # Set a valid 4–8 digit PIN.
    r = authed.post(f"/api/v1/iam/users/{uid}/set-pin", json={"pin": "4821"})
    assert r.status_code == 200, r.text
    assert r.json()["pin_set"] is True

    # The PIN actually verifies via the operator-login bcrypt path,
    # and the list now reports has_pin=True.
    from sqlalchemy import create_engine, text as _text
    from app.config import get_settings as _gs
    from app.core.security import verify_pin
    eng = create_engine(_gs().database_url_test, future=True)
    with eng.connect() as c:
        c.execute(_text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        h = c.execute(_text("SELECT pin_hash FROM core.\"user\" WHERE id = :id"),
                      {"id": uid}).scalar_one()
    assert h and verify_pin("4821", h)
    listed = {u["id"]: u for u in authed.get("/api/v1/iam/users").json()}
    assert listed[uid]["has_pin"] is True

    # Reject non-numeric / wrong-length PINs.
    assert authed.post(f"/api/v1/iam/users/{uid}/set-pin", json={"pin": "12"}).status_code == 400
    assert authed.post(f"/api/v1/iam/users/{uid}/set-pin", json={"pin": "abcd"}).status_code == 400

    # Clear the PIN (revoke mobile login).
    r = authed.post(f"/api/v1/iam/users/{uid}/set-pin", json={"pin": None})
    assert r.status_code == 200, r.text
    assert r.json()["pin_set"] is False
    listed = {u["id"]: u for u in authed.get("/api/v1/iam/users").json()}
    assert listed[uid]["has_pin"] is False


def test_set_pin_requires_admin(authed):
    new = authed.post("/api/v1/iam/users", json={
        "email": "nopriv@v2d.local", "full_name": "No Priv",
        "password": "Original-Password-1",
    }).json()
    _strip_admin_role(authed)
    _attach_role_code(authed, "TENANT_USER")
    r = authed.post(f"/api/v1/iam/users/{new['id']}/set-pin", json={"pin": "4821"})
    assert r.status_code == 403, r.text


# ---------------------------------------------------------------------------
# require_action gating
# ---------------------------------------------------------------------------


def test_non_admin_user_blocked_by_require_action(authed):
    """Strip the admin roles → admin endpoints must 403."""
    _strip_admin_role(authed)
    _attach_role_code(authed, "TENANT_USER")

    r = authed.post("/api/v1/iam/users", json={
        "email": "blocked@v2d.local", "full_name": "Blocked",
        "password": "Strong-Password-1",
    })
    assert r.status_code == 403, r.text
    detail = r.json()["detail"]
    assert detail["error_code"] == "iam.forbidden"
    assert detail["action"] == "admin:user.create"
    assert "trace" in detail


def test_auditor_can_read_but_not_write(authed):
    _strip_admin_role(authed)
    _attach_role_code(authed, "TENANT_AUDITOR")

    # Read: allowed by tenant.auditor policy
    r = authed.get("/api/v1/iam/users")
    assert r.status_code == 200, r.text

    # Write: blocked
    r = authed.post("/api/v1/iam/users", json={
        "email": "no@v2d.local", "full_name": "No",
        "password": "Strong-Password-1",
    })
    assert r.status_code == 403


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------


def test_group_crud_round_trip(authed):
    r = authed.post("/api/v1/iam/groups",
                    json={"name": "Procurement", "description": "Buyers"})
    assert r.status_code == 201, r.text
    g = r.json()
    assert g["name"] == "Procurement"

    r = authed.get(f"/api/v1/iam/groups/{g['id']}")
    assert r.status_code == 200

    r = authed.patch(f"/api/v1/iam/groups/{g['id']}",
                     json={"description": "Buying team"})
    assert r.status_code == 200, r.text
    assert r.json()["description"] == "Buying team"

    r = authed.delete(f"/api/v1/iam/groups/{g['id']}")
    assert r.status_code == 204


def test_group_membership_round_trip(authed):
    user = authed.post("/api/v1/iam/users", json={
        "email": "frank@v2d.local", "full_name": "Frank Member",
        "password": "Strong-Password-1",
    }).json()
    grp = authed.post("/api/v1/iam/groups",
                      json={"name": "G1", "description": None}).json()

    r = authed.post(f"/api/v1/iam/groups/{grp['id']}/members",
                    json={"user_id": user["id"]})
    assert r.status_code == 201

    r = authed.delete(f"/api/v1/iam/groups/{grp['id']}/members/{user['id']}")
    assert r.status_code == 204


def test_group_inherits_role(authed):
    """A group with TENANT_AUDITOR → a member of that group can list
    audit decisions even without the role attached directly."""
    user = authed.post("/api/v1/iam/users", json={
        "email": "gina@v2d.local", "full_name": "Gina Group",
        "password": "Strong-Password-1",
    }).json()
    auditor = next(r for r in authed.get("/api/v1/iam/roles").json()
                   if r["code"] == "TENANT_AUDITOR")
    grp = authed.post("/api/v1/iam/groups",
                      json={"name": "Auditors", "description": None}).json()
    authed.post(f"/api/v1/iam/groups/{grp['id']}/assign-role",
                json={"role_id": auditor["id"]})
    authed.post(f"/api/v1/iam/groups/{grp['id']}/members",
                json={"user_id": user["id"]})

    # The simulate endpoint runs as the AUTHED caller (admin), so we
    # can't directly exercise gina's perms via HTTP here. We assert
    # via the evaluator at the model level instead.
    from sqlalchemy.orm import Session
    from app.config import get_settings
    from sqlalchemy import create_engine
    from app.modules.iam.evaluator import authorize, PrincipalRef
    from app.modules.iam.arn import build

    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with Session(eng) as sess:
        sess.execute(text(
            f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"
        ))
        decision = authorize(
            sess,
            principal=PrincipalRef(
                user_id=uuid.UUID(user["id"]),
                tenant_id=uuid.UUID(authed.tenant_id),
            ),
            action="admin:audit.read",
            resource=build(
                service="admin", tenant_id=authed.tenant_id,
                resource_type="audit", resource_id="*",
            ),
            write_audit=False,
        )
    assert decision.allowed is True
    assert decision.decision_type == "Allow"


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------


def test_custom_role_create_update_delete(authed):
    r = authed.post("/api/v1/iam/roles", json={
        "code": "WAREHOUSE_OP", "name": "Warehouse Operator",
        "description": "Stock and pick",
    })
    assert r.status_code == 201, r.text
    role = r.json()
    assert role["is_system"] is False

    r = authed.patch(f"/api/v1/iam/roles/{role['id']}",
                     json={"name": "Warehouse Operator (PRIMARY)"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Warehouse Operator (PRIMARY)"

    r = authed.delete(f"/api/v1/iam/roles/{role['id']}")
    assert r.status_code == 204


def test_system_role_protected_from_edit_and_delete(authed):
    roles = authed.get("/api/v1/iam/roles").json()
    sys_role = next(r for r in roles if r["code"] == "TENANT_AUDITOR")

    r = authed.patch(f"/api/v1/iam/roles/{sys_role['id']}",
                     json={"name": "Hacked Name"})
    assert r.status_code == 409, r.text
    assert "system role" in r.json()["detail"].lower()

    r = authed.delete(f"/api/v1/iam/roles/{sys_role['id']}")
    assert r.status_code == 409, r.text


def test_role_policy_attach_and_detach(authed):
    role = authed.post("/api/v1/iam/roles", json={
        "code": "READER_X", "name": "Reader X",
    }).json()

    # Attach the platform tenant.auditor policy.
    policies = authed.get("/api/v1/iam/policies").json()
    sys_policy = next(p for p in policies if p["name"] == "tenant.auditor")

    r = authed.post(f"/api/v1/iam/roles/{role['id']}/attach-policy",
                    json={"policy_id": sys_policy["id"]})
    assert r.status_code == 201

    pols = authed.get(f"/api/v1/iam/roles/{role['id']}/policies").json()
    assert any(p["id"] == sys_policy["id"] for p in pols)

    r = authed.delete(f"/api/v1/iam/roles/{role['id']}/policies/{sys_policy['id']}")
    assert r.status_code == 204


def test_system_role_blocks_policy_attach(authed):
    roles = authed.get("/api/v1/iam/roles").json()
    sys_role = next(r for r in roles if r["code"] == "TENANT_AUDITOR")
    policies = authed.get("/api/v1/iam/policies").json()
    sys_policy = next(p for p in policies if p["name"] == "tenant.user")

    r = authed.post(f"/api/v1/iam/roles/{sys_role['id']}/attach-policy",
                    json={"policy_id": sys_policy["id"]})
    assert r.status_code == 409


# ---------------------------------------------------------------------------
# Policies
# ---------------------------------------------------------------------------


def test_tenant_creates_custom_policy(authed):
    doc = {
        "Version": "2026-01-01",
        "Statement": [{
            "Sid": "ProcReadPOs",
            "Effect": "Allow",
            "Action": ["purchase:po.read", "purchase:po.list"],
            "Resource": f"v2d:purchase:in-south-1:{authed.tenant_id}:po/*",
        }],
    }
    r = authed.post("/api/v1/iam/policies", json={
        "name": "custom.proc-readonly",
        "description": "Read-only PO access for procurement",
        "policy_type": "managed",
        "document": doc,
    })
    assert r.status_code == 201, r.text
    pol = r.json()
    assert pol["is_system"] is False
    assert pol["current_version_id"] is not None

    versions = authed.get(f"/api/v1/iam/policies/{pol['id']}/versions").json()
    assert len(versions) == 1
    assert versions[0]["version_label"] == "v1"


def test_publish_policy_version_increments_label(authed):
    doc1 = {
        "Version": "2026-01-01",
        "Statement": [{
            "Effect": "Allow",
            "Action": ["sales:order.read"],
            "Resource": f"v2d:sales:in-south-1:{authed.tenant_id}:order/*",
        }],
    }
    pol = authed.post("/api/v1/iam/policies", json={
        "name": "custom.sales-read", "policy_type": "managed",
        "document": doc1,
    }).json()

    doc2 = {**doc1, "Statement": [
        {**doc1["Statement"][0], "Action": ["sales:order.read", "sales:order.list"]},
    ]}
    r = authed.post(f"/api/v1/iam/policies/{pol['id']}/versions",
                    json={"document": doc2})
    assert r.status_code == 201, r.text
    versions = authed.get(f"/api/v1/iam/policies/{pol['id']}/versions").json()
    labels = {v["version_label"] for v in versions}
    assert {"v1", "v2"}.issubset(labels)


def test_custom_policy_rejects_cross_tenant_doc(authed):
    foreign = str(uuid.uuid4())
    doc = {
        "Version": "2026-01-01",
        "Statement": [{
            "Effect": "Allow",
            "Action": ["sales:order.read"],
            "Resource": f"v2d:sales:in-south-1:{foreign}:order/*",
        }],
    }
    r = authed.post("/api/v1/iam/policies", json={
        "name": "custom.bad", "policy_type": "managed",
        "document": doc,
    })
    assert r.status_code == 400, r.text
    assert "foreign tenant" in r.json()["detail"].lower()


def test_system_policy_protected(authed):
    policies = authed.get("/api/v1/iam/policies").json()
    sys_pol = next(p for p in policies if p["name"] == "tenant.admin")

    r = authed.patch(f"/api/v1/iam/policies/{sys_pol['id']}",
                     json={"description": "Hacked"})
    assert r.status_code == 409, r.text

    r = authed.delete(f"/api/v1/iam/policies/{sys_pol['id']}")
    assert r.status_code == 409, r.text


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def test_audit_decisions_visible_to_admin(authed):
    # Generate a decision by calling a gated endpoint.
    authed.get("/api/v1/iam/users")

    rows = authed.get("/api/v1/iam/audit/decisions?limit=50").json()
    assert any(
        r["action"] == "admin:user.list" and r["allowed"] is True
        for r in rows
    )


def test_whoami_returns_role_codes(authed):
    """The shell uses /iam/whoami to gate Platform/Admin sidebar
    sections. Tenant admin sees is_tenant_admin=True,
    is_platform_admin=False."""
    r = authed.get("/api/v1/iam/whoami")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["email"]
    assert body["is_tenant_admin"] is True
    assert body["is_platform_admin"] is False
    assert "TENANT_ADMIN" in body["role_codes"]
    assert "PLATFORM_SUPER_ADMIN" not in body["role_codes"]


def test_tenant_admin_cannot_assign_platform_super_admin(authed):
    """Privilege-escalation guard: a TENANT_ADMIN can't promote a
    user to PLATFORM_SUPER_ADMIN. The dropdown is hidden in the UI
    but the server is the source of truth — must 403 the attempt."""
    new = authed.post("/api/v1/iam/users", json={
        "email": "wannabe@v2d.local",
        "full_name": "Wannabe Platform",
        "password": "Strong-Password-1",
    }).json()
    platform_role = next(
        r for r in authed.get("/api/v1/iam/roles").json()
        if r["code"] == "PLATFORM_SUPER_ADMIN"
    )
    r = authed.post(
        f"/api/v1/iam/users/{new['id']}/assign-role",
        json={"role_id": platform_role["id"]},
    )
    assert r.status_code == 403, r.text
    assert "platform-reserved" in r.json()["detail"].lower()


def test_tenant_admin_cannot_create_user_with_platform_role(authed):
    """``initial_role_codes`` on user-create rejects platform-reserved
    roles for non-platform callers."""
    r = authed.post("/api/v1/iam/users", json={
        "email": "elevator@v2d.local",
        "full_name": "Elevator",
        "password": "Strong-Password-1",
        "initial_role_codes": ["PLATFORM_SUPER_ADMIN"],
    })
    assert r.status_code == 403, r.text


def test_tenant_admin_cannot_assign_platform_role_to_group(authed):
    grp = authed.post("/api/v1/iam/groups",
                      json={"name": "G-PLT", "description": None}).json()
    platform_role = next(
        r for r in authed.get("/api/v1/iam/roles").json()
        if r["code"] == "PLATFORM_SUPER_ADMIN"
    )
    r = authed.post(
        f"/api/v1/iam/groups/{grp['id']}/assign-role",
        json={"role_id": platform_role["id"]},
    )
    assert r.status_code == 403, r.text


def test_audit_filtered_by_action(authed):
    authed.post("/api/v1/iam/users", json={
        "email": "audit-target@v2d.local", "full_name": "Audit Target",
        "password": "Strong-Password-1",
    })
    rows = authed.get("/api/v1/iam/audit/decisions?action=admin:user.create").json()
    assert all(r["action"] == "admin:user.create" for r in rows)
    assert len(rows) >= 1
