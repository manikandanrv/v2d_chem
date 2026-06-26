# [V2D-PPQ · V2D-AID] Textile-specific modules — gap analysis & roadmap

**Status:** strategy proposal · awaiting approval before scheduling.
**Author:** Claude (assist) · 2026-05-07.
**Companion docs:** [roadmap_2026q2.md](roadmap_2026q2.md), [sales_merch_bom_gaps.md](sales_merch_bom_gaps.md), [finance_ai_first.md](finance_ai_first.md).

This document covers three textile-industry modules where the current
ERP is short of competitors like **Datatex NOW**, **WFX**, and
**ApparelMagic**:

1. **Subcontracting / job-work** — partial scaffold; needs costing, QC-on-return, multi-leg, and web UI.
2. **Loom-state fabric QA (4-point system)** — generic QC engine exists; needs the textile defect taxonomy and grading logic.
3. **Cutting room** — fully greenfield (marker · lay · cut · bundle).

For each: the **current state**, **specific gaps**, **proposed
schema/API/UI**, and a **sequenced delivery plan** at the end.

---

### 1. Subcontracting / job-work

#### 1.1 Current state — skeleton lives in `production`

What's already on disk:

| Layer | Where | Status |
|---|---|---|
| Model | [app/modules/production/models.py:257](../../app/modules/production/models.py#L257) `SubcontractJob` | ✅ shipped — number, supplier, dispatch_qty, return_qty, status, lot, dispatch/subcontract locations |
| Status enum | `SUBCON_STATES = (PLANNED, DISPATCHED, RETURNED, CLOSED, CANCELLED)` | ✅ |
| Service: dispatch | [app/modules/production/service.py](../../app/modules/production/service.py) `dispatch_subcontract` | ✅ moves stock to a supplier-owned location via `inventory.txn` |
| Service: return | `return_subcontract` | ✅ moves stock back |
| REST | `production/router.py` CRUD + dispatch/return | ✅ |
| Schemas | `SubcontractJobIn` / `SubcontractJobOut` | ✅ |
| Supplier flag | [app/modules/base/models.py:238](../../app/modules/base/models.py#L238) `Supplier.is_subcontractor` | ✅ |

Wire-up: an MO operation flagged `process_family ∈ {DYEING, EMBROIDERY, PRINTING, ...}` can create a `SubcontractJob`, dispatch material to the supplier's "subcontract location" (a virtual stock-bucket per supplier), and pull back the processed output.

#### 1.2 Gaps

**A. Job costing**
- No `subcontract_rate_card` (per-supplier × per-process price per kg / per-meter / per-piece).
- No automatic AP-invoice draft on return — today the dispatch+return is a stock movement, not a billable event.
- No reconciliation of `dispatch_qty` vs. `return_qty` (yield % loss, claim line for shortage beyond tolerance).

**B. QC on return**
- `SubcontractJob.return_qty` accepts whatever the GRN clerk types. There is **no inspection lot raised on return**, so a defective dye lot can be received as good without leaving an audit trail.
- The textile-industry expectation: every return triggers an `InspectionLot` (4-point for fabric, AQL for trim) before the lot is released to next-step inventory.

**C. Returnable challan / GST 57**
- Indian GST mandates a "Form GST ITC-04" job-work return showing material sent and not returned within 1 / 3 years (inputs / capital goods).
- No model/report that aggregates open subcontract qty by supplier + age. CFO has to reconstruct it from raw `inventory.txn`.

**D. Multi-leg / chained subcontract**
- A grey fabric → dyer → printer → embroidery flow is 3 legs. Today each is a separate `SubcontractJob` with no parent-child link, so reporting "where is my lot now?" is manual.
- Need `SubcontractJob.parent_job_id` and a "chain" view that walks the tree.

**E. Per-supplier owned vs. tenant-owned**
- The "subcontract location" model treats material as still owned by the tenant (correct for legal title) but reports don't separate "with vendor — at risk" from "in-house". A simple location-type flag would fix it.

**F. Quotas / capacity**
- No view of "how much weaving capacity is allocated to vendor X this month" — relevant when a planner is choosing whom to dispatch to.

**G. Web UI — entirely absent**
- `/subcontracting` page does not exist. Today the only way to dispatch / return is via `curl`. Operators in dye-house liaison roles need a real screen.

**H. Mobile capture**
- A truck arrives with returns at 9 PM; the security-gate clerk has only paper. A scan-the-challan mobile flow → `SubcontractJob/return` would close the timing gap.

#### 1.3 Proposed additions

**Schema** (`app.modules.production.subcontract`):

```python
class SubcontractRateCard(Base, TenantMixin, TimestampMixin):
    # supplier × process_family × variant (optional) → rate per UOM
    supplier_id, process_family, product_variant_id?, rate, rate_uom_id, valid_from, valid_to

class SubcontractJob:
    # NEW columns:
    parent_job_id: UUID | None        # multi-leg chain
    expected_return_by: date | None
    yield_pct_target: Numeric(7,4) | None
    inspection_lot_id: UUID | None    # the QC raised on return
    invoice_id: UUID | None           # AP invoice once billed

class SubcontractDeviation:
    # one row per qty/quality issue at return
    job_id, kind (SHORTAGE | DAMAGE | OFF_SPEC), qty, claim_amount?, notes
```

**Service additions:**
- `compute_subcontract_charge(job)` — uses rate card × billable qty (return or dispatch, configurable).
- `draft_ap_invoice_from_subcontract(job)` — converts a CLOSED job into a vendor invoice line; idempotent on `job_id`.
- `raise_qc_on_return(job)` — auto-creates `InspectionLot` based on a `subcontract_qc_plan` per (supplier, process_family).
- `compile_gst_itc04(period_start, period_end)` — aggregates open + closed jobs into the statutory return shape.

**API:**
- `GET /subcontracting/jobs` — list with filters (supplier, status, age, parent).
- `POST /subcontracting/jobs/{id}/dispatch` — already exists, extend to enforce rate-card lookup.
- `POST /subcontracting/jobs/{id}/return` — extend to spawn inspection lot.
- `POST /subcontracting/jobs/{id}/close` — also drafts AP invoice.
- `GET /subcontracting/aging` — open jobs by age band (≤30d, 31-60, 61-90, >90).
- `GET /subcontracting/itc04?from=&to=` — statutory CSV.
- `GET /subcontracting/rate-cards`, `POST /subcontracting/rate-cards`.

**Web (`/subcontracting`):**
- Tab 1 — **Jobs**: list (supplier, ref, item, dispatch qty/uom, return qty, status, days-out), row → drawer with timeline (dispatched / received / inspected / closed / invoiced).
- Tab 2 — **Aging**: pivot by supplier × age band; click drills to job list.
- Tab 3 — **Rate cards**: editor with effectivity dates.
- Tab 4 — **ITC-04**: period picker, preview table, download CSV.
- Cross-cutting: a "Send to subcontract" action on `/production/orders/{id}` op-row when the op's process_family allows it — pre-populates the dispatch form.

---

### 2. Loom-state fabric QA (4-point system)

#### 2.1 Current state — generic QC engine reusable

What's already on disk:

| Layer | Where | Status |
|---|---|---|
| Plan | [app/modules/quality/models.py](../../app/modules/quality/models.py) `QcPlan` (kind ∈ INCOMING, IN_PROCESS, FINAL, PERIODIC) | ✅ generic |
| Parameters | `QcParameter` (NUMBER / BOOL / ENUM / STRING with target/limits) | ✅ generic |
| Inspection | `InspectionLot`, `InspectionResult` | ✅ generic |
| NCR / CAPA | `NonConformance`, `Capa`, `Certificate` | ✅ |
| Spec | [docs/03-LoomStateInspection_FunctionalRequirements.txt](../03-LoomStateInspection_FunctionalRequirements.txt) | ⚠️ **intent only** — no defect penalty table, no pass threshold |

Verdict from the survey: a `QcPlan(inspection_kind=IN_PROCESS, process_family=WEAVING)` with a row per defect category *can* host loom-state inspection — but the 4-point grading rules and per-roll grade output need new shape.

#### 2.2 Gaps

**A. Defect taxonomy is not in code.**
The 4-point system penalises every defect by length:

| Defect length | Points |
|---|---|
| ≤ 3 in (≤ 7.5 cm) | 1 |
| 3-6 in (7.5-15 cm) | 2 |
| 6-9 in (15-23 cm) | 3 |
| > 9 in (> 23 cm) | 4 |
| Hole / opening, any size | 4 |

…with **max 4 points per linear yard** and **max 4 points per running width**. Industry pass threshold for first-quality fabric: typically **≤ 20 points / 100 sq.yd** (or ≤ 20 points / 100 linear yd at 60" width). All of this is parameter data, not code, but **none of it is seeded today**.

**B. Defect log per inspection.**
`InspectionResult` is one-row-per-parameter — fine for "moisture %", wrong shape for "list every defect with x/y position, length, type". Need a sibling `FabricDefect` table keyed off `inspection_lot_id`.

**C. Per-roll grading.**
A loom output produces N rolls; each roll is a separate inspection target. Today `InspectionLot` ties to one `lot_id`. Need either:
- one `InspectionLot` per roll (preferred — keeps the model uniform), or
- a child entity `InspectionTarget(lot_id, roll_no, length_m, width_cm)`.

**D. Grade calculation.**
- Compute total points → points-per-100-sq-yd → pass / second / reject grade.
- Grade flows back to `inventory.lot` as a tag (`grade=A|B|C|REJECT`) so that downstream picks (cutting, dispatch) can filter.

**E. Width / GSM tolerance.**
- Beyond defect counting, weaving QA also flags width drift, GSM drift, end-density. These belong as `QcParameter` rows on the same plan.

**F. Operator UX**
- Today a QC clerk would have to type defect after defect into a generic form. The textile-industry expectation: tap on a 2D roll-canvas (length × width grid), pick defect type, enter length — calculator updates points live. We need a dedicated `LoomStateInspection` page, not a generic form.

**G. Photo evidence**
- `InspectionLot` has no `attachment_id`. Defects often need a picture for vendor disputes. Need a thin `inspection_attachment` table (reuses any future blob store).

#### 2.3 Proposed additions

**Schema** (extends `app.modules.quality`):

```python
class FabricDefect(Base, TenantMixin, TimestampMixin):
    inspection_lot_id: UUID
    position_m: Numeric(10,2)         # along length
    width_position_cm: Numeric(10,2)? # across width
    defect_type: str                   # FK to defect_catalog
    length_in: Numeric(10,2)?          # for linear defects
    points: int                        # computed via 4-point rule
    is_hole: bool
    photo_url: str?

class FabricDefectCatalog(Base, TenantMixin, TimestampMixin):
    code, name, default_severity, points_override?
    # seeded with: SLUB, BROKEN_END, BROKEN_PICK, OIL_STAIN, KNOT,
    #              HOLE, MISSING_PICK, SHADE_BAR, BIRDSEYE, SLOUGH-OFF, ...

class LoomStateGrade(str, Enum):
    A = "A"  # ≤ 20 pts / 100 sq.yd
    B = "B"  # 20-40
    C = "C"  # 40-60
    REJECT = "REJECT"
```

Add columns to `InspectionLot`:
- `roll_number`, `length_m`, `width_cm`, `gsm`, `total_points`, `points_per_100sqyd`, `final_grade`.

**Service additions:**
- `compute_defect_points(length_in, is_hole) -> int` — pure func, the 4-point rule.
- `grade_inspection(lot_id) -> LoomStateGrade` — sums defects, divides by area, applies threshold.
- `apply_grade_to_lot(inv_lot_id, grade)` — writes a tag/attribute on `inventory.lot`.

**API:**
- `POST /quality/loom-state/start` — creates an `InspectionLot` with kind=IN_PROCESS, process_family=WEAVING; expects `{lot_id, roll_no, length_m, width_cm, plan_id}`.
- `POST /quality/loom-state/{id}/defects` — bulk-add defects.
- `POST /quality/loom-state/{id}/finalize` — compute grade, close.
- `GET /quality/loom-state?status=&grade=&from=&to=` — list / filter.
- `GET /quality/defect-catalog`.

**Seed data** — ship a default catalog + a default plan (`PLN-LOOM-STATE`) with parameters: width tolerance, GSM tolerance, max points/100 sq.yd, end count, pick count.

**Web (`/quality/loom-state`):**
- Roll canvas page: grid view of length × width with tappable cells, defect-type dropdown, live points counter; submit closes the inspection and stamps the grade.
- Roll list with grade pill (A / B / C / REJECT) + filters.
- Dashboard tile: rolls graded today by grade; trailing-30 trend.

---

### 3. Cutting room (marker · lay · cut · bundle)

#### 3.1 Current state — entirely absent

There is no cutting model anywhere in the codebase. `find -name "*cut*"` returns nothing in `app/modules/`. Today the assumption is that a sewing MO consumes fabric directly — which works for piece-dyed / FG-buy scenarios but breaks for any vertically-integrated apparel manufacturer.

The cutting room is the **single biggest cost-leak point** in apparel manufacturing (typical 3-7% fabric loss in cutting), so visibility here is high-ROI.

#### 3.2 Concept primer (for non-textile readers)

| Concept | Plain-English |
|---|---|
| **Marker** | A 2D layout that places all garment pattern pieces (front, back, sleeves) on a single fabric width to maximise utilisation. Marker eff% = pattern-area / marker-area. |
| **Lay (or spread)** | The act of stacking N layers of fabric on the cutting table at the marker length. Inputs: roll(s), # plies, ply length. |
| **Cut order** | The job that consumes the lay — produces M × N cut pieces (M garments per marker × N plies). |
| **Bundle** | A bundle of like-cut-pieces (e.g., 30 × "size M front panel red", numbered, tied together) that flows through sewing. The unit of work-in-process between cutting and sewing. |
| **Bundle ticket** | A barcode / QR sticker on each bundle that the sewing line scans on completion. |

Datatex NOW, WFX, and FastReact all model these explicitly. The Voice2Data ERP doesn't.

#### 3.3 Gaps (i.e. everything)

**A. No marker-plan model.** No way to record marker length × width × pattern-area × eff%.

**B. No lay-plan model.** No record of which roll(s) were spread, how many plies, what ply length.

**C. No cut order.** A sewing MO doesn't know which cut bundles feed it.

**D. No bundle / bundle-ticket.** Each bundle should be a tracked entity from the cutting table to the bag-out station — without it, sewing-line WIP is invisible.

**E. No fabric utilisation analytics.** "What % of fabric did we lose in cutting last week?" has no answer today.

**F. No size-ratio breakdown.** A 100-piece SO with size mix S/M/L/XL = 20/30/30/20 has to be turned into a marker that produces those proportions. Today a planner does it on a spreadsheet.

**G. No recut workflow.** When 5 of 30 cut pieces are damaged at sewing, there's no recut request that goes back to cutting consuming a fresh fabric ply.

**H. No web/mobile UI.** Even if the models existed there'd be no way to drive them.

#### 3.4 Proposed additions

**Schema** (`app.modules.cutting`, new module):

```python
class Marker(Base, TenantMixin, TimestampMixin):
    __tablename__ = "marker"; __table_args__ = ({"schema": "cutting"},)
    code, name
    style_id (FK master.style)
    width_cm: Numeric(7,2)
    length_cm: Numeric(10,2)
    pattern_area_sqcm: Numeric(14,2)
    efficiency_pct: Numeric(7,4)  # pattern_area / (width × length)
    file_url: str?                 # PDF / DXF
    is_active: bool

class MarkerSize(Base, TenantMixin, TimestampMixin):
    __tablename__ = "marker_size"
    marker_id, size_code, qty_per_lay   # how many garments of this size per ply
    UNIQUE (tenant, marker_id, size_code)

class CutOrder(Base, TenantMixin, TimestampMixin):
    __tablename__ = "cut_order"; __table_args__ = ({"schema": "cutting"},)
    number (UK per tenant)
    production_order_id (FK production.production_order, nullable)
    sales_order_id (FK sales.sales_order, nullable)
    marker_id (FK)
    plan_layers: int               # # plies planned
    actual_layers: int | None
    fabric_lot_id (FK inventory.lot)  # the consumed roll
    issued_length_m: Numeric(10,2)?
    actual_length_m: Numeric(10,2)?
    status: PLANNED | LAID | CUT | BUNDLED | CLOSED | CANCELLED
    cut_at: timestamp?
    operator_user_id?

class Bundle(Base, TenantMixin, TimestampMixin):
    __tablename__ = "bundle"
    cut_order_id, bundle_no
    style_id, size_code, color_code, panel_code
    qty_pieces: int
    ticket_url: str?      # rendered QR PDF
    status: NEW | ISSUED_TO_SEWING | COMPLETED | LOST
    UNIQUE (tenant, cut_order_id, bundle_no)

class RecutRequest(Base, TenantMixin, TimestampMixin):
    cut_order_id, bundle_id?, panel_code, size_code, qty_pieces, reason, status
```

**Service** (`app.modules.cutting.service`):
- `plan_cut_order(so_id | mo_id, marker_id, layers)` — picks the fabric lot, computes consumption (`length_m = layers × marker.length_cm / 100`), creates the `CutOrder`.
- `mark_laid(cut_order_id, actual_layers, actual_length_m)` — locks the consumption and posts the inventory CONSUME against the fabric lot.
- `mark_cut(cut_order_id)` — generates `Bundle` rows from `MarkerSize × actual_layers`, with bundle_no convention `{cut_order_no}-{size}-{panel}-{seq}`.
- `print_bundle_tickets(cut_order_id)` — renders a PDF (one page per bundle) with QR `bundle://{id}`.
- `compute_utilisation(cut_order_id)` — `(pieces × pattern_area) / (actual_length_m × width_cm × layers)` → utilisation %.
- `link_bundles_to_mo(cut_order_id, production_order_id)` — wires bundles to a sewing MO so MES capture can scan them as input.

**Integration points:**
- **Inventory:** `mark_laid` writes a CONSUME txn against the fabric lot; the `style + colour + size + panel` group becomes a derived lot family in `inventory.lot` (one parent fabric lot → many cut-piece lots, captured via `inventory.traceability_link` `DERIVED_FROM`).
- **Production:** the sewing MO's `material_issue` step accepts `bundle_id` instead of `lot_id` (or in addition). Backflushing on output declaration auto-marks bundles COMPLETED.
- **Quality:** an in-process inspection plan with `process_family=CUTTING` can be raised on `CutOrder` (e.g. ply-count audit).

**API:** `POST /cutting/markers`, `POST /cutting/orders`, `POST /cutting/orders/{id}/lay`, `POST /cutting/orders/{id}/cut`, `POST /cutting/orders/{id}/print-tickets`, `POST /cutting/orders/{id}/recuts`, plus list/get on each.

**Web (`/cutting`):**
- Tab 1 — **Cut orders**: list (date, style, color, marker, layers, status, util%), row → drawer with marker preview, lay info, bundle list, ticket reprint.
- Tab 2 — **Markers**: list + create + upload DXF/PDF.
- Tab 3 — **Bundles**: list + filter by status; bulk action "print tickets".
- Cut-order drawer needs a **size-ratio editor** that, given an SO line's size mix, suggests a marker and # plies.

**Mobile / shop floor:**
- Scan bundle QR → "issued to sewing line 3" updates `Bundle.status` and writes a `prod_op_log` row.
- The sewing operator scans the bundle QR on first stitch ⇒ MES `OP_START`; on bag-out ⇒ `OP_END` + `qty_good = bundle.qty_pieces`.

---

### 4. Cross-module dependencies

- **Quality engine** is reused by both subcontracting (QC on return) and loom-state QA. Investing in `FabricDefect` and the per-roll inspection target shape pays off in two places.
- **Inventory traceability** — both subcontracting (lot crosses the legal/owned boundary) and cutting (parent fabric → child cut-piece lots) lean on `inventory.traceability_link`. No new graph type needed; existing `DERIVED_FROM` covers both.
- **Outbox events** — every new state transition (`subcontract.dispatched`, `subcontract.returned`, `loom_state.graded`, `cut_order.cut`) should emit so analytics ETL and downstream webhooks (per [roadmap C14](roadmap_2026q2.md#62-cleanup-tracks-run-alongside-features)) light up for free.

---

### 5. Sequenced delivery plan

In the order requested: subcontracting → loom-state QA → cutting room. Each phase is single-commit-sized except where flagged L.

#### 5.1 Subcontracting

| Phase | Title | Effort | Notes |
|---|---|---|---|
| **SC1** | Rate cards + cost reconciliation + AP-draft on close | M | New `subcontract_rate_card` table, service hook into Phase 4c AP. |
| **SC2** | QC-on-return — auto-spawn `InspectionLot` | S | Tiny service change; depends on a per-supplier default plan. |
| **SC3** | Multi-leg chain (`parent_job_id`) + chain view | S | Self-referential FK + a tree query. |
| **SC4** | `/subcontracting` web — Jobs / Aging / Rate cards tabs | M | Reuses TanStack pagination convention from C1. |
| **SC5** | GST ITC-04 export + aging report | S | CSV download; pure aggregation. |
| **SC6** | Mobile gate-in capture (Flutter) | M | After 5d desktop is solid. |

**Recommendation:** start **SC1 + SC2 together** — they unblock the costing story and the QC story in one PR. Then SC3 + SC4 in the next sprint.

#### 5.2 Loom-state QA

| Phase | Title | Effort | Notes |
|---|---|---|---|
| **LS1** | `FabricDefect` + `FabricDefectCatalog` models, seed catalog, 4-point service func | S | Pure backend; unit-tested. |
| **LS2** | `InspectionLot` extensions (roll_no, length_m, width_cm, total_points, final_grade) + grading service | S | Depends on LS1. |
| **LS3** | API endpoints (`/quality/loom-state/...`) | S | |
| **LS4** | Roll canvas web UI (tap-to-add-defect with live points) | M | Bespoke component; reusable for any fabric inspection later. |
| **LS5** | Grade tagging back to `inventory.lot` + filter on cut-order picker | S | Closes the loop into cutting. |

**Recommendation:** LS1 + LS2 + LS3 in one PR (entire backend), LS4 in a second PR (dedicated UI), LS5 third (integration).

#### 5.3 Cutting room

| Phase | Title | Effort | Notes |
|---|---|---|---|
| **CR1** | `cutting` module skeleton: `Marker`, `MarkerSize`, `CutOrder`, `Bundle` models + alembic migration | M | Greenfield; mirror the `production` module pattern. |
| **CR2** | Service layer: `plan / lay / cut / utilisation` + inventory CONSUME wiring | M | Extends `inventory.txn` with cut-piece child lots. |
| **CR3** | API endpoints | S | |
| **CR4** | Bundle ticket PDF rendering with QR | S | One-off JS PDF lib; cacheable per bundle. |
| **CR5** | `/cutting` web — Cut orders, Markers, Bundles tabs | L | The biggest UI surface; size-ratio editor is non-trivial. |
| **CR6** | Sewing-MO integration — accept bundle scan as material issue + auto-OP_START / OP_END | M | Touches MES capture path. |
| **CR7** | Recut workflow | S | Edge-case but operationally common. |
| **CR8** | Cutting analytics — utilisation % by style/marker, fabric loss trend | S | New `fact_cutting` ETL tile. |

**Recommendation:** CR1 + CR2 + CR3 in one PR (whole backend), CR4 + CR5 second, CR6 + CR8 third. CR7 last.

#### 5.4 Suggested 3-month sequencing

| Month | Subcontracting | Loom-state | Cutting | Cleanup |
|---|---|---|---|---|
| **June 2026** | SC1 + SC2 | LS1 + LS2 + LS3 | — | C1 (pagination) bleeds in if needed |
| **July 2026** | SC3 + SC4 | LS4 + LS5 | CR1 + CR2 + CR3 | C2 (OpenAPI codegen) so the new modules don't bake hand-rolled DTOs |
| **August 2026** | SC5 | — | CR4 + CR5 | C3 (form library) lands while CR5 is being built |
| **September 2026** | SC6 (mobile, optional) | — | CR6 + CR7 + CR8 | C7 (async ETL) for the fabric-loss tile |

This pushes the **biggest-revenue module (cutting)** to land mid-track, after subcontracting and loom-state have proven the patterns. Each phase is independently shippable; nothing blocks the next module from starting.

---

### 6. Risks specific to this track

| Risk | Mitigation |
|---|---|
| **4-point thresholds vary by buyer** (a Walmart-spec fabric ≠ a Marks & Spencer-spec fabric) | Make the pass threshold tenant-configurable per `QcPlan`, default 20 pts/100 sq.yd. |
| **Marker DXF parsing is hard** | Don't parse DXF in v1; treat it as an attachment. Marker geometry (length × width × pattern area) is operator-entered. Parse in a later phase if a tenant asks. |
| **Bundle ticket QR conflicts with existing label conventions** | Use a `v2dtex://bundle/<id>` URL scheme (already reserved for mobile deep links) so the same scanner works for MO + bundle. |
| **Subcontract rate-card sprawl** | Cap v1 at supplier × process_family granularity. Variant-specific rates only if a real tenant pushes back. |
| **Cutting room is fabric-only** | Trim cutting (collar bands, cuffs, labels) doesn't fit the marker model — ignore for v1; trim is consumed via the existing BoM line. |
| **Subcontract-location explosion** | One virtual location per supplier per plant scales fine; don't auto-create per item — overloads the location picker. |
| **Loom-state photo storage** | Until a blob store lands (Phase 3p?), ship the model column as nullable; web UI shows "attach photo" only when a presigned-url endpoint exists. |

---

### 7. Recommendation

The shortest path that delivers visible textile value is:

1. **SC1 + SC2** in one PR (~1 sprint) — turns the existing subcontracting skeleton into something a real liaison clerk can run end-to-end.
2. **LS1 + LS2 + LS3** in the next PR (~1 sprint) — pure backend; tested with seed defect logs.
3. **SC4** + **LS4** in parallel (~2 sprints) — first textile-specific UIs after the SO/Style/BoM track. Cutting comes after, not because it's smaller but because it's the largest surface area and benefits from the pagination + form library cleanups landing first.

**Counter-arg:** if the immediate tenant story is a vertically-integrated garment maker (cutting → sewing in-house, no dye-house outsourcing), jump straight to **CR1 + CR2 + CR3** — cutting visibility is the higher-ROI module for them. Either path leaves the rest of the track intact; only the leading edge changes.

---

*End of textile-modules study · awaits direction to schedule.*
