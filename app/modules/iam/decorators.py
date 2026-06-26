"""FastAPI dependencies + decorators that gate endpoints on IAM actions.

Use ``require_action(action, resource_fn)`` to attach an authorization
check to any endpoint. The dependency:

  1. Pulls the current ``Principal`` from the request scope.
  2. Builds a resource ARN by calling ``resource_fn(request, principal)``.
  3. Invokes the IAM evaluator with the (action, resource, context).
  4. Returns 403 on deny.

Example::

    @router.post("/api/v1/iam/users",
                 dependencies=[require_action(
                     "admin:user.create",
                     lambda req, p: build_admin_arn(p.tenant_id, "user", "*"),
                 )])
    def create_user(...): ...

Resource builders typically pull path params off ``request.path_params``
or fall back to a tenant-wide wildcard (``user/*``) for collection-level
operations.
"""

from __future__ import annotations

from typing import Callable

from fastapi import Depends, HTTPException, Request

from app.deps import get_scoped_session
from app.modules.iam import arn as arnmod
from app.modules.iam import evaluator as eval_mod


# Type alias for resource builders.
ResourceBuilder = Callable[[Request, "_PrincipalLike"], str]


class _PrincipalLike:
    """Duck-typed handle for the JWT principal — has ``user_id`` +
    ``tenant_id`` attributes. Importing the real ``Principal`` here
    would create a circular module dependency, so we rely on the
    contract instead."""
    user_id: object
    tenant_id: object


def build_admin_arn(
    tenant_id, resource_type: str, resource_id: str = "*",
    region: str = "in-south-1",
) -> str:
    """Convenience builder for admin-scoped ARNs.

    Use for actions on ``admin:*`` — users, groups, roles, policies,
    audit, devices, service-accounts.
    """
    return arnmod.build(
        service="admin", tenant_id=str(tenant_id),
        resource_type=resource_type, resource_id=resource_id,
        region=region,
    )


def require_action(
    action: str,
    resource_fn: ResourceBuilder,
    *,
    resource_attributes_fn: Callable[[Request, "_PrincipalLike"], dict] | None = None,
):
    """Build a FastAPI dependency that gates the endpoint on ``action``.

    Returned object is suitable for use in
    ``dependencies=[require_action(...)]`` or as a parameter via
    ``Depends(...)``. On deny, raises ``HTTPException(403)`` with the
    structured envelope ``{"error_code": "iam.forbidden", "action",
    "resource", "decision", "trace"}`` so the front-end can surface
    the matched-statement trace.
    """

    def _dep(
        request: Request,
        scope=Depends(get_scoped_session),
    ):
        db, principal = scope
        resource = resource_fn(request, principal)
        attrs = resource_attributes_fn(request, principal) if resource_attributes_fn else {}
        decision = eval_mod.authorize(
            db,
            principal=eval_mod.PrincipalRef(
                user_id=principal.user_id,
                tenant_id=principal.tenant_id,
            ),
            action=action,
            resource=resource,
            resource_attributes=attrs,
            context={"channel": "api"},
            write_audit=True,
        )
        if not decision.allowed:
            raise HTTPException(
                status_code=403,
                detail={
                    "error_code": "iam.forbidden",
                    "message": decision.reason,
                    "action": action,
                    "resource": resource,
                    "decision": decision.decision_type,
                    "trace": decision.evaluation_trace_id,
                },
            )
        return decision

    return Depends(_dep)
