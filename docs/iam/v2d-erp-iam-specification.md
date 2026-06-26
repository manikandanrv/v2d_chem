# V2D-ERP IAM Specification

## Purpose

This document defines the Identity and Access Management (IAM) architecture for V2D-ERP. It is intended to be implementation-ready for a coding agent and engineering team building a multi-tenant authorization system with AWS IAM-inspired policy semantics, explicit action modeling, tenant isolation, CRUD and workflow permissions, delegated administration, and auditability.[cite:1][cite:16][cite:29]

The specification adopts the AWS IAM mental model of evaluating a request against policies, requiring an applicable allow, and always honoring explicit deny over allow. It also adopts the idea of permissions boundaries to cap what delegated administrators can grant, which is especially important in a multi-tenant SaaS ERP.[cite:1][cite:2][cite:29]

## Goals

The V2D-ERP IAM system must satisfy the following goals:[cite:1][cite:7][cite:29]

- Enforce strict tenant isolation for all users, services, and delegated administrators.[cite:7][cite:27]
- Support fine-grained action-based permissions, including CRUD and workflow operations.[cite:9][cite:17]
- Allow policy-based authorization rather than relying only on static roles.[cite:16][cite:17]
- Support RBAC and ABAC together to avoid role explosion in large ERP deployments.[cite:7][cite:13][cite:24]
- Provide delegated tenant administration with permissions boundaries.[cite:29]
- Produce explainable authorization decisions for debugging, simulation, and audit.[cite:1][cite:2]
- Be suitable for platform-level, tenant-level, module-level, record-level, and future field-level control.[cite:9][cite:17]

## Non-Goals

The first implementation phase should not attempt to solve every future authorization problem. The following are explicitly out of scope for the initial version unless separately prioritized:[cite:7][cite:17]

- Cross-tenant collaboration models where a single user can operate on behalf of multiple unrelated tenants in one request context.[cite:7]
- Full field-level masking and redaction policies for every entity attribute.[cite:17]
- Just-in-time privileged access approval workflows.[cite:29]
- End-user policy authoring with arbitrary custom operators beyond the supported policy grammar in this document.[cite:16]

## Design Principles

### Policy-first authorization

Authorization is policy-based, not role-table-based. Roles are attachment points for policies, but policies are the source of truth for permissions, following the AWS IAM approach of evaluating policy statements with `Effect`, `Action`, `Resource`, and `Condition` elements.[cite:16][cite:17]

### Explicit deny precedence

Any matching explicit deny must override all matching allows. This is a core rule in AWS IAM evaluation logic and must be implemented exactly in V2D-ERP to support separation of duties, workflow lock rules, and platform guardrails.[cite:1][cite:2]

### Tenant isolation by default

Every authorization request must include tenant context, and every resource evaluated by the engine must be tenant-qualified. AWS prescriptive guidance for SaaS authorization emphasizes tenant-aware evaluation and strong isolation boundaries in multi-tenant systems.[cite:7][cite:27]

### Action-based permissions

Permissions must be modeled as explicit actions rather than only generic CRUD labels. AWS service authorization models access via service-specific actions, resources, and condition keys, which is the correct design pattern for ERP workflows such as approve, post, cancel, receive, or close.[cite:9][cite:17]

### Explainable decisions

Every allow or deny decision must be traceable to the matched statements, evaluated conditions, and effective boundaries. This supports policy simulation, debugging, audit, and secure delegated administration.[cite:1][cite:29]

## Core Authorization Model

Every authorization decision is evaluated against this tuple:

- Principal
- Action
- Resource
- Context

This follows the same conceptual structure used by AWS IAM, where policies are evaluated against a request defined by who is making the call, what action is requested, which resource is targeted, and what contextual condition keys are present.[cite:1][cite:16][cite:17]

### Principal

A principal is the authenticated actor requesting access. Supported principal types:

- Human user
- Service account
- Internal system service
- Delegated support session
- Scheduled automation agent

Each principal must have:

- `principal_id`
- `principal_type`
- `tenant_id` or `platform` scope
- attached roles
- attached groups
- effective policies
- effective permissions boundary, if any
- identity attributes for ABAC evaluation

### Action

An action is a verb representing an operation on a resource. Actions must be namespaced by ERP module and entity so that the action catalog is explicit, searchable, and stable over time, similar to AWS service action catalogs.[cite:9][cite:17]

Action format:

```text
{service}:{resource}.{verb}
```

Examples:

