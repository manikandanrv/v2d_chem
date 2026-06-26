---
title: "V2D-ERP — User Manual"
subtitle: "Version 1.6 · Modular cloud ERP for textile, fishnet & kitchen enterprises · by Voice2Data"
date: 2026-05-17
---

# V2D-ERP — User Manual v1.6

V2D-ERP is sold as an integrated suite or as à-la-carte product
lines, and now serves **multiple enterprise verticals** — textile
manufacturing, fishnet/twine manufacturing, and kitchen operations
(restaurants, hostels, canteens). This manual walks an operator
through the existing web console — master data, merchandising,
multi-level BOM, planning, production, quality, analytics,
sales/pricing, and an end-to-end **Order to Cash** flow tying it
all together.

## V2D suite map

| Code | Name | Coverage in this manual |
|---|---|---|
| **V2D-PPQ** | Production Planning & Quality | Production board · Planning · Quality · BOMs · Routings · Work centres · Plants |
| **V2D-MMI** | Materials Management & Inventory | Inventory · Partners (suppliers) · Lots & traceability |
| **V2D-ANC** | Accounting & Controls | Finance · AR · AP · GL · Trial balance |
| **V2D-SNM** | Sales & Merchandising | Sales orders · Styles · Price lists · Customers |
| **V2D-AAI** | Analytics & AI | Dashboards · Drill-downs · Voice capture |
| **V2D-HRM** | Human Resource Management | (Backend only — UI roadmap) |
| **V2D-AID** | AI Defect Management | Loom-state QA (4-point system) — `/aid/loom-state` |

> **What's new in v1.6** (since v1.5, 2026-05-17):
>
> * **Phase MMI-BIZTYPE — business/enterprise-type verticalization**
>   (Section 0A). A tenant is now provisioned for one or more
>   *business types* — **Textile Manufacturing**, **Fishnet / Twine
>   Manufacturing**, **Kitchen (Restaurant / Hostel / Canteen)** —
>   selected at tenant creation (platform console or `bootstrap`).
>   The choice is stored on `tenant.settings["business_types"]`
>   (mirroring the licensing precedent — no tenant-table migration).
> * **Per-vertical item-category seed** — a fresh tenant is seeded
>   only the item categories relevant to its verticals, plus an
>   always-on **common** bucket (General Consumables, Spare Parts,
>   Office Supplies). A textile tenant gets Yarn / Greige / Dyed
>   Fabric / Garment / Trims / Dyes & Chemicals / Packing; fishnet
>   gets Twine / Netting / Rope / Resin / Finished Net; kitchen
>   gets Ingredients / Produce / Dairy / Meat & Seafood / Dry Goods
>   / Beverages / Prepared Dish / Consumables. An enterprise can
>   span **multiple** verticals — the categories are the union.
> * **Verticalized catalog enums** — `product_type` gained
>   `TWINE / NETTING / ROPE` (fishnet) and `INGREDIENT / DISH /
>   BEVERAGE` (kitchen); `recipe_kind` gained `COOKING`. All legacy
>   textile values are retained.
> * **Domain-derived from the item category** — a product's
>   business domain is its linked `category.industry_domain`
>   (`Product.category_id`, new). Lists expose a `?domain=` filter
>   (`/master/products?domain=textile,fishnet`); the Items page
>   defaults the filter to the tenant's verticals. **Enforcement is
>   seed-and-tag, not a hard block** — an operator can still create
>   an off-domain row by hand if a genuine cross-vertical need
>   arises; the value is in the *defaults* and *filters*, not a
>   wall.
> * `POST /auth/token` now returns `business_types`;
>   `GET /master/business-types` is the catalog endpoint that drives
>   the pickers.
>
> **Carried forward from v1.5** (2026-05-17):
>
> * **Phase MMI-GRN — Gate Entry → Goods Receipt → per-line QA approve**
>   (Section 7A). Receiving is now a first-class workflow on top of the
>   existing `purchase.grn` table — no parallel tables, no duplicate
>   masters. New `purchase.gate_entry` keeps the security-gate arrival
>   log; `purchase.grn.purchase_order_id` is now optional so direct
>   GRNs (courier samples, free issues) are representable; every
>   `purchase.grn_line` carries its own `item_status` (PENDING →
>   ACCEPTED / REJECTED). The per-line **QA approve** modal mints a
>   Lot, books one HandlingUnit per package (CONE / ROLL / BAG / …),
>   optional QR codes register in the MMI-H `qr_label` table, and one
>   `inventory_txn(RECEIPT)` is posted via `inv_service.post_movement`
>   so the FIFO valuation layer (MMI-F) opens at the operator's
>   `unit_cost` automatically. When every line is terminal, the GRN
>   flips to **POSTED**, the linked PO advances to **RECEIVING**, and
>   the gate entry closes — all in one transaction.
> * **New sidebar entries** — `/inventory/gate-entries` and
>   `/inventory/goods-receipts` live under V2D-MMI alongside Purchase
>   Orders, between PO and MR. The legacy "post entire GRN" call
>   (`POST /grns/{id}/post`) is kept for scripted flows but is **no
>   longer the recommended path** — it bypasses FIFO valuation.
> * **IAM verbs** — `purchasing:gate-entry.{read,list,create,update,
>   delete,export,acknowledge,close,cancel}` and
>   `purchasing:grn.qa-approve`.
>
> **Carried forward from v1.4** (2026-05-10):
>
> * **V2D-AID Loom-state QA web UI** (`/aid/loom-state` · LS4) — bespoke per-roll inspection page: roll list with grade/status filters, defect-type dropdown, **live `= N pt` chip** computed by the same 4-point rule the backend uses, defect log table, **live grade preview** before finalize. AID is now an **active** product line (sidebar shows it alongside PPQ/MMI/ANC/SNM/AAI; HRM remains "Coming soon").
> * **Lot grade flows downstream** (LS5) — `inventory.lot.attributes.loom_state_grade` is surfaced as the top-level field `loom_state_grade` on every `LotOut` row; the Inventory Lots tab gains a **Grade column** + grade filter (any / A / B / C / REJECT). New endpoint `GET /inventory/lots-by-grade?grade=A` (or `?only_unrejected=true`) for the cut-order picker.
> * **Ship-time guard against REJECT lots** — `POST /sales/shipments/{id}/ship` now returns a structured **409 `shipment.rejected_lot`** envelope (with the offending lot codes) when any line points at a REJECT-grade lot. Pass `?allow_reject_lots=true` to override (e.g. shipping rejected stock back to the vendor or to scrap).
>
> **Carried forward from v1.3** (2026-05-10):
>
> * **V2D rebrand** (R0 + R1) — product is **V2D-ERP** with seven modular suites; sidebar groups every page under its owning suite; Dashboard shows a 7-tile **V2D suites** grid.
> * **Subcontracting · costing & QC-on-return** (Section 4.8 · SC1 + SC2) — auto-drafted AP vendor invoices on close + auto-spawned INCOMING `InspectionLot` on full return.
> * **Suite-prefixed API aliases** (R3) — every `/api/v1/<module>/...` is **also** reachable at `/api/v1/<suite>/<module>/...`.
> * **Per-suite licensing gate** (R5) — `tenant.settings.licensed_suites` enforces the SKU at request time.
>
> **Carried forward from v1.2** (2026-05-04):
>
> * **Sales** (`/sales`) — sales-order list + auto-pricing line modal (Phase 5a.1).
> * **Price lists** (`/sales/price-lists`) — tenant-default + customer-specific lists with qty tiers and discount overrides (Phase 5a.2).
> * **Credit-limit enforcement at SO confirm** — structured 409 with exposure breakdown + supervisor override toggle (Phase 5a.3).
> * **BOM master page** (`/masters/boms`) with **multi-level explode drawer** (Phase B1 + B2) — recursive tree-view of components down to depth N.
> * **Merchandising / Styles** (`/merchandising/styles`) — size-matrix axis editor + SKU explode (Phase M1).
> * **Inventory** (`/inventory`) — balances pivot · lots tab (with quarantine flag + lineage link) · locations · post-movement modal (Phase 7).
> * **Material-flow sankey UX rewrite** — synthetic step→step transition edges propagate chain weight, hover highlight + dimmed-others, custom HTML tooltip, edge-summary footer.

The screenshots in this manual were captured against the demo tenant
seeded by `scripts/seed_demo.py` (tenant `DEMO`, user
`admin@demo.local`, password `demo-admin-pass`).

---

## 0A. Business type — provisioning a tenant for its vertical (Phase MMI-BIZTYPE)

V2D-ERP runs three enterprise verticals off one codebase. The
*business type* is chosen **once, at tenant creation**, and shapes
the master data the tenant starts with.

