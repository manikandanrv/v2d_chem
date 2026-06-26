# V2D-ERP IAM Implementation Specification

## Document purpose

This document defines the implementation specification for the V2D-ERP Identity and Access Management (IAM) system. It is intended for direct use by a coding agent and engineering team implementing authentication, authorization, tenant isolation, administration, auditing, and security controls for a multi-tenant ERP platform.[cite:1][cite:42]

The target design follows AWS IAM-inspired semantics: each request is evaluated against request context, identity and resource policies can contribute permissions, explicit deny overrides allow, and higher-level controls such as permissions boundaries and platform guardrails reduce effective permissions by intersection.[cite:1][cite:29]

## Scope

This specification covers the full IAM implementation surface required for V2D-ERP core platform security and tenant-safe ERP operations.[cite:1][cite:7][cite:27]

Included in scope:

- Human user and service principal identity model.
- Authentication flows for password, MFA, API tokens, and service credentials.
- Session and token lifecycle management.
- Role-based access control and attribute-based access control.
- Policy language, evaluation engine, and permissions boundaries.
- Multi-tenant isolation rules.
- Administrative workflows for user, role, policy, and boundary management.
- Audit logging and decision tracing.
- IAM APIs, data model, validation rules, and acceptance criteria.

## Goals

The IAM system must satisfy the following goals.[cite:1][cite:7][cite:29]

- Enforce strict tenant isolation so users of one tenant cannot access another tenant’s data or policy scope.[cite:7][cite:27]
- Support fine-grained action-based permissions beyond simple CRUD, including workflow verbs such as approve, submit, post, issue, and close.[cite:9][cite:42]
- Support both RBAC and ABAC to avoid role explosion and still enable business-context rules.[cite:7][cite:32][cite:33]
- Support delegated tenant administration while preventing privilege escalation through permissions boundaries.[cite:29]
- Require and enforce MFA for sensitive administrative and financial operations through request-context conditions.[cite:32][cite:34][cite:41]
- Produce explainable authorization decisions that can be simulated, audited, and debugged.[cite:1][cite:38]
- Be implementation-friendly for PostgreSQL-backed application services and API-driven ERP modules.

## Out of scope

The initial implementation must explicitly defer the following items unless separately approved.[cite:7][cite:27][cite:40]

- Social login or consumer identity provider federation.
- Full field-level masking and data redaction across every ERP entity.
- End-user authored arbitrary policy operators beyond the supported language in this document.[cite:16][cite:33]
- Cross-tenant collaborative workflows where a single request can intentionally span unrelated tenants.
- External policy engine integration such as OPA or Cedar as the first implementation runtime, although future integration should remain possible.[cite:27][cite:40]
- Temporary elevated access approval workflow beyond basic break-glass session support.

## Design principles

### Policy-first model

Authorization must be policy-based rather than a hardcoded role matrix. Roles remain an administrative convenience and attachment point for policies, consistent with AWS IAM’s model of attaching identity-based policies to users, groups, and roles.[cite:17][cite:35][cite:42]

### Request-context evaluation

Every decision must be made from a normalized request containing principal, action, resource, and context. AWS IAM policy evaluation is request-based, which makes condition keys and context-dependent authorization possible.[cite:1][cite:32][cite:38]

### Explicit deny precedence

Any matching explicit deny must override all allows from identity policies, resource policies, or delegated boundaries. This is non-negotiable because it underpins separation of duties, workflow state protection, and tenant guardrails.[cite:1][cite:2]

### Tenant isolation by construction

Tenant scope must be part of every principal, resource identifier, assignment record, and authorization lookup path. AWS SaaS authorization guidance emphasizes that tenant-specific authorization data and request evaluation must be isolated or tenant-scoped to avoid leakage across tenants.[cite:7][cite:27][cite:40]

### Explainability and auditability

The system must return and persist enough decision detail to understand why access was allowed or denied, including matched statements, failed conditions, and boundary effects.[cite:1][cite:29]

## Identity model

### Principal types

The IAM system must support the following principal types.

#### Human users

Human users are authenticated people operating the V2D-ERP web, mobile, or API clients.

Required fields:

- `principal_id`
- `tenant_id`
- `principal_type = user`
- `username`
- `email`
- `status`
- `password_hash`
- `mfa_state`
- `attributes_json`
- `created_at`
- `updated_at`

#### Service principals

Service principals are non-human identities used by integrations, scheduled jobs, machine clients, and internal microservices.

