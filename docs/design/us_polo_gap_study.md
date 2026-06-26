# US Polo Assn. vertical-integration · gap study

**Scope:** map `docs/fullinteg/vertical_garment_manufacturing_v2.md` (the
"Classic Pique Polo SS24" reference build) onto V2D-ERP and call out
the gaps that prevent the seed from telling the complete operational
story.

**Companion artifact:** `scripts/seed_us_polo.py` hydrates the DEMO
tenant with a representative-but-not-exhaustive view of the same
order (50,000 pcs, Navy, US Polo Assn., 90-day lead-time).

---

## 1. What lands cleanly today

The seed wires the following without schema changes:

| Concept | V2D-ERP model | Notes |
|---|---|---|
| Customer (US Polo Assn., GSTIN, state) | `partner.customer` | Phase 0 GSTIN field used. |
| Suppliers (cotton, trims, thread) | `partner.supplier` | Same. |
| Plants (Spinning / Knitting+Dye / Cut / Sew / Finish) | `core.plant` | 5 plants for one mill. |
| Work centers (Ring spinning, Terrot S296 knitting, Soft Flow dyeing, Stenter, Lectra CNC cutter, Sewing line, Press, Pack) | `core.work_center` | `process_family` is a free-form string (SPINNING / KNITTING / etc.) — see §2.1. |
| Products (raw, yarn, fabric body, fabric rib, thread, button, interlining, label-set, packaging-set, garment) | `master.product` with `type` enum | The 10-row product table covers every BoM input. |
| Variants (1 per non-garment + 12 SKU variants for the size×colour matrix) | `master.product_variant` | `gsm` + `width_cm` on fabric variants. |
| Style + size matrix (S/M/L/XL × Navy/White/Black) | `master.style` + `style_axis` + `style_axis_value` + `style_sku` | Materialised 12-cell Cartesian product. |
| BoM (8 lines, per-garment consumption) | `master.bom` + `bom_line` | Scrap % per line; spec §2 fully expressed. |
| Routing (8 ops: spin → knit → dye → finish → cut → sew → press → pack) | `master.routing` + `routing_operation` | Each op carries setup minutes + run-minutes-per-uom for MES / PSM. |
| QC plans (yarn-incoming IPI/RKM, fabric 4-Point, in-line traffic-light, end-of-line POM) | `quality.qc_plan` + `qc_parameter` | POM-01..06 carry `lower_limit` + `upper_limit` for tolerance. |
| Sales order (50,000 pcs, ratio S:1 M:2 L:2 XL:1, 90-day promised delivery) | `sales.sales_order` + `sales_order_line` | One SO line per size. |

**Verdict:** the architectural skeleton is complete. A demo walk-through
of the order — from BoM explosion to production-order release to QC
plan attachment — works end-to-end on the seeded data.

---

## 2. Gaps that block a *full* operational story

### 2.1 Process-family vocabulary not enumerated

**What:** `core.work_center.process_family` and
`master.routing_operation.process_family` are `String(32)` columns. The
seed uses {SPINNING, KNITTING, DYEING, FINISHING, CUTTING, SEWING,
PRESSING, PACKING} by convention; nothing in the schema enforces it.

**Why it matters:** any planning / WIP / capacity report that filters by
stage relies on free-text matches. Typos silently disappear from
roll-ups.

**Fix (small):** introduce `core.PROCESS_FAMILIES` enum, migrate to a
PG enum column, accept the existing values as a starting vocabulary.

### 2.2 Defect-severity classification is free-form

**What:** spec §4.A demands Critical / Major / Minor with explicit
tolerance rules ("Zero Tolerance" for critical). V2D models:

- `quality.qc_parameter.is_critical` — a single boolean. No
  Major-vs-Minor distinction.
- `quality.non_conformance.severity` — a `String(32)` default `"MINOR"`.
- `quality.fabric_defect_catalog.default_severity` — also `String`.

**Why it matters:** the spec's "Quarantine / Rework / Pass" status
flags (§6) hinge on a tri-state classification. Today's binary
(`is_critical`) collapses Major and Minor.

**Fix (medium):**
- Add a `SEVERITY_LEVELS = ("CRITICAL", "MAJOR", "MINOR")` enum.
- Migrate `qc_parameter` to use an explicit `severity` enum column;
  keep `is_critical` as a derived view for back-compat (or drop it).
- Wire the auto-disposition rule (Critical → QUARANTINE, Major → REWORK,
  Minor → PASS) into the inspection submission path.

### 2.3 DHU (Defects per Hundred Units) not materialised

**What:** spec §6 names DHU as a top-line ERP metric. V2D has
`analytics.fact_quality.defect_count` + `qty_inspected_m`, so DHU is
*derivable* at query time but isn't stored.