| Business type | Code | Seeded item categories (+ always **common**) |
|---|---|---|
| Textile Manufacturing | `textile` | Yarn · Greige Fabric · Dyed/Finished Fabric · Garment · Trims & Accessories · Dyes & Chemicals · Packing |
| Fishnet / Twine Manufacturing | `fishnet` | Twine & Yarn · Netting · Rope & Cordage · HDPE/Nylon Resin · Finished Net · Packing |
| Kitchen (Restaurant / Hostel / Canteen) | `kitchen` | Raw Ingredients · Fresh Produce · Dairy & Eggs · Meat & Seafood · Dry Goods · Beverages · Prepared Dish · Kitchen Consumables |
| *(always)* | `common` | General Consumables · Spare Parts · Office Supplies |

**An enterprise can span multiple types.** Selecting *Textile* +
*Kitchen* (a mill with an in-house canteen) seeds the union of both
category sets plus `common`. Leaving the selection empty is
**open mode** — no vertical categories are pre-seeded and every
domain is visible in lists (this is exactly the pre-v1.6 behaviour,
so existing tenants are unaffected).

### 0A.1 Setting it

* **Platform console** — `/platform/tenants` → **+ New tenant**
  shows a *Business type(s)* multi-select. The tenant drawer has a
  *Business type(s)* section to add a vertical later (adding seeds
  the new categories immediately; removing only stops *future*
  seeding — existing rows are never deleted, so live data is safe).
* **CLI** — `python -m scripts.bootstrap --code ACME --name "Acme"
  --business-types textile,kitchen`.
* **API** — `POST /api/v1/platform/tenants` with
  `{"code","name","business_types":["fishnet"]}`.

### 0A.2 How it flows through the app

* A product's domain is **derived from its linked item category**
  (`Product.category_id` → `item_category.industry_domain`). A
  product with no category counts as `common` so nothing ever
  disappears.
* `POST /auth/token` returns the tenant's `business_types`; the web
  stores them and the **Items** page (`/masters/products`) defaults
  its *Business domain* filter to "My verticals". The operator can
  switch to *All domains* or a single domain at any time.
* List endpoints accept `?domain=` (comma-separated), e.g.
  `GET /api/v1/master/products?domain=textile,fishnet`.
* `GET /api/v1/master/business-types` returns the selectable
  catalog + the current tenant's selection (used by the pickers).

> **Design note — seed & tag, not a hard gate.** The selection
> drives *what you're given* and *what's filtered by default*; it
> does **not** reject an off-domain create. A textile tenant that
> genuinely needs a one-off kitchen item can still add it (and tag
> it to a kitchen category). This keeps multi-vertical and
> edge-case enterprises unblocked while keeping the 99% path clean.

---

## 1. Logging in

Open the web console at <http://localhost:5173>. The login page asks
for **tenant code**, **email**, and **password**. The first request
returns a JWT that is stored in `sessionStorage`; every subsequent
request is sent with `Authorization: Bearer …`.

![Login page](screenshots/01-login.png)

Once authenticated, the **AppShell** wraps the page with a top-bar
navigation. From v1.3 the navigation is **grouped by V2D suite**;
each menu carries a `PPQ` / `MMI` / `ANC` / `SNM` / `AAI` chip so
the integrator and operator can see at a glance which product line
a given page belongs to.

- **Dashboard** (`/`) — landing tiles + V2D suites grid (described below).
- **Devices** — shop-floor device fleet (enrollment, attestation).
- **PPQ** menu — Production · Planning · Quality · BOMs · Routings · Work centres · Plants · Products.
- **MMI** menu — Inventory · Partners (suppliers).
- **ANC** menu — Finance.
- **SNM** menu — Sales · Styles · Price lists.
- **AAI** menu — Analytics.
- **HRM** + **AID** chips — disabled "Coming soon" placeholders.

![App shell — suite-grouped sidebar](screenshots/02-shell.png)

### 1.1 V2D suites grid (Dashboard)
The Dashboard's lower half adds a 7-tile grid — one tile per V2D
suite — so a buyer or admin can see what's licensed and active. Each
active tile carries the suite's SKU code (e.g. `V2D-PPQ`), the short
display name, and a one-line summary; clicking the tile lands on
the suite's primary surface. Inactive suites (HRM, AID) render as
greyed dashed cards with a "Coming soon" tag.

![Dashboard with V2D suite tiles](screenshots/02a-dashboard-suites.png)

---

## 2. Master-data screens

Master data is seeded by `scripts/seed_demo.py`; in normal operation
admins maintain it through the master screens.

### 2.1 Plants
`/masters/plants`. Lists the legal entities, plants, and warehouses
configured for the tenant.

![Plants](screenshots/10-plants.png)

### 2.2 Work centers
`/masters/work-centers`. One row per machine cluster, each carrying a
**process family** (KNIT / DYE / WEAVE / CUT / SEW / PACK …). Process
family is the key the planning module uses to route an operation to a
machine; HR uses it for skill matrices.

![Work centers](screenshots/11-work-centers.png)

### 2.3 Products and variants
`/masters/products`. A product is the catalogue entry (style); a
**product variant** is the SKU after the size/colour matrix is applied.
Most of the rest of the system links to **product variants**, not
products.

![Products](screenshots/12-products.png)

### 2.4 Partners (customers + suppliers)
`/masters/partners`. Two tabs in one page; the same page reuses the
generic CRUD form pattern that ships with the shell.

![Partners](screenshots/13-partners.png)

### 2.5 Routings (visual step editor)
`/masters/routings`. Two-pane layout: routing list on the left, step
editor on the right. The step editor lets you reorder operations, bind
each step to a work center, set `setup_minutes` and `run_minutes_per_uom`,
and (Phase 2b) optionally link a master **recipe**.

The routing-template library on the same page lets you spin up a new
routing from a Datatex-style template (**KNIT-DYE-CUT-SEW-PACK**,
**WEAVE-FINISH-CUT-SEW**, etc.).

![Routings — visual editor](screenshots/14-routings.png)

> **Tip.** A product variant should have at most one **default**
> routing and one **default** BOM. The production-order service uses
> `master_service.resolve_routing` and `resolve_bom` to pick the
> defaults when an MO is created without explicit IDs.

### 2.6 BOMs (Phase B1 + B2)
`/masters/boms`. Two-pane layout: BOM list on the left, detail + lines
on the right. The detail pane shows header fields (code, output_qty,
default flag, status) and an editable line table (component variant,
qty, UoM, scrap %, optional `operation_sequence` to pin the line to a
routing step).

![BOM list](screenshots/15-bom-list.png)

![BOM detail · lines](screenshots/15a-bom-detail.png)

#### Multi-level explode (Phase B2)
Click **Multi-level explode** in the BOM header. The drawer asks for
a target qty + max depth and recursively walks the BOM tree:

* Each line's `qty_extended` = `qty × yield_factor × (1 + scrap_pct/100)`.
* If a line's component has its own default BOM, the engine recurses
  one level deeper (up to the requested max-depth).
* Cycles are detected and rejected with a clear error.

The drawer renders a tree with collapsible nodes per depth level,
running totals per-row, and a flat "leaves only" toggle (useful for
purchase planners who only care about the procurement side of the
explosion).

![BOM multi-level explode drawer](screenshots/15b-bom-explode.png)

> **Demo data.** The seed creates `BOM-G-01` (1 garment = 1.4 m of
> fabric F-01) **and** `BOM-F-01` (1 m fabric = 0.18 kg yarn Y-01),
> so exploding `BOM-G-01` for 100 PCS yields a 3-level tree:
> garment → fabric → yarn.

---

## 2A. Merchandising · Styles (Phase M1)

`/merchandising/styles`. Two-pane layout. The left pane lists every
style with its number, brand, season, fit, and lifecycle pill. The
right pane has three tabs:

1. **Header** — style attributes (garment_type / fabric_type / gender /
   fit / brand / season / customer_id / lifecycle / base_uom_code).
2. **Matrix** — the size/colour axis editor: one column per axis
   (COLOR / SIZE / FIT / LENGTH / CUSTOM), rows are values. Add /
   re-order / deactivate values; the **Explode** button cross-joins
   the active values into `StyleSku` rows + auto-creates a
   `ProductVariant` per SKU.
3. **SKUs** — the table of exploded variants.

![Styles list](screenshots/16-styles.png)

![Styles · matrix](screenshots/16a-styles-matrix.png)