Required fields:

- `principal_id`
- `tenant_id` nullable for platform service identities
- `principal_type = service`
- `service_name`
- `client_id`
- `credential_type`
- `status`
- `attributes_json`
- `created_at`
- `updated_at`

Supported service principal categories:

- Internal ERP module service
- Tenant integration app
- Device or factory gateway agent
- Scheduled job worker
- External partner connector

#### Support principals

Support principals are platform-managed identities for audited support operations. These must always be platform-scoped and restricted by special guardrails.[cite:29]

#### Break-glass principals

Break-glass principals are emergency-use identities or sessions. They must be rare, MFA-protected, strongly audited, and separately visible in all decision logs.

### Groups

Groups are collections of human users for convenient policy and role assignment. AWS IAM groups are permission management constructs rather than authenticated principals, and V2D-ERP should follow the same principle.[cite:35][cite:39]

Rules:

- Groups can contain users only.
- Groups cannot be nested in v1.
- Users can belong to multiple groups.[cite:35]
- Groups cannot authenticate.
- Groups cannot be used as `Principal` in resource policies, except through expansion at evaluation time if a future design needs it.[cite:35]

### Roles

Roles are named permission bundles backed by one or more policies. Roles are assignable to users or service principals and may optionally be constrained by a permissions boundary.[cite:29][cite:42]

Role categories:

- Platform system roles
- Tenant system roles
- Tenant custom roles
- Service roles
- Support roles
- Break-glass roles

## Authentication flows

### Human user login flow

The primary user login flow must support username or email plus password, followed by MFA when enabled or required by policy.

Flow:

1. User submits username or email plus password.
2. System locates the user within the correct tenant context.
3. Password is verified using a modern password hashing algorithm.
4. Risk checks are evaluated, including status, lockout, IP, and recovery flags.
5. If MFA is required, the login flow transitions to second-factor verification.
6. On success, a session is created and tokens are issued.
7. A login audit event is written.

### Supported MFA methods

Minimum supported MFA methods for v1:

- TOTP authenticator app
- Recovery codes

Optional v1.1 methods:

- Email OTP for step-up only, not as the strongest factor
- WebAuthn or passkeys
- SMS OTP only if business constraints require it, with clear downgrade warnings

### Service principal authentication flow

Service principals must authenticate using one of the following credential types:

- Client ID plus client secret
- Signed JWT assertion from trusted platform components
- Rotating API key with secret hash storage
- Mutual TLS for internal service traffic where supported

Rules:

- Service credentials must never reuse human authentication workflows.
- Long-lived static credentials must be minimized.
- Client secrets and API keys must be shown only once at creation time.
- Every issued service credential must be revocable and rotated.

### Support access flow

Support access must require:

- platform support role
- MFA
- ticket or reason code
- explicit tenant selection
- session marking as support session
- elevated audit logging

### Break-glass flow

Break-glass access must require:

- strong MFA
- reason code
- short-lived session
- clearly tagged role or session claim
- immutable audit record

## Session and token lifecycle

### Session model

The system must support browser sessions and API bearer tokens.

Session artifacts:

- Access token
- Refresh token
- Server-side session record
- Device or client fingerprint metadata

### Access token requirements

Recommended properties:

- JWT or opaque token supported by the platform
- short-lived, preferably 10 to 20 minutes
- include `sub`, `tenant_id`, `principal_type`, `session_id`, `auth_time`, `mfa`, and role claims or role references
- must not include excessive private authorization data if it risks stale privilege leakage

### Refresh token requirements

Recommended properties:

- long-lived but revocable, preferably 7 to 30 days depending on client type
- rotation on use
- server-side storage with hash, status, expiry, client metadata, and revocation reason
- invalidation on password reset, principal disablement, or suspicious event

### Session controls

The IAM service must support:

- sign out current session
- sign out all sessions
- administrator forced logout
- refresh token rotation and replay detection
- idle timeout and absolute timeout
- step-up authentication for sensitive operations

### Token revocation rules

A token or session must be invalidated when:

- the user changes password
- MFA is reset or disabled by admin
- the user is disabled
- the principal is moved to a blocked status
- a support or break-glass session expires
- refresh token replay is detected

## Password policy

### Password creation requirements

The system must enforce:

- minimum length of 12 characters
- maximum length of at least 128 characters
- no forced composition rules beyond reasonable entropy checks unless tenant policy requires them
- disallow known breached passwords where feasible
- disallow password equal to username or email
- normalize Unicode carefully before hashing

### Storage requirements

- Store only password hashes, never plaintext or reversible encryption.
- Use Argon2id or bcrypt with strong cost settings.
- Store per-password salt through the hashing library.
- Protect password reset and recovery flows against user enumeration.

### Password change policy

- Require current password for authenticated change unless admin reset flow applies.
- Invalidate all refresh tokens and optionally all active sessions after password change.
- Record password change event in audit log.

## Recovery policy

### Account recovery

Supported recovery mechanisms:

- email-based password reset link with short TTL
- MFA recovery codes
- tenant admin-assisted reset for business accounts

Rules:

- Recovery links must be single use.
- Recovery flow must not reveal whether a user exists.
- Password reset must require re-authentication into a fresh session after completion.
- Reset events must trigger notification and audit record.

### MFA recovery

The system must support one-time recovery codes generated during MFA enrollment.

Rules:

- recovery codes are shown once and stored hashed
- using a recovery code invalidates that code permanently
- repeated recovery attempts must be rate-limited
- admin reset of MFA must be auditable and may require reason code

## MFA policy

MFA must be both a login capability and an authorization condition. AWS IAM-style condition keys allow policies to depend on authentication context such as MFA state, which is a useful pattern for V2D-ERP administrative and financial actions.[cite:32][cite:34][cite:41]

### Global MFA requirements

MFA must be required for:

- all platform administrators
- all tenant security administrators
- support sessions
- break-glass sessions
- password reset confirmation after suspicious recovery
- sensitive operations listed below

### Sensitive operations requiring MFA

At minimum:

- policy creation or modification
- role assignment or removal
- permissions boundary changes
- support impersonation or assumption workflows
- invoice posting and reversal
- payroll export
- bank account updates
- service credential creation or rotation
- tenant security setting changes

### Authorization context key

The authorization engine must expose a request context key similar to:

- `v2d:request.mfa = true|false`

Policies must be able to require this value using boolean condition operators, similar to AWS condition-key evaluation.[cite:32][cite:33][cite:38]

## Authorization model

### Core request tuple

Every decision is evaluated against:

- principal
- action
- resource
- context

This follows AWS IAM request evaluation logic, where policy applicability depends on identity, requested action, targeted resource, and contextual keys.[cite:1][cite:38]

### RBAC

RBAC is implemented through users and service principals receiving roles, and roles attaching one or more policies.[cite:17][cite:35][cite:42]

Rules:

- Users may have direct roles.
- Users may inherit roles through groups.[cite:35]
- Service principals may have roles directly.
- Roles attach managed policies and optionally one inline policy.
- Roles may have boundaries.

### ABAC

ABAC is implemented through condition keys on principal, resource, and request attributes. AWS IAM condition keys and condition operators are the reference model for this design.[cite:32][cite:33][cite:38]

Examples of supported attributes:

- Principal attributes: department, plant list, location, cost center, employment type, tenant admin flag
- Resource attributes: owner id, department, plant id, company code, workflow status, sensitivity
- Request attributes: time, IP, client app, channel, MFA state, support session flag

### Combined RBAC and ABAC

The recommended model is hybrid RBAC plus ABAC. AWS SaaS guidance explicitly describes RBAC and RBAC-plus-ABAC patterns for multi-tenant systems because roles alone become rigid and difficult to maintain.[cite:7][cite:40]

Example:

- Role `buyer` allows `purchase:po.update`
- Condition restricts access to purchase orders where `v2d:resource.department == v2d:user.department`

## Policy model

### Effective policy categories

The evaluator must support these policy categories:[cite:1][cite:29][cite:42]

- Platform guardrail policies
- Identity policies on users, groups, and roles
- Resource policies
- Permissions boundaries

### Effective permission formula

\[
EffectivePermission = Allow(identity \cup resource) \cap boundary \cap platformGuardrails - explicitDeny
\]

This mirrors AWS IAM behavior where identity and resource policies contribute permissions by union, boundaries and higher-level controls reduce permissions by intersection, and explicit deny overrides all allows.[cite:1][cite:29]

### Policy JSON shape

