# Goulston Specialty-Chemicals Edition — Re-Planned Phases

> Companion to [`goulston-rewiring-gap-analysis.md`](goulston-rewiring-gap-analysis.md)
> and the AI-embedded update
> [`goulston-rewiring-gap-analysis_AIversion.md`](goulston-rewiring-gap-analysis_AIversion.md).
> The gap analyses describe *what* a chemical edition needs in the abstract; this
> document re-plans those needs against the **actual V2D-ERP codebase** and sequences
> them into executable phases (C0–C3, with a new **AI-embedded Phase C3**). Two
> companions carry the detail: the experimentation/LAB module
> ([`goulston-experimentation-module.md`](goulston-experimentation-module.md)) and the
> embedded-AI modules ([`goulston-ai-modules.md`](goulston-ai-modules.md)).

## AI-embedded architecture (from the AI-version gap doc)

The target is not just a specialty-chemical ERP extension but an **AI-embedded process
manufacturing platform**. The existing V2D stack already supplies every layer the
AI-version doc calls for, so the AI layer **reuses** rather than rebuilds:

| AI-version layer | Existing V2D asset reused |
|---|---|
| Async AI processing engine | `app/worker/` (Arq + Redis, cron tasks) |
| LLM orchestration | `app/genai/` Gemini client (`generate_json`, vision `generate_json_from_image`, `embed`) |
| Vector store / semantic search | `app/modules/ai/` `document_source`+`document_chunk` (pgvector 768) + `ingest_chunk`/`search` |
| Human-in-the-loop gate | `app/modules/ai/` `Intent` PROPOSED→CONFIRMED→EXECUTED pattern |
| Predictive ML | `app/modules/planning/forecasting/` statsmodels model-or-fallback pattern (mirror for XGBoost) |
| Object storage for PDFs | `app/object_storage.py` (MinIO / local-fs) |
| Relational + ACID | PostgreSQL 15+ with RLS (already in place) |

**Foundational (non-AI but AI-enabling) additions** pulled forward from the AI-version
doc into the chemical foundation:

- **Chemical physical-property master** — `specific_gravity`, `viscosity_target_cps`,
  `ph_target_min/max`, `chemical_class` on the chemical product (extends
  `master.product`/`product_variant`, anchored to formula revisions & QC specs).
- **Dynamic volumetric↔weight conversion engine** — a domain service computing
  `mass = volume × 8.3454 × SG`, preserving both entered and converted quantities plus
  conversion context (temperature, timestamp) and emitting variance events. Invoked on
  receipts, tank-dip readings, transfers and batch issuances.

## Architecture decision

The chemical edition is delivered as a **new licensed suite `V2D-CHM`
("Specialty Chemicals")** layered on the existing multi-tenant core. It adds six new
backend modules and extends `inventory` — it does **not** replace textile modules.

| Code | Module (`app/modules/…`) | API prefix | Gap-doc domain |
|---|---|---|---|
| FML | `formulation` | `/api/v1/formulation` | Formulation Lifecycle Management |
| BMF | `batch` | `/api/v1/batch` | Batch manufacturing & process execution |
| QAR | `qa_release` | `/api/v1/qa-release` | Quality Assurance Release |
| REG | `regulatory` | `/api/v1/regulatory` | Regulatory & document compliance |
| CTS | `cts` | `/api/v1/cts` | Customer technical service & complaints |
| LAB | `lab` | `/api/v1/lab` | Laboratory & application development (experimentation) |
| CAI | `chem_ai` | `/api/v1/chem-ai` | Embedded AI: SDS extraction, predictive yield, flush scheduling, recommendation inbox (Phase C3) |

Chemical inventory (containerised lots, expiry/retest, FEFO, hazard zoning) is an
**extension of the existing `inventory` module**, not a seventh module.

### Reuse map (don't rebuild)

| Need | Existing primitive reused |
|---|---|
| Chemical product master | `master.product` (`type=CHEMICAL`, `lifecycle`) + `product_variant` |
| Container handling | `inventory.handling_unit` + `hu_type` (DRUM/TOTE/IBC) |
| Lot genealogy | `inventory.traceability_link` (PARENT_OF / DERIVED_FROM / PACKED_IN) |
| Quarantine hold | `inventory.lot.is_quarantined`, `location.kind=QC_HOLD` |
| QC test capture | `quality.qc_plan` / `qc_parameter` / `inspection_lot` / `inspection_result` |
| Non-conformance / CAPA | `quality.non_conformance` / `quality.capa` |
| Release gate concept | `quality.qc_checkpoint_chain.is_gating` |
| Vertical seeding | `master/biztype.py` (add `chemical` domain) |
| Suite licensing | `middleware/license_gate.py` + `app/branding.py` |

