"""Phase 0 E2E gate.

Asserts:
1. App boots and exposes /healthz returning DB ok + pgvector version.
2. Bootstrap script can seed two tenants idempotently.
3. RLS prevents cross-tenant reads even with the same DB role.
"""

from __future__ import annotations

import uuid
from sqlalchemy import select, text

from app.modules.core_.models import User
from scripts.bootstrap import bootstrap


def test_health(client):
    r = client.get("/api/v1/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["db"] is True
    assert body["pgvector"]


def test_bootstrap_two_tenants_isolated(client, db_engine, reset_db):
    code_a = f"TENA_{uuid.uuid4().hex[:6]}"
    code_b = f"TENB_{uuid.uuid4().hex[:6]}"

    a = bootstrap(code=code_a, name="Tenant A", admin_email="a@a.local", admin_password="pa$$word-a")
    b = bootstrap(code=code_b, name="Tenant B", admin_email="b@b.local", admin_password="pa$$word-b")

    assert a["created"] is True
    assert b["created"] is True
    assert a["tenant_id"] != b["tenant_id"]

    # Cross-tenant RLS check: with app.tenant_id set to A, querying users
    # MUST NOT return user B even though both rows are physically present.
    with db_engine.connect() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": a["tenant_id"]})
        rows_a = conn.execute(
            select(User.id, User.email, User.tenant_id).order_by(User.email)
        ).all()
        emails_a = {r.email for r in rows_a}
        assert "a@a.local" in emails_a
        assert "b@b.local" not in emails_a

        conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": b["tenant_id"]})
        rows_b = conn.execute(select(User.email)).all()
        emails_b = {r.email for r in rows_b}
        assert "b@b.local" in emails_b
        assert "a@a.local" not in emails_b


def test_bootstrap_is_idempotent(reset_db):
    code = f"TENID_{uuid.uuid4().hex[:6]}"
    first = bootstrap(code=code, name="X", admin_email="x@x.local", admin_password="pa$$word-x")
    second = bootstrap(code=code, name="X", admin_email="x@x.local", admin_password="pa$$word-x")
    assert first["created"] is True
    assert second["created"] is False
    assert first["tenant_id"] == second["tenant_id"]
    assert first["user_id"] == second["user_id"]