> **Why this matters.** Garment ERPs spend most of their lives in the
> matrix view. A SAP-style "configurable material" mental model is
> overkill for textiles — the fabric/colour/size/fit cross-product is
> always known up-front, so we materialise SKU rows the moment the
> matrix is exploded and link MOs / SOs / inventory at the variant
> level (not the parent style).

---

## 3. Planning

`/planning`. Two top-level surfaces stacked vertically:

### 3.1 PCM heatmap (lifted above-the-fold)
The Production Capacity Model heatmap shows planned-load vs. capacity
buckets per process family, per day. Red cells are over-capacity,
amber are tight, green are healthy. Click a cell to drill into the
underlying jobs.

![PCM heatmap](screenshots/20-planning-pcm.png)

### 3.2 PSM timeline (machine-level Gantt)
The Production Scheduling Model assigns individual jobs to machines.
The vis-timeline component shows machine rows and time blocks; drag a
block to reassign / reschedule. Multi-select via shift-click for bulk
moves; toolbar buttons run **Run MRP**, **Replan**, **Compare
scenarios**, and **Narrate** (LLM-generated summary of what changed).

![PSM timeline](screenshots/21-planning-psm.png)

### 3.3 Critical-path overlay
Toggle the *CP overlay* on the PSM timeline. Highlighted jobs sit on
the critical path of their MO; if any of them slip, the MO's planned
end-date slips with it.

![Critical path overlay](screenshots/22-planning-cp.png)

### 3.4 Step-row Gantt mode
Switch from "by machine" to "by step row" for a process-family-aggregated
view. Useful for planners who care about throughput per family rather
than per machine.

![Step-row Gantt](screenshots/23-planning-steprow.png)

> **Where MRP runs.** `POST /api/v1/planning/replan` is the entry
> point. The web *Replan* button calls it. The service collects demand
> from six sources (sales orders, forecast, customer schedule,
> inquiries, quotes, manual) and emits **PROPOSED MaterialPlan** rows.
> Use the *Firm plans* action to promote them into
> `production.production_demand` (NEW) and `purchase.requisition`
> (DRAFT).

---

## 4. Production

`/production`. Master-detail layout. The left pane is the MO list; the
right pane shows the selected MO with its operations and three sub-tabs:

1. **Operations** — every routing step with its status pill.
2. **Material issues** — what's been consumed.
3. **Outputs** — what's been declared.
4. **Subcontract** — dispatched / returned bundles.

![Production board](screenshots/30-production-board.png)

### 4.1 Creating a new MO (Phase 3n)
Click the **+ New MO** button in the production-board header. The
modal asks for:

* **Number** — pre-suggested as `MO-YYYYMMDD-XXX` (3-char random
  suffix); accept or override.
* **Product variant** — dropdown of every product variant.
* **Qty planned** + **UoM** — UoM defaults to the variant's
  `base_uom_id` once the variant is picked.
* **Plant** *(optional)* — only relevant when the variant is
  produced in more than one plant.
* **Planned start / end** *(optional)* — supply both so the
  route critical-path drawer can compute slack.

![Production · Create MO modal](screenshots/30a-prod-create-mo.png)

On submit (`POST /production/orders`) the service:

1. Resolves the variant's default BOM and routing (via
   `master.service.resolve_bom` / `resolve_routing`).
2. Creates the MO in `DRAFT` status and stamps `bom_id` on it.
3. **Explodes the routing** into one `ProductionOperation` per
   `RoutingOperation` (preserves `sequence`, `work_center_id`,
   `qty_planned`, `qc_required`). Operations land as PLANNED.

The BOM itself is **not** exploded into pre-emitted issues — issues
land via `POST /production/material-issues` once material is
actually drawn from a stockroom (Section 4.2).

### 4.1.1 Releasing the MO
A new MO starts in `DRAFT`. Click **Release** → status moves to
`RELEASED` → operations remain **PLANNED** but are now eligible for
material issue / capture / completion. The first material issue or
capture flips the MO to `IN_PROGRESS`.

### 4.2 Issuing material
Click **Issue material** on the right pane → fill the variant, lot
(optional), location, qty, and primary UoM → submit. Behind the
scenes the service:

1. inserts an `inventory_txn` with `kind=CONSUME`,
2. decrements the `inventory_balance` row at the source location,
3. creates a `prod_material_issue`,
4. flips the MO from `RELEASED` → `IN_PROGRESS` if it was the first
   capture.

![Material issue dialog](screenshots/31-prod-issue.png)

### 4.3 Declaring an output
Click **Declare output**. Optionally supply an `output_lot_code` to
create a new lot, or pass `lot_id` to add to an existing one. Linked
input lots populate the `traceability_link` graph as `DERIVED_FROM`
edges so the lineage sankey works.

![Output dialog](screenshots/32-prod-output.png)

### 4.4 Completing an operation
Click **Complete** on any in-progress operation row. Supply
`qty_good` and `qty_scrap`. The service writes an `OP_END` log row,
flips the operation to `COMPLETED`, and (if every operation is done)
flips the MO to `COMPLETED`.

### 4.5 Route critical path drawer
Click **Route critical path** on the MO header. Drawer shows the
linear chain of operations as a strip with **Authored / Actual /
Variance** columns (Phase 3l.5). Variance is tinted green / amber /
rose; live (in-progress) estimates are dashed.

![Route critical path drawer](screenshots/33-prod-route-cp.png)

### 4.6 Material flow drawer (sankey · UX rewrite 2026-05-07)
Click **Material flow**. The sankey shows the per-MO flow: input
variants/lots → operation steps → output lots. Edge widths track
`qty_primary`. Edge colour distinguishes:

- **issued** — actual `prod_material_issue` row (indigo, solid);
- **planned** — BOM-line projection when no issue exists yet
  (amber, dashed);
- **recipe** — chemicals/dyes from the recipe step
  (Phase 3l.5, violet, dotted);
- **output** — declared output qty (emerald gradient);
- **transition** — synthetic step→step connector so the chain reads
  as a connected flow even before any material is issued (slate, wispy).

The chart is **responsive** (fills its drawer; ResizeObserver-driven),
hovering a link goes opaque while everything else dims, the tooltip is
a small HTML card with formatted qty / UoM / lot id, and the floating
top-right legend explains the colour codes. A footer summary
(`2 issued · 1 planned · 2 transitions`) makes the edge mix obvious at
a glance; for a fresh MO with no real material yet, an amber pill
warns *"Nothing issued yet — chain is illustrative."*

![Material flow sankey](screenshots/34-prod-material-flow.png)

### 4.7 Lot lineage drawer
On the **Outputs** tab, click any lot id → the lineage drawer opens.
Same sankey component in `mode="lineage"` mode. Toggle between
**Ancestors** (BACKWARD) and **Descendants** (FORWARD); each node
shows code · relation · qty-on-hand (Phase 3l.5).

![Lot lineage](screenshots/35-prod-lineage.png)

### 4.8 Subcontracting (SC1 + SC2 — backend, web pending)

Material sent out to a third-party processor (dyer, embroiderer,
printer, …) is modelled as a `SubcontractJob`:

- **PLANNED** → operator creates the job and pins it to an MO + op.
- **DISPATCHED** → `POST /production/subcontract-jobs/{id}/dispatch`
  moves the lot from the dispatch location to a virtual
  *subcontract location* belonging to the supplier. Material legally
  stays the tenant's, physically it is at the vendor.
- **RETURNED** → `POST /production/subcontract-jobs/{id}/return` moves
  the processed material back. **SC2** — when the cumulative return
  qty ≥ dispatched qty, the service auto-spawns an **INCOMING
  `InspectionLot`** anchored on the returned lot and pins its id
  back on `SubcontractJob.inspection_lot_id`. The operator clears
  it from `/quality` before the lot is released to next-step stock.
- **CLOSED** → `POST /production/subcontract-jobs/{id}/close`. **SC1**
  — looks up the most-specific active `SubcontractRateCard` (variant
  + process_family > variant > process_family > supplier-only),
  computes the billable charge (`return_qty × rate`), and drafts an
  AP `vendor_invoice` (idempotent on `job.invoice_id`). The
  default body `{"draft_invoice": true}` runs the auto-draft;
  pass `false` to close without creating the invoice.

#### Rate card

```http
POST /api/v1/production/subcontract-rate-cards
{
  "supplier_id": "<uuid>",
  "process_family": "DYE",
  "product_variant_id": null,            // omit for family-wide rate
  "rate": "8.50",
  "rate_uom_id": "<uoms.M>",
  "currency": "INR",
  "valid_from": "2026-04-01",
  "valid_to": null,
  "is_active": true
}
```

#### End-to-end (curl)

