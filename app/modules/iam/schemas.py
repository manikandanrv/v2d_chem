"""Pydantic DTOs for the IAM kernel endpoints."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


# ---------------------------------------------------------------------------
# Authorize / simulate
# ---------------------------------------------------------------------------


class AuthorizeIn(_Base):
    """Body for POST /iam/authorize.

    ``principalId`` is optional — when omitted, the evaluator uses the
    authenticated caller from the JWT. ``tenantId`` likewise defaults
    to the caller's tenant when omitted; specifying a different tenant
    is allowed only for platform-scoped principals (the evaluator
    enforces this via guardrails)."""

    principalId: UUID | None = None
    principalType: str = Field(default="user", pattern=r"^(user|service|support|break-glass)$")
    tenantId: UUID | None = None
    action: str
    resource: str
    resourceAttributes: dict = Field(default_factory=dict)
    context: dict = Field(default_factory=dict)


class MatchedStatementOut(_Base):
    policy_id: str
    policy_name: str
    sid: str | None
    effect: str
    failed_conditions: list[str] = Field(default_factory=list)


class AuthorizeOut(_Base):
    allowed: bool
    decision: str
    reason: str
    matchedStatements: list[MatchedStatementOut]
    evaluationTraceId: str
    latencyMs: int


class SimulateOut(AuthorizeOut):
    """Verbose simulate output adds the resolved context that was used
    so the operator can confirm which keys the evaluator saw."""
    context: dict


# ---------------------------------------------------------------------------
# Action catalog
# ---------------------------------------------------------------------------


class ActionOut(_Base):
    action: str
    category: str
    mfa: bool
    description: str


class ActionsListOut(_Base):
    services: list[str]
    actions: list[ActionOut]


# ---------------------------------------------------------------------------
# Policy CRUD (Phase IAM-2 lands the write paths; we ship the schemas
# now so the GET endpoints below can return typed responses)
# ---------------------------------------------------------------------------


class PolicyOut(_Base):
    id: UUID
    tenant_id: UUID | None
    name: str
    description: str | None
    policy_type: str
    status: str
    current_version_id: UUID | None
    is_system: bool
    created_at: datetime
    updated_at: datetime


class PolicyVersionOut(_Base):
    id: UUID
    policy_id: UUID
    version_label: str
    document_json: dict
    checksum: str
    published_at: datetime | None
    created_at: datetime


# ---------------------------------------------------------------------------
# Validation (cheap precheck of a policy document)
# ---------------------------------------------------------------------------


class ValidatePolicyIn(_Base):
    document: dict
    tenant_id: UUID | None = None
    is_platform: bool = False


class ValidatePolicyOut(_Base):
    valid: bool
    error: str | None = None
    statementCount: int | None = None


# ---------------------------------------------------------------------------
# IAM-2: Tenant admin CRUD shapes
# ---------------------------------------------------------------------------


# --- Users --------------------------------------------------------------


class UserOut(_Base):
    id: UUID
    tenant_id: UUID
    email: str
    full_name: str
    is_active: bool
    is_superuser: bool
    preferred_locale: str
    has_pin: bool = False  # whether a mobile-login PIN is set


class UserCreateIn(_Base):
    email: str = Field(min_length=3, max_length=320)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=12, max_length=128)
    is_active: bool = True
    is_superuser: bool = False
    initial_role_codes: list[str] = Field(default_factory=list)


class UserPatchIn(_Base):
    email: str | None = None
    full_name: str | None = None
    preferred_locale: str | None = None
    is_active: bool | None = None


class ResetPasswordIn(_Base):
    new_password: str = Field(min_length=12, max_length=128)


class SetPinIn(_Base):
    # 4–8 digit numeric PIN for shop-floor mobile login. Pass null/empty
    # to clear an existing PIN (revokes the operator's PIN login).
    pin: str | None = Field(default=None, max_length=8)


class AssignRoleIn(_Base):
    role_id: UUID


# --- Groups -------------------------------------------------------------


class GroupOut(_Base):
    id: UUID
    tenant_id: UUID
    name: str
    description: str | None
    is_active: bool


class GroupCreateIn(_Base):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None


class GroupPatchIn(_Base):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None


class GroupMemberIn(_Base):
    user_id: UUID


# --- Roles --------------------------------------------------------------


class RoleOut(_Base):
    id: UUID
    tenant_id: UUID
    code: str
    name: str
    permissions: list
    is_system: bool
    boundary_policy_id: UUID | None


class RoleCreateIn(_Base):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    boundary_policy_id: UUID | None = None


class RolePatchIn(_Base):
    code: str | None = None
    name: str | None = None
    boundary_policy_id: UUID | None = None


class AttachPolicyIn(_Base):
    policy_id: UUID


# --- Policies (custom) --------------------------------------------------


class PolicyCreateIn(_Base):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    policy_type: str = Field(
        default="managed", pattern=r"^(managed|inline|boundary)$",
    )
    document: dict


class PolicyPatchIn(_Base):
    name: str | None = None
    description: str | None = None
    status: str | None = Field(default=None, pattern=r"^(draft|active|archived)$")


class PublishPolicyVersionIn(_Base):
    document: dict
    version_label: str | None = None


# --- Audit --------------------------------------------------------------


class WhoamiOut(_Base):
    """Self-description payload returned by ``GET /iam/whoami``. Used
    by the web shell to decide which admin / platform navigation
    items to render. Every authenticated user can call this; no gate
    needed because it only describes the caller's own identity."""

    user_id: UUID
    tenant_id: UUID
    email: str
    full_name: str
    is_active: bool
    role_codes: list[str]
    is_platform_admin: bool
    is_tenant_admin: bool


class AuthzAuditOut(_Base):
    id: UUID
    evaluation_trace_id: str
    tenant_id: UUID | None
    principal_id: UUID | None
    principal_type: str
    action: str
    resource: str
    allowed: bool
    decision_type: str
    matched_policy_ids: list
    matched_statement_sids: list
    failed_conditions: list
    boundary_id: UUID | None
    context_json: dict
    latency_ms: int | None
    created_at: datetime
