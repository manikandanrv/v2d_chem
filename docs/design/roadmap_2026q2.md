# [V2D-ERP] Cross-suite roadmap & gap analysis — 2026 Q2 onwards

**Status:** strategy proposal · awaiting approval before scheduling.
**Author:** Claude (assist) · 2026-05-04.
**Companion:** `docs/design/finance_ai_first.md` (FI/CO redesign).

This document audits the current state of the Voice2Data Textile ERP,
calls out gaps in **UX**, **API**, **feature**, and **functionality
(bugs / inconsistencies)**, and proposes a sequenced 2026-Q2/Q3
roadmap that combines new phases with targeted clean-up.

---

## 1. Where we are (May 2026)

| Metric | Value |
|---|---|
| Backend tests passing | **187 / 187** |
| Module count (FastAPI) | 20 (incl. 17 with HTTP routers) |
| HTTP endpoints exposed | ~165 (finance 41, planning 26, master 19, production 16, analytics 15) |
| Web pages (TS) | 14 top-level + sub-pages under `production/`, `planning/`, `quality/`, `analytics/`, `finance/` |
| Mobile (Flutter) | scaffolded, capture-only screen |
| Phases shipped | 0 → 4d (continuous close, tag-based allocations) |
| Demo data seed | populates org/master/PSM/PCM **and** finance (AR, AP, GL) |
| User manual | v1.1 PDF, 35 pages, 26 screenshots |

**Phases shipped in scope** (full list in `docs/SESSION_LOG.md`):
1c inventory · 1d purchasing · 1f production · 1h quality ·
2b master recipes · 2c forecasting + replan · 2d PCM ·
2e PSM (CP-SAT + Gemini) · 2f maintenance · 2g HR/Time ·
2h finance GL stubs · 2i analytics ETL · 2j AI runtime ·
2k MES capture · 3a device fleet · 3b/c web+mobile scaffolds ·
3d–3l Gantt + critical paths + sankey + analytics drills ·
3m analytics dashboard · 3n live tiles + Create-MO ·
**4b AR · 4c AP + 3-way match + OCR adapter ·
4d continuous close + tag allocations + trial balance**.

---

## 2. UX gaps

### 2.1 Module coverage on the web — **the biggest gap**

| Module | Backend | Web page | Gap severity |
|---|---|---|---|
| Sales (orders, shipments) | rich CRUD | **none** | **HIGH** — core to O2C |
| Inventory (locations, lots, balances, movements) | rich CRUD | **none** | **HIGH** — every other tab references it |
| Purchase (PR, RFQ, PO, GRN) | rich CRUD | **none** | **HIGH** — referenced by AP 3-way match |
| Maintenance (assets, breakdowns, work-orders) | full | **none** | MED |
| HR (employees, skills, labor bookings) | partial | **none** | MED |
| Costing (rollup, variance) | service-only | **none** | MED |
| Finance · GL (journal entries detail, reverse) | full | partial — TB only | MED |
| Workflow (instances, tasks) | full | **none** | LOW |
| AI · interpret / extract / search | full | partial via voice | LOW |

**Symptom:** an operator hitting `/sales` sees a 404 (no route),
but `POST /sales/orders` works. The user manual lists API-only
fallbacks for SO + Shipment + Inventory; that's 3 critical screens
short.

### 2.2 Form ergonomics

- Most modals (Create-MO, CreateInvoice, ReceivePayment) re-use a
  hand-rolled `<Field>` + `<Select>` pattern. **No central form
  library** (react-hook-form / zod), so each modal hand-rolls
  validation. Result: inconsistent error display, no field-level
  hints, no schema-driven defaults.
- Nothing surfaces server-side validation errors **on the field**
  — they go to a toast. Pydantic 422 envelopes are dropped.
- Long lists (vendor invoices, journal lines, lot balances) lack
  virtualization. ≥ 5 000 rows ≈ a 2-second jank.
- No keyboard shortcuts beyond Esc-to-close. The `/finance`
  power-user wants Tab+numpad through invoice lines without mouse.