```http
# 1. Create + dispatch
POST /api/v1/production/subcontract-jobs
{ "number": "SUB-DYE-1", "production_order_id": "<uuid>",
  "production_operation_id": "<uuid>", "supplier_id": "<uuid>",
  "dispatch_qty": "100", "product_variant_id": "<uuid>",
  "lot_id": "<uuid>", "primary_uom_id": "<uoms.M>",
  "dispatch_location_id": "<uuid>", "subcontract_location_id": "<uuid>" }
POST /api/v1/production/subcontract-jobs/{id}/dispatch

# 2. Return + auto-spawn inspection
POST /api/v1/production/subcontract-jobs/{id}/return
{ "return_qty": "100" }
# → response includes "inspection_lot_id"; clear it via /quality

# 3. Close + auto-draft AP invoice
POST /api/v1/production/subcontract-jobs/{id}/close
{ "draft_invoice": true }
# → 100 × 8.50 = 850.00 INR drafted on the supplier's AP ledger
```

#### Deviations
The `subcontract_deviation` table captures qty/quality issues at
return (kind ∈ `SHORTAGE | DAMAGE | OFF_SPEC`, with optional
`claim_amount`). Endpoints:

- `POST/GET /api/v1/production/subcontract-deviations`

These feed the future ITC-04 / GST-57 job-work return when that
report ships (per `docs/design/textile_modules.md` SC5).

> **Web roadmap.** A dedicated `/subcontracting` page (Jobs · Aging
> · Rate cards · Deviations tabs) is planned in **SC4**; today
> these endpoints are scripted from operator-side jobs or the
> production-board action menu.

---

## 5. Quality

`/quality`. Five top-level tabs:

### 5.1 QC plans
List of plans. Each plan binds to a routing operation (or a product
type). Open a plan to manage its **parameters** in a side drawer
(min / max / target / unit, plus a `is_critical` flag).

![QC plans](screenshots/40-qa-plans.png)

### 5.2 Inspections
Lists every `inspection_lot`. Open a lot → measurement-entry drawer.
Out-of-spec measurements flip the lot to `NOT_OK`; you can attach a
non-conformance from the same drawer.

![Inspections](screenshots/41-qa-inspections.png)

### 5.3 Non-conformances + CAPA
NC list with status badges (OPEN / IN_PROGRESS / CLOSED). Each NC
links to one or more **CAPA** rows (corrective + preventive actions).

![NCs + CAPA](screenshots/42-qa-ncs-capa.png)

### 5.4 Certificates
Generate a signed PDF certificate for any passed lot. The PDF is
rendered server-side and saved against the inspection lot.

![Certificates](screenshots/43-qa-certificates.png)

---

## 6. Analytics (Phase 3m, NEW)

`/analytics`. Five KPI cards with weekly sparklines, a margin
breakdown table, a per-machine utilization table, and a drill drawer.

- **OTIF** — on-time-in-full % from `fact_sales`.
- **First-pass yield** — `qty_good / (good + scrap)` from
  `fact_production`.
- **Defects per 100 m** — from `fact_quality`.
- **Plan adherence** — `qty_completed / qty_planned`.
- **Machine utilization** — `actual / planned` minutes.

The header carries a **range picker** (Last 30 days / Last 90 days /
YTD), a **margin pivot** (customer ↔ article), and an **ETL Refresh**
button that triggers `POST /analytics/refresh` to repopulate the
warehouse from the OLTP tables.

Click any card to open the **drill drawer**: shows the underlying fact
rows joined with dim codes; the footer toggle narrows to "only
breaches / only under target / only with defects" so the planner can
pivot from headline to exception list without leaving the drawer.

![Analytics dashboard](screenshots/50-analytics.png)

![Drill drawer](screenshots/51-analytics-drill.png)

---

## 6.5 Finance — AR (Accounts Receivable, Phase 4b)

`/finance` opens with the **AR** top-tab. Five elements:

1. **Aging tile strip** — total outstanding plus the 5-bucket
   breakdown (Current / 1–30 / 31–60 / 61–90 / 90+).
2. **AR aging by customer** — same buckets pivoted by customer.
3. **Invoices tab** — every customer invoice with status pill
   (DRAFT / POSTED / PARTIALLY_PAID / PAID / VOIDED), Post button on
   drafts.
4. **Payments tab** — receipts with reference (UTR/UPI), method,
   applied amount, status.
5. **+ New invoice** + **+ Receive payment** modals at the top right.

![Finance · AR](screenshots/55-finance-ar.png)

### Posting workflow
* Draft via the modal (or `POST /finance/invoices`) → status DRAFT.
* Click **Post** → emits a balanced journal:
  Dr AR (total) · Cr Revenue (subtotal) · Cr Tax-payable (tax_total).
* Receive payment → apply to one or more invoices → Post → emits
  Dr Cash · Cr AR · (Cr Customer Advances when amount > applied).
* Each touched invoice's `paid_total` / `balance` / `status`
  updates atomically with the payment posting.

### Voice capture (AI-first)
Speak "Bill <customer> for shipment SH-1042" through the existing
Phase 2j voice channel — the `ai.interpret` heuristic returns a
`DRAFT_INVOICE` intent, the executor explodes the shipment lines
into a draft invoice for the AR clerk to confirm.

### Late-payment risk
`GET /finance/ar/late-payment-risk/{customer_id}` returns a
P(late > 30 days) score plus the three driver values
(mean_days_late, paid_invoice_count, overdue_open_count). Cold
starts at 0 with no history; grows monotonically with longer
mean-days-late and outstanding-overdue counts.

![Finance · Create invoice modal](screenshots/56-finance-create-invoice.png)

---

## 6.6 Finance — AP (Accounts Payable, Phase 4c)

Switch to the **AP (payables)** top-tab. Same shape as AR with
two extras specific to vendor-invoice flow.

![Finance · AP](screenshots/57-finance-ap.png)

### 3-way match
Every vendor-invoice line that links a `po_line_id` is
cross-checked against the PO unit_price and the cumulative
GRN qty (with tenant-tunable tolerance — defaults 5% qty, 2%
price). The line picks one of:

* **MATCHED** — within tolerance.
* **OVER_QTY** — invoice qty exceeds (received qty + tolerance).
* **OVER_PRICE** — invoice unit price exceeds PO unit price.
* **NO_PO_LINE** — line couldn't be linked (free-text invoice).

The header status mirrors the worst case: any failure → `ON_HOLD`,
all matched with PO links → `MATCHED`, free-text only → `DRAFT`.
A red banner alerts the user to ON_HOLD invoices and the row's
**Match column** shows `N/N ok` (green) or `X/N fail` (rose).

### OCR upload (Phase 4c stub)
The Log-vendor-invoice modal has two modes — **Manual** or **OCR
upload**. OCR pastes raw text, runs the heuristic adapter
(50% confidence by design — Phase 4i swaps in Mistral / Document
AI / Textract via the adapter contract), and populates the lines
for review.

![Finance · Log vendor invoice modal](screenshots/58-finance-vendor-invoice.png)

### Cash-out forecast
Sub-tab **Cash-out forecast** projects per-week vendor payments
across a 60-day horizon. Overdue invoices land in week 0.

### Voice (AP)
* "Log vendor invoice PINV-1234 against PO-5678" → `LOG_VENDOR_INVOICE`.
* "Pay vendor 50000 for VINV-100 and VINV-101" → `PAY_VENDOR`.

---

## 6.7 Finance — GL (General Ledger, Phase 4d)

Switch to the **GL (ledger)** top-tab. Three sub-surfaces.

### Trial balance
Per-account debit / credit / net at any `as_of` date. Net rule:
ASSET / EXPENSE = debit-credit; LIABILITY / EQUITY / REVENUE /
CONTRA = credit-debit. The totals row carries a **balanced** badge
that tints rose if debits ≠ credits.

The two filter inputs (**Tag key / Tag value**) narrow the
trial balance by an exact-match `journal_line.tags` lookup, e.g.
`cost_center = MARKETING` shows only lines tagged that way. Tags
replace SAP-style cost-center / profit-center hierarchies — flat
multi-tag dimensions on every journal line, queries filter by
exact-key match, reorgs become metadata edits rather than ledger
surgery.

![Finance · GL trial balance](screenshots/59a-finance-gl-tb.png)

### Posting periods (continuous close)
Type a **YYYY-MM** and click:

* **Soft-close** — posts still allowed but stamped `late_post=true`
  on every line, so audit can filter for late entries.
* **Hard-close** — posts blocked outright (server returns 409).
* **Reopen** — flips back to OPEN. The `late_post` flags on
  already-posted lines stay set.

Periods that haven't been touched are treated as OPEN (no row
required).

![Finance · GL periods](screenshots/59b-finance-gl-periods.png)

