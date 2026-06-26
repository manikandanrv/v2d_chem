# [V2D-SNM · V2D-PPQ] Sales · Merchandising · BoM — gap analysis & roadmap

**Status:** focused gap study · companion to `docs/design/roadmap_2026q2.md`.
**Author:** Claude (assist) · 2026-05-04.

This document zooms into three deeply-related areas of the ERP:

1. **Sales Order** lifecycle (inquiry → quote → SO → release → shipment → invoice).
2. **Merchandising** master data (Style + axis matrix + consumption rules + tech-pack).
3. **BoM explosion** — where, how, and the holes in single-level vs. multi-level traversal.

For each: what exists on the **backend** (rich), what's on the **web** (mostly nothing),
the **specific gaps**, and a sequenced delivery plan.

---

## 1. Where each area stands today

### 1.1 Sales — backend is mature, web is **absent**

| Model | Backend | Web | Notes |
|---|---|---|---|
| `Inquiry` | CRUD | — | feeds MRP `_inquiry_demand` (soft-tier weight) |
| `Quote` | CRUD | — | feeds MRP `_quote_demand` |
| `SalesOrder` | CRUD + ship | — | header — number, customer, plant, status, requested_delivery, currency |
| `SalesOrderLine` | CRUD + customer-article resolver | — | `unit_price`, `qty_ordered`, `qty_shipped`, `line_total` |
| `Release` | CRUD | — | call-off against an SO (multi-release per SO) |
| `Shipment` + `ShipmentLine` | CRUD + `/ship` action | — | flips status SHIPPED, decrements stock at dispatch loc |
| `InvoiceStub` | CRUD | — | superseded by Phase 4b `customer_invoice` |
| `Claim` | CRUD | — | returns + concessions; never wired to AR credit notes |
| `CustomerSchedule` + `CustomerScheduleBucket` | CRUD | — | rolling delivery forecast from customer |
| **AR invoice** (Phase 4b) | full | **/finance · AR** | fully shipped |

Service entry-points exist for **`resolve_so_line_payload`** (auto-resolve `customer_article` →
`product_variant_id` via `CustomerArticleLink`) and **`ship_shipment`** (flip status, decrement stock,
bump `qty_shipped`). Both are fully tested. **Neither has a web surface.**

### 1.2 Merchandising — Style/Matrix shipped, no UI

| Model | Backend | Web | Notes |
|---|---|---|---|
| `Style` | CRUD | — | header — style_number, season, brand, garment_type, fit, gender, customer, lifecycle |
| `StyleSecondaryKey` | CRUD | — | external aliases (vendor / portal style numbers) |
| `StyleAxis` | CRUD | — | dimensions: COLOR / SIZE / FIT / LENGTH / CUSTOM |
| `StyleAxisValue` | CRUD | — | concrete values per axis |
| `StyleSku` | derived via `explode_style_matrix` | — | materialised cell of the cartesian product |
| `ConsumptionRule` | CRUD + `resolve_consumption` + `generate_bom_from_consumption` | — | per-style component qty with `axis_predicate` (most-specific wins) |
| `CustomerArticleLink` | CRUD | — | maps customer's part number to internal variant |
| `SpecSheet` + `SpecVersion` | CRUD + `approve_spec_version` | — | document versioning with approval flow |
| `Recipe` + `RecipeStep` (Phase 2b) | CRUD + `resolve_recipe` | — | dye / chemical processing; surfaces in the material-flow sankey but no editor |

The seed populates `STY-DEMO-01` with axes COLOR (RED/BLUE) × SIZE (S/M/L) → 6 SKUs and seeds
ConsumptionRules for fabric/buttons/zips with size-keyed predicates. **None of this is editable
from the web.**

### 1.3 BoM — single-level only, no multi-level explode, no UI