```text
inventory:item.read
inventory:item.update
inventory:stock.adjust
purchase:po.create
purchase:po.submit
purchase:po.approve
finance:invoice.post
admin:user.assign-role
admin:policy.manage
```

### Resource

A resource is the protected object being acted on. Resources must use a canonical identifier format inspired by AWS ARN conventions, so policies can support exact matching and wildcard matching in a consistent way.[cite:9][cite:17]

Recommended format:

```text
v2d:{service}:{region}:{tenantId}:{resourceType}/{resourceId}
```

Examples:

```text
v2d:inventory:in-south-1:tenant-42:warehouse/wh-12
v2d:inventory:in-south-1:tenant-42:item/item-991
v2d:purchase:in-south-1:tenant-42:po/po-2026-00452
v2d:finance:in-south-1:tenant-42:invoice/inv-8821
v2d:admin:global:tenant-42:user/usr-101
```

### Context

Context contains request-time attributes used by policy conditions. AWS IAM relies on condition keys for contextual evaluation, and the same model should be adopted here for scalable ABAC.[cite:17][cite:7][cite:13]

Examples of context attributes:

- `v2d:tenantId`
- `v2d:user.id`
- `v2d:user.role`
- `v2d:user.department`
- `v2d:user.location`
- `v2d:user.costCenter`
- `v2d:user.plants`
- `v2d:user.isTenantAdmin`
- `v2d:resource.ownerId`
- `v2d:resource.department`
- `v2d:resource.plantId`
- `v2d:resource.status`
- `v2d:resource.sensitivity`
- `v2d:request.time`
- `v2d:request.ip`
- `v2d:request.mfa`
- `v2d:request.channel`
- `v2d:env.region`
- `v2d:env.mode`

## Authorization Layers

The IAM system must evaluate permissions using four layers of control, modeled after AWS-style policy evaluation and boundary semantics:[cite:1][cite:2][cite:29]

1. Platform guardrails
2. Identity policies
3. Resource policies
4. Permissions boundaries

### 1. Platform guardrails

Platform guardrails are global restrictions imposed by the V2D-ERP SaaS platform. These act like organization-level restrictions and are never bypassable by tenant administrators. They reduce effective permissions by intersection, rather than granting permissions themselves.[cite:1][cite:29]

Examples:

- Tenant users can never invoke platform super-admin APIs.
- Support staff can read tenant diagnostics only through support-specific audited endpoints.
- Production payroll export can never be accessed without MFA.
- No tenant-scoped principal can reference another tenant's resources.

### 2. Identity policies

Identity policies are attached to users, groups, or roles and define allow or deny permissions. This mirrors standard AWS IAM policy attachment patterns.[cite:17]

Examples:

- Buyer role can create and submit purchase orders.
- Inventory manager role can adjust stock in assigned warehouses.
- Finance poster role can post invoices for a specific company code.

### 3. Resource policies

Resource policies are attached directly to protected objects or domains and should be used selectively for exceptional delegation patterns, integrations, or scoped sharing. AWS policy evaluation combines applicable identity and resource policies, while explicit deny continues to override all allows.[cite:1][cite:2]

Examples:

- A warehouse resource policy grants a 3PL integration service account permission to post goods receipt events.
- A document resource policy allows an external audit role to read archived compliance attachments.

### 4. Permissions boundaries

Permissions boundaries cap the maximum permissions that a delegated tenant administrator can assign. AWS defines boundaries as maximum permission limits that restrict effective permissions but do not independently grant access.[cite:29]

Examples:

- Tenant admin can create custom roles but cannot include `finance:invoice.post`.
- Department admin can assign inventory roles but cannot manage IAM policies.
- Security admin can rotate service credentials but cannot impersonate users.

## Effective Permission Formula

The effective decision model is:

\[
EffectivePermission = Allow(identity \cup resource) \cap boundary \cap platformGuardrails - explicitDeny
\]

This formula reflects AWS IAM’s documented combination of allow evaluation, explicit deny precedence, and boundary-style intersection semantics.[cite:1][cite:2][cite:29]

## Policy Language

### Policy format

Policies must be stored and exchanged as JSON documents with AWS IAM-inspired structure. AWS documents a formal grammar for JSON policies, and reusing the same conceptual model improves readability, tooling, and implementation predictability.[cite:16][cite:17]

Policy schema:

