# V2D-ERP

**Modular cloud ERP for textile manufacturing — by Voice2Data.**

V2D-ERP is sold as an integrated suite or as à-la-carte product
lines. Each suite owns a clear slice of the operational stack and
shares a common multi-tenant Postgres + FastAPI + React platform.

## Suites

| Code | Name | Scope |
|---|---|---|
| **V2D-ERP** | Integrated ERP | Umbrella bundle — every suite below |
| **V2D-PPQ** | Production Planning & Quality | MO lifecycle, MRP, scheduling, MES, QC, maintenance, BoM/routing/recipe |
| **V2D-MMI** | Materials Management & Inventory | Lots, locations, traceability, PR/RFQ/PO/GRN |
| **V2D-ANC** | Accounting & Controls | AR · AP · GL · payments · close · 3-way match |
| **V2D-HRM** | Human Resource Management | Employees, skills, qualifications, labor bookings |
| **V2D-SNM** | Sales & Merchandising | Inquiry → SO → shipment, styles, specs, pricing |
| **V2D-AAI** | Analytics & AI | KPI tiles, drill-downs, voice capture, doc search |
| **V2D-AID** | AI Defect Management | Loom-state QA, vision QC, defect anomaly detection (in development) |

## Repository layout

- `app/` — FastAPI backend (20 modules under `app/modules/`)
- `web/` — React + TypeScript front-end (Tailwind, TanStack Query/Router)
- `mobile/` — Flutter mobile capture app (scaffold)
- `alembic/` — Postgres migrations (Row-Level Security on every table)
- `tests/` — pytest integration + e2e (216/216 passing)
- `docs/` — design docs, user manual, valuation, rebranding plan
- `scripts/` — bootstrap, seed-demo, OpenAPI codegen

## Quick start

```bash
pip install -e ".[dev,forecasting,worker,scheduling,genai]"
alembic upgrade head
python -m scripts.bootstrap                     # creates the DEMO tenant + admin
uvicorn app.main:create_app --factory --reload
cd web && npm install && npm run dev
```

## Local development credentials

> ⚠️ **These are local-dev / demo defaults — they live verbatim in
> `scripts/bootstrap.py` and `app/config.py` so anyone with the repo
> already has them.** Do **NOT** use any of these values in
> staging or production. The JWT secret literally says
> `dev-secret-change-me` — that's the cue. Override every value
> below via `V2DTEX_*` environment variables (or a `.env` file
> which `.gitignore` already excludes) before the app reaches
> any non-developer hands.

### Default tenant admin (created by `python -m scripts.bootstrap`)

Scope: everything *inside* one tenant — users, items, orders,
production, finance. Cannot reach `/platform/*` endpoints
(an explicit deny on `platform:*` blocks it on purpose).

| Field | Value | Source |
|---|---|---|
| Tenant code | `DEMO` | `scripts/bootstrap.py:402` |
| Tenant name | `Demo Tenant` | `scripts/bootstrap.py:403` |
| Admin email | `admin@demo.local` | `scripts/bootstrap.py:404` |
| Admin password | `demo-admin-pass` | `scripts/bootstrap.py:405` |
| Roles granted | `TENANT_ADMIN`, `ADMIN` (legacy) | auto-attached at bootstrap |
| Business types | *(none — open mode)* | `--business-types` flag |
| Demo catalogue | *(none)* | `--demo-catalog` flag |

### Default platform super-admin (created by `python -m scripts.bootstrap_platform_admin`)

Scope: cross-tenant — provision / disable / license tenants, view
the global audit log, run demo-catalogue seeders. **Not created
by the standard bootstrap** — the platform stays locked until
you run this second script.

| Field | Value | Source |
|---|---|---|
| Tenant code | `DEMO` | `scripts/bootstrap_platform_admin.py` |
| Email | `platform@demo.local` | `--email` flag |
| Password | `platform-admin-pass` | `--password` flag |
| Roles granted | `PLATFORM_SUPER_ADMIN` *only* | `TENANT_ADMIN`/`ADMIN` are stripped on purpose — they carry an explicit deny on `platform:*` that would beat the platform allow |

```bash
# Provision (idempotent — re-runs rotate the password)
python -m scripts.bootstrap_platform_admin

# Sign in to confirm
curl -s http://localhost:8000/api/v1/auth/token \
  -H 'Content-Type: application/json' \
  -d '{"tenant_code":"DEMO","email":"platform@demo.local","password":"platform-admin-pass"}'

# Cross-tenant endpoint (403 for the tenant admin; 200 here)
curl -s http://localhost:8000/api/v1/platform/tenants \
  -H "Authorization: Bearer <TOKEN_FROM_ABOVE>"
```

For a non-demo environment, override every field:

```bash
python -m scripts.bootstrap_platform_admin \
    --tenant-code ACME \
    --email super@v2d.local \
    --password "$(openssl rand -base64 24)"
```

