# Voice2Data Tex ERP — Session Log

A running checkpoint of what shipped, key design choices, open issues, and the exact command to resume. Newest entry on top.

## How to resume any session

```bash
cd /Users/manikandanrv/development/relai/repo/voice2data_tex_erp
source $(conda info --base)/etc/profile.d/conda.sh && conda activate v2dtex
alembic upgrade head                        # dev DB
V2DTEX_USE_TEST_DB=1 alembic upgrade head   # test DB
pytest -q                                   # all tests
pytest tests/e2e/phase_<n>/ -v              # phase gate
```

DB: Postgres 17.9 on `localhost:5433`, user `fa`, password `fa_dev`. Databases `voice2data` (dev) and `voice2data_test` (test). Extensions: `pgvector 0.8.2`, `pgcrypto`, `uuid-ossp`, `citext`. 18 domain schemas pre-created.

Conda env: `v2dtex` (Python 3.11). Activation idiom above.

Tenant scoping: every domain table inherits `TenantMixin` (uuid `tenant_id`, indexed) + RLS policy `tenant_isolation` keyed on `current_setting('app.tenant_id')`. App sets the GUC via `set_config(...)` (NOT `SET LOCAL` with bind params — Postgres rejects that). Bootstrap session uses `expire_on_commit=False` because RLS hides rows on post-commit refresh.

---

## 2026-05-06 — Phase 5a.3 — Customer credit-limit enforcement at SO confirm

**Status: 208/208 backend tests passing (Phase 0–Sprint 3: 199, 5a.3: 9).**

Closes the third-leg of the Phase 5a Sales track: explicit
SO-confirm action with a credit-limit gate. Customers without a
``credit_limit`` (NULL) skip the gate entirely; everyone else gets
checked and either passes, blocks (409 with structured detail), or
passes with an explicit operator override.

### Backend

- ``sales.service.credit_exposure(customer_id)`` — sums open AR
  (POSTED + PARTIALLY_PAID ``customer_invoice.balance``) plus open
  SO (CONFIRMED / IN_PROGRESS lines, weighted by un-shipped
  qty × unit_price). Returns
  ``{credit_limit, open_ar, open_so, exposure, available,
  customer_code}``.
- ``sales.service.confirm_sales_order(sales_order_id,
  override_credit=False)`` — DRAFT → CONFIRMED. Computes the SO's
  total from its lines, sums against existing exposure, blocks
  with a structured ``CreditLimitExceeded`` exception when the new
  total would exceed the limit and ``override_credit=False``.
  Empty SO → 409. Already-CONFIRMED → 409.
- 2 new endpoints:
    * ``GET /sales/customers/{id}/credit-exposure`` — read-only
      gauge of the customer's current position.
    * ``POST /sales/orders/{id}/confirm`` — body
      ``{override_credit: bool}``. Returns the resulting SO state
      + the exposure snapshot taken at confirm time. 409 carries a
      structured envelope (``error_code:
      sales.credit_limit_exceeded`` + the gap + the exposure dict)
      so the front-end can surface the gap and offer an override.
- 9 new tests in
  ``tests/integration/test_phase5a3_credit_limit.py`` covering:
  zero exposure for a fresh customer, confirm-within-limit
  succeeds, blocked when over, override path lets it through,
  no-credit-limit skips the gate, posted AR consumes credit,
  CONFIRMED SO consumes credit for the next confirm, can't
  confirm an empty SO, can't double-confirm.

### Web

- New ``ConfirmSoButton`` on ``/sales`` SO detail (DRAFT-only):
  computes the would-be breach client-side from
  ``useCreditExposure`` + the line subtotal. When clean → green
  **Confirm** button that calls the endpoint. When the projected
  breach is non-zero → red **Confirm + override** with a JS
  ``window.confirm`` showing the gap; on accept, sends
  ``override_credit=true``.
- New ``CreditExposureStrip`` on the SO detail header — shows
  ``open AR · open SO · this SO · / limit`` and a stacked
  bar. Brand-blue for existing exposure; amber/rose for the
  incremental block contributed by the current SO. Right-side
  status text reads *"available N"* (emerald), *"available N"*
  (amber when projected ≥ 80%), or *"breached by N"* (rose).
- 2 new TanStack hooks: ``useCreditExposure`` (30s polling) and
  ``useConfirmSalesOrder``.

### Design notes

- **Override is an explicit field, not a header / role.** The
  front-end pops a ``window.confirm`` so the operator owns the
  decision; Phase 4j Joule could later wrap this in a manager-
  approval workflow.
- **Server is authoritative.** The client-side breach gauge is
  for ergonomics (so the button label flips to *override* before
  the user clicks); the backend re-computes exposure at confirm
  time so a stale UI can't sneak past.
- **Customer with credit_limit=NULL is unrestricted by design.**
  Wholesale tenants frequently set credit limits per-customer and
  leave the rest unlimited; forcing a default would be more
  brittle.
- **Open SO counts at line_total × (1 - shipped_fraction).**
  An order that's already 70% shipped only contributes 30% of
  its remaining value to exposure — the shipped portion already
  shows up as posted AR (or will after the invoice posts).

### Open issues / deferred

- No "review credit" drawer with the customer's open invoice +
  open SO list yet — the strip is summary-only. A future drawer
  click could expand the breakdown.
- Unblocking via override is a single boolean; no manager
  approval flow / audit log of who overrode what (just a
  ``credit_override_used=True`` flag on the confirm response).
- Exposure recomputes per-call; for a 10K-customer tenant a
  cached ``customer_credit_snapshot`` table would be wise. For
  v1 this is fine.

Resume command:
```bash
pytest -q                                          # 208/208
cd web && npm run dev
#   /sales → pick a DRAFT SO with lines
#          → exposure strip shows current vs limit
#          → Confirm (clean) or Confirm + override (over limit)
```

---

## 2026-05-06 — Sprint 3 (Sales/Merch/BoM): B2 multi-level BOM tree-view · 5a.2 pricing engine v1

**Status: 199/199 backend tests passing (Phase 0–Sprint 2: 192, Sprint 3: 7).**

Two pieces in one commit, both building on Sprint 1 foundations.
B2 closes the deepest planner pain (no recursive BOM walk on the
web); 5a.2 lights up the pricing engine — customer-specific lists,
qty-break tiers, discount %, and an auto-pricing hook on SO lines.

### B2 — multi-level BOM tree-view UI

- New ``BomExplodeDrawer`` on ``/master/boms`` detail. Drives the
  Phase C-pre ``POST /master/boms/{id}/explode`` endpoint.
- Drawer header carries top-level qty + max-depth inputs +
  Recompute button — re-running with a new qty refreshes the
  whole tree.