```json
{
  "Version": "2026-01-01",
  "Statement": [
    {
      "Sid": "AllowBuyerApproveOwnDepartmentPO",
      "Effect": "Allow",
      "Action": ["purchase:po.read", "purchase:po.approve"],
      "Resource": ["v2d:purchase:*:tenant-42:po/*"],
      "Condition": {
        "StringEquals": {
          "v2d:user.department": "procurement",
          "v2d:resource.department": "procurement",
          "v2d:resource.status": "submitted"
        },
        "Bool": {
          "v2d:request.mfa": true
        }
      }
    }
  ]
}
```

### Required policy fields

- `Version`
- `Statement[]`
- `Effect`
- `Action`
- `Resource`
- `Condition` optional
- `Sid` optional but recommended
- `Principal` optional for resource policies only

### Supported condition operators

Initial required operator set:[cite:33][cite:38]

- `StringEquals`
- `StringNotEquals`
- `StringLike`
- `StringNotLike`
- `Bool`
- `NumericEquals`
- `NumericLessThan`
- `NumericGreaterThan`
- `DateGreaterThan`
- `DateLessThan`
- `IpAddress`
- `NotIpAddress`
- `ForAnyValue:StringEquals`
- `ForAllValues:StringEquals`

## Permission matrix

The coding agent must implement an action catalog and enforce actions rather than generic module flags.[cite:9][cite:42]

### Action naming standard

```text
{service}:{resource}.{verb}
```

### Base permission matrix

| Domain | Resource | Read | Create | Update | Delete | Workflow / Special |
|---|---|---|---|---|---|---|
| Admin | user | `admin:user.read` | `admin:user.create` | `admin:user.update` | `admin:user.disable` | `admin:user.assign-role`, `admin:user.reset-mfa`, `admin:user.reset-password` |
| Admin | role | `admin:role.read` | `admin:role.create` | `admin:role.update` | `admin:role.delete` | `admin:role.assign`, `admin:role.set-boundary` |
| Admin | policy | `admin:policy.read` | `admin:policy.create` | `admin:policy.update` | `admin:policy.delete` | `admin:policy.validate`, `admin:policy.publish` |
| Admin | audit | `admin:audit.read` | - | - | - | `admin:audit.export` |
| Purchase | po | `purchase:po.read` | `purchase:po.create` | `purchase:po.update` | `purchase:po.delete` | `purchase:po.submit`, `purchase:po.approve`, `purchase:po.reject`, `purchase:po.cancel`, `purchase:po.close` |
| Sales | so | `sales:so.read` | `sales:so.create` | `sales:so.update` | `sales:so.delete` | `sales:so.submit`, `sales:so.approve`, `sales:so.close` |
| Inventory | item | `inventory:item.read` | `inventory:item.create` | `inventory:item.update` | `inventory:item.delete` | `inventory:item.import`, `inventory:item.export` |
| Inventory | stock | `inventory:stock.read` | - | `inventory:stock.adjust` | - | `inventory:stock.transfer`, `inventory:stock.issue`, `inventory:stock.receive` |
| Finance | invoice | `finance:invoice.read` | `finance:invoice.create` | `finance:invoice.update` | `finance:invoice.delete` | `finance:invoice.post`, `finance:invoice.unpost`, `finance:invoice.export` |
| Manufacturing | workorder | `mfg:workorder.read` | `mfg:workorder.create` | `mfg:workorder.update` | `mfg:workorder.delete` | `mfg:workorder.release`, `mfg:workorder.confirm`, `mfg:workorder.close` |
| HR | employee | `hr:employee.read` | `hr:employee.create` | `hr:employee.update` | `hr:employee.disable` | `hr:employee.export-sensitive` |

### Default system role guidance

| Role | Core permissions |
|---|---|
| `tenant.admin` | Full tenant-scoped admin except platform-only actions and explicitly denied sensitive actions |
| `tenant.security-admin` | User, role, policy, boundary, audit, MFA reset, service credential management |
| `tenant.auditor` | Read-only audit and configuration visibility |
| `buyer` | Purchase order CRUD except delete-after-approval, submit, read vendor masters where allowed |
| `inventory.manager` | Item and stock management in assigned plants or warehouses |
| `finance.poster` | Invoice read, update, post, unpost, export subject to MFA |
| `platform.support.readonly` | Guardrailed diagnostic read access only |

## Tenant isolation rules

Tenant isolation is mandatory. AWS prescriptive guidance for SaaS systems highlights that multi-tenant authorization data and decision context must be isolated or resolved per tenant to avoid cross-tenant exposure.[cite:7][cite:27][cite:40]

