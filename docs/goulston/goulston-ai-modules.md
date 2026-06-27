# Embedded AI Modules — V2D-CHM (Phase C3)

> Companion to [`goulston-chem-phase-plan.md`](goulston-chem-phase-plan.md) and the
> AI-version gap doc
> ([`goulston-rewiring-gap-analysis_AIversion.md`](goulston-rewiring-gap-analysis_AIversion.md)).
> Designs the AI-embedded layer that turns the specialty-chemical ERP into an
> AI-embedded process-manufacturing platform. **Reuse, don't rebuild** — every AI
> capability sits on existing V2D infrastructure.

## Reuse map

| Need | Existing asset | Path |
|---|---|---|
| LLM text/JSON/vision | Gemini client (`generate_text/json/json_from_image`) | `app/genai/client.py` |
| Document extraction pattern | `parse_grn_image` (vision→structured JSON) | `app/genai/extract.py` |
| Embeddings (768-d) | `embed_one` / `embed_batch` | `app/genai/embed.py` |
| Vector store + semantic search | `document_source`/`document_chunk` + `ingest_chunk`/`search` | `app/modules/ai/` |
| Human-in-the-loop gate | `Intent` PROPOSED→CONFIRMED→EXECUTED | `app/modules/ai/models.py` |
| Predictive ML pattern | statsmodels train-or-fallback | `app/modules/planning/forecasting/service.py` |
| Async processing | Arq + Redis cron tasks | `app/worker/` |
| PDF/object storage | MinIO / local-fs `put()` | `app/object_storage.py` |

**Graceful degradation:** like the rest of the repo, every AI path is *Gemini-or-stub* —
when `V2DTEX_GEMINI_API_KEY` / `xgboost` are absent the service returns a deterministic
heuristic result, so the module is testable offline and never hard-fails.

## Module `chem_ai` (schema `chem_ai`, suite V2D-CHM, prefix `/api/v1/chem-ai`)

### Common surface — AI recommendation inbox (AI-REC)
The single auditable human-in-the-loop surface for all AI output.

`ai_recommendation`
| Column | Notes |
|---|---|
| number | tenant-unique (`REC-######`) |
| source_kind | enum `YIELD / SDS / SCHEDULE` |
| title / summary | human-readable |
| payload | JSON — the structured recommendation (predicted values, proposed sequence, extracted hazards) |
| confidence | Numeric(5,4) |
| model_version | String — provenance |
| ref_type / ref_id | the entity it concerns (batch_order, controlled_document, …) |
| status | enum `PENDING / ACKNOWLEDGED / ACTED / DISMISSED` |
| decided_by_user_id / decided_at / decision_note | the HITL decision |

Endpoints: `GET /recommendations` (filter by status/kind), `POST /{id}/acknowledge`,
`POST /{id}/act`, `POST /{id}/dismiss`. No recommendation auto-executes — acting is an
explicit operator step (mirrors `ai.service.confirm`).

### AI-SDS — SDS extraction & compliance intelligence
Pipeline (reuses `genai.extract` + `ai.service`):
1. SDS PDF uploaded → `object_storage.put(scope="sds")`, a `sds_document` row created
   (status `UPLOADED`).
2. Arq task `index_pending_sds` (cron) picks it up → `genai.extract.parse_sds_pdf(bytes,
   mime)` (new) → Gemini vision/JSON → `ParsedSds { product_name, supplier, ghs_codes[],
   cas_numbers[], ppe[], hazard_statements[], storage_warnings, components[
   {name, cas, concentration_min, concentration_max} ] }`.
3. Structured rows written: `sds_extraction` (+ `sds_component` lines) with
   `extraction_confidence`; full text chunked → `ai.ingest_chunk` (pgvector) for semantic
   search across all SDS/labels.
4. **Change-detection:** diff vs the prior `sds_extraction` for the same product/supplier
   → if hazards/components changed, raise an `ai_recommendation` (source `SDS`) flagging
   downstream impact on labels, declarations and formula approval.
5. Review queue: regulatory/QA confirm an extraction → it promotes into REG
   `controlled_document` + `compliance_attribute` rows.