### Allocations (driver-based)
Replaces SAP cycles like KSU3/KSV5/KSII. Each rule says:

> Pick journal lines for `(account_tag, filter_tags)` in
> month `YYYY-MM`, sum the net (Dr − Cr), then re-distribute it
> across `targets` (each a `(weight, tags)` pair). The engine
> normalises weights and emits one debit per target plus a closing
> credit on the source bucket.

* **Preview** runs the math without committing — the table below
  shows the proposed lines.
* **Run** posts the journal at `min(month_end, today)` so a
  trial-balance `as_of=today` picks it up immediately within the
  running month.

The last target absorbs rounding so the legs balance to the cent.

![Finance · GL allocations](screenshots/59c-finance-gl-allocations.png)

---

## 6.8 Sales — Order entry (Phase 5a.1)

`/sales`. Two-pane layout:

* **Left pane** — every sales order with status pill (DRAFT / CONFIRMED
  / IN_PROGRESS / CLOSED / CANCELLED), customer name, requested
  delivery, total amount.
* **Right pane** — selected SO header + line table + per-customer
  exposure tile (see §6.10).

![Sales — orders list + detail](screenshots/53-sales-orders.png)

### Adding a line (auto-pricing)
Click **+ Add line** on a DRAFT SO. The modal collects sequence,
product variant, qty, UoM, and an *optional* unit price. **If you
leave unit price blank**, the Phase 5a.2 pricing engine resolves it
on the server before insert: customer-specific price list beats
default; variant-specific entry beats list-wide; largest qty-tier
≤ requested wins. The resolved price is stamped on the line and the
SO header's `total_amount` is recomputed.

![Sales — add-line modal (auto-pricing)](screenshots/54-sales-add-line.png)

> **Demo data.** The seed creates `SO-DEMO-01` (DRAFT, two auto-priced
> lines for CUST-01 — G-01 picks up the negotiated 618/PCS, F-01 picks
> up the default 180/M) and `SO-DEMO-02` (CONFIRMED for CUST-02 with
> a single G-01 line at the explicit list price 650/PCS).

## 6.9 Sales — Price lists (Phase 5a.2)

`/sales/price-lists`. Same two-pane shape. The left pane lists every
price list (DRAFT / ACTIVE / ARCHIVED); a single **default** ACTIVE
list is the tenant-wide fallback, customer-specific lists override it
for matched customers.

![Price lists — list view](screenshots/52-price-lists.png)

The detail pane shows header + the entry table. Each entry binds:

* `product_variant_id` *(optional — list-wide entry when null)*,
* `min_qty` — qty tier; the engine picks the largest tier ≤ requested,
* `unit_price` + `discount_pct` — applied as
  `effective_unit_price = unit_price × (1 − discount_pct/100)`,
* `valid_from / valid_to` — temporal envelope.

![Price list — detail](screenshots/52a-price-list-detail.png)

### `POST /sales/resolve-price` — debugging the engine
Probe the engine directly with the tenant's customer + variant + qty:

```http
POST /api/v1/sales/resolve-price
{ "customer_id": "<uuid>", "product_variant_id": "<uuid>", "qty": "200" }
```

The response carries the resolved `effective_unit_price`, the matching
`price_list_code` + `entry_id`, the chosen `min_qty_tier`, and a
`source` field (`customer_specific` / `default_list` / `no_match`)
so the support team can answer *why* a particular price came back
without re-tracing the resolution rules by hand.

## 6.10 Sales — Credit-limit enforcement (Phase 5a.3)

The Sales page header carries a per-customer **credit-exposure tile**
populated by `GET /sales/customers/{id}/credit-exposure`:

* **credit_limit** — from `partners.customer.credit_limit`;
* **open_ar** — sum of POSTED + PARTIALLY_PAID invoices' balance;
* **open_so** — sum of CONFIRMED + IN_PROGRESS sales-order totals;
* **exposure** — `open_ar + open_so`;
* **available** — `credit_limit − exposure` (null when no limit set).

![Credit-limit + confirm-with-override](screenshots/53-sales-orders.png)

### Confirming an SO
The **Confirm** button on a DRAFT SO calls
`POST /sales/orders/{id}/confirm`. The service:

1. recomputes the customer's credit exposure (open AR + open SO);
2. adds the SO total being confirmed;
3. compares against the customer's `credit_limit`;
4. flips the SO from DRAFT → CONFIRMED **iff** the new exposure stays
   under the limit (or no limit is set, or the user passed
   `override_credit=true`).

If the exposure would exceed the limit, the endpoint returns a
**structured 409**:

```json
{
  "error_code": "sales.credit_limit_exceeded",
  "message": "...",
  "exposure": { "credit_limit": "500000", "open_ar": "450000",
                "open_so": "20000", "exposure": "470000",
                "available": "30000" },
  "so_total": "65000"
}
```

The front-end opens a small confirmation dialog: *"This SO would push
CUST-01's exposure 35,000 over their 5L limit. Override?"* with a
**Confirm anyway** button that re-fires the call with
`override_credit: true`. Override usage is audited via
`credit_override_used` on the response.

> **Demo data.** The seed sets credit limits on CUST-01 (₹5L), CUST-02
> (₹25L), CUST-03 (₹1Cr). SO-DEMO-02 confirms cleanly under CUST-02's
> limit. Try opening SO-DEMO-01 (DRAFT, ~155k for CUST-01) and clicking
> Confirm — it stays under the 5L limit with no override needed; bump
> the line qty up and the override path fires.

---

## 7. Inventory (Phase 7, NEW)

`/inventory`. Header tile strip + three-tab table:

* **Tile strip** — total locations · total lots · lots in
  quarantine (rendered in amber when > 0) · balance rows with
  non-zero qty.
* **Balances tab** *(default)* — qty-on-hand pivoted by
  (variant × lot × location). Sortable by qty-primary, filterable
  by variant / lot / location text, and a *Hide zero-qty rows*
  toggle so the page stays useful as movement history grows.
* **Lots tab** — every lot with supplier batch, shade, and
  status badge (`CLEARED` green / `QUARANTINED` amber). The
  **View** button on a row opens the existing **lot lineage
  drawer** (sankey) — same component the production board uses.
* **Locations tab** — every location under every warehouse, with
  `kind` badge (`BIN` / `STAGING` / `QC_HOLD` / `DISPATCH` etc.).

![Inventory · Balances tab](screenshots/61-inventory-balances.png)

![Inventory · Lots tab](screenshots/62-inventory-lots.png)

![Inventory · Locations tab](screenshots/63-inventory-locations.png)

### Post movement (admin shortcut)
The **+ Post movement** button at the page header opens a single
modal that wraps `POST /inventory/movements`. Select the kind
(RECEIPT / ISSUE / TRANSFER / ADJUST), the variant, the source
location (and destination if TRANSFER), an optional lot, qty +
UoM, and a note. The modal is kept tight on purpose — it's a
fallback for the cases where the production / sales captures
don't fire (manual reconciliation, opening balance loads, cycle
counts).

![Inventory · Post movement modal](screenshots/64-inventory-post-movement.png)

> **Where movements come from in normal operation.** Most balance
> rows on this page are produced by the production-board capture
> path (material issues + outputs) and the sales-shipment ship
> action — the `/inventory` page is the consolidated read-out, not
> the primary entry point.

### Endpoints (still available for scripted flows)
- `GET /inventory/locations`, `GET /inventory/lots`, `GET /inventory/balances`
- `POST /inventory/movements` (RECEIPT, ISSUE, TRANSFER, ADJUST, PRODUCE, CONSUME, PACK, UNPACK)
- `GET /inventory/traceability/{lot_id}` for the lineage DAG (powers the lineage drawer).

---

## 7A. Receiving · Gate Entry → GRN → QA approve (Phase MMI-GRN, NEW in v1.5)

End-to-end receiving lives entirely on the existing `purchase.grn`
table — V2D's one-schema, RLS-multitenant convention means there
are **no parallel `tbl_*` tables**. Three states co-operate:

| Object | States | Where to find it |
|---|---|---|
| **Gate entry** (`purchase.gate_entry`) | NEW → ACKNOWLEDGED → GRN_CREATED → CLOSED (+ CANCELLED) | `/inventory/gate-entries` |
| **GRN** (`purchase.grn`) | DRAFT → POSTED (or CANCELLED) | `/inventory/goods-receipts` |
| **GRN line** (`purchase.grn_line.item_status`) | PENDING → ACCEPTED / REJECTED | inside each GRN's drawer |