Required rules:

1. Every authenticated principal must have exactly one effective tenant context per request, unless the principal is a platform-scoped role.[cite:7]
2. Every resource identifier must include tenant scope.
3. Every role, group, user assignment, and policy lookup must be filtered by tenant.
4. Wildcards must never span tenant segments in resource matching.
5. Tenant-scoped policies must not reference resources of other tenants.
6. Support and platform principals must operate through explicit platform roles and guardrails only.[cite:29]
7. Shared caches must be tenant-safe and keyed with tenant dimension.
8. Audit logs must record tenant context for every protected request.
9. A request with mismatched principal tenant and resource tenant must be denied unless explicitly platform-authorized.

## Resource model

### Resource identifier format

Recommended canonical format:

```text
v2d:{service}:{region}:{tenantId}:{resourceType}/{resourceId}
```

Examples:

```text
v2d:purchase:in-south-1:tenant-42:po/po-2026-00045
v2d:finance:in-south-1:tenant-42:invoice/inv-00991
v2d:inventory:in-south-1:tenant-42:warehouse/wh-03
v2d:admin:global:tenant-42:user/usr-101
```

### Supported resource scopes

- tenant root
- module root
- resource type
- resource instance
- subresource
- attachment
- line item collection

## Evaluation algorithm

The authorization engine must implement a deterministic policy evaluation process modeled on AWS IAM request evaluation.[cite:1][cite:2][cite:29]

### Evaluation steps

1. Validate authentication and principal status.
2. Resolve effective tenant context.
3. Normalize action and resource.
4. Construct request context keys.
5. Load applicable platform guardrails.
6. Load user direct policies.
7. Load group-derived policies.
8. Load role-derived policies.
9. Load resource policies.
10. Load permissions boundary.
11. Evaluate all matching explicit deny statements first.[cite:1][cite:2]
12. If any explicit deny matches, return deny immediately.[cite:1][cite:2]
13. Evaluate matching allow statements from identity and resource categories.[cite:1]
14. Intersect matched allows with permissions boundary and guardrails.[cite:29][cite:1]
15. If any effective allow remains, allow the request; otherwise return implicit deny.[cite:2]
16. Emit authorization audit record with trace.

### Decision result contract

```json
{
  "allowed": false,
  "decision": "ExplicitDeny",
  "matchedStatements": ["DenyDeleteApprovedPO"],
  "failedConditions": [],
  "reason": "Approved purchase orders cannot be deleted",
  "tenantId": "tenant-42",
  "evaluationTraceId": "authz-7e0f4d6a"
}
```

## Authentication and authorization APIs

### Authentication APIs

#### `POST /auth/login`

Authenticate a human user with password.

#### `POST /auth/login/mfa/verify`

Verify second factor and issue session tokens.

#### `POST /auth/logout`

Revoke current session.

#### `POST /auth/logout-all`

Revoke all sessions for current principal.

#### `POST /auth/token/refresh`

Rotate refresh token and issue new access token.

#### `POST /auth/password/forgot`

Start password recovery without revealing account existence.

#### `POST /auth/password/reset`

Reset password using reset token.

#### `POST /auth/mfa/enroll`

Begin MFA enrollment.

#### `POST /auth/mfa/confirm`

Confirm MFA enrollment.

#### `POST /auth/mfa/recovery-codes/regenerate`

Regenerate recovery codes after strong re-authentication.

### Authorization APIs

#### `POST /iam/authorize`

Returns a binary allow or deny decision with optional compact trace.

#### `POST /iam/authorize/batch`

Returns decisions for multiple action-resource checks.

#### `POST /iam/simulate`

Returns verbose evaluation results for debugging and admin tooling.

### Principal and admin APIs

#### Users

- `GET /iam/users`
- `POST /iam/users`
- `GET /iam/users/{userId}`
- `PUT /iam/users/{userId}`
- `POST /iam/users/{userId}/disable`
- `POST /iam/users/{userId}/assign-role`
- `POST /iam/users/{userId}/attach-policy`
- `POST /iam/users/{userId}/reset-password`
- `POST /iam/users/{userId}/reset-mfa`

#### Groups

- `GET /iam/groups`
- `POST /iam/groups`
- `PUT /iam/groups/{groupId}`
- `POST /iam/groups/{groupId}/members`
- `DELETE /iam/groups/{groupId}/members/{userId}`
- `POST /iam/groups/{groupId}/assign-role`