```json
{
  "Version": "2026-01-01",
  "Statement": [
    {
      "Sid": "AllowBuyerPOCrudWithinTenant",
      "Effect": "Allow",
      "Action": [
        "purchase:po.create",
        "purchase:po.read",
        "purchase:po.update"
      ],
      "Resource": [
        "v2d:purchase:in-south-1:tenant-42:po/*"
      ],
      "Condition": {
        "StringEquals": {
          "v2d:tenantId": "tenant-42",
          "v2d:user.department": "procurement"
        }
      }
    },
    {
      "Sid": "DenyDeleteApprovedPO",
      "Effect": "Deny",
      "Action": "purchase:po.delete",
      "Resource": "v2d:purchase:in-south-1:tenant-42:po/*",
      "Condition": {
        "StringEquals": {
          "v2d:resource.status": "approved"
        }
      }
    }
  ]
}
```

### Supported top-level fields

| Field | Type | Required | Notes |
|---|---|---:|---|
| `Version` | string | Yes | Policy language version for parser compatibility. |
| `Statement` | array | Yes | One or more policy statements. |

### Supported statement fields

| Field | Type | Required | Notes |
|---|---|---:|---|
| `Sid` | string | No | Stable statement identifier for debugging. |
| `Effect` | string | Yes | `Allow` or `Deny`. |
| `Action` | string or array | Yes | One or more actions, wildcard supported. |
| `Resource` | string or array | Yes | One or more resources, wildcard supported. |
| `Condition` | object | No | Operator-to-key map for contextual evaluation. |
| `Principal` | string or array | No | Reserved initially for resource policies only. |

### Reserved future fields

The parser should reserve but not initially require support for:

- `NotAction`
- `NotResource`
- `NotPrincipal`

These are present in AWS IAM grammar but should be deferred until the evaluator, simulator, and admin UI are mature enough to safely support them.[cite:16]

## Policy Matching Semantics

### Action matching

Action matching rules:

- Exact match is supported.
- Suffix wildcard is supported, such as `purchase:po.*`.
- Service wildcard is supported, such as `inventory:*`.
- Global wildcard `*` is supported only for platform-managed policies and boundary definitions.

Examples:

- `purchase:po.read` matches only `purchase:po.read`
- `purchase:po.*` matches `purchase:po.read`, `purchase:po.create`, `purchase:po.approve`
- `purchase:*` matches every purchase action

### Resource matching

Resource matching rules:

- Exact match is supported.
- Trailing wildcard segments are supported.
- Wildcards must not allow cross-tenant matching when the tenant segment differs.
- Resource parser must normalize case and separators consistently before evaluation.

Examples:

- `v2d:purchase:in-south-1:tenant-42:po/po-1`
- `v2d:purchase:in-south-1:tenant-42:po/*`
- `v2d:purchase:*:tenant-42:po/*`

### Condition matching

Condition matching follows a keyed operator model similar to AWS IAM condition evaluation.[cite:17]

Initial supported operators:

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

### Condition evaluation rules

- All operators inside one statement must evaluate to true for the statement to match.
- All keys inside one operator block must evaluate to true.
- Missing keys evaluate as non-match unless operator semantics explicitly support null-safe behavior in a future phase.
- Array-valued subject or resource attributes must support `ForAnyValue` and `ForAllValues` semantics.

## Entity Model

The IAM domain model must contain the following entities.

### Tenant

Represents a customer isolation boundary.

Required fields:

- `tenant_id`
- `tenant_code`
- `tenant_name`
- `status`
- `plan`
- `region`
- `created_at`
- `updated_at`

### User

Represents a human identity.

Required fields:

- `user_id`
- `tenant_id`
- `username`
- `email`
- `status`
- `department`
- `location`
- `cost_center`
- `mfa_enabled`
- `attributes_json`
- `created_at`
- `updated_at`

### Service Account

Represents a non-human identity used by APIs, jobs, devices, or integrations.

Required fields:

- `service_account_id`
- `tenant_id`
- `name`
- `client_id`
- `status`
- `scopes_json`
- `attributes_json`
- `created_at`
- `updated_at`

### Group

Represents a collection of principals used for policy and role assignment.

Required fields:

- `group_id`
- `tenant_id`
- `name`
- `description`
- `created_at`
- `updated_at`

### Role

Represents a named collection of policies.

Required fields:

- `role_id`
- `tenant_id`
- `name`
- `description`
- `role_type` (`system`, `managed`, `custom`)
- `is_assignable`
- `boundary_id` nullable
- `created_by`
- `created_at`
- `updated_at`

### Policy

Represents a policy document.

Required fields:

