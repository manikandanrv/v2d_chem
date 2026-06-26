# [V2D-ANC] AI-first FI/CO — design study & phased plan

**Status:** design proposal · awaiting approval before implementation.
**Author:** Claude (assist) · 2026-05-03.
**Supersedes:** the original Phase 4b plan ("plain AR sub-ledger") in
the `docs/SESSION_LOG.md` Phase 3n closing notes.

This doc benchmarks SAP S/4HANA's Finance & Controlling stack against
this codebase, identifies the specific friction points an AI-native
ERP can flatten, and lays out a 9-phase implementation plan that
replaces the original Phase 4b.

---

## 1. What SAP S/4HANA FI/CO actually contains (the benchmark)

SAP's modern Finance & Controlling stack ships in two umbrella
modules with ~12 sub-modules between them.

### 1.1 FI — Financial Accounting

| Sub-module | What it does | T-codes (representative) |
|---|---|---|
| **FI-GL** Universal Journal | Single source of truth for every posting | FB50, FBL3N, F.01 |
| **FI-AP** Accounts Payable | Vendor invoices, payment runs, withholding tax | MIRO, FB60, F110, FBL1N |
| **FI-AR** Accounts Receivable | Customer invoices, dunning, lockbox, credit limit | FB70, F150, F-32, FBL5N |
| **FI-AA** Asset Accounting | Asset master, depreciation, retirement, transfer | AS01, AB02, AFAB, ABAVN |
| **FI-BL** Bank Accounting | Statement upload, EBS, lockbox import | FF67, FF.5, F-58 |
| **FI-LC** Group Reporting / Consol. | Inter-company elimination, consolidation, FX | (Group Reporting) |
| **FI-DRC** Document & Reporting Compl. | E-invoicing, GST/VAT/SAF-T, statutory output | (DRC) |

### 1.2 CO — Controlling

| Sub-module | What it does |
|---|---|
| **CO-OM** Overhead Management | Cost centers, internal orders, statistical KPIs |
| **CO-PCA** Profit Center Accounting | Trading-margin segmentation by responsibility |
| **CO-PC** Product Costing | Standard cost roll, actual costing, variance |
| **CO-PA** Profitability Analysis | Margin by characteristic combinations |
| **CO-IO** Internal Orders | Cost collectors for events / projects / capex |

### 1.3 Modern S/4HANA AI capabilities (Joule + native ML, 2024-2025)

