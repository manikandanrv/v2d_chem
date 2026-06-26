# V2D-ERP IAM — phased implementation plan

**Source specs:** `docs/iam/v2d-erp-iam-specification.md` (concept) +
`docs/iam/v2d-erp-iam-implementation-spec.md` (implementation detail).

**This document:** the sequencing we'll follow to bring the full spec
into the existing codebase without breaking anything in production.
Each phase ends at a green pytest + a working deployment.

---

## Existing baseline (what's already there)

- ``core.tenant`` / ``core.user`` / ``core.role`` / ``core.user_role`` —
  the principal + RBAC table set, with ``Role.permissions: list[str]``
  carried as a JSON column (stored today, *unused at request time*).
- JWT auth (``app.core.security`` / ``app.deps.Principal``) with
  ``sub`` (user_id), ``tid`` (tenant_id), ``kind`` (user|device|
  operator), ``scopes`` — no refresh, no MFA.
- Row-level security on every tenant-scoped table via
  ``current_setting('app.tenant_id')`` GUC.
- ``app/middleware/license_gate.py`` — already gates ``/api/v1/<suite>/``
  paths against ``tenant.settings['licensed_suites']``.
- ``audit.audit_log`` — generic before/after audit table; no automatic
  interceptor.

## Gaps the spec demands

- Action catalog (versioned, namespaced verbs).
- Policy documents (JSON) with Effect/Action/Resource/Condition.
- Resource ARN format ``v2d:{service}:{region}:{tenant}:{type}/{id}``.
- Evaluator with explicit-deny precedence, wildcards, conditions,
  boundary intersection.
- Groups (don't exist today).
- Permissions boundaries (don't exist).
- Authorization audit (decision trace).
- Authorize + simulate APIs.
- Tenant Admin module (users/groups/roles/policies/devices CRUD).
- Platform Admin module (tenant CRUD + per-module licensing).
- Refresh tokens, MFA, session revocation.

---

## Phased plan

### IAM-1 — authorization kernel (this commit)

Backend only. Engine answers ``authorize(principal, action, resource,
context)`` and returns a structured decision. *No business endpoint
is gated yet* — we want to validate the evaluator with the simulator
before flipping the switch.

**Deliverables:**

1. New ``iam`` Postgres schema.
2. Models: ``Policy`` + ``PolicyVersion``, ``Boundary``, ``RolePolicy``,
   ``PrincipalPolicy``, ``Group`` + ``UserGroup`` + ``GroupRole``,
   ``AuthzAudit``.
3. Action catalog (Python module, ALL 11 modules registered).
4. ARN parser + matcher (tenant-scope-safe wildcards).
5. Policy parser + validator (rejects cross-tenant references,
   unsupported operators, malformed actions).
6. Evaluator following the AWS-IAM algorithm:
   ``explicitDeny → identity ∪ resource ∩ boundary − implicitDeny``.
7. Endpoints:
   - ``POST /api/v1/iam/authorize`` (compact decision)
   - ``POST /api/v1/iam/simulate``  (verbose trace)
   - ``GET  /api/v1/iam/actions``   (action catalog listing)
8. Seed system roles (``platform.super-admin``, ``tenant.admin``,
   ``tenant.security-admin``, ``tenant.auditor``, ``tenant.user``)
   + their managed policies + boundaries. Bootstrap attaches
   ``tenant.admin`` to the first admin user of every new tenant.
9. Tests: explicit-deny wins, implicit-deny, wildcard scoping,
   condition operators, boundary intersection, tenant escape blocked.

### IAM-2 — tenant admin APIs (next session)

REST CRUD for users / groups / roles / policies, scoped to the
current tenant. Wires the ``admin:*.create / .update / .disable /
.assign-role`` actions into business endpoints (the first
``require_action`` decorator usage).

### IAM-3 — platform admin APIs (next session)

``POST /platform/tenants`` (provision + bootstrap admin user),
``PATCH /platform/tenants/{id}/licensing`` (richer per-module flags
with expiry), platform-side audit dashboard. Extends
``tenant.settings['licensed_suites']`` to:

```json
{
  "licensed_modules": {
    "V2D-PPQ": { "enabled": true, "expires_on": "2027-03-31" },
    "V2D-ANC": { "enabled": true, "expires_on": null }
  }
}
```

Old flat-list format keeps working via a small adapter in
``license_gate``.

### IAM-4 — Tenant Admin web UI

``/admin/users``, ``/admin/groups``, ``/admin/roles``,
``/admin/policies``, ``/admin/devices``, ``/admin/audit``.

### IAM-5 — Platform Admin web UI

``/platform/tenants``, ``/platform/licensing``,
``/platform/global-audit``.

### IAM-6 — gating + advanced

- Wire ``require_action`` onto every domain endpoint (phased per
  module).
- Refresh-token rotation + session table.
- TOTP MFA with recovery codes + step-up auth.
- ABAC condition evaluation on resource attributes from business
  tables (or a denormalised registry).
- Policy simulator UI.

---

## IAM-1 decisions (locked for this commit)

- **Catalog scope:** full — every module gets registered now so
  policy authors can target any business action from day one.
- **Endpoint enforcement:** none. ``require_action`` decorator
  exists but is opt-in; we keep audit-only mode for IAM-1 so the
  evaluator can be debugged via simulator without breaking traffic.
- **Token shape:** no JWT changes in IAM-1. The evaluator reads
  ``Principal.user_id`` and resolves policies server-side on each
  ``authorize()`` call (no in-token grant list). IAM-6 may revisit.
- **Group semantics:** users can belong to multiple groups; groups
  cannot be nested in v1; groups carry roles, not policies directly.
- **Boundary scope:** per-role optional FK. Principal-level boundary
  overrides come in IAM-2.
- **Audit storage:** ``iam.authz_audit`` is append-only;
  ``iam_authorization_audit_rls`` policy keeps it tenant-scoped.
- **System policies:** owned by ``tenant_id=NULL`` (platform
  scope) so they're shared across tenants and immutable to tenant
  admins. Tenant-owned custom policies set ``tenant_id`` and live
  under the standard RLS policy.

---

*This document evolves as phases land. Keep edits scoped to the
phase you're shipping.*
