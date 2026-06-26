"""IAM domain models.

Schema ``iam``:

- ``policy``         — header carrying the active document version pointer.
- ``policy_version`` — immutable document snapshots (``document_json``).
- ``boundary``       — permissions-boundary policies (a Policy with
                       ``policy_type='boundary'`` — same shape, separate
                       FK relationship from Role.boundary_id).
- ``group``          — tenant-scoped user grouping.
- ``user_group``     — m:n user ↔ group.
- ``group_role``     — m:n group ↔ role (reuses ``core.role``).
- ``role_policy``    — m:n role ↔ policy (managed policies attached
                       to a role).
- ``principal_policy``— direct policy attachment to a user (inline /
                        managed) — for the rare cases where a user
                        needs a policy not via a role.
- ``authz_audit``    — append-only decision log.

``core.role`` gains an optional ``boundary_policy_id`` FK so we can
cap delegated administration without introducing a separate boundary
table.

System policies (``platform.super-admin`` etc.) have
``tenant_id IS NULL`` and ``is_system=True`` — they live in the
platform pool and can't be edited by tenant admins.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal  # noqa: F401 — module imported for table validators
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


POLICY_TYPES = ("managed", "inline", "resource", "boundary", "guardrail")
POLICY_STATES = ("draft", "active", "archived")
PRINCIPAL_TYPES = ("user", "service", "support", "break-glass")
DECISION_TYPES = ("Allow", "ExplicitDeny", "ImplicitDeny", "Error")


# ---------------------------------------------------------------------------
# Policy + PolicyVersion
# ---------------------------------------------------------------------------


class Policy(Base, TimestampMixin):
    """A policy header. ``tenant_id`` NULL = platform-scoped (system
    policy). Tenant-scoped policies inherit RLS from ``app.tenant_id``.

    ``current_version_id`` points at the active ``PolicyVersion`` row;
    history lives in the versions table for audit + diff.
    """

    __tablename__ = "policy"
    __table_args__ = (
        # Within a tenant, policy names must be unique. NULL tenants
        # (platform policies) get their own uniqueness namespace via
        # the partial index below.
        UniqueConstraint("tenant_id", "name", name="uq_iam_policy_name"),
        Index("ix_iam_policy_tenant_type", "tenant_id", "policy_type"),
        Index("ix_iam_policy_system", "is_system"),
        {"schema": "iam"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # Platform-scoped policies have tenant_id IS NULL. Tenant-scoped
    # policies carry the tenant_id and are picked up by the RLS policy
    # at request time.
    tenant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.tenant.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    policy_type: Mapped[str] = mapped_column(
        SAEnum(*POLICY_TYPES, name="iam_policy_type"), nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*POLICY_STATES, name="iam_policy_status"),
        default="active", nullable=False,
    )
    current_version_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("iam.policy_version.id", ondelete="SET NULL", use_alter=True)
    )
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )


class PolicyVersion(Base, TimestampMixin):
    """Immutable snapshot of a policy document. Edits create a new
    version + flip ``Policy.current_version_id``."""

    __tablename__ = "policy_version"
    __table_args__ = (
        UniqueConstraint("policy_id", "version_label", name="uq_iam_policy_version_label"),
        Index("ix_iam_policy_version_policy", "policy_id"),
        {"schema": "iam"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    policy_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("iam.policy.id", ondelete="CASCADE"), nullable=False
    )
    version_label: Mapped[str] = mapped_column(String(32), nullable=False)
    document_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )


# ---------------------------------------------------------------------------
# Groups + memberships
# ---------------------------------------------------------------------------


class Group(Base, TenantMixin, TimestampMixin):
    """Tenant-scoped collection of users. Groups carry roles via
    ``group_role``; a user's effective roles are (direct user_roles ∪
    roles inherited from each group they belong to)."""

    __tablename__ = "group"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_iam_group_name"),
        Index("ix_iam_group_tenant", "tenant_id"),
        {"schema": "iam"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class UserGroup(Base, TenantMixin):
    __tablename__ = "user_group"
    __table_args__ = (
        UniqueConstraint("user_id", "group_id", name="uq_iam_user_group"),
        Index("ix_iam_user_group_user", "user_id"),
        Index("ix_iam_user_group_group", "group_id"),
        {"schema": "iam"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="CASCADE"), nullable=False
    )
    group_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("iam.group.id", ondelete="CASCADE"), nullable=False
    )


class GroupRole(Base, TenantMixin):
    __tablename__ = "group_role"
    __table_args__ = (
        UniqueConstraint("group_id", "role_id", name="uq_iam_group_role"),
        Index("ix_iam_group_role_group", "group_id"),
        Index("ix_iam_group_role_role", "role_id"),
        {"schema": "iam"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    group_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("iam.group.id", ondelete="CASCADE"), nullable=False
    )
    role_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.role.id", ondelete="CASCADE"), nullable=False
    )


# ---------------------------------------------------------------------------
# Policy attachments
# ---------------------------------------------------------------------------


class RolePolicy(Base, TenantMixin):
    """``core.role`` ↔ ``iam.policy``. Roles inherit the union of every
    attached policy's statements."""

    __tablename__ = "role_policy"
    __table_args__ = (
        UniqueConstraint("role_id", "policy_id", name="uq_iam_role_policy"),
        Index("ix_iam_role_policy_role", "role_id"),
        Index("ix_iam_role_policy_policy", "policy_id"),
        {"schema": "iam"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    role_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.role.id", ondelete="CASCADE"), nullable=False
    )
    policy_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("iam.policy.id", ondelete="CASCADE"), nullable=False
    )