Override on the CLI for a real tenant:

```bash
python -m scripts.bootstrap \
    --code ACME --name "Acme Co" \
    --admin-email admin@acme.local \
    --admin-password 'strong-password-here' \
    --business-types kitchen \
    --demo-catalog south_indian
```

Sign in via `POST /api/v1/auth/token` (or the web `/login` page):

```bash
curl -s http://localhost:8000/api/v1/auth/token \
  -H 'Content-Type: application/json' \
  -d '{"tenant_code":"DEMO","email":"admin@demo.local","password":"demo-admin-pass"}'
```

### Database (local Postgres)

| Setting | Default | Env var override |
|---|---|---|
| Host | `localhost` | `V2DTEX_DB_HOST` |
| Port | `5433` | `V2DTEX_DB_PORT` |
| User | `fa` | `V2DTEX_DB_USER` |
| Password | `fa_dev` | `V2DTEX_DB_PASSWORD` |
| Database | `voice2data` | `V2DTEX_DB_NAME` |
| Test database | `voice2data_test` | `V2DTEX_DB_NAME_TEST` |

Source: [`app/config.py`](app/config.py) lines 14–19.

### JWT signing

| Setting | Default | Env var override |
|---|---|---|
| Secret | `dev-secret-change-me` | `V2DTEX_JWT_SECRET` |
| Algorithm | `HS256` | `V2DTEX_JWT_ALGORITHM` |
| Session TTL (min) | `120` | `V2DTEX_JWT_EXPIRE_MIN` |
| Device JWT TTL (days) | `90` | `V2DTEX_DEVICE_JWT_EXPIRE_DAYS` |
| Operator session (min) | `480` *(one 8h shift)* | `V2DTEX_OPERATOR_JWT_EXPIRE_MIN` |

Source: [`app/config.py`](app/config.py) lines 21–27.

### IAM seed roles (per-tenant, created at bootstrap)

These are role *codes*, not credentials — there are no canned
passwords for these. The bootstrap admin is granted `ADMIN` +
the platform / tenant admin roles automatically.

| Role code | Scope | What it can do |
|---|---|---|
| `PLATFORM_SUPER_ADMIN` | platform | Create / disable / license tenants, view cross-tenant audit |
| `TENANT_ADMIN` | tenant | Everything inside one tenant (users, roles, settings) |
| `TENANT_SECURITY_ADMIN` | tenant | Manage IAM rows only |
| `OPERATOR` | tenant | Shop-floor capture (production / scan / voice) |
| `READER` | tenant | Read-only |
| `ADMIN` (legacy) | tenant | Granted to the bootstrap admin alongside the new role set |

Source: [`scripts/bootstrap.py`](scripts/bootstrap.py) `seed_iam_system_roles()`.

### Production override checklist

Before any non-developer environment:

1. Set `V2DTEX_JWT_SECRET` to a 32+ byte cryptographically random value.
2. Set `V2DTEX_DB_PASSWORD` (and rotate the Postgres role).
3. Re-create the admin with a strong password (the bootstrap CLI accepts `--admin-password`; or call `POST /platform/tenants/{id}/bootstrap-admin` with a per-tenant value from your secret store).
4. Never commit a `.env` — it's already in `.gitignore`; double-check before pushing.
5. Rotate `V2DTEX_GEMINI_API_KEY` / `V2DTEX_MINIO_*` separately when those integrations are wired.

## Documentation

- [docs/rebranding_plan.md](docs/rebranding_plan.md) — V2D suite mapping and rollout
- [docs/product_valuations.md](docs/product_valuations.md) — sizing + replacement-cost valuation
- [docs/design/roadmap_2026q2.md](docs/design/roadmap_2026q2.md) — product roadmap
- [docs/design/textile_modules.md](docs/design/textile_modules.md) — subcontracting · loom-state QA · cutting room
- [docs/design/finance_ai_first.md](docs/design/finance_ai_first.md) — AI-first finance redesign
- [docs/user_manual/USER_MANUAL.md](docs/user_manual/USER_MANUAL.md) — end-user manual


You'll run the two steps as separate commands:


# 1) Reset (dry-run, then execute):
python -m scripts.cleanup_tenant_inventory_items --tenant-code SRI-RAMANA
python -m scripts.cleanup_tenant_inventory_items --tenant-code SRI-RAMANA --execute

# 2) Re-seed:
python -m scripts.seed_srm_kitchen_stock --tenant-code SRI-RAMANA --xlsx docs/inventory/<your-sheet>.xlsx
(The seed defaults --tenant-code to SRI-RAMANASRAMAM, so pass --tenant-code SRI-RAMANA explicitly for the prod tenant.) Take a DB backup before the --execute step.

## License

Proprietary — © Voice2Data. All rights reserved.
