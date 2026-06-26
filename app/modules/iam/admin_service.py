"""Tenant administration service.

Business logic behind the ``/iam/users``, ``/iam/groups``, ``/iam/roles``,
``/iam/policies`` admin endpoints. The router layer handles HTTP + IAM
gating; this layer:

  · validates inputs (system-role/policy protection, cross-tenant
    references, password policy)
  · performs the DB mutation
  · raises domain-specific exceptions the router maps to status codes

Conventions:

  · Callers must already hold tenant-RLS context via
    ``get_scoped_session``. The service does not call ``set_config``
    on its own.
  · Every mutation flushes within the caller's transaction and lets
    the router decide when to commit (most paths commit right away).
  · System (``is_system=True``) rows are read-only to tenant admins;
    the router-level ``require_action`` only blocks unauthorised
    callers — the service-level checks are belt-and-suspenders that
    survive a misconfigured policy.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from uuid import UUID, uuid4

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.core.security import hash_password, hash_pin
from app.modules.base.service import DuplicateError, NotFoundError
from app.modules.core_.models import Role, User, UserRole
from app.modules.iam import models as M
from app.modules.iam import policy as policy_mod


class SystemEntityProtected(ValueError):
    """Raised when a caller tries to mutate a system-owned role/policy."""


class PrivilegeEscalationBlocked(ValueError):
    """Raised when a caller tries to grant a role/policy that exceeds
    their own effective capability. Maps to HTTP 403 at the router."""


# Roles that are platform-reserved: only a principal who already
# holds the platform role can assign / revoke it. Tenant admins
# cannot elevate themselves (or anyone else) to platform admin.
_PLATFORM_RESERVED_ROLE_CODES = frozenset({"PLATFORM_SUPER_ADMIN"})


def _caller_has_role(
    session: Session, *, tenant_id: UUID, caller_user_id: UUID | None,
    role_code: str,
) -> bool:
    """Whether the caller currently holds ``role_code`` in the tenant.
    Used by the privilege-escalation guard so platform roles can only
    be granted by existing platform principals."""
    if caller_user_id is None:
        return False
    row = session.execute(
        select(UserRole)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.user_id == caller_user_id,
            Role.tenant_id == tenant_id,
            Role.code == role_code,
        )
    ).first()
    return row is not None


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


def create_user(
    session: Session,
    *,
    tenant_id: UUID,
    email: str,
    full_name: str,
    password: str,
    is_active: bool = True,
    is_superuser: bool = False,
    initial_role_codes: list[str] | None = None,
    caller_user_id: UUID | None = None,
) -> User:
    """Create a tenant user. Optionally attaches a starter set of
    roles by code (looked up within the same tenant). Platform-
    reserved roles in ``initial_role_codes`` are rejected unless the
    caller already holds them."""
    if len(password) < 12:
        raise ValueError("password must be at least 12 characters")
    if password.lower() == email.lower():
        raise ValueError("password cannot equal email")

    # Check role-elevation before creating the user — surfaces an
    # immediate 403 rather than a half-created principal.
    for code in (initial_role_codes or []):
        if code in _PLATFORM_RESERVED_ROLE_CODES and not _caller_has_role(
            session, tenant_id=tenant_id,
            caller_user_id=caller_user_id, role_code=code,
        ):
            raise PrivilegeEscalationBlocked(
                f"role {code!r} is platform-reserved; only an existing "
                "holder of that role can grant it"
            )

    user = User(
        tenant_id=tenant_id,
        email=email.lower().strip(),
        full_name=full_name,
        password_hash=hash_password(password),
        is_active=is_active,
        is_superuser=is_superuser,
    )
    session.add(user)
    session.flush()

    for code in (initial_role_codes or []):
        role = session.execute(
            select(Role).where(Role.tenant_id == tenant_id, Role.code == code)
        ).scalar_one_or_none()
        if role is None:
            continue
        session.add(UserRole(
            tenant_id=tenant_id, user_id=user.id, role_id=role.id,
        ))
    session.flush()
    return user


def update_user(
    session: Session, *, tenant_id: UUID, user_id: UUID, payload: dict,
) -> User:
    user = session.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise NotFoundError("User not found")
    editable = frozenset({"email", "full_name", "preferred_locale", "is_active"})
    for k, v in payload.items():
        if k in editable:
            setattr(user, k, v.lower().strip() if k == "email" and isinstance(v, str) else v)
    session.flush()
    return user


def disable_user(session: Session, *, tenant_id: UUID, user_id: UUID) -> User:
    user = session.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise NotFoundError("User not found")
    user.is_active = False
    session.flush()
    return user


def reset_password(
    session: Session, *, tenant_id: UUID, user_id: UUID, new_password: str,
) -> dict:
    """Admin-initiated password reset. Doesn't require the old
    password. Returns ``{rotated: True}`` on success — the new
    password is communicated out-of-band; we never echo it back."""
    if len(new_password) < 12:
        raise ValueError("password must be at least 12 characters")
    user = session.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise NotFoundError("User not found")
    user.password_hash = hash_password(new_password)
    session.flush()
    return {"rotated": True}


def set_pin(
    session: Session, *, tenant_id: UUID, user_id: UUID, new_pin: str | None,
) -> dict:
    """Admin-initiated mobile-login PIN set/clear. A 4–8 digit numeric
    PIN authenticates the operator on a paired handheld (alongside the
    device token). Passing ``None``/empty clears the PIN, revoking the
    operator's PIN login. The PIN is stored bcrypt-hashed; never echoed.
    Returns ``{pin_set: bool}``."""
    user = session.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise NotFoundError("User not found")
    pin = (new_pin or "").strip()
    if not pin:
        user.pin_hash = None
        session.flush()
        return {"pin_set": False}
    if not pin.isdigit() or not (4 <= len(pin) <= 8):
        raise ValueError("PIN must be 4 to 8 digits")
    user.pin_hash = hash_pin(pin)
    session.flush()
    return {"pin_set": True}


def assign_role_to_user(
    session: Session, *, tenant_id: UUID, user_id: UUID, role_id: UUID,
    caller_user_id: UUID | None = None,
) -> UserRole:
    user = session.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise NotFoundError("User not found")
    role = session.get(Role, role_id)
    if role is None or role.tenant_id != tenant_id:
        raise NotFoundError("Role not found in this tenant")
    # Privilege-escalation guard: platform-reserved roles can only be
    # granted by a principal who already holds the role themselves.
    # Catches the tenant-admin who finds the role row in the dropdown
    # and tries to promote themselves (or anyone else) to PLATFORM_SUPER_ADMIN.
    if role.is_system and role.code in _PLATFORM_RESERVED_ROLE_CODES:
        if not _caller_has_role(
            session, tenant_id=tenant_id,
            caller_user_id=caller_user_id, role_code=role.code,
        ):
            raise PrivilegeEscalationBlocked(
                f"role {role.code!r} is platform-reserved; only an "
                "existing holder of that role can grant it"
            )
    existing = session.execute(
        select(UserRole).where(
            UserRole.user_id == user_id, UserRole.role_id == role_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    link = UserRole(tenant_id=tenant_id, user_id=user_id, role_id=role_id)
    session.add(link)
    session.flush()
    return link


def revoke_role_from_user(
    session: Session, *, tenant_id: UUID, user_id: UUID, role_id: UUID,
) -> None:
    user = session.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise NotFoundError("User not found")
    row = session.execute(
        select(UserRole).where(
            UserRole.user_id == user_id, UserRole.role_id == role_id,
        )
    ).scalar_one_or_none()
    if row is None:
        return
    session.delete(row)
    session.flush()


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------


def create_group(
    session: Session, *, tenant_id: UUID,
    name: str, description: str | None = None,
) -> M.Group:
    grp = M.Group(
        tenant_id=tenant_id, name=name, description=description, is_active=True,
    )
    session.add(grp)
    session.flush()
    return grp


def update_group(
    session: Session, *, tenant_id: UUID, group_id: UUID, payload: dict,
) -> M.Group:
    grp = session.get(M.Group, group_id)
    if grp is None or grp.tenant_id != tenant_id:
        raise NotFoundError("Group not found")
    for k in ("name", "description", "is_active"):
        if k in payload:
            setattr(grp, k, payload[k])
    session.flush()
    return grp


def delete_group(
    session: Session, *, tenant_id: UUID, group_id: UUID,
) -> None:
    grp = session.get(M.Group, group_id)
    if grp is None or grp.tenant_id != tenant_id:
        raise NotFoundError("Group not found")
    session.delete(grp)
    session.flush()


def add_user_to_group(
    session: Session, *, tenant_id: UUID, group_id: UUID, user_id: UUID,
) -> M.UserGroup:
    grp = session.get(M.Group, group_id)
    if grp is None or grp.tenant_id != tenant_id:
        raise NotFoundError("Group not found")
    user = session.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise NotFoundError("User not found")
    existing = session.execute(
        select(M.UserGroup).where(
            M.UserGroup.user_id == user_id, M.UserGroup.group_id == group_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    link = M.UserGroup(tenant_id=tenant_id, user_id=user_id, group_id=group_id)
    session.add(link)
    session.flush()
    return link


def remove_user_from_group(
    session: Session, *, tenant_id: UUID, group_id: UUID, user_id: UUID,
) -> None:
    row = session.execute(
        select(M.UserGroup).where(
            M.UserGroup.user_id == user_id, M.UserGroup.group_id == group_id,
        )
    ).scalar_one_or_none()
    if row is None:
        return
    session.delete(row)
    session.flush()


def assign_role_to_group(
    session: Session, *, tenant_id: UUID, group_id: UUID, role_id: UUID,
    caller_user_id: UUID | None = None,
) -> M.GroupRole:
    grp = session.get(M.Group, group_id)
    if grp is None or grp.tenant_id != tenant_id:
        raise NotFoundError("Group not found")
    role = session.get(Role, role_id)
    if role is None or role.tenant_id != tenant_id:
        raise NotFoundError("Role not found in this tenant")
    if role.is_system and role.code in _PLATFORM_RESERVED_ROLE_CODES:
        if not _caller_has_role(
            session, tenant_id=tenant_id,
            caller_user_id=caller_user_id, role_code=role.code,
        ):
            raise PrivilegeEscalationBlocked(
                f"role {role.code!r} is platform-reserved; only an "
                "existing holder of that role can grant it to a group"
            )
    existing = session.execute(
        select(M.GroupRole).where(
            M.GroupRole.group_id == group_id, M.GroupRole.role_id == role_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    link = M.GroupRole(tenant_id=tenant_id, group_id=group_id, role_id=role_id)
    session.add(link)
    session.flush()
    return link


def revoke_role_from_group(
    session: Session, *, tenant_id: UUID, group_id: UUID, role_id: UUID,
) -> None:
    row = session.execute(
        select(M.GroupRole).where(
            M.GroupRole.group_id == group_id, M.GroupRole.role_id == role_id,
        )
    ).scalar_one_or_none()
    if row is None:
        return
    session.delete(row)
    session.flush()


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------


def create_role(
    session: Session, *, tenant_id: UUID,
    code: str, name: str, description: str | None = None,
    boundary_policy_id: UUID | None = None,
) -> Role:
    if boundary_policy_id is not None:
        # Boundary must belong to this tenant or be platform-scoped.
        bp = session.get(M.Policy, boundary_policy_id)
        if bp is None:
            raise NotFoundError("Boundary policy not found")
        if bp.tenant_id is not None and bp.tenant_id != tenant_id:
            raise ValueError(
                "boundary policy must be tenant-scoped or platform-scoped"
            )
        if bp.policy_type != "boundary":
            raise ValueError(
                f"policy {bp.name!r} is type {bp.policy_type!r}, "
                "expected 'boundary'"
            )

    role = Role(
        tenant_id=tenant_id, code=code, name=name,
        permissions=[],
        is_system=False,
        boundary_policy_id=boundary_policy_id,
    )
    session.add(role)
    session.flush()
    return role


def update_role(
    session: Session, *, tenant_id: UUID, role_id: UUID, payload: dict,
) -> Role:
    role = session.get(Role, role_id)
    if role is None or role.tenant_id != tenant_id:
        raise NotFoundError("Role not found")
    if role.is_system:
        raise SystemEntityProtected(
            f"role {role.code!r} is a system role and cannot be edited"
        )
    for k in ("name", "code"):
        if k in payload:
            setattr(role, k, payload[k])
    if "boundary_policy_id" in payload:
        new_boundary = payload["boundary_policy_id"]
        if new_boundary is not None:
            bp = session.get(M.Policy, new_boundary)
            if bp is None:
                raise NotFoundError("Boundary policy not found")
            if bp.tenant_id is not None and bp.tenant_id != tenant_id:
                raise ValueError(
                    "boundary policy must be tenant-scoped or platform-scoped"
                )
            if bp.policy_type != "boundary":
                raise ValueError("policy must be of type 'boundary'")
        role.boundary_policy_id = new_boundary
    session.flush()
    return role


def delete_role(
    session: Session, *, tenant_id: UUID, role_id: UUID,
) -> None:
    role = session.get(Role, role_id)
    if role is None or role.tenant_id != tenant_id:
        raise NotFoundError("Role not found")
    if role.is_system:
        raise SystemEntityProtected(
            f"role {role.code!r} is a system role and cannot be deleted"
        )
    session.delete(role)
    session.flush()


def attach_policy_to_role(
    session: Session, *, tenant_id: UUID, role_id: UUID, policy_id: UUID,
) -> M.RolePolicy:
    role = session.get(Role, role_id)
    if role is None or role.tenant_id != tenant_id:
        raise NotFoundError("Role not found")
    if role.is_system:
        raise SystemEntityProtected(
            f"role {role.code!r} is a system role; attach policies via the "
            "tenant role you control"
        )
    policy = session.get(M.Policy, policy_id)
    if policy is None:
        raise NotFoundError("Policy not found")
    # Tenant-scoped policies must belong to this tenant; platform
    # policies (tenant_id IS NULL) are universally attachable.
    if policy.tenant_id is not None and policy.tenant_id != tenant_id:
        raise ValueError("policy belongs to a different tenant")

    existing = session.execute(
        select(M.RolePolicy).where(
            M.RolePolicy.role_id == role_id, M.RolePolicy.policy_id == policy_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    link = M.RolePolicy(
        tenant_id=tenant_id, role_id=role_id, policy_id=policy_id,
    )
    session.add(link)
    session.flush()
    return link


def detach_policy_from_role(
    session: Session, *, tenant_id: UUID, role_id: UUID, policy_id: UUID,
) -> None:
    role = session.get(Role, role_id)
    if role is None or role.tenant_id != tenant_id:
        raise NotFoundError("Role not found")
    if role.is_system:
        raise SystemEntityProtected(
            f"role {role.code!r} is a system role; detach not allowed"
        )
    row = session.execute(
        select(M.RolePolicy).where(
            M.RolePolicy.role_id == role_id, M.RolePolicy.policy_id == policy_id,
        )
    ).scalar_one_or_none()
    if row is None:
        return
    session.delete(row)
    session.flush()


# ---------------------------------------------------------------------------
# Policies (custom)
# ---------------------------------------------------------------------------


def create_policy(
    session: Session, *, tenant_id: UUID,
    name: str, description: str | None,
    document: dict, policy_type: str = "managed",
    created_by: UUID | None = None,
) -> M.Policy:
    """Create a tenant-scoped policy + the first version. Validates
    the document before writing — invalid docs raise PolicyError."""
    # Parse + validate. tenant-scoped check is built into policy.parse.
    parsed = policy_mod.parse(
        document, tenant_id=str(tenant_id), name=name, is_platform=False,
    )
    _ = parsed  # parsed for side-effect (validation); not stored

    policy = M.Policy(
        tenant_id=tenant_id, name=name, description=description,
        policy_type=policy_type, status="active",
        is_system=False, created_by=created_by,
    )
    session.add(policy)
    session.flush()

    version = _make_policy_version(
        session, policy_id=policy.id, document=document,
        published_by=created_by,
    )
    policy.current_version_id = version.id
    session.flush()
    return policy


def update_policy_metadata(
    session: Session, *, tenant_id: UUID, policy_id: UUID, payload: dict,
) -> M.Policy:
    """Edit metadata (name, description, status). Document changes go
    through ``publish_policy_version``."""
    pol = session.get(M.Policy, policy_id)
    if pol is None:
        raise NotFoundError("Policy not found")
    # Platform policies (tenant_id IS NULL) are visible to every
    # tenant but immutable; surface that with SystemEntityProtected
    # rather than NotFoundError so the UI can give a meaningful 409.
    if pol.is_system:
        raise SystemEntityProtected(
            f"policy {pol.name!r} is system-owned and cannot be edited"
        )
    if pol.tenant_id != tenant_id:
        raise NotFoundError("Policy not found")
    for k in ("name", "description", "status"):
        if k in payload:
            setattr(pol, k, payload[k])
    session.flush()
    return pol


def delete_policy(
    session: Session, *, tenant_id: UUID, policy_id: UUID,
) -> None:
    pol = session.get(M.Policy, policy_id)
    if pol is None:
        raise NotFoundError("Policy not found")
    if pol.is_system:
        raise SystemEntityProtected(
            f"policy {pol.name!r} is system-owned and cannot be deleted"
        )
    if pol.tenant_id != tenant_id:
        raise NotFoundError("Policy not found")
    session.delete(pol)
    session.flush()


def publish_policy_version(
    session: Session, *, tenant_id: UUID, policy_id: UUID,
    document: dict, published_by: UUID | None = None,
    version_label: str | None = None,
) -> M.PolicyVersion:
    """Publish a new immutable version of a policy + advance the
    pointer. Auto-labels versions ``v{n}`` based on existing count."""
    pol = session.get(M.Policy, policy_id)
    if pol is None:
        raise NotFoundError("Policy not found")
    if pol.is_system:
        raise SystemEntityProtected(
            f"policy {pol.name!r} is system-owned"
        )
    if pol.tenant_id != tenant_id:
        raise NotFoundError("Policy not found")
    # Validate the doc against the tenant scope.
    policy_mod.parse(
        document, tenant_id=str(tenant_id), name=pol.name, is_platform=False,
    )
    if version_label is None:
        count = session.execute(
            select(func.count(M.PolicyVersion.id))
            .where(M.PolicyVersion.policy_id == policy_id)
        ).scalar_one()
        version_label = f"v{count + 1}"
    version = _make_policy_version(
        session, policy_id=policy_id, document=document,
        version_label=version_label, published_by=published_by,
    )
    pol.current_version_id = version.id
    session.flush()
    return version


def _make_policy_version(
    session: Session, *,
    policy_id: UUID, document: dict,
    version_label: str = "v1", published_by: UUID | None = None,
) -> M.PolicyVersion:
    from datetime import datetime, timezone

    doc_json = json.dumps(document, sort_keys=True)
    checksum = hashlib.sha256(doc_json.encode("utf-8")).hexdigest()[:32]
    version = M.PolicyVersion(
        policy_id=policy_id,
        version_label=version_label,
        document_json=document,
        checksum=checksum,
        published_at=datetime.now(tz=timezone.utc),
        published_by=published_by,
    )
    session.add(version)
    session.flush()
    return version


# ---------------------------------------------------------------------------
# Audit reads
# ---------------------------------------------------------------------------


def list_audit_decisions(
    session: Session, *, tenant_id: UUID,
    principal_id: UUID | None = None,
    action: str | None = None,
    decision_type: str | None = None,
    limit: int = 100,
) -> list[M.AuthzAudit]:
    q = select(M.AuthzAudit).where(M.AuthzAudit.tenant_id == tenant_id)
    if principal_id is not None:
        q = q.where(M.AuthzAudit.principal_id == principal_id)
    if action is not None:
        q = q.where(M.AuthzAudit.action == action)
    if decision_type is not None:
        q = q.where(M.AuthzAudit.decision_type == decision_type)
    q = q.order_by(M.AuthzAudit.created_at.desc()).limit(min(limit, 1000))
    return list(session.execute(q).scalars().all())


def get_audit_decision(
    session: Session, *, tenant_id: UUID, trace_id: str,
) -> M.AuthzAudit:
    row = session.execute(
        select(M.AuthzAudit).where(
            M.AuthzAudit.tenant_id == tenant_id,
            M.AuthzAudit.evaluation_trace_id == trace_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Audit decision not found")
    return row