- `policy_id`
- `tenant_id` nullable for platform policies
- `name`
- `description`
- `policy_type` (`managed`, `inline`, `resource`, `boundary`, `guardrail`)
- `version`
- `document_json`
- `is_system`
- `status`
- `created_by`
- `created_at`
- `updated_at`

### Resource Metadata

Represents normalized attributes extracted from domain resources for ABAC evaluation.

Required fields:

- `resource_key`
- `tenant_id`
- `service`
- `resource_type`
- `resource_id`
- `attributes_json`
- `owner_principal_id` nullable
- `created_at`
- `updated_at`

## Relationship Model

Required many-to-many mappings:

- user to groups
- user to roles
- group to roles
- role to policies
- principal to inline policies
- resource to resource policies

Required one-to-one or optional relationships:

- role to permissions boundary
- principal to permissions boundary override

## Role Strategy

Roles are important for administration and UX, but must remain policy containers rather than the sole source of truth. This follows AWS IAM’s policy-centric model and prevents excessive role proliferation.[cite:17][cite:24]

### System roles

Examples:

- `platform.super-admin`
- `platform.support.readonly`
- `tenant.admin`
- `tenant.security-admin`
- `tenant.auditor`
- `inventory.manager`
- `buyer`
- `finance.poster`
- `production.planner`

### Custom roles

Tenant admins may create custom roles only within their allowed permissions boundary. This mirrors AWS delegated administration patterns where maximum grantable permissions are capped by boundaries.[cite:29]

### Role composition rules

- A role may have multiple managed policies.
- A role may optionally have one inline policy for tenant-specific exceptions.
- A role may optionally have one assigned permissions boundary.
- A role cannot reference policies from another tenant.
- Platform-owned system roles are immutable to tenant admins.

## Action Catalog

The action catalog must be explicit, versioned, and centrally registered. AWS service authorization references organize permissions around action catalogs, resources, and condition keys; V2D-ERP should do the same for internal modules.[cite:9]

### Naming standard

```text
{service}:{resource}.{verb}
```

### CRUD actions

Every major entity should support explicit CRUD-style permissions where appropriate:

- `.create`
- `.read`
- `.update`
- `.delete`
- `.list`
- `.export`
- `.import`

### Workflow actions

ERP workflows require non-CRUD permissions. Recommended workflow verbs:

- `.submit`
- `.approve`
- `.reject`
- `.cancel`
- `.close`
- `.reopen`
- `.post`
- `.unpost`
- `.allocate`
- `.issue`
- `.receive`
- `.confirm`
- `.release`
- `.lock`
- `.unlock`

### Administrative actions

Administrative verbs:

- `admin:user.create`
- `admin:user.disable`
- `admin:user.assign-role`
- `admin:group.manage-members`
- `admin:role.create`
- `admin:role.assign`
- `admin:policy.manage`
- `admin:audit.read`
- `admin:tenant.configure`
- `admin:session.impersonate`

### Example action matrix

| Module | Resource | Sample actions |
|---|---|---|
| Inventory | item | `inventory:item.create`, `inventory:item.read`, `inventory:item.update`, `inventory:item.delete` |
| Inventory | stock | `inventory:stock.read`, `inventory:stock.adjust`, `inventory:stock.transfer` |
| Purchase | po | `purchase:po.create`, `purchase:po.read`, `purchase:po.update`, `purchase:po.submit`, `purchase:po.approve`, `purchase:po.cancel` |
| Sales | so | `sales:so.create`, `sales:so.read`, `sales:so.update`, `sales:so.approve`, `sales:so.close` |
| Finance | invoice | `finance:invoice.create`, `finance:invoice.read`, `finance:invoice.update`, `finance:invoice.post`, `finance:invoice.unpost` |
| Manufacturing | workorder | `mfg:workorder.create`, `mfg:workorder.read`, `mfg:workorder.release`, `mfg:workorder.close` |
| Admin | policy | `admin:policy.read`, `admin:policy.manage` |

## Resource Model

The resource model must support policy evaluation at multiple scopes.

### Supported scopes

- Tenant scope
- Module scope
- Resource type scope
- Record scope
- Subresource scope
- Future field scope

### Scope patterns

Examples:

```text
v2d:tenant:global:tenant-42:tenant/root
v2d:purchase:in-south-1:tenant-42:module/root
v2d:purchase:in-south-1:tenant-42:po/*
v2d:purchase:in-south-1:tenant-42:po/po-2026-00452
v2d:purchase:in-south-1:tenant-42:po/po-2026-00452/attachment/*
```