- No CSV/Excel export anywhere except the analytics drills
  (and even those copy text, not a download).

### 2.3 Mobile

- Flutter app stubbed at Phase 3b/c; today only the voice-capture
  loop works end-to-end. Production board, MO release, material
  issue — all desktop-only.
- No offline cache; capture against weak Wi-Fi loses a payload
  on retry.
- No deep links (`v2dtex://mo/<id>`) so a notification can't
  jump to context.

### 2.4 Accessibility / i18n

- Locale strings exist for `en` / `ta` / `hi` but most new pages
  (Phase 4b/4c/4d Finance) ship hard-coded English. Same for
  Phase 3m Analytics.
- No `aria-label` audit; some clickable `<div>`s aren't focusable.
- No high-contrast theme; dark mode absent.

### 2.5 Information density

- The `/production` board surfaces 4 sub-tabs but no global
  search ("show me MO with lot LT-XYZ"). Lot lineage starts at the
  lot, not at the document the user is looking at.
- Analytics drill drawers don't yet support sort/filter on the
  fact rows. A 1 000-row table is hard to read without column
  filtering.
- Finance journals don't have a "view JE" drawer linking back to
  the source event (invoice / shipment / GRN). The data is on
  `journal_entry.source_event` but the UI doesn't surface it.

---

## 3. API gaps

### 3.1 Unfilterable list endpoints

Most `GET /<resource>` endpoints return the whole tenant's tail
limited to 500-2 000 rows. There's **no pagination**, **no
sort**, **no field projection**. Symptoms:

- `/finance/journal-lines` returns up to 5 000 rows even when the
  caller wants only the lines for one entry.
- `/production/orders` returns up to default 500 even when the
  user is filtering by status on the client.
- Inventory balances at scale (>100 000 cells) would OOM the
  client.

**Fix shape:** a uniform query convention
(`?limit=&cursor=&sort=&status=…`) and a `PageEnvelope` shared
schema returning `{rows, next_cursor, total_estimate}`. Then
TanStack `useInfiniteQuery` plugs in.

### 3.2 OpenAPI hygiene

- `scripts/gen_ts_client.sh` exists but **the web doesn't use the
  generated types** — it carries hand-written DTOs in
  `web/src/api/queries.ts` (~1 700 LOC). Drift between Pydantic
  and TS is inevitable.
- No request-id header on responses, so client logs can't be
  correlated to backend logs without DB lookups.
- No `Idempotency-Key` support for create endpoints. A user
  double-clicking **Post invoice** can produce two journal
  entries.

### 3.3 Error envelopes

- Phase 3e introduced a structured error envelope but it's
  inconsistently applied. ~40% of endpoints still raise raw
  `HTTPException(409, "free text")` which the toast can show but
  the UI can't localize.

### 3.4 Missing search

- No tenant-wide "find anything" endpoint. The `ai.search` is
  pgvector-driven document search; what's missing is a
  **structured** search across MO numbers, invoice numbers,
  shipment numbers, lot codes, etc.

### 3.5 Bulk write

- AR / AP have no bulk-post or bulk-create. A month-end batch of
  100 invoices is 100 round trips.
- Material issues + outputs are single-row. Mobile capture
  collects them in batches of 5-10; today the app posts each
  individually.

### 3.6 Webhooks / events out

- `core.outbox_event` exists but only consumes inside the app
  (analytics ETL). No outbound webhook delivery. A tenant who
  wants to push "invoice.posted" to their accounting system has
  to poll `/finance/journal-entries`.

---

## 4. Feature gaps (vs. design doc + SAP S/4HANA benchmark)

Cross-reference: `docs/design/finance_ai_first.md` Section 5.

### 4.1 Procurement (MM-equivalent)

- **No PR → PO workflow web**. The endpoints are CRUD-flat; a
  procurement officer can't approve / reject / convert via the
  UI. Phase 4a from the original plan was deferred — needs to
  return to scope.