| Capability | Backend | Web | Notes |
|---|---|---|---|
| `Bom` header | CRUD | — | code, name, product_id, product_variant_id, selector (JSON), is_default, is_active, output_qty |
| `BomLine` | CRUD | — | sequence, component_variant_id, qty, uom_id, scrap_pct, **operation_sequence** (which routing-op consumes this), is_phantom |
| `resolve_bom` (default-resolution) | service | — | called at MO create; picks the variant's default BOM |
| **Recursive explode** | **missing** | — | a component that is itself manufactured doesn't auto-explode to its own BOM |
| **MRP-style demand explosion** | partial — `planning.service.run_mrp` rolls up demand from SO/forecast/inquiry/quote into `MaterialPlan` rows, but it's **net-change**, not a BOM-explode tree |
| `BomLine.operation_sequence` | yes | — | used by `material_flow` to attribute consumption to a routing step |
| BOM line **alternates** | missing | — | no concept of "if A is OOS, use B" |
| BOM **effectivity dates** (valid_from / valid_to) | missing | — | a BOM is either active or not |
| BOM **versioning / revisions** | missing | — | one BOM per variant; ECO replaces in place |
| **Where-used** lookup | missing | — | "show me every BOM that references this component" — no endpoint |
| **Cost roll-up** UI | service exists (`costing.service.rollup`) | — | call only; no preview-and-commit screen |
| **Phantom** BOM pass-through | model field exists (`BomLine.is_phantom`) | — | not honoured in `material_flow` or `production.service.create_production_order` |

---

## 2. Specific gaps

### 2.1 Sales / Order management

**A. Order capture**
- **No `/sales` page**. SO creation is `POST /api/v1/sales/orders` only.
- No customer-article lookup UX — operators paste product variant codes by hand instead of typing the customer's part number and letting the resolver find the variant.
- No order-confirmation generation (PDF / email).
- No proforma invoice surface even though Phase 4b AR can produce posted invoices.

**B. Pricing**
- `unit_price` is a single `Numeric(20,6)` on the line. **There is no pricing engine**.
- No customer-tier price lists, no quantity-break tiers, no promotional discounts, no currency conversion at line level.
- Effective-date pricing is impossible; a 1-Jan rate hike means rewriting old SO lines.
- No condition records (in SAP-speak: PR00, K007, RA00).

**C. Credit & risk**
- `Customer.credit_limit` exists but **isn't enforced** at SO confirmation. A customer over their limit can still place an order.
- No risk hold / supervisor override flow.
- Late-payment-risk score (Phase 4b) doesn't feed back into the SO-confirm step.

**D. Fulfilment**
- No reservation logic — confirming an SO doesn't reserve on-hand stock or proposed production.
- No partial-ship UI — backend tracks `qty_shipped` per line but the user can't see it on a board.
- No call-off / release management UI for blanket SOs.
- Returns / claims (the `Claim` model) are CRUD-only; no link to AR credit-notes.