The flow is **one continuous transition**: a GRN posted against
a gate entry advances the gate to `GRN_CREATED`; the per-line
QA approve flips lines terminal one at a time; once **every**
line is terminal the GRN finalises to `POSTED`, the PO (if
linked) moves to `RECEIVING`, and the gate entry closes — all
in a single service call (`grn_workflow_service.qa_approve_line`).

### 7A.1 Gate entries — the security-gate arrival log

`/inventory/gate-entries`. The watchman logs every arrival
(`COURIER` / `PERSON` / `GOODS`), even before the supplier or
PO is identified. A row carries `bill_dc_da_no`, `bill_date`,
`vehicle_no`, `no_of_items`, and an optional `supplier_id`
(plus a free-text `supplier_customer` for walk-ins).

| Status | Means | Operator action |
|---|---|---|
| **NEW** | Watchman logged the arrival | The receiving bay **acknowledges** once they're ready |
| **ACKNOWLEDGED** | Bay confirmed; ready to GRN | Receiving creates a GRN citing this entry |
| **GRN_CREATED** | A GRN has been posted against the entry | Automatic — set by the GRN POST |
| **CLOSED** | All GRN lines terminal | Automatic — set when the GRN flips POSTED |
| **CANCELLED** | Aborted (e.g. wrong delivery, refused) | Allowed only from NEW or ACKNOWLEDGED |

Endpoints: `POST /api/v1/purchasing/gate-entries`,
`POST /api/v1/purchasing/gate-entries/{id}/{acknowledge,close,cancel}`.

### 7A.2 Goods Receipt (GRN) — direct or PO-bound

`/inventory/goods-receipts`. Click **+ GRN** to capture the
header:

* **Supplier** + **receiving store** (a BIN-kind location) are
  required.
* **Purchase order** is **optional** (since v1.5) — direct
  GRNs against samples, free issues, or returns are now
  representable. A PO-bound GRN auto-bumps `po_line.qty_received`
  on QA approve and advances the PO to `RECEIVING`.
* **Gate entry** (optional) — picking one advances the gate to
  `GRN_CREATED` in the same call.
* **DC / Invoice no**, **invoice date** — the supplier-printed
  references that flow into the AP-invoice stub later.

Then add one or more lines via the **+ Line** button. Each
line is a *promise* of what the supplier delivered; nothing
hits inventory until QA approves.

### 7A.3 Per-line QA approve — where inventory actually opens

Drill into a DRAFT GRN, click **QA approve** on a PENDING line.
The modal has two tabs:

#### Approve tab (creates inventory)

| Field | Purpose |
|---|---|
| **Destination store** | Defaults to the GRN's `received_at_location_id`; can be overridden per line (e.g. quarantine bin). |
| **Batch code** | Used as the lot's `code` (so two lines from the same batch share a lot). |
| **Shade / Mfg date / Expiry date / Lot no** | Stamped on `inventory.lot.attributes`. |
| **Unit cost** | **Opens a FIFO valuation layer** (MMI-F) at this cost. Leave blank to carry over the PO line price. |
| **Packages** | One row per physical handling unit (CONE / ROLL / BAG / CARTON / BUNDLE / BEAM / DRUM / PALLET). Quantity + UoM per row; optional `supplier_reference_code` and `qr_code`. |

On submit, the service:

1. Resolves the destination location.
2. Creates / reuses an `inventory.lot` (keyed on the line's lot
   or the operator-supplied `batch_code`).
3. Looks up each `package_type` against the tenant's
   `inventory.hu_type` master and creates one `HandlingUnit`
   per row (with `weight_kg` / `length_m` / `pieces` filled in
   per UoM).
4. Registers any QR codes in `inventory.qr_label` so the unit
   is scannable from the floor immediately. Duplicate QR
   codes hit a **409**.
5. Posts a single `inventory_txn(RECEIPT)` via
   `inv_service.post_movement` — this is the key hook that
   atomically writes the txn + updates the balance + opens
   the FIFO valuation layer (MMI-F).
6. Stamps the line: `item_status='ACCEPTED'`, `lot_id`, and
   `inventory_txn_id`.
7. If `po_line_id` is set: `po_line.qty_received += total_qty`.
8. Calls `_maybe_finalise_grn`: if every line is terminal,
   flip GRN → `POSTED`, PO → `RECEIVING`, gate → `CLOSED`.

#### Reject tab

A single `reject_reason` text. Marks the line `REJECTED`; no
inventory is created. Once every line is terminal the GRN
still finalises (POSTED) — rejected lines are just audit
breadcrumbs.

### 7A.4 Worked example (curl)

```bash
# 1. Watchman logs the arrival.
curl -X POST /api/v1/purchasing/gate-entries -d '{
  "number": "GE-2026-0001",
  "receipt_type": "GOODS",
  "supplier_id": "<uuid>",
  "bill_dc_da_no": "DC-7782",
  "vehicle_no": "TN-01-AB-1234"
}'
# → status "NEW"

# 2. Receiving bay acknowledges.
curl -X POST /api/v1/purchasing/gate-entries/{id}/acknowledge
# → status "ACKNOWLEDGED"

# 3. Direct GRN (no PO) against the gate.
curl -X POST /api/v1/purchasing/grns -d '{
  "number": "GRN-2026-0001",
  "supplier_id": "<uuid>",
  "received_at_location_id": "<store-uuid>",
  "gate_entry_id": "<gate-uuid>",
  "dc_invoice_no": "DC-7782"
}'
# Gate auto-advances to "GRN_CREATED".

# 4. Add a line.
curl -X POST /api/v1/purchasing/grn-lines -d '{
  "grn_id": "<grn-uuid>", "sequence": 1,
  "product_variant_id": "<yarn-v-uuid>",
  "qty_primary": "100", "primary_uom_id": "<kg-uuid>",
  "description": "Acme 40s indigo"
}'

# 5. QA approves the line. Two CONEs of 60 + 40 KG; one QR.
curl -X POST /api/v1/purchasing/grns/{grn}/lines/{line}/qa-approve -d '{
  "store_location_id": "<store-uuid>",
  "batch_code": "B-2026-031",
  "shade": "indigo",
  "unit_cost": "120",
  "currency_code": "INR",
  "units": [
    {"package_type":"CONE","quantity":"60","uom_code":"KG","qr_code":"QR-CONE-001"},
    {"package_type":"CONE","quantity":"40","uom_code":"KG"}
  ]
}'
# → GRN flips POSTED, gate flips CLOSED, FIFO layer opens at 120 INR/KG.
```

### 7A.5 Endpoints

* `POST /api/v1/purchasing/gate-entries` · CRUD list/get also exposed.
* `POST /api/v1/purchasing/gate-entries/{id}/acknowledge`
* `POST /api/v1/purchasing/gate-entries/{id}/close`
* `POST /api/v1/purchasing/gate-entries/{id}/cancel`
* `POST /api/v1/purchasing/grns` *(custom POST — auto-advances the gate)*
* `POST /api/v1/purchasing/grn-lines`
* `POST /api/v1/purchasing/grns/{id}/lines/{line}/qa-approve`

> **Legacy compatibility.** `POST /api/v1/purchasing/grns/{id}/post`
> (the v1.4 "post entire GRN at once" call) is still present for
> scripted flows but **bypasses FIFO valuation** — prefer per-line
> QA approve for any path that needs costing or traceability.

### 7A.6 Permissions (IAM verbs)

* `purchasing:gate-entry.{read,list,create,update,delete,export}`
* `purchasing:gate-entry.acknowledge` — workflow
* `purchasing:gate-entry.close` — workflow
* `purchasing:gate-entry.cancel` — destructive, MFA-required
* `purchasing:grn.qa-approve` — workflow

---

## 8. Devices (shop-floor MES)

`/devices`. Lists every enrolled device (tablet / phone / scanner)
with status pills (PENDING / ACTIVE / REVOKED / LOST). Admins can:

- enroll a device (returns a one-time enrollment code + QR);
- revoke a device;
- view `last_attestation_at` for compliance.

The actual capture endpoints (`/mes/capture/voice`, `/mes/capture/qr`)
are called by the **Voice2Data mobile app**, not the web console.

![Devices](screenshots/60-devices.png)

---

## 9. End-to-end Order-to-Cash walkthrough

This section walks the full happy-path on the demo tenant.

### Step 1 — Master data is in place
Use `scripts/seed_demo.py` to populate plants, work centers,
products, BOMs, routings, customers, and lots. Verify on
`/masters/products` and `/masters/routings`.

### Step 2 — Customer places a Sales Order (Phase 5a.1)
On `/sales`, click **+ New SO**. Fill the modal (number, customer,
requested delivery). The new SO appears DRAFT in the left pane.
Open it → **+ Add line** → variant + qty + UoM (leave unit price
blank to invoke the auto-pricing engine, §6.9). Repeat per line.