- **No vendor scoring / OTIF on inbound**. Phase 4a should add
  a fact_purchase analytics tile and a per-supplier OTIF score.
- **No payment-run scheduler**. Phase 4c shipped manual vendor
  payments but no batch (`F110`-equivalent).

### 4.2 Bank reconciliation (FI-BL)

Promised in Phase 4f. **Missing entirely** today:

- No `bank_account` / `bank_statement` / `bank_statement_line` models.
- No statement-line ↔ payment matcher (the cash-application ML
  the design doc plans).
- Manual reconciliation is the workaround, in Excel.

### 4.3 Asset accounting (FI-AA)

Promised in Phase 4e. **Missing entirely**:

- No `fixed_asset` master, no depreciation runs, no
  asset-acquisition / impairment / retirement events.
- Maintenance assets exist (`maintenance.asset`) but they aren't
  joined to a financial book value.

### 4.4 Predictive cash flow (4h) + S&OP (IBP-lite)

- Cash forecast is *partial* — `ap_payment_due_forecast` and the
  baseline `late_payment_risk` exist; no end-to-end
  `cash_flow_forecast?days=90` band (P50/P80/P95).
- No aggregated S&OP view (demand vs. supply across plants /
  months / scenarios).

### 4.5 Document AI (4i) + finance copilot (4j)

- OCR adapter pattern is in place (`InvoiceOcrAdapter`,
  `set_default_ocr_adapter`) but only the heuristic stub ships.
- No remittance-advice parser; cash application is manual.
- No `/finance/copilot` chat surface; voice intents work but are
  capture-only, not retrieval (e.g. "show DSO trend").

### 4.6 Costing (CO-PC) deepening

- `costing` has rollup / variance services but no schedule for
  monthly variance run or per-MO cost trace UI.
- No standard-cost roll preview before commit (mirrors the
  allocation preview pattern in Phase 4d).

### 4.7 EHS / sustainability + GTS / DMS / CRM

All deferred per the original design study — call-out so they
aren't forgotten.

---

## 5. Functionality gaps (bugs / inconsistencies)

Items I found while writing this audit. None are *show-stoppers*
but several are paper-cuts:

### 5.1 OP_START missing in `prod_op_log`

The route-critical-path drawer derives op-start from the prior
op's OP_END (Phase 3l.5 limitation) — explicit OP_START rows
would let the chart distinguish setup-vs-run within a step.
**Owner:** MES capture path. **Effort:** small.

### 5.2 Pre-existing TS errors on PsmTimeline + ProductionGantt

Two long-standing diagnostics:
- `vis-data` `IdType` import — type re-export drift
- `useTranslation` / `dayTo` unused on `ProductionGantt.tsx`

`tsc` works at runtime but ESLint complains. Fix is mechanical;
take an hour.

### 5.3 Sales orders skip plant-rollup

`fact_sales` carries `plant_id` but the SO header doesn't
require one. Multi-plant tenants get NULL plant_ids on some
revenue rows.

### 5.4 Toast pipeline ignores 422 details

Pydantic field validation errors land as a generic "Bad request"
in the toast. The `errorFromApi` helper should pull the per-field
detail and map it back to the form.

### 5.5 ETL refresh is synchronous

`POST /analytics/refresh` runs the whole `refresh_all` in-thread.
Tenants with > 100 K shipments will time out the gateway. Should
be a background task with a status endpoint.

### 5.6 Late-payment-risk uses Decimal('60') style days

The score is computed via `1 / (1 + exp(-logit))` but inputs
aren't normalised (missing standardisation on
`mean_days_late`). Rocket-fast tenants with 0-day mean still
score 0.12 instead of 0. Calibration sweep needed.

### 5.7 Allocation rule weights re-roundtrip

Phase 4d service-router round-trips allocation rule `weight`
through Decimal → str → Decimal. Works, but a `Numeric(10,4)`
column would be cleaner than the `JSON` blob currently used.

### 5.8 No backups / migrations docs