**E. Channel**
- No EDI / B2B interface (most retailers want EDI 850/856/810).
- No sales-agent commission tracking.
- No customer-portal login (a B2B customer can't see their own orders).

### 2.2 Merchandising

**A. Style master**
- No `/merchandising/styles` page. The Style + axis + axis-value graph is API-only.
- No "explode preview" — the operator can't visually see the size-matrix grid before committing.
- No bulk style-import (a brand drops 200 styles per season; today that's 200 API calls).

**B. Tech-pack / spec sheet**
- `SpecSheet` + `SpecVersion` models exist with an approval flow. No UI to author, version, or approve specs.
- No measurement-chart UI (size POMs vs. customer tolerance).
- No image / artwork / pattern attachments — the model has no `file_ref` column.
- No fabric-spec linkage from style → fabric variant.

**C. Range plan / seasonal calendar**
- No range-plan view (which styles per season per customer).
- No critical-path-of-development (sample-due-by / approve-by / fabric-due-by).
- No collection / sub-collection grouping UI even though the column exists.

**D. Customer-style allocation**
- `CustomerArticleLink` model exists. No UI to bulk-import or manage these.
- No customer-specific labelling / care-label / packaging spec linked to the style.

**E. Lifecycle**
- `Style.lifecycle` field accepts DRAFT / DEVELOPMENT / APPROVED / IN_PRODUCTION / DISCONTINUED but no transition rules, no audit trail, no UI.

### 2.3 BoM explosion

**A. Multi-level BoM**
- A garment's BOM lists fabric (yards). The fabric variant has *its own* BOM (yarn → fabric) but `material_flow` and `create_production_order` only walk one level.
- Result: the planner can't see the full yarn-to-garment cascade in one view; MRP roll-up partially fills the gap but loses lot-level traceability.
- **Fix shape:** a recursive `explode_bom(variant_id, depth=N)` that walks BOM-of-BOM and returns a tree.

**B. Phantom BOM (SAP-equivalent)**
- `BomLine.is_phantom = True` is intended to be a transparent pass-through (don't issue at this level; explode straight to the children). **Not honoured anywhere today.**
- Without this, sub-assemblies with no inventory-keeping must be modelled as fully-issued items.

**C. BOM line richness**
- No alternate-component list per line.
- No effectivity dates per line.
- No "consumption type" (issued / phantom / subcontracted / backflushed).
- No rounding rules (e.g. cone weight quantum for yarn).

**D. Versioning / ECO**
- Only one active BOM per variant; replacing it in place means the old MO refers to a BOM that's been mutated.
- An Engineering Change Order (ECO) workflow doesn't exist — yet textile customers change trims mid-season every season.

**E. Cost roll-up UI**
- `costing.service.rollup` computes a standard cost from BOM lines + routing labour. No web surface to:
  - Preview the result before committing.
  - Compare standard vs actual variance per cost element.
  - Drill from total cost back to the contributing BOM line.

**F. Where-used**
- No `GET /master/boms/where-used?component_variant_id=…` endpoint. Removing or replacing a component requires hand-querying the DB.

**G. Reservation**
- Releasing an MO doesn't reserve material against on-hand. Two MOs for the same fabric can both release and only the first issue gets stock.

**H. Backflush**
- No "issue at output declaration" path. Today every issue is an explicit click.

### 2.4 Web modules — what would have to land

Per [docs/design/roadmap_2026q2.md](roadmap_2026q2.md) Phase 5a/5b/5c, but elaborated for Sales / Merch / BoM:

| Page | Surfaces | Models behind it |
|---|---|---|
| `/sales/orders` | List + detail + line editor + reserve / confirm / partial-ship | SalesOrder, SalesOrderLine, Release, Shipment |
| `/sales/quotes` | Inquiry → quote conversion, line copy, expiry | Inquiry, Quote |
| `/sales/customer-schedules` | Rolling forecast bucket grid | CustomerSchedule, CustomerScheduleBucket |
| `/sales/claims` | Claim list + approve + link to AR credit | Claim |
| `/sales/pricing` (new) | Price list editor, customer/article tiers, effectivity | new `price_list` + `price_list_entry` models needed |
| `/merchandising/styles` | Style list + create + lifecycle action | Style |
| `/merchandising/styles/{id}` | Detail tab: header · axes · matrix · consumption rules · spec sheet · tech pack | StyleAxis, StyleAxisValue, StyleSku, ConsumptionRule, SpecSheet/Version |
| `/merchandising/styles/{id}/explode` | Visual size-matrix grid preview before commit | `explode_style_matrix` |
| `/merchandising/spec-sheets` | Versioned tech pack list + approve flow | SpecSheet, SpecVersion |
| `/master/boms` | List + detail + line editor (with operation_sequence picker) | Bom, BomLine |
| `/master/boms/{id}` | Multi-level explode tree view + where-used + cost roll-up preview + clone-as-new-version | Bom, BomLine, costing.service.rollup |

**Cross-cutting widgets needed**:
- A reusable **VariantPicker** combobox that supports search by code / name / customer-article (replaces the current `<select>` showing every variant in one giant dropdown).
- A **SkuMatrixGrid** component for the style explode + the matrix-aware order entry (drop-in for SO line creation: pick a style, fill cells, the form generates one line per non-zero SKU).
- A **BomTreeView** for recursive explosion.

---

## 3. Suggested delivery plan

### 3.1 Sequencing

Three new feature phases, two cleanup tracks. Each is single-commit-sized.

| Phase | Title | Effort | Why now |
|---|---|---|---|
| **5a.1** | `/sales` MVP — orders list, line editor with `customer_article` auto-resolve, ship action | M | Closes the largest UX hole in O2C |
| **5a.2** | Pricing engine v1 — `price_list` + `price_list_entry` + per-line resolver hook + UI | M | Unblocks real customer pricing; Phase 4b AR posts whatever line totals come in, garbage-in/garbage-out today |
| **5a.3** | Customer credit-limit enforcement at SO confirm | S | Closes Section 2.1.C |
| **M1** | `/merchandising/styles` MVP — header CRUD, axis editor, matrix explode preview | L | Greenfield; biggest visible value to a textile merchandiser |
| **M2** | Spec-sheet web + tech-pack file attachments | M | Builds on M1; `SpecSheet` + `SpecVersion` already exist |
| **M3** | Consumption-rule editor with predicate previewer | M | Closes the gap from style → BOM ("compute this style's BOM") |
| **B1** | `/master/boms` web — list + line editor + version clone | M | The biggest editorial blocker today |
| **B2** | Recursive `explode_bom` + multi-level tree view + where-used endpoint | M | Closes Section 2.3.A and 2.3.F together |
| **B3** | Cost roll-up preview UI on top of `costing.service.rollup` | S | Reuses Phase 4d "preview-then-commit" pattern from allocations |
| **B4** | ECO / versioning + effectivity dates + alternate components on `BomLine` | L | Industry-grade; required before high-mix tenants |
| **C-pre** | Add `/master/boms/where-used` + `explode_bom` endpoints (paginated) | S | Backend-only; lets B2 land cleanly |
| **C-vp** | `VariantPicker` + `SkuMatrixGrid` reusable components | S | Foundation for both 5a.1 and M1 line entry |

### 3.2 Recommended order

1. **C-pre + C-vp** (1 sprint) — build the shared ingredients first.
2. **5a.1** — open `/sales` with a working SO entry path.
3. **B1** — bring up `/master/boms` with the BomLine editor.
4. **M1** — `/merchandising/styles` with the matrix explode.
5. **B2** — recursive explode + where-used (lands the deepest planner pain).
6. **5a.2 + 5a.3** — pricing + credit gate.
7. **M2 + M3** — spec sheets + consumption-rule editor.
8. **B3** — cost roll-up UI.
9. **B4** — ECO / versioning (largest, leaves last).

This order delivers value in roughly the same dependency direction as data flows: **style → BOM → routing → MO → SO → invoice**, so each phase makes the next one easier to test.

### 3.3 Quick-fix bundle (parallel, non-blocking)

Independent of the sequencing above, these are 1-day items:

- **`BomLine.is_phantom` honoured** in `material_flow` and `production.service.material_issues` (drop the "issue at this level" requirement).
- **`/master/boms/where-used`** GET endpoint with pagination.
- **`Customer.credit_limit`** enforcement on `POST /sales/orders` confirm action — return 422 with current outstanding + limit.
- **SO line auto-pricing** — when `unit_price` is omitted on SO line create, look up the most-specific `CustomerArticleLink.list_price` (add column).
- **`Claim` → AR credit-note** wiring — closing a Claim with a refund auto-drafts a negative-amount `customer_invoice` on the same customer.

---

## 4. Risks specific to this area

| Risk | Mitigation |
|---|---|
| **Style + matrix UX is genuinely hard** | Many ERPs (Centric, PLM-MK, Datatex) have whole modules just for this. Start with table view, not grid; iterate. |
| **Multi-level BOM cycles** | Add cycle detection in `explode_bom` (DFS with seen-set); reject self-referencing variants. |
| **Pricing engine complexity creep** | Resist condition-record DSL temptation. Two-layer first: customer-default price + tier override. Add complexity only when a tenant asks. |
| **ECO disrupts in-flight MOs** | `Bom.id` on MO is a snapshot; ECO creates a new BOM rev, doesn't mutate. Old MO keeps its bom_id. |
| **Web bundle bloat** | A `SkuMatrixGrid` rendering 6×8×4 = 192 cells is fine; a full-tenant style list with 5 000 rows isn't. Virtualize early. |

---

## 5. Recommendation

**Top of the list:** **C-pre + C-vp + 5a.1**. That sequence (~1 week of work) lights up `/sales` for the first time, builds the variant-picker every other future page will need, and delivers the most-asked-for missing screen. Phase 4f (Bank rec) is still the strongest *finance*-side next step; if the real tenant story is sales-heavy rather than finance-heavy, this Sales/Merch/BoM track jumps the queue.

A specific sprint plan I'd recommend:

- **Sprint 1 (1 week):** C-pre (where-used + explode_bom endpoints), C-vp (VariantPicker + SkuMatrixGrid in `web/src/components/`), 5a.1 (`/sales` orders list + detail + line editor).
- **Sprint 2 (1 week):** B1 (`/master/boms` list + line editor), M1 (`/merchandising/styles` header + axis editor + matrix explode preview).
- **Sprint 3 (1 week):** B2 (recursive explode + tree view), 5a.2 (pricing engine v1).

After that the parallel cleanup batch from `roadmap_2026q2.md` can resume (C8 lint, C4 i18n, C6 form errors, etc.).

---

*End of Sales / Merch / BoM gap study · awaits direction to schedule.*