## Entity rewiring (gap §"Core rewiring principle")

| Gap rewiring | Implementation |
|---|---|
| Product Variant → Chemical Product / SKU | `master.product_variant` tagged to `chemical` item categories |
| Recipe/BOM → Formula Revision (approval + confidentiality) | new `formulation.formula_revision` (+ `formula_approval`) |
| Production Order → Batch Order / Ticket | new `batch.batch_order` + `batch.batch_ticket` |
| Inspection Lot → QA/QC Test Lot + release decision | new `qa_release.qa_sample` + `qa_release.qa_release` state machine |
| Shipment Certificate → COA/SDS/TDS packet | `qa_release.coa_document` + `regulatory.shipment_document_pack` |
| Partner interaction → Trial / Service / Complaint case | `cts.*` + `lab.trial_request` |

---

## Phase C0 — Chemical foundation

**Goal:** the platform recognises a chemical vertical and the `V2D-CHM` suite; chemical
inventory gains the container/expiry/retest fields the later phases rely on.

- Add `chemical` to `master/biztype.py`: `SELECTABLE_BUSINESS_TYPES`, `BUSINESS_DOMAINS`,
  `BUSINESS_TYPE_LABELS`, and `_CATEGORY_SEED` item categories
  (`RAW_CHEM`, `INTERMEDIATE`, `FORMULATED_FG`, `CHEM_PACKAGING`, `LAB_REAGENT`).
- Add `Suite.CHM = "V2D-CHM"` to `app/branding.py` (`SUITES` spec + `suite_for_module`
  entries for the 6 modules) and mirror in `web/src/features/branding/index.ts`.
- Map the new API path prefixes → `CHM` in `middleware/license_gate.py` (no-op in open
  mode; enforced when a tenant has `licensed_suites`).
- Add 6 schemas to `alembic/env.py` `V2D_SCHEMAS`: `formulation, batch, qa_release,
  regulatory, cts, lab`.
- Migration `chem_c0_foundation`: extend `inventory.lot`
  (`manufactured_at`, `expiry_date`, `retest_date`, `hazard_class`, `storage_condition`,
  `lot_status` enum `RELEASED/QUARANTINE/BLOCKED/EXPIRED/RETEST_DUE/CONSUMED`); create
  `inventory.chem_packaging_configuration` (package_type, net_qty, uom, tare, container
  hierarchy: tank→bulk→fill→ship-unit).
- **Chemical physical-property master** (AI-version): add `chemical_class`,
  `specific_gravity`, `viscosity_target_cps`, `ph_target_min`, `ph_target_max` to the
  chemical product master (extend `master.product`/`product_variant`).
- **Volumetric↔weight conversion engine** (AI-version): a domain service
  `mass = volume × 8.3454 × SG` (litre/kg variant supported), preserving entered +
  converted quantities and conversion context, emitting variance events on material
  divergence. Invoked from receipts, tank-dip readings, transfers and batch issuances.
- Web: register the Specialty Chemicals suite section (shell only) so the menu appears.
- `scripts/seed_chemical_goulston.py` demo seeder (raw materials, one formula, one spec).

**Acceptance:** `--business-types chemical` seeds chemical categories; `V2D-CHM` shows in
suite metadata; `alembic upgrade head` clean; lot has the new columns.

## Phase C1 — Core MVP (gap Phase 1)

**Goal:** the minimum credible specialty-chemical demo — formula → batch → QA release →
COA, on containerised chemical inventory.

### FML — Formulation Lifecycle
- `formula_master` (code, name, market_segment, product_family, product_variant_id?,
  status `ACTIVE/OBSOLETE`).
- `formula_revision` (formula_master_id, rev_no, status
  `DRAFT/UNDER_REVIEW/APPROVED/OBSOLETE`, confidentiality `STANDARD/RESTRICTED/SECRET`,
  effective_from/to, target actives/solids/pH/viscosity band, yield target, base_qty/uom).
- `formula_component` (revision_id, sequence, component_variant_id, percent, tolerance±,
  addition_phase, substitute_group, is_active_ingredient).
- `formula_parameter` (revision_id, code, target, lower/upper, unit) — processing envelope.
- `formula_approval` (revision_id, role `RND/QA/MANUFACTURING/REGULATORY`, decision
  `PENDING/APPROVED/REJECTED`, approver_user_id, decided_at). All 4 roles APPROVED ⇒
  revision auto-promotes to `APPROVED`.
- Service: revision cloning (new rev inherits components), component % sum validation,
  formula cost roll-up from raw-material valuation, scale-up multiplier.
- Screens: formula master list, revision detail (components grid + parameters),
  comparison, approval workflow, scale-up sheet, cost breakdown.

