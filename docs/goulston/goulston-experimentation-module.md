# LAB — Laboratory & Application Development (Experimentation Module)

> Companion to [`goulston-chem-phase-plan.md`](goulston-chem-phase-plan.md) and the
> [gap analysis](goulston-rewiring-gap-analysis.md) §6. Implemented in **Phase C2**
> (pulled forward from the gap doc's Phase 3 because trial→experiment→formula is the
> heart of Goulston's application-engineering business and CTS trial tracking depends
> on it). Module dir `app/modules/lab/`, schema `lab`, API prefix `/api/v1/lab`.

## Why this module is the centerpiece

Goulston competes on custom chemistry and application problem-solving, not make-to-stock.
Most ERPs treat products as static masters; LAB adds the **R&D-to-commercialisation
layer** so a customer's application problem becomes a tracked trial, a set of
experimental formula variations, comparable test data, and — when it works — a controlled
formula revision that drives real batches. LAB closes the gap doc's end-to-end loop:

```
CTS sample request / trial request
        │
        ▼
LAB development_project ──▶ experiment_run(s)  (formula variations vs a base revision)
        │                        │
        │                        ▼
        │                 experiment_observation  (measured vs target — comparable to QA)
        │                        │
        │                        ▼
        │                 trial comparison matrix  ──▶ pick winner
        │                        │
        ▼                        ▼
   lab_sample custody     scale_up_handoff ──▶ FML formula_revision ──▶ approval
                                                      │
                                                      ▼
                                               BMF batch_order
```

## Data model (schema `lab`)

All tables: `Base, TenantMixin, TimestampMixin`; UUID PK `default=uuid4`; RLS
`tenant_isolation` policy. FK strings shown against existing/target tables.

### `development_project`
| Column | Type | Notes |
|---|---|---|
| code | String(64) | tenant-unique |
| name | String(200) | |
| market_segment | String(80) | nullable — fiber/nonwoven/plastics… |
| product_family | String(80) | nullable |
| customer_id | UUID FK `partner.customer.id` SET NULL | nullable |
| owner_user_id | UUID FK `core.user.id` SET NULL | nullable |
| status | enum `OPEN/ACTIVE/ON_HOLD/COMMERCIALIZED/DROPPED` | default OPEN |
| target_date | Date | nullable |

### `trial_request`
| Column | Type | Notes |
|---|---|---|
| number | String(64) | tenant-unique |
| project_id | UUID FK `lab.development_project.id` SET NULL | nullable |
| customer_id | UUID FK `partner.customer.id` SET NULL | nullable |
| application | String(300) | the customer's process / problem |
| product_candidate | String(200) | nullable free text |
| candidate_variant_id | UUID FK `master.product_variant.id` SET NULL | nullable |
| requested_tests | JSON | list of expected test codes |
| source | enum `SALES/TECH_SERVICE/INTERNAL` | |
| priority | enum `LOW/NORMAL/HIGH/URGENT` | default NORMAL |
| status | enum `NEW/ACCEPTED/IN_PROGRESS/COMPLETED/REJECTED` | default NEW |

Created from a CTS `sample_request`/`service_case` (CTS service emits the trial request).

### `experiment_run`
| Column | Type | Notes |
|---|---|---|
| number | String(64) | tenant-unique |
| project_id | UUID FK `lab.development_project.id` SET NULL | nullable |
| trial_request_id | UUID FK `lab.trial_request.id` SET NULL | nullable |
| hypothesis | String(1000) | |
| base_formula_revision_id | UUID FK `formulation.formula_revision.id` SET NULL | the starting point |
| variables | JSON | the variation: `[{component, action:swap/adjust, from, to, delta_pct}]` |
| procedure | Text | run sheet |
| status | enum `PLANNED/RUNNING/DONE/ABANDONED` | default PLANNED |
| run_at | DateTime | nullable |
| operator_user_id | UUID FK `core.user.id` SET NULL | nullable |
| outcome | String(1000) | nullable — conclusion |

### `experiment_observation`
| Column | Type | Notes |
|---|---|---|
| experiment_run_id | UUID FK `lab.experiment_run.id` CASCADE | |
| sequence | Integer | |
| parameter_code | String(40) | |
| target | Numeric(20,6) | nullable |
| measured_number | Numeric(20,6) | nullable |
| measured_text | String(200) | nullable |
| unit | String(24) | nullable |
| verdict | enum `OK/NOT_OK/NA` | default NA |

Mirrors `quality.inspection_result` so trial data and QA data are directly comparable.

