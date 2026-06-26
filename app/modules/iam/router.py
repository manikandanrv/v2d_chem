"""IAM-1 endpoints.

This kernel exposes:

- ``GET  /api/v1/iam/actions``         — enumerate the action catalog.
- ``POST /api/v1/iam/authorize``       — evaluate one (principal,
                                          action, resource) tuple +
                                          persist an audit row.
- ``POST /api/v1/iam/simulate``        — same evaluation, no audit
                                          write, verbose trace.
- ``POST /api/v1/iam/policies/validate``— parse + validate a policy
                                          document without persisting.
- ``GET  /api/v1/iam/policies``        — list policies (tenant +
                                          platform-scoped) visible
                                          under RLS.
- ``GET  /api/v1/iam/policies/{id}``   — single policy.
- ``GET  /api/v1/iam/policies/{id}/versions`` — history.

CRUD write paths (POST / PATCH / DELETE) land in IAM-2 alongside the
tenant-admin module. The kernel itself does NOT gate any other
endpoint — see ``docs/design/iam_implementation_plan.md`` for the
audit-only rollout strategy.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app.deps import get_scoped_session
from app.modules.iam import action_catalog
from app.modules.iam import evaluator as eval_mod
from app.modules.iam import models as M
from app.modules.iam import policy as policy_mod
from app.modules.iam import schemas as S


router = APIRouter(prefix="/api/v1/iam")


# ---------------------------------------------------------------------------
# Action catalog
# ---------------------------------------------------------------------------


@router.get("/whoami", response_model=S.WhoamiOut, tags=["iam.catalog"])
def whoami(scope=Depends(get_scoped_session)):
    """Return the caller's own identity + role-code list.

    Every authenticated user can call this — no IAM gate. The web
    shell uses ``is_platform_admin`` / ``is_tenant_admin`` to decide
    which admin / platform navigation surfaces to render. Hiding a
    nav entry is purely cosmetic; the server-side ``require_action``
    decorator still gates every mutation, so this surface adds no
    new authority."""
    from app.modules.core_.models import Role, User, UserRole
    from sqlalchemy import select as _select

    db, principal = scope
    user = db.get(User, principal.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    roles = db.execute(
        _select(Role.code)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user.id)
    ).all()
    role_codes = sorted({r[0] for r in roles})
    return S.WhoamiOut(
        user_id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        role_codes=role_codes,
        is_platform_admin="PLATFORM_SUPER_ADMIN" in role_codes,
        is_tenant_admin=any(
            c in role_codes
            for c in ("TENANT_ADMIN", "TENANT_SECURITY_ADMIN", "ADMIN")
        ),
    )


@router.get("/actions", response_model=S.ActionsListOut, tags=["iam.catalog"])
def list_actions(scope=Depends(get_scoped_session)):
    """Return the full action catalog. Read-only; the catalog is
    compile-time and identical for every tenant."""
    _ = scope
    cat = action_catalog.all_actions()
    return S.ActionsListOut(
        services=sorted(action_catalog.services()),
        actions=[
            S.ActionOut(action=a, **meta)
            for a, meta in sorted(cat.items())
        ],
    )


# ---------------------------------------------------------------------------
# Authorize / simulate
# ---------------------------------------------------------------------------


def _resolve_principal_ref(body: S.AuthorizeIn, principal) -> eval_mod.PrincipalRef:
    """Build the evaluator's PrincipalRef from request body + JWT
    principal. Callers can override the principal (for support /
    impersonation flows once IAM-6 lands); for now we trust the JWT
    and disallow caller-supplied principal ids that differ from the
    authenticated user.
    """
    user_id = principal.user_id if hasattr(principal, "user_id") else getattr(principal, "id", None)
    tenant_id = principal.tenant_id

    if body.principalId is not None and body.principalId != user_id:
        # IAM-1: only the caller can be the principal. Cross-principal
        # simulation lands in IAM-2 with admin:user.simulate.
        raise HTTPException(
            status_code=403,
            detail="principalId override is reserved for IAM-2 admin flows",
        )
    if body.tenantId is not None and body.tenantId != tenant_id:
        raise HTTPException(
            status_code=403,
            detail="tenantId override is reserved for platform principals",
        )

    return eval_mod.PrincipalRef(
        user_id=user_id,
        tenant_id=tenant_id,
        principal_type=body.principalType,
        attributes=body.context.pop("attributes", {})
            if "attributes" in body.context else {},
    )


def _decision_payload(decision: eval_mod.Decision) -> dict:
    return {
        "allowed": decision.allowed,
        "decision": decision.decision_type,
        "reason": decision.reason,
        "matchedStatements": [
            S.MatchedStatementOut(
                policy_id=m.policy_id, policy_name=m.policy_name,
                sid=m.sid, effect=m.effect,
                failed_conditions=m.failed_conditions,
            )
            for m in decision.matched_statements
        ],
        "evaluationTraceId": decision.evaluation_trace_id,
        "latencyMs": decision.latency_ms,
    }


@router.post("/authorize", response_model=S.AuthorizeOut, tags=["iam.authz"])
def authorize(body: S.AuthorizeIn, scope=Depends(get_scoped_session)):
    """Evaluate a single (action, resource) request and persist an
    audit row. Returns a compact decision."""
    db, principal = scope
    pref = _resolve_principal_ref(body, principal)
    decision = eval_mod.authorize(
        db,
        principal=pref,
        action=body.action,
        resource=body.resource,
        resource_attributes=body.resourceAttributes,
        context=body.context,
        write_audit=True,
    )
    return _decision_payload(decision)


@router.post("/simulate", response_model=S.SimulateOut, tags=["iam.authz"])
def simulate(body: S.AuthorizeIn, scope=Depends(get_scoped_session)):
    """Same evaluation as ``/authorize`` but never writes to the audit
    log. The response adds the resolved ``context`` so the operator
    can confirm what condition keys the evaluator saw."""
    db, principal = scope
    pref = _resolve_principal_ref(body, principal)
    decision = eval_mod.simulate(
        db,
        principal=pref,
        action=body.action,
        resource=body.resource,
        resource_attributes=body.resourceAttributes,
        context=body.context,
    )
    payload = _decision_payload(decision)
    # Re-build the context so we can return it for transparency.
    ctx = eval_mod._build_context(
        principal=pref,
        resource_attributes=body.resourceAttributes,
        context=body.context,
        action=body.action,
        resource=body.resource,
    )
    payload["context"] = ctx
    return payload


# ---------------------------------------------------------------------------
# Policy read + validate
# ---------------------------------------------------------------------------


@router.get("/policies", response_model=list[S.PolicyOut], tags=["iam.policies"])
def list_policies(scope=Depends(get_scoped_session)):
    """List policies visible under RLS: every tenant-scoped policy
    plus every platform-scoped (``tenant_id IS NULL``) system policy.
    The RLS predicate on ``iam.policy`` already permits the NULL-
    tenant rows through, so a plain SELECT is enough."""
    db, _principal = scope
    rows = db.execute(
        select(M.Policy).order_by(M.Policy.is_system.desc(), M.Policy.name)
    ).scalars().all()
    return list(rows)


@router.get("/policies/{policy_id}", response_model=S.PolicyOut, tags=["iam.policies"])
def get_policy(policy_id: UUID, scope=Depends(get_scoped_session)):
    db, _principal = scope
    obj = db.get(M.Policy, policy_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    return obj


@router.get(
    "/policies/{policy_id}/versions",
    response_model=list[S.PolicyVersionOut],
    tags=["iam.policies"],
)
def list_policy_versions(policy_id: UUID, scope=Depends(get_scoped_session)):
    db, _principal = scope
    rows = db.execute(
        select(M.PolicyVersion)
        .where(M.PolicyVersion.policy_id == policy_id)
        .order_by(M.PolicyVersion.created_at.desc())
    ).scalars().all()
    return list(rows)


@router.post(
    "/policies/validate",
    response_model=S.ValidatePolicyOut,
    tags=["iam.policies"],
)
def validate_policy(body: S.ValidatePolicyIn, scope=Depends(get_scoped_session)):
    """Parse + validate a policy document. No persistence — meant for
    admin UI's "test this draft" button."""
    _ = scope
    try:
        parsed = policy_mod.parse(
            body.document,
            tenant_id=str(body.tenant_id) if body.tenant_id else None,
            is_platform=body.is_platform,
        )
        return S.ValidatePolicyOut(valid=True, statementCount=len(parsed.statements))
    except policy_mod.PolicyError as e:
        return S.ValidatePolicyOut(valid=False, error=str(e))