### BMF — Batch manufacturing
- `batch_order` (number, formula_revision_id, target_qty/uom, source
  `SALES/FORECAST/REPLENISH`, sales_order_id?, status
  `PLANNED/RELEASED/IN_PROGRESS/COMPLETED/CLOSED/CANCELLED`, equipment_id?).
- `batch_ticket` (batch_order_id, status, started_at/finished_at, output_lot_id?).
- `batch_step_log` (ticket_id, sequence, step_name, instruction, signed_by_user_id,
  signed_at, result).
- `batch_material_charge` (ticket_id, component_variant_id, lot_id, qty, uom,
  within_tolerance).
- `in_process_observation` (ticket_id, parameter_code, value, unit, captured_at,
  captured_by) — temperature/pH/viscosity/conductivity/density/mix-duration.
- `retained_sample` (batch_order_id, code, drawn_at, qty, location_id, status) —
  auto-created on batch close.
- Genealogy: `inventory.traceability_link` from raw lots → output lot on close.
- Screens: batch planning board, ticket execution, raw charging, in-process capture,
  deviation/rework, fill/pack confirm, genealogy view. **Mobile:** in-process capture.

### QAR — Quality Assurance Release
- `product_specification` (product_variant_id, rev_no, customer_id? [C2], status).
- `specification_parameter` (spec_id, code, method_id?, target, lower/upper, unit, severity).
- `test_method` (code, name, equipment, procedure_ref).
- `qa_sample` (number, kind `RAW/IN_PROCESS/FINISHED/RETAINED/STABILITY`,
  batch_order_id?, lot_id?, drawn_at, status).
- `test_result` (sample_id, spec_parameter_id?, parameter_code, value, verdict
  `OK/NOT_OK/NA`, tested_by, tested_at).
- `qa_release` (batch_order_id/lot_id, status
  `QUARANTINE/UNDER_TEST/APPROVED/BLOCKED/EXPIRED/RETEST_DUE`, decided_by, decided_at,
  spec_id) — the release gate.
- `coa_document` + `coa_line` (built from APPROVED release: spec params + measured
  results; number, issued_to, issued_at).
- `retest_schedule` (lot_id, due_date, status) for shelf-life review.
- **Shipment guard:** sales/shipment service rejects shipping a chemical lot whose
  `qa_release.status != APPROVED` (additive hook; open-mode/non-chemical unaffected).
- Screens: spec master, lab result entry, QA release decision, COA generate/preview,
  retained-sample register, stability/retest dashboard, NC review.

### Chemical inventory controls
- FEFO allocation by `expiry_date`/`retest_date`; quarantine/release board reading
  `lot_status`; packaging conversion via `chem_packaging_configuration`; aging/retest-due
  report.

**Acceptance:** end-to-end formula(approved)→batch(close→retained sample+genealogy)→
QA sample+results→release APPROVED→COA; shipment blocked until APPROVED. Tests green.

## Phase C2 — Commercial, compliance & experimentation (gap Phase 2 + LAB pulled forward)

### REG — Regulatory & document compliance
- `controlled_document` (type `SDS/TDS/LABEL/DECLARATION/APP_NOTE`, product_variant_id?,
  code, title, status).
- `document_revision` (document_id, rev_no, effective_from/to, file_object_key, status).
- `document_applicability` (document_id, country?, market?, customer_id?).
- `compliance_attribute` (product_variant_id/formula_revision_id, key, value).
- `shipment_document_pack` + `pack_item` — assemble SDS+TDS+COA+declarations per
  shipment/destination; `document_issuance_log` audit.
- Screens: document master dashboard, SDS/TDS metadata editor, product compliance
  attributes, shipment document bundle, issuance history.

### CTS — Customer technical service & complaints
- `service_case` (number, customer_id, type `INQUIRY/TRIAL/COMPLAINT/VISIT`, status,
  owner_user_id).
- `sample_request` (case_id?, customer_id, application, product_candidate, expected_test,
  status) → can spawn a LAB `trial_request`.
- `complaint` (case_id?, customer_id, lot_id?, shipment_id?, spec_id?, issue_type,
  severity, status) with root-cause linkage to lot genealogy / spec / shipment.
- `corrective_action` (complaint_id, action, owner, due_date, status, closure_type
  `REPLACEMENT/CREDIT/GUIDANCE`).
- `tech_visit_note` (customer_id, observations, date).
- Screens: sample request entry, trial tracking board, complaint register, root-cause
  workspace, corrective action workflow, complaint analytics.

### LAB — Experimentation (see companion doc)
Dev projects, trial intake, **experiment runs** with formula variations, observations,
lab-sample custody, trial comparison, scale-up handoff to FML. **Mobile:** sample custody
QR capture.