**Why it matters:** the standard quality-dashboard widget needs DHU
per (shift, line, day, garment). Computing it on every dashboard load
across millions of inspection rows pushes that cost onto every read.

**Fix (small):** add `dhu_value: Numeric(8,4)` to `fact_quality` and
populate it during the analytics ETL (the row already has `defect_count`
+ `qty_inspected`, so it's a single multiply-and-divide).

### 2.4 Carton barcoding (EAN-13) not modelled

**What:** spec §5 + §6 calls out EAN-13 barcode scanning for cartons.
`inventory.handling_unit` has `code`, `lot_id`, `weight_kg`, `length_m`,
`pieces`, `is_packed`, `parent_hu_id`, but no barcode field.

**Why it matters:** dispatch scanning needs a deterministic 13-digit
key on each carton; the current `code` field accepts any string but
isn't validated as EAN-13 and doesn't fall under a dedicated index for
the scan-lookup path.

**Fix (small):**
- Add `barcode: Mapped[str | None] = String(13)` with a CHECK constraint
  for digit-only + length 13.
- Index it (`UniqueConstraint("tenant_id", "barcode")`) and expose a
  `GET /api/v1/inventory/handling-units/by-barcode/{ean}` lookup.

### 2.5 Spec sheets / POM tolerances scoped to one parameter row each

**What:** today the POM-01..06 tolerances live on `qc_parameter.lower_limit`
/ `upper_limit` per parameter. That works for *one* size. For a
multi-size order, the spec sheet has a size-graded POM table (S
length 69 cm, M 71 cm, L 73 cm, XL 75 cm).

**Why it matters:** the QC plan currently can't carry a size-graded
table. The seed sidesteps this by pinning the POM plan to a single
size-M variant and using *nominal* size-M values.

**Fix (medium):** the existing `master.spec_sheet` + `spec_version` rows
already store versioned spec content as JSON. The QC plan should be
able to look up grade values per `style_sku.axis_values["SIZE"]`
instead of carrying flat numeric limits. A new
`qc_parameter.grade_table: JSON` (or a separate `qc_parameter_grade`
child table) closes this.

### 2.6 Cost of goods + variance not yet wired into this flow

**What:** the costing module (`costing.cost_version` /
`std_cost_component` / `actual_cost_component` / `cost_variance`) exists
but the seed doesn't populate it. The spec implicitly assumes you can
quote the customer a unit cost and track variance during production.

**Why it matters:** without a standard-cost record per garment + an
actual-cost roll-up from production declarations, the gross-margin
view in `/analytics` won't have data for this order.

**Fix (medium):** extend `seed_us_polo` to populate a
`costing.cost_version` for POLO-ORG-789 + std-cost components per BoM
line. Already enough hooks in the existing service layer; this is
purely a seed enhancement.

### 2.7 4-Point fabric grading vocabulary not seeded by default

**What:** V2D models `quality.fabric_defect_catalog` with entries like
SLUB / BROKEN_END / HOLE / KNOT / etc. The schema exists; tenant
bootstrap doesn't seed it.

**Why it matters:** for a new tenant onboarding from this spec,
inspecting a fabric roll fails until the catalog has rows. Today the
operator must POST each catalog entry manually.

**Fix (small):** add `seed_fabric_defect_catalog()` to `scripts.bootstrap`
that creates the standard 4-Point Annex A catalog (SLUB,
BROKEN_END, BROKEN_PICK, OIL_STAIN, KNOT, HOLE, MISSING_PICK,
SHADE_BAR, BIRDSEYE, SLOUGH_OFF) at tenant creation time.

### 2.8 Continuous QC checkpoints not natively chained

**What:** spec §4.C describes four continuous checkpoints (Yarn → Fabric
→ In-Line → End-of-Line). V2D has all four `QcPlan.inspection_kind`
values (INCOMING / IN_PROCESS / FINAL / PERIODIC) but there's no
**checkpoint manifest** wiring the four plans into a single ordered
flow for the garment.

**Why it matters:** today a garment's QC story is "whichever plans
happen to bind to its variant or its routing-op's process_family." A
production manager wants to see "for this style, here are the four QC
gates in order, with pass-rates per gate."

**Fix (medium):** introduce a `quality.qc_checkpoint_chain` row that
points at `style_id` (or `product_id`) and orders 1..N `qc_plan`s as
a single workflow. Analytics roll-ups join on this.

---

## 3. Recommendation

Land the seed as-is so the DEMO tenant has a story to walk through.
Treat §2.1 (process-family enum), §2.2 (severity enum), §2.3 (DHU
materialisation), and §2.4 (EAN-13 barcoding) as a small follow-up
sprint — each is one-to-two model changes with no behaviour rewrite.
§2.5–§2.8 are larger structural changes; they're worth doing once
there's a real production deployment that needs them (a US Polo-class
customer would, but the DEMO tenant doesn't need them to look credible).
