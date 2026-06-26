# Voice2Data Textile ERP — Detailed Development Plan

## 0. References & Inputs
- Functional/Technical Design: [Voice2Data ERP – Functional and Technical Design.md](Voice2Data%20ERP%20%E2%80%93%20Functional%20and%20Technical%20Design.md)
- Feature Matrix (priorities P1/P2/P3 by domain): [voice2data_texerp_feature_matrix.xlsx](voice2data_texerp_feature_matrix.xlsx)

## 1. Environment & Tooling Conventions

| Item | Value |
|---|---|
| Conda env | `v2dtex` (Python 3.11) |
| Activation | `source $(conda info --base)/etc/profile.d/conda.sh && conda activate v2dtex` |
| DB host | `localhost` |
| DB port | `5433` |
| DB user | `fa` |
| DB password | `fa_dev` |
| Default DB | `voice2data` (created in Phase 0) |
| pgvector | `vector` ext v0.8.2 (verified available) |
| App framework | FastAPI + Uvicorn |
| ORM/migrations | SQLAlchemy 2.x + Alembic |
| Tests | pytest + pytest-asyncio + httpx AsyncClient + testcontainers-postgres (or live `voice2data_test` DB) |
| Lint/format | ruff + black |
| Background jobs | Arq (Redis-backed) — added Phase 2 |

All shell commands inside the project assume the `v2dtex` env is active.

## 2. Solution Architecture (recap)
- **Modular monolith** with one FastAPI app, one Postgres DB, one schema-per-domain layout (`core`, `master`, `partner`, `sales`, `purchase`, `inventory`, `production`, `planning`, `quality`, `costing`, `hr`, `maintenance`, `portal`, `workflow`, `analytics`, `ai`, `integration`, `audit`).
- **Tenant isolation** via `tenant_id` in every table + RLS policies (Phase 0).
- **Event outbox** in `integration.outbox_event` table; relayed by a worker started in Phase 1f.
- **AI/Voice**: `ai.*` schema with pgvector embeddings; voice intents always require human confirmation before mutating ERP state.

```
voice2data_tex_erp/
├── app/
│   ├── main.py                  # FastAPI app factory + lifespan
│   ├── config.py                # pydantic-settings, env loading
│   ├── db.py                    # engine, session, RLS helpers
│   ├── deps.py                  # auth/tenant deps
│   ├── core/                    # cross-cutting (security, logging, pagination, errors)
│   ├── modules/
│   │   ├── base/                # 3.1 Foundation
│   │   ├── master/              # 3.2 Product & PDM
│   │   ├── sales/               # 3.3
│   │   ├── purchase/            # 3.4
│   │   ├── inventory/           # 3.5
│   │   ├── production/          # 3.6
│   │   ├── planning/            # 3.7
│   │   ├── costing/             # 3.8
│   │   ├── quality/             # 3.9 (incl. AIDD = AI-based Defect Detection; the module Datatex calls CATS)
│   │   ├── hr/                  # 3.10
│   │   ├── maintenance/         # 3.11
│   │   ├── portal/              # 3.12
│   │   ├── workflow/            # 3.13
│   │   ├── analytics/           # 3.14
│   │   └── ai/                  # 3.15 voice + pgvector
│   └── integration/             # outbox + adapters
├── alembic/
│   ├── env.py
│   └── versions/
├── tests/
│   ├── unit/
│   ├── integration/             # per-module
│   └── e2e/                     # phase-gating golden flows
├── scripts/                     # bootstrap & seeding
├── pyproject.toml
└── docs/
```

## 3. Phased Plan

Each phase ends with an **E2E gate**: tests in `tests/e2e/phase_<n>/` must pass before that phase is marked complete. Per the user's directive, completion is only declared when the E2E gate is green.

### Phase 0 — Foundation infrastructure
**Goal**: project skeleton, DB connectivity, migrations, multitenancy primitives.