### Cross-cutting
- Customer-specific specs: `customer_id` on `product_specification`.
- Specialty analytics endpoints + web dashboard: batch yield variance by formula family,
  first-pass QA release rate, complaint rate per Mlb/kg shipped, COA TAT, retest/expiry
  exposure, trial-to-commercial conversion, margin by customer/application/family.

**Acceptance:** trial→experiment→scale-up→formula loop works; shipment doc pack
generated for an order; complaint links to lot genealogy; analytics tiles return data.

## Phase C3 — AI-embedded optimisation (the AI-version layer)

Per the AI-version doc's delivery principle — *traceable transactions first, digitised
process execution next, AI optimisation only once high-quality batch/lab/inventory data
is captured* — the AI layer lands after C0–C2. All four AI capabilities are surfaced
through one **AI recommendation inbox** with mandatory human acknowledgement (reusing the
`ai.Intent` HITL pattern). New module dir `app/modules/chem_ai/` (schema `chem_ai`,
suite `V2D-CHM`), reusing `app/genai`, `app/modules/ai`, and `app/worker`. Detailed in
[`goulston-ai-modules.md`](goulston-ai-modules.md).

- **AI-SDS — automated SDS extraction & compliance intelligence.** Supplier SDS PDF
  upload → Gemini vision/JSON extraction of GHS hazard statements, CAS numbers, PPE,
  concentration ranges, storage/transport warnings → structured `sds_extraction` rows +
  pgvector embeddings (semantic search across all compliance text) → change-detection vs
  prior SDS version → review queue feeding REG `controlled_document`/`compliance_attribute`.
  Reuses `genai.extract` (new `parse_sds_pdf`) + `ai.service.ingest_chunk`/`search`.
- **AI-YIELD — predictive yield & in-process adjustment.** XGBoost/sklearn model over
  batch telemetry (ambient temp/humidity, raw-lot viscosity/assay, heat-cycle duration,
  in-process observations) → predicted final viscosity / pH-drift risk / yield variance +
  recommended corrective action. Recommendations only (no autonomous dosing); every
  prediction stored with model version, feature set and the operator's decision. Mirrors
  the `planning/forecasting` train-or-fallback pattern; trained via an Arq worker task.
- **AI-SCHED — flush-minimisation scheduling.** A formula-family **compatibility matrix**
  + cleanout-cost matrix → sequence batch orders to minimise flush cost and lateness.
  Phase-1 heuristic (greedy over the compatibility/cleanout matrices); a planner
  dashboard compares AI-recommended vs planner-approved sequence and reports realised
  flush savings.
- **AI-REC — recommendation inbox.** Common `ai_recommendation` store
  (PENDING→ACKNOWLEDGED→ACTED→DISMISSED) for yield, SDS and scheduling outputs, each row
  carrying source kind, payload, confidence, model version and the acting user — the
  auditable HITL surface and the tablet "AI recommendation inbox" screen.

## Phase C4 — Enterprise optimisation & hardening

Additive (no new migration — reuses existing tables):

- **Stability & retest scheduler** — `qa_release/stability_service.py` scans chemical
  lots against expiry/retest dates, transitions `inventory.lot.lot_status`
  (`RELEASED→RETEST_DUE→EXPIRED`), and opens `retest_schedule` rows idempotently.
  Exposed at `POST /qa-release/stability/scan` (+ `?as_of=` for back-dated runs) and
  `GET /qa-release/stability/due`; an Arq daily cron (`scan_stability`, 02:00) runs it
  across all tenants.
- **Specialty analytics** — `chem_ai/analytics_service.py` cross-module read-model:
  batch yield variance by formula family, first-pass QA release rate, COA turnaround
  hours, retest/expiry exposure, trial-to-commercial conversion. Served at
  `GET /chem-ai/analytics/specialty` and rendered as the web analytics dashboard.
- **Temperature-corrected SG conversion** — the conversion engine now accepts
  `temperature_c` + `expansion_coeff_per_c` (+ optional `reference_temperature_c`) and
  applies `effective_sg = sg × (1 − β × (T − T_ref))`; a zero coefficient is a no-op so
  existing calls are unchanged.

### Still deferred beyond C4
Customer document portal, RL-based scheduler (AI-SCHED phase-2), live Gemini SDS vision
extraction, deeper mobile barcode sample custody, advanced margin-by-customer costing.

## Delivery sequencing & verification

Implementation proceeds module-by-module; each is migrated and unit/integration-tested
green before the next. Verification per the plan: alembic round-trip, `pytest
tests/integration/test_chem_*.py`, web `gen:api`+`typecheck`+`build`, `flutter analyze`,
uvicorn curl smoke of the two end-to-end flows, and the Goulston demo seeder.