`alembic upgrade head` works but there's no documented backup
strategy, no `pg_dump` smoke. A tenant that breaks production
has nothing to roll back to.

### 5.9 Auth: no MFA, no SSO

Single password against `bcrypt`. No TOTP / WebAuthn / SAML.
Fine for v1; required before any "production" tenant.

### 5.10 Tag-based allocations don't validate target tag schema

A typo in the rule (`{cost_centre: MKT}` vs. `cost_center`)
silently produces a no-op allocation. Schema validation against
known tag keys would catch it.

---

## 6. New roadmap (phased)

Two parallel tracks: **Feature phases** (the new modules / surfaces)
and **Cleanup tracks** (the gaps / fixes above). Each cleanup track
is small enough to run alongside any feature phase.

### 6.1 Feature phases (in priority order)

| Phase | Title | Effort | Unlocks |
|---|---|---|---|
| **4a** | Procurement web (PR → PO → GRN approval flow + vendor scoring) | M | Closes the AP 3-way-match round trip; gives a procurement officer a real screen |
| **4f** | Bank reconciliation (FI-BL) with ML matcher | M | Removes the biggest CFO pain point in Phase 4b/4c (manual cash app) |
| **4e** | Asset accounting (FI-AA) + QR asset register | M | Statutory requirement once a real tenant goes live |
| **4h** | Predictive cash-flow forecast (P50/P80/P95) + DSO / DPO trend | S | Builds on 4b risk + 4c due-forecast already shipped |
| **4i** | Document AI generalised (real OCR adapter — Mistral / Document AI / Textract) | M | Replaces Phase 4c stub with production-grade extraction |
| **4j** | Finance copilot (`/finance/copilot` chat) | M | Joule-equivalent: NL questions answered against trial balance + journals + facts |
| **5a** | Sales web (orders, shipments, pricing) | L | Last big "module on the API but not on the web" gap |
| **5b** | Inventory web (locations, lots, balances, movements) | L | Same |
| **5c** | Procurement web — full PR/RFQ/PO/GRN UI (extends 4a) | M | Same |
| **5d** | Mobile parity — production board + MO actions on Flutter | L | Shop-floor supervisor lives on mobile |
| **6a** | EHS / sustainability MVP (chemical inventory, MSDS, CO₂ per MO) | M | Industry / regulator requirement |
| **6b** | DMS / tech-pack (versioned design specs) | L | Textile-industry-specific |
| **6c** | CRM-lite (leads, opportunities, quotes) | M | Pipeline before SO |

### 6.2 Cleanup tracks (run alongside features)

| Track | Title | Effort | Notes |
|---|---|---|---|
| **C1** | Pagination + sort across list endpoints | M | Establishes the convention; web TanStack `useInfiniteQuery` plugs in |
| **C2** | OpenAPI-generated TS client | S | Replaces the 1 700-LOC hand-rolled `queries.ts` |
| **C3** | Form library adoption (react-hook-form + zod) | M | Field-level validation; centralises the ergonomics |
| **C4** | i18n sweep — Phase 3m / 4b / 4c / 4d strings | S | One PR per page |
| **C5** | Idempotency-Key support on create endpoints | S | Belt-and-braces for double-click |
| **C6** | Error envelope + 422 surfacing on forms | S | Closes Section 5.4 |
| **C7** | Async ETL refresh + progress endpoint | S | Closes Section 5.5 |
| **C8** | TS lint cleanup (PsmTimeline + ProductionGantt) | XS | One hour |
| **C9** | OP_START emission in MES capture | S | Closes Section 5.1 |
| **C10** | Late-payment-risk calibration sweep | S | Closes Section 5.6 |
| **C11** | Backup / restore docs + smoke pg_dump in CI | S | Closes Section 5.8 |
| **C12** | Tenant-wide structured search (`/search?q=`) | M | Closes Section 3.4 |
| **C13** | Bulk-create endpoints for material issues / outputs | S | Closes Section 3.5 |
| **C14** | Outbox webhook delivery (signed POST to a tenant URL) | M | Closes Section 3.6 |
| **C15** | Accessibility audit + dark mode | M | Polish phase |