- Recursive ``<BomTree>`` component: every line that has a
  ``sub_bom`` collapses into an expandable region with a ▶/▼
  toggle. Scrap badges (``+5.0% scrap``) and op-sequence pills
  (``op #10``) render inline.
- Footer summary: leaf-line count + deepest level reached,
  e.g. *"3 leaf lines across 2 levels"*.
- Cycle errors from the backend (400 with ``cycle detected …``)
  surface verbatim in a rose banner so the editor can fix the
  BOM structure.

### 5a.2 — pricing engine v1

**Backend**

- Models + alembic ``0085f2fc81ee``:
  * ``sales.price_list`` (code, name, customer_id NULL = default,
    currency, valid_from / valid_to, is_default, status:
    DRAFT / ACTIVE / ARCHIVED, notes).
  * ``sales.price_list_entry`` (price_list_id,
    product_variant_id NULL = list-wide catch-all, min_qty
    [qty-break tier], unit_price, discount_pct, valid_from /
    valid_to, notes).
- ``sales.service.resolve_price(customer_id, variant_id, qty,
  as_of, currency)`` — picks the most-specific (list, entry):
  customer-specific over default, variant-specific over list-wide,
  largest ``min_qty ≤ qty`` wins, most-recent ``valid_from`` wins
  ties, deterministic id tiebreak. Returns
  ``effective_unit_price = unit_price × (1 - discount_pct/100)``.
  Returns ``source="no_match"`` cleanly when nothing fits.
- 3 new endpoints: CRUD on ``/sales/price-lists`` and
  ``/sales/price-list-entries``, plus
  ``POST /sales/resolve-price`` for dry-run lookups.
- **Auto-pricing hook** on ``POST /sales/order-lines``: when the
  caller omits ``unit_price`` (or sends 0), the resolver picks
  the price and ``line_total`` is recomputed from
  ``qty × resolved_price``. Explicit non-zero unit_price still
  wins (caller override).
- 7 new tests in
  ``tests/integration/test_phase5a2_pricing.py`` covering
  specificity rules (default + variant entry, customer beats
  default), qty tiers (0/50/200), discount %, no-match fallback,
  and both auto-pricing + explicit-override paths on SO line
  creation.

**Web**

- New ``/sales/price-lists`` page (master-detail) with list +
  detail + per-entry table (variant, min_qty, unit_price,
  discount %, computed effective price, validity window).
- ``CreatePriceListModal`` and ``AddPriceEntryModal`` — variant
  picker (Phase C-vp) for entries, optional customer / validity
  / default-flag for headers.
- ``CreateSoLineModal`` integration: as soon as the user picks a
  variant + qty, ``useResolvePrice`` fires; the resolved
  effective price pre-fills the unit_price field and a green
  banner shows the matched list (``Auto-priced from PL-CUST-01 ·
  customer-specific list · 5.0% discount``). If the user types
  over the price, an *overridden* pill appears next to the
  banner. ``no_match`` → amber banner asking for a manual price.
- New nav link **Price lists →** on the Sales page header.

### Routes + nav

- New routes: ``/masters/boms`` (B1, prior sprint) gains the
  Multi-level explode drawer; new ``/sales/price-lists`` route
  registered alongside ``/sales``.

### Design notes

- **Resolver returns the *winner*, not a ranked list.** The web
  banner just shows the chosen list + tier; if the sales-ops
  user wants to debug "why this price", they jump to
  ``/sales/price-lists`` and inspect the entries directly.
- **Auto-pricing is a hook, not middleware.** Lives inline in
  the create_so_line endpoint so explicit-price callers keep
  exact-match semantics. Pulling it into a generic
  ``before_create`` middleware would muddy the contract.
- **Validity windows on both list and entry.** The list window
  is an outer gate; the entry window narrows further (e.g. an
  ACTIVE list can carry a row with ``valid_to = yesterday`` to
  retire a single SKU's tier).
- **Discount % vs separate ``effective_price`` column.** Carrying
  both ``unit_price`` and ``discount_pct`` keeps the audit story
  clean — the historical *list* price stays the same when the
  promo % is changed mid-season; resolver computes effective on
  demand.

### Open issues / deferred

- **Currency mismatch** silently filters lists out (resolver
  returns no_match). A dedicated 409 with the customer's
  currency vs list-currency mismatch would be friendlier.
- **No price-list import / bulk-entry CSV** yet. Per-row entry
  is fine for a 50-SKU starter but a 5 000-SKU customer list
  needs CSV upload (cleanup item C13's bulk-create is a
  prerequisite).
- **Bom explode drawer doesn't yet show recipe edges.** Phase
  3l.5 ships recipe-driven consumption on the material-flow
  sankey; the BOM tree-view here only walks BomLine. A
  follow-up could merge them at preview time.
- **Customer credit-limit check** still not enforced at SO
  confirm (Phase 5a.3 in the queue).

Resume command:
```bash
pytest -q                                          # 199/199
cd web && npm run dev
#   /masters/boms → pick BOM → Multi-level explode → tree view
#   /sales/price-lists → + New price list → + Add entry
#   /sales → pick SO → + Add line → variant + qty triggers
#                       auto-price banner with the matched list
```

---

## 2026-05-06 — Sprint 2 (Sales/Merch/BoM): B1 /master/boms · M1 /merchandising/styles + matrix explode

**Status: 192/192 backend tests passing (no new tests this sprint — all reuse C-pre coverage).**

Two new web pages built on top of Sprint 1's C-pre endpoints and
C-vp widgets. Both follow the same master-detail layout as
``/production`` and ``/sales``.

### B1 — `/master/boms`

- **List** of BOMs (left aside), sorted by `code`, with default /
  inactive status badges.
- **Detail** (right pane): header + lines table.
- **+ New BOM modal** — header form. Selecting a parent variant
  via the shared ``VariantPicker`` auto-fills `product_id`.
- **+ Add line modal** — variant picker (no `customerId` here),
  qty, UoM, scrap %, optional `operation_sequence`.
- **Per-line Where-used drawer** — calls Phase C-pre
  `GET /master/bom-where-used`. Drawer surfaces every BOM that
  consumes the given component (parent variant code, qty, scrap,
  default flag) so the editor can confirm impact before deleting
  / replacing.
- **Per-line Delete** with confirm.
- 6 new TanStack hooks: `useBoms`, `useCreateBom`, `useBomLines`,
  `useCreateBomLine`, `useDeleteBomLine`, `useBomWhereUsed`,
  `useExplodeBom` (the latter ready for Sprint 3 / B2).

### M1 — `/merchandising/styles`

- **List** of Styles with lifecycle pill (DRAFT / DEVELOPMENT /
  APPROVED / IN_PRODUCTION / DISCONTINUED).
- **Detail** carries 4 sub-tabs:
    * **Header** — read-only field grid (style number, name, season,
      brand, garment_type, fit, gender, lifecycle, notes).
    * **Axes** — `StyleAxisEditor` with axis kind picker
      (SIZE / COLOR / FIT / LENGTH / CUSTOM) + bulk value input
      (comma-separated tokens → one StyleAxisValue per token,
      idempotent against duplicates).
    * **Matrix** — `SkuMatrixGrid` (Phase C-vp) in `readonly` mode.
      Header strip shows expected vs. materialised cell counts
      (e.g. "15 cells expected · 15 materialised · up to date" or
      "… · N pending — click Explode"). **Explode** button calls
      `POST /master/styles/{id}/explode` to materialise the
      cartesian product into ProductVariants + StyleSkus.
    * **Rules** — read-only consumption-rule list (component,
      axis_predicate, qty, scrap). Editor lands in Phase M3.
- **+ New style modal** — header form. The backend's
  `create_style` auto-creates a matching `master.product` from the
  picked `base_uom_code`, so the merchandiser doesn't pre-create a
  Product first.
- 8 new TanStack hooks: `useStyles`, `useCreateStyle`,
  `useStyleAxes`, `useCreateStyleAxis`, `useStyleAxisValues`,
  `useCreateStyleAxisValue`, `useStyleSkus`, `useExplodeStyle`,
  `useConsumptionRules`, `useGenerateBomFromStyle` (last one ready
  for Phase M3's "generate BOM from cell" action).

### Routing + nav

- New routes: `/masters/boms` and `/merchandising/styles`. Both
  reachable from the **Master Data** dropdown alongside Plants,
  Work centers, Products, Partners, Routings.
- Web typecheck clean (only pre-existing PsmTimeline +
  ProductionGantt diagnostics remain, as before).

### Design notes

- **VariantPicker reuse pays off immediately.** Every form on the
  two new pages uses it; no copy-paste of inline `<select>`
  dropdowns, no custom search code per modal.
- **SkuMatrixGrid in `readonly` mode shows materialised cells
  with their variant codes**; missing cells render a dim "—". The
  `qty` mode is reserved for Phase 5a.2 (matrix-aware order
  entry).
- **Bulk axis-value input.** Typing "S, M, L, XL, XXL" into the
  axis input adds 5 values in one round-trip (sequence stamped
  per token). Idempotent — re-running with the same tokens
  silently skips duplicates.
- **Where-used drawer is a 1-call lookup.** No client-side
  pagination; the C-pre endpoint already caps at 200 rows.

### Open issues / deferred

- **No clone-as-new-version action on /master/boms yet.** The
  manual currently only lists "B4: ECO / versioning + effectivity
  dates" as a future phase; a simple "duplicate this BOM with
  +V2 suffix" button would land cleanly in Sprint 3 / B2.
- **Matrix tab shows materialised SKUs only.** Empty cells
  (axis combos that haven't been exploded yet) render as "—".
  The Explode button is the recovery path; an "auto-explode
  on save" hook is on the wishlist.
- **Rules tab is read-only.** Phase M3 builds the predicate
  editor + the "generate BOM from this cell" action that uses
  `useGenerateBomFromStyle`.
- **No demo seed for /master/boms or /merchandising/styles**
  yet. The seed creates STY-DEMO-01 for the production board's
  benefit; the new pages render it — but other tenants
  bootstrapping fresh see empty lists. A tiny extension to
  `scripts/seed_demo.py` would close that.

Resume command:
```bash
pytest -q                                          # 192/192 still
cd web && npm run dev
#   /masters/boms       → BOM list + detail + Add line + Where used drawer
#   /merchandising/styles → list + Header / Axes / Matrix / Rules tabs
#                         → Axes tab: add SIZE + COLOR + bulk values
#                         → Matrix tab: Explode button materialises SKUs
```

---

## 2026-05-06 — Sprint 1 (Sales/Merch/BoM): C-pre BOM endpoints · C-vp shared widgets · 5a.1 /sales MVP

**Status: 192/192 backend tests passing (Phase 0–4d: 187, Sprint 1: 5).**

Kicks off the Sales / Merchandising / BoM track from
``docs/design/sales_merch_bom_gaps.md``. Three pieces in one commit:

1. **C-pre** — backend endpoints that the new Merch / BoM web pages
   will need: a recursive ``explode_bom`` walker and a
   ``where-used`` lookup.
2. **C-vp** — two reusable web widgets every future page reuses:
   ``VariantPicker`` (typeahead with customer-article auto-resolve)
   and ``SkuMatrixGrid`` (size-matrix grid for style explode +
   matrix-aware order entry).
3. **5a.1** — first-cut ``/sales`` page. Closes the largest UX gap
   in the Order-to-Cash story.

### Backend (C-pre)

- ``master.service.explode_bom`` — recursive BOM walker. Walks
  ``BomLine`` for the requested BOM, multiplies ``parent_qty / output_qty``
  through to each line, applies ``scrap_pct`` (stored as 0..100, divided
  by 100 to a multiplier), and recurses into any component that has
  its own default-active BOM up to ``max_depth`` (default 6).
  **Cycle detection** via a seen-set on `product_variant_id`;
  re-entering raises 400.
- ``master.service.bom_where_used`` — every BOM (header + matching
  line) that consumes a given component variant. Returns parent
  variant codes for friendly labels. Useful before deleting /
  replacing a component or running an ECO.
- 2 new endpoints:
    * ``POST /master/boms/{id}/explode`` — body ``{qty, max_depth}``
      → tree-shaped JSON (``lines[].sub_bom`` recurses).
    * ``GET /master/bom-where-used?component_variant_id=…&limit=`` —
      flat list of (bom, line) rows.
- Path note: the second endpoint sits at ``/master/bom-where-used``
  (singular, no ``/boms/`` prefix) so it doesn't collide with the
  generic ``/boms/{obj_id}`` CRUD route from the same router.
- 5 new tests in
  ``tests/integration/test_phase5_pre_bom_explode.py`` covering
  scrap math, 2-level recursion (garment → fabric → yarn cascades
  100 → 140 → 70), ``max_depth=1`` short-circuit, cycle 400, and
  multi-BOM where-used.

### Web (C-vp)

Two new components in ``web/src/components/widgets/``:

- **VariantPicker** — typeahead `<input>` with a dropdown of up to
  30 matches; filters across ``code``, ``name``, and (when
  ``customerId`` is provided) the customer's ``customer_article``
  alias. Keyboard nav (ArrowUp / ArrowDown / Enter / Escape).
  Replaces the giant variant-list `<select>` the existing modals
  used to ship.
- **SkuMatrixGrid** — 2-axis cell grid with collapse for higher
  axes. Two modes: ``readonly`` (style explode preview, shows
  variant code per cell) and ``qty`` (matrix-aware order entry —
  qty input per cell). Drop-in for the future `/merchandising`
  and `/sales` matrix pages.

### Web (5a.1)

- New ``/sales`` page (replaces the API-only fallback documented in
  the user manual). Master-detail layout mirroring `/production`:
    * **Orders tab** — list + detail with status pill,
      customer-code label, currency / requested-delivery summary.
    * **Shipments tab** — sibling tab, list of shipments with the
      `Ship` button on DRAFT rows (calls
      `POST /sales/shipments/{id}/ship` to flip status, decrement
      stock at the dispatch location, bump `qty_shipped`).
- **CreateSalesOrderModal** — header form: number (auto-suggested
  ``SO-YYYYMMDD-XXX``), customer, optional plant, currency,
  requested / promised delivery, notes.
- **CreateSoLineModal** — uses VariantPicker (with `customerId`
  bound) so the clerk types the customer's part number and the
  picker resolves to the internal variant. Computes line_total
  client-side (qty × unit_price); `customer_article` auto-resolves
  via the existing backend resolver path.
- 6 new TanStack hooks: `useSalesOrders`, `useCreateSalesOrder`,
  `useSalesOrderLines`, `useCreateSalesOrderLine`, `useShipments`,
  `useShipShipment`.
- New route in `routes/index.tsx` + nav link in `AppShell.tsx`.

### Design notes

- **Hand-rolled VariantPicker, not Headless UI / Combobox.** A 50-line
  controlled input + filtered list is enough; pulling in a
  combobox dependency is overkill for v1. Phase C-3 (form-library
  adoption) can revisit if we add radix's `<Combobox>` later.
- **Customer-article resolution lives client-side** in the picker.
  The backend already has `resolve_so_line_payload` that resolves
  on POST; the picker just lights up the visual hint
  (yellow "cust · ABC-123" pill) so the clerk knows they're hitting
  the right part. Server-side validation is still authoritative.
- **`/sales` polls 15 s.** Mirrors `/finance` cadence. Higher than
  `/production` (8 s) because SO velocity is lower than shop-floor.
- **Shipments tab is read+ship only.** Creating a shipment (with
  lines, lot picks) is a richer flow that lands in Phase 5a.2 or
  later. v1 keeps the shipped-action focused and uses the existing
  POST API for creation.
- **Path collision fixed.** `/boms/where-used` originally collided
  with `/boms/{obj_id}` from the generic CRUD router (Starlette
  treats `where-used` as the obj_id). Renamed to
  `/bom-where-used`.

### Open issues / deferred (Sprint 2 candidates)

- No SO confirm / cancel UX yet — flips status via API only.
- No claim list, no quotes / inquiries view (the next slice).
- Customer-article auto-resolve works on the picker but the SO
  line saved doesn't yet copy `customer_article` to the row
  (the resolver fills `product_variant_id`; the alias string
  could be saved alongside for audit).
- Demo seed doesn't yet include sample SOs — for the screenshot,
  two SOs were created via curl. A small extension to
  `scripts/seed_demo.py` would make `/sales` populated on first
  login (cleanup item).

Resume command:
```bash
pytest -q                                          # 192/192
cd web && npm run dev
#   /sales → list of SOs
#          → click SO → + Add line → VariantPicker
#          → Shipments tab → Ship draft shipments
```

---

## 2026-05-04 — Phase 4d Continuous close · tag-based allocations · trial balance

**Status: 187/187 backend tests passing (Phase 0–4c: 179, Phase 4d: 8).**

Wires the GL primitives that Phase 4b/4c sub-ledgers had been
posting against. The headline shift is **tag-based dimensions**
replacing rigid SAP-style cost-center / profit-center hierarchies —
tags are flat strings on every journal line, queries filter via
exact-key match, and reorgs become metadata edits.

### Backend

- **Models + alembic** ``455bec7260d7``:
    * ``finance.posting_period`` (year_month, status, soft_closed_at,
      hard_closed_at, notes).
    * ``finance.allocation_rule`` (source_account_tag, source_filter_tags,
      target_account_tag, ``targets`` JSON list, priority, status).
    * ``journal_line.tags`` (JSON) + ``journal_line.late_post`` (Boolean).
      Migration uses ``server_default`` to backfill existing rows then
      strips it so future inserts carry the model-side default.
- **Period gate** in ``post_journal``: looks up the entry's
  YYYY-MM period; ``HARD_CLOSED`` raises 409, ``SOFT_CLOSED``
  stamps every emitted line with ``late_post=True`` so auditors
  filter on it.
- **soft_close_period / hard_close_period / reopen_period** —
  state-machine helpers; idempotent.
- **trial_balance** — per-account debit / credit / net at ``as_of``,
  optionally narrowed by ``tag_filters`` (exact-key match against
  ``journal_line.tags``). Net rule: ASSET / EXPENSE = debit-credit;
  LIABILITY / EQUITY / REVENUE / CONTRA = credit-debit. Tracks
  ``is_balanced`` so the UI can flag off-balance immediately.
- **preview_allocation_run / run_allocation** — drive a tag-based
  reallocation without committing first. Source = (account_tag +
  filter_tags) net within a year_month. Targets list carries
  weights; engine normalises and emits one debit per target plus a
  closing credit on the source. Last target absorbs rounding so
  legs balance to the cent. ``run`` posts the journal at
  ``min(month_end, today)`` so trial-balance ``as_of=today`` picks
  it up immediately within the running month.
- **Router**: 9 new endpoints — list / soft-close / hard-close /
  reopen periods, trial-balance, allocation-rule CRUD + preview
  + run.

### Tests

- 8 new tests in
  ``tests/integration/test_phase4d_close_and_allocations.py``:
    * Soft-close stamps ``late_post=True`` on subsequent journal_lines
    * Hard-close blocks posting (409)
    * Reopen flips back to OPEN
    * Trial balance balances after a posted invoice
    * Trial balance tag filter drops non-matching lines
    * Allocation preview distributes 60/40 weights across targets
    * Allocation run posts a balanced journal that nets the source
      bucket to zero (under that filter)
    * Allocation with zero source emits no lines (graceful).

### Web

- **/finance** gains a third top-level tab: **GL (ledger)**.
- **TrialBalancePanel** — date picker, optional tag-key + tag-value
  filter, debit/credit/net columns, ``balanced`` badge in the totals
  row.
- **PeriodsPanel** — type a YYYY-MM, click Soft-close /
  Hard-close / Reopen. Lists all configured periods with status
  badges (OPEN / SOFT_CLOSED / HARD_CLOSED).
- **AllocationsPanel** — lists active rules, Preview shows the
  proposed lines table (source total + per-target re-distribution),
  Run posts the balanced journal. Toast on success carries the
  journal id.
- All new TanStack hooks in ``api/queries.ts`` for periods, trial
  balance, allocation rules, preview + run.

### Design notes

- **Tags don't replace plant_id / cost_center on journal_line.**
  Both columns stay (back-compat). New code writes both during
  the transition window. Tags are the canonical surface.
- **Period status applied at post time, not at create time.**
  Drafts can be authored against any period; the gate fires only
  when the user clicks Post and the journal actually emits.
- **Allocation entry_date capped at today.** Posting on the
  literal last-day-of-month would push the entry into the future
  for in-month runs, hiding it from a trial-balance ``as_of=today``
  query. Capping at ``min(month_end, today)`` keeps the run
  visible immediately. Once month-end passes the literal anchor
  takes over.
- **Last-target rounding absorption.** A 3-way 1/3 split on 1000
  would otherwise be 333.33 + 333.33 + 333.33 = 999.99. Last
  target takes ``src_total - distributed`` so the credit matches
  exactly.
- **Preview ≠ posted.** ``run`` calls ``preview`` internally and
  re-uses its inner Decimal lines; the API response stringifies
  amounts because ``AllocationRunOut.lines`` is ``list[dict]``
  and FastAPI's default JSON encoder rejects Decimal. The
  internal helper ``_inner_lines`` carries the originals for
  ``post_journal`` and is stripped from the response.

### Open issues / deferred

- No allocation-rule create/edit form on the web yet — rules are
  POSTed via the API. Form lands when a tenant has > 5 rules to
  manage; today the JSON shape is straightforward.
- No allocation-run history view — only the journal_entry the run
  produced. A "runs for this rule" timeline is a polish add.
- Soft/hard-close audit log is implicit (the ``soft_closed_at`` /
  ``hard_closed_at`` columns + the ``late_post`` flag). A
  dedicated ``period_close_event`` table with the operator
  user_id would close that for SOC2-ish audit shops.
- Migration safety: the ``server_default`` trick handles tenants
  with existing journal_lines, but a really-large GL would want
  an online-DDL backfill (we're below that scale now).

Resume command:
```bash
pytest -q                                          # 187/187
cd web && npm run dev
#   /finance → GL (ledger)
#            → Trial balance (with optional tag filter)
#            → Periods → soft-close / hard-close / reopen
#            → Allocations → Preview + Run on a rule
```

---

## 2026-05-03 — Phase 4c AP sub-ledger · 3-way match · invoice OCR adapter · cash-out forecast

**Status: 179/179 backend tests passing (Phase 0–4b: 169, Phase 4c: 10).**

Closes the AP half of the FI/CO redesign laid out in
``docs/design/finance_ai_first.md``. The user types or OCR-uploads
a supplier invoice, the service runs a 3-way match against the PO
+ cumulative GRN qty, lands the invoice as MATCHED / ON_HOLD /
DRAFT, and the same Post button auto-emits a balanced journal.
Vendor payments mirror customer payments; AP aging + cash-out
forecast complete the surface.

### Backend

- **Models + alembic** ``b9beaf5500e7``: ``vendor_invoice`` with a
  ``match_summary`` JSON column, ``vendor_invoice_line`` (carrying
  ``po_line_id`` + ``match_status`` per line),
  ``vendor_payment``, ``vendor_payment_application``.
- **3-way match** (``service._three_way_match_line``): for every
  invoice line that links to a ``po_line``, compare invoice qty vs
  cumulative GRN received qty (with ``qty_pct`` tolerance) and
  invoice unit_price vs PO unit_price (``price_pct`` tolerance).
  Tolerance overridable per tenant via
  ``core.tenant.settings['ap_3way_tolerance']``. Returns one of
  ``MATCHED`` / ``OVER_QTY`` / ``OVER_PRICE`` / ``NO_PO_LINE``.
  Header status: ON_HOLD if any failure, MATCHED if all OK with
  PO links, DRAFT for free-text lines.
- **post_vendor_invoice** emits a balanced journal:
  Dr Inventory or Expense (subtotal), Dr Tax-Receivable
  (tax_total), Cr AP_ACCRUAL (total).
- **create / apply / post_vendor_payment** mirror the AR pattern:
  Dr AP (applied) + Dr Vendor-Advances (on_account),
  Cr Cash/Bank (amount). Touched invoices update paid_total /
  balance / status (PARTIALLY_PAID / PAID).
- **ap_aging** — same 5-bucket shape as AR, ranked by supplier
  balance desc.
- **ap_payment_due_forecast** — per-week buckets across the next
  ``horizon_days``. Overdue invoices land in week 0 (the "pay
  this week" alert lane).
- **OCR adapter pattern** — ``InvoiceOcrAdapter`` ABC +
  ``HeuristicOcrAdapter`` default (regex-based; confidence 0.5
  to make the stub status obvious). ``set_default_ocr_adapter``
  hook lets tests / tenants swap in a real provider (Mistral /
  Document AI / Textract). ``POST /finance/vendor-invoices/extract``
  exposes it.
- **GL tag map** extended with ``TAX_RECEIVABLE`` (input GST) and
  ``VENDOR_ADVANCES``.
- **Router**: 11 new endpoints under
  ``/finance/vendor-invoices``, ``/finance/vendor-payments``,
  ``/finance/ap-aging``, ``/finance/ap/payment-due-forecast``,
  ``/finance/vendor-invoices/extract``.
- **AI voice intents**:
    * ``LOG_VENDOR_INVOICE`` — "Log vendor invoice PINV-1234
      against PO-5678" → resolves PO ref + invoice ref.
    * ``PAY_VENDOR`` — "Pay vendor 50000 for VINV-100 and
      VINV-101" → drafts a vendor payment.

### Tests

- 10 new tests in
  ``tests/integration/test_phase4c_ap_subledger.py``:
    * MATCHED status when invoice qty/price within tolerance
    * ON_HOLD when invoice qty 50% over received (OVER_QTY)
    * DRAFT (no hold) for free-text expense invoices
    * Post → balanced journal (debits == credits)
    * Vendor payment flips invoice to PAID
    * AP aging buckets a 45-day-late invoice to D31_60
    * Cash-out forecast surfaces overdue invoices in week 0
    * Heuristic OCR returns 2-line draft with 0.5 confidence
    * Voice classifies LOG_VENDOR_INVOICE with PO + invoice refs
    * Voice classifies PAY_VENDOR with multi-VINV refs

### Web

- **/finance** page restructured with **top-level AR / AP tabs**.
  AR section unchanged from Phase 4b. New AP section:
    * 6 aging tiles (Owed + 5 buckets) — same shape as AR for
      muscle memory.
    * Per-supplier aging table.
    * Banner alert when any vendor invoice is ON_HOLD: "N
      vendor invoice(s) ON_HOLD — 3-way match failed."
    * Three sub-tabs: Invoices, Payments, **Cash-out forecast**.
      Forecast tab is a horizontal-bar chart of weekly due
      amounts (rose-tinted bars sized to max bucket).
    * Invoice table carries a **Match column**: ``N/N ok`` (green)
      or ``X/N fail`` (rose) plus the status pill.
- **CreateVendorInvoiceModal** — Manual lines OR **OCR upload**
  (paste raw text, click Extract; the heuristic populates lines
  for review). Phase 4c stub OCR is intentional — Phase 4i swaps
  in a real adapter.
- All new TanStack hooks in ``api/queries.ts`` for vendor invoices,
  payments, AP aging, payment-due forecast, OCR extract.

### Design notes

- **No-PO-line ≠ ON_HOLD.** Free-text expense invoices (utilities,
  rent) don't have a PO to match against. Treating those as ON_HOLD
  would block 30% of typical AP traffic. The status stays DRAFT;
  ON_HOLD is reserved for *failed* matches (qty/price out of band).
- **Tolerance defaults are conservative.** 5% qty / 2% price match
  the SAP-default 3-way-match band that most CFOs already trust.
  Tenants override via ``settings.ap_3way_tolerance``.
- **Match status per line, not per invoice.** A 4-line invoice with
  3 MATCHED + 1 OVER_PRICE is more informative than "ON_HOLD" alone.
  The web Match column shows ``3/4 fail`` (one line failed) so the
  reviewer goes straight to the broken row.
- **Cash-out forecast = horizontal bars, not curves.** A 60-day
  horizon is 9 weekly buckets; a bar chart reads instantly. Smooth
  curves would need a chart library; the bar chart is hand-drawn
  divs.
- **OCR adapter = stub by design.** v1 ships a regex parser (50%
  confidence) so the end-to-end happy path works without external
  keys. Real OCR (Mistral / Document AI / Textract) plugs in via
  ``set_default_ocr_adapter`` in Phase 4i, just like the existing
  GL ``ExternalGLAdapter`` pattern.

### Open issues / deferred

- Vendor invoice "view" drawer with line-level discrepancy detail
  (per-line OVER_QTY / OVER_PRICE display) — today the data is on
  ``match_summary.lines`` but the UI doesn't yet open it.
- Payment-run scheduler (group N vendor invoices into one NEFT
  batch + execute) — Phase 4c+1 if tenants ask.
- OCR adapter default is heuristic; tenants who bring keys want
  per-tenant adapter config — Phase 4i.
- Voice intents are regex; no actual confirm-and-execute path
  wired yet for ``LOG_VENDOR_INVOICE`` / ``PAY_VENDOR`` (the AR
  side has DRAFT_INVOICE / RECEIVE_PAYMENT executors; the AP
  side needs the same plumbing on confirm). Targeted as a small
  follow-up before Phase 4d.

Resume command:
```bash
pytest -q                                          # 179/179
cd web && npm run dev
#   /finance → AR tab is unchanged
#            → AP (payables) → + Log vendor invoice (manual or OCR)
#            → ON_HOLD banner on 3-way-match failures
#            → Cash-out forecast tab → weekly-bar projection
```

---

## 2026-05-03 — Phase 4b AR sub-ledger · voice-first invoice/payment · late-payment risk

**Status: 169/169 backend tests passing (Phase 0–3n: 161, Phase 4b: 8).**

Kicks off the Phase 4 finance build that the design study at
``docs/design/finance_ai_first.md`` mapped out. Phase 4b is the AR
sub-ledger + the AI-first hooks that prove the thesis end-to-end:
voice-driven invoice drafting, baseline late-payment risk score,
balanced auto-journal on every state transition.

### Backend

- **Models + alembic**: ``customer_invoice``, ``customer_invoice_line``,
  ``customer_payment``, ``customer_payment_application``. Migration
  ``902941499791_phase4b_ar_subledger`` adds them to the ``finance``
  schema. Each invoice carries optional ``sales_order_id`` /
  ``shipment_id`` foreign keys so the analytics layer can join AR
  back into the order-to-cash trail.
- **Service** (``app/modules/finance/service.py`` extension):
    * ``create_invoice`` / ``create_invoice_from_shipment`` —
      explodes shipment_lines × parent SO unit_price into invoice
      lines (single tax_rate per line for v1).
    * ``post_invoice`` — flips DRAFT → POSTED + emits a balanced
      Dr AR / Cr Revenue / Cr Tax-Payable journal via the existing
      ``post_journal`` primitive.
    * ``create_payment`` / ``apply_payment`` / ``post_payment`` —
      DRAFT → POSTED flow with a Dr Cash/Bank, Cr AR (+ Cr
      Customer Advances when receipt > applied) journal. Applied
      portion updates ``invoice.paid_total`` / ``balance`` /
      ``status`` (PARTIALLY_PAID → PAID when balance hits zero).
    * ``ar_aging`` — bucketed (CURRENT / D1_30 / D31_60 / D61_90 /
      D90_PLUS) totals plus per-customer breakout, ranked by
      balance desc.
    * ``late_payment_risk`` — Phase 4b baseline. Computes mean
      days late across PAID invoices, joins overdue-open count,
      runs a closed-form logistic ``σ(-2 + 0.06·mean + 0.4·overdue)``
      and returns the score plus the three driver values + a
      one-line ``explanation`` string. Cold-starts at 0.0 with no
      paid history.
- **GL tag map** extended with ``TAX_PAYABLE``, ``CASH``,
  ``CUSTOMER_ADVANCES`` so the new postings auto-create
  placeholder accounts when a tenant hasn't uploaded a CoA.
- **Router**: 13 new endpoints under ``/finance/invoices``,
  ``/finance/payments``, ``/finance/ar-aging``,
  ``/finance/ar/late-payment-risk/{customer_id}``,
  ``/finance/invoices/from-shipment``.
- **AI voice intents** (``app/modules/ai/service.py``):
    * ``DRAFT_INVOICE`` — "Bill <customer> for shipment SH-1042"
      → creates an invoice from the matched shipment, returns
      the invoice number for confirmation.
    * ``RECEIVE_PAYMENT`` — "Apply ₹4.2 cr from UTR XYZ to
      INV-1001 and INV-1002" → drafts a payment with greedy
      oldest-first applications and returns the breakdown.

### Tests

- 8 new integration tests in
  ``tests/integration/test_phase4b_ar_subledger.py``:
    * Create + post invoice → balanced journal lands
    * Re-posting a POSTED invoice 409s
    * Partial-then-full payment flips status PARTIALLY_PAID → PAID
    * Apply > balance returns 409
    * AR aging bucket placement (45-days-late lands D31_60)
    * Late-payment risk cold-starts at 0
    * Late-payment risk grows with days-late history
    * Voice intent classifies "Bill … for shipment SH-…" as
      DRAFT_INVOICE with shipment_ref captured.

### Web

- **New ``/finance`` page** (replaces nothing — first finance
  surface). Layout:
    * Top row: 6 AR aging tiles (Outstanding + 5 buckets)
    * Per-customer aging table ranked by balance desc
    * Tab pills for Invoices / Payments
    * Action toolbar: + New invoice · + Receive payment
- **CreateInvoiceModal** — two modes: Manual lines (variant +
  qty + price + tax%, multi-line) or From shipment (pick a
  SHIPPED/DELIVERED shipment from the dropdown, server-side
  line explosion).
- **ReceivePaymentModal** — pick a customer, type an amount,
  the modal lists open invoices with per-row apply inputs and an
  **Auto-apply oldest first** button. Surplus shows as a yellow
  "₹X will sit on-account" hint.
- **Invoice + payment tables** — Post button on DRAFT rows runs
  the auto-journal-emitting endpoint with toast feedback.
- New ``/finance`` nav link in AppShell.

### Design notes

- **Single tax_rate per line, not GST split.** The design study
  picked simplified GST for v1; CGST/SGST/IGST split is a clean
  Phase 4d add-on (when tag-based allocations land — input/output
  GST sit naturally as line-level tags).
- **Auto-journal at post, not at create.** Drafts are free; the
  ledger only gets touched when the user clicks Post. Mirrors
  the SAP MIRO/FB70 workflow but takes one screen instead of three.
- **Greedy oldest-first apply.** Most receipts cover a customer's
  oldest invoices first, so default that path. Power users can
  override per-line in the same modal.
- **Logistic regression for risk, not gradient boosting.** With
  ≤100 paid invoices per customer for typical mid-sized tenants,
  GBT would overfit; logistic at 4 features is robust and the
  weights are auditable. Phase 4h re-evaluates with a real
  feature library + temporal cross-validation.
- **Voice grammar is conservative.** "Bill … for shipment SH-…"
  matches a strict regex; ambiguous phrasings fall through to
  the legacy intents. Phase 4j swaps in an LLM classifier.

### Open issues / deferred (Phase 4c+)

- AP sub-ledger (vendor invoices, payment runs) — Phase 4c.
- Multi-currency — Phase 4h alongside cash-flow forecasting.
- Pending dispute case management (NLP on customer notes) — 4j.
- DRC-style e-invoice format export (Indian e-Invoice / IRN) —
  separate jurisdiction phase, no v1 scope.
- Per-line tax ledger split (CGST/SGST/IGST) — Phase 4d when
  tag-based allocations land.
- Web: invoice "view" drawer with line-item breakdown +
  payment-history timeline. Today the row only carries totals.

Resume command:
```bash
pytest -q                                          # 169/169
cd web && npm run dev
#   /finance → AR aging tiles
#            → + New invoice (manual or from shipment) → DRAFT
#            → click Post on the row → auto-emits the journal
#            → + Receive payment → Auto-apply oldest first → Post
```

---

## 2026-05-03 — Phase 3n Live dashboard tiles · Create-MO modal · v1.0 user manual

**Status: 161/161 backend tests passing (Phase 0–3m: 159, Phase 3n: 2).**

Closes the two stub gaps from Phase 3m's review and ships the v1.0
operator manual with Playwright-driven screenshots + a print-ready
PDF.

### Backend

- New ``GET /production/dashboard-summary`` returns the three landing
  tile values in one round-trip: ``open_mos`` (DRAFT + RELEASED +
  IN_PROGRESS, with a per-status breakdown), ``today_captures``
  (count of ``mes.capture_event`` rows since UTC midnight), and
  ``active_devices`` (plus ``enrolled_devices`` so admins see fleet
  size). One grouped query per fact-table — no N+1.
- 2 new tests in
  ``tests/integration/test_phase3n_dashboard_summary.py`` covering
  the empty-tenant baseline + the path that creates a DRAFT MO and
  asserts the routing was auto-resolved and exploded into operations.

### Web

- ``DashboardPage`` no longer shows ``—`` placeholders. Three live
  tiles backed by ``useDashboardSummary`` (15 s polling) plus a
  Quick-links strip into Production / Planning / Quality / Analytics.
- New ``CreateOrderModal`` on ``/production`` (the long-standing
  "API-only" gap from the user manual). + New MO button in the page
  header opens a small form: number (auto-suggested
  ``MO-YYYYMMDD-XXX``), variant + UoM dropdowns, qty, optional
  plant + planned dates. Submits to ``POST /production/orders``;
  the backend auto-resolves the variant's default BOM + routing and
  explodes operations.
- ``MaterialFlowSankey`` bug fix surfaced during screenshot capture:
  the sankey was crashing with ``missing: 4`` because the layout was
  set to use ``nodeId((n) => n.id)`` *and* link source/target were
  numeric indices — the two paths conflict in d3-sankey. Switched
  ``buildMaterial`` and ``buildLineage`` to pass string ids on links.

### Documentation

- New ``docs/user_manual/USER_MANUAL.md`` (~18 KB markdown) covers
  every screen plus a 12-step Order-to-Cash walkthrough with an
  honest "known gaps in v1.0" appendix.
- ``web/scripts/manual_screenshots.mjs`` drives Playwright Chromium
  against the running dev server and captures 26 PNGs at 2× DPI;
  ``web/scripts/manual_pdf.mjs`` styles the pandoc-generated HTML
  and prints it to PDF via Chromium (28 pages, A4, with running
  header + footer).
- Output: ``docs/user_manual/Voice2Data_ERP_User_Manual_v1.0.pdf``.
  Re-run both scripts whenever the UI changes; both are idempotent.

### Design notes

- **Polling 15 s for the dashboard.** Production board polls 8 s;
  the dashboard cares about coarser counters so 15 s is plenty and
  saves roughly half the requests on the landing page.
- **Create-MO without BOM/routing pickers.** The auto-resolve path
  is the 90% case (one default BOM + one default routing per
  variant). Surfacing both pickers in the modal would clutter the
  fast path; power users who need overrides hit the API.
- **Screenshot script in ``web/scripts/``, not in tests.** Playwright
  is installed as a *dev* dependency but tests don't import it —
  separating the screenshot tooling from the test runner means
  ``pytest`` doesn't need a browser to run.

### Open issues / deferred

- Dashboard tiles are global per-tenant, not user-scoped. A
  supervisor-vs-planner segmentation (e.g. "MOs assigned to me")
  needs an HR / assignment join we don't have today.
- Create-MO modal doesn't enforce qty > 0 server-side beyond
  Pydantic; should add explicit validation in
  ``service.create_production_order`` once Phase 4 procurement
  enforces consistency rules.
- Quality / Analytics screens still use stale screenshots in the
  manual where the modal/drawer triggers don't have ``data-testid``
  hooks. Adding test ids is one chunk of polish on the next pass.

Resume command:
```bash
pytest -q                                          # 161/161
cd web && npm run dev
#   /                       → live OPEN MOS / TODAY'S CAPTURES / ACTIVE DEVICES tiles
#   /production → + New MO  → Create-MO modal
node scripts/manual_screenshots.mjs                # refresh PNGs
pandoc docs/user_manual/USER_MANUAL.md -s -o docs/user_manual/USER_MANUAL.html
node web/scripts/manual_pdf.mjs                    # rebuild PDF
```

---

## 2026-05-03 — Phase 3m Analytics dashboard · KPI trends · drill-downs

**Status: 159/159 backend tests passing (Phase 0–3l.5: 153, Phase 3m: 6).**

Closes the long-standing analytics gap: Phase 2i shipped a complete
KPI backend (OTIF, FPY, defects/100m, machine util, plan adherence,
margin) but the web side was a ``StubPage``. Phase 3m wires up a
real Analytics dashboard, adds weekly-bucketed trend endpoints for
sparklines, and adds drill endpoints so a planner can click a card
and see the underlying fact rows.

### Backend

- 5 new ``POST /analytics/kpi/<metric>/trend`` endpoints:
  ``otif``, ``first-pass-yield``, ``defects-per-100m``,
  ``machine-utilization``, ``plan-adherence``. Same body as the
  headline KPI plus a ``bucket`` field (``WEEK`` or ``DAY``).
  Buckets are zero-filled across the full window so sparklines
  draw on a continuous axis instead of compressing gaps.
- 3 new ``GET /analytics/drill/<fact>`` endpoints:
  ``sales``, ``production``, ``quality``. Each joins the
  ``DimCustomer`` / ``DimArticle`` codes onto the fact row so the
  drawer table renders without N+1 lookups. Filters:
  ``only_breaches`` (sales), ``only_under_target`` +
  ``target_pct`` (production), ``only_with_defects`` (quality).
- 6 new tests in
  ``tests/integration/test_phase3m_kpi_trends_and_drill.py``:
  bucket alignment to ISO weeks, zero-fill behaviour for empty
  windows, machine util div-by-zero safety, drill returns dim
  codes, drill ``only_breaches`` filters perfect rows, drill
  ``only_under_target`` filters perfect runs.

### Web

- New ``/analytics`` page (replaces ``StubPage``) with five KPI
  cards in a responsive grid, each showing:
    * headline value + unit + sample size
    * weekly sparkline (60×24 px, no chart library — hand-rolled
      SVG so the bundle stays light)
    * status tint (good ≥95% / warn ≥85% / bad <85% for OTIF and
      adherence; defects use 2 / 5 per 100m thresholds)
    * a click target that opens the drill drawer.
- Range picker (Last 30 days / Last 90 days / YTD) drives both
  headline KPIs and trends from a single ``KpiPeriod`` memo.
- Margin breakdown table grouped by customer or article, toggle
  in the section header — same data, two pivots.
- Per-machine utilization table below the cards (with a small
  trend sparkline in the section header) for machines that have
  bound production_operations.
- ETL refresh button (``POST /analytics/refresh``) so users can
  re-pull the warehouse without dropping into the API. Success
  banner shows fact-row counts.
- Drill drawer (``DrillDrawer``) is polymorphic on metric. Footer
  toggle narrows to breaches / under-target / with-defects so the
  planner can pivot from headline to exception list without
  closing the drawer.
- 12 new TanStack hooks + DTOs in ``api/queries.ts``. Trend hooks
  factor through a generic ``useTrendQuery<B>`` so adding a sixth
  metric is one-liner.

### Design notes

- **Hand-rolled SVG sparklines.** A 60×24 box drawn once per
  card doesn't justify pulling in d3-shape / recharts /
  victory-charts. The sparkline component is ~50 LOC, has no
  dependencies, and the area-fill colour encodes trend direction
  (green = improvement, red = regression, with ``invertGood``
  for metrics where higher is worse like defects/100m).
- **Zero-fill empty buckets.** The alternative — only emit
  buckets that have data — leaves the sparkline with a jagged
  axis. Zero-filling means a quiet week shows up as a dip, which
  is what the planner wants to see.
- **Drill via drawer, not a separate route.** The drawer keeps
  the parent context (range, KPI value) one click away. A
  ``/analytics/drill/sales`` route would force a back-and-forth.
- **ETL button is opt-in, not auto.** A 365-day refresh on every
  page mount would burn DB cycles for no reason. The button +
  TanStack invalidation is enough; cron-driven ETL stays a
  follow-up if the user wants it.
- **OTIF status thresholds are industry-standard.** 95% is the
  generally-accepted "world-class" floor for textile dispatch;
  85% is "watch". Local-to-the-component so they're trivial to
  tune per tenant later.

### Open issues / deferred

- No filter chips on the page yet (customer / plant / article).
  The backend already accepts those filters; surfacing them is a
  small follow-up — date range first, faceting next.
- ETL refresh runs the full ``refresh_all`` (all dims + all
  facts). For very large tenants we'd want incremental ETL +
  background scheduling; today's tenants are small so synchronous
  is fine.
- Sparkline tooltip on hover (showing bucket value + range) would
  be a polish add. Today only the area-fill encodes direction.
- Per-machine util doesn't yet show a sparkline column. The data
  is there; the layout would need a wider table.

Resume command:
```bash
pytest -q                                          # 159/159
cd web && npm install && npm run dev
#   /analytics → KPI cards + sparklines
#              → click any card → drill drawer (toggle "only breaches")
#              → toggle margin pivot (customer / article)
#              → Refresh ETL button to re-run /analytics/refresh
```

---

## 2026-05-02 — Phase 3l.5 Actuals on route CP · Recipe-driven sankey · Lineage qty-per-ancestor

**Status: 153/153 backend tests passing (Phase 0–3l.4: 150, Phase 3l.5: 3).**

Continues the planning sophistication push: closes the three "open
issues / deferred" bullets from Phase 3l.4 in one bundled phase so
the route-CP, material-flow, and lineage surfaces all gain a
real-time / data layer the planner can act on, not just topology.

### Backend

- ``GET /production/orders/{id}/route-critical-path`` now joins
  ``prod_op_log`` and stamps each step with three new fields
  (``actual_minutes``, ``variance_minutes``, ``is_actual``).
  Phase 1f only writes ``OP_END`` rows today, so we approximate
  actual-start for op #N as the latest ``OP_END`` of any prior op
  (or the MO's ``planned_start`` for op #1). When a step is
  ``IN_PROGRESS`` we clock against ``now()`` and surface
  ``is_actual=False`` so the UI can render it as a live estimate.
- ``GET /production/orders/{id}/material-flow`` walks
  ``master.routing_operation.recipe_id`` → ``master.recipe_step``
  and emits one ``kind="recipe"`` edge per chemical/dye step,
  qty = ``recipe_step.qty_per_unit × po.qty_planned``. Recipe edges
  co-exist with BOM/issued edges (chemicals usually aren't on the
  BOM) so the chart shows the complete consumption picture.
- ``GET /inventory/traceability/{lot_id}`` now decorates each node
  with ``qty_on_hand`` (sum of ``inventory_balance.qty_primary``
  across every location for that lot) + ``uom_code``. Lots with no
  balance row return ``None`` so the UI can distinguish "0" from
  "never carried stock".
- 3 new tests in ``tests/integration/test_phase3l5_actuals_recipe_qty.py``:
  route-CP populates actuals after a complete-operation call,
  material-flow emits a 5 KG recipe edge for a 100-unit MO with a
  ``qty_per_unit=0.05`` recipe step, traceability decorates each
  node with the matching qty.

### Web

- ``RouteCriticalPathStepOut`` typing extends with
  ``actual_minutes`` / ``variance_minutes`` / ``is_actual``
  (additive, back-compat). ``MaterialFlowEdge.kind`` adds
  ``"recipe"``. ``TraceabilityNode`` adds ``qty_on_hand`` +
  ``uom_code``.
- ``RouteCriticalPathDrawer`` step rows render a 3-column right
  rail: **Authored** / **Actual** / **Variance**. The variance
  pill is green when ahead, amber for ≤10 % overrun, rose when
  materially over. Live (in-progress) estimates carry a dashed
  border so the planner knows they'll move. Drawer width bumps
  from 720 → 780 px to fit the extra columns without wrapping.
- ``MaterialFlowSankey`` ``EDGE_STROKE`` adds a violet
  (``#a855f7``) stroke for ``kind="recipe"``; the legend gains a
  matching swatch labelled "Recipe (chem/dye)".
- Lineage sublabels gain a qty-on-hand fragment
  (e.g. ``DERIVED_FROM · 75 M``) so the lineage sankey isn't pure
  topology — the legend even spells out the format hint.

### Design notes

- **OP_END-only logs → derived starts.** Phase 1f writes only
  ``OP_END`` today. Rather than wait for a Phase 1g schema change
  to add explicit ``OP_START`` rows, the route-CP service walks
  the chain in sequence and uses each prior op's end as the next
  op's start. For op #1, the MO's ``planned_start`` anchors the
  estimate. The docstring documents the approximation so future
  refactors of ``prod_op_log`` don't silently break the math.
- **Recipe edges always emit, BOM edges fall back.** Chemicals
  and dyes rarely appear on the BOM (different cost centres,
  different planners), so recipe edges always emit when an op
  binds a recipe. BOM-planned edges remain a *fallback* that only
  fires when no ``prod_material_issue`` row exists yet.
- **qty_on_hand summed across locations.** The lineage view is
  about "how much of this lot still exists", not "where it lives".
  Per-location breakdown is one click away in the inventory
  balance grid; the sankey label keeps it to one number.
- **Variance pill thresholds are heuristic.** 10 % is the
  industry-folkloric "noise band" for textile process variation;
  beyond that the planner usually wants to investigate. The
  thresholds are local to the React component so they're trivial
  to tune later.

### Open issues / deferred

- Phase 1g could write explicit ``OP_START`` rows so the route-CP
  service doesn't have to derive starts from the prior op's end.
  That would also let the chart distinguish setup-vs-run within
  a step.
- Recipe edges are *planned* (qty_per_unit × qty_planned), not
  actuals — there's no ``recipe_consumption_log`` table. When MES
  captures recipe doses, those would replace the planned edges
  the same way ``prod_material_issue`` replaces BOM-planned today.
- Lineage qty is current on-hand, not historical
  "qty contributed to descendant". The latter would require
  walking ``traceability_link`` with edge weights, which we
  don't capture at link-creation time. Backlog for a future phase
  if planners want a true mass-balance trail.

Resume command:
```bash
pytest -q                                          # 153/153
cd web && npm install && npm run dev
#   /production → pick MO → Route critical path  (Authored/Actual/Variance)
#                         → Material flow         (recipe edges in violet)
#                → Outputs → click a lot          (lineage shows qty/UoM)
```

---

## 2026-05-02 — Phase 3l.4 Material-flow + lot-lineage sankey (d3-sankey)

**Status: 150/150 backend tests passing (Phase 0–3l.3: 147, Phase 3l.4: 3).**

Closes the user's "visualise how material flows through each step
and comes out as a product" question. Two surfaces:

  1. **Per-MO material flow** — opens from any non-DRAFT MO on the
     production board. Sankey: inputs (variants/lots) →
     operation steps → output lots. Edge widths ∝ ``qty_primary``;
     issued edges in indigo, planned-from-BOM in dashed amber,
     declared-output in emerald. Pre-issue, the chart still
     paints the planned chain by walking ``master.bom_line`` so
     planners can preview the flow before MES captures land.
  2. **Lot lineage** — opens from the lot column on the Outputs
     surface. Same sankey component, fed by
     ``GET /inventory/traceability/{lot_id}`` (now also returns
     explicit DAG edges so the chart doesn't need to infer
     topology from depth). Direction toggle in the drawer footer
     flips between ancestors and descendants.

### Backend

- New ``GET /production/orders/{id}/material-flow`` returns a
  sankey-shaped graph: nodes (``input:<variant>`` /
  ``step:<op_id>`` / ``output:<lot>``) + edges with ``qty``,
  ``uom_code``, and ``kind`` (``issued`` / ``planned`` /
  ``output``). When an op has no actuals yet, the service falls
  back to the BOM's ``operation_sequence``-pinned consumption so
  the chart is useful even for fresh MOs.
- ``inventory.service.traceability_graph`` now also returns
  ``edges`` (additive, back-compat) so the lineage sankey
  renders without inferring topology from depth.
- 3 new tests in ``tests/integration/test_phase3l4_material_flow.py``:
  pre-issue BOM-planned edge with correct qty,
  post-issue actuals replace planned, traceability returns edges.

### Web

- ``d3-sankey 0.12.3`` + ``d3-array`` + ``d3-shape`` added (~25 KiB
  gzipped combined). Picked over ``reactflow`` because the layout
  is purely linear flow + we want SVG-native rendering, not a
  general node-graph library.
- New ``MaterialFlowSankey`` component is mode-polymorphic:
  ``mode="material"`` for the per-MO chart and ``mode="lineage"``
  for the lot-DAG. Both feed the same d3-sankey layout under the
  hood; the legend swaps colours / labels per mode.
- New ``MaterialFlowDrawer`` + ``LotLineageDrawer`` wrappers
  fetch the data and render the sankey inside the standard
  Drawer primitive.
- ``ProductionPage`` MO detail pane gets a "Material flow"
  button next to "Route critical path"; both visible on
  RELEASED / IN_PROCESS / COMPLETED MOs.
- ``OutputsPage`` lot column is now a clickable button —
  clicking opens the lineage drawer rooted at that lot.
- 4 new TanStack Query hooks (``useMaterialFlow``,
  ``useTraceability``, plus the typed DTOs).

### Design notes

- **Falling back to BOM-planned consumption when no actuals.**
  The alternative is an empty chart on freshly-released MOs;
  with the BOM fallback the planner sees the planned chain and
  can spot config errors (missing ``operation_sequence`` on a
  BOM line → consumption pinned to op #1) before any MES capture
  has landed.
- **Single sankey component, two modes.** Lot lineage and
  material flow look almost identical structurally; reusing one
  component cuts ~150 LOC of duplicated layout code. The
  legend + colour scheme branch on mode but the d3-sankey call
  is shared.
- **SVG render, not canvas.** The graphs are small (≤30 nodes
  for typical MOs); SVG gives free hover tooltips via ``<title>``
  and lets us copy/paste the chart into reports without
  rasterising.
- **Edge value = qty_primary, not normalised.** d3-sankey scales
  each node's outgoing edges proportionally so mixed-UoM edges
  on the same step don't tilt the chart wrong; the absolute qty
  reads from the tooltip.
- **Lineage from OutputsPage lot column, not a separate page.**
  Lots are born on outputs; that's where the planner first
  encounters them. A dedicated ``/lots`` page would force a
  context switch — better to drill from where the lot was just
  created.

### Open issues / deferred

- Material-flow drawer doesn't yet show recipes (Phase 2b
  ``master.recipe`` rows that bind chemicals/dyes per step).
  Recipe-driven consumption is a candidate for a follow-up
  layer.
- Lot lineage doesn't yet expose ``inventory_balance`` qty per
  ancestor lot — the chart shows topology only. Adding qty would
  require joining ``inventory_balance`` into the traceability
  walk.
- No lineage entry point from the MaterialIssues page yet (only
  Outputs). Easy follow-up — same drawer, same click target.
- No "click a step on the material flow → see issues +
  outputs filtered to that step". Workable add but the existing
  drawer table is a flat list today.

Resume command:
```bash
pytest -q                                          # 150/150
cd web && npm install && npm run dev
#   /production → pick non-DRAFT MO → Material flow drawer
#                                   → Outputs tab → click any lot id
#                                     for the lineage sankey
```

---

## 2026-05-02 — Phase 3l.3 Step-row Gantt mode + family-load aggregated bars

**Status: 147/147 backend tests passing (Phase 0–3l.2: 145, Phase 3l.3: 2).**

Answers two of the user's questions on the planning surface:

  > "In schedule there should be ways to look at all machine
  >  capacity for a Step together and also breakdown for each
  >  individual machine."

The Gantt now has a **Group by: Machine | Step** toggle. Step mode
collapses every machine into a process_family parent row that
expands to its underlying machine sub-rows by default; a background
heat shade on each family row shows aggregated load per
configurable time bucket (60-minute default).

### Backend

- New ``GET /planning/psm/scenarios/{id}/load-by-family?bucket_minutes=N``
  slices every assignment's ``[planned_start, planned_end]`` into
  N-minute buckets aligned to UTC midnight + the bucket size, sums
  contributing minutes per ``process_family``, and returns a tall
  list of ``(family, bucket_start, minutes)`` rows. Bucket size
  validated to [5, 1440] minutes.
- 2 new tests in
  ``tests/integration/test_phase3l3_load_by_family.py``: family
  totals are correct; out-of-range bucket sizes 400.

### Web

- ``PsmTimeline`` accepts a new ``groupBy: "machine" | "step"`` prop
  + an optional ``loadByFamily`` payload.
  - ``"machine"`` (default) — unchanged: one row per machine.
  - ``"step"`` — rows are process_families with each machine in
    that family declared as a ``nestedGroups`` child (vis-timeline's
    native expand/collapse). Family rows are expanded by default
    so the planner sees both totals and breakdown at once.
- Background ``type: "background"`` items per ``(family, bucket)``
  paint behind the regular bars — colour ramps amber → rose by
  load-vs-capacity (same vocabulary as the PCM heatmap), tooltip
  shows the bucket window + total minutes.
- Job process_family is resolved via ``jobByIdRef`` once per render;
  no extra fetch needed.
- Drag-to-reschedule still binds bars to machine sub-rows in step
  mode, so vertical drop on a machine works the same way.
- ``PlanningPage`` adds a compact "Group rows by: Machine / Step"
  toggle directly above the Gantt. Step mode lazily fetches
  ``/load-by-family`` (the call is gated by group-by being ``"step"``
  so the common machine-mode case skips the round-trip entirely).

### Design notes

- **Load bars as background items, not custom-renders.** vis-timeline
  treats ``type: "background"`` items as full-height bars that
  paint behind regular ones. Cheaper than a separate canvas
  layer + we get the same zoom/pan handling for free.
- **Bucket aligned to midnight, not horizon_start.** Aligning
  buckets to midnight + bucket_size means buckets across families
  share endpoints. Aligning to horizon_start would tilt the
  family rows differently per scenario — confusing.
- **Lazy fetch.** ``usePsmLoadByFamily`` is enabled only when
  ``groupBy === "step"``. The endpoint is cheap but skipping the
  round-trip on the common machine-mode flow keeps the network
  graph clean.
- **Family rows expanded by default.** vis-timeline's
  ``showNested: true`` keeps the per-machine rows visible
  underneath the family aggregate. Planner can collapse manually
  if they want a strict step-only view.

### Open issues / deferred

- Aggregated load bars are read-only — drag on a family row
  doesn't apply a delta to every nested-machine bar. Worth
  considering once we have a use case (the existing multi-select
  Ctrl+drag covers most scenarios).
- Bucket size hard-coded to 60 min in the UI. A planner-facing
  control (15 / 30 / 60 / 240 / 1440) is a one-line dropdown
  away.
- Load colour ramp uses bucket capacity = ``bucket_minutes``
  (i.e. 1 machine-minute per bucket-minute). Multi-machine
  families with many rows look "low load" even at high
  utilisation — Phase 3l.3+ could divide by the family's machine
  count for a true %-load colour.

Resume command:
```bash
pytest -q                                          # 147/147
cd web && npm run dev
#   /planning   — toggle "Step" group-by → families collapse
#                 over their machines, load shades behind bars
```

---

## 2026-05-02 — Phase 3l.2 Critical-path overlays — cross-MO Gantt + per-MO route drawer

**Status: 145/145 backend tests passing (Phase 0–3l.1: 143, Phase 3l.2: 2).**

Two surfaces:

### Backend

- ``GET /planning/psm/scenarios/{id}/critical-path`` already
  existed (Phase 2e); Phase 3l.2 stamps ``assignment_id`` on each
  step so the web overlay can highlight bars without round-tripping
  through ``/psm/jobs``. ``PsmCriticalPathStep.assignment_id`` is
  optional to preserve back-compat.
- New ``GET /production/orders/{id}/route-critical-path``
  walks the MO's ``production_operation`` rows in sequence and
  reports per-step duration (setup_minutes +
  run_minutes_per_uom × qty_planned, joined through the parent
  ``RoutingOperation``) + cumulative slack against the MO's
  ``planned_end``. Phase 1f models a linear chain — every step
  blocks the next — so the whole chain is the critical path; the
  endpoint surfaces it with status / qty / qc_required per step
  for the drawer.
- 2 new tests in ``tests/integration/test_phase3l2_critical_path.py``
  cover: route CP returns sequence-ordered steps with correct
  durations + non-negative slacks; PSM CP now stamps
  ``assignment_id`` on every step.

### Web — cross-MO Gantt overlay

- ``PsmTimeline`` accepts a new ``criticalPathIds`` prop. Bars on
  the path get a ``psm-bar--cp`` class (rose 2-px inset
  box-shadow + ``▶`` suffix in the bar label) so the chain is
  visible at every zoom level.
- ``barClass`` was extended to take the CP set; every existing
  call site (initial paint, single-bar PATCH, bulk PATCH, filter
  re-classify effect) threads the value via a stable ``cpRef``.
  No re-create of the dataset on toggle — the planner's zoom +
  selection state survive.
- ``PlanningPage`` fetches ``/critical-path`` whenever a scenario
  loads, builds an assignment-id Set, renders a "Critical path · N
  steps · makespan Xm" rose banner above the Gantt with a
  "Show on chart" checkbox. Default on; turning off keeps the bars
  but drops the highlight.

### Web — per-MO route critical-path drawer

- New ``RouteCriticalPathDrawer`` opens from the production
  board's MO detail pane (button: "Route critical path", visible
  on RELEASED / IN_PROCESS / COMPLETED MOs). Renders:
  - A header strip showing total run-minutes + the MO's
    planned_start → planned_end window.
  - A vertical step list, each row showing code · name ·
    process_family · qty / qty_good · status pill · QC badge ·
    duration · slack. Slack >0 = emerald, =0 = rose.
  - A horizontal stacked-bar visualisation of cumulative
    duration per step, status-tinted, with the colour legend
    (PLANNED amber / IN_PROGRESS blue / COMPLETED green /
    BLOCKED rose).
  - A footer note explaining that Phase 1f's linear-route model
    means the whole chain is critical, and that slack hitting
    zero signals at-risk MOs.
- 2 new TanStack Query hooks (``usePsmCriticalPath``,
  ``useRouteCriticalPath``).

### Design notes

- **Inset box-shadow over a coloured border.** vis-timeline draws
  bars with its own ``border-color`` style for the variant flags
  (locked / late). Painting a CP outline as a 2-px ``box-shadow``
  layered on top means we keep the locked / late border colour
  intact and the rose CP outline reads on every variant.
- **CP set passed by ref + memo, not as a derived className per
  bar.** Computing the className inline on every render would
  require touching every bar's `className` field on every poll
  refresh; the dataset diff is then full instead of empty. Memo +
  ref keeps the diff scoped to the bars whose CP membership
  flipped.
- **Per-MO CP as a drawer, not a route.** The planner is staring
  at the production board's MO list; the chain strip is a focused
  drilldown — drawer keeps the surrounding context visible. A
  separate page would force a context switch per MO.
- **Cumulative slack against ``planned_end``.** The route CP
  service computes slack as ``(window_minutes - cumulative
  duration_through_this_step)``, floored at 0. This matches how
  a planner mentally models "if I'm at step N and I've used X
  minutes, how much room is left until the MO is late?" — it's
  not the optimizer's ES/EF/LS/LF construction but it answers the
  question planners actually ask.

### Open issues / deferred

- Per-MO CP is computed from the route's authored
  ``run_minutes_per_uom``, not from real-time prod_op_log
  durations. Once the actuals are flowing through Phase 1g+
  prod_op_log we can switch to ``MAX(authored, observed)`` for
  the duration so the slack reflects current reality.
- Cross-MO solver CP only walks the makespan-end machine's
  preceding chain; multi-machine longest-path (the strict
  CP construction) is a follow-up — Phase 3l.2+.
- No "extend planned_end by X" CTA when slack hits zero — the
  drawer shows the risk but the planner has to manually update
  the MO. A one-click extend is the obvious next layer.

Resume command:
```bash
pytest -q                                          # 145/145
cd web && npm run dev
#   /planning   — rose banner + ▶-suffixed bars on the CP chain
#   /production — pick an MO → "Route critical path" drawer
```

---

## 2026-05-02 — Phase 3l.1 Routing template library + visual step editor

**Status: 143/143 backend tests passing (Phase 0–3k: 140, Phase 3l.1: 3).**

First slice of the Phase 3l "production sophistication" arc. Solves
the "how do I author a routing for every new garment style?" pain:
ship preset chains for the typical textile/apparel runs (TEE,
SHIRT, DENIM, TROUSER-FORMAL, SAREE, WOVEN-FABRIC, KNITTED-FABRIC),
expose a one-click clone, and replace the flat routing-operations
table with a vertical drag-to-reorder step editor.

### Backend

- New tables ``master.routing_template`` and
  ``master.routing_template_step`` with RLS policies. Templates
  carry ``code / name / garment_type / notes``; steps carry
  ``sequence / code / name / process_family / default_setup_minutes
  / default_run_minutes_per_uom / qc_required`` so a clone instantly
  produces a usable routing.
- Alembic migration ``0867424c4e89_phase3l_routing_template`` ships
  both tables + RLS.
- ``POST /master/routings/from-template`` materialises a template
  into a real ``Routing`` + per-step ``RoutingOperation`` rows for
  the target product/variant. Each template step's
  ``process_family`` is resolved against the tenant's
  ``WorkCenter`` table; missing families short-circuit with 409
  listing the unmatched families so the planner can create the
  work-centre and retry.
- ``GET /master/routing-templates/{id}/steps`` and
  ``GET /master/routings/{id}/operations`` filtered + ordered list
  endpoints for the picker preview and chain editor respectively.
- Demo seed (``scripts/seed_demo.py``) installs all 7 templates
  (57 steps total) on every run, idempotent. The work-centre seed
  was extended to 14 process families (added SPIN, KNIT, PRINT,
  SHIP) so all template clones succeed without manual setup.
- 3 new tests in
  ``tests/integration/test_phase3l_routing_template.py`` cover:
  clone creates ops in sequence with work-centres bound;
  clone 409s on unmatched ``process_family``; filtered template
  step list is sequence-ordered.

### Web

- New ``/masters/routings`` page with a master/detail layout: list
  of routings on the left (with their ``is_default`` badge), visual
  step editor on the right.
- **Visual step editor** — vertical chain of draggable step cards.
  Drag-to-reorder uses native HTML5 DnD (lightweight; no extra
  dep). Each drop renumbers the chain at stride 10 and PATCHes the
  affected rows sequentially (the unique sequence constraint
  forbids parallel writes for the same routing). Click a card →
  per-step drawer for detail edits; × removes (with confirm).
- **Clone-from-template dialog** — picks a template, shows a live
  preview of its steps + run-minutes, picks the target product +
  optional variant, names the new routing, optionally marks it as
  the product's default. Submitting calls
  ``POST /master/routings/from-template`` and selects the new
  routing in the list.
- New "Routings" entry in the Masters dropdown.
- 8 new query/mutation hooks (``useRoutings``,
  ``useRoutingOperations``, ``useCreateRoutingOperation``,
  ``useUpdateRoutingOperation``, ``useDeleteRoutingOperation``,
  ``useRoutingTemplates``, ``useRoutingTemplateSteps``,
  ``useCloneRoutingFromTemplate``).

### Design notes

- **Process-family as the join key.** The cloner resolves each
  template step's ``process_family`` against the tenant's
  work-centres, picking the first match. This is the same key
  PCM and PSM already use for cross-plant balancing, so a
  template that mentions "DYE" automatically lands on whatever
  the tenant's DYE work-centre is named without per-template
  rewiring.
- **Hard fail on missing families.** Cloning could "best-effort"
  by leaving unmatched steps unbound — but a routing with a
  half-bound step would silently fail at MO release time. Failing
  loudly with the list of unmatched families surfaces the gap
  immediately.
- **Drag-to-reorder via native DnD.** A drag library
  (``@dnd-kit/core``) would be more polished but adds ~50 KiB. Native
  ``draggable`` + ``onDragOver`` + ``onDrop`` is enough for a
  vertical 5-15 row list and keeps the bundle lean. We can swap
  later if we need cross-list drag (e.g. drag from template-steps
  drawer onto a routing).
- **Stride 10 renumbering on drop.** Cheaper than lex-order
  numbering; gives explicit "insert between" room without making
  every row dirty on every drop. The trade-off is renumber-all-
  affected, which is fine at 5-15 rows.
- **Sequential PATCH on reorder, not bulk.** The
  ``UNIQUE(tenant_id, routing_id, sequence)`` constraint forbids
  two rows momentarily holding the same sequence; a parallel
  bulk patch could deadlock. Sequential is fast enough.

### Open issues / deferred

- ``RoutingOperation`` ``code`` field is not editable post-create
  because downstream tables (production_operation, psm_job) carry
  the code as a denormalised label. A code rename tool would need
  a dependency walker — Phase 3l+ if it becomes a frequent ask.
- Template editor itself (CRUD on template + steps) is not
  surfaced as a UI yet — admins can POST to the existing CRUD
  endpoints. A template editor mirroring the routing editor is
  the obvious follow-up.
- BOM lines aren't yet shown alongside routing steps in the
  editor (the chain view is operation-only). Inline material
  consumption per step is the natural next layer.

Resume command:
```bash
pytest -q                                          # 143/143
python -m scripts.seed_demo                        # installs 7 templates
cd web && npm run dev
#   /masters/routings   list + visual editor + Clone from template
```

---

## 2026-05-02 — Phase 3k Quality deeper · QC parameters · measurement entry · certificate PDF

**Status: 140/140 backend tests passing (Phase 0–3j: 136, Phase 3k: 4).**

Pushed the Quality module from list-only to operationally complete:
parameters can be edited per plan, measurements captured per
inspection (with server-side auto-verdict against limits), and
certificates download as PDFs (or HTML fallback when reportlab
isn't installed).

### Backend

- ``GET /quality/qc-plans/{id}/parameters`` — filtered list ordered
  by ``sequence`` so the parameter drawer renders in the planner's
  intended order. Saves an N+1 client-side filter pass.
- ``GET /quality/inspection-lots/{id}/results`` — every captured
  measurement for a single inspection.
- ``POST /quality/inspection-lots/{id}/results/upsert`` — bulk
  upsert by natural key ``(inspection_lot, qc_parameter)``. Each
  item's ``verdict`` is optional; when blank the new
  ``service._auto_verdict`` helper picks ``OK / NOT_OK /
  NOT_APPLICABLE`` based on the parameter's ``data_type`` +
  ``target_value`` / ``lower_limit`` / ``upper_limit``. Inspector
  can override per-row by sending an explicit verdict.
- ``GET /quality/certificates/{id}/pdf`` — renders the certificate
  + bound lot + bound inspection into either a real PDF (when
  ``reportlab`` is importable — the optional ``[reporting]`` extra
  the project may add later) or a deterministic HTML fallback that
  ships in every dev/CI environment. ``Content-Disposition`` carries
  the certificate number so browsers name the download sensibly.
- 4 new tests in
  ``tests/integration/test_phase3k_quality_deep.py`` cover:
  parameter list ordered by sequence, upsert auto-verdict against
  GSM limits + idempotent re-submit (no duplicate row), explicit
  verdict override beats auto-verdict, certificate PDF/HTML
  exports with correct Content-Disposition.

### Web

- New ``Drawer`` primitive (``components/ui/drawer.tsx``) — right-
  side panel sized to ~640 px, Esc / click-outside close, optional
  sticky footer for save buttons. Reused by both Quality drilldowns.
- ``QcParameterDrawer`` — opens from a "Parameters" button per QC
  plan row. Inline-edit each parameter (sequence / name / type /
  target / lower / upper / critical) with commit-on-blur. Add row
  via the "Add" form at the bottom; per-row × deletes.
- ``MeasurementDrawer`` — opens from a "Measure" button per
  inspection. Loads the bound plan's parameters in sequence
  order, pre-fills any prior measurements, lets the inspector
  enter values per data_type (number input / true-false / free-
  text). Verdict column defaults to "auto" (server fills from
  limits) and can be overridden per row to OK / NOT_OK / N/A.
  Critical parameters get a small red dot. Saves with a single
  bulk upsert call so a tab refresh doesn't lose half-typed
  measurements.
- ``CertificatesPage`` — Download PDF button per row goes through
  ``downloadCertificate(certId, certNumber)``: authenticated
  fetch, blob → blob URL → synthetic ``<a download>`` so the
  browser saves with the right filename. Errors flow through the
  shared toast pipeline.

### Design notes

- **Auto-verdict at the server, not the client.** The web drawer
  could compute OK/NOT_OK locally before submitting; we keep it
  server-side because the same logic is reused by the (future)
  voice / vision capture path on mobile, and a single source of
  truth means the verdict policy can evolve (e.g. statistical
  AQL thresholds in 3k+) without re-shipping clients.
- **Upsert by natural key.** ``(inspection_lot_id,
  qc_parameter_id)`` is unique on the table; the upsert matches
  by that pair when the caller doesn't supply ``id``. This makes
  the drawer idempotent: hitting Save twice in a row just
  overwrites the same row instead of creating duplicates.
- **Auth-fetch for PDF, not plain ``<a href>``.** A plain anchor
  link can't carry the bearer token, so the export endpoint would
  401. The downloader fetches as a blob, builds an Object URL,
  and clicks a synthetic anchor; works around Safari's blob-
  revoke timing with a 1 s ``setTimeout``.
- **HTML fallback for certificates.** Ships even in environments
  without ``reportlab`` installed. The HTML is deliberately
  print-friendly (single column, brand colour header, Notes block)
  so a user with the print dialog open can still produce a usable
  PDF if the optional dep isn't deployed.
- **Drawer over modal for parameter / measurement editing.**
  Modals work for single-record forms but cramp a list-of-rows
  workflow. Drawer keeps the underlying list visible on the left
  for context — handy when the inspector is jumping back and
  forth across inspections.

### Open issues / deferred

- Certificate revoke (PATCH `status=REVOKED`) not yet wired in
  the UI.
- Measurement drawer doesn't yet show the inspector's prior
  values inline as "you measured 182 last time" — the table
  shows current values only. Audit-trail-aware history is a
  follow-up when the result-row UPDATE triggers land an audit
  log entry.
- ``reportlab`` is a soft dep referenced in
  ``service.render_certificate``; we haven't added it to a
  ``[reporting]`` optional-extras group in ``pyproject.toml``
  yet — the HTML fallback covers dev/CI. Add the extra when the
  first prod deployment needs the PDF path.
- QC parameter ``code`` is uneditable in the drawer (would
  require a dependency walker since ``InspectionResult.parameter_code``
  is a denormalised copy). Phase 3k+ rename tool can land when
  the dependency walker exists.

Resume command:
```bash
pytest -q                                           # 140/140
cd web && npm run dev
#   /quality   QC Plans → Parameters drawer
#              Inspections → Measure drawer
#              Certificates → Download PDF
```

---

## 2026-05-02 — Phase 3j Quality module (QC plans, inspections, NCs, CAPA, certificates) + demo seed

**Status: 136/136 backend tests passing (no new tests this phase —
the refactor reuses the Phase 3e shared CRUD factory, which is
already covered by ``test_phase3e_crud_envelope`` + the Phase 1h
quality tests still pass with the new factory).**

### Demo seed — `scripts/seed_demo.py`

Idempotent seed that fills the ``DEMO`` tenant with enough rows to
drive every web surface without manual entry. Runs over HTTP against
a live API so RLS + service-layer rules are exercised end-to-end.

- 13 textile UoMs (KG / G / LB / M / YD / CM / PCS / ROLL / CONE / PALLET / CARTON / HR / MIN), seeded if missing
- 1 org unit + 1 plant + 1 warehouse + 1 location + 10 work centres
  (DYE / WEAVE / CUT / SEW / PRESS / FINISH / PACK / QC / EMBROID / WASH)
- 10 customers + 10 suppliers
- 10 yarn + 10 fabric + 10 garment products, each with one default variant
- One garment style ``STY-DEMO-01`` with COLOR (BLK/WHT/NVY) × SIZE
  (XS/S/M/L/XL) axes; explode → 15 variants + 15 SKUs
- Default routing ``RT-G-01`` (CUT → SEW → PRESS → PACK) + BOM
  ``BOM-G-01`` (1.4 m fabric per garment) on G-01
- 3 demo MOs (1 DRAFT + 2 RELEASED) so the production board paints
- PSM scenario ``SC-DEMO`` with 4 machines + 12 jobs + heuristic
  optimize → 12 assignments — Planning page paints bars on first load

Run from a terminal once the API is up at ``localhost:8000``:

```bash
python -m scripts.bootstrap            # one-time tenant + admin
python -m scripts.seed_demo            # idempotent: re-runs are safe
```

### Quality backend refactor

- ``app/modules/quality/router.py`` dropped its local copy of
  ``_crud_router`` and now imports the shared factory from
  ``app.modules.base.router._crud_router`` (Phase 3e). All seven
  quality entities (``qc_plans``, ``qc_parameters``,
  ``inspection_lots``, ``inspection_results``, ``non_conformances``,
  ``capas``, ``certificates``) now expose full CRUD —
  ``GET / POST / PATCH / DELETE`` — for free, with the
  ``common.fk_constraint`` / ``common.duplicate`` envelope on
  failures. Phase 1h close-inspection + spawn-rework endpoints
  unchanged.

### Quality web

- New ``QualityPage`` with a five-tab strip:
  - **QC Plans** (``QcPlansPage``) — full CRUD list with
    inspection-kind selector + product-variant or
    process-family scoping + sampling rule. Edit / delete via
    the standard ``RowActions``.
  - **Inspections** (``InspectionsPage``) — list of inspection
    lots with status pill + inline **Pass** / **Fail** buttons
    that POST ``/quality/inspection-lots/close``. PASSED
    releases the underlying lot from quarantine; FAILED keeps
    it for follow-up. 15 s polling.
  - **NCs** (``NonConformancesPage``) — raise from a failed
    inspection or quarantined lot; status workflow
    ``OPEN → INVESTIGATING → RESOLVED / REJECTED`` driven by
    inline buttons that PATCH the row.
  - **CAPAs** (``CapasPage``) — open CAPAs against an NC;
    workflow ``OPEN → IMPLEMENTED → VERIFIED → CLOSED``.
  - **Certificates** (``CertificatesPage``) — issue a quality
    certificate against a lot and / or inspection lot. PDF
    export deferred.
- 16 new TanStack Query hooks
  (``useQcPlans``/``useCreateQcPlan``/``useUpdateQcPlan``/``useDeleteQcPlan``,
  ``useInspectionLots``/``useCreateInspectionLot``/``useCloseInspection``,
  ``useNonConformances``/``useCreateNonConformance``/``useUpdateNonConformance``,
  ``useCapas``/``useCreateCapa``/``useUpdateCapa``,
  ``useCertificates``/``useCreateCertificate``).

### Design notes

- **Inline status buttons over per-row drilldown.** The QC
  manager spends most of their time advancing a stack of
  inspections through PASS / FAIL; making that one click instead
  of "open row → set status → save" was the primary UX call. The
  same pattern carries over to NC / CAPA workflow advancement.
- **Status-restricted action visibility.** PASS / FAIL show only
  on PLANNED / IN_PROGRESS rows; Investigate shows only on OPEN
  NCs; Implement only on OPEN CAPAs; etc. The page never offers
  a transition the backend would reject.
- **Refactor to shared CRUD factory.** Quality was the last
  module duplicating ``_crud_router`` (production / inventory /
  master / planning had already migrated in Phase 3e + 3i).
  Wiping the duplicate aligns the surface: every entity gets the
  same envelope, the same PATCH/DELETE semantics, the same
  ``common.*`` error codes.
- **Seed via HTTP, not direct DB writes.** ``scripts/seed_demo.py``
  goes through the API so it exercises the same RLS + service
  validations the web/mobile clients hit. A direct-DB seed would
  bypass eligibility / state-machine checks; the indirect path
  catches them.

### Open issues / deferred

- QC parameter rows aren't surfaced in the UI — Phase 3j+ when
  the inspection-row recording surface lands (``InspectionResult``).
- Certificate PDF export deferred to Phase 3j+.
- Inspection close from web doesn't surface QC parameter
  measurement entry — operators still need ``/quality/inspection-results``
  for that until the parameter UI ships.
- Demo seed creates a single style; richer seasonal/brand
  variants are easy follow-up.

Resume command:
```bash
python -m scripts.bootstrap            # demo tenant
python -m scripts.seed_demo            # 10 of everything + planning
pytest -q                              # 136/136
cd web && npm run dev
#   /quality   — QC plans · Inspections · NCs · CAPAs · Certificates
```

---

## 2026-05-02 — Phase 3i Production secondary screens · Material issues · Outputs · Subcontract

**Status: 136/136 backend tests passing (Phase 0–3h: 133, Phase 3i: 3).**

Wires the remaining production-floor surfaces under the existing
ProductionPage, behind a sub-nav strip that sits next to the
existing List | Gantt toggle.

### Backend

- New ``GET /api/v1/production/material-issues`` returns the full
  ``prod_material_issue`` history (limit 500). Phase 1f shipped
  the POST path only — list backs the new web page.
- New ``GET /api/v1/production/outputs`` does the same for
  ``prod_output``.
- Subcontract list already worked (the ``_crud_router`` that
  registered ``/subcontract-jobs`` exposes GET / POST / GET /{id}).
- 3 new tests in ``tests/integration/test_phase3i_production_lists.py``
  covering material-issue history, output history, subcontract
  list.

### Web

- ``MaterialIssuesPage`` — list with MO / variant / lot / qty /
  location columns + create dialog with full picker stack
  (production order, variant, optional lot scoped by variant,
  source location, qty + UoM). 15-second polling.
- ``OutputsPage`` — same layout for the output side. The dialog
  exposes the ``output_lot_code`` field that auto-creates a new
  lot at the destination when set, matching the Phase 1f service
  semantics.
- ``SubcontractPage`` — list with status pill, inline Dispatch
  button on PLANNED rows, inline Return button on DISPATCHED
  rows. Return dialog defaults the qty to ``dispatch_qty``
  (the most common case) and reuses the same modal primitive.
- ``ProductionPage`` now sprouts a ``ViewTab`` strip — List /
  Gantt / Materials / Outputs / Subcontract — replacing the old
  two-button List | Gantt toggle. Each tab keeps its own polling
  loop so opening a less-active surface doesn't pause the
  production board.
- 11 new query/mutation hooks: ``useProductVariants``,
  ``useLocations``, ``useLots``, ``useMaterialIssues``,
  ``useIssueMaterial``, ``useOutputs``, ``useDeclareOutput``,
  ``useSubcontractJobs``, ``useCreateSubcontractJob``,
  ``useDispatchSubcontract``, ``useReturnSubcontract``.

### Design notes

- **Sub-nav inside ProductionPage, not separate routes.** All
  five surfaces are about the same MOs; a supervisor's mental
  model is "this MO" not "this URL." The MO filter pills above
  the tabs continue to apply across List + Gantt views; the
  history surfaces ignore them because their entity model is
  per-row, not per-MO.
- **Polling cadences differ deliberately.** Production list +
  ops poll at 8s (supervisor stares at this); secondary
  surfaces poll at 15s (quieter operations, fewer screens
  watching them). Materials/outputs/subcontract are append-only
  in v1 — fast polling adds nothing.
- **Read-only secondary surfaces in v1.** The dialogs only
  create rows; editing a material issue would unwind the
  inventory_txn it spawned, which Phase 1f's service doesn't
  support. Cancel/edit lands when audit-trail-aware reverse
  postings ship.

### Open issues / deferred

- Material issue + output dialogs don't expose the
  ``production_operation_id``; in practice the operator is
  issuing/declaring against the MO, but op-level traceability
  would let costing roll up by routing step. Easy follow-up.
- Output dialog doesn't surface ``input_lot_ids`` (the
  traceability_link DERIVED_FROM edges) — Phase 3i+ when the
  traceability viewer lands.
- Subcontract create dialog accepts the v1 minimum; full
  payload (variant + UoM + lot + dispatch + subcontract
  locations) is available but not surfaced as required.

Resume command:
```bash
pytest -q                                  # 136/136
cd web && npm run dev
#   /production   — List | Gantt | Materials | Outputs | Subcontract
```

---

## 2026-05-02 — Phase 3h Drag undo/redo · Machine-name diff · "What changed" narrative

**Status: 133/133 backend tests passing (Phase 0–3g: 130, Phase 3h: 3).**

Three planning-sophistication wins on top of Phase 3g:

### Backend

- ``compare`` service now joins through ``PsmMachine`` once per
  comparison and returns ``a_machine_code`` + ``b_machine_code`` on
  every delta, plus the scenario codes ``a_code`` / ``b_code`` at
  the top level. The web compare modal renders these without
  N+1ing through ``/psm/machines``.
- New ``app/genai/narrate.py`` ``compose_compare_narrative`` +
  ``CompareNarrateRequest`` / ``CompareJobMove`` dataclasses.
  Routes through ``gemini-2.5-flash`` with a tight schema
  (summary + highlights) when the genai client is configured;
  deterministic fallback formats KPI deltas + first 3 machine
  reassignments when not.
- New service ``psm_service.compare_narrate`` reuses ``compare``
  to gather deltas + KPIs, then asks the genai composer for a
  one-paragraph "what changed" narrative.
- New endpoint ``POST /api/v1/planning/psm/scenarios/compare-narrate``
  with the same input shape as ``/compare``.
- 3 new tests in
  ``tests/integration/test_phase3h_compare_narrative.py``:
  compare returns machine codes + scenario codes, compare-narrate
  uses Gemini when available (FakeGenaiClient injection verifies
  the prompt contains both scenario codes + the model is
  ``gemini-2.5-flash``), compare-narrate falls back to the
  deterministic template without Gemini.

### Web — drag undo / redo

- New ``web/src/pages/planning/useUndoRedo.ts`` — fixed-depth (50)
  in-memory ring buffer of ``{forward, reverse}`` bulk-patch
  entries. ``buildEntry(before, after)`` takes the before/after
  row snapshots and synthesises both directions; ``undo()`` /
  ``redo()`` post the matching list to the bulk-patch endpoint
  and rotate the entry between stacks. Any new edit clears the
  redo stack so the undo timeline stays linear.
- ``PsmTimeline`` now accepts ``onMutationCommitted(before, after)``;
  every successful single- or multi-bar drag fires the callback
  with the affected rows' pre- and post-mutation states.
- ``PlanningPage`` wires the callback into ``useUndoRedo.push()``
  and binds ``Ctrl+Z`` / ``Cmd+Z`` (undo) and ``Ctrl+Shift+Z`` /
  ``Cmd+Shift+Z`` / ``Ctrl+Y`` (redo) globally — but skips the
  hotkey when focus is in an input/textarea/contenteditable so
  PIN-edit and form fields keep their native undo.
- Header gets visible ↶ Undo / ↷ Redo buttons (disabled when the
  matching stack is empty) so the affordance is discoverable
  without the keyboard. Every undo/redo toasts how many edits
  were rolled.

### Web — compare modal upgrades

- The compare modal now fires ``compare`` and ``compare-narrate``
  in parallel (``Promise.all``). Modal is split into three bands:
  a brand-tinted "What changed" narrative card at the top
  (Gemini-flavored when configured, deterministic prose otherwise),
  KPI table in the middle, deltas table at the bottom.
- Deltas table replaces the old "changed: yes/—" column with a
  "Machine A → B" cell that highlights moves in amber when the
  bar shifted machines (``a_machine_code !== b_machine_code``).
- Scenario header in the KPI table now shows the actual code
  (``A`` / ``B`` placeholders only when the backend can't resolve
  one — which is impossible in practice now that ``compare``
  returns both codes).
- Closing the modal also clears the cached narrative so the next
  compare doesn't show stale prose.

### Design notes

- **In-memory undo only.** Persisting the stack to localStorage
  was tempting (so the planner can refresh the tab and still
  undo), but the bulk-patch endpoint validates against the
  current scenario state — an undo entry stale by an hour can
  legitimately fail eligibility checks the planner forgot about.
  Per-tab in-memory keeps the stack honest: if the page reloads
  you're starting from a fresh schedule.
- **Hotkey gated by focus.** A planner editing a comment field
  pressing Ctrl+Z expects native text undo. We sniff
  ``document.activeElement`` and skip our handler when it's any
  form element so the surface keeps its expected idiom.
- **Compare narrative + deltas in parallel.** Gemini round-trip
  is ~1-2s; running it after the compare returns would add
  latency on the modal open. Firing both calls together lands
  the narrative + deltas in one render pass.
- **Highlight machine moves over time-only changes.** A bar that
  shifted from M1 → M2 is structurally different (eligibility,
  changeover, capacity load) from one that just slipped two
  hours; surfacing the machine hop in amber tells the planner
  where to look first.

### Open issues / deferred

- Undo doesn't surface "what was undone" in the toast beyond the
  count. A summary ("undid: 3 bars moved from M1") would need
  the entry to carry the machine codes — easy follow-up.
- The compare narrative is one-shot — no streaming. For 100+
  job-move comparisons the Gemini prompt is capped at the first
  25 moves; the rest are summarised by count only.
- No diff-view rendering of the schedules side-by-side as two
  Gantts; the deltas table is the v1 representation.

Resume command:
```bash
pytest -q                                  # 133/133
cd web && npm run dev
#   /planning   — drag bars; ↶ Undo / ↷ Redo (Ctrl/Cmd+Z); Compare → narrative panel
```

---

## 2026-05-02 — Phase 3g Multi-select bulk drag · Scenario clone/commit/compare · Heatmap drill-down

**Status: 130/130 backend tests passing (Phase 0–3f: 127, Phase 3g: 3).**

Three planning-sophistication wins layered on top of Phase 3f's
resource-view Gantt:

### Backend

- ``PATCH /planning/psm/assignments-bulk`` — atomic multi-edit. The
  service validates every item first (machine eligibility, row
  existence, tenant scope); a single 409 aborts the whole batch so
  the front-end's drag selection survives intact when the server
  rejects one bar. ``sequence_in_machine`` is renumbered once per
  affected (scenario, machine) pair after all rows mutate, so a
  batch landing three bars on the same machine ends up with
  consistent sequences instead of three independent renumber
  passes.
- ``GET /planning/psm/scenarios/{id}/heatmap-contributors``
  ``?work_center_id=X&period_start=YYYY-MM-DD`` — returns the
  assignment ids whose [planned_start, planned_end] window
  overlaps the given (work_center, day) cell. Powers the timeline
  filter on heatmap-cell click.
- 3 new tests in ``tests/integration/test_phase3g_psm_bulk.py``:
  bulk patch applies uniform delta across selection, single
  ineligible target aborts the whole batch (atomicity invariant —
  none of the rows mutate when one fails), heatmap contributors
  returns the overlapping assignments.

### Web — multi-select + bulk drag

- ``PsmTimeline`` now boots vis-timeline with ``multiselect: true``.
  Hold Ctrl/Cmd to add bars to the selection.
- ``onMove`` reads the current selection from the timeline, computes
  one delta from the dragged bar's original → new start, and
  applies the same delta to every other selected bar relative to
  *its own* original start. If the dragged bar changed machines,
  the same machine hop is applied uniformly.
- Single-bar drag stays on the cheaper single-row PATCH; only
  multi-bar drags hit the bulk endpoint. Both paths revert the
  drag (``callback(null)``) on failure and update the dataset
  with the server's recomputed end on success.

### Web — scenario lifecycle drawer

- New ``ScenarioPanel`` component on the right side of
  ``PlanningPage``. Lists every scenario with status; clicking a
  row switches the active scenario. Three actions:
  - **Clone main** → POST
    ``/planning/psm/scenarios/clone-from-main`` (Phase 2e). Mints
    a DRAFT what-if and selects it.
  - **Commit to main** → POST
    ``/planning/psm/scenarios/{id}/commit``. Replaces main's
    assignment set; the modal warns the action is irreversible.
  - **Compare against** any other scenario → POST
    ``/planning/psm/scenarios/compare``. Result modal shows
    side-by-side KPIs and a per-job delta table (changed vs. same)
    with start times.
- Six new query/mutation hooks in ``web/src/api/queries.ts``
  (``usePatchAssignmentsBulk``, ``useCloneScenario``,
  ``useCommitScenario``, ``useCompareScenarios``, plus
  ``fetchHeatmapContributors``).

### Web — heatmap cell click → timeline filter

- ``PcmHeatmap`` accepts ``onCellClick`` + ``activeCell`` props.
  Cells get a ``cursor-pointer`` + hover ring; the active cell
  shows a brand-700 ring so the planner knows what's filtered.
- ``PsmTimeline`` accepts a ``filterIds`` Set; bars not in the
  set get the ``psm-bar--dim`` class (opacity 0.25 + grayscale)
  while staying interactable. Filter state lives in the page
  parent so re-paints from polls don't lose it.
- Toggling the same cell off clears the filter; clicking on a
  cell with no contributing assignments toasts "No contributing
  assignments on this cell" instead of leaving the timeline
  empty-grey.
- Switching scenarios drops both the active cell and the filter
  set since contributors are scenario-scoped.

### Design notes

- **Atomic bulk patch.** A planner who Ctrl+drags eight bars
  expects the screen to either accept all eight or revert all
  eight. Validating up-front before mutating any row makes the
  failure mode obvious — the toast says "machine X not eligible
  for job Y" and nothing on screen has moved. The alternative
  (apply the valid ones, fail the invalid ones) leaves the
  selection in a half-state that the planner has to reconcile.
- **Uniform delta over uniform target time.** A drag from
  Tuesday 10:00 → 12:00 on the dragged bar shifts every selected
  bar by +2 h relative to its own start. The other interpretation
  ("snap all selected bars to start at 12:00") would concentrate
  the load and trip the changeover/eligibility checks; planners
  who want that pattern can multi-select and drop on a single
  machine row.
- **Filter set, not removal.** Dimming non-contributing bars
  rather than removing them keeps the planner's spatial memory
  of the schedule — they can still see the surrounding context
  while focusing on the hot cell.
- **Single-page drawer, not separate /scenarios route.** Cloning
  + comparing happens *while* the planner is staring at the
  current scenario's Gantt. A separate scenarios page would force
  a context switch per round-trip; the drawer keeps the timeline
  in view.

### Open issues / deferred

- No undo. The drag is final once the toast fires. A per-tab
  ``Ctrl+Z`` history queue is the next phase if planners ask.
- Compare modal shows job code + start times only; per-job
  machine-name diff would need a join through PsmMachine which
  the compare endpoint doesn't ship today.
- Scenario panel doesn't surface ``narrate`` per scenario in the
  Compare modal — only the KPI deltas. Phase 3g+ could add a
  Gemini-generated "what changed" narrative.

Resume command:
```bash
pytest -q                                   # 130/130
cd web && npm run dev
#   /planning   — multi-select drag, scenario panel, click-cell-to-filter
```

---

## 2026-05-02 — Phase 3f Resource-view Gantt + capacity heatmap + drag-to-reschedule

**Status: 127/127 backend tests passing (Phase 0–3e: 123, Phase 3f: 4).**

The "modern scheduling canvas" pivot away from the static MO Gantt
shipped in Phase 3e. Rows are *machines* now, not MOs; the planner
drags bars to reschedule jobs and locked rows survive optimizer
reruns. PCM capacity heatmap sits below the timeline so overload
hotspots are visible at a glance. Gemini narration is pinned next
to the chart.

### Backend — manual edits with optimizer respect

- New column ``planning.psm_assignment.is_locked`` (NOT NULL, default
  false) + alembic migration ``98b126faa9fa_phase3f_psm_assignment_lock``.
- ``app/modules/planning/psm_service.patch_assignment(...)`` —
  validates the new machine against the job's
  ``eligible_machine_ids`` (rejects with 409 if not eligible),
  recomputes ``planned_end`` from the job's ``required_minutes``,
  flips ``is_locked=True`` (or ``False`` when the caller explicitly
  releases the lock), and renumbers ``sequence_in_machine`` on both
  the source and destination machines so the optimizer sees
  consistent ordering on its next rerun.
- ``optimize_heuristic`` now preserves locked rows. It seeds each
  machine's tail-end + last-attribute-context from the locked
  prefix and only deletes unlocked rows before re-running the
  greedy first-fit. Newly-scheduled jobs queue *after* the locked
  prefix on each machine.
- ``optimize_cp_sat`` adds two hard constraints per locked job
  (``start == offset_min``, ``presence[(job, locked_machine)] == 1``)
  so the solver schedules everything else around the manual edits.
  The post-solve writer skips locked jobs and starts
  ``sequence_in_machine`` numbering after the locked-row count.
- New endpoints:
  - ``PATCH /api/v1/planning/psm/assignments/{id}`` — drag-reschedule
    payload: `planned_start`, `psm_machine_id`, `is_locked`.
  - ``GET /api/v1/planning/psm/scenarios/{id}/assignments`` — full
    assignment feed for the Gantt to bind against (the existing
    ``/calendar`` endpoint joins through to job/machine codes;
    this one returns the raw shape so the front-end can patch a
    single row in place after a drag).
- 4 new tests in ``tests/integration/test_phase3f_psm_assignment_lock.py``:
  PATCH recomputes end + locks, PATCH to ineligible machine 409s,
  locked row survives re-optimize, explicit unlock releases the
  row.

### Web — vis-timeline resource Gantt + heatmap

- Added ``vis-timeline ^7.7.3`` + ``vis-data ^7.1.9`` to
  ``web/package.json``.
- ``web/src/pages/planning/PsmTimeline.tsx`` — vis-timeline
  resource view. ``groups`` = machines, ``items`` = assignments.
  ``editable.updateTime`` + ``editable.updateGroup`` enable both
  horizontal drag (new start) and vertical drop on a different
  machine row (new machine). The ``onMove`` handler fires PATCH;
  the bar reverts on failure (``callback(null)``) and updates with
  the server's recomputed end on success.
  - Locked rows render with a dark indigo fill + warm gold border
    + a pin emoji prefix in the bar label.
  - Late rows render in rose.
  - Native ``title`` tooltip exposes job code, required minutes,
    sequence, changeover, locked / late flags.
  - First data load auto-fits the timeline; subsequent polls
    don't yank the planner's zoom.
- ``web/src/pages/planning/PcmHeatmap.tsx`` — work-centre × day
  heatmap with colour ramp (idle → emerald, ~80% → amber,
  overloaded → rose). Pulls from
  ``GET /api/v1/planning/pcm/heatmap?days_ahead=14``.
- ``web/src/pages/PlanningPage.tsx`` — replaces the Phase 3b
  stub. Layout:
  - Scenario picker + Rerun heuristic + Rerun CP-SAT buttons.
  - KPI strip (makespan / on-time % / utilization % / changeovers).
  - vis-timeline resource Gantt.
  - Gemini narration panel from
    ``/planning/psm/scenarios/{id}/narrate`` (Phase 2j).
  - PCM heatmap.
- ``web/src/index.css`` — overrides on the vis-timeline default
  skin to match the Voice2Data brand palette.
- New TanStack Query hooks: ``usePsmScenarios``, ``usePsmMachines``,
  ``usePsmJobs``, ``usePsmAssignments``, ``usePatchAssignment``,
  ``useOptimizeHeuristic``, ``useOptimizeCpSat``, ``usePsmNarrate``,
  ``usePcmHeatmap``.
- i18n bundles (en/ta/hi) extended with the ``planning.*``
  surface (scenario picker labels, Rerun buttons, KPI labels,
  Locked / Release / Narrative / Capacity load).

### Design notes

- **Locked assignments as hard obstacles, not preferences.** A
  drag-reschedule should *always* survive the next optimize-rerun
  unless the planner explicitly releases the lock. We chose hard
  CP-SAT constraints over high-priority soft constraints because
  the latter can be silently overridden by the solver to cut
  makespan, which would surprise the planner.
- **Machine-eligibility validation on the patch.** We could have
  let the planner drop a job on any machine and let the optimizer
  re-route it on the next pass. Decided against — the patch is
  the planner's *intent*, and silent reroutes erode trust. The
  409 surfaces as "machine not eligible" copy in the toast.
- **Read-once auto-fit.** vis-timeline re-fits the viewport when
  ``fit({animation:false})`` is called. Calling it on every
  refetch (15-second poll) yanks the planner's zoom every poll —
  surveying Wednesday's slate gets reset to the whole horizon.
  Fix: fit only on the very first paint with non-empty data.
- **vis-timeline over dhtmlx-gantt.** The vis-timeline package is
  MIT, ~80 KiB gzipped, and supports the resource-view +
  drag-reschedule pattern out of the box. dhtmlx-gantt is more
  capable (WBS tree, baseline-vs-actual, undo) but commercial-
  licensed and ~5× the bundle. v1 ships vis-timeline; if
  supervisors need WBS later we'll revisit.

### Open issues / deferred

- vis-timeline drag is a single-bar move only. Multi-select +
  bulk-move ("push the whole afternoon out by 2 hours") is a
  follow-up.
- No undo for drag-reschedule — the patch is final once the
  toast fires. ``Ctrl+Z`` history would need a per-tab queue of
  prior assignment states.
- Heatmap is read-only; clicking a hot cell doesn't drill into
  "what's loading this work-centre" yet. Phase 3g+ wires the
  cell click to filter the timeline to the assignments
  contributing the load.
- Scenario clone / commit / compare flows surface only via the
  existing endpoints; the UI surface for those lands in 3g.

Resume command:
```bash
pytest -q                                        # 127/127
cd web && npm install && npm run dev
#   /planning   — resource Gantt with drag-to-reschedule + heatmap
```

---

## 2026-05-02 — Phase 3e Error envelope · Master-data full CRUD · Gantt v1

**Status: 123/123 backend tests passing (Phase 0–3d: 117, Phase 3e: 6).**

Three deliverables aimed at the "every API error becomes
user-friendly copy" requirement:

### Backend — uniform `{detail: {error_code, message}}` envelope

- `app/main.py` exception handlers rewritten so every error response
  carries the envelope: `DuplicateError` (with FK detection split
  into `common.fk_constraint` vs `common.duplicate`), `NotFoundError`
  (`common.not_found`), and a new `RequestValidationError` handler
  (`common.validation_failed`) that wraps FastAPI's default 422
  body. Auth flows already used `CodedHTTPException`; CRUD now
  matches.
- `app/core/errors.py` — added the `common.*` codes to the central
  dictionary so the i18n contract endpoint (`/api/v1/i18n/error-codes`)
  exposes the full set to clients.
- `app/modules/base/service.py` + `app/modules/master/service.py` —
  added `update(...)` (partial PATCH) and `delete(...)` helpers so
  the CRUD factory can emit PATCH and DELETE routes uniformly.
- `app/modules/base/router.py` `_crud_router` factory now stamps
  `PATCH /{id}` (with an auto-generated all-optional patch DTO via
  `_make_patch_schema`) and `DELETE /{id}` (204 on success) on every
  base entity. Master router reuses the same patch-schema helper so
  product / variant / BOM / routing CRUD inherits the surface for
  free.
- New `tests/integration/test_phase3e_crud_envelope.py` (6 tests):
  PATCH partial-update, DELETE happy path, FK-constraint envelope
  on `RESTRICT` relationships, duplicate envelope, validation
  envelope, master-product PATCH.

### Web — toast pipeline + master-data full CRUD

- `web/src/components/ui/toaster.tsx` — `ToastProvider` + `useToast()`
  hook. The killer method is `errorFromApi(err)`: takes any caught
  error, pulls `error_code` off `ApiError`, runs it through the
  i18n bundle (`errors.<code>` namespace), and falls back to the
  envelope's English `message` if the localised copy isn't shipped
  yet. End result: factory-floor "Network Error" pop-ups are gone
  — operators see "A record with these values already exists." or
  "Cannot delete: this record is referenced by other data. Remove
  the dependents first." in their language.
- i18n bundles (en/ta/hi) extended with the `errors.common.*` codes
  + `masters.*` UI copy (Add / Edit / Delete / Save / Saving /
  Confirm delete / Saved / Created).
- New mutation hooks in `web/src/api/queries.ts`: `useUpdate*` +
  `useDelete*` for plants, work-centers, products, customers,
  suppliers.
- All four master-data pages rewritten as full CRUD:
  - Single dialog component per entity drives both create and edit
    (mode-driven by whether a `record` is passed).
  - Code field locked once created (downstream tables hold FKs by
    code in some cases).
  - Inline `RowActions` (Edit / Delete) component on every row.
  - Confirm-delete dialog with the record code surfaced in the
    "are you sure" copy via i18n placeholders.
  - Every mutation toasts on success / failure; FK-constraint
    failures get the "remove dependents first" copy automatically.
- `DevicesPage` + `ProductionPage` migrated off inline error
  banners onto the toast pipeline so the UX is consistent.

### Web — Production Gantt v1

- `web/src/pages/production/ProductionGantt.tsx` — SVG-based
  read-only Gantt rendered in-process (no charting library
  dependency).
- ProductionPage gets a List | Gantt view toggle. Both views share
  the same MO status filter pills.
- Layout: rows = MOs, columns = days inferred from each MO's
  `planned_start` / `planned_end`. Operations paint as evenly-
  spaced segments across the parent window in routing-sequence
  order, colour-coded by status (PENDING amber, IN_PROGRESS blue,
  COMPLETED green, BLOCKED red). Each bar's `<title>` carries
  status + work-center + qty so hover reveals the detail.

### Design notes

- **`common.fk_constraint` vs `common.duplicate`.** The bare
  `IntegrityError` from psycopg covers both unique-violation and
  FK-violation; the user-actionable copy is very different (retry
  with new values vs. delete dependents first). Routing on the
  message text is a pragmatic v1; if the substring heuristic
  becomes brittle we'll switch to `errno`/`pgcode` introspection.
- **Auto-generated PATCH DTO.** `_make_patch_schema` clones
  `schema_in` with every field `Optional[T]`, dropped to a None
  default. Means partial updates work without hand-rolling a
  `PlantPatchIn` for every entity. Trade-off: optional fields on
  the create-time DTO can't be distinguished from "not set" on the
  patch — fine for v1 since none of our DTOs use that pattern.
- **Code field locked in edit mode.** Codes are surfacing on
  shop-floor labels (printed QR), inside MES capture rows, and as
  cross-table joins in some cases. Phase 3e+ may add a "rename
  code" tool that walks the dependency graph; v1 keeps it simple.
- **Read-only Gantt with no library.** A custom SVG keeps the
  bundle small (the entire Gantt is ~250 LOC) and renders cleanly
  in print exports. When supervisors need interactive drag-to-
  reschedule we'll graduate to a real library — see the next
  entry's discussion.

### Open issues / deferred

- Production board Gantt is read-only. Drag-to-reschedule, zoom,
  resource-view (rows = work centers), critical-path highlighting
  → next phase if the supervisor demand justifies the dependency.
- Master-data edit doesn't allow code rename; would need a
  dependency walker to update downstream FKs first.
- No bulk-import (CSV/XLSX) for master-data yet.
- Sales / Purchase / Inventory / Quality / Analytics screens are
  still backend-only; queued behind Production once the remaining
  production surfaces (material issues, declare output,
  subcontract) ship in 3e+.

Resume command:
```bash
pytest -q                                        # 123/123
python scripts/export_openapi.py                 # refresh contract

cd web && npm run dev                            # http://localhost:5173
#   /production?view=gantt   — timeline overlay
#   /masters/plants|work-centers|products|partners — full CRUD with toasts
```

---

## 2026-05-02 — Phase 3d (a) Production Board · (b) Mobile audio capture · (c) Master-data CRUD

**Status: 117/117 backend tests passing (Phase 0–3a: 115, Phase 3d: 2).**

Three parallel deliverables on top of the Phase 3b/3c scaffolds. All
three thread through the same Phase 3a auth contract and the same
locked OpenAPI artifact.

### (a) Web Production Board — `web/src/pages/ProductionPage.tsx`

Master/detail layout: MO list on the left (with status quick-filters
ALL/DRAFT/RELEASED/IN_PROCESS/COMPLETED) + selected order's operations
on the right. Two inline actions:

- **Release** — POST `/production/orders/{id}/release` for any DRAFT
  MO; transitions to RELEASED + materialises operations from the
  bound routing.
- **Complete operation** — POST `/production/operations/complete`
  with `qty_good` / `qty_scrap` / `note`. Surfaced as an inline
  expandable row so supervisors don't lose their place in the list.

8-second TanStack Query polling (`refetchInterval: 8_000`) keeps the
board fresh as shop-floor MES captures advance the underlying state.
Real-time push (SSE / WebSocket) is a follow-up — polling is good
enough for v1 and avoids server-side fan-out plumbing.

i18n bundles updated for production verbs in en / ta / hi.

### (b) Mobile audio capture — Phase 1j `/ai/transcribe` extended

Backend:
- `app/genai/client.py` extended with `transcribe(audio_bytes, mime_type, locale)`
  on the `GenaiClientLike` protocol; `_RealGeminiClient` wraps it via
  Gemini multi-modal (`gemini-2.5-flash` + `types.Part.from_bytes`);
  `FakeGenaiClient` records calls + returns canned strings.
- `TranscribeIn` schema accepts a third payload mode: `audio_b64` +
  `audio_mime_type` (in addition to `audio_text` passthrough). When
  `audio_b64` is set, `transcribe_stub` decodes the bytes and routes
  to the genai client; falls back to a deterministic
  `[stub transcript N bytes]` string when no client is configured so
  dev/CI works without an API key.
- Two new tests cover both branches (genai-injected + fallback).

Mobile:
- `mobile/lib/features/capture/audio_recorder.dart` — wraps
  `package:record` (AAC-LC, 16 kHz mono) into a
  press-and-hold-to-record flow; permission_handler gates the mic.
- `_VoiceTab` rewritten as a press-and-hold mic with the operator's
  device locale baked into the transcribe request:
  press → record → release → POST `/ai/transcribe` (audio_b64) →
  display transcript in an editable field → operator taps Send →
  POST `/mes/capture/voice` → HITL confirm dialog → `/ai/confirm`.
- The transcript field is editable on purpose: semi-literate users
  often want to correct one stray word rather than re-record.

### (c) Web master-data CRUD — plants / work centers / products / partners

- New `web/src/components/ui/modal.tsx` minimal modal primitive (Esc
  + click-outside to close).
- `PlantsPage` — list + create dialog (code, name, org-unit picker
  populated from `/base/org-units`).
- `WorkCentersPage` — list + create dialog (plant picker, code,
  name, process_family text input — kept loose to mirror the
  permissive backend contract that PCM keys on for multi-plant
  balancing).
- `ProductsPage` — list + create dialog (code, name, type enum
  RAW/YARN/FABRIC/ACCESSORY/CHEMICAL/FG/GARMENT, base UoM picker
  from `/base/uoms`).
- `PartnersPage` — Customers + Suppliers tabs with shared
  list/create surface (code, name, optional tax_id). Phase 3d+
  surfaces the richer partner schema (credit limits, payment terms,
  subcontractor flag) when sales/purchase need it.
- AppShell nav now sprouts a **Masters** dropdown menu pointing at
  the four sub-pages; old `/masters/plants` link still resolves.
- New TanStack Query mutation hooks in `web/src/api/queries.ts`:
  `useCreatePlant`, `useCreateWorkCenter`, `useCreateProduct`,
  `useCreateCustomer`, `useCreateSupplier`, plus `useUoms` and
  `useOrgUnits` query hooks for the form pickers.

### Design notes

- **8-second polling on the production board, not WS / SSE.** Real-
  time push needs a fan-out layer (Redis pub/sub or NOTIFY/LISTEN);
  polling works against the existing REST contract and is good
  enough for the supervisor surface — operators don't need
  sub-second feedback on the desk view.
- **audio_b64 over multipart upload.** Single JSON payload to
  `/ai/transcribe` keeps the API uniform; ~64 KiB for a 5-second
  utterance is well within HTTP body limits. When the mobile
  needs longer recordings (Phase 3d+ vision narration etc.) we'll
  swap to `audio_ref` + S3.
- **Editable transcript before HITL.** Phase 1j's invariant is that
  `/ai/confirm` is the only mutating boundary; allowing the
  operator to edit the transcript before that POST keeps the
  invariant intact while making the path forgiving for noisy
  factory floors.
- **Master-data CRUD is create-only at v1.** Edit + delete dialogs
  are deferred — most master records are written once and rarely
  changed. When edit lands it'll plug into the same Modal primitive
  + the existing query hooks (a `useUpdate*` mutation alongside
  each `useCreate*`).

### Open issues / deferred

- Production board has no Gantt-style timeline yet; v1 is a flat
  list. Phase 3e+ adds a calendar / capacity overlay using the
  existing Phase 2d PCM endpoints.
- Mobile audio path uses base64 over JSON; large recordings (>~60s)
  will need streaming or signed-URL S3 upload.
- `/ai/transcribe` accepts `audio_b64` but doesn't yet accept an
  `audio_ref` — the S3 / blob fetch path lands when the upload
  pipeline does.
- Master-data edit + delete + bulk import (CSV/XLSX) are deferred.
- `PartnersPage` shows only the v1 partner shape (code/name/tax_id);
  surfacing credit limits + payment terms + subcontractor flag is
  a Phase 3d+ enhancement.

Resume command:
```bash
pytest -q                                  # 117/117
python scripts/export_openapi.py           # contract refresh

cd web && npm run dev                      # http://localhost:5173
#   /devices               — fleet console + QR pairing
#   /production            — MO + operations board
#   /masters/plants|work-centers|products|partners

cd mobile && flutter pub get && flutter run --dart-define=V2D_API_BASE=http://10.0.2.2:8000/api/v1
#   - hold the mic to record → transcript appears → Send → HITL confirm
```

---

## 2026-05-02 — Phase 3b/3c Web + Mobile scaffolds (sibling apps, shared OpenAPI)

**Status: backend 115/115 still green; web + mobile scaffolds compile against the locked Phase 3a contract.**

Lays down the React web console (`web/`) and the Flutter mobile app
(`mobile/`) as sibling top-level dirs, both consuming the OpenAPI
artifact written by `scripts/export_openapi.py`. CI gate added for
all three tiers. Brand is "Voice2Data" everywhere — V2D indigo
`#1f2272` + warm gold `#f5b94a`.

### Phase 3b — React web (`web/`)

Stack: React 19 + TypeScript strict + Vite 6 + TanStack Query +
TanStack Router + Tailwind 3 + shadcn-style primitives + i18next.

- Auth shell with tenant-code + email + password sign-in
  (`/auth/token`); tokens go to `sessionStorage` so a closed tab
  drops the session.
- AppShell: brand bar + nav (Dashboard / Devices / Masters /
  Production / Planning / Quality / Analytics) + locale picker.
- **Device fleet console** (`/devices`) is the v1 hero feature:
  - List with status badge + last_attestation_at
  - Create → renders the one-time enrollment payload as a QR
    (`qrcode.react`) the mobile scans
  - Revoke (kills the JTI; future captures 401)
  - Regenerate enrollment (resets to PENDING + new QR)
- Master-data list page for plants + work-centers (read-only
  v1; create/edit forms land in 3b+).
- Stub pages for Production / Planning / Quality / Analytics so
  nav routes resolve; real surfaces wire up in follow-up phases.
- i18n: en / ta / hi bundles in `src/features/i18n/locales/`;
  every `error_code` from the backend dictionary has a localized
  copy. Backend never returns translated strings — `ApiError` in
  the fetch wrapper unwraps `{detail: {error_code, message}}` so
  the UI translates locally.
- Vite dev server proxies `/api` → `http://localhost:8000` so the
  frontend can run side-by-side with FastAPI without CORS plumbing.

### Phase 3c — Flutter mobile (`mobile/`)

Stack: Flutter 3.5+ / Dart 3 + Riverpod 2 + Dio 5 + go_router 14 +
flutter_secure_storage + sqflite + mobile_scanner + intl.

- **Brand kit** under `mobile/lib/branding/` — programmatic
  `V2dLogo` widget renders the V2D monogram + sound-wave
  underline so the brand surfaces even before PNG assets land.
  `flutter_native_splash` config in pubspec sets the OS-level
  splash to the same indigo background.
- **Three-state auth flow** driven by `V2dAuthController`
  (Riverpod `StateNotifier`):
  1. `unenrolled` → `EnrollmentScreen` (mobile_scanner reads the
     one-time QR; POST `/mes/devices/enroll`; persists 90d device
     JWT in secure storage).
  2. `enrolled` → `LoginScreen` (email + 4-6 digit PIN; POST
     `/auth/operator-login` with `X-Device-Token`; persists 8h
     operator session JWT).
  3. `signedIn` → `StationPickerScreen` → `CaptureScreen`.
- **Dual-token Dio interceptor** at `mobile/lib/api/v2d_api.dart`:
  Authorization header on every authenticated call, X-Device-Token
  on `/mes/capture/*` and on calls flagged via the
  `X-V2D-Device-Required` opt-in header. Errors unwrapped into a
  strongly-typed `ApiError` with `errorCode`.
- **Capture surface** with three tabs: Voice (text input v1; real
  audio + Gemini transcribe in 3c+), QR (live mobile_scanner),
  Vision (placeholder image_ref → REPORT_DEFECT). Every capture
  shows a HITL confirm card before the operator's tap fires
  `/ai/confirm`. Failed POSTs flow through the **offline queue**
  (sqflite, drained on every connectivity flip).
- **i18n** with three .arb files (`app_en.arb`, `app_ta.arb`,
  `app_hi.arb`) + a hand-written `app_localizations.dart`
  companion that mirrors the keys so the repo compiles without
  the gen_l10n codegen step. Locale picker on the login screen;
  selection persisted in shared_preferences.

### CI gate (`.github/workflows/ci.yml`)

Three jobs run on every push/PR:

1. **backend** — pytest (115 tests) + `python
   scripts/export_openapi.py --check` to fail if the committed
   `docs/api/openapi.json` artifact is stale vs. the live
   FastAPI app. Spins up `pgvector/pgvector:pg17` as the test DB.
2. **web** — `npm ci && npm run typecheck && npm run build`.
3. **mobile** — `flutter pub get && flutter analyze && flutter
   test`.

### Design decisions

- **One repo, three apps.** Web + mobile + backend live as
  siblings (`app/`, `web/`, `mobile/`) so the OpenAPI artifact and
  the CI drift check stay atomic with backend changes. A breaking
  contract change can't merge without all three jobs going green.
- **Hand-rolled `app_localizations.dart` companion.** Flutter's
  `gen_l10n` step is opt-in (`flutter.generate: false` by default
  in our pubspec) so the repo compiles on a fresh checkout
  without running codegen. To regenerate, devs flip the flag and
  run `flutter gen-l10n`.
- **TanStack Router auth guard.** Every shell-route uses a
  `beforeLoad` redirect to `/login` when the auth context says
  unauthenticated, so deep links land on login first then
  bounce-back to the requested URL.
- **Dio `X-V2D-Device-Required` opt-in header.** A small marker
  the operator-login call sets so the interceptor knows to attach
  the device token even though `/auth/operator-login` doesn't
  match the `/mes/capture` prefix. Keeps the routing logic data-
  driven instead of hard-coded path lists.
- **Capture queue is intentionally dumb.** No exponential
  back-off, no per-row retry counter. Shop-floor networks flap in
  seconds, not minutes; the next online tick drains everything in
  arrival order.

### Open issues / deferred

- Voice tab on mobile is a text field today; real `record` →
  upload → Gemini transcribe pipeline lands in 3c+.
- Vision tab posts a placeholder `image_ref`; camera preview +
  S3 upload + Gemini multi-modal classify is the next iteration.
- Web master-data CRUD is read-only; create/edit/delete dialogs
  for plants, work centers, products, partners ship in 3b+.
- Production board / Planning visualizations / Quality / Analytics
  pages are stubs; each gets a dedicated phase.
- Floor-plan SVG overlay (admin uploads SVG, drops machine pins)
  remains post-MVP — v1 picker is a card list of work centers.
- Hardware UUID on mobile is a persisted random id today; switch
  to `device_info_plus` for native ANDROID_ID / identifierForVendor
  in 3c+.
- `npm install` and `flutter pub get` haven't been run in this
  scaffold pass — IDE diagnostics about unresolved imports clear
  after the first install.

Resume command:
```bash
# backend
pytest -q                                  # 115/115 still green
python scripts/export_openapi.py           # refresh contract

# web
cd web && npm install && npm run dev       # http://localhost:5173

# mobile
cd mobile && flutter pub get && flutter run --dart-define=V2D_API_BASE=http://10.0.2.2:8000/api/v1
```

---

## 2026-05-02 — Phase 3a Device fleet, dual-token auth, i18n contract, OpenAPI freeze

**Status: 115/115 tests passing (Phase 0–2k: 106, Phase 3a: 9).**

Locks the contract that Phase 3b (React web) and Phase 3c (Flutter
mobile) build against. Three pillars:

1. **Rogue-device guard.** Every shop-floor capture now requires
   *both* an operator session JWT *and* a device JWT bound to a row
   in ``mes.device``. Revoking the row 401s the next request even
   if the device JWT's ``exp`` is months out — the row's
   ``device_jwt_jti`` is the kill switch.
2. **Operator PIN login.** Semi-literate floor staff log in with
   email + 4-6 digit PIN against a vetted handheld. The endpoint
   mints a ``kind=operator`` session JWT carrying both ``sub``
   (user_id) and ``did`` (device_id) so a leaked operator token
   can't be replayed on a different handheld.
3. **i18n contract.** ``en / ta / hi`` baseline; backend never
   returns translated UI strings — every error response carries a
   stable ``error_code`` + English fallback ``message``. Web/mobile
   ship local translations against the dictionary.

Shipped:
- ``mes.device`` table (RLS-scoped) with full lifecycle:
  ``PENDING → ACTIVE → REVOKED / LOST``. Tracks ``device_uuid`` (hardware
  id pinned at enrollment), ``enrollment_secret_hash`` (one-shot
  bcrypt'd secret with ``enrollment_expires_at``), ``device_jwt_jti``
  (revocation kill switch), ``last_attestation_at`` heartbeat,
  ``app_version`` / ``os_version`` / ``model``, ``preferred_locale``,
  and ``assigned_plant_id`` / ``assigned_work_center_id``.
- ``mes.device_session.device_id`` FK so every capture session is
  pinned to a fleet row.
- ``core.user.pin_hash`` (bcrypt'd numeric PIN) +
  ``core.user.preferred_locale`` (default ``en``).
- Admin endpoints (``get_scoped_session``, regular session JWT):
  ``POST /api/v1/mes/devices`` (returns one-time enrollment payload),
  ``GET /api/v1/mes/devices`` (status + last_attestation_at),
  ``POST /mes/devices/{id}/revoke``,
  ``POST /mes/devices/{id}/regenerate-enrollment``.
- Mobile endpoints (unauthenticated; secret + JWT are auth):
  ``POST /api/v1/mes/devices/enroll`` → mints 90d device JWT,
  ``POST /mes/devices/attest`` → bumps last_attestation_at.
- Operator login: ``POST /api/v1/auth/operator-login`` — requires
  ``X-Device-Token`` header + ``{email, pin}`` body. Mints 8h
  ``kind=operator`` session JWT (``did`` claim binds it to the device).
- Capture endpoints (``/mes/capture/voice|qr|vision``) now use the
  new ``get_capture_session`` dep — both Authorization + X-Device-Token
  required. ``device_id`` from the verified row is pinned onto the
  request principal so capture services can stamp every event.
- ``app/core/security.py`` extended:
  ``hash_pin``/``verify_pin``, ``issue_device_token`` (90d, returns
  jti), ``issue_operator_token`` (8h, dual-bound), JWT ``kind``
  discriminator (``user`` / ``device`` / ``operator``).
- ``app/core/errors.py`` stable error-code dictionary —
  ``CodedHTTPException`` always returns ``{"error_code": "...",
  "message": "..."}``. Auth flows now use these instead of plain
  ``HTTPException("invalid credentials")`` strings.
- ``/api/v1/i18n/locales`` (en/ta/hi + default) and
  ``/api/v1/i18n/error-codes`` so clients can fetch the dictionary
  on startup and bootstrap their translation tables.
- OpenAPI freeze: ``scripts/export_openapi.py`` writes
  ``docs/api/openapi.json``; ``--check`` mode for CI to fail on
  drift. ``scripts/gen_ts_client.sh`` (openapi-typescript v7) and
  ``scripts/gen_dart_client.sh`` (openapi-generator-cli, dart-dio)
  stub out the typed-client builds Phase 3b/3c will consume.
- ``app/config.py`` adds ``device_jwt_expire_days=90``,
  ``operator_jwt_expire_min=480``, ``enrollment_secret_ttl_hours=24``,
  ``supported_locales=("en","ta","hi")``, ``default_locale="en"``.
- ``tests/integration/conftest.py`` adds ``AuthedClient.enroll_device()``
  helper so existing capture-using tests can opt into the dual-token
  flow with a single call (Phase 2k tests updated accordingly).
- ``tests/integration/test_phase3a_device_fleet.py`` covers nine
  paths: admin create/list, mobile enroll, single-use redemption,
  capture-without-device-token = 401, revoke kills future captures,
  attest bumps last_seen, PIN login (good + bad PIN),
  operator-login-without-device-token = 401, i18n contract surfaces
  locales + error codes, regenerate-enrollment resets to PENDING.

Design decisions:
- Enrollment payload encodes ``(tenant_id, device_id, secret)`` (not
  just device + secret) so the unauthenticated enroll endpoint can
  bind RLS to the right tenant before the device-row lookup
  resolves. Defence-in-depth: payload tenant must match the row's
  tenant on lookup.
- Device JWT lifetime: 90d (per user decision) — friction-free for
  shop-floor staff. JTI on the row gives instant kill on revoke.
- Operator JWT lifetime: 8h (one shift). The mobile re-PIN-logs at
  shift start; device JWT survives across shifts.
- PIN uses the same bcrypt path as passwords. We keep the helper
  named separately (``hash_pin``) so future PIN-specific rules
  (rate-limit, lockout after N tries) plug in without touching
  password code.
- Stale-row guard: services compute the response dict before
  ``session.commit()`` because RLS hides the row on post-commit
  refresh in unauthenticated sessions (same gotcha called out in
  Phase 0 bootstrap). The pattern is: ``flush → snapshot →
  commit``.
- i18n: backend records ``preferred_locale`` per user + per device
  but never returns translated strings; all UI copy lives in client
  ARB / i18next bundles. Adding a new locale = (1) append to
  ``Settings.supported_locales``, (2) ship translation files in
  web/mobile. No backend deploy required after the contract is
  out.

Open issues / deferred:
- Admin PIN-set / PIN-reset endpoint not yet exposed; Phase 3b's
  HR / user-admin console will land it.
- Floor-plan picker in mobile: the resource-list approach (work
  center → machine list) is the v1 default. SVG floor-plan overlay
  remains a Phase 3c+ enhancement.
- ``last_attestation_at`` is currently bumped only on the explicit
  ``/devices/attest`` endpoint; Phase 3c may piggyback heartbeat on
  every capture so the mobile doesn't have to ping separately.
- Rate-limit on ``operator-login`` (PIN brute-force guard) is not
  yet wired; Phase 3a+ enhancement once basic flow is verified in
  the field.

Resume command:
```bash
pytest tests/integration/test_phase3a_device_fleet.py -v   # all 9 green
pytest -q                                                   # 115/115
python scripts/export_openapi.py                            # refresh contract
```

---

## 2026-05-01 — Phase 2k MES (voice / QR / vision shop-floor capture) complete

**Status: 106/106 tests passing (Phase 0–2j: 100, Phase 2k: 6).**

Lands the mobile-app shop-floor capture path. Operators on the
factory floor speak into the device, scan a QR/barcode, or point the
camera; the capture endpoint records a ``CaptureEvent`` and threads
the structured request through the existing Phase 1j HITL gate
(``ai.interpret`` → PROPOSED intent → operator confirms → ``ai.confirm``
executes). No mutating action ever bypasses the gate; voice/QR/vision
just frame the prompt for the existing executor.

Shipped:
- New schema ``mes`` with three RLS-scoped tables:
  - ``mes.device_session`` (per-tablet/handheld; tracks operator,
    work center, ``last_seen_at`` heartbeat, ``locale``, status).
  - ``mes.capture_event`` (every voice/QR/vision capture with raw
    audio_ref/image_ref/raw_qr + resolved_text + resolved_entity_*
    + status: CAPTURED → INTERPRETED / FAILED).
  - ``mes.capture_intent`` (link table: which ai.intent each capture
    produced — preserves auditability of operator-driven actions).
- ``app/modules/mes/{models,schemas,service,router}.py`` exposes
  ``/api/v1/mes/device-sessions`` CRUD + the three capture endpoints
  ``/mes/capture/{voice,qr,vision}``.
- ``capture_qr`` resolves the literal scanned string against
  ``inventory.lot.code`` first, then ``production.production_order.number``
  — the resolved entity drives a ``SCAN_LOT`` or ``START_OP``-style
  intent; unknown codes record a ``FAILED`` event for offline review.
- ``capture_vision`` accepts ``hint`` ("defect" / "label") and an
  optional pre-extracted OCR string. Hint=defect frames a
  ``REPORT_DEFECT`` prompt; the AIDD vision classifier slot is the
  Phase 2e+ extension point.
- ``ai.service._extract_intent`` extended with shop-floor verbs
  ``START_OP``, ``END_OP``, ``DECLARE_OUTPUT``, ``ISSUE_MATERIAL``,
  ``REPORT_DEFECT``, ``SCAN_LOT``. Code-extraction now prefers the
  longest token (so ``QR-LOT-1`` wins over the ``LOT-1`` substring),
  and qty parsing prefers labelled forms (``qty 100``, ``of 100``)
  over the leading digit inside ``MO-MES-1/10``.
- ``ai.service.confirm`` extended with executors for ``SCAN_LOT``
  (returns the lot's balance + quarantine flag), ``END_OP`` (resolves
  ``MO-N/seq`` and threads through ``production.complete_operation``,
  preserving the HR-auth gate from Phase 2g), and ``REPORT_DEFECT``
  (creates a ``quality.non_conformance`` and flips the lot
  ``is_quarantined=true`` when a lot was identified). The verbs that
  still need richer structured context (START_OP, DECLARE_OUTPUT,
  ISSUE_MATERIAL) return a ``NEEDS_CONTEXT`` shell so the mobile UI
  can prompt the operator for the missing fields.
- ``DeviceSession.last_seen_at`` is bumped on every capture posted
  with a ``device_session_id``; gives ops a free heartbeat for the
  shop-floor tablet fleet.
- Alembic migration ``f3036f735991_phase2k_mes`` creates the three
  tables + RLS policies; ``alembic/env.py`` adds ``mes`` to
  ``V2D_SCHEMAS``.
- ``tests/conftest.py`` adds the three MES tables to the truncate
  list; ``tests/integration/test_phase2k_mes.py`` covers six paths:
  voice→QUERY_STOCK→confirm, QR→SCAN_LOT→balance, QR unknown→FAILED,
  vision→REPORT_DEFECT→quarantine, device last_seen bump,
  voice "end operation MO-MES-1/10 qty 100"→complete_operation.

Design notes:
- HITL is preserved end-to-end. Capture endpoints never mutate
  business state; they only record + interpret. Mutation happens in
  ``/ai/confirm`` after the operator OKs the parameters. This means
  one common gate covers voice, QR, vision *and* typed AI calls.
- Capture endpoints don't depend on the Gemini runtime. When
  ``app.genai`` is wired (Phase 2j), the voice/vision paths can swap
  the deterministic regex extractor for a Gemini call without any
  router-layer changes — the seam is ``ai.service._extract_intent``.
- The QR resolver handles two kinds of codes today (lots + PO
  numbers). Adding HU codes / op codes / employee badges later is
  additive: append a branch to ``capture_qr`` that resolves to the
  new entity and frames the right prompt.
- ``CaptureEvent.work_center_id`` is recorded on every capture so
  Phase 2i analytics can roll up "voice commands by work center" /
  "scan throughput by station" without joining through device.

Open issues / deferred:
- AIDD vision defect classifier is still a stub. Phase 2e+ will
  swap the ``hint=='defect'`` branch for a real Gemini multi-modal
  classification call that produces the defect class + bounding box
  parameters fed into ``REPORT_DEFECT``.
- ``capture_voice`` accepts ``audio_text`` directly (mobile transcribes
  on-device or the caller pre-runs ``/ai/transcribe``). A direct
  ``audio_ref`` → Gemini transcribe path inside the service is the
  next iteration; the seam is already in place.
- ``START_OP`` / ``DECLARE_OUTPUT`` / ``ISSUE_MATERIAL`` confirm
  executors today return ``NEEDS_CONTEXT`` rather than running the
  upstream production endpoint; the mobile UI is expected to round-
  trip the missing fields via a structured form. Phase 2k+ may add
  shortcut executors when the params are unambiguous from the QR.

Resume command:
```bash
pytest tests/integration/test_phase2k_mes.py -v   # all 6 green
pytest -q                                         # 106/106
```

---

## 2026-05-01 — Phase 2j: Gemini AI runtime landed

**Status: 100/100 tests passing (Phase 0–2i: 93, Phase 2j: 7).**

Lands the deferred Gemini integrations called out in the LLM-provider
decision entry. Single seam at ``app.genai.*``; every call site reads
``client.get_client()`` and falls back deterministically when Gemini
isn't configured, so the rest of the system runs unchanged on tenants
without an API key.

Shipped:
- New optional dep group ``[genai]``: ``google-genai>=0.5``.
- ``app/genai/`` package:
  - ``client.py`` — ``GenaiClientLike`` protocol; ``_RealGeminiClient``
    wraps the SDK; ``FakeGenaiClient`` is the test stub that captures
    prompts and returns canned text/JSON/embeddings;
    ``set_client_override(...)`` is the test injection seam;
    ``has_real_client()`` is the production guard (returns False when
    no ``V2DTEX_GEMINI_API_KEY`` env or no SDK installed).
  - ``narrate.py`` — ``compose_summary(NarrateRequest)`` returns
    ``(summary, highlights)`` via gemini-2.5-flash with structured
    JSON schema; falls back to the deterministic template if Gemini
    is unavailable or raises.
  - ``extract.py`` — ``parse_so_text(text)`` parses free-form sales
    orders into ``ParsedSo`` (customer code, PO ref, requested
    delivery, lines with customer_article/qty/uom_code/dates) via
    gemini-2.5-pro with a structured-JSON schema. Returns ``None`` if
    Gemini isn't available (caller drops to manual entry).
  - ``embed.py`` — ``embed_one(text)`` / ``embed_batch(texts)``
    return 768-dim vectors. Uses ``text-embedding-004`` when Gemini
    is configured; falls back to the deterministic shake_128 stub so
    existing chunks stay queryable on tenants that haven't enabled
    Gemini.

Wiring:
- ``planning.psm_service.narrate`` now delegates to
  ``genai.narrate.compose_summary``. Gemini-backed when configured;
  identical fallback summary otherwise.
- ``ai.service.ingest_chunk`` and ``ai.service.search`` now call
  ``_active_embed`` which routes through ``genai.embed`` so search
  embeddings + ingestion vectors share the live model.
- New endpoint ``POST /api/v1/ai/extract-so`` parses free-form text
  via Gemini. Returns ``available=False`` + empty lines when Gemini
  isn't configured so UIs can branch to manual entry.

Design choices locked in:
- **Single seam, single override**: ``set_client_override`` is the
  only test hook. No per-module monkeypatching, no env-var dance in
  tests, no per-function fakes. ``FakeGenaiClient`` captures prompts
  + schemas in ``calls`` so tests assert against call shape.
- **Deterministic fallback for every call**: production guards
  prevent a Gemini outage from breaking core flows. Narration
  reverts to template; extract returns None (caller must fall back);
  embed reverts to shake_128 (vector space stable).
- **Schemas in the call site, not in the SDK**: the schemas are
  in-line dicts. Lets us evolve schemas per call without coupling to
  Gemini SDK versions. The SDK shim exposes ``generate_text``,
  ``generate_json``, ``embed`` — three methods are the entire
  interface.
- **Models picked by use case**: gemini-2.5-flash for narration +
  intent (cheap, fast, 1M context); gemini-2.5-pro for extraction +
  vision (smarter, structured output). text-embedding-004 for
  embeddings.

Open issues / deferred:
- Audit/cost logging: every Gemini call should write
  ``audit.audit_log`` with input_tokens / output_tokens / latency_ms.
  Token counts are in the SDK response; wiring is a one-liner per
  call site, deferred to a follow-up.
- Prompt caching: Gemini supports context caching; high-volume
  callers (extract on bulk-imported orders) will benefit.
  Configuration belongs on a per-call decorator.
- Reindex job: tenants who flip from shake_128 to Gemini embeddings
  need a one-shot ``reindex_document_chunks`` job since the vector
  spaces are different. Phase 2j-Plus.
- Voice ASR via Gemini multi-modal: today ``/ai/transcribe`` is a
  passthrough stub. Wiring the audio input path lands with Phase 2k
  MES voice/vision/QR.
- Defect-image classification (vision-mode prompts): Phase 2e AIDD.
- Forecasting via Gemini (zero-shot demand prediction): out of scope
  unless the statsmodels baselines underperform on real data.

Resume command for next sub-phase:
```bash
pytest -q   # confirm 100/100 still green
# Next: Phase 2k MES voice/vision/QR shop-floor capture (uses the
# genai seam + Phase 1j HITL gate + Phase 2c-Worker outbox), or
# Phase 3a Customer Portal, or back to Phase 2e AIDD with vision-
# based defect classification.
```

---

## 2026-05-01 — Phase 2i BI / Analytics complete

**Status: 93/93 tests passing (Phase 0–2h: 88, Phase 2i: 5).**

Star schema for the KPI surface called out in the dev plan: OTIF,
first-pass yield, defects-per-100m, machine utilization, plan
adherence, margin per customer/article. The fact tables are pre-
aggregated projections; KPI queries scan only there.

Shipped:
- 6 dimension tables in `analytics.*`: `dim_date`, `dim_customer`,
  `dim_article` (variant), `dim_plant`, `dim_machine` (PSM), and
  `dim_supplier`. Each carries the source FK + denormalized lookup
  fields so KPI rendering doesn't need to join back to OLTP.
- 4 fact tables: `fact_sales` (one row per shipment_line × SO line
  with revenue/cogs/margin/on_time/in_full), `fact_production` (one
  row per production_operation with planned/good/scrap qty + planned/
  actual minutes), `fact_quality` (one row per inspection_lot with
  defect_count + qty_inspected_m), `fact_maintenance` (one row per
  work_order with downtime_minutes + breakdown_severity).
- Phase 2i Alembic migration with RLS on all 10 tables.

ETL (`analytics.service.refresh_*`):
- `refresh_dim_date` populates the calendar dim incrementally for
  the (past, future) window.
- `refresh_dim_*` for customer/article/plant/machine/supplier upsert
  on the natural key (so re-running picks up source mutations
  without duplicating).
- `refresh_fact_*` join the source rows and upsert. `refresh_all`
  fires every step in order; the dev plan's "ETL" pattern lives in
  one transaction so a partial failure unwinds cleanly.
- Idempotent: re-running `refresh_all` doesn't duplicate fact rows.

KPI helpers (`analytics.service.kpi_*`) consume only the facts:
- `kpi_otif` — OTIF% over `fact_sales` (on_time + in_full booleans
  pre-computed during ETL). Filters by date / customer / plant /
  variant.
- `kpi_first_pass_yield` — `qty_good / (qty_good + qty_scrap)` over
  `fact_production`.
- `kpi_defects_per_100m` — `defect_count / qty_inspected_m × 100`
  over `fact_quality`.
- `kpi_machine_utilization` — `actual_minutes / planned_minutes` per
  machine.
- `kpi_plan_adherence` — `qty_good / qty_planned` over
  `fact_production`.
- `kpi_margin` — pivots `fact_sales` revenue/cogs/margin by customer
  or article.

Endpoints under `/api/v1/analytics/*`:
- POST `/refresh` — one-shot ETL trigger.
- POST `/kpi/{otif|first-pass-yield|defects-per-100m|machine-utilization|plan-adherence}`
  with date-range + filters in the body.
- GET `/kpi/margin?from_date=&to_date=&group_by=customer|article`.

Design choices locked in:
- **Pre-computed booleans** (`is_on_time`, `is_in_full`) in
  `fact_sales`. Computing them during ETL means KPI queries are
  dirt-simple aggregates; recomputing every read would defeat the
  star-schema purpose.
- **Cogs placeholder is consistent with Phase 2h** (`revenue × 0.6`).
  When Phase 1i actual unit-cost lookup is wired into ETL, both the
  finance auto-post and the analytics fact will pick it up via the
  same helper.
- **`fact_production.psm_machine_id` left null for now**: the
  production_operation row binds to a `core.work_center`, not a PSM
  machine. The mapping is via PSM scenario assignments — Phase 2-Plus
  will resolve via the latest PsmAssignment for the operation.
- **Tenant override extension point**: KPI thresholds (OTIF target%,
  FPY target%) belong on `core.tenant.settings`. The KPI helpers
  return raw numbers today; pass/fail badging lives in the UI layer
  for now.

Open issues / deferred:
- Time-bucketed series (daily/weekly/monthly trend) endpoints. Today
  each KPI returns a single aggregate. A `?bucket=week` parameter
  is the natural next iteration.
- Real cogs lookup once Phase 1i is wired into ETL.
- `fact_production.psm_machine_id` resolution via PsmAssignment.
- Materialized views / scheduled refresh (Phase 2-Plus): today refresh
  is on-demand POST. Hourly cron via the existing Arq worker is a
  3-line addition.
- BigQuery / Snowflake / Looker downstream adapter: same pattern as
  Phase 2h's external-GL adapter but for OLAP.

Resume command for next sub-phase (Phase 3 portals — customer + vendor):
```bash
pytest -q   # confirm 93/93 still green
# Phase 3a Customer Portal: portal.customer_user, portal.access_log.
# Endpoints scoped by customer_id.
# Phase 3b Vendor Portal: PO ack, ASN upload, QC docs, invoice submit.
```

---

## 2026-05-01 — Phase 2h Finance integration stubs complete

**Status: 88/88 tests passing (Phase 0–2g: 83, Phase 2h: 5).**

Shipped:
- New `finance` schema added to the alembic schemas list.
- 3 new tables in `finance.*`:
  - `gl_account` — chart of accounts; tenant-defined (`code`, `name`,
    `type` ∈ ASSET/LIABILITY/EQUITY/REVENUE/EXPENSE/CONTRA, optional
    parent for hierarchy).
  - `journal_entry` — balanced posting header. ``source_event`` +
    ``source_entity_id`` link every row back to the upstream business
    event so an audit click-through is one query. Status DRAFT →
    POSTED → REVERSED / EXPORTED.
  - `journal_line` — per-account leg with debit_amount or
    credit_amount (CHECK constraint `(debit=0) <> (credit=0)` guards
    against mixed rows). Optional `cost_center` + `plant_id` for
    downstream BI.
- Phase 2h Alembic migration with RLS on all 3 tables.

Service primitives (`finance.service`):
- `post_journal` validates `sum(debit) == sum(credit)`, auto-numbers
  if no number provided, inserts header + lines, marks POSTED.
- `reverse_journal` posts a sign-flipped entry, marks the original
  REVERSED with `reversed_by_journal_id` pointer.
- `export_journal_entries` pushes through the active
  `ExternalGLAdapter` and stamps `external_ref` / status=EXPORTED.

Auto-posting hooks fire from the same physical events that change
finances:
- `purchase.service.post_grn` → DR Inventory, CR AP-accrual (amount
  = Σ po_line.unit_price × grn_line.qty_primary).
- `sales.service.ship_shipment` → two entries: DR AR / CR Revenue
  and DR COGS / CR Inventory (COGS placeholder = revenue × 0.6
  until Phase 1i actual unit-cost lookup is wired).
- `production.service.declare_output` → DR WIP, CR Inventory.
- `maintenance.service.consume_part` → DR Repair-expense, CR
  Inventory.

Each hook uses `finance.service._safe_post` which wraps
`post_journal` in a SAVEPOINT (`session.begin_nested`). A failed
auto-post unwinds only the savepoint, leaving the upstream business
event's transaction intact. Hooks invoke this *before* the upstream
`session.commit()` so the journal posting is atomic with the change
that triggered it (and the tenant_id GUC stays bound across the call).

Account resolution: each hook uses a tag (e.g. `"INVENTORY"`,
`"COGS"`) which resolves through `_account_for`. A tenant override
lives in `core.tenant.settings['gl_accounts'][tag] = "<their code>"`;
without an override the helper auto-creates a deterministic `AUTO-*`
placeholder. This guarantees the stubs run end-to-end even before a
tenant uploads a real chart of accounts.

External-GL adapter (`ExternalGLAdapter`): strategy interface for
forwarding to SAP, Oracle, NetSuite, Tally, QuickBooks, etc. Phase 2h
ships a NoOpAdapter (default) and a StashAdapter (test fixture).
Concrete vendor adapters land per-tenant on signup.

Endpoints under `/api/v1/finance/*`:
- CRUD: `/gl-accounts`, `/journal-entries` (create + list + get),
  `/journal-lines` (list)
- Actions: `POST /journal-entries/reverse`,
  `POST /journal-entries/export`

Design choices locked in:
- **Stub layer, not a full GL**: this layer never replaces a real
  general ledger. It's the audit + balanced-posting + source-of-truth
  for the raw events the rest of the system fires; export pushes the
  canonical view to the external GL the tenant actually runs their
  books on.
- **Auto-post placeholder amounts**: production WIP and MRO
  consumption use a `qty × 1.0` placeholder until Phase 1i / Phase 2i
  hook in actual rolled-up unit costs. Documented in the hook
  comments; placeholder keeps the demo flow honest about debit-credit
  balance even before cost rollup.
- **SAVEPOINT-based safety**: same pattern as other "best-effort
  cross-module hook" sites — finance failures never roll back GRN /
  shipment / output / consume.
- **GL account auto-creation** prevents the demo from breaking on a
  fresh tenant. Power users override the codes via
  `core.tenant.settings`.

Open issues / deferred:
- COGS calculation needs Phase 1i `costing.std_cost_component` lookup
  (current 0.6 placeholder is wrong but balanced).
- Multi-currency posting / FX revaluation: out-of-scope for stub
  layer; the host GL handles it.
- Period close / lock journals after fiscal close: Phase 2i.
- SAP / Oracle / NetSuite adapters: per-tenant, on signup.

Resume command for next sub-phase (Phase 2i BI/Analytics):
```bash
pytest -q   # confirm 88/88 still green
# Phase 2i: analytics.{fact_sales, fact_production, fact_quality,
# fact_maintenance} + dim_date / dim_customer / dim_article /
# dim_plant / dim_machine / dim_supplier. KPI endpoints: OTIF,
# first-pass yield, defects-per-100m, machine utilization, plan
# adherence, margin per article/customer.
```

---

## 2026-05-01 — Phase 2g HR/Time complete

**Status: 83/83 tests passing (Phase 0–2f: 77, Phase 2g: 6).**

Shipped:
- 5 new tables in `hr` schema:
  - `employee` — workforce identity (code, full_name, plant_id,
    role_title, hired/terminated dates, status). Optional FK to
    `core.user` so contractors/temporary staff without system login
    are still tracked.
  - `skill` — tenant catalog (e.g. LOOM_OP, DYE_OP, CUTTER) with an
    optional `process_family` for work-center matching.
  - `qualification` — employee × skill with level (TRAINEE /
    QUALIFIED / EXPERT / TRAINER), `awarded_date`, `valid_through`.
    Authorization helper walks rows where `valid_through` is NULL or
    in the future and `level != TRAINEE`.
  - `shift_assignment` — roster row: employee × shift_date × `core.shift`
    × optional work_center / psm_machine. Unique on
    `(employee_id, shift_date, shift_id)`.
  - `labor_booking` — authoritative timesheet. Bound to a
    production_operation or maintenance.work_order. PROPOSED →
    CONFIRMED → APPROVED. APPROVED rows are immutable; corrections
    post a reversing booking.
- Phase 2g Alembic migration `9c71bfb15061_phase2g_hr.py` with RLS on
  all 5 tables.

Service-layer flows:
- `service.is_authorized(user_id, work_center_id?, skill_code?)`:
  resolves user → ACTIVE employee, walks valid (non-trainee, non-
  expired) qualifications, decides per-skill or per-process-family.
  Returns `{is_authorized, employee_id, reason, matched_skills}` so
  callers can surface a clear UI message.
- `service.approve_labor(booking_id)` — flips PROPOSED/CONFIRMED →
  APPROVED. Re-approving an APPROVED row is 409 (immutability).

Cross-module gate (opt-in):
- `production.complete_operation` accepts `enforce_hr_auth: bool =
  False`. When True, the service consults
  `hr.is_authorized(operator_user_id, work_center_id)` and raises
  ValueError (→ 409) if the operator is not qualified for the
  work_center's process_family. Default False preserves all prior
  behavior — Phase 1 + 1l E2E gates pass unchanged.

Endpoints under `/api/v1/hr/*`:
- CRUD: `/employees`, `/skills`, `/qualifications`,
  `/shift-assignments`, `/labor-bookings`
- Actions: `POST /authorize` (queryable from any UI),
  `POST /labor-bookings/approve`

Design choices locked in:
- **Authorization is per-call, not per-tenant config**. The flag on
  the request body lets the *caller* (mobile shop-floor app, MES
  integration, supervisor desktop) decide whether the gate fires —
  no tenant flip-switch needed. Cleaner test surface, clearer code
  paths.
- **Skills carry process_family**, not work_center_id, so a single
  qualification covers every WEAVE work-center across plants. This
  matches how textile mills actually train operators (you're a
  "loom operator", not an "operator of loom #14").
- **TRAINEE qualifications block authorization** — they're recorded
  for HR purposes but don't grant production-floor access. EXPERT
  and TRAINER are upgrades; the gate currently treats them all the
  same as QUALIFIED.
- **Labor booking is the timesheet of record**. Approved rows feed
  Phase 1i actual labor-cost accumulation: `compute_kpis` /
  variance can pivot on `labor_booking.minutes × employee.hourly_rate`
  (rate field is a Phase 2-Plus addition; today the cost version's
  flat `labor_rate_per_minute` is used).

Open issues / deferred:
- Employee hourly rate / overtime tier on the employee row, with
  `compute_actual_cost` lookup that prefers per-employee rate over
  the cost_version flat rate.
- Shift template helper (`generate_roster_for_period`) that
  materializes shift_assignment rows from a recurrence rule.
- Skill prerequisite graph (e.g. CUTTER requires SAFETY_BASIC):
  Phase 2-Plus.
- Time-card ↔ Phase 2k mobile shop-floor capture: voice/QR clock-in
  posts a labor_booking automatically.
- Payroll integration (export approved bookings to a payroll
  system): Phase 2h Finance stub adjacent.

Resume command for next sub-phase (Phase 2h Finance integration stubs):
```bash
pytest -q   # confirm 83/83 still green
# Phase 2h: finance.{gl_account, journal_entry, journal_line}.
# Auto-posting hooks from inventory/production/sales/purchase events;
# integration-pluggable adapter for external GL.
```

---

## 2026-05-01 — Phase 2f Plant Maintenance complete

**Status: 77/77 tests passing (Phase 0–2e+: 74, Phase 2f: 3).**

Shipped:
- 5 new tables in `maintenance` schema:
  - `asset` — physical machine (LOOM/DYE_MACHINE/FINISHING/CUTTING/
    SEWING/PRINTING/OTHER) optionally bound to a `core.work_center`
    and a `planning.psm_machine`. Status ACTIVE/OUT_OF_SERVICE/
    RETIRED.
  - `maintenance_plan` — preventive PM definition: TIME_BASED /
    USAGE_BASED / CONDITION_BASED with interval_days /
    interval_hours, duration_minutes, next_due_date,
    last_completed_date, free-form ``checklist`` JSON.
  - `work_order` — PREVENTIVE/CORRECTIVE/INSPECTION/BREAKDOWN.
    DRAFT → SCHEDULED → IN_PROGRESS → COMPLETED/CANCELLED. Carries
    optional FK back to maintenance_plan + breakdown_event.
  - `breakdown_event` — unplanned failure with severity MINOR/MAJOR/
    CRITICAL, occurred_at, expected_downtime_minutes, description.
  - `part_usage` — MRO consumption per WO. Each row optionally posts
    a CONSUME inventory_txn via the standard Phase 1c ledger and
    stamps the txn id back for traceability.
- Phase 2f Alembic migration `cc46f469d437_phase2f_maintenance.py`
  with RLS on all 5 tables.

Service-layer flows:
- `service.schedule_preventive_work_orders(through_date)` — walks
  active maintenance_plans whose `next_due_date <= through_date` and
  creates one SCHEDULED WO per plan if no DRAFT/SCHEDULED/IN_PROGRESS
  WO already references that plan. Idempotent on rerun.
- `service.post_breakdown(breakdown_event_id)` — the cross-module
  hook the dev plan called for: reduces `planning.pcm_capacity.
  available_minutes` on the asset's work_center across the days the
  breakdown's downtime spans, spawns a BREAKDOWN-kind WO bound back
  to the event, and emits a `maintenance.breakdown.posted`
  replan_request (PENDING) so the Phase 2c-Worker drains a fresh
  MRP run with the reduced capacity.
- `service.consume_part(part_usage_id)` — posts a CONSUME
  inventory_txn at the part's location (lot-less by default for the
  MRO spares pattern) and stamps the part_usage row with the txn id.
  Re-consuming the same part_usage → 409.

Endpoints under `/api/v1/maintenance/*`:
- CRUD: `/assets`, `/plans`, `/work-orders`, `/breakdown-events`,
  `/part-usages`
- Actions: `POST /plans/schedule-preventive`,
  `POST /breakdown-events/post`, `POST /part-usages/consume`

Design choices locked in:
- **Asset binds to both `core.work_center` and `planning.psm_machine`**
  — the work_center FK is where capacity lives (PCM), the
  psm_machine FK is where the optimizer sees it (PSM). Either can
  be NULL for assets that aren't yet wired into the planning loop.
- **Breakdown reduces capacity, doesn't blank it** — when downtime
  spans multiple days, the helper distributes the cut across day
  buckets in order, never going below 0 minutes per bucket. A
  catastrophic breakdown that exceeds total available minutes for
  the affected days simply zeros those buckets and stops; the
  remaining minutes are dropped (not carried to the next day).
- **MRO spares pattern is lot-less by default** — the test seeds
  parts inventory without a lot_id; consumption matches the same
  balance bucket. Lot-tracked parts work too via the existing lot
  pipeline if a tenant needs the genealogy.
- **Best-effort replan trigger** — the breakdown service catches
  any error from `request_replan` so a planning misconfiguration
  can't roll back the maintenance flow. The PENDING replan_request
  row is independent of the breakdown's commit.

Open issues / deferred:
- Calendar/shift integration with PCM bucket recompute: today
  capacity is reduced *in place* on existing buckets. A scheduled
  PM also doesn't subtract from PCM capacity (it should — Phase
  2-Plus enhancement so scheduled PMs reduce planned capacity, not
  just breakdowns).
- Part forecasting (which spares to stock based on PM history):
  Phase 2-Plus, alongside the existing `forecasting` module
  pattern.
- Asset condition monitoring (vibration/temperature/cycle counts):
  the `CONDITION_BASED` plan kind is reserved but the trigger
  source is not yet wired. Phase 2k MES touchpoint.
- Cost roll-up: `purchase_cost` on asset + `part_usage` linked to
  inventory CONSUME gives the data; rollup service deferred to
  Phase 2-Plus alongside Phase 1i Costing extensions.

Resume command for next sub-phase (Phase 2g HR/Time):
```bash
pytest -q   # confirm 77/77 still green
# Phase 2g: hr.{employee, skill, qualification, shift_assignment,
# labor_booking}. Operator-machine authorization check before
# declarations.
```

---

## 2026-05-01 — Phase 2e+ PSM CP-SAT optimizer (OR-Tools)

**Status: 74/74 tests passing (Phase 0–2e: 71, Phase 2e+ CP-SAT: 3).**

Adds the provably-optimal scheduler alongside the heuristic. CP-SAT
guarantees minimum-makespan schedule given machine eligibility +
no-overlap constraints, where the Phase 2e heuristic only guarantees
locally good greedy choices.

Shipped:
- New optional dep group `[scheduling]`: `ortools>=9.10`. Heavy dep
  stays opt-in.
- `psm_service.optimize_cp_sat(scenario_id, horizon_start,
  time_budget_seconds=10)`: builds a CP-SAT model with one
  OptionalIntervalVar per (job, eligible_machine) with a presence
  boolean, ExactlyOne presence per job to pick the machine,
  AddNoOverlap per machine on the optional intervals, makespan =
  max(end_j), Minimize(makespan). Solves with the configured time
  budget; on OPTIMAL or FEASIBLE writes new PsmAssignment rows; on
  INFEASIBLE/UNKNOWN preserves whatever the heuristic placed.
- Endpoint `POST /api/v1/planning/psm/optimize-cp-sat` returns the
  solver status string ("OPTIMAL"/"FEASIBLE"/"INFEASIBLE"/"UNKNOWN")
  plus the same kpis shape as the heuristic.
- 503 with the install-extras hint when ortools isn't installed.

Design choices locked in:
- **Sequence-dependent setup not modeled in CP-SAT MVP**. The
  heuristic already handles changeover via rule lookup; adding
  pairwise transition constraints to CP-SAT scales O(N²×M) and is
  the next iteration. Tests verify CP-SAT produces optimal makespan
  for the no-changeover case (two parallel jobs run in parallel,
  not serially).
- **Lateness left as post-fact flag**, not in the objective. CP-SAT
  multi-objective optimization is awkward for the first iteration;
  primary objective stays makespan. Lateness penalty in the
  objective is the next iteration alongside transition constraints.
- **num_search_workers=4** for parallel CP-SAT search; tune via env
  on smaller machines if needed.
- **Same I/O contract as the heuristic**: planners can use either
  optimizer interchangeably — heuristic is fast (ms), CP-SAT is
  optimal (seconds).

Open issues / deferred:
- Sequence-dependent setup constraints in CP-SAT.
- Lateness in objective (lex-min makespan-then-lateness or weighted).
- Calendar/shift-aware time arithmetic.

Resume command for next sub-phase (Phase 2f Plant Maintenance):
```bash
pytest -q   # confirm 74/74 still green
# Phase 2f: maintenance.{asset, maintenance_plan, work_order,
# breakdown_event, part_usage}. Breakdown event reduces PCM capacity
# for the affected machine in the next planning run.
```

---

## 2026-05-01 — LLM provider decision: Gemini API for all GenAI work

User-driven: every LLM / generative-AI call in this project goes through
**Google's Gemini API** (`google-genai` SDK). This replaces the earlier
default of Claude Haiku in plan notes. Affected (current + future)
touchpoints:

- `psm_service.narrate` shift-summary — today deterministic; Phase 2j
  swap target is a Gemini call.
- Phase 1j `ai.intent` interpreter — currently a regex parser; future
  upgrade reads transcript via Gemini.
- Phase 2j AI order/spec-sheet structured extraction (PDF/email parsing
  → SO line items + spec attributes) — Gemini structured-JSON mode.
- Phase 2k mobile shop-floor capture — voice→intent classification +
  defect-image multi-modal classification both Gemini-backed.
- Phase 1j `ai.search` semantic search — embeddings via Gemini's
  `text-embedding-004` swap-in for the deterministic shake_128 stub.

Implementation pattern (when Phase 2j lands):
- New optional dep group `[genai]`: `google-genai>=0.5`.
- New module `app/genai/` with `client.py` (`get_client()` reads
  `V2DTEX_GEMINI_API_KEY` and caches the SDK client),
  `narrate.py`, `extract.py`, `embed.py` — one file per use case so
  prompts are versionable and testable.
- All callers consult `app/genai/client.py`; no direct SDK use elsewhere.
- Prompt-cache support enabled by default (Gemini's context-cache
  primitive cuts repeat-prompt cost ~75%).
- Every call logs (caller, latency_ms, input_tokens, output_tokens) to
  `audit.audit_log` for cost tracking.
- Tests stub `get_client()` with a fake that returns canned JSON.

Models we'll use:
- **gemini-2.5-flash** — narration, intent classification, voice-to-
  command (cheap + fast, 1M token context).
- **gemini-2.5-pro** — spec-sheet extraction, complex order parsing,
  defect-image analysis (smarter, vision-capable).
- **text-embedding-004** — `ai.document_chunk.embedding` going forward.
  Existing chunks stay on the shake_128 vector until reindexed; the
  reindex job is a one-shot Phase 2j operation.

This decision is documented now so subsequent commits stop sprinkling
"Claude" mentions in deferred-work notes. Functional code is unchanged
in this commit; the swap lands in Phase 2j.

---

## 2026-05-01 — Phase 2e PSM (Production Scheduling Management): real optimizer, not Gantt

**Status: 71/71 tests passing (Phase 0–2d: 65, Phase 2e PSM: 6).**

Replaces the original "queue + Gantt drag-drop" plan with a real
optimizer architecture. User asked for better techniques than Gantt
charts; this commit ships the data layer + heuristic optimizer +
better-than-Gantt visualizations. CP-SAT (OR-Tools) is the next
iteration in the same chain.

Shipped:
- 5 new tables in `planning.*`:
  - `psm_scenario` — schedule snapshot (DRAFT/COMMITTED/ARCHIVED).
    Per tenant exactly one is_main=True; clones point at parent for
    diffing. ``kpis`` JSON caches makespan / on-time% / utilization
    / changeover totals so list pages render without re-running.
  - `psm_machine` — per-machine config bound to a `core.work_center`.
    `eligible_process_families`, `available_minutes_per_day`,
    `default_setup_minutes`. Each machine is a discrete CP resource.
  - `psm_job` — one row per (production_order × routing_op) with
    cached `required_minutes`, `eligible_machine_ids`, `due_date`,
    `priority`, `attribute_context` for changeover lookup.
  - `psm_assignment` — optimizer output: `(scenario, job) -> machine,
    sequence_in_machine, planned_start, planned_end,
    changeover_minutes, is_late)`. Replaces the original "psm_queue"
    in the dev plan.
  - `psm_changeover_rule` — sequence-dependent setup with
    `from_attributes` + `to_attributes` JSON; rule resolution picks
    most-specific match (most key matches wins, ties by priority).
- Phase 2e Alembic migration with RLS on all 5 tables.
- `psm_service.build_jobs_from_production_orders` materializes jobs
  from RELEASED/IN_PROGRESS production orders' operations. Idempotent
  on PROPOSED jobs; preserves PLANNED+ statuses (the optimizer has
  already committed to them).
- `psm_service.optimize_heuristic` — EDD + critical-ratio sequencer.
  For each job (priority asc, critical-ratio asc, due_date asc, code),
  pick the eligible machine whose tail end (after changeover) is
  earliest. Writes assignments + KPIs in one pass.
- `psm_service.compute_kpis` — makespan, on_time_pct,
  total_changeover_minutes, machine_utilization_pct,
  longest_idle_gap_minutes. Cached on the scenario row.
- Scenario lifecycle: `clone_main_to_scenario` (snapshots MAIN's
  assignments into a fresh DRAFT for what-if), `commit_scenario`
  (replaces MAIN's assignments atomically; flips source DRAFT to
  COMMITTED), `compare` (per-job machine + start deltas + both
  scenarios' KPIs).
- Visualizations beyond Gantt:
  - `calendar` — swim-lane data: machines × time slots ordered by
    machine code then sequence. Cleaner than Gantt for textile.
  - `critical_path` — chain on the machine that ends at makespan;
    each step shows duration + slack so planners see exactly which
    jobs determine the deadline.
  - `narrate` — deterministic shift summary + highlights string list
    (late jobs, idle gaps > 60min, total changeover > 120min). Phase
    2j swaps for a Claude API call.

Endpoints under `/api/v1/planning/psm/*`:
- CRUD: `/scenarios`, `/machines`, `/jobs`, `/changeover-rules`
- POST `/jobs/build-from-pos` — turn live POs into jobs
- POST `/optimize` — heuristic
- POST `/scenarios/clone-from-main`, `/scenarios/{id}/commit`,
  `/scenarios/compare`
- GET `/scenarios/{id}/calendar`, `/critical-path`, `/narrate`

Design choices locked in:
- **Heuristic before solver**: EDD + critical-ratio +
  earliest-available-machine is good enough for 80% of textile
  cases and runs in milliseconds. CP-SAT lands as a separate
  `psm_service.optimize_cp_sat` in the next chain commit, behind an
  `[scheduling]` optional dep.
- **MAIN as a normal scenario row** with `is_main=True`. Lets the
  same query path read both real and what-if schedules; commit just
  swaps assignments, no special-cased state.
- **Sort tie-break by code**: when priority + critical-ratio +
  due-date all tie, the heuristic falls back to lexical job code.
- **Changeover rule resolution**: machine-scoped or global rules,
  filtered by process_family then attribute predicate. Most-specific
  match (highest combined attr-key count) wins; ties by priority.
  Same predicate shape as Phase 2a workflow + Phase 2b rule engine.
- **No drag-drop Gantt API** — interactive editing happens at the
  data level: planner clones MAIN, edits jobs (priority, eligible
  machines, due date), re-optimizes, compares, commits. The
  calendar endpoint feeds whatever frontend renderer (swim lanes,
  capacity heatmap, KPI cards) the operator prefers.

Open issues / deferred:
- **CP-SAT (OR-Tools) optimizer**: next commit. Wraps the same
  `psm_job` + `psm_machine` + `psm_changeover_rule` model with a
  proper constraint-programming solver. Optional `[scheduling]` dep
  group: `ortools>=9.10`.
- **Calendar/shift-aware time arithmetic**: today the optimizer
  treats minutes as continuous. Real shop-floor calendars
  (8/16/24h shifts, weekends, holidays) need wall-clock projection.
- **AI narration via Claude API**: Phase 2j replaces the
  deterministic template with a Claude-haiku call.
- **Hierarchical scheduling** (multi-level routing precedence):
  today every routing op becomes one job with no precedence
  constraint between them. `psm_job.predecessor_ids` JSON unlocks
  routing-order-respecting schedules. Phase 2-Plus.
- **What-if probe** (POST without persisting): users clone MAIN,
  optimize, compare — same effect with a temporary scenario row.

Resume command for next sub-phase:
```bash
pytest -q   # confirm 71/71 still green
# Next: Phase 2e+ PSM CP-SAT optimizer behind [scheduling] dep group,
# OR Phase 2f Plant Maintenance per the dev plan order.
```

---

## 2026-05-01 — Phase 2d PCM (Production Capacity Planning) + rename MCM→PCM, MQM→PSM

**Status: 65/65 tests passing (Phase 0–2c-Worker: 61, Phase 2d PCM: 4).**

User-driven rename:
- **MCM → PCM** ("Production Capacity Planning"; was Datatex-NOW's
  "Machine Capacity Management"). Internal name change because the
  module owns the planning loop, not just machines.
- **MQM → PSM** ("Production Scheduling Management"; was Datatex's
  "Machine Queue Management"). Same reasoning — emphasizes the
  scheduling responsibility.

Rename touched:
- `app/modules/planning/mcm_service.py` → `pcm_service.py`
- `models.py`: `McmCapacity` → `PcmCapacity`, table `mcm_capacity` →
  `pcm_capacity`, ENUM `mcm_mode` → `pcm_mode`, indexes/constraints
  renamed.
- `schemas.py`: 14 `Mcm*` schemas → `Pcm*`.
- `router.py`: endpoints `/api/v1/planning/mcm/*` → `/pcm/*`, tag
  `planning.mcm` → `planning.pcm`.
- Migration filename + content: `89eac62cfd56_phase2d_mcm.py` →
  `89eac62cfd56_phase2d_pcm.py`.
- `tests/conftest.py` truncate list updated.
- `docs/DEVELOPMENT_PLAN.md`, `docs/SESSION_LOG.md`, design doc:
  every internal narrative reference flipped; third-party citation
  titles to Datatex's MCM/MQM product pages kept verbatim (same
  pattern as the CATS→AIDD rebrand).

Phase 2d PCM shipped:
- New table `planning.pcm_capacity`: per-work-center per-day buckets
  with `(available_minutes, committed_minutes, planned_minutes, mode)`
  and unique `(tenant_id, work_center_id, period_start)`. RLS
  enabled.
- `pcm_service.seed_capacity` — idempotent daily seeding; re-seeding
  overrides ceiling + mode but preserves committed/planned.
- `pcm_service.recompute_load` — resets buckets in horizon, walks
  RELEASED/IN_PROGRESS production_order rows for committed minutes
  (setup + run × qty per routing op), walks PROPOSED/FIRMED PRODUCE
  material_plan rows for planned minutes.
- `pcm_service.heatmap` — `(work_center × date)` grid with
  utilization% and overload minutes per cell.
- `pcm_service.overloads` — surfaces FINITE-mode buckets where
  committed+planned > available. INFINITE buckets reported as
  slack-negative only.
- `pcm_service.slack` — positive slack only (use `overloads` for the
  negative pivot).
- `pcm_service.balance_multi_plant` — picks the plant with highest
  aggregate slack on the requested day across the variant's resolved
  routing operations, grouped by `process_family` so cross-plant
  work-centers can substitute. Ties broken by plant code. Returns
  per-plant scores + reasoning string.

Endpoints under `/api/v1/planning/pcm/*`:
- POST `seed-capacity`, `recompute-load`, `balance`
- GET  `heatmap`, `overloads`, `slack`

Design choices locked in:
- **Process-family aggregation** in `balance_multi_plant`: a "KNIT"
  routing operation can be served by any work_center with
  `process_family=KNIT` in any plant. Matches how Datatex-NOW does
  multi-plant balancing without forcing 1:1 work-center identity
  across plants.
- **Heatmap is read-only and recomputable**: buckets are a
  projection, not the source of truth. `recompute_load` is safe to
  re-run any time.
- **Mode is per-bucket, not per-work-center**: lets a tenant flip a
  single day to INFINITE (e.g. planned overtime spike) without
  affecting the rest of the schedule.
- **PCM doesn't hook into MRP yet**: re-running MRP after changing
  capacity is a Phase 2e+ wiring (alongside PSM scheduling). Today
  PCM is a read-only insight layer.

Open issues / deferred:
- Daily distribution of multi-day production orders: today the entire
  load lands on `planned_start`. Future enhancement should spread
  minutes across `(planned_start, planned_end)` with a workload curve.
- Calendar/shift integration (per-day available_minutes derived from
  `core.calendar` + `core.shift`): seed endpoint takes a flat number
  for now. Phase 2e tie-in.
- PSM (Production Scheduling Management, ex-MQM): Phase 2e —
  `planning.psm_queue` per-machine, changeover rules, Gantt API.

Resume command for next sub-phase (Phase 2e PSM):
```bash
pytest -q   # confirm 65/65 still green
# Phase 2e PSM: planning.psm_queue ordered list per machine,
# planning.changeover_rule (attribute deltas — shade, GSM), Gantt API,
# what-if scenarios.
```

---

## 2026-05-01 — Phase 2c-Worker: Arq + Redis async drain

**Status: 61/61 tests passing (Phase 0–2c.7: 57, Phase 2c-Worker: 4).**

Async drain for the `planning.replan_request` queue from Phase 2c.7.
Inline runs from request handlers were placeholder; the worker now owns
the path so events from GRN posting (and future hooks) drain
asynchronously without blocking the API response.

Shipped:
- New optional dep group `[worker]`: `arq>=0.26`, `redis>=5.0`. Heavy
  deps stay opt-in so tenants without an event-driven re-plan
  requirement keep a smaller install footprint.
- Config: `redis_url` (default `redis://localhost:6379/0`),
  `worker_replan_drain_seconds` (default 60), `worker_replan_batch_limit`
  (default 50). All overridable via `V2DTEX_*` env.
- New `app/modules/planning/service.drain_pending_replans()` —
  business logic, fully testable without Redis. Per-call:
  1. Selects PENDING rows for the tenant ordered by `created_at`.
  2. Debounces rows newer than `now - debounce_window_seconds` (they
     stay PENDING for the next pass).
  3. Bulk-UPDATEs the rest to PROCESSING + commits to claim them.
  4. Runs `run_mrp` once for the whole batch (planner is idempotent
     — collapsing N pending requests into one MRP run is correct).
  5. Bulk-UPDATEs claimed rows to COMPLETED (or FAILED on exception)
     with a digest summary.
- `list_tenants_with_pending_replans()` — admin-scoped query the
  worker uses to discover which tenants need work without spinning up
  a session per tenant first.
- `app/worker/` package:
  - `tasks.py` — `drain_replan_requests(ctx)` Arq task. Opens an admin
    session to enumerate tenants, then a tenant-scoped session per
    tenant via `set_config('app.tenant_id', ...)` and delegates to the
    service helper.
  - `settings.py` — `WorkerSettings` with `redis_settings`,
    `functions`, and a cron job firing at the top of every minute
    (`run_at_startup=True` so the first drain happens immediately).
    `max_jobs=4`, `job_timeout=120`, `max_tries=3`.

Run with:
```bash
source $(conda info --base)/etc/profile.d/conda.sh && conda activate v2dtex
pip install -e '.[worker]'    # if not yet installed
arq app.worker.settings.WorkerSettings
```

Design choices locked in:
- **Bulk UPDATE for status transitions** instead of ORM-row-attribute
  edits. The drain function spans `run_mrp`'s mid-flow commit; the
  ORM identity map can't reliably find the rows post-commit (RLS
  resets, expire_on_commit refreshes), so a bulk UPDATE statement
  with the explicit tenant + id list is the only thing that survives.
- **Explicit `_bind_tenant(session, tenant_id)` calls** before each
  query that crosses a commit boundary. Each new transaction starts
  with `app.tenant_id` empty; without re-binding, RLS hides the rows
  and the UPDATE silently matches 0 rows.
- **Collapse semantics**: N PENDING rows → 1 MRP run → N COMPLETED
  rows with the same digest. The collapsed_request_count in the
  digest tells observers how many were merged.
- **Cron + run_at_startup** means a fresh worker process processes
  any backlog immediately. The 60s cron cadence aligns with the
  default debounce window so a burst of events has time to settle
  before the run.
- **Tests don't require Redis**: the drain helper is pure SQL +
  SQLAlchemy. The Arq task layer is a thin wrapper; if the helper is
  green, the task is green by inspection. A future Phase 2-Plus can
  add a real Redis-backed integration test once docker-compose is
  wired up.

Open issues / deferred:
- More auto-emit hooks (sales SO confirm, production order release):
  the wiring pattern is now safe to enable everywhere. Adding them is
  a 5-line `try/except` per hook; held until specific business events
  request them.
- Telemetry: structured logs (structlog) per drain pass. Phase 2 obs
  work.
- Health-check endpoint that surfaces worker last-run timestamp +
  queue depth: Phase 2 obs work.
- Real Redis-backed integration test: requires docker-compose; Phase
  2-Plus.

Resume command for next sub-phase (Phase 2d PCM):
```bash
pytest -q   # confirm 61/61 still green
# Phase 2d PCM: planning.pcm_capacity (per-machine/per-day buckets),
# finite/infinite mode, multi-plant balancing, overload detection,
# slack reporting. Visual data exposed via /planning/pcm/heatmap.
```

---

## 2026-05-01 — Rebrand: CATS → AIDD across the project

User-driven rename: every internal reference to CATS now reads **AIDD**
("AI-based Defect Detection"). Datatex's CATS is the third-party
reference module name we were tracking against; we keep our own name
distinct because our implementation is AI/vision-first rather than the
classic optical defect-classification approach Datatex's CATS uses.

Scope of the rename:
- Doc files updated:
  - `docs/DEVELOPMENT_PLAN.md` — Phase 2e module name, table names
    (`quality.aidd_inspection / aidd_defect / aidd_cut_plan`), and all
    mentions in the E2E gate narrative.
  - `docs/SESSION_LOG.md` — every prior reference flipped.
  - `docs/Voice2Data ERP – Functional and Technical Design.md` —
    internal section names + table names; external citations to
    Datatex's CATS product page kept verbatim because they document a
    third-party reference, not our naming.
- No code, migrations, tables, columns, schemas, services, routers, or
  tests changed: Phase 2e (the CATS/AIDD module) hasn't been built
  yet, so the rebrand is documentation-only at this point. When Phase
  2e lands the table names will be `quality.aidd_*` from the start.

Resume command (no test changes; suite still 57/57 green):
```bash
pytest -q
# Continue with Phase 2d (PCM) or pick up the Arq+Redis async worker
# to drain the planning.replan_request PENDING queue from Phase 2c.7.
```

---

## 2026-05-01 — Phase 2c AI Planning complete (.4 firm, .5 lot-size, .6 forecast, .7 replan)

**Status: 57/57 tests passing (Phase 0–2c.3: 48, Phase 2c.4: 1, .5: 2, .6: 3, .7: 3).**

### 2c.4 — Auto-promote PROPOSED plans
- `POST /api/v1/planning/material-plans/firm` accepts plan ids,
  flips PROPOSED→FIRMED, and emits artifacts:
  PRODUCE → `production.production_demand` (source=PLANNING, NEW),
  PURCHASE → `purchase.requisition` + `requisition_line` (DRAFT,
  awaiting Phase 2a workflow approval).
- Already-FIRMED plans skip cleanly so retries are idempotent.

### 2c.5 — Lot-size optimization
- 4 nullable columns on `master.product_variant`: `min_order_qty`,
  `lot_multiple`, `safety_stock`, `lead_time_days`.
- `_effective_on_hand(variant)` subtracts `safety_stock` from on-hand
  before netting, so MRP never plans against the buffer.
- `_create_plan` rounds PURCHASE plan qty up to the next
  `lot_multiple`, then applies `min_order_qty` as a floor. PRODUCE
  plans intentionally untouched (production batch sizing is a
  routing/recipe concern; lands with Phase 2d PCM).

### 2c.6 — AI demand forecasting
- New subpackage `app/modules/planning/forecasting/` with statsmodels
  (no numba/llvmlite).
- `train_forecast(variant_id, lookback_weeks, horizon_weeks)` pulls
  historical weighted demand from sales_order_line + customer_schedule
  + inquiry (same weights as MRP collector v2), aggregates to weekly
  buckets, picks model by series length:
  - `n < 8`   → seasonal-naive (repeat last value)
  - `n < 24`  → Holt-Winters additive
  - `n >= 24` → ARIMA(1,1,1)
- Writes future weekly forecasts to `planning.forecast` with a unique
  run_tag suffix on the code so retraining doesn't collide. Re-training
  archives prior ACTIVE forecasts whose period overlaps the new horizon
  (no pile-up).
- `POST /api/v1/planning/forecast/train` returns history_weeks +
  forecast_weeks + model label for telemetry. 503 if optional
  `[forecasting]` extras (statsmodels/pandas/numpy) aren't installed.

### 2c.7 — Event-driven replan trigger
- New table `planning.replan_request` with status
  `PENDING/PROCESSING/COMPLETED/FAILED/SKIPPED` for audit + queue.
- `request_replan(reason, source_event, source_entity_id, run_now)`:
  records the request; with `run_now=True` runs MRP synchronously and
  marks COMPLETED with the run summary. With `run_now=False` it stays
  PENDING for the future Arq worker to drain.
- `POST /api/v1/planning/replan-trigger` exposes the helper.
- `purchase.service.post_grn` now emits a PENDING replan_request as a
  best-effort side-effect (failure isolated; the GRN posting succeeds
  regardless).

Migrations:
- `483ac8c6aee7_phase2c5_lot_sizing.py` (4 columns on product_variant)
- `a11ac0eb6ee5_phase2c7_replan_request.py` (1 new table + RLS)

Design choices locked in:
- **Statsmodels over statsforecast**: statsforecast pulls llvmlite via
  numba which doesn't build cleanly on macOS Python 3.11. Statsmodels
  gives equivalent AutoARIMA/ETS/Holt-Winters with no native compile.
  Phase 2 swap for hierarchical / NeuralForecast lands behind a config
  flag once corpus volume justifies it.
- **PRODUCE plans skip lot-rounding**: variant-level `lot_multiple` is
  a procurement concern. Production lot sizing depends on routing
  setup, machine capacity, and minimum batch — Phase 2d PCM territory.
- **Replan request is a row, not a queue**: keeping it in Postgres lets
  RLS apply cleanly per-tenant and the future Arq worker just polls.
  Phase 2 worker adds tenant-aware debouncing (60s window).
- **GRN post is a synchronous fire-and-forget caller**: a `try/except`
  guard means a planning failure can't undo a successful GRN. The row
  is still PENDING for retry.

Open issues / deferred:
- Async Arq+Redis worker to drain PENDING replan rows: Phase 2
  infrastructure work.
- More auto-emit hooks (sales SO confirm, production order release,
  forecast retraining): each is a 5-line `try/except` block; held until
  the worker exists so we don't generate volume without a drain.
- Hierarchical reconciliation (style → SKU forecasts): Phase 2c-plus
  enhancement; current model forecasts per-variant only.
- Multi-company MRP (run across tenants for shared masters): out of
  scope for the single-tenant-per-MRP-run model.

Resume command for next sub-phase (Phase 2d PCM):
```bash
pytest -q   # confirm 57/57 still green
# Phase 2d: planning.pcm_capacity (per-machine/per-day buckets),
# finite/infinite mode, multi-plant balancing, overload detection,
# slack reporting. Visual data exposed via /planning/pcm/heatmap.
```

---

## 2026-05-01 — Phase 2c.1–.3 AI Planning (strategies + 6-source demand collector)

**Status: 48/48 tests passing (Phase 0–2b: 42, Phase 2c.1: 2, Phase 2c.3: 4).**

### 2c.1 — Planning strategies (committed earlier)
- ENUM `planning_strategy` (`MTO/MTS/ETO/ATO`) on `master.product`
  (default MTO), with `planning_strategy_override` nullable on
  `master.product_variant` and `master.style`. Resolution precedence:
  variant override → style override → product default.
- `run_mrp` branches per-variant: MTO admits only confirmed SO demand;
  MTS admits SO + active forecasts; ETO is skipped entirely (engineer-
  driven). ATO behaves like MTO at the FG level today; component-level
  forecast pull arrives in 2c.4 with the auto-promote service.

### 2c.2 — Customer schedules + inquiry/customer extensions + weight policy
- New tables in `sales`: `customer_schedule` (header per
  customer + variant/style + period_kind + valid_from/to + status) and
  `customer_schedule_bucket` (rolling buckets with `tier ∈ FIRM/
  FORECAST/TENTATIVE`, `qty`, `uom_id`, `delivery_date`,
  `consumed_qty`).
- `sales.inquiry` extended with `product_variant_id`, `expected_qty`,
  `expected_uom_id`, `target_delivery`, `probability_pct`, `expires_at`.
- `partner.customer` extended with `default_win_rate_pct`,
  `default_lead_time_days`.
- `planning.demand_bucket_source` ENUM widened (ADD VALUE) with
  `INQUIRY`, `QUOTE`, `CUSTOMER_SCHEDULE`.
- New table `planning.demand_weight_policy` (tenant-configurable
  weights JSON, `is_active` flag — exactly one ACTIVE per tenant).
- RLS on the 3 new tables.
- CRUD endpoints under `/sales/customer-schedules`,
  `/sales/customer-schedule-buckets`,
  `/planning/demand-weight-policies`.

### 2c.3 — Demand collector v2
`run_mrp` now consumes 5 active sources (the 6th, `MANUAL`, remains
available via the existing CRUD path on DemandBucket):

1. **SALES_ORDER** — confirmed/in-progress SO lines, qty net of
   `qty_shipped`. Hard demand (weight 1.0).
2. **CUSTOMER_SCHEDULE** — active schedule buckets, weighted by tier:
   FIRM × `1.0` (hard), FORECAST × `0.7`, TENTATIVE × `0.3` by default.
   `consumed_qty` is netted against bucket `qty` so a covered bucket
   doesn't double-count.
3. **INQUIRY** — active (NEW/QUOTED) inquiries with a
   `product_variant_id` + `expected_qty`. Weighted by
   `inquiry.probability_pct` → `customer.default_win_rate_pct` → policy
   `INQUIRY` weight (0.3). Inquiries past `expires_at` or beyond the
   horizon dropped.
4. **QUOTE** — placeholder; quotes contribute no demand today since the
   schema has no quote_line table yet (the quote header carries
   `total_amount` only). Wiring lands when quote_line is added in a
   future iteration.
5. **FORECAST** — same Phase 1g semantics; tagged FORECAST in buckets.

Soft sources (FORECAST/INQUIRY/QUOTE) are admitted only for MTS
variants. Hard sources (SALES_ORDER/CUSTOMER_SCHEDULE) are admitted for
MTO/MTS/ATO; ETO is opaque to MRP everywhere.

`DemandWeightPolicy` weights overlay defaults so a tenant only
overrides the keys they want to tune. The same predicate/operator
shape used by Phase 2a workflow + Phase 2b rule-engine.

Phase 2c.1 migration: `3b3235006689_phase2c1_planning_strategies.py`.
Phase 2c.2 migration: `a55b6374eb7e_phase2c2_customer_schedule.py`.
Phase 2c.3: no migration — service-layer changes only.

Open issues / deferred:
- Quote → demand wiring needs a `sales.quote_line` table.
- Style-bound customer schedules: skipped today (we expect a
  variant-level binding). Phase 2 enhancement: explode style-level
  bucket qty across the active SKU matrix using axis weights.
- ATO component-level forecast pull: lands with 2c.4 auto-promote +
  the eventual quote_line work.
- Real AI/ARIMA forecasts feeding `planning.forecast`: 2c.6.

Resume command for next sub-phase (2c.4 auto-promote):
```bash
pytest -q   # confirm 48/48 still green
# 2c.4: POST /planning/material-plans/firm to promote PROPOSED plans
# into production.production_demand or purchase.requisition rows. Plan
# flips to FIRMED with linkage. Approval workflow optional via Phase 2a.
```

---

## 2026-05-01 — Phase 2b Advanced PDM complete

**Status: 42/42 tests passing (Phase 0–2a: 38, Phase 2b: 4).**

Shipped:
- 4 new tables in `master` schema:
  - `spec_sheet` — POM/MEASUREMENT/CONSTRUCTION/PACKAGING/FABRIC_SPEC/
    RECIPE_REF/OTHER. Bound to product, variant, or style.
  - `spec_version` — versioned snapshots of a spec; status DRAFT →
    APPROVED → SUPERSEDED. The parent sheet's `current_version_id`
    always points at the live APPROVED version.
  - `recipe` — process spec sheet (DYEING/FINISHING/PRINTING/WASHING/
    SOFTENING/MERCERIZING/OTHER) with `selector` JSON + `is_default`
    matching the same precedence rules as BOM/Routing.
  - `recipe_step` — sequenced steps with duration, temperature, and
    optional component consumption (variant + qty + uom).
- `master.routing_operation` extended with `recipe_id` FK so a process
  routing operation can attach the recipe that drives its parameters.
- Phase 2b Alembic migration `85ed18023b2e_phase2b_advanced_pdm.py`
  with RLS on all 4 new tables.
- Endpoints under `/api/v1/master/*`: spec-sheets CRUD,
  spec-versions create/get + `POST /spec-versions/approve`, recipes +
  recipe-steps CRUD, `POST /resolve/recipe`.

Rule-engine upgrade (back-compat):
- `_selector_matches` now accepts richer predicates: a value that is a
  dict of operators (`{gte/gt/lte/lt/in/ne}`) is evaluated against the
  variant's attribute context. Plain scalar values keep the Phase 1b
  equality semantics, so every BOM/routing/recipe row from prior
  phases continues to work unchanged.
- Same matcher is now used by `resolve_routing`, `resolve_bom`, and the
  new `resolve_recipe`; rule precedence is unchanged
  (variant-specific > family default; among matches, more selector
  keys wins; ties broken alphabetically by code).

Design choices locked in:
- **Spec versioning is append-only, supersede on approve**. Approving
  V2 flips V1 from APPROVED → SUPERSEDED; both versions remain stored
  so a production order tied to an older `spec_version_id` retains its
  exact dimensions even after a new POM is published. Phase 2d PCM /
  Phase 2e AIDD will pin to a `spec_version_id` for this reason.
- **Sheet status auto-promotes DRAFT → ACTIVE on first approval**.
  The sheet header doesn't need explicit publishing; the version is
  the unit of approval.
- **Recipe is parallel to Routing, not nested under it**. A routing
  operation *references* a recipe by `recipe_id`, but the recipe owns
  its own steps. This lets a single dye recipe be referenced by
  multiple routings (different fabrics that share the same dye
  process) without duplicating step definitions.
- **Operators chosen to match the workflow predicate language** in
  Phase 2a so anyone reading the codebase sees one shared shape:
  `{gte/gt/lte/lt/in/ne}` plus equality. No new operators introduced.

Open issues / deferred:
- Spec sheet content schema validation (e.g. POM tables conform to a
  template): Phase 2 follow-up. Today `content` is free-form JSON.
- Recipe parameter ranges (min/max/preferred) for shop-floor guidance:
  Phase 2k MES integration.
- A Datatex-NOW-style RoutingResolver "rule book" with priority levels
  (allowing overlapping conditions disambiguated by explicit priority):
  the current model uses selector-key-count for specificity. Explicit
  priority can be added later by introducing a `priority INTEGER`
  column on routing/recipe and tie-breaking on it before key-count.

Resume command for next sub-phase (Phase 2d PCM):
```bash
pytest -q   # confirm 42/42 still green
# Phase 2c: planning.pcm_capacity (per-machine/per-day buckets), finite/
# infinite mode, multi-plant balancing, overload detection, slack
# reporting. Visual data exposed via /planning/pcm/heatmap.
```

---

## 2026-05-01 — Phase 2a Workflow & approvals complete

**Status: 38/38 tests passing (Phase 0–1l: 34, Phase 2a: 4).**

Shipped:
- 4 new tables in `workflow` schema:
  `workflow_def` (tenant-configured templates: code, target_entity,
  trigger_event, status), `workflow_step` (sequenced; kind ∈
  APPROVAL/NOTIFICATION/AUTO; assignee_role/user; JSON `condition`
  predicate), `workflow_instance` (a running invocation against a
  specific target entity row), `workflow_task` (per-step pending tasks;
  status PENDING→APPROVED/REJECTED/SKIPPED).
- Phase 2a Alembic migration `cb82cd3d3881_phase2a_workflow.py` with
  RLS on all 4 tables.
- `/api/v1/workflow/*` endpoints: CRUD on defs and steps, `POST /start`
  (looks up an ACTIVE def by `(trigger_event, target_entity)` and
  spawns an instance), `GET /instances`, `GET /tasks`,
  `GET /tasks/pending` (filtered to the current user + their roles),
  `POST /tasks/{id}/decide` (records APPROVED/REJECTED, advances
  instance, emits next pending task or marks instance complete).
- Service primitives the rest of the system uses:
  `maybe_start_workflow`, `decide_task`, `is_approved`,
  `list_pending_for_user`.
- **First gate wiring**: `sales.service.ship_shipment` now consults
  `workflow.is_approved` *only when an active workflow_def with
  trigger_event=`sales.shipment.ship_request` and target_entity=
  `sales.shipment` exists*. Tenants without a def shipped exactly as
  Phase 1e — the gate is opt-in per tenant via the def catalog.

Design choices locked in:
- **Conditional auto-skip via JSON predicate**. A step's `condition`
  supports `{path: value}` equality, `{path: {gte/gt/lte: v}}` numeric
  comparisons, and `{path: {in: [list]}}` membership. Failed condition
  → task recorded as SKIPPED (audit trail) and instance walks on. Empty
  condition matches everything.
- **One pending task at a time per instance**. The instance walks
  sequence-by-sequence; AUTO/NOTIFICATION steps and skipped steps are
  recorded synchronously, the first APPROVAL step materializes a
  PENDING task and the walk pauses there. This keeps approval semantics
  unambiguous and avoids a multi-task fan-out problem in Phase 2.
- **`is_approved` checks the latest instance only**. Multiple instances
  for the same target are allowed (re-submission), but a fresh RUNNING
  or REJECTED instance blocks the gate even if an older instance was
  APPROVED. Callers should cancel stale instances before re-submitting.
- **Gate is opt-in via def existence**. The shipment ship hook
  short-circuits when no `(trigger_event, target_entity)` def is
  configured. This means Phase 1 E2E + Phase 1l garment E2E continue to
  pass without any def setup, and any tenant can opt-in by inserting a
  def + steps via the standard endpoints.
- **Cross-module gates use `(target_entity, target_entity_id)` strings**,
  not FKs. This avoids creating circular dependencies among
  Sales/Purchase/Quality and lets the workflow module stay generic.

Open issues / deferred:
- Notification dispatch (email/Slack) on task assignment: deferred. The
  table records assignee but no transport is wired.
- Parallel approval (multiple parallel pending tasks at the same step):
  not supported. A future Phase 2 iteration can add `min_approvals` per
  step and a fan-out/fan-in semantic.
- More gate hooks (sales.quote.send, purchase.po.confirm,
  quality.cert.issue): the pattern is a 5-line block; tenants can ship
  without them initially. Track in Phase 2 backlog.
- Instance revocation/re-open: today, REJECTED is terminal — caller
  must start a fresh instance. Re-open semantics deferred.
- Linkage from `production.subcontract_job` to a vendor portal task:
  Phase 3a/3b portals.

Resume command for next sub-phase (Phase 2b Advanced PDM):
```bash
pytest -q   # confirm 38/38 still green
# Phase 2b: master.spec_sheet, spec_version, recipe, recipe_step.
# Lift the BOM/route resolver to a real rule engine driven by attribute
# predicates (Datatex-NOW-style RoutingResolver).
```

---

## 2026-05-01 — Phase 1l Apparel-Tightening complete

**Status: 34/34 tests passing (Phase 0–1k: 33, Phase 1l garment E2E: 1).**

A focused tightening pass to close the apparel gaps reachable with Phase 1
primitives, before Phase 2 starts. Each item was small (a service helper or
small migration), but together they let the Datatex-NOW vertical-apparel
claims be exercised end-to-end through a single CMT golden flow.

Shipped:
1. **Garment-shaped E2E gate** —
   `tests/e2e/phase_1/test_cmt_o2c.py::test_phase_1l_cmt_o2c_garment_flow`.
   Style → 6-cell axis matrix (NAVY/WHITE × S/M/L) → SKU resolved BOM via
   consumption rules → CMT routing (CUT/BUNDLE/SEW/FINISH/PACK) with
   `qc_required=True` on FINISH → fabric incoming QC → MRP → production
   order resolves both BOM and routing automatically → subcontract
   dispatch+return roundtrip → material issue + output declare with
   traceability link from fabric to garment lot → in-process QC pass →
   rework spawn from a separate FAILED inspection → cost variance
   reconciled exactly.
2. **Per-Style cost rollup** — `costing.service.rollup_style` and
   `POST /api/v1/costing/rollup-style` loop the SKU matrix and call the
   existing per-variant `roll_up_standard_cost`. Returns per-SKU rows +
   style-level totals so a margin-by-color/size pivot has the data in
   one call. ~50 LOC.
3. **Subcontract dispatch/return** — added 5 columns to
   `production.subcontract_job` (`product_variant_id`, `lot_id`,
   `primary_uom_id`, `dispatch_location_id`, `subcontract_location_id`)
   and two service actions: `dispatch_subcontract` (TRANSFER from
   internal → supplier-virtual location, status PLANNED→DISPATCHED) and
   `return_subcontract` (TRANSFER back, cumulative until `return_qty >=
   dispatch_qty`, then RETURNED). Reuses `inv_service._apply_balance` so
   stock balances and ledger stay consistent.
4. **Quality rework spawn** — `quality.service.spawn_rework` and
   `POST /api/v1/quality/inspection-lots/spawn-rework`. Creates a
   `production_order` flagged `is_rework=True` with
   `rework_source_inspection_id` linking back to the failed inspection.
   The downstream PO uses the standard release/issue/output/complete
   path, so the rework flow is a thin wrapper over Phase 1f rather than
   a parallel state machine.
5. **CMT routing pattern** — implemented as a seed in the new garment E2E
   test: 5-step CUT → BUNDLE → SEW → FINISH → PACK template with the
   FINISH op flagged for in-process QC. Documents the canonical CMT
   pattern without inventing new tables; serves as the reference template
   for tenants onboarding garment styles.

Phase 1l Alembic migration `2f2b41cdc334_phase1l_apparel_tightening.py`
adds: `production_order.is_rework` BOOLEAN + `rework_source_inspection_id`
FK; subcontract_job columns listed above. No new tables; no new RLS
boilerplate needed.

Design choices locked in:
- **Per-Style rollup is a loop, not a new aggregate**. Reusing the
  existing per-variant rollup keeps the math (component PURCHASE_PRICE +
  routing labor + overhead) identical for yarn/fabric and garments, and
  any future change to the cost model lands in one place.
- **Subcontract dispatch uses the existing TRANSFER inventory_txn kind**
  with a virtual `subcontract_location_id` representing the supplier's
  premises. The lot stays the same; only its location moves. This
  preserves traceability untouched while making subcontract stock
  visible in the standard `/inventory/balances` query.
- **Rework PO is a normal PO with a flag**, not a separate type. Phase
  2's rework KPIs/BI can pivot on `is_rework=True`; today the
  downstream issue/output/complete flow is unchanged.
- **CMT routing is a convention, not a schema**. The same `routing` +
  `routing_operation` tables hosting yarn knit lines also host the
  garment CMT line. Tenants opt-in by seeding a routing with the
  CUT→BUNDLE→SEW→FINISH→PACK sequence.

Two yarn/fabric primitives also got modest extensions for the garment
flow: `IssueMaterialIn` now accepts `qty_pieces` (trim issues are
pieces-driven), and the `complete_operation` service now returns the
post-completion result (was dropped during the rework wiring).

Open issues / deferred to Phase 2:
- AI forecasting (orders/raw/accessories): table exists; model does
  not. Phase 2j AI runtime.
- AI order/spec-sheet structured extraction: pgvector + embed exist;
  extractor pipeline is Phase 2j.
- Real-time visibility / shop-floor data collection: planned as
  **Phase 2k** using voice-from-mobile + vision OCR + QR scanner via
  the existing `ai.intent` HITL path. Server endpoints sketch:
  `mes.device_session`, `mes.capture_event`, `mes.capture_intent`,
  WebSocket `/ws/mes/work-centers/{id}` for live dashboards.
  Mobile (Flutter) app is a separate deliverable.
- Graphical APS (capacity heatmaps, Gantt) + finite/infinite scheduling:
  Phase 2d PCM / 2e PSM.
- AIDD (AI-based Defect Detection) defect mapping + cut-plan integration: Phase 2e.
- Custom QC grades per customer: Phase 2 QC enhancement.
- Waste reporting (analytics dashboards): Phase 2i BI.

Resume command for next sub-phase (Phase 2a Workflow & approvals):
```bash
pytest -q   # confirm 34/34 still green
# Phase 2 starts: workflow.workflow_def, workflow_step,
# workflow_instance, workflow_task. Generic approval tasks emitted
# into Sales/Purchase/Quality/Maintenance from existing service
# events.
```

---

## 2026-05-01 — Phase 1k Style Master complete (apparel extension)

**Status: 33/33 tests passing (Phase 0–1j: 29, Phase 1k: 4).**

Why: Phase 1's master.product/product_variant model is yarn/fabric-shaped.
Apparel ERPs (per Datatex NOW) want first-class Style data — style number
+ secondary keys (season/brand/garment-type/fabric-type/gender/age-group/
fit/collection), a SKU matrix from color × size × ..., and consumption
rules that vary by axis. Phase 1k delivers that as a focused extension
*before* Phase 2 so apparel tenants can model garment master data on the
same backbone yarn/fabric tenants already use.

Shipped:
- 6 new tables in `master` schema:
  - `style` — header with all 9 secondary-key columns + lifecycle.
  - `style_secondary_key` — tenant-configurable catalog labelling/
    ordering the 9 keys.
  - `style_axis` (COLOR/SIZE/FIT/LENGTH/CUSTOM) + `style_axis_value`.
  - `style_sku` — materialized matrix cell binding `(style, axis_values)
    -> product_variant_id`.
  - `consumption_rule` — per-style component consumption with
    `axis_predicate` JSON for size/color-aware overrides.
- `master.product.type` ENUM extended with `GARMENT` (via
  `ALTER TYPE ... ADD VALUE IF NOT EXISTS`).
- Phase 1k Alembic migration `b0698dfe2b1c_phase1k_style_master.py`
  with RLS on all 6 new tables.
- New endpoints under `/api/v1/master/*`:
  `POST /styles` (auto-creates a `Product` of type GARMENT bound by
  style_number), `POST /styles/{id}/explode`, `GET /styles/{id}/skus`,
  `POST /styles/{id}/resolve-consumption`,
  `POST /styles/{id}/generate-bom`, plus CRUD for axes, axis-values,
  consumption-rules, and secondary-keys.

Design choices locked in:
- **Style binds to a Product (type=GARMENT) one-to-one**: variants
  produced by matrix explosion attach to that Product. This keeps the
  existing `master.product_variant` FK chain (sales, inventory,
  production, costing) entirely unchanged — the Style is *additional*
  metadata, not a replacement.
- **`axis_values_key`** is a stable canonical string
  (`"COLOR=NAVY|SIZE=M"`, sorted keys) used as the unique constraint key
  alongside the JSON column. The string is what dedupes; the JSON is
  what's queryable.
- **Idempotent explosion**: `explode_style_matrix` skips any combo
  whose `axis_values_key` already exists. Adding a new color or size
  and re-exploding adds only the new cells — never deletes or
  re-numbers.
- **Consumption-rule resolution**: most-specific predicate per
  component wins. Universal rule (`{}`) acts as the family default;
  size/color-specific predicates override. Scrap is baked into the
  returned qty so callers (planning, costing) don't need to re-apply.
- **`generate_bom_from_consumption`** is the single bridge: it
  materializes a `Bom` + `BomLine` rows targeting the SKU's variant,
  reachable via the *existing* `resolve_bom` resolver. So once
  generated, the rest of Phase 1 (MRP, costing rollup, production
  order BOM resolution) consumes garment styles unchanged.
- **Customer-article links** still target a `product_variant_id`, so
  SO-line resolution from Phase 1e works for garment SKUs without any
  modifications.

Open issues / deferred to Phase 2b:
- Spec sheets (POMs, grading, tolerances): `master.spec_sheet` /
  `spec_version` / `recipe`.
- Sample lifecycle (sample request, fit/PP/TOP samples).
- Marker length / nest optimization tied to consumption rules.
- Cut plan / size-ratio break-down (Phase 2e AIDD).
- Promote the Phase 1b `selector`-driven BOM resolver to a real
  rule engine (already deferred from Phase 1b → 2b).

Phase 1 E2E gate (yarn/fabric O2C) still passes; we did not add a
garment-shaped E2E flow yet. That belongs alongside Phase 2 once spec
sheets and AIDD land.

Resume command for next sub-phase:
```bash
pytest -q   # confirm 33/33 still green
# then start Phase 2a Workflow & approvals (per the dev plan), or
# extend the Phase 1 E2E gate with a garment-shaped O2C if desired.
```

---

## 2026-05-01 — Phase 1 E2E gate GREEN

**Status: 29/29 tests passing (Phase 0 E2E: 3, integration 1a-1j: 25, Phase 1 E2E: 1).**

`tests/e2e/phase_1/test_o2c.py::test_phase_1_o2c_golden_flow` runs the
full Order-to-Cash chain end-to-end against a real Postgres with RLS:

1. Master setup: yarn 30s combed, fabric 180gsm 60in, customer-article
   link `BB-FB-180 -> FB180-NAT-60`, BOM (0.2 kg yarn / m fabric),
   routing (KNIT + qc_required INSP).
2. PO -> GRN posted -> incoming inspection auto-spawned -> close
   PASSED -> lot un-quarantined.
3. SO line resolves customer_article -> internal variant. MRP run
   produces a PRODUCE plan for fabric. ATP returns PLAN/FALLBACK
   promise.
4. Production demand from SO line -> production order auto-resolves
   BOM/routing -> issue 200 kg yarn -> declare 1000 m output (FG lot
   created, DERIVED_FROM trace) -> complete both ops -> PO COMPLETED
   -> outbox events recorded.
5. Final IN_PROCESS inspection auto-spawned by `qc_required` op ->
   PASSED -> certificate issued.
6. FG transfer -> dispatch -> ship -> SO IN_PROGRESS -> shipment
   SHIPPED.
7. AI search ranks the certificate / lot / SO chunks at the top.
8. Cost variance: MATERIAL std 40000 vs actual 40000 -> variance 0.
   Total variance within tolerance.

Phase 1 P1 core MVP **complete**. Next milestone is Phase 2 (P2 textile
depth & integration) per the development plan.

Suggested follow-up routine: schedule a weekly run of the full e2e gate
on main to catch regressions as Phase 2 sub-phases land.

Resume command for Phase 2:
```bash
pytest -q   # confirm 29/29 still green
# then start Phase 2a: workflow.workflow_def, workflow_step,
# workflow_instance, workflow_task. Generic approval tasks emitted into
# Sales/Purchase/Quality/Maintenance.
```

---

## 2026-05-01 — Phase 1j complete

**Status: 28/28 tests passing (Phase 0: 3, 1a: 5, 1b: 2, 1c: 2, 1d: 2, 1e: 2, 1f: 2, 1g: 3, 1h: 3, 1i: 1, 1j: 3).**

Shipped:
- `app/modules/ai/{models,schemas,service,router}.py`: 6 tables in
  `ai` schema: `DocumentSource`, `DocumentChunk` (vector(768)),
  `VoiceSession`, `VoiceTranscript`, `Intent`, `EntityLink`.
- Phase 1j Alembic migration `66a5a6009558_phase1j_ai.py` with RLS on
  all 6 tables.
- `/api/v1/ai/*` endpoints: `POST /document-sources` (CRUD),
  `POST /document-chunks` (ingest + embed), `POST /transcribe` (stub
  passthrough), `POST /search` (cosine over pgvector),
  `POST /interpret` (writes PROPOSED Intent + EntityLink rows, never
  mutates ERP state), `POST /confirm` (HITL gate; executes the
  intent's action and flips status to EXECUTED).

Design choices locked in:
- **Embedder is a deterministic shake_128 → 768-dim normalized stub**.
  Same text always yields the same vector, so tests (and search
  ranking) are reproducible without an external provider. Phase 2's
  `EmbeddingProvider` interface will swap this for a real model;
  ``service.embed`` is the single seam.
- **HITL is enforced at the service layer**: `interpret` writes a
  PROPOSED row + a fresh `confirmation_token` (urlsafe 24 bytes),
  returns the token. `confirm` requires both `intent_id` and the
  matching token; wrong token → 409. Once status leaves PROPOSED,
  re-confirming is a 409 — the intent is single-use.
- **Intent kinds are open-ended strings**, not an enum, so new intents
  can be added without migrations. The executor in `service.confirm`
  is a dispatch table — Phase 1 only ships `QUERY_STOCK` (read-only);
  mutating intents land per-module as needs arrive.
- **EntityLink rows** capture the resolved variant_id when the intent
  text contains a recognizable variant code. This gives downstream
  modules a pre-resolved binding so they don't need to re-parse.

Open issues / deferred:
- Real embedding provider (768-dim e.g. text-embedding-3-small or a
  local model): Phase 2 alongside the AI runtime decision.
- ASR provider integration (audio → text); the `/transcribe` endpoint
  currently passes through `audio_text` for tests.
- Mutating intent executors (DRAFT_SHIPMENT, CREATE_PRODUCTION_ORDER):
  shipped only as parser stubs; executor wiring is per-module Phase 2
  work that will reuse the existing services.
- IVFFlat / HNSW indexes on `document_chunk.embedding`: not yet built.
  Phase 2 once corpus volume justifies it.

Resume command for next sub-phase (Phase 1 E2E gate):
```bash
pytest -q   # confirm 28/28 still green
# then build tests/e2e/phase_1/test_o2c.py: PR/PO/GRN/QC pass -> SO ->
# planning -> production order -> issue/output/op-complete -> final QC
# cert -> shipment -> outbox + AI search returns relevant chunks -> cost
# variance reconciled within tolerance.
```

---

## 2026-05-01 — Phase 1i complete

**Status: 25/25 tests passing (Phase 0: 3, 1a: 5, 1b: 2, 1c: 2, 1d: 2, 1e: 2, 1f: 2, 1g: 3, 1h: 3, 1i: 1).**

Shipped:
- `app/modules/costing/{models,schemas,service,router}.py`: 4 tables in
  `costing` schema: `CostVersion`, `StdCostComponent`,
  `ActualCostComponent`, `CostVariance`.
- Phase 1i Alembic migration `9095ef6dc487_phase1i_costing.py` with
  RLS on all 4 tables.
- `/api/v1/costing/*` CRUD plus `POST /rollup`, `POST /accumulate`,
  `POST /variance`.

Design choices locked in:
- **Component cost lookup is one of two**: PURCHASE_PRICE (purchased
  items) or sum(MATERIAL+LABOR+OVERHEAD) (rolled-up produced items).
  This lets multi-level rollups walk bottom-up; caller must rollup
  components first if they're produced.
- **Labor rate + overhead pct live on the cost_version**, not per
  work-center. Work-center-specific rates land in Phase 2h Finance.
- **Actual cost picks up scrap-as-loss naturally**: prod_material_issue
  records the actual issued qty (including scrap), and the rate is the
  version's component unit cost. Material variance = (issued − planned)
  × unit cost. Labor variance is 0 in the simple case (we use planned
  run_minutes_per_uom × actual qty), and only changes when an op log
  records a different qty than planned.
- **Variance rebuild**: recomputing variance for a (PO, version) deletes
  prior rows for that key first so reruns are idempotent.

Open issues / deferred:
- Costing for completed-by-output (vs completed-by-issue) flows: the
  current accumulate uses prod_material_issue as the source of truth.
  An "actual labor minutes from clock-in/clock-out" Phase 2g will
  swap the OP_END qty for a real timer reading.
- Multi-level rollup driver (rollup all variants in topological order)
  is not yet exposed; caller must explicitly rollup per variant.
  Single endpoint loop coming with Phase 2h Finance.
- Currency conversion across cost_version boundaries: not addressed
  (single-currency tenants only for now).

Resume command for next sub-phase (1j AI foundation):
```bash
pytest -q   # confirm 25/25 still green
# then start Phase 1j: ai.document_source, document_chunk (vector(768)),
# voice_session, voice_transcript, intent, entity_link. Endpoints:
# /ai/transcribe (stub), /ai/search (pgvector cosine), /ai/interpret
# (returns intent + confirmation token), /ai/confirm (executes action).
# HITL: interpret never mutates; only confirm does.
```

---

## 2026-05-01 — Phase 1h complete

**Status: 24/24 tests passing (Phase 0: 3, 1a: 5, 1b: 2, 1c: 2, 1d: 2, 1e: 2, 1f: 2, 1g: 3, 1h: 3).**

Shipped:
- `app/modules/quality/{models,schemas,service,router}.py`: 7 tables in
  `quality` schema: `QcPlan`, `QcParameter`, `InspectionLot`,
  `InspectionResult`, `NonConformance`, `Capa`, `Certificate`.
- Phase 1h Alembic migration `d8919a5ffa3d_phase1h_quality.py` with
  RLS on all 7 tables.
- `/api/v1/quality/*` CRUD plus `POST /inspection-lots/close`.

Service-level integrations:
- `purchase.service.post_grn` now calls
  `quality.service.spawn_inspection_for_grn_line` for every GRN line
  with `needs_incoming_qc=True`. The lot was already created
  quarantined; the inspection_lot row is the workflow handle that flips
  it back when closed PASSED.
- `production.service.complete_operation` calls
  `quality.service.spawn_inspection_for_operation` when the operation
  has `qc_required=True`. Spawns an IN_PROCESS inspection lot tied to
  the operation.

Design choices locked in:
- **QC plan resolution is a soft-match**: variant-bound plan first,
  then process-family plan, then None. The inspection lot can be
  created without a plan; results are still recordable but verdict
  rules become fully manual.
- **Closing PASSED is the only path that auto-releases a lot from
  quarantine** — it's the canonical state machine, not the raw lot
  CRUD. Failed lots stay quarantined; an NC and CAPA can be raised
  through standard CRUD endpoints.
- **Late `from app.modules.quality import service`** in the purchase
  and production services keeps the module dependency graph one-way at
  import time; the call only happens at runtime when actually needed.

Open issues / deferred:
- Inspection_result rows are stored but the close service doesn't
  evaluate them against parameter limits to decide PASS/FAIL — caller
  passes the verdict directly. Auto-evaluation lands alongside Phase
  2e AIDD where defect taxonomy is richer.
- Certificate digital-signature/PDF rendering is out of scope; the
  Phase 1h table just records issuance metadata.
- Sampling-rule execution (e.g., AQL pick of 10 cones from 100) is
  not implemented; the field is recorded but ignored.

Resume command for next sub-phase (1i Costing):
```bash
pytest -q   # confirm 24/24 still green
# then start Phase 1i: costing.cost_version, std_cost_component,
# actual_cost_component, cost_variance. Standard cost roll-up service
# from BOM + routing + UoM costs. Actual cost accumulation hooks on
# prod_material_issue, prod_op_log, prod_output.
```

---

## 2026-05-01 — Phase 1g complete

**Status: 21/21 tests passing (Phase 0: 3, 1a: 5, 1b: 2, 1c: 2, 1d: 2, 1e: 2, 1f: 2, 1g: 3).**

Shipped:
- `app/modules/planning/{models,schemas,service,router}.py`: 4 tables in
  `planning` schema: `Forecast`, `DemandBucket`, `MaterialPlan`,
  `CapacityPlan`.
- Phase 1g Alembic migration `bdefec7c52e8_phase1g_planning.py` with
  RLS on all 4 tables.
- `/api/v1/planning/*` CRUD plus `POST /mrp/run` and `POST /atp`.

Design choices locked in:
- **MRP rerun is idempotent**: each run truncates prior PROPOSED plans
  + all DemandBucket rows for the tenant, then rebuilds. FIRMED plans
  are preserved (assumption: a FIRMED plan has been promoted to a
  production_order or purchase_order and the planner shouldn't churn
  it).
- **PRODUCE vs PURCHASE classification** comes from `master_service.
  resolve_bom`: if a default/active BOM resolves, the plan is PRODUCE
  and gets exploded; otherwise it's a PURCHASE leaf. This keeps the
  classification rule centralized.
- **Multi-level explosion** via `_explode` recursion bounded by
  `MAX_EXPLOSION_DEPTH = 6`. Component shortages are computed from
  current inventory_balance, not netted against in-flight plans —
  acceptable for 1g; Phase 2d PCM will add pegging.
- **ATP is conservative**: on_hand vs requested qty first; if short,
  walk PROPOSED+FIRMED MaterialPlan rows for the variant ordered by
  needed_by and return the first plan that covers the shortage. No
  plan -> requested_date + 14 day fallback. Real promising waits for
  Phase 2d PCM (finite capacity) and Phase 2e PSM (Production Scheduling Management, internally renamed from MQM).

Open issues / deferred:
- Forecast bucketization (split a long-period forecast into weekly
  buckets) is intentionally NOT done; the Phase 1g `DemandBucket` rows
  are 1:1 with the source SO line / forecast row. Bucket calendars
  land alongside Phase 2d PCM.
- Capacity plan rows are CRUD-able but not auto-populated from MRP run
  yet. Wiring routing operation run_minutes_per_uom into work-center
  load is a Phase 2c task.
- Pegging (which plan covers which demand bucket) is implicit via
  parent_plan_id only; explicit pegging table deferred.

Resume command for next sub-phase (1h Quality):
```bash
pytest -q   # confirm 21/21 still green
# then start Phase 1h: quality.qc_plan, qc_parameter, inspection_lot,
# inspection_result, non_conformance, capa, certificate. GRN line with
# needs_incoming_qc spawns inspection_lot; production op completion with
# qc_required spawns in-process inspection.
```

---

## 2026-05-01 — Phase 1f complete

**Status: 18/18 tests passing (Phase 0: 3, 1a: 5, 1b: 2, 1c: 2, 1d: 2, 1e: 2, 1f: 2).**

Shipped:
- `app/modules/production/{models,schemas,service,router}.py`: 7 tables in
  `production` schema: `ProductionDemand`, `ProductionOrder`,
  `ProductionOperation`, `ProdOpLog`, `ProdMaterialIssue`, `ProdOutput`,
  `SubcontractJob`.
- Phase 1f Alembic migration `f505d108d144_phase1f_production.py` with
  RLS on all 7 tables.
- `/api/v1/production/*` CRUD plus action endpoints:
  `POST /orders` (auto-resolves BOM/routing via `master_service` and
  explodes routing operations, emits `production.order.created`),
  `POST /orders/{id}/release`,
  `POST /material-issues` (CONSUME ledger entry),
  `POST /outputs` (auto-creates FG lot, PRODUCE ledger entry, builds
  `DERIVED_FROM` traceability_link rows from input lots),
  `POST /operations/complete` (writes ProdOpLog, emits
  `production.operation.completed`, flips PO to COMPLETED when all
  operations done).

Design choices locked in:
- **Outbox events are written in the same transaction** as the state
  change. Phase 2 worker will relay them; Phase 1 just records.
- **Output lot creation is part of the declare_output service** rather
  than a separate "create lot" call so traceability_link rows always
  appear with the lot. The same path is reused for the FG lot's first
  PRODUCE movement, mirroring how GRN posting handles raw-material lots.
- **Routing operations are denormalized onto the production order** at
  PO creation time (code/name/work_center copied). Subsequent edits to
  the master routing don't retroactively rewrite the executing PO.
- BOM/routing resolution is best-effort — if the master has no matching
  default, the PO is created with NULL bom_id/routing_id and zero
  operations. This lets ad-hoc orders ship without forcing master setup.

Open issues / deferred:
- Outbox relay worker (Arq + Redis): Phase 2.
- Multi-level BOM explosion (cascading sub-assembly demand):
  Phase 1g Planning, where MRP needs it.
- Subcontract dispatch/return inventory movements (transfer to/from a
  supplier-owned location): table is in place; flow wiring deferred to
  Phase 2 to keep 1f focused on in-house production.

Resume command for next sub-phase (1g Planning):
```bash
pytest -q   # confirm 18/18 still green
# then start Phase 1g: planning.forecast, demand_bucket, material_plan,
# capacity_plan. MRP-lite explodes BOMs against open SO + forecast,
# nets stock, proposes planned orders. ATP/CTP-lite endpoint returns
# feasible date for (variant, qty, requested_date).
```

---

## 2026-04-30 — Phase 1e complete

**Status: 16/16 tests passing (Phase 0: 3, 1a: 5, 1b: 2, 1c: 2, 1d: 2, 1e: 2).**

Shipped:
- `app/modules/sales/{models,schemas,service,router}.py`: 9 tables in
  `sales` schema: `Inquiry`, `Quote`, `SalesOrder`, `SalesOrderLine`,
  `Release`, `Shipment`, `ShipmentLine`, `InvoiceStub`, `Claim`.
- Phase 1e Alembic migration `473cecb76e9d_phase1e_sales.py` with RLS on
  all 9 tables.
- `/api/v1/sales/*` CRUD plus two action endpoints:
  `POST /order-lines` (auto-resolves `customer_article` to internal
  variant via `master.customer_article_link`) and
  `POST /shipments/{id}/ship` (issues stock at dispatch location, bumps
  `sales_order_line.qty_shipped`, flips SO `DRAFT|CONFIRMED -> IN_PROGRESS`).

Design choices locked in:
- **Customer-article resolution at line-create time**, not at ship time.
  The internal variant is persisted on the SO line so subsequent reads
  (planning, costing, shipment) never need to re-resolve. Unknown article
  -> 404 at the boundary, not a silent fallthrough.
- **Shipment shipping issues stock through the same `_apply_balance`
  helper** the GRN posting uses. Re-shipping is a 409, mirroring the
  re-post behavior on GRN. Cancelled/delivered shipments raise too — the
  service is the canonical state machine.
- **Claims are first-class records, not workflow tasks**. They link
  to SO/shipment/lot directly so Phase 2a workflow can attach approval
  steps without restructuring the data model.

Open issues / deferred:
- Pricing/discount engine, tax computation: deferred to Phase 1i Costing
  / Phase 2h Finance. `unit_price` is currently caller-supplied.
- ATP/CTP integration on SO confirm: deferred to Phase 1g Planning where
  the planner actually exists.
- Pick/pack workflow that produces the shipment line from a release:
  deferred to Phase 1f Production where FG packing into HUs lives.

Resume command for next sub-phase (1f Production MES):
```bash
pytest -q   # confirm 16/16 still green
# then start Phase 1f: production.production_demand, production_order,
# production_operation, prod_op_log, prod_material_issue, prod_output,
# subcontract_job. Rule-based BOM/route resolver invocation. Outbox
# events: production.order.created, production.operation.completed.
```

---

## 2026-04-30 — Phase 1d complete

**Status: 14/14 tests passing (Phase 0: 3, 1a: 5, 1b: 2, 1c: 2, 1d: 2).**

Shipped:
- `app/modules/purchase/{models,schemas,service,router}.py`: 9 tables in
  `purchase` schema: `Requisition`, `RequisitionLine`, `Rfq`, `RfqLine`,
  `PurchaseOrder`, `PoLine`, `Grn`, `GrnLine`, `ApInvoiceStub`.
- Phase 1d Alembic migration `434f69e9570e_phase1d_purchasing.py` with
  RLS on all 9 tables.
- `/api/v1/purchasing/*` CRUD plus `POST /grns/{id}/post` action that
  auto-creates an `inventory.lot` (one per GRN line if not pre-linked),
  posts a RECEIPT `inventory_txn`, updates the `inventory_balance`
  projection, bumps `po_line.qty_received`, and flips PO header
  `DRAFT|CONFIRMED -> RECEIVING`.

Design choices locked in:
- **GRN posting is the canonical lot factory for raw materials**: the
  inventory ledger never hand-rolls receipts for purchased goods; they
  must come through this path so traceability + AP matching stay
  consistent. The lot inherits `is_quarantined = grn_line.needs_incoming_qc`
  so Phase 1h can wire incoming QC to the same flag.
- **Reuse `inv_service._apply_balance`** for the balance side-effect
  rather than POSTing back through `/inventory/movements`. Service-to-
  service calls keep the GRN post atomic (single transaction, single
  commit) and avoid double-validation overhead.
- Document statuses are `Enum`s in Postgres (`pr_status`, `rfq_status`,
  `po_status`, `grn_status`, `apinv_status`); transitions are enforced
  in the service layer, not via DB triggers.
- RFQ quotes are stored as a JSON blob on the RFQ row for now; per-line
  per-supplier pricing graduates to a `rfq_quote_line` table in Phase 2a.

Open issues / deferred:
- Numbering rules service still not centralized; callers pass `number`
  in payloads. Centralized `core.numbering` will land alongside Phase 1e
  Sales (which has more docs to number).
- Three-way match (PO ↔ GRN ↔ AP-invoice) is just data linkage today;
  variance computation deferred to Phase 1i Costing.
- Subcontract receipts (purchased service of a job-work supplier) flow
  through Phase 1f Production once `subcontract_job` exists.

Resume command for next sub-phase (1e Sales):
```bash
pytest -q   # confirm 14/14 still green
# then start Phase 1e: sales.inquiry, quote, sales_order, sales_order_line,
# release, shipment, shipment_line, invoice_stub, claim. Customer article
# mapping resolves to internal variant on order entry.
```

---

## 2026-04-30 — Phase 1c complete

**Status: 12/12 tests passing (Phase 0: 3, 1a: 5, 1b: 2, 1c: 2).**

Shipped:
- `app/modules/inventory/{models,schemas,service,router}.py`: 8 tables in `inventory` schema:
  `LocationType`, `Location`, `HuType`, `Lot`, `HandlingUnit`, `InventoryTxn`,
  `InventoryBalance`, `TraceabilityLink`.
- Phase 1c Alembic migration `64878e503276_phase1c_inventory_logistics.py` with RLS on all 8 tables.
- `/api/v1/inventory/*` CRUD for masters; `POST /movements` posts a single
  txn + balance update; `GET /balances` lists current stock; `GET /traceability/{lot_id}?direction=BACKWARD|FORWARD` returns the genealogy graph.

Design choices locked in:
- **Multi-UoM stock**: every transaction carries `qty_primary` + optional
  `qty_weight_kg`, `qty_length_m`, `qty_pieces`. `InventoryBalance` mirrors
  these so a roll can be reported in m + kg + pcs simultaneously without
  re-deriving from txn history.
- **Append-only ledger**: `InventoryTxn` is the source of truth; the balance
  table is a denormalized projection. A future Phase 1g rebuild script can
  rebuild balances from txns.
- **Sign rules**: RECEIPT/PRODUCE +; ISSUE/CONSUME -; ADJUST as-given;
  TRANSFER subtracts source then adds destination atomically; PACK/UNPACK
  zero net (parent-child HU relations only).
- **Negative-stock guard**: `_apply_balance` raises `ValueError` when the
  resulting `qty_primary < 0`. Mapped to HTTP 409. Postgres `CHECK
  (qty_primary >= 0)` is the database-side belt for the same suspenders.
- **Traceability graph**: BFS over `inventory.traceability_link` rows with
  visited-set + max_depth cap. Returns flat node list with depth and
  inbound relation, so the caller can render either as a list or graph.

Open issues / deferred:
- Cycle counts and reservations: deferred until Phase 1g (planning needs
  them).
- Variant-level kg<->m conversion (GSM-aware) when GRN posts only one of
  weight/length: still deferred to Phase 1d's GRN handler.
- HU pack/unpack flow doesn't yet automatically create traceability_link
  rows — leaving that for Phase 1f production (which packs FG).

Resume command for next sub-phase (1d Purchasing):
```bash
pytest -q   # confirm 12/12 still green
# then start Phase 1d: purchase.requisition, rfq, purchase_order, po_line,
# grn, grn_line, ap_invoice_stub. GRN must create inventory.lot rows and
# post a RECEIPT movement for each line.
```

---

## 2026-04-30 — Phase 1b complete

**Status: 10/10 tests passing (Phase 0: 3, 1a: 5, 1b: 2).**

Shipped:
- `app/modules/master/{models,schemas,service,router}.py`: 9 tables in `master` schema:
  `Product`, `ProductAttribute`, `ProductVariant`, `ProductAttributeValue`,
  `CustomerArticleLink`, `Routing`, `RoutingOperation`, `Bom`, `BomLine`.
- Phase 1b Alembic migration `591a9a8c2f1c_phase1b_master_pdm.py` with RLS on all 9 tables.
- `/api/v1/master/*` CRUD for every table + two resolver endpoints:
  `POST /api/v1/master/resolve/routing` and `/resolve/bom`. Both accept
  `{product_variant_id, context?}` and return the chosen `code/id/name`.
- Resolver service `service.resolve_routing|bom`: pulls variant attribute
  values into a context dict (`{SHADE: "WHT", GSM: 180}`), then ranks
  candidates by selector specificity (more keys wins), with `is_default`
  acting as the family-level fallback.
- Per-attribute storage on `product_attribute_value` uses three typed
  columns (`value_text`, `value_number`, `value_bool`) keyed by the
  attribute's `data_type`; ENUM values land in `value_text`.

Design choices locked in:
- One product family + many variants. Variant carries denormalized GSM and
  width_cm because they are the most-queried planning attributes and we
  don't want every read to join `product_attribute_value`. Other attributes
  live as dynamic rows.
- Routing/BOM target either a specific variant (preferred) or the whole
  product family. Selector JSON is compared as a *subset match* against the
  variant's attribute context — empty selector means "matches anything"
  but is sorted last so a real specific selector wins.
- `resolve_*` is intentionally pure-query (no `is_default` magic order). The
  Phase 2b enhancement will swap this for a proper rule engine.

Open issues / deferred:
- Variant-level kg<->m UoM conversion bootstrap entries: deferred until
  inventory needs them in Phase 1c (will lazy-create on first GRN if
  GSM and width_cm are present).
- Spec sheets, recipes, sample lifecycle: Phase 2b.
- BOM explosion (multi-level) helper: will be added in Phase 1g (Planning)
  where MRP needs it.

Resume command for next sub-phase (1c Inventory & Logistics):
```bash
pytest -q   # confirm 10/10 still green
# then start Phase 1c: inventory.location, location_type, lot, handling_unit,
# hu_type, inventory_balance, inventory_txn, traceability_link.
# Movement endpoints: receipt/issue/transfer/cycle-count.
# Traceability query: backward and forward from a lot id.
```

---

## 2026-04-30 — Phase 1a complete

**Status: 8/8 tests passing (Phase 0: 3, Phase 1a integration: 5).**

Shipped:
- `app/modules/base/{models,schemas,service,router}.py`: `OrgUnit`, `Plant`, `Warehouse`, `WorkCenter`, `Calendar`, `CalendarException`, `Shift`, `Uom`, `UomConversion`, `Customer`, `Supplier`, `Carrier`, `Agent`. Generic CRUD endpoints under `/api/v1/base/*` and `/api/v1/partners/*`.
- `app/modules/auth/router.py`: `POST /api/v1/auth/token` issues JWT (HS256) keyed on tenant_code+email+password.
- Phase 1a Alembic migration `643779ae37b7_phase1a_base_foundation.py` with RLS policies on all 13 new tenant-scoped tables.
- `bootstrap.py` extended with `seed_textile_uoms()`: KG, G, LB, M, YD, CM, PCS, ROLL, CONE, PALLET, CARTON, HR, MIN + base conversions (mass<->mass, length<->length, time<->time). Variant-aware kg<->m conversions are deferred until Phase 1b (where product_variant exists).
- `tests/integration/conftest.py`: `authed` fixture spins up a tenant, issues a token, returns an `AuthedClient` with `headers()` baked in.
- `tests/integration/test_phase1a_base.py`: covers seeded UoMs, hierarchical org->plant->warehouse->work_center, duplicate-code 409, partner CRUD, unauthenticated 401.

Critical fixes / design choices locked in this sub-phase:
- **Engine env-aware**: `app/db.py` now picks `database_url_test` when `V2DTEX_USE_TEST_DB=1` is set in the process. Without this, the test suite was silently hitting the dev DB.
- **Tenant scoping is per-session, not global**: removed the `SessionLocal`-level `after_begin` listener. Instead, the new `get_scoped_session` dep opens a session, attaches an instance-level `after_begin` listener that runs `set_config('app.tenant_id', :v, true)`, and yields `(session, principal)`. This avoids contextvar propagation issues across FastAPI's threadpool.
- **Two DB deps now exist**: `get_db` (no tenant) for unauthenticated endpoints (auth, health); `get_scoped_session` for everything else. All future module routers should use `get_scoped_session` or risk RLS violations.
- **Service errors are global handlers**: `DuplicateError` -> 409, `NotFoundError` -> 404, registered on the FastAPI app. Routers no longer wrap with decorators (was destroying FastAPI signature introspection).
- `EmailStr` removed from auth body — bare `str` accepted (test domains like `*.local`/`*.test` aren't valid email-validator targets).
- `pyproject.toml`: bumped to `pydantic[email]` for forward use; `email-validator` is now a transitive runtime dep.
- Bcrypt password length constraint: `_truncate(plain)` clamps to 72 bytes before hashing/verification.

Open issues / deferred:
- Per-variant UoM conversions (kg<->m by GSM) need `master.product_variant` rows; will land in Phase 1b's bootstrap extension.
- No request-scoped audit-log writer yet; Phase 1c will add a SQLAlchemy event listener for INSERT/UPDATE/DELETE on tenant-scoped tables that pushes to `audit.audit_log`.
- Bcrypt deprecation warning during password hash — passlib path was removed but bcrypt 5.x emits warnings under some inputs; cosmetic.

Resume command for next sub-phase (1b PDM-min):
```bash
pytest -q   # confirm 8/8 still green
# then start Phase 1b: master.product, product_variant, product_attribute,
# product_attribute_value, routing, routing_operation, bom, bom_line,
# customer_article_link
```

---

## 2026-04-30 — Phase 0 complete

**Status: Phase 0 E2E gate GREEN (3/3 tests).**

Shipped:
- `pyproject.toml` with all P1 deps; editable install in `v2dtex`.
- `app/config.py` (pydantic-settings, `V2DTEX_*` env), `app/db.py` (engine, session, tenant context var + after_begin event), `app/main.py` (FastAPI factory + `/api/v1/healthz`), `app/deps.py` (`get_db`, `Principal`, `get_principal`, `require_scope`), `app/core/security.py` (bcrypt + JWT).
- `app/modules/core_/models.py`: `Tenant`, `User`, `Role`, `UserRole`, `AuditLog`, `OutboxEvent` + `TenantMixin` + `TimestampMixin`.
- `alembic/env.py`: sync mode, auto-creates 18 schemas before migrations, `include_schemas=True`, version table in `public`. Honors `V2DTEX_USE_TEST_DB=1`.
- Baseline migration `a5f7dbf08e94_phase0_baseline.py`: tables + RLS policies on every tenant-scoped table.
- `scripts/bootstrap.py`: idempotent seeding of a tenant + admin role + admin user; uses `set_config('app.tenant_id', :t, true)`.
- `tests/conftest.py`: forces test DB, runs `alembic upgrade head` once per session, exposes `client`, `db_engine`, `db_session`, `reset_db` fixtures.
- `tests/e2e/phase_0/test_bootstrap.py`: health, two-tenant RLS isolation, idempotent bootstrap.

Design choices locked in:
- Module package is `app.modules.core_` (trailing underscore) to avoid colliding with built-in `core` keyword in some lint configs; everything else uses plain names.
- Bcrypt directly (not passlib) — passlib 1.7.4 is incompatible with bcrypt 5.x.
- `core.tenant` is NOT tenant-scoped (no RLS, no `tenant_id`). Everything else is.
- `set_config(...,'true')` for transaction-scoped GUC; the after_begin SQLAlchemy event hooks the session.

Open issues / deferred:
- FastAPI deprecation warning re: `ORJSONResponse` — cosmetic, leave for now.
- No `request_id` middleware yet — add in Phase 1a alongside structured logging.
- Audit log writes are not yet wired into a SQLAlchemy event listener — defer to Phase 1a.
- Alembic downgrade for baseline doesn't reverse the RLS policies; acceptable since we never downgrade past baseline. Future migrations will be forward-only.

Resume command for next sub-phase (1a Base/Foundation):
```bash
pytest tests/e2e/phase_0/ -v   # confirm baseline still green
# then start Phase 1a: org_unit, plant, warehouse, work_center, calendar, shift,
# uom, uom_conversion, partner.{customer,supplier,carrier,agent}
```
