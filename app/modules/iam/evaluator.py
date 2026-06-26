"""Policy evaluator.

Implements the AWS-IAM-style decision algorithm::

    1. Load applicable platform guardrails.
    2. Load identity policies via:
       - direct role attachments (user_role → role_policy)
       - inherited group roles (user_group → group_role → role_policy)
       - direct principal_policy attachments
    3. Load resource policies (IAM-1: deferred — empty set).
    4. Load the principal's permissions boundary (resolved per role).
    5. Evaluate matching explicit deny statements first → if any,
       deny immediately.
    6. Evaluate matching allow statements from identity ∪ resource.
    7. Intersect with boundary + guardrails (IAM-1: boundary only).
    8. If at least one effective allow remains → allow; else
       implicit deny.
    9. Emit an ``AuthzAudit`` row.

The evaluator is *side-effect free* aside from the audit insert: it
doesn't mutate the principal record, doesn't cache, and doesn't reach
into business modules. Callers pass `Principal` plus the request
tuple; the evaluator returns a structured `Decision`.
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.core_.models import Role, User, UserRole
from app.modules.iam import models as M
from app.modules.iam import policy as policy_mod
from app.modules.iam.policy import Policy, Statement


# ---------------------------------------------------------------------------
# Request / decision dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PrincipalRef:
    """Lightweight handle used during evaluation. The ``user_id`` /
    ``tenant_id`` typically come from the JWT-derived ``Principal`` in
    ``app.deps``; the rest is auxiliary attribute data for ABAC."""
    user_id: UUID | None
    tenant_id: UUID | None
    principal_type: str = "user"  # user | service | support | break-glass
    attributes: dict = field(default_factory=dict)


@dataclass
class MatchedStmt:
    """Trace entry: a statement that contributed to the decision."""
    policy_id: str
    policy_name: str
    sid: str | None
    effect: str
    failed_conditions: list[str] = field(default_factory=list)


@dataclass
class Decision:
    allowed: bool
    decision_type: str  # Allow | ExplicitDeny | ImplicitDeny | Error
    reason: str
    matched_statements: list[MatchedStmt] = field(default_factory=list)
    evaluation_trace_id: str = ""
    latency_ms: int = 0
    boundary_id: UUID | None = None


# ---------------------------------------------------------------------------
# Policy resolution
# ---------------------------------------------------------------------------


def _new_trace_id() -> str:
    """Short uniformly-random id for audit row joining. 16 bytes
    base32 (no padding) → 26-char ASCII; fits the 32-char column."""
    return "authz-" + secrets.token_urlsafe(12)[:20].lower().replace("_", "")


def _load_active_documents(
    session: Session, *, policy_ids: list[UUID]
) -> list[Policy]:
    """Load + parse the active document for each policy id. Skips
    rows without a current_version_id (drafts).
    """
    if not policy_ids:
        return []
    rows = session.execute(
        select(
            M.Policy.id, M.Policy.name, M.Policy.tenant_id, M.Policy.is_system,
            M.PolicyVersion.id, M.PolicyVersion.document_json,
        )
        .join(M.PolicyVersion, M.PolicyVersion.id == M.Policy.current_version_id)
        .where(M.Policy.id.in_(policy_ids))
    ).all()
    parsed: list[Policy] = []
    for pid, name, tenant_id, is_system, _vid, doc in rows:
        try:
            parsed.append(policy_mod.parse(
                doc, tenant_id=str(tenant_id) if tenant_id else None,
                name=name, policy_id=str(pid),
                is_platform=bool(is_system) and tenant_id is None,
            ))
        except policy_mod.PolicyError:
            # A malformed policy in storage shouldn't crash auth — skip
            # it and trust audit to flag the corrupt doc. In v1 the
            # admin write path validates before insert, so this is
            # belt-and-suspenders.
            continue
    return parsed


def _resolve_identity_policy_ids(
    session: Session, *, user_id: UUID, tenant_id: UUID | None
) -> tuple[list[UUID], UUID | None, UUID | None]:
    """Resolve the policy ids attached to a user through:
       (a) direct user_role → role_policy
       (b) group_role → role_policy via user_group membership
       (c) direct principal_policy

    Returns ``(policy_ids, boundary_policy_id, boundary_role_id)`` —
    if any of the user's roles carries a boundary, the *most
    restrictive* boundary wins (we pick the first one for v1 and
    treat multi-boundary intersection as a Phase-IAM-2 concern).
    """
    if user_id is None:
        return [], None, None

    direct_role_rows = session.execute(
        select(UserRole.role_id).where(UserRole.user_id == user_id)
    ).all()
    role_ids: set[UUID] = {r[0] for r in direct_role_rows}

    group_role_rows = session.execute(
        select(M.GroupRole.role_id)
        .join(M.UserGroup, M.UserGroup.group_id == M.GroupRole.group_id)
        .where(M.UserGroup.user_id == user_id)
    ).all()
    role_ids.update(r[0] for r in group_role_rows)

    policy_ids: set[UUID] = set()
    boundary_id: UUID | None = None
    boundary_role_id: UUID | None = None
    if role_ids:
        for role in session.execute(
            select(Role).where(Role.id.in_(list(role_ids)))
        ).scalars().all():
            if role.boundary_policy_id and boundary_id is None:
                boundary_id = role.boundary_policy_id
                boundary_role_id = role.id
        rp_rows = session.execute(
            select(M.RolePolicy.policy_id)
            .where(M.RolePolicy.role_id.in_(list(role_ids)))
        ).all()
        policy_ids.update(r[0] for r in rp_rows)

    direct_pp = session.execute(
        select(M.PrincipalPolicy.policy_id)
        .where(M.PrincipalPolicy.principal_id == user_id)
    ).all()
    policy_ids.update(r[0] for r in direct_pp)

    return list(policy_ids), boundary_id, boundary_role_id


# ---------------------------------------------------------------------------
# Evaluator core
# ---------------------------------------------------------------------------


def authorize(
    session: Session,
    *,
    principal: PrincipalRef,
    action: str,
    resource: str,
    resource_attributes: dict | None = None,
    context: dict | None = None,
    write_audit: bool = True,
) -> Decision:
    """The single entry point for permission checks.

    The evaluator builds the request context, loads policies, applies
    the AWS-IAM evaluation order, and (when ``write_audit`` is True)
    persists the decision to ``iam.authz_audit``. Returns a typed
    :class:`Decision`.
    """
    started = time.perf_counter()
    trace_id = _new_trace_id()
    matched: list[MatchedStmt] = []

    ctx = _build_context(
        principal=principal,
        resource_attributes=resource_attributes,
        context=context,
        action=action,
        resource=resource,
    )

    tenant_str = str(principal.tenant_id) if principal.tenant_id else None

    try:
        identity_policy_ids, boundary_id, _boundary_role = _resolve_identity_policy_ids(
            session, user_id=principal.user_id, tenant_id=principal.tenant_id,
        )
        identity_policies = _load_active_documents(
            session, policy_ids=identity_policy_ids,
        )
        boundary_policies: list[Policy] = []
        if boundary_id is not None:
            boundary_policies = _load_active_documents(
                session, policy_ids=[boundary_id],
            )

        # Step 1: explicit deny scan.
        explicit_deny = _first_matching(
            identity_policies, effect="Deny",
            action=action, resource_arn=resource,
            context=ctx, principal_tenant=tenant_str, accumulate=matched,
        )
        if explicit_deny is not None:
            decision = Decision(
                allowed=False, decision_type="ExplicitDeny",
                reason=f"Explicit deny matched (Sid={explicit_deny.sid or '<none>'})",
                matched_statements=matched, boundary_id=boundary_id,
            )
            return _finalize(session, decision, trace_id=trace_id, started=started,
                             principal=principal, action=action, resource=resource,
                             ctx=ctx, write_audit=write_audit)

        # Step 2: identity allow scan.
        allow_hit = _first_matching(
            identity_policies, effect="Allow",
            action=action, resource_arn=resource,
            context=ctx, principal_tenant=tenant_str, accumulate=matched,
        )
        if allow_hit is None:
            decision = Decision(
                allowed=False, decision_type="ImplicitDeny",
                reason="No matching Allow statement in identity policies.",
                matched_statements=matched, boundary_id=boundary_id,
            )
            return _finalize(session, decision, trace_id=trace_id, started=started,
                             principal=principal, action=action, resource=resource,
                             ctx=ctx, write_audit=write_audit)

        # Step 3: boundary intersection. The boundary must also Allow
        # the request — otherwise the effective permission is denied
        # by boundary omission.
        if boundary_policies:
            boundary_hit = _first_matching(
                boundary_policies, effect="Allow",
                action=action, resource_arn=resource,
                context=ctx, principal_tenant=tenant_str, accumulate=matched,
            )
            if boundary_hit is None:
                decision = Decision(
                    allowed=False, decision_type="ImplicitDeny",
                    reason="Permissions boundary does not include this action/resource.",
                    matched_statements=matched, boundary_id=boundary_id,
                )
                return _finalize(session, decision, trace_id=trace_id, started=started,
                                 principal=principal, action=action, resource=resource,
                                 ctx=ctx, write_audit=write_audit)
            # And boundary's own explicit deny still wins.
            boundary_deny = _first_matching(
                boundary_policies, effect="Deny",
                action=action, resource_arn=resource,
                context=ctx, principal_tenant=tenant_str, accumulate=matched,
            )
            if boundary_deny is not None:
                decision = Decision(
                    allowed=False, decision_type="ExplicitDeny",
                    reason=f"Boundary explicit deny (Sid={boundary_deny.sid or '<none>'})",
                    matched_statements=matched, boundary_id=boundary_id,
                )
                return _finalize(session, decision, trace_id=trace_id, started=started,
                                 principal=principal, action=action, resource=resource,
                                 ctx=ctx, write_audit=write_audit)

        decision = Decision(
            allowed=True, decision_type="Allow",
            reason=f"Allowed by Sid={allow_hit.sid or '<none>'}",
            matched_statements=matched, boundary_id=boundary_id,
        )
        return _finalize(session, decision, trace_id=trace_id, started=started,
                         principal=principal, action=action, resource=resource,
                         ctx=ctx, write_audit=write_audit)
    except Exception as e:  # pragma: no cover — guard the audit writer
        decision = Decision(
            allowed=False, decision_type="Error",
            reason=f"Evaluator error: {e!s}",
            matched_statements=matched,
        )
        return _finalize(session, decision, trace_id=trace_id, started=started,
                         principal=principal, action=action, resource=resource,
                         ctx=ctx, write_audit=write_audit)


def simulate(
    session: Session,
    *,
    principal: PrincipalRef,
    action: str,
    resource: str,
    resource_attributes: dict | None = None,
    context: dict | None = None,
) -> Decision:
    """Wraps ``authorize`` with audit writing OFF. The simulator surface
    returns the same trace shape but doesn't pollute the audit log."""
    return authorize(
        session, principal=principal, action=action, resource=resource,
        resource_attributes=resource_attributes, context=context,
        write_audit=False,
    )


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _build_context(
    *,
    principal: PrincipalRef,
    resource_attributes: dict | None,
    context: dict | None,
    action: str,
    resource: str,
) -> dict:
    """Compose the flat ``v2d:*`` context dict used by policy
    conditions. Principal attributes feed ``v2d:user.*``; resource
    attributes feed ``v2d:resource.*``; request context feeds
    ``v2d:request.*``. The action+resource themselves are also
    available as ``v2d:action`` and ``v2d:resource`` for the rare
    case where a policy wants to gate on them directly."""
    ctx: dict = {}
    # Tenant + principal
    if principal.tenant_id:
        ctx["v2d:tenantId"] = str(principal.tenant_id)
    if principal.user_id:
        ctx["v2d:user.id"] = str(principal.user_id)
    for k, v in (principal.attributes or {}).items():
        ctx[f"v2d:user.{k}"] = v
    # Resource attributes (flattened under v2d:resource.*)
    for k, v in (resource_attributes or {}).items():
        ctx[f"v2d:resource.{k}"] = v
    # Request context (flattened under v2d:request.*) + raw passthrough
    for k, v in (context or {}).items():
        if k.startswith("v2d:"):
            ctx[k] = v
        else:
            ctx[f"v2d:request.{k}"] = v
    # Action / resource for convenience
    ctx["v2d:action"] = action
    ctx["v2d:resource"] = resource
    ctx["v2d:env.time"] = datetime.now(tz=timezone.utc).isoformat()
    return ctx