`sds_document` (number, supplier_id?, product_variant_id?, object_key, status
`UPLOADED/EXTRACTED/REVIEWED/REJECTED`, extraction_confidence) ·
`sds_extraction` (sds_document_id, ghs_codes JSON, ppe JSON, hazard_statements JSON,
storage_warnings, raw JSON) · `sds_component` (extraction_id, name, cas_number,
concentration_min, concentration_max).

New genai function: `parse_sds_pdf` in `app/genai/extract.py` (mirrors `parse_grn_image`
with an SDS JSON schema). Semantic search endpoint:
`GET /chem-ai/sds/search?q=…` → `ai.service.search` filtered to SDS sources.

### AI-YIELD — predictive yield & in-process adjustment
Mirrors `planning/forecasting` (lazy-import model, fallback when lib/data absent).
- **Features** (from captured data): ambient temp/humidity (batch attribute), raw-lot
  viscosity/assay (lot attributes), heat-cycle duration, in-process observations
  (`batch.in_process_observation`), formula-revision targets.
- **Targets/outputs:** predicted final viscosity, pH-drift risk, yield variance,
  recommended corrective action.
- **Model:** XGBoost regressor (optional `[ml]` extra) trained on historical closed
  batches; fallback = nearest-neighbour/mean heuristic over recent batches of the same
  formula family when xgboost/data are unavailable.
- **Storage / audit:** `yield_prediction` (batch_order_id, model_version, features JSON,
  predicted JSON, created_at). Each prediction also emits an `ai_recommendation` (source
  `YIELD`) so the operator acknowledges before acting. **No autonomous dosing.**
- Training task: Arq `train_yield_models` (cron / on-demand `POST
  /chem-ai/yield/train`). On-demand prediction: `POST /chem-ai/yield/predict {batch_order_id}`.

### AI-SCHED — flush-minimisation scheduling
- `compatibility_matrix` (from_family, to_family, cleanout_cost, requires_flush bool,
  contamination_risk) — maintained on a screen.
- Optimiser: greedy sequence over PLANNED/RELEASED batch orders minimising total cleanout
  cost + lateness given due dates and the matrix (phase-1 heuristic; RL deferred).
- Output: a proposed sequence + estimated flush savings → `ai_recommendation` (source
  `SCHEDULE`) and a planner "AI-recommended vs approved" compare view.
- Endpoint: `POST /chem-ai/schedule/optimize {plant_id?, horizon_days}` →
  `{sequence:[{batch_order_id, position, cleanout_cost}], total_flush_cost, savings_vs_naive}`.

## Worker tasks (Arq, `app/worker/`)
- `index_pending_sds` (cron, ~5 min) — extract + embed newly uploaded SDS PDFs.
- `train_yield_models` (cron, nightly / on-demand) — retrain per formula family from
  closed-batch history.
Registered in `app/worker/settings.py` `WorkerSettings.functions`/`cron_jobs`, following
the existing `drain_replan_requests` pattern.

## Web (tablet-first personas, AI-version §UX)
- **AI recommendation inbox** (`/chem/ai/inbox`) — list by source/status, acknowledge /
  act / dismiss with note. Primary surface for QA, planner, regulatory personas.
- **SDS extraction console** (`/chem/ai/sds`) — upload, view extracted hazards/components
  with confidence, approve into REG.
- **Compatibility & scheduling board** (`/chem/ai/schedule`) — matrix maintenance +
  recommended-vs-approved sequence compare with flush-savings.
- **Yield insight** panel on the batch order — predicted viscosity / pH-drift / yield
  variance with the corrective recommendation.

## Acceptance criteria
- SDS upload → extraction row with GHS/CAS/PPE + a semantic-search hit on the text; a
  changed re-upload raises a `SCHEDULE`-… `SDS` recommendation.
- A closed batch produces a `yield_prediction` + a PENDING `ai_recommendation`; acknowledge
  → ACKNOWLEDGED; act → ACTED, all stamped with user + model_version.
- `schedule/optimize` returns a sequence whose `total_flush_cost ≤` the naïve order's, with
  `savings_vs_naive ≥ 0`.
- All paths pass with no Gemini key / no xgboost (deterministic fallback) — green in CI.
- RLS isolation: a second tenant cannot read another tenant's recommendations, SDS
  extractions or yield predictions.