Click **Confirm** to flip DRAFT → CONFIRMED. The credit-limit check
(§6.10) runs server-side and either confirms cleanly or returns a
structured 409 with the exposure breakdown — confirm with override
if a supervisor approves.

API-only path (idempotency / scripted seeding):

```http
POST /api/v1/sales/orders
{ "number": "SO-1001", "customer_id": "<uuid>", "currency": "INR",
  "status": "DRAFT", "requested_delivery": "2026-05-20" }

POST /api/v1/sales/order-lines
{ "sales_order_id": "<uuid>", "sequence": 1,
  "product_variant_id": "<uuid>", "qty_ordered": "100",
  "uom_id": "<uoms.M>" }   # unit_price omitted → auto-priced

POST /api/v1/sales/orders/<id>/confirm
{ "override_credit": false }
```

### Step 3 — Planner runs MRP
On `/planning`, click **Replan**. The service:

1. collects demand from SO + forecast + customer schedule + inquiry +
   quote streams,
2. aggregates per (variant, plant) into `demand_bucket` rows,
3. emits PROPOSED `MaterialPlan` rows (PRODUCE / PURCHASE).

The PSM timeline then shows the proposed jobs.

![Run MRP](screenshots/70-flow-mrp.png)

### Step 4 — Planner firms the plans
On the PSM scenario, multi-select the proposed plans → **Firm**.
PRODUCE plans become `production_demand` (NEW); PURCHASE plans
become `purchase.requisition` (DRAFT).

### Step 5 — Supervisor creates the MO
On `/production`, click **+ New MO**, fill the modal (Section 4.1),
submit. The new MO appears on the board in `DRAFT` status with
operations already exploded from the routing. (API-only path:
`POST /api/v1/production/orders` with the same fields the modal
collects.)

### Step 6 — Release the MO
On `/production`, select the MO → click **Release**. Status moves
DRAFT → RELEASED; operations move PLANNED.

### Step 7 — Shop floor captures
On the mobile app, operators capture material draws (voice / QR) and
operation completions. These land as `prod_material_issue`,
`prod_op_log`, and `prod_output` rows. Watch the `/production` board
update via 8-second polling.

### Step 8 — Quality inspection
On `/quality`, an `inspection_lot` is created automatically when an
operation that has `qc_required=true` completes. Open it → enter
measurements → out-of-spec triggers an NC.

### Step 9 — Output is declared
Once the last operation of the MO is `COMPLETED`, the MO status
flips to `COMPLETED` and the FG lot lives at the dispatch
location.

### Step 10 — Ship
SO → Shipment is API-only today:

```http
POST /api/v1/sales/shipments
{
  "number": "SH-1001", "sales_order_id": "<uuid>",
  "customer_id": "<uuid>", "dispatch_location_id": "<uuid>",
  "status": "DRAFT", "shipped_date": "2026-05-19"
}
```

Add shipment lines, then:

```http
POST /api/v1/sales/shipments/<id>/ship
```

This flips the shipment to `SHIPPED`, decrements stock at the
dispatch location, and stamps `sales_order_line.qty_shipped`.

### Step 11 — Analytics ETL
On `/analytics`, click **Refresh ETL**. The warehouse picks up the
new shipment and the OTIF / margin tiles update on the next render.

![Analytics after ETL](screenshots/71-flow-analytics-after-etl.png)

### Step 12 — Cash (Phase 4b/4c/4d — shipped)

The order-to-cash loop closes via `/finance`:

* **Phase 4b — AR** (Section 6.5): create the customer invoice from
  the shipment (manual or via voice), Post → Dr AR / Cr Revenue;
  receive payment → apply to invoices → Post → Dr Cash / Cr AR.
* **Phase 4c — AP** (Section 6.6): supplier invoices flow in (manual
  or OCR), 3-way match against PO/GRN, Post → Dr Inventory or
  Expense / Cr AP; vendor payments mirror the AR flow.
* **Phase 4d — GL** (Section 6.7): trial balance shows debit/credit/
  net per account at any `as_of` date; soft- or hard-close the
  period to gate further posts; allocations re-tag a source bucket
  across target tags weighted proportionally.

Every Posted journal entry shows up on `/analytics` after the next
ETL refresh — OTIF, FPY, defect rates, and margin all read from the
same fact tables that AR / AP entries land in.

---

## 10. V2D-AID — Loom-state QA (4-point grading)

`/aid/loom-state`. The first product line under the **V2D-AID**
suite. Per-roll fabric inspection: log defects, the system computes
the penalty using the industry-standard **4-point rule**, normalises
by area (per 100 sq.yd), and emits a grade (**A · B · C · REJECT**)
that tags the inventory lot. The grade flows downstream into pickers
and the dispatch action — see §10.4.

![Loom-state QA · per-roll inspection](screenshots/80-aid-loom-state.png)

### 10.1 The 4-point rule

| Defect length | Points |
|---|---|
| ≤ 3 in | 1 |
| 3 – 6 in | 2 |
| 6 – 9 in | 3 |
| > 9 in | 4 |
| Hole / opening, any size | 4 |

The same function evaluates the rule on the backend
(`app.modules.quality.service.compute_defect_points`) and on the
front-end (`computeDefectPointsClient` in `web/src/api/queries.ts`)
so the **live `= N pt` chip** in the add-defect form matches what
the server will record.

### 10.2 Grade thresholds

Industry-standard for first-quality fabric:

| Points / 100 sq.yd | Grade |
|---|---|
| ≤ 20 | **A** |
| 20 – 40 | **B** |
| 40 – 60 | **C** |
| > 60 | **REJECT** |

A roll's `area_sqyd` is `length_m × width_cm × 0.011960`. The
service stamps the final grade on `quality.inspection_lot.final_grade`
**and** mirrors it onto `inventory.lot.attributes.loom_state_grade`
so downstream surfaces (Inventory page, pickers, dispatch) see it
immediately.

### 10.3 Operator flow

1. **Start a roll** — click **+ New roll** on `/aid/loom-state`. Pick the fabric lot, enter roll number + length (m) + width (cm). GSM is optional.
2. **Add defects inline** — pick a defect type from the dropdown (SLUB · BROKEN_END · BROKEN_PICK · OIL_STAIN · KNOT · HOLE · MISSING_PICK · SHADE_BAR · BIRDSEYE · SLOUGH_OFF as a fallback; tenants can extend via `POST /quality/defect-catalog`). The `Hole?` checkbox forces 4 pts; otherwise the length-in field drives the chip. **Live grade preview** at the bottom shows what grade the roll *would* land at if you finalised right now.
3. **Finalize** — closes the inspection, stamps `final_grade`, and tags the inventory lot.

### 10.4 Grade flows downstream (LS5)

Once a lot carries a grade, every other surface respects it:

- **`GET /inventory/lots`** returns `loom_state_grade` as a top-level field on every `LotOut` row.
- **`GET /inventory/lots-by-grade?grade=A`** filters; **`?only_unrejected=true`** returns A/B/C + untagged lots (drops REJECT). This is the picker query for cut orders.
- **`/inventory` web · Lots tab** — new **Grade** column with a coloured pill (emerald A · lime B · amber C · rose REJECT) plus a grade filter dropdown.
- **`POST /sales/shipments/{id}/ship`** — when any line points at a REJECT-grade lot, the response is a structured **409 `shipment.rejected_lot`** envelope listing the offending lots. The override `?allow_reject_lots=true` lets the operator dispatch anyway (vendor returns / scrap shipments).

> **Tenant onboarding tip.** Loom-state QA is **opt-in**. Tenants
> that don't grade any rolls see no behaviour change — no lot
> carries the tag, the picker filter is a no-op, and the ship guard
> never fires. Onboarding starts with `POST /quality/qc-plans` to
> bind a WEAVING plan, then `POST /quality/loom-state/start` per
> roll.

### 10.5 Endpoint summary

| Action | Endpoint |
|---|---|
| Start inspection | `POST /quality/loom-state/start` |
| Bulk-add defects | `POST /quality/loom-state/{id}/defects` |
| List defects | `GET  /quality/loom-state/{id}/defects` |
| Finalize → grade | `POST /quality/loom-state/{id}/finalize` |
| List inspections | `GET  /quality/loom-state?grade=&status=` |
| Defect catalog | `GET/POST /quality/defect-catalog` |
| Lot grade filter | `GET  /inventory/lots-by-grade?grade=A` |
| Override REJECT | `POST /sales/shipments/{id}/ship?allow_reject_lots=true` |

---

## Appendix A — Screen ↔ endpoint map