### Resource hierarchy guidance

A domain service should expose resources at these levels when relevant:

- module root
- entity type
- entity instance
- subresource
- attachment
- approval object
- line item collection

## ABAC Model

V2D-ERP must support attribute-based conditions in addition to role-based access. AWS prescriptive guidance for SaaS authorization specifically presents RBAC and ABAC combinations as practical patterns for multi-tenant applications.[cite:7][cite:13][cite:24]

### Subject attributes

- department
- business unit
- location
- plant list
- cost center
- employment type
- manager id
- tenant admin flag
- MFA state

### Resource attributes

- owner user id
- department
- company code
- plant id
- warehouse id
- workflow status
- sensitivity classification
- document category

### Request attributes

- request channel
- client app
- IP range
- time of day
- emergency mode

### Example ABAC rules

- Users may read only records belonging to their department.
- Stock adjustment is allowed only in plants assigned to the user.
- Invoice posting requires MFA and finance department membership.
- Payroll exports are denied outside approved office IP ranges.

## Tenant Isolation Rules

The following isolation rules are mandatory for every request:[cite:7][cite:27]

1. Every request must resolve a single effective tenant context before authorization begins.[cite:7]
2. Every resource string must include the tenant segment.[cite:27]
3. No policy attached to a tenant principal may match resources belonging to another tenant.[cite:7][cite:27]
4. Wildcards must not be able to span tenant segments.[cite:27]
5. Platform-level principals must operate only through explicitly designated platform roles and guardrailed actions.[cite:1][cite:29]
6. Support or break-glass access must be separately audited and time-bound by process, even if the first release enforces only the audit flag technically.[cite:29]

## Evaluation Algorithm

The policy engine must follow a deterministic evaluation sequence modeled after AWS IAM request evaluation.[cite:1][cite:2][cite:29]

### Input

The evaluator receives:

```json
{
  "principal": {
    "id": "usr-101",
    "type": "user",
    "tenantId": "tenant-42",
    "attributes": {
      "department": "procurement",
      "plants": ["plant-1", "plant-2"],
      "mfa": true
    }
  },
  "action": "purchase:po.approve",
  "resource": "v2d:purchase:in-south-1:tenant-42:po/po-2026-00452",
  "resourceAttributes": {
    "department": "procurement",
    "status": "submitted",
    "plantId": "plant-1"
  },
  "context": {
    "ip": "203.0.113.10",
    "channel": "web",
    "time": "2026-05-14T06:30:00Z"
  }
}
```

### Steps

1. Authenticate principal.
2. Resolve the effective tenant context.
3. Normalize action and resource identifiers.
4. Load platform guardrails.
5. Load user policies, group policies, role policies, and inline policies.
6. Load resource policies, if any.
7. Load applicable permissions boundary, if any.
8. Evaluate all matching explicit deny statements.
9. If any explicit deny matches, return deny immediately.[cite:1][cite:2]
10. Evaluate matching allow statements from identity and resource policies.[cite:1][cite:2]
11. Intersect allowed set with permissions boundary and platform guardrails.[cite:29][cite:1]
12. If at least one effective allow remains, return allow; otherwise return implicit deny.[cite:1][cite:2]
13. Emit audit log with full evaluation trace.

### Decision output

The evaluator must return a structured result:

```json
{
  "allowed": false,
  "decision": "ExplicitDeny",
  "matchedStatements": [
    "DenyDeleteApprovedPO"
  ],
  "reason": "Approved purchase orders cannot be deleted",
  "effectiveTenantId": "tenant-42",
  "action": "purchase:po.delete",
  "resource": "v2d:purchase:in-south-1:tenant-42:po/po-2026-00452",
  "evaluationTraceId": "authz-7e0f4d6a"
}
```

## Deny and Conflict Rules

When multiple statements match the same request, conflict resolution must obey these rules:[cite:1][cite:2][cite:29]

1. Explicit deny always wins.
2. Boundary denial by omission means no permission exists outside the boundary.[cite:29]
3. Guardrail denial by omission means the request remains denied even if an identity policy allows it.[cite:1]
4. Resource policy allow does not override explicit deny in identity or guardrail scope.[cite:1][cite:2]
5. If no allow matches, the result is implicit deny.[cite:2]

## Delegated Administration

Tenant administration must be safe by design. AWS permissions boundaries are the closest model for allowing delegated role creation without allowing privilege escalation.[cite:29]

### Delegated tenant admin capabilities

A tenant admin may be allowed to:

- create custom roles
- attach tenant-managed policies
- assign roles to users in the same tenant
- manage groups
- view policy simulator results

A tenant admin must not be allowed to:

- bypass permissions boundaries
- edit platform guardrails
- create policies that reference another tenant
- grant platform-only actions
- assign break-glass or support roles unless explicitly platform-approved

### Recommended boundaries

Examples:

- `boundary.tenant-admin.standard`
- `boundary.security-admin.standard`
- `boundary.department-admin.inventory-only`

## Audit and Observability

Every authorization decision must be logged. AWS-style explainable evaluation is operationally useful only if the system records how a decision was reached.[cite:1][cite:29]

### Required audit log fields

- `evaluation_trace_id`
- `timestamp`
- `tenant_id`
- `principal_id`
- `principal_type`
- `action`
- `resource`
- `allowed`
- `decision_type` (`ExplicitDeny`, `Allow`, `ImplicitDeny`)
- `matched_policy_ids`
- `matched_statement_sids`
- `boundary_id`
- `guardrail_ids`
- `context_json`
- `latency_ms`

### Logging requirements

- Logs must be immutable.
- Security-sensitive actions must be searchable by tenant, principal, and action.
- The simulator must be able to replay decisions from logged traces where data retention allows.
- Sensitive context fields such as secrets or raw tokens must never be logged.

## Policy Simulator

A policy simulator is strongly recommended from the first implementation milestone because AWS IAM-style systems become difficult to operate without decision introspection.[cite:1][cite:17]

### Simulator capabilities

- evaluate a hypothetical request
- show matched allows and denies
- show failed condition keys
- show effective permissions after boundary filtering
- explain implicit deny
- compare before and after policy edits

### Simulator input

- principal
- action
- resource
- optional context overrides
- optional resource attributes

### Simulator output

- final decision
- matched statements
- condition evaluation details
- boundary effect
- guardrail effect

## API Contract

The following backend APIs are recommended for the coding agent implementation.

### Authorization APIs

#### `POST /iam/authorize`

Checks one request.

Request:

```json
{
  "principalId": "usr-101",
  "principalType": "user",
  "tenantId": "tenant-42",
  "action": "purchase:po.approve",
  "resource": "v2d:purchase:in-south-1:tenant-42:po/po-2026-00452",
  "resourceAttributes": {
    "status": "submitted",
    "department": "procurement",
    "plantId": "plant-1"
  },
  "context": {
    "mfa": true,
    "ip": "203.0.113.10",
    "channel": "web"
  }
}
```

Response:

```json
{
  "allowed": true,
  "decision": "Allow",
  "matchedStatements": [
    "AllowBuyerApproveSubmittedPO"
  ],
  "evaluationTraceId": "authz-abc123"
}
```

#### `POST /iam/authorize/batch`

Checks multiple action-resource pairs for a principal.

#### `POST /iam/simulate`

Simulates a request and returns a verbose evaluation trace.

### Policy APIs

- `GET /iam/policies`
- `POST /iam/policies`
- `GET /iam/policies/{policyId}`
- `PUT /iam/policies/{policyId}`
- `POST /iam/policies/{policyId}/versions`
- `POST /iam/policies/{policyId}/validate`

### Role APIs

- `GET /iam/roles`
- `POST /iam/roles`
- `GET /iam/roles/{roleId}`
- `PUT /iam/roles/{roleId}`
- `POST /iam/roles/{roleId}/attach-policy`
- `POST /iam/roles/{roleId}/set-boundary`

### Assignment APIs

- `POST /iam/users/{userId}/assign-role`
- `POST /iam/users/{userId}/attach-policy`
- `POST /iam/groups/{groupId}/assign-role`
- `POST /iam/groups/{groupId}/members`

### Audit APIs

- `GET /iam/audit/decisions`
- `GET /iam/audit/decisions/{traceId}`

## PostgreSQL Schema Blueprint

The first implementation can use PostgreSQL with JSONB for policy documents and resource attributes.

### Core tables

