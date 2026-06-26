"""IAM-2 — Tenant admin CRUD endpoints.

Every write path is gated by ``require_action`` so the IAM evaluator
(IAM-1) is now actually doing work. The caller's TENANT_ADMIN or
TENANT_SECURITY_ADMIN role must carry the matching ``admin:*`` action;
without it the route 403s with a structured envelope.

Read paths use the same evaluator but pass lighter ``.read`` / ``.list``
actions. Tenants without IAM-2 capability (no admin role attached) can
still hit ``GET /iam/users/{self}`` via the ``tenant.user`` policy
(``v2d:resource.ownerId == v2d:user.id``).
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from app.deps import get_scoped_session
from app.modules.base.service import NotFoundError
from app.modules.core_.models import Role, User, UserRole
from app.modules.iam import admin_service as adm
from app.modules.iam import models as M
from app.modules.iam import policy as policy_mod
from app.modules.iam import schemas as S
from app.modules.iam.decorators import build_admin_arn, require_action


router = APIRouter(prefix="/api/v1/iam")


# Resource builders — the path-param id (when present) becomes the
# resource id. For collection-level operations we use the wildcard
# ``*`` resource so a policy can grant ``v2d:admin:*:{tenant}:user/*``.

def _user_arn(req, principal):
    uid = req.path_params.get("user_id", "*")
    return build_admin_arn(principal.tenant_id, "user", uid)


def _group_arn(req, principal):
    gid = req.path_params.get("group_id", "*")
    return build_admin_arn(principal.tenant_id, "group", gid)


def _role_arn(req, principal):
    rid = req.path_params.get("role_id", "*")
    return build_admin_arn(principal.tenant_id, "role", rid)


def _policy_arn(req, principal):
    pid = req.path_params.get("policy_id", "*")
    return build_admin_arn(principal.tenant_id, "policy", pid)


def _audit_arn(req, principal):
    return build_admin_arn(principal.tenant_id, "audit", "*")


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


@router.get(
    "/users", response_model=list[S.UserOut], tags=["iam.users"],
    dependencies=[require_action("admin:user.list", _user_arn)],
)
def list_users(scope=Depends(get_scoped_session)):
    db, principal = scope
    rows = db.execute(
        select(User).where(User.tenant_id == principal.tenant_id)
        .order_by(User.email)
    ).scalars().all()
    return list(rows)


@router.post(
    "/users", response_model=S.UserOut, status_code=201, tags=["iam.users"],
    dependencies=[require_action("admin:user.create", _user_arn)],
)
def create_user(body: S.UserCreateIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        user = adm.create_user(
            db, tenant_id=principal.tenant_id,
            email=body.email, full_name=body.full_name,
            password=body.password,
            is_active=body.is_active, is_superuser=body.is_superuser,
            initial_role_codes=body.initial_role_codes,
            caller_user_id=principal.user_id,
        )
        db.commit()
    except adm.PrivilegeEscalationBlocked as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return user


@router.get(
    "/users/{user_id}", response_model=S.UserOut, tags=["iam.users"],
    dependencies=[require_action("admin:user.read", _user_arn)],
)
def get_user(user_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    user = db.get(User, user_id)
    if user is None or user.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.patch(
    "/users/{user_id}", response_model=S.UserOut, tags=["iam.users"],
    dependencies=[require_action("admin:user.update", _user_arn)],
)
def update_user(
    user_id: UUID, body: S.UserPatchIn, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        user = adm.update_user(
            db, tenant_id=principal.tenant_id, user_id=user_id,
            payload=body.model_dump(exclude_unset=True),
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return user


@router.post(
    "/users/{user_id}/disable", response_model=S.UserOut, tags=["iam.users"],
    dependencies=[require_action("admin:user.disable", _user_arn)],
)
def disable_user(user_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        user = adm.disable_user(
            db, tenant_id=principal.tenant_id, user_id=user_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return user


@router.post(
    "/users/{user_id}/reset-password", tags=["iam.users"],
    dependencies=[require_action("admin:user.reset-password", _user_arn)],
)
def reset_password(
    user_id: UUID, body: S.ResetPasswordIn, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        out = adm.reset_password(
            db, tenant_id=principal.tenant_id, user_id=user_id,
            new_password=body.new_password,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return out


@router.post(
    "/users/{user_id}/set-pin", tags=["iam.users"],
    dependencies=[require_action("admin:user.set-pin", _user_arn)],
)
def set_pin(
    user_id: UUID, body: S.SetPinIn, scope=Depends(get_scoped_session),
):
    """Set (or clear) a user's 4–8 digit mobile-login PIN. The operator
    uses it on a paired handheld via ``POST /auth/operator-login``."""
    db, principal = scope
    try:
        out = adm.set_pin(
            db, tenant_id=principal.tenant_id, user_id=user_id, new_pin=body.pin,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return out


@router.post(
    "/users/{user_id}/assign-role", status_code=201, tags=["iam.users"],
    dependencies=[require_action("admin:user.assign-role", _user_arn)],
)
def assign_role(
    user_id: UUID, body: S.AssignRoleIn, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        adm.assign_role_to_user(
            db, tenant_id=principal.tenant_id,
            user_id=user_id, role_id=body.role_id,
            caller_user_id=principal.user_id,
        )
        db.commit()
    except adm.PrivilegeEscalationBlocked as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"assigned": True}


@router.delete(
    "/users/{user_id}/roles/{role_id}", status_code=204, tags=["iam.users"],
    dependencies=[require_action("admin:user.assign-role", _user_arn)],
)
def revoke_role(
    user_id: UUID, role_id: UUID, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        adm.revoke_role_from_user(
            db, tenant_id=principal.tenant_id,
            user_id=user_id, role_id=role_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return None


@router.get(
    "/users/{user_id}/roles", response_model=list[S.RoleOut], tags=["iam.users"],
    dependencies=[require_action("admin:user.read", _user_arn)],
)
def list_user_roles(user_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    user = db.get(User, user_id)
    if user is None or user.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="User not found")
    rows = db.execute(
        select(Role)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
        .order_by(Role.code)
    ).scalars().all()
    return list(rows)


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------


@router.get(
    "/groups", response_model=list[S.GroupOut], tags=["iam.groups"],
    dependencies=[require_action("admin:group.list", _group_arn)],
)
def list_groups(scope=Depends(get_scoped_session)):
    db, principal = scope
    rows = db.execute(
        select(M.Group).where(M.Group.tenant_id == principal.tenant_id)
        .order_by(M.Group.name)
    ).scalars().all()
    return list(rows)


@router.post(
    "/groups", response_model=S.GroupOut, status_code=201, tags=["iam.groups"],
    dependencies=[require_action("admin:group.create", _group_arn)],
)
def create_group(body: S.GroupCreateIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    grp = adm.create_group(
        db, tenant_id=principal.tenant_id,
        name=body.name, description=body.description,
    )
    db.commit()
    return grp


@router.get(
    "/groups/{group_id}", response_model=S.GroupOut, tags=["iam.groups"],
    dependencies=[require_action("admin:group.read", _group_arn)],
)
def get_group(group_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    grp = db.get(M.Group, group_id)
    if grp is None or grp.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="Group not found")
    return grp


@router.patch(
    "/groups/{group_id}", response_model=S.GroupOut, tags=["iam.groups"],
    dependencies=[require_action("admin:group.update", _group_arn)],
)
def update_group(
    group_id: UUID, body: S.GroupPatchIn, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        grp = adm.update_group(
            db, tenant_id=principal.tenant_id, group_id=group_id,
            payload=body.model_dump(exclude_unset=True),
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return grp


@router.delete(
    "/groups/{group_id}", status_code=204, tags=["iam.groups"],
    dependencies=[require_action("admin:group.delete", _group_arn)],
)
def delete_group(group_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        adm.delete_group(
            db, tenant_id=principal.tenant_id, group_id=group_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return None


@router.post(
    "/groups/{group_id}/members", status_code=201, tags=["iam.groups"],
    dependencies=[require_action("admin:group.manage-members", _group_arn)],
)
def add_member(
    group_id: UUID, body: S.GroupMemberIn, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        adm.add_user_to_group(
            db, tenant_id=principal.tenant_id,
            group_id=group_id, user_id=body.user_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"added": True}


@router.delete(
    "/groups/{group_id}/members/{user_id}",
    status_code=204, tags=["iam.groups"],
    dependencies=[require_action("admin:group.manage-members", _group_arn)],
)
def remove_member(
    group_id: UUID, user_id: UUID, scope=Depends(get_scoped_session),
):
    db, principal = scope
    adm.remove_user_from_group(
        db, tenant_id=principal.tenant_id,
        group_id=group_id, user_id=user_id,
    )
    db.commit()
    return None


@router.post(
    "/groups/{group_id}/assign-role", status_code=201, tags=["iam.groups"],
    dependencies=[require_action("admin:group.manage-members", _group_arn)],
)
def assign_role_to_group(
    group_id: UUID, body: S.AssignRoleIn, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        adm.assign_role_to_group(
            db, tenant_id=principal.tenant_id,
            group_id=group_id, role_id=body.role_id,
            caller_user_id=principal.user_id,
        )
        db.commit()
    except adm.PrivilegeEscalationBlocked as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"assigned": True}


@router.delete(
    "/groups/{group_id}/roles/{role_id}",
    status_code=204, tags=["iam.groups"],
    dependencies=[require_action("admin:group.manage-members", _group_arn)],
)
def revoke_role_from_group(
    group_id: UUID, role_id: UUID, scope=Depends(get_scoped_session),
):
    db, principal = scope
    adm.revoke_role_from_group(
        db, tenant_id=principal.tenant_id,
        group_id=group_id, role_id=role_id,
    )
    db.commit()
    return None


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------


@router.get(
    "/roles", response_model=list[S.RoleOut], tags=["iam.roles"],
    dependencies=[require_action("admin:role.list", _role_arn)],
)
def list_roles(scope=Depends(get_scoped_session)):
    db, principal = scope
    rows = db.execute(
        select(Role).where(Role.tenant_id == principal.tenant_id)
        .order_by(Role.is_system.desc(), Role.code)
    ).scalars().all()
    return list(rows)


@router.post(
    "/roles", response_model=S.RoleOut, status_code=201, tags=["iam.roles"],
    dependencies=[require_action("admin:role.create", _role_arn)],
)
def create_role(body: S.RoleCreateIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        role = adm.create_role(
            db, tenant_id=principal.tenant_id,
            code=body.code, name=body.name,
            description=body.description,
            boundary_policy_id=body.boundary_policy_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return role


@router.get(
    "/roles/{role_id}", response_model=S.RoleOut, tags=["iam.roles"],
    dependencies=[require_action("admin:role.read", _role_arn)],
)
def get_role(role_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    role = db.get(Role, role_id)
    if role is None or role.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="Role not found")
    return role


@router.patch(
    "/roles/{role_id}", response_model=S.RoleOut, tags=["iam.roles"],
    dependencies=[require_action("admin:role.update", _role_arn)],
)
def update_role(
    role_id: UUID, body: S.RolePatchIn, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        role = adm.update_role(
            db, tenant_id=principal.tenant_id, role_id=role_id,
            payload=body.model_dump(exclude_unset=True),
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except adm.SystemEntityProtected as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return role


@router.delete(
    "/roles/{role_id}", status_code=204, tags=["iam.roles"],
    dependencies=[require_action("admin:role.delete", _role_arn)],
)
def delete_role(role_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        adm.delete_role(
            db, tenant_id=principal.tenant_id, role_id=role_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except adm.SystemEntityProtected as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return None


@router.post(
    "/roles/{role_id}/attach-policy", status_code=201, tags=["iam.roles"],
    dependencies=[require_action("admin:role.update", _role_arn)],
)
def attach_policy(
    role_id: UUID, body: S.AttachPolicyIn, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        adm.attach_policy_to_role(
            db, tenant_id=principal.tenant_id,
            role_id=role_id, policy_id=body.policy_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except adm.SystemEntityProtected as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"attached": True}


@router.delete(
    "/roles/{role_id}/policies/{policy_id}",
    status_code=204, tags=["iam.roles"],
    dependencies=[require_action("admin:role.update", _role_arn)],
)
def detach_policy(
    role_id: UUID, policy_id: UUID, scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        adm.detach_policy_from_role(
            db, tenant_id=principal.tenant_id,
            role_id=role_id, policy_id=policy_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except adm.SystemEntityProtected as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return None


@router.get(
    "/roles/{role_id}/policies", response_model=list[S.PolicyOut],
    tags=["iam.roles"],
    dependencies=[require_action("admin:role.read", _role_arn)],
)
def list_role_policies(role_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    role = db.get(Role, role_id)
    if role is None or role.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="Role not found")
    rows = db.execute(
        select(M.Policy)
        .join(M.RolePolicy, M.RolePolicy.policy_id == M.Policy.id)
        .where(M.RolePolicy.role_id == role_id)
        .order_by(M.Policy.is_system.desc(), M.Policy.name)
    ).scalars().all()
    return list(rows)


# ---------------------------------------------------------------------------
# Policies (custom)
# ---------------------------------------------------------------------------


@router.post(
    "/policies", response_model=S.PolicyOut, status_code=201,
    tags=["iam.policies"],
    dependencies=[require_action("admin:policy.create", _policy_arn)],
)
def create_policy(body: S.PolicyCreateIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        pol = adm.create_policy(
            db, tenant_id=principal.tenant_id,
            name=body.name, description=body.description,
            document=body.document, policy_type=body.policy_type,
            created_by=principal.user_id,
        )
        db.commit()
    except policy_mod.PolicyError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return pol


@router.patch(
    "/policies/{policy_id}", response_model=S.PolicyOut, tags=["iam.policies"],
    dependencies=[require_action("admin:policy.update", _policy_arn)],
)
def update_policy(
    policy_id: UUID, body: S.PolicyPatchIn,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        pol = adm.update_policy_metadata(
            db, tenant_id=principal.tenant_id, policy_id=policy_id,
            payload=body.model_dump(exclude_unset=True),
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except adm.SystemEntityProtected as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return pol


@router.delete(
    "/policies/{policy_id}", status_code=204, tags=["iam.policies"],
    dependencies=[require_action("admin:policy.delete", _policy_arn)],
)
def delete_policy(policy_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        adm.delete_policy(
            db, tenant_id=principal.tenant_id, policy_id=policy_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except adm.SystemEntityProtected as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return None


@router.post(
    "/policies/{policy_id}/versions", response_model=S.PolicyVersionOut,
    status_code=201, tags=["iam.policies"],
    dependencies=[require_action("admin:policy.publish", _policy_arn)],
)
def publish_version(
    policy_id: UUID, body: S.PublishPolicyVersionIn,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        version = adm.publish_policy_version(
            db, tenant_id=principal.tenant_id, policy_id=policy_id,
            document=body.document, version_label=body.version_label,
            published_by=principal.user_id,
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except adm.SystemEntityProtected as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except policy_mod.PolicyError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return version


# ---------------------------------------------------------------------------
# Audit reads
# ---------------------------------------------------------------------------


@router.get(
    "/audit/decisions", response_model=list[S.AuthzAuditOut],
    tags=["iam.audit"],
    dependencies=[require_action("admin:audit.read", _audit_arn)],
)
def list_audit(
    principal_id: UUID | None = Query(default=None),
    action: str | None = Query(default=None),
    decision_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    rows = adm.list_audit_decisions(
        db, tenant_id=principal.tenant_id,
        principal_id=principal_id, action=action,
        decision_type=decision_type, limit=limit,
    )
    return list(rows)


@router.get(
    "/audit/decisions/{trace_id}", response_model=S.AuthzAuditOut,
    tags=["iam.audit"],
    dependencies=[require_action("admin:audit.read", _audit_arn)],
)
def get_audit(trace_id: str, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return adm.get_audit_decision(
            db, tenant_id=principal.tenant_id, trace_id=trace_id,
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