#### Roles

- `GET /iam/roles`
- `POST /iam/roles`
- `GET /iam/roles/{roleId}`
- `PUT /iam/roles/{roleId}`
- `POST /iam/roles/{roleId}/attach-policy`
- `POST /iam/roles/{roleId}/set-boundary`

#### Policies

- `GET /iam/policies`
- `POST /iam/policies`
- `GET /iam/policies/{policyId}`
- `PUT /iam/policies/{policyId}`
- `POST /iam/policies/{policyId}/validate`
- `POST /iam/policies/{policyId}/publish`

#### Service principals

- `GET /iam/service-principals`
- `POST /iam/service-principals`
- `PUT /iam/service-principals/{principalId}`
- `POST /iam/service-principals/{principalId}/rotate-secret`
- `POST /iam/service-principals/{principalId}/disable`
- `POST /iam/service-principals/{principalId}/assign-role`

#### Audit

- `GET /iam/audit/events`
- `GET /iam/audit/decisions`
- `GET /iam/audit/decisions/{traceId}`

## Admin workflows

### User onboarding workflow

1. Tenant admin creates user.
2. User is assigned base role or group.
3. MFA requirement is determined by role or tenant policy.
4. User receives activation or password setup link.
5. User completes first login and optionally enrolls MFA.
6. Audit records are written for creation, assignment, and activation.

### Role creation workflow

1. Tenant security admin creates role.
2. Role is assigned one or more managed policies.
3. Role is checked against creator’s permissions boundary.[cite:29]
4. Validation ensures tenant-safe resource references.
5. Role becomes assignable only after publish or activation.

### Policy creation workflow

1. Admin drafts policy JSON.
2. Policy validator checks grammar, actions, resources, and tenant scope.[cite:16][cite:33]
3. Simulator evaluates representative test requests.[cite:1]
4. Admin publishes policy version.
5. Audit log records author, diff, publish time, and affected tenant.

### MFA reset workflow

1. Tenant security admin requests MFA reset for user.
2. System requires admin MFA and reason code.
3. User MFA enrollment is invalidated.
4. User is forced through re-enrollment on next login.
5. Notifications and audit logs are emitted.

### Service credential rotation workflow

1. Admin or automated process requests secret rotation.
2. New credential is created and shown once.
3. Old credential remains active only during bounded overlap window if required.
4. Old credential is revoked after overlap.
5. Rotation event is audited.

## Audit logging

Audit logging is mandatory for authentication, authorization, and administrative changes.

### Event categories

- authentication events
- MFA events
- password and recovery events
- authorization decisions
- role and policy administration
- service credential lifecycle events
- support and break-glass access events

### Required audit fields

- `event_id`
- `event_type`
- `timestamp`
- `tenant_id`
- `principal_id`
- `principal_type`
- `session_id` nullable
- `target_type` nullable
- `target_id` nullable
- `action`
- `resource`
- `allowed` nullable
- `decision_type` nullable
- `matched_statement_sids` nullable
- `source_ip`
- `user_agent` or client identifier
- `reason_code` nullable
- `metadata_json`

### Authorization decision log fields

- `evaluation_trace_id`
- `matched_policy_ids`
- `failed_conditions`
- `boundary_id`
- `guardrail_ids`
- `latency_ms`

### Audit requirements

- Logs must be append-only or strongly tamper-evident.
- Sensitive secrets must never be written to logs.
- Audit retention must be tenant-configurable within platform limits.
- Support and break-glass events must be easy to filter.

## Data model

The first implementation should use PostgreSQL with JSONB where flexible policy and attribute storage is beneficial.

### Core tables

- `iam_tenants`
- `iam_principals`
- `iam_users`
- `iam_service_principals`
- `iam_groups`
- `iam_user_groups`
- `iam_roles`
- `iam_role_policies`
- `iam_user_roles`
- `iam_service_roles`
- `iam_policies`
- `iam_policy_versions`
- `iam_boundaries`
- `iam_resource_policies`
- `iam_resource_registry`
- `iam_sessions`
- `iam_refresh_tokens`
- `iam_password_reset_tokens`
- `iam_mfa_factors`
- `iam_mfa_recovery_codes`
- `iam_authorization_audit`
- `iam_admin_audit`

### Table details

#### `iam_principals`

Shared principal metadata:

- `principal_id` PK
- `tenant_id` nullable for platform principal
- `principal_type`
- `status`
- `display_name`
- `attributes_json`
- `created_at`
- `updated_at`