class PrincipalPolicy(Base, TenantMixin):
    """Direct user → policy attachment. Reserved for exceptions; most
    permissions should flow through roles."""

    __tablename__ = "principal_policy"
    __table_args__ = (
        UniqueConstraint("principal_id", "policy_id", name="uq_iam_principal_policy"),
        Index("ix_iam_principal_policy_principal", "principal_id"),
        Index("ix_iam_principal_policy_policy", "policy_id"),
        {"schema": "iam"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    principal_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="CASCADE"), nullable=False
    )
    principal_type: Mapped[str] = mapped_column(
        SAEnum(*PRINCIPAL_TYPES, name="iam_principal_type"),
        default="user", nullable=False,
    )
    policy_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("iam.policy.id", ondelete="CASCADE"), nullable=False
    )


# ---------------------------------------------------------------------------
# Authorization audit
# ---------------------------------------------------------------------------


class AuthzAudit(Base):
    """One row per ``authorize()`` decision. Append-only by convention
    (no UPDATE/DELETE in business code). Tenant-scoped via the GUC
    so a tenant can read its own decisions but not another's.

    Heavy write surface — partitioning by created_at is on the roadmap
    once volume justifies it.
    """

    __tablename__ = "authz_audit"
    __table_args__ = (
        Index("ix_iam_authz_audit_tenant_time", "tenant_id", "created_at"),
        Index(
            "ix_iam_authz_audit_principal_action",
            "tenant_id", "principal_id", "action", "created_at",
        ),
        Index("ix_iam_authz_audit_decision", "tenant_id", "decision_type"),
        {"schema": "iam"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    evaluation_trace_id: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    tenant_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    principal_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    principal_type: Mapped[str] = mapped_column(
        SAEnum(*PRINCIPAL_TYPES, name="iam_principal_type", create_type=False),
        default="user", nullable=False,
    )
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    resource: Mapped[str] = mapped_column(String(400), nullable=False)
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    decision_type: Mapped[str] = mapped_column(
        SAEnum(*DECISION_TYPES, name="iam_decision_type"), nullable=False,
    )
    matched_policy_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    matched_statement_sids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    failed_conditions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    boundary_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("iam.policy.id", ondelete="SET NULL")
    )
    context_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