Tasks:
1. `conda activate v2dtex` and install deps: `fastapi`, `uvicorn[standard]`, `sqlalchemy>=2`, `alembic`, `psycopg[binary]`, `pgvector`, `pydantic>=2`, `pydantic-settings`, `python-jose[cryptography]`, `passlib[bcrypt]`, `httpx`, `pytest`, `pytest-asyncio`, `ruff`, `black`, `python-multipart`, `orjson`.
2. Create `voice2data` and `voice2data_test` databases on port 5433.
3. Enable extensions: `pgcrypto`, `uuid-ossp`, `citext`, `vector` in both DBs.
4. Project scaffold (`app/main.py`, `app/config.py`, `app/db.py`, `pyproject.toml`).
5. Alembic init; baseline migration creates schemas + `core.tenant`, `core.user`, `core.role`, `core.user_role`, `audit.audit_log`, `integration.outbox_event`.
6. `set_tenant(uuid)` Postgres function + RLS policy template; SQLAlchemy event hooks set `app.tenant_id` per request.
7. Seed script: bootstrap tenant `DEMO`, admin user, default UoMs (kg, m, pcs, cones, rolls, pallets, yards), conversion stubs.
8. Health endpoint `GET /api/v1/healthz` returning DB ping + pgvector version.

E2E gate (Phase 0): `tests/e2e/phase_0/test_bootstrap.py` — boots app, hits health, creates a tenant via API key, asserts RLS prevents cross-tenant reads.

### Phase 1 — P1 core (textile-aware MVP end-to-end)
Phase 1 follows the order set by foundational dependencies: Base → Master → Inventory → Purchase → Sales → Production → Planning → Quality → Costing → AI foundation. Each sub-phase ships migrations, models, schemas, services, REST endpoints, and unit/integration tests.

**1a. Base/Foundation**
- Tables: `core.org_unit`, `core.plant`, `core.warehouse`, `core.work_center`, `core.calendar`, `core.shift`, `core.uom`, `core.uom_conversion`, `partner.customer`, `partner.supplier`, `partner.carrier`, `partner.agent`.
- Endpoints under `/api/v1/base/*` and `/api/v1/partners/*`.
- Numbering rules service (configurable prefix/seq).

**1b. Product & PDM (minimal)**
- Tables: `master.product`, `master.product_variant`, `master.product_attribute`, `master.product_attribute_value`, `master.routing`, `master.routing_operation`, `master.bom`, `master.bom_line`, `master.customer_article_link`.
- Variant attributes for textile: count, blend, GSM, width, shade, finish.
- Endpoints under `/api/v1/master/*`.

**1c. Inventory & Logistics**
- Tables: `inventory.location`, `inventory.location_type`, `inventory.lot`, `inventory.handling_unit`, `inventory.hu_type`, `inventory.inventory_balance`, `inventory.inventory_txn`, `inventory.traceability_link`.
- Multi-UoM stock: each balance carries `(qty_primary, qty_secondary_weight, qty_secondary_length)` with conversion fallbacks.
- Movement endpoints (receipt/issue/transfer/cycle-count) and traceability query (`GET /traceability/{lot_id}` returning back/forward graph).

**1d. Purchasing**
- Tables: `purchase.requisition`, `purchase.rfq`, `purchase.purchase_order`, `purchase.po_line`, `purchase.grn`, `purchase.grn_line`, `purchase.ap_invoice_stub`.
- GRN auto-creates `inventory.lot` rows for yarn/fabric per supplier batch.

**1e. Sales**
- Tables: `sales.inquiry`, `sales.quote`, `sales.sales_order`, `sales.sales_order_line`, `sales.release`, `sales.shipment`, `sales.shipment_line`, `sales.invoice_stub`, `sales.claim`.
- Customer article mapping resolves to internal variant on order entry.

**1f. Production (MES)**
- Tables: `production.production_demand`, `production.production_order`, `production.production_operation`, `production.prod_op_log`, `production.prod_material_issue`, `production.prod_output`, `production.subcontract_job`.
- Rule-based BOM/route resolver (uses `master.product_attribute_value` + `master.routing` filters).
- Outbox events: `production.order.created`, `production.operation.completed`.

**1g. Planning (APS-lite)**
- Tables: `planning.forecast`, `planning.demand_bucket`, `planning.material_plan`, `planning.capacity_plan`.
- MRP-lite: explode BOMs against open SO + forecast, net stock, propose planned production/purchase orders.
- ATP/CTP-lite endpoint: given (variant, qty, requested_date) returns feasible date.