### 6.3 Suggested 6-month sequencing

| Month | Feature | Cleanup |
|---|---|---|
| May 2026 | **Phase 4a** Procurement web | **C1** (pagination) + **C8** (lint) |
| June 2026 | **Phase 4f** Bank reconciliation | **C2** (OpenAPI codegen) + **C9** (OP_START) |
| July 2026 | **Phase 4e** Asset accounting | **C3** (form library) + **C6** (error envelope) |
| August 2026 | **Phase 4h** Predictive cash flow | **C7** (async ETL) + **C10** (risk calibration) |
| September 2026 | **Phase 4i** Document AI generalised | **C4** (i18n) + **C11** (backup docs) |
| October 2026 | **Phase 4j** Finance copilot | **C12** (search) + **C5** (idempotency) |

This places the **highest-pain CFO items** (procurement, bank
recon) in May–June. **Asset accounting** before any real tenant
goes live (statutory). **Predictive cash flow + Document AI +
Copilot** in Q3 to deliver the full AI-first finance promise.

The **5x and 6x phases** (sales web, inventory web, mobile parity,
EHS, DMS, CRM) line up for **Q4 2026 / Q1 2027** — they're
strategically important but not blocking.

### 6.4 Quick-win batch (1 sprint)

Independent of the phased roadmap, these can ship as a single
"quality" PR in a week or so:

1. **C8** — fix the TS lint warnings on PsmTimeline +
   ProductionGantt (1 h).
2. **C4** — add `en/ta/hi` strings for AnalyticsPage,
   FinancePage, GlSection, DashboardPage (½ day).
3. **C6** — `errorFromApi` reads Pydantic `loc` array and routes
   to per-field display (½ day).
4. **C5** — middleware that honours `Idempotency-Key` for
   `POST /finance/invoices`, `POST /finance/payments`,
   `POST /production/orders`, `POST /production/operations/complete`
   (½ day).
5. **C8 add-on** — `pyproject` ruff/mypy gate so warnings don't
   reaccumulate (½ day).

Deliverable: ~3 days of work, removes 5 chronic paper-cuts.

---

## 7. Risks worth flagging

| Risk | Mitigation |
|---|---|
| **Web TS DTO drift** vs. Pydantic | C2 (OpenAPI codegen) — high ROI, low risk |
| **Synchronous long-running endpoints** (ETL, allocation runs on big tenants) | C7 (async + status endpoint), batch-job worker shared with the existing `app.workers.replan` machinery |
| **Tenant onboarding without a real chart of accounts** | Continue the auto-create placeholder; document the override mechanism (`tenant.settings.gl_accounts`) |
| **No multi-currency** | Single-currency assumption baked into AR/AP/GL. A multi-currency tenant would need FX gain/loss postings + `currency_rate` table — Phase 4h+ ahead of any USD/EUR tenant |
| **Test surface lopsided to backend** | 187 backend tests, 0 web E2E. Add Playwright E2E for the critical paths (login → MO create → AR post → payment) |
| **Mobile parity deferred indefinitely** | Until 5d ships, the field operator can't release MOs on a phone — desktop-only operations are a non-starter for some tenants |

---

## 8. Recommendation

**Top of the list:** Phase 4a Procurement web + cleanup C1
(pagination) + C8 (lint). This unblocks the AP 3-way match story
end-to-end (a procurement officer can finally approve PRs / POs in
the UI), establishes the pagination convention everything else
needs, and pays off the lint debt in passing.

**Counter-arg:** if a real tenant is closer than the procurement
need, jump to Phase 4f (Bank rec) — manual reconciliation is the
single most painful thing in any real CFO's life and the ML
matcher is an immediate "wow".

Either path leaves the rest of the roadmap intact; the order
matters less than the cadence (one feature phase + one cleanup
track per month).

---

*End of roadmap study · awaits direction to execute.*
