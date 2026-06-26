"""Phase IAM-1: authorization kernel (schema + system policies)

Creates the ``iam`` Postgres schema with:

- ``policy`` + ``policy_version``     — JSON policy documents
                                         with version history.
- ``group`` + ``user_group`` +
  ``group_role``                       — user grouping for
                                         RBAC assignment.
- ``role_policy``                      — m:n role ↔ policy.
- ``principal_policy``                 — direct user ↔ policy.
- ``authz_audit``                      — append-only decision log.

Also adds two columns on ``core.role``:

- ``boundary_policy_id`` (UUID, FK to ``iam.policy``, nullable) —
  permissions boundary capping what the role can grant.
- ``is_system`` (bool, default false) — platform-owned roles that
  tenant admins can't edit.

Seeds five system roles + their managed policies + the tenant-admin
boundary (per-tenant scope, ``tenant_id=NULL`` on the platform
policies). Each existing tenant gets the system roles attached but
their existing custom roles untouched.

Revision ID: 6b848dcbabbc
Revises: f1f88166935d
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "6b848dcbabbc"
down_revision: Union[str, Sequence[str], None] = "f1f88166935d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


POLICY_TYPES = ("managed", "inline", "resource", "boundary", "guardrail")
POLICY_STATES = ("draft", "active", "archived")
PRINCIPAL_TYPES = ("user", "service", "support", "break-glass")
DECISION_TYPES = ("Allow", "ExplicitDeny", "ImplicitDeny", "Error")


# ---------------------------------------------------------------------------
# System policy documents — applied to every existing + new tenant.
# These are platform-scoped (``tenant_id IS NULL``) so they're a single
# row in the policy table shared across tenants; the evaluator picks
# them up when a role attached to a user references them.
# ---------------------------------------------------------------------------


_SYSTEM_POLICIES = [
    {
        "name": "platform.super-admin",
        "description": "Unrestricted access across every tenant and module.",
        "policy_type": "managed",
        "is_system": True,
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {
                    "Sid": "AllowAll",
                    "Effect": "Allow",
                    "Action": "*",
                    "Resource": "*",
                },
            ],
        },
    },
    {
        "name": "tenant.admin",
        "description": "Full tenant-scoped admin except platform-only "
                        "actions and explicitly-denied sensitive verbs.",
        "policy_type": "managed",
        "is_system": True,
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {
                    "Sid": "AllowTenantManagement",
                    "Effect": "Allow",
                    "Action": [
                        "admin:*",
                        "finance:*", "inventory:*", "sales:*",
                        "master:*", "production:*", "planning:*",
                        "quality:*", "costing:*", "purchase:*",
                        "cutting:*", "hr:*", "maintenance:*",
                        "analytics:*", "aid:*", "mes:*",
                        "workflow:*", "ai:*",
                    ],
                    "Resource": "v2d:*:*:*:*/*",
                },
                {
                    "Sid": "DenyImpersonationAndPlatformReach",
                    "Effect": "Deny",
                    "Action": [
                        "admin:session.impersonate",
                        "platform:*",
                    ],
                    "Resource": "*",
                },
            ],
        },
    },
    {
        "name": "tenant.security-admin",
        "description": "IAM administration (users, groups, roles, "
                        "policies, audit) within the tenant.",
        "policy_type": "managed",
        "is_system": True,
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {
                    "Sid": "AllowIAMAdmin",
                    "Effect": "Allow",
                    "Action": [
                        "admin:user.*", "admin:group.*", "admin:role.*",
                        "admin:policy.*", "admin:audit.*",
                        "admin:device.*", "admin:service-account.*",
                    ],
                    "Resource": "v2d:admin:*:*:*/*",
                },
                {
                    "Sid": "DenyImpersonation",
                    "Effect": "Deny",
                    "Action": "admin:session.impersonate",
                    "Resource": "*",
                },
            ],
        },
    },
    {
        "name": "tenant.auditor",
        "description": "Read-only audit visibility across the tenant.",
        "policy_type": "managed",
        "is_system": True,
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {
                    "Sid": "AllowAuditRead",
                    "Effect": "Allow",
                    "Action": [
                        "admin:audit.read", "admin:audit.export",
                        "admin:user.read", "admin:user.list",
                        "admin:role.read", "admin:role.list",
                        "admin:policy.read", "admin:policy.list",
                    ],
                    "Resource": "v2d:admin:*:*:*/*",
                },
            ],
        },
    },
    {
        "name": "tenant.user",
        "description": "Baseline read access for an authenticated user. "
                        "Most data access is granted via per-module roles.",
        "policy_type": "managed",
        "is_system": True,
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {
                    "Sid": "AllowSelfRead",
                    "Effect": "Allow",
                    "Action": ["admin:user.read"],
                    "Resource": "v2d:admin:*:*:user/*",
                    "Condition": {
                        "StringEquals": {
                            "v2d:resource.ownerId": "${v2d:user.id}",
                        },
                    },
                },
            ],
        },
    },
    {
        "name": "boundary.tenant-admin.standard",
        "description": "Permissions boundary capping tenant-admin "
                        "delegated administration — blocks platform "
                        "actions and impersonation regardless of "
                        "attached policies.",
        "policy_type": "boundary",
        "is_system": True,
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {
                    "Sid": "BoundaryAllowTenantScope",
                    "Effect": "Allow",
                    "Action": [
                        "admin:*", "finance:*", "inventory:*", "sales:*",
                        "master:*", "production:*", "planning:*",
                        "quality:*", "costing:*", "purchase:*",
                        "cutting:*", "hr:*", "maintenance:*",
                        "analytics:*", "aid:*", "mes:*",
                        "workflow:*", "ai:*",
                    ],
                    "Resource": "v2d:*:*:*:*/*",
                },
            ],
        },
    },
]


# System roles attached to system policies. Every existing tenant
# gets these roles + assignments at upgrade time; new tenants get
# them at bootstrap.
_SYSTEM_ROLES = [
    # (code, name, [policy_names], boundary_name or None, is_system)
    ("PLATFORM_SUPER_ADMIN", "Platform Super Admin",
     ["platform.super-admin"], None),
    ("TENANT_ADMIN", "Tenant Admin",
     ["tenant.admin"], "boundary.tenant-admin.standard"),
    ("TENANT_SECURITY_ADMIN", "Tenant Security Admin",
     ["tenant.security-admin"], "boundary.tenant-admin.standard"),
    ("TENANT_AUDITOR", "Tenant Auditor",
     ["tenant.auditor"], None),
    ("TENANT_USER", "Tenant User",
     ["tenant.user"], None),
]


def upgrade() -> None:
    bind = op.get_bind()

    op.execute(sa.text("CREATE SCHEMA IF NOT EXISTS iam"))

    # Create the PG enum types via raw DO blocks so re-runs don't trip
    # over "type already exists" (PG CREATE TYPE has no IF NOT EXISTS).
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'iam_policy_type') THEN
                CREATE TYPE iam_policy_type AS ENUM ('managed','inline','resource','boundary','guardrail');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'iam_policy_status') THEN
                CREATE TYPE iam_policy_status AS ENUM ('draft','active','archived');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'iam_principal_type') THEN
                CREATE TYPE iam_principal_type AS ENUM ('user','service','support','break-glass');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'iam_decision_type') THEN
                CREATE TYPE iam_decision_type AS ENUM ('Allow','ExplicitDeny','ImplicitDeny','Error');
            END IF;
        END $$;
        """
    ))

    # Bind these as no-create Enum types so column creation doesn't
    # try to emit CREATE TYPE again. Using the postgresql dialect's
    # ENUM with ``create_type=False`` is the canonical way to reference
    # an already-created PG type from a column definition.
    def _enum(name: str, values: tuple[str, ...]):
        return pg.ENUM(*values, name=name, create_type=False)

    policy_type_enum = _enum("iam_policy_type", POLICY_TYPES)
    policy_state_enum = _enum("iam_policy_status", POLICY_STATES)
    principal_type_enum = _enum("iam_principal_type", PRINCIPAL_TYPES)
    decision_type_enum = _enum("iam_decision_type", DECISION_TYPES)

    # --- policy + policy_version ----------------------------------------
    op.create_table(
        "policy",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("policy_type", policy_type_enum, nullable=False),
        sa.Column("status", policy_state_enum, nullable=False, server_default="active"),
        sa.Column("current_version_id", sa.UUID(), nullable=True),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["core.user.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_iam_policy_name"),
        schema="iam",
    )
    op.create_index("ix_iam_policy_tenant_type", "policy",
                    ["tenant_id", "policy_type"], schema="iam")
    op.create_index("ix_iam_policy_system", "policy", ["is_system"], schema="iam")

    op.create_table(
        "policy_version",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("policy_id", sa.UUID(), nullable=False),
        sa.Column("version_label", sa.String(length=32), nullable=False),
        sa.Column("document_json", sa.JSON(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["policy_id"], ["iam.policy.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["published_by"], ["core.user.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("policy_id", "version_label",
                            name="uq_iam_policy_version_label"),
        schema="iam",
    )
    op.create_index("ix_iam_policy_version_policy", "policy_version",
                    ["policy_id"], schema="iam")
    # FK from policy.current_version_id is created via use_alter on the
    # model; SQLAlchemy emits the constraint creation after both tables exist.
    op.execute(sa.text(
        "ALTER TABLE iam.policy ADD CONSTRAINT fk_iam_policy_current_version "
        "FOREIGN KEY (current_version_id) REFERENCES iam.policy_version(id) "
        "ON DELETE SET NULL"
    ))

    # --- groups + memberships -------------------------------------------
    op.create_table(
        "group",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False,
                  server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_iam_group_name"),
        schema="iam",
    )
    op.create_index("ix_iam_group_tenant", "group", ["tenant_id"], schema="iam")

    op.create_table(
        "user_group",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("group_id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["core.user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["group_id"], ["iam.group.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("user_id", "group_id", name="uq_iam_user_group"),
        schema="iam",
    )
    op.create_index("ix_iam_user_group_user", "user_group", ["user_id"], schema="iam")
    op.create_index("ix_iam_user_group_group", "user_group", ["group_id"], schema="iam")

    op.create_table(
        "group_role",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("group_id", sa.UUID(), nullable=False),
        sa.Column("role_id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["group_id"], ["iam.group.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["core.role.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("group_id", "role_id", name="uq_iam_group_role"),
        schema="iam",
    )
    op.create_index("ix_iam_group_role_group", "group_role", ["group_id"], schema="iam")
    op.create_index("ix_iam_group_role_role", "group_role", ["role_id"], schema="iam")

    # --- policy attachments ---------------------------------------------
    op.create_table(
        "role_policy",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("role_id", sa.UUID(), nullable=False),
        sa.Column("policy_id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["core.role.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["policy_id"], ["iam.policy.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("role_id", "policy_id", name="uq_iam_role_policy"),
        schema="iam",
    )
    op.create_index("ix_iam_role_policy_role", "role_policy", ["role_id"], schema="iam")
    op.create_index("ix_iam_role_policy_policy", "role_policy", ["policy_id"], schema="iam")

    op.create_table(
        "principal_policy",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("principal_id", sa.UUID(), nullable=False),
        sa.Column("principal_type", principal_type_enum, nullable=False,
                  server_default="user"),
        sa.Column("policy_id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["principal_id"], ["core.user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["policy_id"], ["iam.policy.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("principal_id", "policy_id", name="uq_iam_principal_policy"),
        schema="iam",
    )
    op.create_index("ix_iam_principal_policy_principal", "principal_policy",
                    ["principal_id"], schema="iam")
    op.create_index("ix_iam_principal_policy_policy", "principal_policy",
                    ["policy_id"], schema="iam")

    # --- authorization audit --------------------------------------------
    op.create_table(
        "authz_audit",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("evaluation_trace_id", sa.String(length=32), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=True),
        sa.Column("principal_id", sa.UUID(), nullable=True),
        sa.Column("principal_type", principal_type_enum, nullable=False,
                  server_default="user"),
        sa.Column("action", sa.String(length=120), nullable=False),
        sa.Column("resource", sa.String(length=400), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("decision_type", decision_type_enum, nullable=False),
        sa.Column("matched_policy_ids", sa.JSON(), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("matched_statement_sids", sa.JSON(), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("failed_conditions", sa.JSON(), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("boundary_id", sa.UUID(), nullable=True),
        sa.Column("context_json", sa.JSON(), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["boundary_id"], ["iam.policy.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("evaluation_trace_id", name="uq_iam_authz_audit_trace"),
        schema="iam",
    )
    op.create_index("ix_iam_authz_audit_tenant_time", "authz_audit",
                    ["tenant_id", "created_at"], schema="iam")
    op.create_index("ix_iam_authz_audit_principal_action", "authz_audit",
                    ["tenant_id", "principal_id", "action", "created_at"],
                    schema="iam")
    op.create_index("ix_iam_authz_audit_decision", "authz_audit",
                    ["tenant_id", "decision_type"], schema="iam")

    # --- core.role extensions -------------------------------------------
    op.add_column("role",
                  sa.Column("boundary_policy_id", sa.UUID(), nullable=True),
                  schema="core")
    op.create_foreign_key(
        "fk_core_role_boundary_policy", "role", "policy",
        ["boundary_policy_id"], ["id"],
        ondelete="SET NULL", source_schema="core", referent_schema="iam",
    )
    op.add_column("role",
                  sa.Column("is_system", sa.Boolean(), nullable=False,
                            server_default=sa.text("false")),
                  schema="core")

    # --- RLS on tenant-scoped IAM tables --------------------------------
    # platform policies (tenant_id NULL) are visible cross-tenant; the
    # RLS policy lets them through alongside the current-tenant rows.
    op.execute(sa.text(
        """
        ALTER TABLE iam.policy ENABLE ROW LEVEL SECURITY;
        CREATE POLICY policy_rls ON iam.policy
            USING (tenant_id IS NULL OR
                   tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id IS NULL OR
                        tenant_id::text = current_setting('app.tenant_id', true));
        """
    ))
    for table in ("policy_version",):
        # policy_version inherits its tenant scope from policy.id; we
        # leave RLS disabled here and rely on the FK + joins from app
        # code which always filter by policy_id within tenant scope.
        pass
    for table in ("group", "user_group", "group_role",
                  "role_policy", "principal_policy"):
        op.execute(sa.text(
            f"""
            ALTER TABLE iam.{table} ENABLE ROW LEVEL SECURITY;
            CREATE POLICY {table}_rls ON iam.{table}
                USING (tenant_id::text = current_setting('app.tenant_id', true))
                WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
            """
        ))
    # authz_audit allows reads when tenant matches OR tenant is NULL
    # (platform actions). Inserts come from the app layer which sets
    # the tenant correctly; we keep a lenient WITH CHECK to avoid
    # breaking the audit writer when the GUC is unset (the writer
    # disables RLS via the same connection's role).
    op.execute(sa.text(
        """
        ALTER TABLE iam.authz_audit ENABLE ROW LEVEL SECURITY;
        CREATE POLICY authz_audit_rls ON iam.authz_audit
            USING (tenant_id IS NULL OR
                   tenant_id::text = current_setting('app.tenant_id', true));
        """
    ))

    # --- Seed system policies (platform-scoped, tenant_id NULL) ---------
    import hashlib
    import json
    for entry in _SYSTEM_POLICIES:
        # Insert the policy row.
        policy_id_row = bind.execute(
            sa.text(
                """
                INSERT INTO iam.policy
                    (id, tenant_id, name, description, policy_type, status,
                     is_system, created_at, updated_at)
                VALUES
                    (gen_random_uuid(), NULL, :name, :description, :ptype,
                     'active', TRUE, NOW(), NOW())
                ON CONFLICT (tenant_id, name) DO NOTHING
                RETURNING id
                """
            ),
            {"name": entry["name"], "description": entry["description"],
             "ptype": entry["policy_type"]},
        ).fetchone()
        if policy_id_row is None:
            # Already seeded — look it up.
            policy_id_row = bind.execute(
                sa.text(
                    "SELECT id FROM iam.policy WHERE tenant_id IS NULL "
                    "AND name = :name"
                ),
                {"name": entry["name"]},
            ).fetchone()
        policy_id = policy_id_row[0]

        # Insert the version row.
        doc_json = json.dumps(entry["document"], sort_keys=True)
        checksum = hashlib.sha256(doc_json.encode("utf-8")).hexdigest()[:32]
        version_row = bind.execute(
            sa.text(
                """
                INSERT INTO iam.policy_version
                    (id, policy_id, version_label, document_json,
                     checksum, published_at, created_at, updated_at)
                VALUES
                    (gen_random_uuid(), :pid, 'v1', CAST(:doc AS JSON),
                     :sum, NOW(), NOW(), NOW())
                ON CONFLICT (policy_id, version_label) DO NOTHING
                RETURNING id
                """
            ),
            {"pid": policy_id, "doc": doc_json, "sum": checksum},
        ).fetchone()
        if version_row is not None:
            bind.execute(
                sa.text(
                    "UPDATE iam.policy SET current_version_id = :vid "
                    "WHERE id = :pid"
                ),
                {"vid": version_row[0], "pid": policy_id},
            )

    # --- Seed system roles per existing tenant + attach policies --------
    # Each tenant gets its own row in core.role for each system role.
    # That keeps RLS happy (core.role is tenant-scoped) and lets the
    # tenant admin attach extra policies later. The boundary FK points
    # at the platform-scoped boundary policy.
    tenant_ids = bind.execute(sa.text("SELECT id FROM core.tenant")).all()
    for (tid,) in tenant_ids:
        bind.execute(
            sa.text("SELECT set_config('app.tenant_id', :tid, true)"),
            {"tid": str(tid)},
        )
        for code, role_name, policy_names, boundary_name in _SYSTEM_ROLES:
            # Resolve boundary policy id (if any).
            boundary_id = None
            if boundary_name:
                row = bind.execute(
                    sa.text("SELECT id FROM iam.policy WHERE tenant_id IS NULL "
                            "AND name = :name"),
                    {"name": boundary_name},
                ).fetchone()
                boundary_id = row[0] if row else None

            # Create the role row for this tenant.
            role_row = bind.execute(
                sa.text(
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
                {"tid": str(tid), "code": code, "name": role_name,
                 "boundary": str(boundary_id) if boundary_id else None},
            ).fetchone()
            role_id = role_row[0]

            # Attach the listed policies.
            for pname in policy_names:
                pol_row = bind.execute(
                    sa.text("SELECT id FROM iam.policy WHERE tenant_id IS NULL "
                            "AND name = :name"),
                    {"name": pname},
                ).fetchone()
                if pol_row is None:
                    continue
                bind.execute(
                    sa.text(
                        """
                        INSERT INTO iam.role_policy
                            (id, tenant_id, role_id, policy_id)
                        VALUES (gen_random_uuid(), :tid, :rid, :pid)
                        ON CONFLICT (role_id, policy_id) DO NOTHING
                        """
                    ),
                    {"tid": str(tid), "rid": str(role_id),
                     "pid": str(pol_row[0])},
                )


def downgrade() -> None:
    bind = op.get_bind()

    # Remove role extensions
    op.drop_constraint("fk_core_role_boundary_policy", "role",
                       schema="core", type_="foreignkey")
    op.drop_column("role", "boundary_policy_id", schema="core")
    op.drop_column("role", "is_system", schema="core")

    # Drop tenant-scoped tables (RLS policies cascade with the drops)
    for table in ("authz_audit", "principal_policy", "role_policy",
                  "group_role", "user_group", "group",
                  "policy_version", "policy"):
        op.execute(sa.text(f"DROP TABLE IF EXISTS iam.{table} CASCADE"))

    sa.Enum(name="iam_decision_type").drop(bind, checkfirst=True)
    sa.Enum(name="iam_principal_type").drop(bind, checkfirst=True)
    sa.Enum(name="iam_policy_status").drop(bind, checkfirst=True)
    sa.Enum(name="iam_policy_type").drop(bind, checkfirst=True)

    op.execute(sa.text("DROP SCHEMA IF EXISTS iam CASCADE"))
