"""V2D-ERP IAM (Identity & Access Management).

Reusable authorization kernel for the entire ERP. Follows the AWS-IAM
mental model:

  EffectivePermission = Allow(identity ∪ resource)
                        ∩ boundary
                        ∩ platformGuardrails
                        − explicitDeny

Layout (per ``docs/design/iam_implementation_plan.md``):

  · ``action_catalog`` — registered namespaced verbs per ERP service.
  · ``arn``            — V2D resource identifier parsing + matching.
  · ``policy``         — JSON policy parser + validator + matchers.
  · ``evaluator``      — request → decision algorithm.
  · ``models``         — SQLAlchemy: Policy, PolicyVersion, Boundary,
                          Group, RolePolicy, PrincipalPolicy, AuthzAudit.
  · ``service``        — high-level helpers (resolve_effective_policies,
                          authorize, simulate, audit).
  · ``router``         — POST /authorize, POST /simulate, GET /actions.
  · ``schemas``        — Pydantic DTOs.

This module is consumed by business modules via ``authorize()`` but
does not gate any business endpoint in IAM-1. Gating is phased into
IAM-6 once the evaluator is settled.
"""

from app.modules.iam import models  # noqa: F401