#### `iam_users`

- `user_id` PK references principal
- `username`
- `email`
- `password_hash`
- `password_changed_at`
- `locked_until`
- `failed_login_count`
- `mfa_required`
- `last_login_at`

#### `iam_service_principals`

- `service_principal_id` PK references principal
- `client_id`
- `secret_hash` nullable when asymmetric auth used
- `credential_type`
- `last_rotated_at`
- `expires_at` nullable

#### `iam_groups`

- `group_id`
- `tenant_id`
- `name`
- `description`

#### `iam_roles`

- `role_id`
- `tenant_id` nullable for platform roles
- `name`
- `description`
- `role_type`
- `boundary_id` nullable
- `is_assignable`
- `is_system`

#### `iam_policies`

- `policy_id`
- `tenant_id` nullable
- `name`
- `policy_type`
- `status`
- `current_version_id`
- `created_by`

#### `iam_policy_versions`

- `policy_version_id`
- `policy_id`
- `version_label`
- `document_json`
- `checksum`
- `published_at`
- `published_by`

#### `iam_sessions`

- `session_id`
- `principal_id`
- `tenant_id`
- `auth_time`
- `mfa_at` nullable
- `session_type`
- `source_ip`
- `user_agent`
- `idle_expires_at`
- `absolute_expires_at`
- `revoked_at` nullable
- `revocation_reason` nullable

#### `iam_refresh_tokens`

- `refresh_token_id`
- `session_id`
- `token_hash`
- `issued_at`
- `expires_at`
- `rotated_from_id` nullable
- `revoked_at` nullable
- `replay_detected_at` nullable

### Index requirements

- unique `(tenant_id, username)` on users
- unique `(tenant_id, email)` on users
- unique `(tenant_id, name)` on groups and roles
- unique `client_id` on service principals
- GIN indexes on `attributes_json` and policy `document_json`
- composite index on audit tables by `(tenant_id, timestamp desc)`
- composite index on authorization audit by `(tenant_id, principal_id, action, timestamp desc)`

## Security requirements

### General requirements

- All secrets must be encrypted at rest or stored as secure hashes where one-way comparison is sufficient.
- All IAM APIs must require TLS.
- All state-changing admin operations must require CSRF-safe or token-safe protections depending on client model.
- Rate limiting must be applied to login, recovery, MFA verification, and token refresh endpoints.
- Tenant context must never be accepted from untrusted client input without validation against authenticated claims and server-side routing.

### Authorization security requirements

- Explicit deny must always win.[cite:1][cite:2]
- Missing allow must produce implicit deny.[cite:2]
- Boundaries must cap delegated permissions and never grant permissions independently.[cite:29]
- Resource and action strings must be normalized before matching.
- Policy validation must reject unsupported operators, malformed resources, and cross-tenant references.[cite:16][cite:33][cite:27]

### Authentication security requirements

- Password and MFA secrets must never be logged.
- Session fixation must be prevented by issuing new session context after login and step-up authentication.
- Refresh token replay must trigger revocation and audit.
- Recovery flows must be resistant to account enumeration.

## Validation rules

The coding agent must implement strict validation for policies, assignments, sessions, and credentials.

### Policy validation rules

- `Version` must be supported.
- `Statement` must be a non-empty array.
- `Effect` must be `Allow` or `Deny`.
- Every action must exist in catalog or use approved wildcard syntax.[cite:9]
- Every resource must match canonical resource syntax.
- Every tenant-scoped resource must include tenant segment.
- Condition operators must be in supported set.[cite:33]
- `Principal` field allowed only in resource policies.
- Duplicate `Sid` values in one policy are rejected.
- Policy size limit must be enforced to prevent abuse.

### Assignment validation rules

- Cross-tenant role assignment is rejected.
- Boundary must belong to same tenant or platform scope.
- Tenant admin cannot assign roles exceeding boundary.[cite:29]
- Disabled principals cannot receive active sessions.

### Session validation rules

- Access token must map to active non-revoked session.
- Refresh token must be single-use per rotation cycle.
- Support sessions must include reason code and support flag.
- Break-glass sessions must have short absolute expiry.

## Sample policies

### Policy: inventory manager only within assigned plants