### `lab_sample` + `lab_sample_custody`
`lab_sample`: code/barcode (tenant-unique), experiment_run_id?/trial_request_id?,
sample_type enum `RAW/INTERMEDIATE/TRIAL/RETAINED/CUSTOMER`, qty/uom, location_id? FK
`inventory.location.id` SET NULL, custody_user_id, status enum
`REGISTERED/IN_TEST/CONSUMED/ARCHIVED/DISPOSED`, drawn_at.
`lab_sample_custody`: sample_id CASCADE, from_user_id?, to_user_id?, action
`DRAWN/HANDOFF/RETURN/DISPOSE`, at, note — the chain-of-custody event log.

### `scale_up_handoff`
| Column | Type | Notes |
|---|---|---|
| experiment_run_id | UUID FK `lab.experiment_run.id` RESTRICT | the winning run |
| level | enum `LAB/PILOT/COMMERCIAL` | target scale |
| formula_revision_id | UUID FK `formulation.formula_revision.id` SET NULL | created/linked revision |
| approved_by_user_id | UUID FK `core.user.id` SET NULL | |
| status | enum `PROPOSED/APPROVED/REJECTED/TRANSFERRED` | default PROPOSED |
| notes | String(1000) | |

On `TRANSFERRED`, the service creates a new `formulation.formula_revision` (cloning the
base revision and applying `experiment_run.variables`) and links it back — the
LAB→FML→BMF bridge.

## Services / business logic

- **Number generation:** `TR-####`, `EXP-####`, `LS-####`, `SU-####` per tenant.
- **Trial intake from CTS:** `create_trial_from_request(sample_request_id)` builds a
  `trial_request` and (optionally) a `development_project`.
- **Run from base formula:** `start_run(base_formula_revision_id, variables)` snapshots
  the base components into `variables` context for the run sheet.
- **Comparison:** `compare_runs([run_ids])` returns a parameter × run matrix of
  observations (target, measured, verdict) for the comparison screen.
- **Scale-up → formula:** `transfer_scale_up(handoff_id)` clones the base revision,
  applies variable deltas to `formula_component` rows, creates a `DRAFT`
  `formula_revision`, and routes it into the FML approval workflow.

## API surface (`/api/v1/lab`)

CRUD (`_crud_router`) for projects, trial requests, experiment runs, observations,
lab samples, scale-up handoffs, plus custom endpoints:
- `POST /trial-requests/from-cts/{sample_request_id}` — intake from CTS.
- `POST /experiment-runs/{id}/start` · `/complete` · `/abandon`.
- `POST /experiment-runs/{id}/observations` (bulk capture).
- `GET  /experiment-runs/compare?ids=…` — comparison matrix.
- `POST /lab-samples/{id}/handoff` — custody transfer (used by mobile QR capture).
- `POST /scale-up/{id}/transfer` — create the formula revision.

## Screens (web, `web/src/pages/chem/lab/`)

1. **Development project board** — kanban by status.
2. **Trial request intake** — from sales/tech-service, links project + candidate.
3. **Experiment run sheet** — base revision, variables editor, procedure, observation
   capture grid.
4. **Sample tracking register** — lab samples + custody timeline.
5. **Test method library** — shared with QAR `test_method`.
6. **Trial result comparison** — the run × parameter matrix, highlight best.
7. **Scale-up approval** — promote a run to a formula revision (handoff).

## Mobile (Flutter, `mobile/lib/features/sample_custody/`)

QR-scan a `lab_sample`/`retained_sample` barcode → view sample → **handoff** custody to
another operator or **return**/`dispose`. Offline-queued like the existing capture flows;
device-token auth; posts to `POST /api/v1/lab/lab-samples/{id}/handoff`.

## Integration points

- **CTS → LAB:** `sample_request`/`service_case` spawns `trial_request`.
- **LAB → FML:** `scale_up_handoff` transfer creates a `formula_revision`.
- **FML → BMF:** approved revision drives a `batch_order` (existing C1 link).
- **QAR ↔ LAB:** `experiment_observation` mirrors `test_result`; `test_method` shared.

## Acceptance criteria

- Create project → trial request (incl. from a CTS sample request) → experiment run with
  variables → capture observations → compare ≥2 runs → scale-up handoff → a new DRAFT
  formula revision exists in FML with components reflecting the variable deltas.
- RLS: a second tenant cannot read another tenant's experiments or samples.
- Mobile `flutter analyze` clean for the sample-custody feature.