**1h. Quality**
- Tables: `quality.qc_plan`, `quality.qc_parameter`, `quality.inspection_lot`, `quality.inspection_result`, `quality.non_conformance`, `quality.capa`, `quality.certificate`.
- Triggers: GRN auto-spawns inspection lot when supplier item flagged for incoming QC; production op completion can spawn in-process inspection.

**1i. Costing**
- Tables: `costing.cost_version`, `costing.std_cost_component`, `costing.actual_cost_component`, `costing.cost_variance`.
- Standard cost roll-up service from BOM + routing + UoM costs (per-kg/m).
- Actual cost accumulation hooks on `prod_material_issue`, `prod_op_log`, `prod_output`.

**1j. AI foundation**
- Tables: `ai.document_source`, `ai.document_chunk` (with `embedding vector(768)`), `ai.voice_session`, `ai.voice_transcript`, `ai.intent`, `ai.entity_link`.
- Endpoints: `POST /api/v1/ai/transcribe` (stub: accepts audio, returns mock transcript when no provider configured), `POST /api/v1/ai/search` (semantic search via pgvector cosine), `POST /api/v1/ai/interpret` (returns structured intent + confirmation token).
- HITL guarantee: `interpret` never mutates; only after a separate `POST /api/v1/ai/confirm` does the action execute.

