# V2D-ERP API — paths, versioning, and aliases

**Status:** active convention · in force from R3 (2026-05-10).

This document describes the URL contract for the V2D-ERP HTTP API.

---

## 1. Two parallel paths to every endpoint

Every endpoint in the API is reachable at **two equivalent URLs**:

1. **Legacy / module path** — `/api/v1/<module>/…`
2. **Suite-prefixed alias** — `/api/v1/<suite>/<module>/…`

Both paths invoke the **same handler**. There is no behavioural
difference. The choice is purely an organisational preference for
the integrator.

### 1.1 Examples

| Module path (legacy) | Suite-prefixed alias |
|---|---|
| `POST /api/v1/production/orders` | `POST /api/v1/ppq/production/orders` |
| `GET  /api/v1/inventory/balances` | `GET  /api/v1/mmi/inventory/balances` |
| `POST /api/v1/finance/invoices` | `POST /api/v1/anc/finance/invoices` |
| `GET  /api/v1/sales/orders` | `GET  /api/v1/snm/sales/orders` |
| `GET  /api/v1/analytics/kpis` | `GET  /api/v1/aai/analytics/kpis` |
| `GET  /api/v1/master/boms` | `GET  /api/v1/ppq/master/boms` *and* `GET /api/v1/snm/master/boms` |

The lower-case suite code is the SKU code with the `V2D-` prefix
dropped: `ppq`, `mmi`, `anc`, `hrm`, `snm`, `aai`, `aid`.

### 1.2 The `master` module is dual-mounted

`app.modules.master` houses both **PPQ-side** master data
(BoM · routing · recipe) and **SNM-side** master data
(style · spec · consumption rule). Because the suite-alias is at
the *module* level (R3 doesn't do per-endpoint splitting), every
master endpoint is reachable under both `/api/v1/ppq/master/…`
**and** `/api/v1/snm/master/…`. Pick whichever reads better in
your client; behaviour is identical.

A future refactor (R4 facade or finer aliasing) may split the
master endpoints suite-by-suite. Until then, both paths are stable.

---

## 2. Stability guarantees

### 2.1 Legacy paths are forever

The `/api/v1/<module>/…` paths **will not be removed in v1**. Any
client integrated against them today continues to work without
change.

### 2.2 Suite aliases are forever

Once added, a suite-prefixed alias is also a stable contract. R3
mounts will not be silently revoked.

### 2.3 New endpoints get both paths automatically

Whenever a new endpoint is added to a module router, the suite
alias is generated automatically at app start (see
`app/main.py::_build_suite_alias_router`). Authors do **not** need
to register aliases by hand.

---

## 3. Behavioural notes

- **Handler identity** — The alias path invokes the *same* Python
  callable as the legacy path. Dependencies (auth, tenant scoping,
  RBAC) are introspected from the handler signature and run
  identically.
- **Tenant scoping** — Both paths consult `current_setting('app.tenant_id')`
  the same way. RLS policies enforce isolation at the row level
  regardless of URL.
- **Rate limiting / quotas** — Treated as a single endpoint.
  Calling the alias does *not* double a tenant's quota.
- **OpenAPI** — Aliased operations carry the suite tag (e.g.
  `V2D-PPQ`) so the Swagger UI groups them under the suite. Their
  `operationId` is namespaced (`ppq_*`, `mmi_*`, …) to stay unique
  in the schema.

---

## 4. When to use which path

| Use the **legacy module path** if… | Use the **suite-prefixed alias** if… |
|---|---|
| You're integrating against a single resource and the module name is well-known | You're building a per-suite SDK or want code-org by suite |
| You're following an older guide / sample / test | You're licensing a single suite (e.g. only V2D-MMI) and want the URL to advertise that |
| You're calling from low-level scripts where one extra path segment is noise | You want endpoints grouped under their owning suite in API docs |

---

## 5. Health endpoint

`GET /api/v1/healthz` — top-level, **not** behind any suite. Returns
`{"status": "ok", "db": <bool>, "pgvector": <ext-version>, "env": "..."}`.

---

## 6. Version policy

- **Minor changes** (new endpoints, new fields on existing
  responses) — additive, no version bump.
- **Breaking changes** (removed fields, changed status codes,
  renamed endpoints) — would land at `/api/v2/…`. There is no v2
  scheduled.

---

*See `docs/rebranding_plan.md` §4-R3 for the rationale and the next
phases that build on this convention.*