- **Joule** — natural-language copilot embedded across every Fiori
  surface ("Show overdue invoices for Reliance Retail," "Why did
  Q3 margin drop"). Powers retrieval + summarization on top of
  the Universal Journal.
- **Cash application ML** — match incoming bank lines to open
  invoices by parsing remittance advices (PDF/email). Confidence
  bands drive auto-apply / suggest / manual.
- **AP invoice scanning** — line-item extraction with structured-
  document OCR (SAP Document Intelligence + a Hyperscaler back-end).
  Tied to a 3-way match preview before posting.
- **Predictive Accounting** — cash-flow forecast, DSO / DPO
  projections, stress-test scenarios with a bring-your-own-driver
  panel.
- **Continuous Accounting (soft close)** — every transaction posts
  in real time; period close becomes a publish step, not a batch
  campaign.
- **Intelligent dispute case** — auto-classify customer disputes
  (price / qty / quality) from email + chat with NLP, route to
  the right collections specialist.
- **DRC** — government-mandated e-invoicing emits the file in the
  format the country's tax authority demands; AI helps with
  tariff-classification.
- **Cost-center reorg simulation** — "what would the books look
  like if we collapse two cost centers?" without committing.

### 1.4 Pain points in classical SAP FI/CO

These are why most CFOs still complain even after 4-year S/4
migrations:

1. **Cryptic t-code maze.** Three to five screens to do one thing
   (FB60 → MIRO → F110 → F-58 to "pay a vendor"). Useless without
   a trained user.
2. **Period-locked posting.** Even soft-close puts posts on rails;
   true real-time "today's number is today's number" is hard.
3. **Tightly coupled to the chart-of-accounts upload.** Reorgs and
   M&A rebuild ledgers from scratch.
4. **Hierarchy rigidity.** Cost-center / profit-center hierarchies
   are slot-based — moving a department forces archive + re-create.
5. **Allocation = batch jobs.** KSU3, KSV5, KSII run nightly. No
   live preview before commit.
6. **Reconciliation pain.** Bank line ↔ invoice matching is
   rule-based and brittle; >50% of mid-size tenants do it
   manually in Excel.
7. **Vendor / customer master duplication.** Same legal entity
   can exist as multiple records across plants. Master Data
   Governance helps but adds complexity.
8. **Reports are pull, not push.** No native push when DSO
   crosses a threshold; users must pull P&L, FBL5N, ZFI… by hand.
9. **Mobile-hostile.** Fiori is better than ECC SAPGui but still
   complex; voice is absent from finance flows.
10. **Audit trail is dense, not investigative.** Proper, but
    "explain this entry to me in plain English" is impossible
    without writing a 100-line ABAP report.

---

## 2. AI-first design principles (the redesign axes)

These are the levers an AI-native build pulls that S/4HANA struggles
with.

| # | Principle | Concrete UX consequence |
|---|---|---|
| 1 | **Voice-first capture** | "Bill Reliance for shipment SH-1042" → invoice draft. Already proven on the production board (Phase 2j); apply same `ai.interpret` to finance verbs. |
| 2 | **Document scanning everywhere** | Invoice OCR + line-item extraction; bank statement parsing; remittance-advice parsing. Reduces to **upload → confirm**, not type-from-paper. |
| 3 | **Copilot, not menu navigator** | "Why is DSO trending up?" reads payment history + dispute log + CRM notes and writes a paragraph. The user *talks*, the copilot *retrieves + summarizes*. |
| 4 | **Continuous close** | Every transaction posts in real time. "Soft close at 5pm daily" cadence, not "month-end campaign". |
| 5 | **Predictive, not reactive** | Late-payment risk score per customer (gradient-boosted on historical payment behaviour). Cash-flow projection bands (P50/P80/P95) on open AR + AP. |
| 6 | **Explainable AI for entries** | Every auto-posted journal carries a one-sentence "why," generated when the source event fires. Click any JE → narration. |
| 7 | **Mobile-native approval** | Approval flows are thumb-driven on a phone. CFO swipes through the day's GRN-IV mismatches at lunch. |
| 8 | **Cost-center / profit-center as multi-tag** | Replace rigid hierarchy with multiple non-exclusive tags. Reorgs become metadata edits, not ledger surgery. |
| 9 | **Conversational reconciliation** | "₹4.2 cr arrived from RTGS UTR XYZ; here are the 3 invoices it likely pays. Confirm?" — one tap. |
| 10 | **Voice-driven adjustment journals** | "Reverse JE 10042, note: duplicate posting" → done. Auditable, no t-code. |

These principles aren't theoretical add-ons; the codebase already
has the bones (Phase 2j `ai.transcribe / interpret / extract`,
Phase 3a device fleet, Phase 3l gantt with explainable narration,
Phase 3m analytics drills). Phase 4b on uses them.

---

## 3. What's already in this codebase

| FI/CO capability | Status | Where |
|---|---|---|
| Chart of accounts | **Yes** | `finance.gl_account` (Phase 2h) |
| Journal entries / lines | **Yes** | `finance.journal_entry` + `journal_line` |
| Auto-posting hooks (GRN, ship, prod-output, part-consume) | **Yes** | `finance.service.post_*` |
| Reverse / export journal | **Yes** | `service.reverse_journal`, `export_journal_entries` |
| External GL adapter shim | **Yes** | `finance.adapter.ExternalGLAdapter` |
| Customer invoice (AR) | **Missing** | — |
| Customer payment + applications (AR) | **Missing** | — |
| Vendor invoice (AP) | **Missing** | — |
| Payment run (AP) | **Missing** | — |
| Asset master + depreciation (FI-AA) | **Missing** | — |
| Bank account / statement / reconciliation | **Missing** | — |
| Cost-center / profit-center master | **Partial** | `journal_line.cost_center` is a free-form string today |
| Standard cost roll | **Yes (basic)** | `costing.service.rollup` |
| Actual cost variance | **Yes (basic)** | `costing.service.variance` |
| CO-PA (margin by N dims) | **Partial** | `analytics.fact_sales` + Phase 3m margin tile |
| Voice / NLP on finance | **Missing** | — |
| AP invoice OCR | **Missing** | — |
| Cash-application ML | **Missing** | — |
| Predictive cash-flow | **Missing** | — |

The Phase 2h GL stub is solid (auto-posting hooks, reverse,
external-adapter pattern). Everything north of GL — sub-ledgers,
predictive, document AI — is greenfield.

---

## 4. Phased implementation plan (replaces old Phase 4b)

Each phase is sized to land in a single focused work session
(backend + tests + web + commit). Phases are ordered by
**unlocks-the-most-immediate-value-per-day**, not alphabetically.

### Phase 4b — AR sub-ledger + predictive collections *(start here)*

**Backend models**
- `customer_invoice` (header) + `customer_invoice_line` (lines)
- `customer_payment` (header) + `customer_payment_application`
  (one row per applied invoice — partial allocations supported)
- `ar_aging_snapshot` (optional materialized aging at as-of date,
  for historical comparison; computed live for "current")

**Endpoints**
- `POST /finance/invoices` — create draft from variant + qty + price
- `POST /finance/invoices/from-shipment/{id}` — explode shipment
  lines into invoice lines (qty × unit_price + tax)
- `POST /finance/invoices/{id}/post` — flips DRAFT → POSTED, emits
  the existing AR/REVENUE journal via `post_journal`
- `POST /finance/payments` — create receipt (no apply yet)
- `POST /finance/payments/{id}/apply` — link to invoices with
  applied_amount; updates each invoice's paid_total, balance,
  status (PARTIALLY_PAID / PAID)
- `POST /finance/payments/{id}/post` — flips DRAFT → POSTED, emits
  the Cash/Bank → AR journal
- `GET /finance/ar-aging?as_of=YYYY-MM-DD` — buckets per customer
  (Current / 1-30 / 31-60 / 61-90 / 90+)
- `POST /finance/predictive/late-payment-risk` *(opt-in)* — per
  customer, returns a P(late > 30 days) score and the top
  3 features (last-12mo-payment-mean-days, dispute-count, etc.)

**AI angle**
- Voice command via existing `ai.interpret`:
  "Bill Reliance for shipment SH-1042" → drafts the invoice from
  shipment, opens the modal pre-filled.
- "Apply ₹4.2 cr from UTR ABC123 to INV-1001 and INV-1002" →
  drafts a payment + applications, opens for confirmation.
- Late-payment risk uses a **logistic regression** on historical
  payment data (small enough to train per-tenant in <1 s); avoid
  black-box ML at this scale.

**Web**
- New `/finance` page. AR aging bar chart at the top; invoice list
  with status / age / amount columns; click-to-drill drawer with
  the underlying lines + payment history.
- Invoice modal (manual or "from shipment") — same pattern as
  the Phase 3n Create-MO modal.
- Payment receipt modal with apply-to-invoices panel.

**Tests**
- Create invoice → post → journal_entry created with balanced lines
- Receive payment > invoice total → split into applied + on-account
- Apply payment partially → invoice status = PARTIALLY_PAID
- AR aging buckets: a 45-day-old invoice falls in 31-60
- Late-payment risk: tenant with no history returns 0.0 (cold start)

### Phase 4c — AP sub-ledger + invoice OCR + 3-way match

**Models**
- `vendor_invoice` + `vendor_invoice_line` (mirror AR structure)
- `vendor_payment` + `vendor_payment_application`
- `payment_proposal` (group of vendor_invoices to pay in one batch)
- `payment_run` (executes a proposal — issues NEFT batch / cheques)

**3-way match** (PR ↔ PO ↔ GR ↔ Invoice)
- Match key: PO number + line + qty
- Tolerance config per tenant (qty %, unit-price %, total %)
- Mismatches above tolerance → "ON_HOLD" status; UI surfaces a
  drawer with the three sides side-by-side.

**Document AI**
- `POST /finance/vendor-invoices/extract` accepts a PDF / image →
  calls the existing `ai.extract-so` adapter pattern but for
  invoices: OCR + LLM line-item parse + tax detection.
- Returns a *draft* `vendor_invoice` for the user to confirm.
- Fall back gracefully when confidence < threshold; flag fields
  that need human review.

**Predictive cash-flow** (combine with 4b's AR predictions)
- 30/60/90-day projection using open AR (with risk-adjusted ETA)
  + open AP (due-date based) + recurring AP from history.

### Phase 4d — Continuous-close GL extensions + tag-based allocations

**Models**
- `posting_period` (lightweight — `month`, `is_soft_closed`,
  `is_hard_closed`). No SAP-style fiscal year variants for v1.
- `allocation_rule` (driver-based: split account X by tag
  Y proportional to Z). Replaces SAP's KSU3/KSV5 batch jobs.
- `journal_line.tags` (JSONB) — multi-tag dimension replacing
  the rigid cost-center hierarchy.

**Endpoints**
- `POST /finance/periods/{ym}/soft-close` — flag period; further
  posts are allowed but stamped `late_post=true` for audit.
- `POST /finance/periods/{ym}/hard-close` — block further posts.
- `POST /finance/allocations/{id}/run-preview` — show resulting
  journal *before* committing it.
- `POST /finance/allocations/{id}/run` — commit.
- `GET /finance/trial-balance?as_of=...&tag.cost_center=...` —
  query trial balance with tag filters.

**AI angle**
- "Show me the P&L by cost center for last week" → SQL-on-tags +
  narrative ("Marketing was up 30%, driven by campaign launch on
  Wed").

### Phase 4e — Asset Accounting (FI-AA) + QR-scan asset register

**Models**
- `fixed_asset` (master: code, name, plant, useful_life_months,
  acquisition_date, acquisition_cost, salvage_value, method
  ∈ {SL, WDV, units-of-production})
- `asset_depreciation_run` + `asset_depreciation_line` (one line
  per asset per period)
- `asset_event` (transfer / impairment / retirement)

**Endpoints**
- `POST /finance/assets/{ym}/run-depreciation` — computes per-asset
  depreciation and posts journals (Dr Depreciation Expense, Cr
  Accumulated Depreciation).
- `GET /finance/assets/{id}/qr` — returns QR with the asset's
  code; scanning on the mobile reveals book value + history.

**AI angle**
- "Which assets are due for replacement next quarter?" → assets
  whose remaining useful life < 90 days, ranked by criticality.
- Photo-based asset register: take a picture, the LLM reads the
  nameplate (model #, serial #) → drafts the asset master record.

### Phase 4f — Bank reconciliation with ML matcher

**Models**
- `bank_account` (linked to a `gl_account.code`)
- `bank_statement` (file upload → header)
- `bank_statement_line` (one row per debit/credit on the statement)
- `bank_statement_match` (line ↔ payment / invoice / journal)

**ML matcher**
- Features per (statement_line, candidate_payment) pair: amount
  diff %, date diff days, reference-string Levenshtein, customer-
  name fuzzy match, currency match.
- Logistic regression initially; XGBoost when tenants have
  ≥1000 historical matches.
- Confidence bands: ≥95% auto-apply, 60-95% suggest, <60%
  manual review.

**Conversational reconciliation**
- "Reconcile yesterday's bank statement" → a UI drawer enumerates
  high-confidence matches with thumbnails of the matched invoice,
  one-tap accept all.

### Phase 4g — CO-PA expansion (margin by N dimensions)

**What we already have**: `analytics.fact_sales` with revenue,
cogs, margin per shipment.

**What to add**:
- `dim_channel` (DIRECT / DISTRIBUTOR / EXPORT / EXPORT-DROP)
- `dim_season` (SS26, AW25, …) — fashion-industry standard
- `dim_program` (campaign / promotion the order belongs to)
- Margin pivot UI accepting any 2 characteristics (table) or
  3 (chart with one as colour).

**AI angle**
- "Why did Q3 margin drop?" → slice attribution using SHAP-like
  decomposition: customer-mix + price + cost + volume effects.
  Returns a paragraph + a waterfall chart.

### Phase 4h — Predictive cash-flow + DSO/DPO forecasting

Built on top of 4b (AR risk) + 4c (AP cash-out). Extends the
analytics module:

- `GET /analytics/cash-flow-forecast?days=90` — daily cash position
  band (P50/P80/P95)
- `GET /analytics/dso-trend?bucket=WEEK` — already in Phase 3m
  shape; extend with a forward projection
- `POST /analytics/cash-flow-scenario` — what-if tools: "delay
  ₹2 cr of supplier payments by 2 weeks" → recomputes the band

**AI angle**
- Voice scenario: "What if Reliance pays late by 15 days again?" →
  the model adjusts the projection band live.

### Phase 4i — Document AI for invoices + remittance

**Models**
- `document_ingestion` (upload + extracted JSON + confidence)
- Reuse `ai.document_chunk` for storage; this is the structured
  layer on top.

**Endpoints**
- `POST /finance/documents/extract-invoice` (4c's invoice OCR
  generalised: any PDF + page hints)
- `POST /finance/documents/extract-remittance` (parse "thanks for
  paying invoices INV-1001, INV-1002 with UTR XYZ")
- `POST /finance/documents/extract-bank-statement` (4f-ready)

These are tenant-bring-your-own-key adapter endpoints — no model
weights baked into v2dtex.

### Phase 4j — Joule-style finance copilot

**End game.** A single ChatGPT-style surface on `/finance/copilot`
that:
- Reads from the trial balance (filtered by tag),
- Reads from `customer_invoice` / `vendor_invoice` /
  `bank_statement_line`,
- Writes (with confirmation) into draft invoices, draft journals,
  and reconciliation matches.

The system prompt explains the schema; tool calls execute the
SQL-on-tags. Reuse the existing Phase 2j `ai.search` pgvector
index for explainable retrieval.

**Voice channel** — same `mes/capture/voice` plumbing, tenant-
admin scope. The CFO can dictate while commuting.

---

## 5. Comparison matrix — SAP S/4HANA vs. proposed

| Capability | SAP S/4HANA + Joule | Proposed v2dtex | Gap-closing phase |
|---|---|---|---|
| Universal Journal | ✓ | partial (Phase 2h GL stub) | 4d (allocations + tags) |
| AR sub-ledger | ✓ | missing | **4b** |
| AP sub-ledger | ✓ | missing | 4c |
| Asset accounting | ✓ | missing | 4e |
| Bank reconciliation | rule-based + Joule | ML matcher | 4f |
| Soft-close / continuous accounting | ✓ | missing | 4d |
| Tag-based allocations | partial (Group Reporting) | tag-native from day 1 | 4d |
| Cash application ML | ✓ (Joule) | logistic-regression to start | 4f |
| AP invoice OCR | ✓ (Document Intelligence) | reuse ai.extract pattern | 4c |
| Predictive cash flow | ✓ (Predictive Accounting) | open AR + AP projection | 4h |
| Voice capture in finance | ✗ | ✓ (reuse 2j) | 4b → 4j |
| Mobile approval | partial (Fiori app) | thumb-first from start | 4b onward |
| Copilot (finance Q&A) | ✓ (Joule) | ✓ (Phase 4j) | 4j |
| Period-locked posting | ✓ (rigid) | soft-close (continuous) | 4d |
| Cost-center as hierarchy | ✓ (rigid) | tag-based (flat) | 4d |
| Document AI for remittance | ✓ (Joule) | ✓ (Phase 4i) | 4i |

The proposed stack reaches **functional parity with S/4HANA
Finance** at Phase 4i, **with a better UX everywhere voice or AI
can replace a t-code maze**. The deliberate trade-off: we don't
attempt FI-LC (consolidation) or DRC (e-invoicing) in v1 — both are
country/jurisdiction-specific add-ons that warrant a separate
discussion when a target market is locked in.

---

## 6. Risks and trade-offs

| Risk | Mitigation |
|---|---|
| **Auditor pushback** on AI-drafted journals | Every AI-drafted entry is a *draft*; a human posts. Audit log carries the LLM prompt + response for traceability. |
| **OCR / LLM hallucination on invoice line items** | 3-way match catches mismatches before posting. Confidence threshold blocks auto-post below 95%. |
| **Period-close compliance** | Soft close + audit-trailed late-post flag is acceptable in IFRS / Ind-AS for management reporting; for statutory output, hard-close at period boundary. |
| **Predictive model drift** | Per-tenant models retrain weekly; degrade gracefully to the deterministic rule when prediction confidence drops. |
| **Mobile-native UX** vs. ECC-trained accountants | Don't force mobile-only. Web + mobile parity. Keep keyboard accessible — accountants live on Tab + numpad. |
| **Tag-based allocations** vs. SAP cost-center hierarchies | Provide a one-time importer for SAP CSKS / CSKB exports so a tenant migrating off ECC can land their hierarchy as tags on day 1. |
| **Multi-tenant ML training cost** | Per-tenant models are tiny (logistic regression / GBT on ≤1M rows); training fits in a single FastAPI request budget. Ship-ready inference is in-process. |

---

## 7. Implementation order — recommendation

1. **Phase 4b** *(this iteration)* — AR sub-ledger + late-payment
   risk + voice capture. Closes the biggest user-visible gap on
   `/analytics`: the "Cash" tile that's promised but missing.
2. **Phase 4c** — AP sub-ledger + invoice OCR + 3-way match.
3. **Phase 4d** — soft-close + tag-based allocations. Required
   before period-end close becomes meaningful.
4. **Phase 4f** — Bank reconciliation (ML matcher). Tier-1 pain
   point for every CFO; high ROI per LOC.
5. **Phase 4e** — Asset Accounting. Less urgent than the above
   for typical textile tenants; but small surface, clean module.
6. **Phase 4h** — Predictive cash flow.
7. **Phase 4g** — CO-PA expansion (already half-shipped via
   `analytics.margin`).
8. **Phase 4i** — Document AI generalised.
9. **Phase 4j** — Finance copilot.

Each phase is a single commit with backend + alembic migration +
tests + web + SESSION_LOG entry, matching the rhythm of every
prior phase in this codebase.

---

## 8. Open questions before kicking off Phase 4b

Approval on these would let me start the build cleanly:

1. **Currency** — single-currency tenants (INR-only) for v1, or
   multi-currency from the start? (Multi-currency adds a
   `currency_rate` table + per-line FX gain/loss postings.)
2. **Tax model** — single GST rate per line (Indian textile
   default 5% / 12% / 18%), or generic multi-tax? (Generic adds
   ~30% backend complexity for marginal v1 benefit.)
3. **Late-payment risk model** — ship with a baseline logistic
   regression, or skip and add in Phase 4h alongside cash-flow?
4. **Voice capture in /finance** — wire it on day 1 (reuse
   `ai.interpret`) or defer to Phase 4j? Voice on day 1 is more
   work but ships the AI-first promise immediately.
5. **OCR provider** — adapter pattern (so tenants bring Azure
   Form Recognizer / GCP Document AI / AWS Textract / Mistral
   OCR keys), or pick one default? Recommend adapter.

Default answers if no objection:
1. **INR-only** for v1, multi-currency in 4h.
2. **Indian GST** simplified (one rate per line).
3. **Ship the baseline LR** in 4b; XGBoost in 4h.
4. **Voice on day 1** — proves the AI-first thesis end-to-end.
5. **Adapter pattern**, default-ship a Mistral OCR adapter
   (smallest API surface).

---

*End of design study · awaits approval before implementation.*