```sql
create table iam_tenants (
  tenant_id text primary key,
  tenant_code text unique not null,
  tenant_name text not null,
  status text not null,
  plan text not null,
  region text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table iam_users (
  user_id text primary key,
  tenant_id text not null references iam_tenants(tenant_id),
  username text not null,
  email text not null,
  status text not null,
  department text,
  location text,
  cost_center text,
  mfa_enabled boolean not null default false,
  attributes_json jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, username),
  unique (tenant_id, email)
);

create table iam_groups (
  group_id text primary key,
  tenant_id text not null references iam_tenants(tenant_id),
  name text not null,
  description text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, name)
);

create table iam_roles (
  role_id text primary key,
  tenant_id text references iam_tenants(tenant_id),
  name text not null,
  description text,
  role_type text not null,
  is_assignable boolean not null default true,
  boundary_id text,
  created_by text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, name)
);

create table iam_policies (
  policy_id text primary key,
  tenant_id text references iam_tenants(tenant_id),
  name text not null,
  description text,
  policy_type text not null,
  version text not null,
  document_json jsonb not null,
  is_system boolean not null default false,
  status text not null,
  created_by text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table iam_role_policies (
  role_id text not null references iam_roles(role_id) on delete cascade,
  policy_id text not null references iam_policies(policy_id) on delete cascade,
  primary key (role_id, policy_id)
);

create table iam_user_roles (
  user_id text not null references iam_users(user_id) on delete cascade,
  role_id text not null references iam_roles(role_id) on delete cascade,
  primary key (user_id, role_id)
);

create table iam_user_groups (
  user_id text not null references iam_users(user_id) on delete cascade,
  group_id text not null references iam_groups(group_id) on delete cascade,
  primary key (user_id, group_id)
);

create table iam_group_roles (
  group_id text not null references iam_groups(group_id) on delete cascade,
  role_id text not null references iam_roles(role_id) on delete cascade,
  primary key (group_id, role_id)
);

create table iam_resource_registry (
  resource_key text primary key,
  tenant_id text not null references iam_tenants(tenant_id),
  service text not null,
  resource_type text not null,
  resource_id text not null,
  attributes_json jsonb not null default '{}'::jsonb,
  owner_principal_id text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table iam_authorization_audit (
  evaluation_trace_id text primary key,
  timestamp timestamptz not null default now(),
  tenant_id text,
  principal_id text not null,
  principal_type text not null,
  action text not null,
  resource text not null,
  allowed boolean not null,
  decision_type text not null,
  matched_policy_ids jsonb not null default '[]'::jsonb,
  matched_statement_sids jsonb not null default '[]'::jsonb,
  boundary_id text,
  guardrail_ids jsonb not null default '[]'::jsonb,
  context_json jsonb not null default '{}'::jsonb,
  latency_ms integer,
  created_at timestamptz not null default now()
);
```

### Index recommendations

Recommended indexes:

- `(tenant_id, name)` on roles and groups
- `(tenant_id, policy_type)` on policies
- GIN index on `document_json`
- GIN index on `attributes_json`
- `(tenant_id, principal_id, action, timestamp desc)` on audit logs
- `(tenant_id, service, resource_type, resource_id)` on resource registry

## Caching Strategy

IAM checks will be hot-path operations in ERP transactions, so the implementation should support careful caching while preserving correctness.

### Cacheable items

- compiled policy documents
- principal effective policy sets
- resource metadata lookups
- action catalog metadata

### Cache invalidation triggers

- user role assignment changes
- group membership changes
- policy document changes
- resource attribute changes for ABAC-sensitive entities
- permissions boundary changes

### Safety rule

Do not cache final authorization decisions across requests when request context or resource attributes can differ materially, especially for ABAC-sensitive actions.

## Security Requirements

### Authentication assumptions

IAM depends on trusted authentication input. The implementation must assume that the caller identity, tenant resolution, and session claims are already verified by the authentication layer before authorization runs.

### Mandatory protections

- Enforce tenant resolution before policy evaluation.
- Reject requests with mismatched principal tenant and resource tenant unless the principal is a platform-scoped role explicitly allowed by guardrails.[cite:7][cite:27]
- Require MFA-aware context support for policies that use `v2d:request.mfa` conditions.[cite:17]
- Prevent tenant admins from attaching policies that exceed their boundaries.[cite:29]
- Validate policy documents before persistence against the supported grammar.[cite:16]
- Record all role, policy, and boundary changes in an immutable admin audit log.

## Validation Rules

The coding agent must implement policy validation before create or update.

### Validation checklist

- `Version` is supported.
- `Statement` array is non-empty.
- Each statement has `Effect`, `Action`, and `Resource`.
- `Effect` is only `Allow` or `Deny`.
- Every action string exists in the action catalog unless wildcard syntax is valid.
- Every resource string matches the V2D resource pattern.
- Condition operators are in the supported operator set.
- Tenant-scoped policies cannot reference another tenant in `Resource`.
- Boundary policies cannot include platform-only actions unless owned by platform.
- Duplicate `Sid` values inside one policy are rejected.