```json
{
  "Version": "2026-01-01",
  "Statement": [
    {
      "Sid": "AllowInventoryManagementInAssignedPlants",
      "Effect": "Allow",
      "Action": [
        "inventory:item.read",
        "inventory:item.update",
        "inventory:stock.read",
        "inventory:stock.adjust",
        "inventory:stock.transfer"
      ],
      "Resource": [
        "v2d:inventory:*:tenant-42:item/*",
        "v2d:inventory:*:tenant-42:stock/*"
      ],
      "Condition": {
        "ForAnyValue:StringEquals": {
          "v2d:user.plants": "${v2d:resource.plantId}"
        }
      }
    }
  ]
}
```

### Policy: deny deleting approved purchase orders

```json
{
  "Version": "2026-01-01",
  "Statement": [
    {
      "Sid": "DenyDeleteApprovedPO",
      "Effect": "Deny",
      "Action": "purchase:po.delete",
      "Resource": "v2d:purchase:*:tenant-42:po/*",
      "Condition": {
        "StringEquals": {
          "v2d:resource.status": "approved"
        }
      }
    }
  ]
}
```

### Policy: finance posting requires MFA

```json
{
  "Version": "2026-01-01",
  "Statement": [
    {
      "Sid": "AllowFinancePostingWithMFA",
      "Effect": "Allow",
      "Action": [
        "finance:invoice.read",
        "finance:invoice.post",
        "finance:invoice.unpost"
      ],
      "Resource": "v2d:finance:*:tenant-42:invoice/*",
      "Condition": {
        "StringEquals": {
          "v2d:user.department": "finance"
        },
        "Bool": {
          "v2d:request.mfa": true
        }
      }
    }
  ]
}
```

## Acceptance criteria

The implementation is complete only when all of the following are true.

- Human users can authenticate with password and MFA where required.
- Service principals can authenticate with managed service credentials.
- Password reset and MFA recovery flows are functional and audited.
- Access decisions follow explicit deny precedence in all tests.[cite:1][cite:2]
- Missing allow results in implicit deny.[cite:2]
- Permissions boundaries reduce effective permissions correctly.[cite:29]
- RBAC and ABAC conditions work together in the same evaluation engine.[cite:7][cite:32][cite:33]
- Tenant isolation prevents cross-tenant access even with wildcard resources.[cite:7][cite:27]
- Policy simulator returns matched statements, boundary effects, and failed conditions.[cite:1][cite:38]
- All state-changing admin workflows are audited.
- MFA is enforced for designated sensitive actions.[cite:32][cite:41]
- Token rotation and revocation rules are implemented correctly.
- API responses and DB constraints prevent invalid cross-tenant assignments.

## Testing requirements

The coding agent should create automated tests for:

- login success and failure paths
- MFA enrollment and verification
- password reset and recovery code flows
- token rotation and replay detection
- allow, deny, and implicit deny authorization cases
- boundary-restricted role creation
- tenant wildcard escape attempts
- cross-tenant resource access attempts
- simulator explanation output
- support and break-glass session tagging

## Open implementation questions

The following questions should be resolved before final coding freeze.

1. Should access tokens be JWTs with compact claims or opaque tokens with server-side lookup for fresher authorization state?
2. Should the first release support per-tenant policy store partitioning logically only in PostgreSQL, or physically separate stores for enterprise tenants, as AWS SaaS guidance suggests for stronger isolation?[cite:7]
3. Should WebAuthn be included in v1 or deferred to v1.1?
4. Should tenant admins be allowed to author custom condition expressions, or only compose from approved templates?
5. How much authorization state should be embedded in tokens versus fetched at request time to reduce stale permission risk?
6. Should resource attributes be read directly from business tables during authorization, or denormalized into a dedicated resource registry for performance and consistency?
7. What is the required audit retention period per tenant plan and compliance tier?
8. Should support access use impersonation, delegated session assumption, or a read-only proxy model?
9. How should emergency break-glass approval be governed outside the technical enforcement path?
10. Which ERP modules will be in the initial action catalog and which will be onboarded incrementally?

## Implementation summary

The V2D-ERP IAM system must be implemented as a reusable authorization platform for the entire ERP rather than a collection of module-specific permission checks. The resulting system should combine request-based policy evaluation, explicit deny semantics, hybrid RBAC plus ABAC, tenant-safe resource scoping, MFA-aware sensitive action controls, auditable admin workflows, and a simulator-friendly decision engine aligned with core AWS IAM design principles.[cite:1][cite:7][cite:29][cite:42]