| Screen | Primary endpoints |
|---|---|
| Login | `POST /auth/token` |
| Plants | `GET/POST /base/plants`, `…/warehouses`, `…/org-units` |
| Work centers | `GET/POST /base/work-centers` |
| Products | `GET/POST /master/products`, `…/product-variants` |
| Partners | `GET/POST /partners/customers`, `…/suppliers` |
| Routings | `GET/POST /master/routings`, `…/routing-operations`, `…/recipes`, `…/recipe-steps` |
| BOMs (B1+B2) | `GET/POST /master/boms`, `…/bom-lines`, `POST /master/boms/{id}/explode`, `GET /master/where-used/{variant_id}` |
| Styles (M1) | `GET/POST /master/styles`, `…/style-axes`, `…/style-axis-values`, `…/style-skus`, `POST /master/styles/{id}/explode` |
| Planning (PCM) | `GET /planning/pcm/*`, `POST /planning/pcm/seed-capacity` |
| Planning (PSM) | `GET /planning/psm/*`, `POST /planning/replan`, `POST /planning/firm-plans` |
| Production board | `GET /production/orders`, `…/operations`, `POST /production/orders/{id}/release`, `POST /production/operations/complete` |
| Material issues | `POST /production/material-issues` |
| Outputs | `POST /production/outputs` |
| Subcontract (SC1+SC2) | `POST/GET /production/subcontract-jobs`, `…/dispatch`, `…/return`, `…/close`, `POST/GET /production/subcontract-rate-cards`, `POST/GET /production/subcontract-deviations` |
| Loom-state QA (R6 LS3 + LS4) | `POST /quality/loom-state/start`, `GET/POST /quality/loom-state/{id}/defects`, `POST /quality/loom-state/{id}/finalize`, `GET /quality/loom-state?grade=&status=`, `GET/POST /quality/defect-catalog` |
| Lot grade flow (R6 LS5) | `GET /inventory/lots` (returns `loom_state_grade`), `GET /inventory/lots-by-grade?grade=&only_unrejected=`, `POST /sales/shipments/{id}/ship?allow_reject_lots=` |
| Route CP | `GET /production/orders/{id}/route-critical-path` |
| Material flow | `GET /production/orders/{id}/material-flow` |
| Lot lineage | `GET /inventory/traceability/{lot_id}` |
| Quality | `GET/POST /quality/qc-plans`, `…/inspections`, `…/non-conformances`, `…/capas`, `…/certificates` |
| Analytics | `POST /analytics/refresh`, `POST /analytics/kpi/*`, `POST /analytics/kpi/*/trend`, `GET /analytics/drill/*` |
| Finance · AR | `POST/GET /finance/invoices`, `POST /finance/invoices/{id}/post`, `POST/GET /finance/payments`, `POST /finance/payments/{id}/apply,/post`, `GET /finance/ar-aging`, `GET /finance/ar/late-payment-risk/{customer_id}` |
| Finance · AP | `POST/GET /finance/vendor-invoices`, `POST /finance/vendor-invoices/{id}/post`, `POST /finance/vendor-invoices/extract`, `POST/GET /finance/vendor-payments`, `POST /finance/vendor-payments/{id}/apply,/post`, `GET /finance/ap-aging`, `GET /finance/ap/payment-due-forecast` |
| Finance · GL | `POST /finance/journal-entries`, `POST /finance/journal-entries/reverse,/export`, `GET/POST /finance/posting-periods`, `POST /finance/posting-periods/soft-close,/hard-close,/reopen`, `POST /finance/trial-balance`, `GET/POST /finance/allocation-rules`, `POST /finance/allocation-rules/{id}/preview,/run` |
| Sales · Orders (5a.1) | `GET/POST /sales/orders`, `…/order-lines`, `POST /sales/orders/{id}/confirm` |
| Sales · Pricing (5a.2) | `GET/POST /sales/price-lists`, `…/price-list-entries`, `POST /sales/resolve-price` |
| Sales · Credit (5a.3) | `GET /sales/customers/{id}/credit-exposure`, `POST /sales/orders/{id}/confirm {override_credit}` |
| Inventory | `GET/POST /inventory/locations`, `…/lots`, `GET /inventory/balances`, `POST /inventory/movements`, `GET /inventory/traceability/{lot_id}`, `GET/POST /inventory/traceability-links` |
| Gate entries (MMI-GRN) | `GET/POST /purchasing/gate-entries`, `POST /purchasing/gate-entries/{id}/{acknowledge,close,cancel}` |
| Goods receipts (MMI-GRN) | `GET/POST /purchasing/grns`, `GET/POST /purchasing/grn-lines`, `POST /purchasing/grns/{id}/lines/{line}/qa-approve` |
| Devices | `GET /mes/devices`, `POST /mes/devices/enroll`, `…/revoke`, `…/attest` |

---

## Appendix B — Known gaps in v1.5

Items that already shipped since v1.0 are crossed out for context:

- ~~**No** "New MO" form in `/production`~~ — shipped in Phase 3n.
- ~~**No** invoicing / cash module yet~~ — shipped in Phase 4b/4c/4d.
- ~~**No** `/sales` web page yet~~ — shipped in Phase 5a.1 (orders +
  auto-pricing) and 5a.3 (credit-limit confirm).
- ~~**No** customer-pricing engine~~ — shipped in Phase 5a.2.
- ~~**No** multi-level BOM explode~~ — shipped in Phase B2.
- ~~**No** `/inventory` page~~ — shipped in Phase 7 (balances + lots + locations + post-movement modal).
- ~~**No** subcontract costing or QC-on-return~~ — shipped in SC1+SC2 (Section 4.8).
- ~~**No** loom-state fabric QA (4-point system)~~ — shipped in R6 LS1-LS5 (Section 10).
- ~~**No** lot-grade flow into pickers / dispatch~~ — shipped in R6 LS5 (Section 10.4).
- **Subcontracting web UI** (`/subcontracting`) — backend complete (Section 4.8); a four-tab page (Jobs / Aging / Rate cards / Deviations) is planned in **SC4**. ITC-04 / GST-57 export in **SC5**.
- **Cutting room** (marker · lay · cut · bundle) — design only; build planned in **CR1-CR8** in `docs/design/textile_modules.md`.
- **Vision QC + voice-reported defect logging** — V2D-AID v2 capabilities; loom-state QA (LS1-LS5) is V2D-AID v1.
- **Shipment creation** — API-only; no `/shipments` web view yet.
- **No** procurement web — PR/RFQ/PO/GRN are CRUD endpoints only.
- **No** allocation-rule create/edit form on `/finance` — rules
  are POSTed via the API (the GL allocations panel only displays
  + previews + runs).
- **No** WebSocket push — production polls every 8 s; finance every
  15 s; trial balance every 60 s.
- **OP_START** logs are not yet written by the MES capture path; the
  route-critical-path drawer derives op-start times from the prior
  op's `OP_END` and documents the approximation in the service
  docstring.
- **OCR adapter** is a heuristic stub (50% confidence by design) —
  Phase 4i swaps in a real provider.
- **HRM and AID suites** — surfaced as "Coming soon" tiles on the
  Dashboard. HRM has a backend module today; AID is greenfield (R6).

---

## Appendix C — API versioning & suite-prefixed paths (R3)

Every endpoint in the API is reachable at **two equivalent URLs**:

| Module path (legacy) | Suite-prefixed alias |
|---|---|
| `POST /api/v1/production/orders` | `POST /api/v1/ppq/production/orders` |
| `GET  /api/v1/inventory/balances` | `GET  /api/v1/mmi/inventory/balances` |
| `POST /api/v1/finance/invoices` | `POST /api/v1/anc/finance/invoices` |
| `GET  /api/v1/sales/orders` | `GET  /api/v1/snm/sales/orders` |
| `GET  /api/v1/analytics/kpis` | `GET  /api/v1/aai/analytics/kpis` |
| `POST /api/v1/quality/loom-state/start` | `POST /api/v1/aid/quality/loom-state/start` |
| `GET  /api/v1/inventory/lots-by-grade` | `GET  /api/v1/aid/inventory/lots-by-grade` *(also `/mmi/inventory/...`)* |

Lower-case suite codes are the SKU code with `V2D-` dropped: `ppq`,
`mmi`, `anc`, `hrm`, `snm`, `aai`, `aid`. Both paths invoke the
**same handler** with the same auth, tenant scoping, and rate-limit
behaviour — pick whichever reads better in your client.

The legacy `/api/v1/<module>/...` paths are kept indefinitely. See
`docs/api_versioning.md` for the full convention.

---

*End of manual · v1.4 · 2026-05-10*