## Example Policies

### Buyer policy

```json
{
  "Version": "2026-01-01",
  "Statement": [
    {
      "Sid": "AllowBuyerManageOwnDepartmentPO",
      "Effect": "Allow",
      "Action": [
        "purchase:po.create",
        "purchase:po.read",
        "purchase:po.update",
        "purchase:po.submit"
      ],
      "Resource": "v2d:purchase:*:tenant-42:po/*",
      "Condition": {
        "StringEquals": {
          "v2d:user.department": "procurement",
          "v2d:resource.department": "procurement"
        }
      }
    }
  ]
}
```

### Finance poster policy

```json
{
  "Version": "2026-01-01",
  "Statement": [
    {
      "Sid": "AllowInvoicePostingWithMFA",
      "Effect": "Allow",
      "Action": [
        "finance:invoice.read",
        "finance:invoice.post"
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

### Deny deleting approved purchase orders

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

### Tenant admin boundary

```json
{
  "Version": "2026-01-01",
  "Statement": [
    {
      "Sid": "AllowTenantAdminRoleAndUserManagement",
      "Effect": "Allow",
      "Action": [
        "admin:user.*",
        "admin:group.*",
        "admin:role.*",
        "admin:policy.read"
      ],
      "Resource": "v2d:admin:*:tenant-42:*/*"
    },
    {
      "Sid": "DenySensitivePlatformAndFinanceActions",
      "Effect": "Deny",
      "Action": [
        "admin:session.impersonate",
        "finance:invoice.post",
        "platform:*"
      ],
      "Resource": "*"
    }
  ]
}
```

## Implementation Phases

### Phase 1

Mandatory for initial release:

- tenant-aware principal model
- action catalog
- resource naming standard
- policy parser and validator
- allow and deny semantics
- wildcard matching
- condition evaluation with core operators
- boundaries
- audit log
- authorize and simulate APIs

### Phase 2

Recommended next additions:

- resource policies
- policy version comparison UI
- policy impact analysis
- field-level permissions
- temporary elevation workflow
- break-glass session controls

## Coding Agent Guidance

The coding agent should implement IAM as a separate authorization subsystem with clear boundaries from application business logic.

### Recommended service structure

- `iam_parser`
- `iam_validator`
- `iam_matcher`
- `iam_condition_engine`
- `iam_policy_resolver`
- `iam_boundary_resolver`
- `iam_authorizer`
- `iam_simulator`
- `iam_audit_logger`
- `iam_action_catalog`

### Service contract rule

Business modules should ask the IAM service a yes or no authorization question and optionally request a trace in simulation or debug mode. Business modules must not reimplement permission rules locally.

### Suggested authorize function

```python
def authorize(principal, action, resource, resource_attributes=None, context=None) -> AuthorizationDecision:
    ...
```

### Suggested simulator function

```python
def simulate(principal, action, resource, resource_attributes=None, context=None) -> AuthorizationTrace:
    ...
```

## Acceptance Criteria

The implementation is acceptable only when all of the following are true:

- Explicit deny overrides allow in every tested scenario.[cite:1][cite:2]
- Tenant wildcard matching cannot escape tenant boundaries.[cite:7][cite:27]
- Permissions boundaries restrict delegated administration correctly.[cite:29]
- A missing allow results in implicit deny.[cite:2]
- Policy simulator output explains every decision with matched statements.[cite:1]
- Audit log captures every authorization decision for protected operations.
- Action catalog is explicit and versioned.[cite:9]
- Policy validation blocks unsupported grammar and unsafe cross-tenant references.[cite:16][cite:27]

## Open Extensions

The architecture should leave room for future enhancements without breaking the initial contract:

- field-level access masks
- row filters returned to query builders
- temporary role assumption
- approval-backed privilege escalation
- integration with external policy engines if needed

## Final Requirements Summary

The V2D-ERP IAM implementation must be policy-based, multi-tenant, action-centric, boundary-aware, and auditable. Its evaluation semantics must align with AWS IAM principles of request-based policy evaluation, explicit deny precedence, and effective permission restriction by boundaries and higher-level controls.[cite:1][cite:2][cite:29]

The result should be a reusable authorization platform inside V2D-ERP rather than a module-specific permission table. This is the correct foundation for scaling ERP security across procurement, inventory, finance, manufacturing, HR, administration, APIs, and future product modules.[cite:9][cite:17][cite:24]