def _first_matching(
    policies: Iterable[Policy],
    *,
    effect: str,
    action: str,
    resource_arn: str,
    context: dict,
    principal_tenant: str | None,
    accumulate: list[MatchedStmt],
) -> Statement | None:
    """Walk every policy's statements and return the first one that
    matches the request with the given effect. Populates ``accumulate``
    with EVERY statement we tried (matched or not) so the simulator
    can show "this almost matched" traces."""
    for pol in policies:
        for stmt in pol.statements:
            if stmt.effect != effect:
                continue
            matched, failed = policy_mod.statement_matches(
                stmt, action=action, resource_arn=resource_arn,
                context=context, principal_tenant_id=principal_tenant,
            )
            if matched:
                accumulate.append(MatchedStmt(
                    policy_id=pol.policy_id or "",
                    policy_name=pol.name or "",
                    sid=stmt.sid, effect=stmt.effect,
                ))
                return stmt
            if failed:
                accumulate.append(MatchedStmt(
                    policy_id=pol.policy_id or "",
                    policy_name=pol.name or "",
                    sid=stmt.sid, effect=stmt.effect,
                    failed_conditions=failed,
                ))
    return None


def _finalize(
    session: Session,
    decision: Decision,
    *,
    trace_id: str,
    started: float,
    principal: PrincipalRef,
    action: str,
    resource: str,
    ctx: dict,
    write_audit: bool,
) -> Decision:
    decision.evaluation_trace_id = trace_id
    decision.latency_ms = int((time.perf_counter() - started) * 1000)
    if write_audit:
        try:
            session.add(M.AuthzAudit(
                evaluation_trace_id=trace_id,
                tenant_id=principal.tenant_id,
                principal_id=principal.user_id,
                principal_type=principal.principal_type,
                action=action,
                resource=resource,
                allowed=decision.allowed,
                decision_type=decision.decision_type,
                matched_policy_ids=sorted({m.policy_id for m in decision.matched_statements if m.policy_id}),
                matched_statement_sids=[
                    m.sid for m in decision.matched_statements if m.sid and not m.failed_conditions
                ],
                failed_conditions=[
                    {"sid": m.sid, "failed": m.failed_conditions}
                    for m in decision.matched_statements if m.failed_conditions
                ],
                boundary_id=decision.boundary_id,
                context_json=_audit_safe_context(ctx),
                latency_ms=decision.latency_ms,
            ))
            session.flush()
            session.commit()
        except Exception:  # pragma: no cover — audit must not break authz
            session.rollback()
    return decision


_SENSITIVE_KEY_FRAGMENTS = ("token", "secret", "password", "pin")


def _audit_safe_context(ctx: dict) -> dict:
    """Redact obviously-sensitive keys before persisting to the audit
    log. We don't try to be exhaustive — the rule is "never write a
    secret to the log"; policy authors who add custom context keys
    must avoid passing sensitive values through ``context``."""
    out = {}
    for k, v in ctx.items():
        if any(s in k.lower() for s in _SENSITIVE_KEY_FRAGMENTS):
            out[k] = "***"
        else:
            out[k] = v
    return out