**Phase 1 E2E gate** — `tests/e2e/phase_1/test_o2c.py`:
1. Seed master data (yarn variant 30s combed, fabric 100% cotton single jersey 180gsm 60", customer article mapping).
2. Create supplier + raw yarn PO; receive GRN → lot created → incoming QC passes.
3. Create sales order for fabric; planning generates production demand + planned production order; ATP returns date.
4. Release production order; perform issues, op completion, output declaration.
5. Final QC on finished fabric → certificate issued.
6. Pick/pack/ship; shipment completes; outbox events recorded.
7. Voice query: `POST /ai/search` returns the relevant order, lot, and certificate chunks.
8. Cost variance report shows std vs actual reconciled within tolerance.
The single test asserts every step end-to-end against a real Postgres instance (no mocks for DB).

### Phase 2 — P2 textile depth & integration
Order: Workflow → Advanced PDM → APS depth (PCM, PSM) → AIDD → Plant Maintenance → HR/Time → Finance stubs → BI.

**2a. Workflow & approvals** — `workflow.workflow_def`, `workflow_step`, `workflow_instance`, `workflow_task`. Generic approval tasks emitted into Sales/Purchase/Quality/Maintenance.

**2b. Advanced PDM** — `master.spec_sheet`, `master.spec_version`, `master.recipe`, `master.recipe_step`. Rule-based BOM/route selection elevated to a `RoutingResolver` service driven by attribute predicates.

**2c. PCM (Production Capacity Planning, internally renamed from MCM)** — `planning.pcm_capacity` (per-machine/per-day buckets), finite/infinite mode, multi-plant balancing, overload detection, slack reporting. Visual data exposed via `/planning/pcm/heatmap`.

**2d. PSM (Production Scheduling Management, internally renamed from MQM)** — `planning.psm_queue` ordered list per machine, changeover rules table (`planning.changeover_rule` keyed on attribute deltas e.g., shade/GSM), Gantt API. What-if endpoint duplicates current plan into a scenario.

**2e. AIDD** (AI-based Defect Detection — internal rebrand of what Datatex calls CATS) — `quality.aidd_inspection`, `quality.aidd_defect`, `quality.aidd_cut_plan`. Defect taxonomy seeded (10-point system & 4-point system). Cut-plan optimizer (start with greedy first-quality maximization; document upgrade path to ILP). Defect backtracking joins to `production.prod_op_log` + `inventory.lot` lineage.

**2f. Plant Maintenance** — `maintenance.asset`, `maintenance.maintenance_plan`, `maintenance.work_order`, `maintenance.breakdown_event`, `maintenance.part_usage`. Breakdown event reduces PCM capacity for the affected machine in the next planning run.

**2g. HR/Time** — `hr.employee`, `hr.skill`, `hr.qualification`, `hr.shift_assignment`, `hr.labor_booking`. Operator-machine authorization check before declarations.

**2h. Finance integration stubs** — `finance.gl_account`, `finance.journal_entry`, `finance.journal_line`. Auto-posting hooks from inventory/production/sales/purchase events; integration-pluggable adapter for external GL.

**2i. BI/Analytics** — star schemas in `analytics.*` (fact_sales, fact_production, fact_quality, fact_maintenance; dim_date, dim_customer, dim_article, dim_plant, dim_machine, dim_supplier). KPI endpoints: OTIF, first-pass yield, defects-per-100m, machine utilization, plan adherence, margin per article/customer.

**Phase 2 E2E gate** — `tests/e2e/phase_2/test_plan_to_inspect.py`:
1. Recipe-driven dyeing process; spec versioning forces recipe re-approval.
2. Two plants with overlapping capacity; PCM balances; PSM sequences with shade-change penalty.
3. Mid-run breakdown reported → PCM reduces capacity → PSM reschedules → ATP date slips reflected on linked SO.
4. AIDD inspection captures defects on greige and finished rolls; cut plan generated with first-quality yield > threshold; defect backtrack returns the loom + shift.
5. Workflow approval blocks shipment until QC cert is signed.
6. BI endpoints reflect updated KPIs.

### Phase 3 — P3 portals & advanced apps
Order: Customer Portal → Vendor Portal → Advanced Sales (CRM/mobile prep) + scenario planning.

**3a. Customer Portal** — `portal.customer_user`, `portal.access_log`. Endpoints scoped by customer_id: order/shipment status, certificates, claims, document download.

**3b. Vendor Portal** — `portal.vendor_user`. PO ack, ASN upload, QC doc upload, invoice submission.

**3c. Advanced Sales & scenario planning** — opportunity/lead tables under `sales.crm_*`; `planning.planning_scenario` for what-if (cloning live plan, applying interventions, comparing KPIs).

**Phase 3 E2E gate** — `tests/e2e/phase_3/test_portal_loop.py`:
1. Customer creates a claim via portal → internal CAPA → resolution communicated back.
2. Vendor acknowledges PO via portal → ASN → GRN auto-suggestion.
3. Planner runs what-if (rush order injection) and promotes scenario to live plan.

## 4. Cross-Cutting Practices

- **Migrations**: one Alembic revision per sub-phase, named `YYYYMMDD_<phase>_<topic>`. Down-revisions implemented for Phase 0/1; later phases may be forward-only and document data fixups in the file header.
- **Tenant scope**: every model inherits `TenantMixin` (uuid `tenant_id`, indexed). Service layer asserts a `TenantContext` is set; missing context raises `403`.
- **Idempotency**: write endpoints accept `Idempotency-Key` header; stored in `integration.idempotency_record` with response hash.
- **Observability**: structured JSON logging from day one (`structlog`); request_id + tenant_id + user_id in every log line. OpenTelemetry hooks added in Phase 2.
- **Security**: bcrypt password hashing; JWT (HS256 dev, RS256 prod via env switch); RBAC table-driven with permission strings like `sales.order.create`; field-level masking decorators for HR/finance.
- **Testing layers**:
  - Unit: pure service/domain logic, no DB.
  - Integration: per-module pytest suite with a transactional DB fixture (savepoint rollback per test).
  - E2E: per-phase golden flows; treated as the **release gate** for that phase.
- **Definition of done per sub-phase**: migration applied locally, models + Pydantic schemas + service + REST + unit + integration tests committed and green. Mark phase complete only after the phase's E2E gate is green per user directive.

## 5. Daily Operating Loop

1. `conda activate v2dtex`
2. Pull latest, run `alembic upgrade head`.
3. Pick the next pending sub-phase from the todo list.
4. TDD: write/extend integration test → implement migration + models + service + endpoint → green.
5. When all sub-phases of a phase are complete, run the phase E2E gate (`pytest tests/e2e/phase_<n>/ -q`).
6. Only after the gate passes, mark the phase complete.

## 6. Open Risks & Decisions Deferred

- Embedding model choice (768-dim default; revisit per provider in Phase 1j).
- Inventory `qty_secondary_*` columns vs JSONB `quantities` map — current plan uses explicit columns for SQL filterability; revisit if attribute count grows.
- AIDD cut optimization algorithm depth — start greedy; ILP/MILP upgrade tracked as Phase 2 follow-up.
- Finance: stub vs full GL is an enterprise-time decision; default is stub-with-adapter.
- Mobile (Flutter) scope is explicitly **out of scope for this plan**; backend APIs are designed mobile-first but app delivery is separate.
