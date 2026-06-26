---
title: "V2D-MMI — User Guide"
subtitle: "Materials Management & Inventory · Stores, Scan, Voice, PO-OCR, Mobile"
date: 2026-05-17
---

# V2D-MMI · Stores & Inventory User Guide

This guide walks the operator (storekeeper, planner, controller)
through every page that landed in the unified Stores & Inventory
rollout — phases **MMI-A through MMI-I** plus the **MMI-UX1**
backlog fixes and the **MMI-MOBILE** Flutter shim. Each section
follows the same shape:

1. **What this is for** — the business problem the screen solves.
2. **Where it lives** — sidebar path + permission needed.
3. **What you'll see** — page-by-page UI walkthrough.
4. **Worked example** — concrete input, what the system does, the
   output you should expect.
5. **Edge cases & gotchas** — error messages and how to read them.

Throughout the guide, the working example is a small textile
mill running on the **DEMO** tenant. All screenshots and code
references map to the real endpoints; you can sanity-check any
result with the API responses noted in each section.

---

## 0. Logging in & navigating

Open the web console (default `http://localhost:5173`). Sign in
with your tenant code, email, and password.

The left sidebar groups every screen under one of the V2D suites:

* **V2D-PPQ** — Production, Planning, Quality, Masters
* **V2D-MMI** — *this guide* — Materials & Inventory
* **V2D-ANC** — Accounting & Controls
* **V2D-SNM** — Sales & Merchandising
* **V2D-AAI** — Analytics & AI
* **V2D-AID** — AI Defect Management (Loom-state QA)

Expand **V2D-MMI** to see the full Stores & Inventory navigation:

```
V2D-MMI
├── Masters
│   ├── Inventory                ← MMI-A + UX1 (+ New Lot / + New Location)
│   ├── Item categories          ← MMI-A schema, UX1 UI
│   ├── Suppliers                ← MMI-A + UX1 "Items" drawer (CSV import)
│   └── Reorder policies         ← MMI-A schema, UX1 UI
├── Transactions
│   ├── Purchase orders          ← MMI-I (PO Gemini OCR)
│   ├── Material requests        ← MMI-B
│   ├── Store issues             ← MMI-B
│   ├── Stock transfers          ← UX1 UI
│   ├── Stock counts             ← MMI-A schema, MMI-C workflow,
│   │                               UX1 reopen + variance posting
│   ├── Adjustments              ← MMI-D
│   └── Wastage                  ← MMI-D
└── Planning & Control
    ├── Reservations             ← MMI-E
    ├── BoM explosion            ← MMI-E
    ├── Valuation layers         ← MMI-F
    ├── Traceability             ← UX1 UI
    ├── Replenishment            ← MMI-G
    └── Scan & voice             ← MMI-H (web shell)
```

A second surface lives in the **Flutter mobile app**
(`mobile/`) — shop-floor operators run the same scan +
voice flows touch-first on a phone, with a sqflite-backed
offline outbox that drains via `/scan/batch` whenever
connectivity returns. See **§ MMI-MOBILE** below.

Every workflow page follows a common pattern:

* **List** with status filter chips at the top.
* **Action button** in the top-right opens a modal **create**
  dialog.
* Click **Open** on any row → a **drawer** with the document
  detail + status-aware transition buttons.
* Errors land in toasts; conflict errors (409 — illegal transition,
  insufficient stock, etc.) show the backend message verbatim so
  you know exactly which rule blocked the action.

---

# Phase MMI-A — Stores Foundation

Schema-only phase that lays down the masters and one document that
the rest of MMI builds on. After MMI-A the sidebar is fully
restructured: every store function has its own entry rather than
hiding behind a single "Inventory" tab.

## A.1 Item categories

**What it's for** — Group items into a hierarchy
(Raw → Yarn → 30s Cotton). Each category carries two policy
defaults that flow down to items that don't override:

* **Default issue mode** — `MANUAL` / `RESERVATION` / `BACKFLUSH`
* **Default rotation policy** — `FIFO` / `FEFO` / `MANUAL`

**Where it lives** — V2D-MMI · Masters · **Item categories**
(`/inventory/item-categories`).

**What you'll see** — a flat list (parent ID column shows the
hierarchy). The **Add** button opens a modal with code, name,
industry_domain (`textile` / `kitchen` / `common`), optional
parent, default issue mode, default rotation policy, and an
active flag.

### Worked example — Yarn category tree

**Input** — create a parent then a child:

```
Code: RAW           Name: Raw materials    Domain: textile
Code: RAW-YRN       Name: Yarn             Domain: textile    Parent: RAW
```

**What the system does**

* POSTs to `/api/v1/inventory/item-categories` twice.
* `code` is unique per tenant (you'll see a 409 on duplicate).
* `parent_id` cascades on delete: deleting RAW does **not**
  cascade-delete RAW-YRN (the FK is `ON DELETE SET NULL`), so
  RAW-YRN survives as an orphan.

**Output** — both rows appear in the table. RAW-YRN shows the
parent column populated. The hierarchy is read at runtime by
walking `parent_id` links.

### Gotcha

You can pick a category whose `industry_domain=kitchen` even if
your tenant is a textile mill — there's no enforcement. The
domain flag is **advisory** for downstream UI filtering only.

---

## A.2 Reorder policies

**What it's for** — Per-(item, location) replenishment targets.
The MMI-G engine reads these rows and emits replenishment
suggestions when stock drops below `min + safety`.

**Where it lives** — V2D-MMI · Masters · **Reorder policies**
(`/inventory/reorder-policies`).

**What you'll see** — table with one row per policy:

| Column | Meaning |
|---|---|
| Variant | The product variant under policy. |
| Location | The bin / store. `NULL` means tenant-wide. |
| Min qty | The lower trigger. |
| Max qty | The replenishment ceiling. Optional. |
| Reorder qty | Minimum batch size to suggest. |
| Safety stock | Buffer on top of min. |
| Lead-time days | Vendor / make lead time. |
| Replenishment type | `PURCHASE` / `TRANSFER` / `PRODUCTION`. |
| Active | Toggle. |

The unique constraint is `(tenant, variant, location)` — one
policy per pair, location-NULL counts as its own slot.

### Worked example — Yarn at the main store

**Input**

```
Variant: YRN-30s-V1
Location: MAIN-STORE-BIN-A
Min qty: 100      Max qty: 500
Reorder qty: 100  Safety stock: 20
Lead-time days: 14
Replenishment type: PURCHASE
```

**What the system does**

* Inserts the row.
* `trigger_qty` is **not stored** — it's computed by the engine
  as `min + safety` (here 120).
* The variant + location pair is unique; saving the same key
  twice returns 409.

**Output** — the row appears in the list. Nothing else happens
yet; the MMI-G engine consumes this row when you run a
replenishment refresh.

---

## A.3 Stock counts (CRUD only — workflow ships in MMI-C)

**What it's for** — Physical-count document headers. In MMI-A
you can create them and edit fields; the **state machine**
(`PLANNED → IN_COUNT → VARIANCE_REVIEW → APPROVED → POSTED →
CLOSED`) goes live in MMI-C.

**Where it lives** — V2D-MMI · Transactions · **Stock counts**
(`/inventory/stock-counts`).

**Modes (scope)**

| Scope | When to use |
|---|---|
| `FULL` | Year-end / annual count of every variant at the location. |
| `CYCLE` | Rolling-cycle count of a slice (e.g. all yarn this week). |
| `BLIND` | Counter sees no system_qty until variances are entered. |

For MMI-A you can create the header and add lines, but
transitions ship in MMI-C — see Phase C below.

---

## A.4 Permissions added

MMI-A pre-allocates ~30 new IAM verbs so policies written today
keep working when each subsequent phase ships:

```
inventory:item-category.read/list/create/update/delete
inventory:reorder-policy.read/list/create/update/delete
inventory:stock-count.read/list/create/update/delete
inventory:stock-count.plan/start/freeze/review/approve/post/close/cancel
inventory:stock-adjustment-doc.read/list/create/update/delete/approve/post
inventory:wastage-declaration.read/list/create/update/delete
inventory:reservation.read/list/create/update/delete/release
inventory:bom-explosion-run.read/list/create/update/delete/run
inventory:qr-label.read/list/create/update/delete/scan
```

If a user gets a **403** on any MMI screen, attach the
matching action to their role / policy.

---

# Phase MMI-B — Material Request Workflow

The first transactional doc on the MMI-A foundation. Drives
the floor's **request → approve → reserve → issue → close**
pipeline. The **Issue** transition writes a real
`inventory_txn(kind=ISSUE)` and decrements stock at the supply
location, so this phase is where money actually moves.

## B.1 Material requests page

**What it's for** — Operator-facing request inbox. List of every
material request with a status-pill filter and a per-request
detail drawer that surfaces the transitions legal in the
current state.

**Where it lives** — V2D-MMI · Transactions · **Material requests**
(`/inventory/material-requests`).

**State machine**

```
DRAFT ─submit─▶ SUBMITTED ─approve─▶ APPROVED ─reserve─▶ RESERVED
                       │                                 │
                       ├─reject─▶ REJECTED               │
                       │                                 │
                       └────────────issue────────────────┴─▶ PARTIALLY_ISSUED
                                                               │
                                                               ▼
                                                              ISSUED ─close─▶ CLOSED

(any non-terminal pre-CLOSED) ─cancel─▶ CANCELLED
```

### Worked example — Cutting room asks for 30 KG of yarn

**Input** — click **New request**, fill the modal:

```
Document number:       MR-DEMO-001  (auto-filled with timestamp)
Request type:          PRODUCTION
Request from:          Cutting floor (staging location)
Supply from:           Main store · BIN-A
Machine (optional):    LOOM-12
Add line:
    Variant:           YRN-30s-V1
    Required qty:      30
    UoM:               KG
```

Click **Create DRAFT**.

**What the system does**

1. POSTs `/api/v1/inventory/material-requests` with the header +
   one line.
2. Status is forced to `DRAFT` regardless of payload.
3. `requested_by_user_id` is stamped from the JWT.
4. Returns the saved row with its UUID + an empty line list — wait,
   one line as posted.

**Output** — the request appears in the list with status
**DRAFT**. Open the drawer; you'll see:

* The line ledger (`required_qty=30`, `reserved_qty=0`,
  `issued_qty=0`).
* A single **Submit** button — DRAFT is the only legal step.

### Submit → Approve → Reserve

Click **Submit** in the drawer:

* Status flips to **SUBMITTED**.
* `requested_at` is stamped.
* The drawer now shows **Approve** + **Reject** buttons.

Click **Approve** (MFA-required action — your role must have
`inventory:material-request.approve` and an MFA-elevated session):

* Status → **APPROVED**.
* `approved_at` + `approved_by_user_id` stamped.
* The drawer now shows **Reserve** + **Issue stock →** buttons.

Click **Reserve**:

* Status → **RESERVED**.
* The line's `reserved_qty` is stamped to `required_qty`.
* **MMI-E side-effect** (since reservation engine landed): one
  `inventory.reservation` row is also created at the supply
  location for the line's full outstanding qty. Available stock
  at that location drops by 30 KG immediately.

The drawer's **Issue stock →** button deep-links to the Store
Issues page with the request pre-selected.

---

## B.2 Store issues page

**What it's for** — the **Issue** half of the workflow. Operator
picks an eligible request (APPROVED / RESERVED /
PARTIALLY_ISSUED), enters per-line qty + optional lot, fires the
issue.

**Where it lives** — V2D-MMI · Transactions · **Store issues**
(`/inventory/issues`). Also reachable via the deep-link from a
request drawer (`?mr=<id>`).

**Layout**

* Left rail — list of eligible requests.
* Right pane — for the selected request, a row per line with
  Required / Already issued / Lot picker / Issue-now input.
* Bottom — history pane showing every ISSUED + PARTIALLY_ISSUED
  request with totals.

### Worked example — issue 12 KG, then the remaining 18 KG

**Setup** — using the request from B.1 (30 KG required, RESERVED).

**Input** — in the Issue-now column for the yarn line, type `12`,
optionally pick a lot from the dropdown (any lot at the supply
location for that variant). Click **Issue selected lines**.

**What the system does**

1. POSTs
   `/api/v1/inventory/material-requests/{id}/issue` with
   `{ issues: [{ line_id, qty: "12", lot_id? }] }`.
2. Validates: `qty > 0`, cumulative `issued_qty` cannot exceed
   `required_qty`.
3. Calls `inv_service.post_movement(kind=ISSUE)` which:
   * Writes one `inventory_txn` row.
   * Decrements `inventory_balance` at the supply location
     (the CHECK constraint blocks the operation if stock would
     go negative — you'd see a 409 with
     `insufficient stock at location ...`).
   * Drains FIFO valuation layers (MMI-F) — see Section F.
4. Bumps `material_request_line.issued_qty` to 12.
5. Calls `reservation_service.consume_for_line` — bumps the
   backing reservation's `issued_qty` to 12 and flips status to
   `PARTIALLY_ISSUED`.
6. Header status: since `issued_qty < required_qty` for at least
   one line, the request moves to **PARTIALLY_ISSUED**.

**Output**

* Stock balance at supply location: was 100 KG (say), now 88 KG.
* Available qty (on_hand − reservations): was 70 KG (100 −
  30 reserved), still 70 KG (88 − 18 outstanding reservation
  = 70).
* `valuation_layer_consumption` row written: 12 KG × layer's
  unit_cost. View it via `GET /inventory/valuation/cogs/{txn_id}`.
* Request drawer now shows **PARTIALLY_ISSUED**.

**Now issue the remaining 18 KG**:

* Same flow. `issued_qty = 30 = required_qty`.
* Reservation flips to **CLOSED**.
* Request status → **ISSUED**, `issued_at` stamped.
* Available qty: 70 KG (100 − 0 reservation outstanding;
  on-hand is now 70).

Click **Close** to finalize → status **CLOSED**, `closed_at`
stamped, and any straggler reservations are defensively
released.

### Edge cases

* **Can't approve a DRAFT** — 409, "cannot approve a
  MaterialRequest in status DRAFT". You must submit first.
* **Can't issue without supply location** — 409, "cannot issue
  without supply_from_location_id on the request". Open the
  request in DRAFT, set the supply location via PATCH, then
  retry.
* **Issuing more than required** — 409, "issuing 35 would
  exceed required 30 on line 1". The form blocks anything
  > remaining_qty if you let it auto-fill the default.
* **Cancel** — legal from any non-terminal status. Releases the
  backing reservations automatically (MMI-E hook).

---

# Phase MMI-C — Stock Count Workflow

Wires the state machine for the MMI-A `stock_count` table.

## C.1 Stock counts page

**What it's for** — Physical-count document lifecycle. Operator
plans the count, counts physically, reviews variances, approves,
posts.

**Where it lives** — V2D-MMI · Transactions · **Stock counts**
(`/inventory/stock-counts`).

**State machine** (FROZEN unused this phase):

```
PLANNED → IN_COUNT → VARIANCE_REVIEW → APPROVED → POSTED → CLOSED
   │
   └──cancel──▶ CANCELLED  (any non-terminal pre-POSTED)
```

### Worked example — cycle count of 30s yarn

**Input — create**

```
Document number:  SC-2026-W20-Y1
Location:         MAIN-STORE-BIN-A
Scope:            CYCLE
```

**System**

* Inserts the header with `status=PLANNED`.

**Output** — row appears with PLANNED badge. Click **Open**.

**Add lines** (legal in PLANNED + IN_COUNT):

```
Variant: YRN-30s-V1     System qty: 100
Variant: YRN-40s-V1     System qty:  60
```

**Start counting** — click **Start counting**. Status →
**IN_COUNT**. The line table's "Counted" column now shows
editable inputs.

**Type the physical counts** — `98` and `55`. Each cell
auto-saves via PATCH on blur.

**Move to review** — click **Move to review**. The service:

1. Walks every line and stamps
   `variance_qty = counted_qty - system_qty`.
2. Status → **VARIANCE_REVIEW**.
3. `counted_at` stamped.

**Output** — the line table now shows variances:

| Variant | System | Counted | Variance |
|---|---|---|---|
| YRN-30s-V1 | 100 | 98 | **−2** |
| YRN-40s-V1 | 60  | 55 | **−5** |

Negative variances render in red.

**Approve** → **POSTED** → **Close**:

* Approve flips to **APPROVED**.
* **Post → emit ADJUST txns** (the button is now labelled this way
  on the drawer): walks every line with a non-zero variance and
  writes one `inventory_txn(kind=ADJUST, qty_primary=variance −
  posted_variance_qty)` at the count's location. The line's
  `posted_variance_qty` snapshot is updated so a future
  re-post emits only the delta (see Reopen below).
* `posted_at` stamped.
* Close → **CLOSED** (terminal).

Behind the scenes: because the ADJUST txns flow through the
central `post_movement` hook, **FIFO valuation layers (MMI-F)
drain or open automatically** on the variance, and any
**reservation hold (MMI-E)** at the location is honoured for
the non-neg balance CHECK. The variance ADJUST also opens /
drains layers at the operator-supplied unit cost (or 0 if
omitted on the original receipts).

### Reopen + re-post (MMI-UX1)

After POST the drawer now shows two buttons: **Close** and
**Reopen to correct**.

* **Reopen** moves the count POSTED → VARIANCE_REVIEW. The
  `posted_variance_qty` markers on each line are **kept**, so
  the next post emits only what changed since.
* The counted-qty inputs become editable again. Fix the
  reading (the drawer also re-stamps `variance_qty` in
  lockstep so the next post knows the new delta).
* Approve → Post again. The system writes one ADJUST txn per
  line whose new variance differs from its previously-posted
  variance. Lines you didn't touch produce no movement.

**Worked example**

| Step | Line 1 counted | line.posted_variance | New ADJUST |
|---|---|---|---|
| First post (counted 98, system 100) | 98 | −2 | −2 KG |
| Operator realises it was 95 — reopen | (edit to 95) | −2 (unchanged) | — |
| Post again | 95 | −5 | **−3 KG** (delta only) |

The balance lands at the right place (−5 total) and the
audit ledger shows two clean ADJUST rows tied to the count.

### Edge cases

* **Cancel** — legal from PLANNED / IN_COUNT / VARIANCE_REVIEW /
  APPROVED. Not legal once POSTED (use Reopen instead if you
  need to correct).
* **Insufficient stock on post** — if a variance ADJUST would
  push the balance negative, you get a 409 from the
  `inventory_balance` CHECK constraint and the count stays
  APPROVED. Adjust the count or cancel.
* **Lines with no counted_qty** — `variance_qty` stays `NULL`
  and the line is skipped on post (no ADJUST emitted).
* **Re-running review** — re-clicking "Move to review" on an
  already-VARIANCE_REVIEW count is a 409. Edit the lines
  directly while in VARIANCE_REVIEW.

---

# Phase MMI-D — Stock Adjustment & Wastage

One physical document, two operator-facing surfaces. Reason-coded
adjustments cover the long tail of "stock just changed and we
need to record why".

## D.1 Adjustment types

| Type | Typical reason | Sign |
|---|---|---|
| `STOCK_VARIANCE` | Variance found outside a formal stock count | ± |
| `WASTAGE` | Spoiled, damaged, expired (surfaced on the dedicated **Wastage** page) | − |
| `EXPIRY` | Date-based write-off | − |
| `DAMAGE` | Physical damage | − |
| `EXCESS` | Found extra stock | + |
| `SHORTAGE` | Missing stock | − |

The sign convention on lines: **positive `qty_delta` adds
stock; negative removes it.** The CHECK constraint pins
`qty_delta <> 0` — a zero line is rejected upfront.

## D.2 Adjustments page

**Where it lives** — V2D-MMI · Transactions · **Adjustments**
(`/inventory/adjustments`).

**State machine**

```
DRAFT → SUBMITTED → APPROVED → POSTED
         │
         ├─reject─▶ REJECTED
         │
(DRAFT|SUBMITTED|APPROVED) ─cancel─▶ CANCELLED
```

**`POST` is the side-effecting transition** — writes one
`inventory_txn(kind=ADJUST, qty_primary=line.qty_delta)` per
line at the doc's location. The existing non-negative balance
CHECK catches over-deduction (you'll see a 409 with
`insufficient stock at location ...` and the doc stays
APPROVED — re-edit-or-cancel cycle is intentional).

### Worked example — found 5 extra KG of cotton

**Input — create**

```
Document number:    ADJ-DEMO-001
Adjustment type:    EXCESS
Location:           MAIN-STORE-BIN-A
Reason code:        FOUND_AFTER_RECEIPT
Add line:
    Variant:        YRN-30s-V1
    ±Qty:           +5
    UoM:            KG
```

Click **Create**. Then **Submit** → **Approve** → **Post**.

**What the system does on Post**

1. Walks lines.
2. For the one line, calls
   `post_movement(kind=ADJUST, qty_primary=+5)`.
3. Writes `inventory_txn` + bumps `inventory_balance` by +5 at
   the location.
4. **Opens a new valuation layer** (MMI-F) at the operator-supplied
   unit cost (or 0 if not given).
5. Stamps `line.inventory_txn_id` so the lineage is queryable.
6. Status → **POSTED**, `posted_at` stamped.

**Output** — balance at MAIN-STORE-BIN-A goes from N → N+5.
A new entry appears on the **Valuation layers** page for the
+5 KG bucket.

### Worked example — write off 7 KG damaged yarn

**Input — create**

```
Adjustment type:    DAMAGE
Location:           MAIN-STORE-BIN-A
Reason code:        FORKLIFT_TEAR
Add line:           YRN-30s-V1   ±Qty: -7   UoM: KG
```

Submit → Approve → Post.

**Output** — balance drops by 7. FIFO consumption: the oldest
valuation layer(s) drain 7 KG of remaining capacity; the
`valuation_layer_consumption` rows let you reconstruct exactly
which receipts the damage came from for COGS.

## D.3 Wastage declarations page

**Where it lives** — V2D-MMI · Transactions · **Wastage**
(`/inventory/wastage`).

**Same physical table** (`inventory.stock_adjustment_doc`) — the
wastage surface just forces `adjustment_type=WASTAGE` on create
and filters list/get to that subset. The page hides the
"Adjustment type" selector since it's always WASTAGE.

The workflow + post side-effect are identical to D.2.

### Edge cases

* **Wrong adjustment type on the wastage surface** — if you
  somehow submit `adjustment_type=EXPIRY` via the API, you'll
  get 400 "this endpoint accepts only adjustment_type=WASTAGE".
* **Zero qty_delta** — 409 "qty_delta must be non-zero".
* **Insufficient stock on post** — 409 "insufficient stock
  at location ..." (or "adjustment post failed on line N:
  insufficient stock"). The doc stays APPROVED so you can
  cancel or edit.
* **Cancel after post** — 409. POSTED is terminal.

---

# Phase MMI-E — Reservations & BoM Explosion

Two interlocking capabilities. Reservations decouple "on hand"
from "available"; BoM explosion turns a top-level demand into a
shopping list of component shortages.

## E.1 Reservations workbench

**What it's for** — Active reservations reduce `available_qty`
distinct from on-hand. Created by MMI-B's reserve transition,
consumed by issue, released by cancel / close. Operator can also
release a reservation manually.

**Where it lives** — V2D-MMI · Planning & Control · **Reservations**
(`/inventory/reservations`).

**Status pills**

| Status | Meaning |
|---|---|
| `ACTIVE` | Full reserved_qty still held. |
| `PARTIALLY_ISSUED` | Some of the reserved_qty has been issued. |
| `CLOSED` | Reservation fully consumed (issued_qty = reserved_qty). |
| `RELEASED` | Operator released — qty returned to available. |

### How `available_qty` is computed

For each (variant, lot, location) cell on the balances page:

```
available_qty = on_hand_qty - active_reservation_hold

active_reservation_hold = Σ (reserved_qty - issued_qty)
                            for ACTIVE + PARTIALLY_ISSUED
                            reservations on the same key
```

Lot-pinned reservations apply only to the lot's balance row;
lot-NULL reservations apply to the lot-NULL row at the
(variant, location). The Balances API now returns three
qty fields: `qty_primary` (on-hand), `reserved_qty` (hold),
`available_qty` (derived).

### Worked example

Building on the MMI-B example. After the **Reserve** click on a
30 KG request:

* `/api/v1/inventory/reservations` shows one ACTIVE row with
  `reserved_qty=30`, `issued_qty=0`, `source_doc_type=material_request`.
* `/api/v1/inventory/balances` shows `qty_primary=100`,
  `reserved_qty=30`, `available_qty=70` for the supply
  location.

After issuing 12 KG via MMI-B Store Issues:

* Reservation: `issued_qty=12`, status `PARTIALLY_ISSUED`.
* Balance: `qty_primary=88` (on-hand decreased), `reserved_qty=18`
  (outstanding hold), `available_qty=70`. The available number
  is unchanged because issued stock moves out of both buckets
  simultaneously.

### Manual reservation creation

You can also create a reservation directly from the API (no UI
form yet for ad-hoc reservations — they're meant to be driven
by source documents). The Reservations page surfaces a
**Release** button next to ACTIVE / PARTIALLY_ISSUED rows so
you can manually free a hold (e.g., the source order was
cancelled out-of-band).

### Edge cases

* **Double-release** — 409 "cannot release a reservation in
  status RELEASED".
* **Lot-pinned vs lot-agnostic** — a reservation with
  `lot_id=NULL` does not "cover" a lot-pinned balance row;
  they're separate keys. Plan accordingly when you reserve.

## E.2 BoM / recipe explosion page

**What it's for** — Given a top-level finished-good + qty,
recursively walk the BoM and compute gross / available /
shortage per component at every level.

**Where it lives** — V2D-MMI · Planning & Control · **BoM
explosion** (`/inventory/bom-explosion`).

**Algorithm**

* BFS by depth so result rows come out in display order.
* BoM resolution: exact `product_variant_id` match first; then
  the variant-NULL default BoM for the same product.
* Each component qty = `(line.qty / bom.output_qty) * parent_qty * (1 + scrap_pct/100)`.
* `available_qty` sums `inventory_balance` at the run's location
  (or tenant-wide if location omitted).
* `net_required_qty = gross_required_qty` for now; distinct net
  (after safety-stock + on-order rules) ships in MMI-G.
* `run_mode='COMMITTED'` is scaffolding only this phase — same
  walk as `SIMULATION`; the auto-reservation-seeding side
  effect ships later.

### Worked example — explode 300 garments to find yarn shortage

**Setup** — assume:

* `FG-SHIRT-M-V1` is a garment.
* Its default BoM consumes `0.5 KG` of `YRN-30s-V1` per piece
  (10% scrap factor).
* On hand: 100 KG of `YRN-30s-V1`.

**Input** — click **New explosion**, fill:

```
Document number:  EXP-DEMO-001
Top variant:      FG-SHIRT-M-V1
Qty:              300
UoM:              PCS
Check availability at:  MAIN-STORE-BIN-A
```

Click **Run** (which auto-executes after create).

**What the system does**

1. Inserts a `bom_explosion_run` row with `status=DRAFT`.
2. Calls `/execute`:
   * Pushes the root variant (FG-SHIRT-M-V1, qty 300) onto the
     BFS frontier.
   * Walks the frontier. Root produces one BoM line:
     * yarn qty = (0.5 / 1) × 300 × (1 + 0.10) = **165 KG**.
   * The yarn variant has no own BoM → leaf.
   * Writes one `bom_explosion_line` per node.
3. Status → `COMPLETED`, `ran_at` stamped.

**Output** — drawer renders the tree:

```
Path                                Required          Available   Shortage
FG-SHIRT-M-V1                       300.0000  PCS     0.0000      300.0000   (depth=0, has_own_bom)
└ YRN-30s-V1                        165.0000  KG      100.0000    65.0000    (depth=1, leaf)
```

Shortage column highlights non-zero values in red. The yarn line
shows we're 65 KG short to build 300 garments.

### Edge cases

* **No BoM for the variant** — the root line is written but no
  children; `has_own_bom=false`.
* **Re-running** — `POST /{id}/execute` deletes the prior lines
  and rewrites. Idempotent: re-run twice → same line count.
* **Cycles in a BoM** — depth limit (`max_depth=10` by default)
  bounds the walk. A self-referencing component would write a
  duplicate row at the same depth but the walker doesn't
  recurse into its own ancestor.

---

# Phase MMI-F — FIFO Valuation Layers

The cost ledger that sits underneath every stock movement.

## F.1 How layers work

* Each `RECEIPT` / `PRODUCE` movement creates **one
  valuation_layer** with the operator-supplied `unit_cost`
  (default 0 if omitted), the location, and the
  `remaining_qty = receipt_qty`.
* Each `ISSUE` / `CONSUME` drains layers **FIFO**
  (oldest first by `created_at`). For each layer it touches,
  it writes one `valuation_layer_consumption` row with the
  layer's `unit_cost` snapshot and
  `cogs_amount = qty × unit_cost`.
* Each `ADJUST` with `qty > 0` opens a new layer; `qty < 0`
  drains FIFO.
* Each `TRANSFER` drains source layers FIFO at the
  counterparty location, then opens **one destination layer**
  at the weighted-average cost of the consumed legs.
* `PACK` / `UNPACK` are no-ops (zero-net moves).

The valuation hook lives **inside** `inv_service.post_movement`
— every workflow that posts a movement (MMI-B issue, MMI-D
adjustment post, GRN receive, production issue) auto-writes
the right layer rows without any extra plumbing.

**Lot-pinned issues** prefer matching-lot layers first then
fall back to lot-NULL layers at the (variant, location) — so
you don't accidentally bill a generic layer when a specific
batch is being drawn down.

## F.2 Movement payload — `unit_cost`

The `/inventory/movements` POST body now accepts two optional
fields:

```
unit_cost: 120.50      (decimal, ≥ 0; default 0)
currency_code: INR     (string, max 10 chars; default "INR")
```

RECEIPT / PRODUCE / positive ADJUST writes these onto the new
layer. Consuming kinds ignore them (cost comes from the layer
being drained).

## F.3 Valuation Layers page

**Where it lives** — V2D-MMI · Planning & Control · **Valuation
layers** (`/inventory/valuation-layers`).

**Filters**

* Variant
* Location
* **Open only** (default ON) — hides layers with `remaining_qty=0`

**Columns**

| Column | Meaning |
|---|---|
| Variant | The product on this layer. |
| Location | Where the stock is. |
| Receipt qty | The original receipt size. |
| Remaining | Open balance on this layer. |
| Unit cost | Per-unit cost the layer was opened at. |
| Currency | E.g. INR. |
| Method | `FIFO` (only method wired in MMI-F). |

A **rollup row** above the table shows the total inventory
value across the filtered set:
**Σ remaining × unit_cost**.

### Worked example — two receipts at different costs

**Setup**

1. Receive 40 KG of YRN-30s-V1 at ₹100/KG → layer A created.
2. Receive 30 KG of YRN-30s-V1 at ₹150/KG → layer B created.

The Valuation layers page (open only ON) shows:

| Variant | Location | Receipt qty | Remaining | Unit cost | Currency | Method |
|---|---|---|---|---|---|---|
| YRN-30s-V1 | BIN-A | 40 | 40 | 100 | INR | FIFO |
| YRN-30s-V1 | BIN-A | 30 | 30 | 150 | INR | FIFO |

Total inventory value: **40 × 100 + 30 × 150 = ₹8,500**.

**Issue 50 KG** (e.g., via a material request issue):

What the system does:

1. `post_movement(kind=ISSUE, qty=50, ...)` writes the txn +
   decrements the balance.
2. Valuation engine drains layer A in full (40 KG) → A's
   `remaining_qty=0`, exhausted. Writes one consumption leg:
   `qty=40, unit_cost=100, cogs_amount=4000`.
3. Continues draining: 10 KG from layer B → B's
   `remaining_qty=20`. Writes a second leg:
   `qty=10, unit_cost=150, cogs_amount=1500`.
4. Total COGS for this issue = **₹5,500**.

**Output**

* Layers page (open only OFF) shows:

  | Receipt qty | Remaining | Unit cost |
  |---|---|---|
  | 40 | **0** | 100   (greyed out, exhausted) |
  | 30 | 20    | 150 |

* The COGS-for-txn endpoint
  `GET /inventory/valuation/cogs/{txn_id}` returns:

  ```json
  {
    "consuming_txn_id": "...",
    "total_qty": "50",
    "total_cogs": "5500",
    "currency_code": "INR",
    "legs": [
      { "valuation_layer_id": "A", "qty": "40", "unit_cost": "100", "cogs_amount": "4000" },
      { "valuation_layer_id": "B", "qty": "10", "unit_cost": "150", "cogs_amount": "1500" }
    ]
  }
  ```

### Edge cases

* **No receipt before issue** — 409 "insufficient stock". The
  balance check catches it before valuation runs.
* **Reservation cost** — reservations carry no cost on their
  own; cost is recognized at issue (when the layer is
  consumed).
* **Transfer cost preservation** — moving 15 KG from a 10-@-100
  + 10-@-200 source opens a 15-KG destination layer at
  `(10×100 + 5×200) / 15 = 133.33 INR/KG`. The source layers
  become exhausted (10) and partially drained (5 remaining of
  the second).

---

# Phase MMI-G — Replenishment Suggestions

The reorder-policy engine. Consumes MMI-A's `reorder_policy`
rows and MMI-E's reservation rows to flag every variant
running low.

## G.1 Replenishment page

**Where it lives** — V2D-MMI · Planning & Control ·
**Replenishment** (`/inventory/replenishment`).

**Top-right** — a **Re-run engine** button kicks the refresh.
**Filter chips** — `NEW` (default) / `ACKNOWLEDGED` /
`CONVERTED` / `SUPPRESSED` / `ALL`.

## G.2 Engine formula

For each active reorder policy:

```
on_hand_qty       = Σ inventory_balance.qty_primary
                    for (variant [, location])
reserved_qty      = Σ (reservation.reserved - issued)
                    for ACTIVE + PARTIALLY_ISSUED rows on the
                    same key
available_qty     = on_hand_qty - reserved_qty

trigger_qty       = policy.min_qty + policy.safety_stock_qty
target_qty        = policy.max_qty if set
                    else (policy.min_qty + policy.reorder_qty)
suggested_qty     = max(policy.reorder_qty,
                        target_qty - available_qty)
```

If `available_qty >= trigger_qty`, the policy is healthy →
no suggestion (and any open NEW row is deleted, counted as
"resolved").

## G.3 Urgency

| Urgency | When |
|---|---|
| **CRITICAL** | `available_qty <= 0` |
| **HIGH** | `available_qty < min_qty` |
| **MEDIUM** | `min_qty <= available_qty < trigger_qty` (under safety only) |

## G.4 Refresh is idempotent

Refresh upserts **one NEW row per policy** — a partial unique
index pins this at the database layer. Re-running with the
same data updates the existing NEW row in place (count
shows as `updated`). ACKNOWLEDGED / CONVERTED / SUPPRESSED
rows are sticky — they survive refresh and don't block a
fresh NEW row from being created later.

## G.5 Status workflow

```
NEW ──acknowledge──▶ ACKNOWLEDGED
 │                        │
 ├──suppress──▶ SUPPRESSED ┘
 │
 └──convert────▶ CONVERTED  (legal from NEW or ACKNOWLEDGED)
```

* **Acknowledge** — claim the suggestion (so the next planner
  doesn't double-handle it). Stamps `acknowledged_at` +
  `acknowledged_by_user_id`.
* **Convert** — open the modal, fill the linked doc type +
  doc id (e.g. `purchase_order` + PO UUID). Stamps
  `converted_at`, `converted_to_doc_type`, `converted_to_doc_id`.
  Now the suggestion is "in flight" and won't be re-emitted
  by future refreshes for the same policy.
* **Suppress** — operator decision to ignore. Useful when the
  policy itself is wrong (you'll fix it later); stays
  suppressed across refreshes.

## G.6 Worked example — yarn running low

**Setup**

* Reorder policy: variant `YRN-30s-V1`, location `BIN-A`,
  `min=100`, `max=500`, `reorder=100`, `safety=20`,
  `replenishment_type=PURCHASE`.
* On hand: 30 KG.
* No reservations.

**Input** — click **Re-run engine**.

**System processes**

* Walks active policies → 1 to evaluate.
* For our policy:
  * `available_qty = 30 − 0 = 30`.
  * `trigger_qty = 100 + 20 = 120`.
  * `available (30) < trigger (120)` → emit.
  * `target = max_qty = 500`.
  * `suggested = max(100, 500 − 30) = 470 KG`.
  * `urgency`: `available < min` → **HIGH**.
* Inserts one `replenishment_suggestion` row with status NEW.

**Output toast** — "Engine ran: 1 created, 0 updated, 0 resolved."

**Page renders**

| Variant | Location | On hand | Reserved | Available | Min + safety | Suggested | Urgency | Status | Actions |
|---|---|---|---|---|---|---|---|---|---|
| YRN-30s-V1 | BIN-A | 30 | 0 | **30** | 120 | **470 KG** | HIGH | NEW | Ack · Convert · Suppress |

### Click **Ack**

Status → **ACKNOWLEDGED**, `acknowledged_at` stamped, current
user attached.

### Click **Convert**, modal opens

```
Linked doc type:  Purchase order
Linked doc id:    <UUID of the PO you just raised>
Notes:            Raised PO #PO-2026-W20-0042 with vendor X.
```

Click **Mark converted**. Status → **CONVERTED**,
`converted_to_doc_type='purchase_order'`,
`converted_to_doc_id=<UUID>`. The Convert button + filter
chip "CONVERTED" now reveal the doc.

### Future refresh after the PO arrives

Once the receipt lands (say 500 KG via a RECEIPT movement),
re-run the engine:

* `available = 530 − 0 = 530 > 120` → policy is healthy.
* Engine returns "0 created, 0 updated, **1 resolved**" —
  wait, the **CONVERTED** row is sticky and is NOT counted
  as resolved. Only **NEW** rows whose shortage has resolved
  are deleted.

So the toast for this scenario: **"0 created, 0 updated, 0
resolved."** The CONVERTED row stays as historical record;
no new NEW row is created (no shortage).

If instead you had **suppressed** the suggestion and then ran
out again, the partial unique index lets a fresh NEW row
re-emerge (one new NEW per policy, but a SUPPRESSED row from
before is sticky → not NEW, so the index allows the new
insertion).

### Edge cases

* **Multi-variant policy** — the engine walks every active
  policy in one refresh; the toast summary lists totals.
* **Tenant-wide policy** (`location_id=NULL`) — `available`
  sums on-hand across every location for the variant, and
  reservations are summed across every (lot, location)
  matching the variant.
* **Available < 0** — happens when reservations exceed
  on-hand. Urgency lands at CRITICAL; the suggested qty
  formula still works because `target − available` grows
  by the magnitude of the negative available.
* **Reorder qty 0** — defensive code returns no suggestion
  in that case (can't form a sensible quantity); fix the
  policy if you actually want suggestions for it.
* **No `reorder_uom_id`** — engine falls back to the
  variant's `base_uom_id` so suggestions always have a UoM.
  If neither is set, the suggestion is skipped.

---

# Phase MMI-UX1 — Backlog fixes & polish

A focused round of UX work that landed alongside the
numbered phases. Stock-count reopen is documented inline in
§ MMI-C above; the rest are summarised here.

## UX1.1 Modal dismiss semantics

Every drawer / dialog now follows one convention:

* **Workflow actions** (Submit, Approve, Reserve, Issue,
  Cancel-this-doc, etc.) live **inside** the body and
  auto-close the drawer on success. A 409 error keeps the
  drawer open so you can read the message.
* The **dismiss button** at the bottom right is always
  labelled **Close** and only closes the dialog — it never
  acts on the document.
* A small **X** icon at the top-right also closes.
* Any "Cancel" button you see inside a workflow drawer is
  for cancelling **that document** ("Cancel this request",
  "Cancel this stock adjustment", etc.) and is destructively
  styled in red.

Why: the old behaviour kept drawers open after Submit and
labelled the dismiss button "Cancel", which conflicted with
the workflow Cancel verb.

## UX1.2 Inventory page — New Lot / New Location buttons

The **Inventory** page top-right toolbar now shows a contextual
**+ New lot** when the **Lots** tab is active, and a
**+ New location** when the **Locations** tab is active.
**+ Post movement** is always visible.

Worked example:

* Switch to the **Lots** tab → **+ New lot** → modal: code,
  product variant, optional supplier batch + shade,
  quarantine checkbox → Save. New lot row appears.
* Same for Locations: warehouse + code + name + kind
  (BIN / STAGING / RACK / …).

Edit + Delete were already in the row-action menu; this
fills the gap on the "create" side.

## UX1.3 Item Categories — full UI

What used to be a stub is now a real CRUD page at
**V2D-MMI · Masters · Item categories**.

* List shows: Code · Name · Parent · Domain · Issue mode ·
  Rotation · Active.
* **+ New category** modal lets you pick a parent from the
  existing tree (self-reference filtered out on edit),
  industry domain (textile / kitchen / common), default
  issue mode + rotation policy.
* Edit-mode locks `code` (since downstream policies key on it).
* Delete confirms in a modal; child categories are orphaned
  (the FK is `ON DELETE SET NULL`).

## UX1.4 Reorder Policies — full UI

Real CRUD page replacing the stub. Variant + location
pickers (location blank = tenant-wide), min / max / reorder
/ safety qty inputs, lead-time-days, optional UoM (defaults
to the variant's base UoM), replenishment-type dropdown,
active flag.

This is the table the **MMI-G replenishment engine** walks
on `POST /replenishment/refresh`.

## UX1.5 Stock Transfers — UI

Maps to `POST /inventory/movements{kind=TRANSFER}` with
`location_id = destination` and `counterparty_location_id =
source`. The form surfaces the source's **available_qty** (on
hand minus active reservations) inline next to the source
dropdown so the operator can pre-check before the post.

Behind the scenes the existing valuation engine drains FIFO
layers at the source and opens a weighted-average-cost
layer at the destination.

## UX1.6 Traceability explorer — UI

Real lot-genealogy explorer at **V2D-MMI · Planning &
Control · Traceability**.

* Pick a lot from the dropdown.
* Toggle **BACKWARD** (ancestors — raw → semi → finished)
  or **FORWARD** (descendants — what this lot fed into).
* The result table shows each node indented by `depth`,
  with the relation pill (`PARENT_OF`, `DERIVED_FROM`,
  `PACKED_IN`, `MERGED_FROM`, `SPLIT_INTO`), the lot's
  current total on-hand across every location, and the UoM.
* An expandable **Edges** panel below shows the raw `(from
  → to, relation)` triples for debugging.

Backed by the existing `GET /api/v1/inventory/traceability/{lot_id}`
endpoint.

## UX1.7 Suppliers — Items drawer + CSV import

The Suppliers list grew an **Items** action per row. Click it
to open a drawer showing the `MaterialSupplier` rows for
that supplier — the M:N table from MI-1.

* Each row shows variant code · supplier part # · last unit
  price · lead-time days · currency · **Preferred** badge.
* **Add one item** form: variant picker + supplier part # +
  unit price + lead days + preferred checkbox.
* **Bulk import** textarea takes CSV pasted from a
  spreadsheet, one row per line:

```text
variant_code, unit_price, lead_days, supplier_part_number
YRN-30s-V1,   120.50,     14,        SP-001
FAB-PLAIN-V1, 80,         21,
# this line is a comment — skipped
```

Lines starting with `#` are skipped. Unknown variant codes
are reported in the toast so you know which rows failed.

This M:N table also feeds the MMI-I PO OCR fallback: if a
scanned PO line printed only the supplier's part number (no
variant code), the OCR resolver looks it up here to find
your variant.

---

# Phase MMI-H — Scan & Voice

Floor-friendly entry point on top of MMI-G. Same backend
endpoints power both the web Scan page and the Flutter
mobile shim — only the chrome changes.

## H.1 What this is for

* **Resolve a QR code** scanned with a phone camera (or a
  barcode-gun typing into a code field) — see the lot /
  location / handling-unit / variant + its context (on-hand
  qty, lot grade, location's total stock, etc.) without
  drilling into a separate page.
* **Receive / Issue / Count** by typing or scanning codes
  rather than picking UUIDs from drop-downs — short-circuits
  the desktop forms for the shop floor.
* **Voice transcript** — say a sentence (or paste a
  transcript from any STT layer), the rule-based parser
  proposes one of the three actions + parameters, you
  confirm and dispatch.

## H.2 Where it lives

**V2D-MMI · Planning & Control · Scan & voice**
(`/inventory/scan`).

The page works on a phone via responsive layout. The actual
shop-floor experience is the **Flutter mobile app** (see
§ MMI-MOBILE) — the web page is the desktop equivalent
+ debugging aid.

## H.3 QR labels — bulk generate first

Before you can scan anything you need codes. Three ways:

1. **API**: `POST /api/v1/inventory/qr-labels/generate`
   with `{kind: "LOCATION", entity_ids: [...]}`.
2. **Bulk in a script** during tenant setup.
3. **The Scan tab calls `/qr-labels/generate` on demand**
   via curl — there is no operator UI for generation yet
   (see Gaps).

Codes are **opaque 8-character strings** drawn from a
no-ambiguous-character alphabet (no `O 0 1 I l`). One
code → one of `{LOT, LOCATION, HANDLING_UNIT, VARIANT}`.
Re-generating for an entity that already has an active
code returns the existing code (idempotent).

## H.4 Resolve tab — worked example

**Setup**: a `LOCATION`-kind QR was generated for `BIN-A`,
code `XK7P2RNH`. Stock at BIN-A: 100 KG of YRN-30s-V1.

**Input**: type / paste / scan `XK7P2RNH` into the code
field, press **Resolve**.

**Output** (rendered as a card + raw JSON):

```json
{
  "code": "XK7P2RNH",
  "kind": "LOCATION",
  "entity_id": "...",
  "label": "LOCATION-...",
  "context": {
    "location_code": "BIN-A",
    "location_name": "Main store",
    "kind": "BIN",
    "warehouse_id": "...",
    "total_on_hand": "100"
  }
}
```

For a `LOT` you'll also see `loom_state_grade` (if the lot
has been loom-state inspected), `is_quarantined`, and the
lot's `qty_on_hand` across every location.

## H.5 Receive tab — worked example

**Input**:

```
Location code:        BIN-A
Variant code:         YRN-30s-V1
Qty:                  25
UoM:                  KG
Unit cost (optional): 8
```

Click **Receive stock**.

**System**: resolves codes → UUIDs, calls
`post_movement(kind=RECEIPT, qty=25, unit_cost=8)` →
inventory_txn + balance update + FIFO valuation layer
opened at ₹8/KG.

**Output**: toast "Received 25 KG of YRN-30s-V1 at BIN-A".
The Inventory balances page shows +25; the Valuation Layers
page shows a new bucket at ₹8/KG.

## H.6 Issue tab — worked example

Pre-req: a Material Request `MR-XXX` exists in
APPROVED / RESERVED / PARTIALLY_ISSUED status with at least
one line for `YRN-30s-V1`.

**Input**:

```
Material request #:  MR-001
Line #:              1
Qty:                 12
Lot code (optional): YARN-LOT-A
```

Click **Issue stock**.

**System**: looks up the request + line, then dispatches
via `material_request_service.issue`. The reservation
hold (if any) consumes 12 KG; the request's status flips
to PARTIALLY_ISSUED / ISSUED accordingly. FIFO valuation
layers drain.

**Output**: toast "Issued 12 against MR-001 line 1".

## H.7 Count tab — worked example

Pre-req: a Stock Count `SC-XXX` exists in IN_COUNT or
VARIANCE_REVIEW status, scoped to BIN-A.

**Input**:

```
Stock count #:   SC-2026-W20-Y1
Location code:   BIN-A
Variant code:    YRN-30s-V1
Counted qty:     95
UoM:             KG
```

Click **Save count**.

**System**: looks up the count, validates that BIN-A matches
the count's location, finds the existing line for
YRN-30s-V1 (or **creates one** if the operator scanned a
variant outside the planned scope — `system_qty` is pulled
from the current on-hand). Stamps `counted_qty=95` and
recomputes `variance_qty`.

**Output**: toast "Counted 95 KG of YRN-30s-V1". When the
count later moves to Approve → Post, the variance gets
booked as an ADJUST txn (see MMI-C).

## H.8 Voice tab — worked example

**Grammar** (case-insensitive on the keywords, codes
preserved verbatim):

```text
receive <qty> <uom> of <variant> at <location> [for <unit_cost>]
issue <qty> <uom> [of <variant>] for request <MR-no> line <n> [from lot <lot>]
count <qty> <uom> of <variant> at <location> for <SC-no>
```

**Input**: type or paste —

```text
receive 30 KG of YRN-30s-V1 at BIN-A for 8.50
```

Click **Parse** (or speak via the 🎤 button if your browser
supports the Web Speech API).

**Output**: a colored card —

```text
Proposed action: receive  (confidence 85 %)
Parameters (editable JSON):
  qty: 30
  primary_uom_code: KG
  variant_code: YRN-30s-V1
  location_code: BIN-A
  unit_cost: 8.50
```

If something looks wrong, edit the JSON inline. Click
**Confirm + execute** to dispatch via `/voice/execute`
(the same downstream path as the matching Scan tab).

**Soft-fallback**: if the parser couldn't match the full
grammar but recognised the first word as `receive` /
`issue` / `count`, you'll see confidence < 50 % + a
**Missing fields** list. Type the rest into the JSON and
confirm.

## H.9 IAM verbs

```
inventory:qr-label.scan / .generate
inventory:scan.receive / .issue / .count / .batch
inventory:voice.parse / .execute
```

---

# Phase MMI-I — Purchase Orders with Gemini PO OCR

The first AI-assisted document-entry flow in MMI. Upload a
paper PO photo / PDF; Gemini-2.5-pro vision extracts the
header + lines; the resolver maps the extracted codes
against your masters; you review + edit + save as DRAFT.

## I.1 Where it lives

**V2D-MMI · Transactions · Purchase orders**
(`/inventory/purchase-orders`).

## I.2 What you'll see

* Top: a **dashed drop-zone** for the PO file.
* Below: status-filter chips (ALL / DRAFT / CONFIRMED /
  RECEIVING / CLOSED / CANCELLED).
* List of existing POs with number, supplier, currency,
  status pill, expected-delivery date, total.

## I.3 OCR upload flow — worked example

**Pre-reqs**:

* `V2DTEX_GEMINI_API_KEY` environment variable set on the
  server (or you'll see a 503 toast saying Gemini isn't
  configured).
* The supplier exists in **Suppliers** master.
* Either: the variant codes printed on the PO match your
  `master.product_variant.code`, **or** you've populated
  `MaterialSupplier.supplier_part_number` (via the
  Suppliers Items drawer or CSV import) so the resolver
  can fall back on the supplier's part number.

**Input**: drop a JPEG / PNG / WEBP / HEIC / PDF onto the
zone — or click the link to pick from disk.

**System**:

1. The file is POSTed to `/api/v1/purchasing/po/ocr-scan`
   as `multipart/form-data` (MIME-checked; anything else
   → 415).
2. `parse_po_image` sends the bytes + a strict JSON schema
   to Gemini-2.5-pro. Gemini returns the parsed PO.
3. The orchestrator resolves each code:
   * **Supplier**: exact `Supplier.code` match → fallback
     ILIKE on `Supplier.name`.
   * **Variant per line**: exact `ProductVariant.code`
     match → fallback `MaterialSupplier.supplier_part_number`
     scoped to the resolved supplier.
   * **UoM per line**: exact `Uom.code` (upper-cased).
4. Returns `{proposed, needs[], confidence, raw}`. Any
   field the resolver couldn't auto-fill lands in `needs`.

**Output**: a **Review modal** opens, pre-filled with the
proposed PO. If `needs` is non-empty, an amber banner at
the top calls out the missing fields.

* Header fields: PO number, supplier dropdown
  (Gemini's extracted name shown as a hint when unresolved),
  currency, expected delivery.
* Per-line table: editable variant dropdown, UoM dropdown,
  qty, unit price, line total inputs.

Click **Save as DRAFT** → POSTs to
`/api/v1/purchasing/po/from-ocr` → server validates that
supplier_id + every line's variant_id + uom_id are
resolved + qty > 0 → persists `PurchaseOrder` (status=DRAFT)
+ `PoLine` rows + computed line totals.

Confidence chip + extracted total are shown at the bottom
of the modal for sanity check.

## I.4 Failure modes

| What you see | What it means | Fix |
|---|---|---|
| Toast "Gemini API key not configured — paste the PO manually" | Server has no `V2DTEX_GEMINI_API_KEY` env var | Set the env var; or manually create the PO via the existing `/purchase-orders` POST until you do. |
| "Unsupported file type" | MIME wasn't PNG / JPEG / WEBP / HEIC / PDF | Convert + re-upload. |
| Amber banner "Needs your input: supplier" | Gemini extracted the supplier name but the resolver couldn't match it | Pick the supplier from the dropdown (or create one in the Suppliers page + retry). |
| Amber banner "Needs your input: line 2 variant" | Variant code on that line is unknown + no MaterialSupplier fallback hit | Pick a variant manually, or add the supplier-part-number → variant mapping in the Suppliers Items drawer + re-upload. |
| 422 on Save as DRAFT | Validation failed (missing supplier / variant / UoM / zero qty) | Read the toast message, fix the row, retry. |

## I.5 IAM

The single new verb `purchase:po.ocr-scan` was
pre-allocated in MI-1. The from-ocr persist hits
`purchase:po.create` (already present). Both are included
in the default tenant-admin policy.

## I.6 What it does *not* do (yet)

* Auto-create suppliers from the extracted supplier name —
  always returns "needs" so the operator picks an existing
  one.
* Auto-confirm the PO — always lands as DRAFT for review.
* Multi-page PDF — only the first page is sent to Gemini
  in this version.
* Confidence calibration — `0.85 / 0` is a coarse heuristic,
  not a per-field probability.

---

# Phase MMI-MOBILE — Flutter mobile shim

The shop-floor app for actually scanning things on a phone
or a hand-held barcode terminal. Lives under
[`mobile/`](../../mobile/README.md) in the monorepo;
ships with the same auth + offline patterns as the existing
production-capture screen.

## MOB.1 What it ships

* `mobile/lib/features/scan/scan_shell_screen.dart` — a
  **5-tab screen** (Resolve / Receive / Issue / Count /
  Voice) with touch-optimized controls: 56-dp primary
  buttons, number-pad keyboards on qty/cost, auto-uppercase
  on code fields, haptic feedback on submit, snackbar
  feedback.
* `mobile/lib/features/scan/scan_api.dart` — typed bindings
  for the seven endpoints (resolve / receive / issue / count
  / voiceParse / voiceExecute / drainBatch). Reuses the
  existing `V2dApi` so auth + retry + error envelope
  unwrap are uniform.
* `mobile/lib/features/scan/scan_outbox.dart` — sqflite
  outbox. Every submit goes through here so online and
  offline look identical to the operator. Drains via
  `/scan/batch` on every connectivity-plus tick + on
  manual force-drain icon.

## MOB.2 Offline queue + batch drain (server side)

The mobile outbox is **always-on**. Even when the network
is up, every submit lands in the local sqflite table first,
then a drain pass POSTs the pending rows in batch.

Why: the batch endpoint deduplicates retries via
**per-item idempotency keys**. A flaky 4G connection
that times out half-way through a request can be safely
retried without double-receiving stock. The server
records the result of every key for 24h.

Wire shape:

```json
POST /api/v1/inventory/scan/batch
[
  {
    "idempotency_key": "M7K3PXVQ4F2J",
    "action": "receive",
    "parameters": {
      "location_code": "BIN-A",
      "variant_code": "YRN-30s-V1",
      "qty": "25",
      "primary_uom_code": "KG",
      "unit_cost": "8"
    }
  },
  {
    "idempotency_key": "...",
    "action": "issue",
    "parameters": { ... }
  }
]

Response:
{
  "accepted": 1,
  "replayed": 1,
  "failed": 0,
  "results": [
    {
      "idempotency_key": "M7K3PXVQ4F2J",
      "action": "receive",
      "status_code": 200,
      "response": {"txn_id": "...", "balance_id": "..."},
      "replayed": false
    },
    {
      "idempotency_key": "...",
      "action": "issue",
      "status_code": 200,
      "response": {...},
      "replayed": true        // server replayed cached response
    }
  ]
}
```

**Important**: `accepted` + `replayed` + `failed` are
**per-item**; the HTTP response is always 200 (so a
malformed action in one row doesn't poison the whole
batch). The mobile client drops every row it sent
regardless of per-item outcome — the server cached even
4xx responses so a future replay of a known-bad request
returns the same shape rather than re-executing.

## MOB.3 Auth on mobile

The mobile app uses the existing dual-token model:

* **Device JWT** (long-lived, 90 days) issued by
  `POST /mes/devices/enroll` — operator scans a one-time
  QR shown in the web Devices admin page.
* **Session JWT** (8 h) issued by `POST /auth/operator-login`
  with a PIN.

Both tokens travel on every API call; the Scan endpoints
inherit the same auth interceptors.

## MOB.4 Operator flow

1. Sign in (PIN).
2. Station picker — pick a work centre **or** tap the new
   **QR icon** in the top-right to skip straight into Scan
   & voice.
3. Pick a tab (Resolve / Receive / Issue / Count / Voice).
4. Fill the form → tap the primary button → haptic +
   snackbar.
5. The action sits in the local outbox; the **cloud-sync**
   icon shows the pending count, and tapping it forces a
   drain.

## MOB.5 What the mobile app does *not* do (yet)

* **Camera QR scan widget** — text-input only on mobile;
  the web Scan page does have html5-qrcode + camera. A
  Flutter `mobile_scanner` shim would land in a follow-up.
* **PO OCR upload** — desktop only (MMI-I); the mobile
  app doesn't have a file-picker / camera-snap route to
  `/po/ocr-scan` yet.
* **Voice STT** — the parser is rule-based; the audio
  capture route exists in the existing
  `audio_recorder.dart` but isn't wired into the Scan
  voice tab.
* **Outbox surface** — the cloud-sync icon shows a count
  but there's no "view + edit + dismiss" screen for the
  pending rows.

---

# Phase MMI-X — Production Order → auto Material Request

The bridge between V2D-PPQ (production) and V2D-MMI
(materials). A supervisor stops typing material-request
lines by hand: one button on the production-order detail
panel walks the order's BoM and emits a DRAFT MR scaled to
`qty_planned × scrap_pct`.

## X.1 What it's for

Closes the long-standing gap where the floor had to read
the BoM off paper and re-type every component into a
material request. The auto-MR:

* Reads the production order's BoM (`po.bom_id` if set,
  else the default BoM for the variant / product).
* Creates one MR line per BoM component, qty =
  `(line.qty / bom.output_qty) × po.qty_planned × (1 + scrap_pct/100)`.
* Marks the MR with `source_doc_type="production_order"`
  + `production_order_id=po.id` so reports can trace
  consumption back to the originating PO.
* Lands as **DRAFT** — the supervisor or planner reviews +
  edits + walks through the standard MMI-B workflow
  (Submit → Approve → Reserve → Issue → Close). Nothing
  is auto-confirmed.

## X.2 Where it lives

**V2D-PPQ · Production**. Pick a production order in the
list, then in the right-hand detail pane click
**Request materials from BoM** (available on every status
— supervisors typically fire it after Release, but DRAFT
is also legal so a planner can stage the MR before the
floor commits).

## X.3 Worked example

**Setup**:

* Production order `PO-2026-W21-001` for 100 garments
  (variant `FG-SHIRT-M-V1`).
* Variant has a default BoM:
  * Line 1: `YRN-30s-V1` · 0.5 KG · 10% scrap.
  * Line 2: `TRIM-BUTTON-V1` · 2 PCS · 0% scrap.

**Input**: click **Request materials from BoM**. In the
modal:

```
Consuming location:  CUTTING-BENCH-1
Supply location:     MAIN-STORE-BIN-A  (optional but
                                         required before Reserve)
Machine (optional):  LOOM-12
```

Click **Create DRAFT request**.

**What the system does**

1. Resolves the BoM (the PO's `bom_id` is set, so that's
   used directly — falls back to variant-bound + then
   variant-NULL default if not).
2. For each BoM line, applies the scaling formula:
   * Yarn: `(0.5 / 1) × 100 × 1.10 = 55 KG`
   * Trim: `(2 / 1) × 100 × 1.00 = 200 PCS`
3. Calls `material_request_service.create_request` —
   identical to a hand-built request — with
   `request_type="PRODUCTION"`, `source_doc_type="production_order"`,
   `source_doc_id=PO-2026-W21-001`, `production_order_id=`
   same UUID.
4. The supervisor's `user_id` is stamped as
   `requested_by_user_id`.

**Output**: a toast `"Created MR-PO-PO-2026-W21-001-XXXXXX
· 2 line(s) · DRAFT — review on Material Requests."`
The Material Requests page now shows the new DRAFT row.

Open it: 2 lines, qtys as computed, notes carry the
breadcrumb `"PO PO-2026-W21-001 · BoM ... · seq 1 · scrap 10%"`.

Run the rest of the workflow exactly as for a hand-built
request — Submit → Approve → Reserve → Issue. The issue
hits `post_movement(ISSUE)` at the supply location which
drains FIFO valuation layers and reduces
`inventory_balance`.

## X.4 Failure modes

| What you see | Why | Fix |
|---|---|---|
| 409 "no active BoM found for production order ..." | The PO's variant has no BoM bound (variant-match or default) | Create a BoM for the variant or mark a product-level default BoM `is_default=true`. |
| 409 "qty_planned = 0" | The PO was created with zero qty | Edit the PO; this guard prevents the empty MR. |
| 422 missing `request_from_location_id` | The modal didn't let you submit without it; if you're hitting the API directly, pass the consuming location | Always pass it. |
| 404 unknown PO | The id in the URL doesn't exist in this tenant | Refresh the production list. |

## X.5 What this does *not* do (yet)

* **Multi-level explosion** — only first-level BoM
  components are requested. If a component has its own BoM
  (sub-assembly), the operator requests *that* via the
  sub-assembly's own production order + this same auto-MR
  button. Full multi-level material planning is the
  BoM-explosion-run page (§ MMI-E).
* **Aggregating multiple production orders** — each call
  creates one MR per PO. A future enhancement could pool
  several POs for the same week into a single MR.
* **Auto-Submit / Auto-Approve** — every auto-MR lands as
  DRAFT. The supervisor always reviews before the
  workflow advances; this is intentional given the
  potential for BoM data errors to inflate qtys.
* **Dedup against existing open MRs** — calling the
  endpoint twice for the same PO creates two distinct
  DRAFT MRs (number suffix is randomised so the unique
  constraint doesn't fire). Useful when the first MR was
  Cancelled and you need a fresh one; can produce
  duplicates if the operator double-clicks.

## X.6 IAM

```
production:order.request-materials  (workflow, no MFA)
```

The default tenant-admin grants it via `production:*`.
Carve it to supervisors + planners away from line operators.

---

# Cross-cutting features

## H.1 The `/inventory/balances` enrichment

After MMI-E the balances endpoint returns derived fields on
every row:

```json
{
  "id": "...",
  "product_variant_id": "...",
  "lot_id": null,
  "location_id": "...",
  "qty_primary": "100.000000",
  "qty_weight_kg": "0",
  "qty_length_m": "0",
  "qty_pieces": "0",
  "reserved_qty": "30.000000",
  "available_qty": "70.000000"
}
```

The Inventory page (`/inventory`) renders these in the same
table; cells where `reserved_qty > 0` get a coloured indicator.

## H.2 The `post_movement` central hook

Every stock movement — whether driven by MMI-B issue, MMI-D
adjustment post, a GRN receive, a production issue, or a
manual `/inventory/movements` POST — flows through one
function. That single hook:

1. Writes the `inventory_txn` row.
2. Updates `inventory_balance` (with the non-negative CHECK).
3. **MMI-F** — opens / drains valuation layers + writes
   consumption rows.

So the cost ledger, the balance ledger, and the txn ledger
stay perfectly in lockstep — there's no way to write one
without the others.

## H.3 Permission model summary

| Phase | New IAM verbs added |
|---|---|
| MMI-A | `inventory:item-category.*`, `inventory:reorder-policy.*`, `inventory:stock-count.*`, `inventory:stock-adjustment-doc.*`, `inventory:wastage-declaration.*`, `inventory:reservation.*`, `inventory:bom-explosion-run.*`, `inventory:qr-label.*` (CRUD + workflow verbs pre-allocated) |
| MMI-B | `inventory:material-request.{read,list,create,update,submit,approve,reject,reserve,issue,close,cancel}` |
| MMI-C | (transitions already pre-allocated in MMI-A) |
| MMI-D | `inventory:stock-adjustment-doc.{submit,reject,cancel}` + `inventory:wastage-declaration.{submit,approve,reject,post,cancel}` |
| MMI-E | (CRUD + release + run pre-allocated in MMI-A) |
| MMI-F | (no new verbs — movements use the existing `inventory:movement.*` set) |
| MMI-G | `inventory:replenishment.{read,list,refresh,acknowledge,convert,suppress}` |
| MMI-UX1 | `inventory:stock-count.reopen` |
| MMI-H | `inventory:qr-label.generate`, `inventory:scan.{receive,issue,count}`, `inventory:voice.{parse,execute}` |
| MMI-I | `purchase:po.ocr-scan` (pre-allocated in MI-1) |
| MMI-MOBILE | `inventory:scan.batch` |

A "tenant admin" role has `inventory:*` so all the above are
allowed out of the box. Tightening this is a separate IAM
concern — see the IAM admin guide.

## H.4 Errors you'll see and what they mean

| Status | Source | Typical reason | What to do |
|---|---|---|---|
| 400 | wastage endpoint | submitted `adjustment_type=EXPIRY` to `/wastage-declarations` | Use the general `/adjustments` surface, or fix the dropdown. |
| 403 | any | role lacks the required IAM verb | Have a tenant admin attach the verb to your role. |
| 404 | drawer / convert / release | document not found, or wastage-surface GET on a non-wastage doc | Refresh the page or switch surfaces. |
| 409 | submit/approve/reserve/issue/post/cancel | illegal transition in the current status, or stock would go negative | Read the message: it'll name the offending qty or status. |
| 422 | create / patch | schema validation failure (negative qty, malformed enum, etc.) | Fix the form input. |

---

# Quick-reference state diagrams

## Material Request (MMI-B)

```
DRAFT ─submit─▶ SUBMITTED ─approve─▶ APPROVED ─reserve─▶ RESERVED
                       │                                 │
                       ├─reject─▶ REJECTED               │
                       │                                 │
                       └────────────issue────────────────┴─▶ PARTIALLY_ISSUED ▶ ISSUED ─close─▶ CLOSED

(any non-terminal pre-CLOSED) ─cancel─▶ CANCELLED
```

## Stock Count (MMI-C)

```
PLANNED → IN_COUNT → VARIANCE_REVIEW → APPROVED → POSTED → CLOSED
                                                     │
(any non-terminal pre-POSTED) ──cancel──▶ CANCELLED  │
```

## Stock Adjustment / Wastage (MMI-D)

```
DRAFT → SUBMITTED → APPROVED → POSTED  ← terminal
            │           │
            └─reject─▶  REJECTED
            │
(DRAFT|SUBMITTED|APPROVED) ─cancel─▶ CANCELLED
```

## Reservation (MMI-E)

```
ACTIVE ──(qty issued ↑)──▶ PARTIALLY_ISSUED ──(qty fully issued)──▶ CLOSED
   │                              │
   └────────release────────┴──────▶ RELEASED
```

## Replenishment suggestion (MMI-G)

```
NEW ─ack─▶ ACKNOWLEDGED ─convert─▶ CONVERTED
 │              │
 ├─suppress─────┴──▶ SUPPRESSED
 │
 └─convert──▶ CONVERTED  (also legal from NEW)
```

---

# Appendix · Demo walkthrough end-to-end

A 10-minute exercise that touches every page:

1. **Item categories** — create `RAW` / `RAW-YRN`.
2. **Reorder policies** — set `YRN-30s-V1` at `BIN-A`,
   `min=100`, `max=500`, `reorder=100`, `safety=20`.
3. **Inventory movements** — receive 100 KG of yarn at
   `unit_cost=120` (creates a valuation layer).
4. **Valuation layers** — verify the new layer, total
   inventory value = 100 × 120 = ₹12,000.
5. **Material requests** — create a 30 KG request, supply
   from BIN-A. Submit → Approve → Reserve.
6. **Reservations** — see the 30 KG hold row appear.
7. **Balances** — `qty_primary=100`, `reserved_qty=30`,
   `available_qty=70`.
8. **Store issues** — issue 12 KG against the request.
   Balance drops to 88; reservation → PARTIALLY_ISSUED with
   `issued_qty=12`; COGS leg = 12 × 120 = ₹1,440.
9. **Issue the remaining 18 KG** — reservation CLOSED,
   request ISSUED, balance 70, total COGS for the two
   issues = ₹3,600.
10. **Close** the request.
11. **Replenishment** — re-run the engine. With 70 KG on
    hand and policy `trigger=120`, you'll see a HIGH-urgency
    NEW suggestion to order 430 KG. Acknowledge it; then
    raise a PO out-of-band and click **Convert** to attach
    the PO UUID.
12. **BoM explosion** — assuming a garment BoM exists,
    explode 100 garments. The yarn shortage will reflect
    the post-issue available qty (70 KG).
13. **Stock counts** — schedule a CYCLE count of `YRN-30s-V1`
    at BIN-A. System qty will be 70. Count physically (say
    you find 68 — 2 KG variance). Walk through Start →
    Review → Approve → Post → Close.
14. **Wastage** — record a 1 KG damage write-off via the
    wastage surface. Post; the balance drops to 67. The
    FIFO drain emits another COGS leg.
15. **Stock count reopen** — find the count from step 13.
    Click **Reopen to correct**, change the counted_qty
    from 68 to 66. Approve → Post again. Only the −2 KG
    delta is booked (the original −2 was already
    accounted for). Balance now 65.
16. **QR scan + voice** (MMI-H) — generate a `LOCATION`
    QR for BIN-A via curl, paste the code into the Scan
    & voice page's Resolve tab → see the location's
    on-hand context. Switch to the Voice tab, type
    `receive 5 KG of YRN-30s-V1 at BIN-A`, click Parse →
    Confirm + execute. Balance back to 70.
17. **PO Vision Scan** (MMI-I, if Gemini key is set) —
    upload a paper PO PDF on the Purchase Orders page,
    review the extracted body, fill any `needs`, save as
    DRAFT.
18. **Mobile shim** (MMI-MOBILE) — open the Flutter app,
    sign in, tap the QR icon, drive a Receive / Issue /
    Count via the touch-optimized tabs. Submit lands in
    the local outbox; toggle airplane mode + back to
    drain via `/scan/batch`.

By the end, every page in the module has been exercised
and the data is internally consistent across balances,
reservations, valuation layers, suggestions, the COGS
ledger, and the scan-idempotency cache.

---

# Gaps & Production Readiness

This section is the honest assessment. The MMI module ships
**eleven phases plus a UX backlog plus a mobile shim**, and
113 backend integration tests are green — but "tests pass"
≠ "safe to bet a textile mill on it next Monday morning."
Read this whole chapter before going live.

## What's solid

The fundamentals of inventory accounting are well-tested and
internally consistent:

* **Tenant isolation** — every MMI table has RLS enabled +
  a `tenant_id::text = current_setting('app.tenant_id')`
  policy. Crossing tenants in tests fails at the database
  layer, not the app layer.
* **Movement ledger correctness** — the central
  `post_movement` hook writes the txn, the balance, **and**
  the FIFO valuation layer atomically. The non-negative
  balance CHECK constraint stops any path (manual movement,
  material-request issue, stock-count post, adjustment post,
  scan-receive, scan-issue) from booking negative stock.
* **State-machine integrity** — every workflow doc
  (material request, stock count, stock adjustment,
  replenishment suggestion) refuses transitions that
  aren't legal in the current state, returning 409 with a
  readable message. The web UI grays out illegal buttons.
* **Idempotent retries** — the scan-batch endpoint caches
  per-item responses (including 4xx) for 24h. The mobile
  offline queue cannot double-execute a successful action
  even with aggressive retry.
* **Audit trail** — every workflow stamps `requested_at /
  approved_at / approved_by_user_id / posted_at / closed_at`.
  Reservations carry `source_doc_type + source_doc_id`.
  Valuation consumption rows carry `consuming_txn_id`. You
  can reconstruct who-did-what from the database alone.
* **IAM** — ~120 fine-grained verbs across the module. The
  default tenant-admin policy bundles them via `inventory:*`
  but you can carve role-specific subsets.

## Capability matrix — what's wired, what's deferred

The matrix below is the truthful state of each feature.
**Working** = the happy path runs end-to-end and tests
cover it. **Partial** = it ships but has caveats called
out below. **Deferred** = the migration / IAM verb exists
but the workflow code does not.

| Capability | State | Notes |
|---|---|---|
| Items master (`master.product`) with classification flags | Working | Three boolean flags drive picker filtering. |
| Item categories master | Working | Hierarchy + per-category defaults flow as advisory metadata; not yet enforced when an item is missing override. |
| Suppliers master + items M:N + CSV import | Working | CSV import is operator-pasted, not file-upload. |
| Reorder policies master | Working | One row per (variant, location) or tenant-wide. |
| Locations / Lots / Handling units CRUD | Working | UX1 added create buttons; HU barcode (EAN-13) was wired in earlier (Tally-lite P3). |
| Material Request → Approve → Reserve → Issue → Close | Working | Six legal transitions, 12 tests. |
| Store Issues page | Working | Web only; mobile uses the Scan / Issue tab. |
| Stock Count workflow (PLANNED → POSTED → CLOSED) | Working | Includes Reopen + delta-only re-post. |
| Stock Adjustment + Wastage docs | Working | One physical table, two surfaces, FIFO-aware post. |
| Reservations engine | Working | Active reservations reduce `available_qty`. Lot-pinned vs lot-agnostic split is honoured. |
| BoM explosion (multi-level) | Partial | `net = gross` until safety-stock + on-order rules land; depth limit is `max_depth=10`. Cycle detection is depth-bounded, not graph-aware. |
| FIFO valuation layers + COGS | Partial | Only FIFO is wired. `WEIGHTED_AVG` and `STANDARD` enum values are reserved but not implemented. |
| Replenishment engine (`POST /refresh`) | Partial | Available = on-hand − active reservations. **Open-PO / on-order accounting is not yet factored in**, so the engine may over-suggest right after you raise a PO. |
| Stock Transfers | Partial | Single-step "transfer" (atomic move, no in-transit). No transfer-doc / approval / split-receipt workflow. |
| Traceability explorer | Working | Read-only. Lineage is written by production / packing flows elsewhere; this page just renders it. |
| QR labels + Scan endpoints | Partial | No operator UI for **generating** labels in bulk; codes have to come from the API. No PDF / PNG label-print pipeline. |
| Voice parser | Partial | Rule-based regex. No LLM fallback; no multilingual; no domain-vocab tuning. Web mic uses the browser Web Speech API; mobile mic is not wired into the voice tab. |
| PO Vision Scan (Gemini) | Partial | One page per upload, no multi-page PDF. Confidence is coarse. Always lands DRAFT — no auto-confirm. Suppliers / variants are never auto-created. |
| Mobile Flutter app — scan + outbox | Partial | Camera-QR scan widget not wired (mobile is text-input only). PO OCR upload not wired. STT not wired. No view-pending-outbox screen. |
| Stock counts → variance posting | Working | Now emits ADJUST txns on `post` + delta-only on reopen+re-post. |
| Production order → auto Material Request | Working | One-click button on the PO detail pane explodes the BoM (single-level) and persists a DRAFT MR linked back via `source_doc_type='production_order'`. Workflow is identical to a hand-built MR thereafter. |
| BoM explosion `COMMITTED` mode | Deferred | Same walk as SIMULATION; auto-reservation seeding ships later. |
| **Scrap-sale workflow (MMI-J)** | Deferred | Wastage docs work; sale-of-scrap accounting is not yet a flow. |
| Mobile QR label print | Deferred | No PDF / PNG renderer; codes have to be hand-printed. |
| Open-PO / on-order accounting in replenishment | Deferred | Adds noise to the engine until it lands. |
| Multi-page PDF in PO OCR | Deferred | Only first page is sent to Gemini. |
| Frozen-during-count stock guard | Deferred | The `FROZEN` status from the stock_count enum is reachable but no guard blocks `post_movement` writes against a frozen location. |
| Approval thresholds for adjustments | Deferred | Every adjustment requires explicit Submit → Approve → Post; no auto-approve under N rupees. |

## Gaps that would bite in production

### 1. Open-PO / on-order is not in the replenishment formula

The engine triggers when `on_hand − active_reservations <
min + safety`. It does **not** look at open Purchase
Orders. If you raise a PO for 500 KG and then re-run the
engine before the GRN arrives, you'll see another HIGH /
CRITICAL suggestion for the same shortage. The planner
would have to manually mark each suggestion CONVERTED
(which is sticky across refresh and keeps the noise down)
— but if they don't, a junior buyer might double-order.

**Mitigation today**: train operators to **Convert** the
suggestion the moment the PO is raised. The convert
action takes the PO UUID + a free-form doc-type label so
auditing is still clean.

**Fix**: a follow-up phase reading
`SELECT SUM(qty_ordered - qty_received) FROM purchase.po_line WHERE status IN ('CONFIRMED', 'RECEIVING')`
into the engine's available formula.

### 2. No FROZEN-stock guard during a stock count

The state machine has a `FROZEN` status and a `freeze_stock`
boolean on `stock_count`. **Neither is enforced.** A
material-request issue or a stock transfer can still move
stock at the location while a count is in progress, which
makes the variance harder to interpret.

**Mitigation today**: schedule cycle counts at the end of
a shift, and freeze the location manually by telling
operators not to issue against it. **Don't run a full
count during a production shift.**

**Fix**: add a `post_movement` guard that 409s if any
`stock_count` row at the location is in
`{IN_COUNT, FROZEN, VARIANCE_REVIEW, APPROVED}`.

### 3. The QR label keyspace is per tenant but codes are not authenticated

`scan/resolve` only checks that the code exists in the
tenant. **Anyone who can read a printed label can resolve
it** to see the lot's grade / on-hand / shade. If the
mobile device is shared between roles, an operator who
shouldn't see costing data can still resolve a `VARIANT`
label and read its tenant-wide on-hand.

**Mitigation today**: bind devices to the right role via
device-token enrollment; rotate labels if they're physically
exposed outside the plant.

**Fix**: thread `inventory:qr-label.scan` through
`require_action` so a per-tenant policy can restrict
who can resolve which kinds. Same for resolve's context
fields — strip cost / grade for restricted roles.

### 4. PO OCR has no anti-fraud checks

Gemini extracts what's printed. There's nothing stopping
an operator from:

* Uploading a PO with inflated qtys (and the operator
  doesn't compare against the printed total before
  hitting Save).
* Re-uploading the same paper PO twice (the system
  doesn't dedup by document hash — you'd get two
  PO numbers if the operator typed different numbers).

**Mitigation today**: keep PO entry to a small role;
review every DRAFT before transitioning to CONFIRMED;
require a 4-eye approval flow (the existing PO state
machine has DRAFT → CONFIRMED but no auto-approval; this
is fine).

**Fix**: SHA-256 the uploaded file + warn the operator
when the same hash was already extracted in the past 30
days.

### 5. The voice parser is brittle

The grammar is regex. It handles the documented sentence
shapes; **anything else returns "action: null" or a
partial match**. There is no LLM fallback. The mic on
mobile isn't wired.

**Mitigation today**: train operators on the three
sentence templates; print a wallet card. Use the Scan
tabs for anything the parser refuses.

**Fix**: a follow-up phase routing through
`app.genai.client.generate_json` with a Gemini-Flash
prompt + the existing schema for higher-recall parsing.
The plumbing exists — only the call site is missing.

### 6. No deletion / archive for stale data

`scan_idempotency` has an `expires_at` column with a 24h
default — but **no sweep job deletes expired rows**. The
table will grow linearly until you write the cron job.
Same for `bom_explosion_run` (re-runs replace lines, but
old runs persist forever).

**Mitigation today**: run a manual DELETE quarterly until
the sweep ships:

```sql
DELETE FROM inventory.scan_idempotency WHERE expires_at < now();
```

**Fix**: an `arq` (or pg_cron) job that sweeps expired
rows nightly.

### 7. Multi-page PO OCR doesn't exist

`parse_po_image` sends one image blob to Gemini. A
3-page PO printed at PDF will get its first page extracted;
pages 2-3 are silently dropped. The operator might not
notice.

**Mitigation today**: ask suppliers to send one-page POs,
or stitch the PDF into a single tall image before upload.

**Fix**: in `parse_po_image`, use `pypdf` to split a PDF
into pages, send each as its own `Part`, merge the
returned `lines` arrays into one ParsedPo.

### 8. The mobile app's QR camera scan isn't wired

The web Scan page has html5-qrcode camera-scan buttons.
The mobile app — which is where the **shop floor**
actually scans things — is text-input only. Today
operators have to type 8 characters from a printed label.
That's slow and error-prone.

**Mitigation today**: print labels at large size + with
human-readable code below the QR; train operators to
type carefully.

**Fix**: add the `mobile_scanner` Flutter package and a
camera button next to each code field. ~50 lines.

### 9. No outbox-pending review screen on mobile

The mobile cloud-sync icon shows the pending count, but
there's no screen to see which rows are pending, edit
them, or delete a stuck row. If the network is down for
a long time, the operator has no visibility.

**Mitigation today**: when in doubt, force-drain via the
icon; if drain fails repeatedly, contact IT.

**Fix**: a "Pending uploads" route that lists outbox rows
with per-row delete + retry.

### 10. Reservation engine doesn't reduce `available_qty` for non-MR sources

The engine **only** creates reservations from material-
request `reserve` transitions. If you have a customer
order that "should reserve" stock without going through
an MR, the engine doesn't see it. The MMI-E reservation
table is generic (`source_doc_type + source_doc_id`) so
the API is there — but no Sales callsite posts to it yet.

**Partial mitigation today** — MMI-X (Production auto-MR)
closes half this gap: every released production order can
now spawn a DRAFT MR via the **Request materials from
BoM** button, which then reserves through the standard
flow. Sales-driven reservations are still missing.

**Fix**: when Sales confirms an order, post a reservation
row at the supply location keyed to the SO line.
Cancellation unwinds it.

## Is it usable in production?

**Short answer**: yes for a small / medium textile mill or
kitchen running an integrated shift pattern with **operators
you can train and a controller you can trust to review
DRAFTs**. It is **not** yet usable for a fully
unattended, high-throughput, multi-shift continuous-flow
plant — the gaps in §3 (label auth), §4 (PO fraud), §6
(data retention), and §10 (cross-module reservations)
each take a few days of focused work to close.

### Production-readiness checklist before going live

Tick every one of these before you let real money flow:

* [ ] **Gemini API key** is set in the prod env
      (`V2DTEX_GEMINI_API_KEY`) **and** rate limits are
      understood. Without the key, PO OCR returns 503;
      no other feature breaks.
* [ ] **`scan_idempotency` sweep** is scheduled (cron /
      pg_cron / arq job). The table grows otherwise.
* [ ] **Device enrollment** for every shop-floor handheld
      / phone has been done; device JWTs are stored in
      secure storage; rotation policy understood.
* [ ] **Backups** include the new tables:
      `material_request*`, `stock_count*`,
      `stock_adjustment_doc*`, `reservation`,
      `bom_explosion_run*`, `valuation_layer*`,
      `replenishment_suggestion`, `qr_label`,
      `scan_idempotency`.
* [ ] **RLS policies** verified on every new table —
      `psql` cross-tenant smoke test:
      `SELECT * FROM inventory.reservation WHERE
      tenant_id = '<other-tenant>';` should return 0.
* [ ] **IAM roles** customised — the default tenant-admin
      grants `inventory:*`. Carve `inventory:material-request.approve`
      / `inventory:stock-adjustment-doc.post` /
      `inventory:replenishment.suppress` away from line
      operators.
* [ ] **Stock-count freeze procedure** is documented for
      operators (since the system doesn't enforce it).
      Print the SOP.
* [ ] **Material Request approval flow** — does your
      tenant want every MR approved, or only over a qty
      threshold? Today every MR needs explicit approve.
      If you want auto-approve, that's a config + service
      tweak.
* [ ] **PO OCR review SOP** — operator + controller +
      4-eye sign-off on every DRAFT that came out of
      Gemini, **before** the PO is confirmed.
* [ ] **Mobile fall-back** — the keypad-entry flow works
      offline; ensure your handhelds have the latest APK
      and that the V2D_API_BASE points at the production
      FastAPI behind TLS.
* [ ] **Cost-on-receipt discipline** — make sure every
      RECEIPT carries `unit_cost`. The default is `0`,
      which means COGS = 0 for those layers, which
      silently understates expense.
* [ ] **Smoke-test the full demo walkthrough** (appendix
      below) on the staging tenant; numbers should match
      exactly.

### Recommended phase-2 work order

If you have engineering time to spend hardening MMI before
the next big push, this is the order I'd do it in:

1. **Open-PO accounting** in the replenishment engine (1 day) — biggest false-positive killer.
2. **`scan_idempotency` sweep** + **`bom_explosion_run`
   retention** (1 day) — operational hygiene.
3. **Stock-count FROZEN guard** in `post_movement` (1 day) — counter integrity.
4. **Mobile camera QR scan** via `mobile_scanner` (1 day) — operator velocity win.
5. **Mobile outbox-pending review screen** (1 day) — operator trust.
6. **Multi-page PO PDF** (1 day) — onboard tougher suppliers.
7. **PO upload SHA-256 dedup** (2 hours) — anti-fraud.
8. **Cross-module reservations** from sales / production confirms (2-3 days) — unblocks integrated planning.
9. **WAVG valuation** (2 days) — needed by some finance teams.
10. **Voice LLM fallback** via Gemini-Flash (1 day) — higher recall, optional feature flag.

Estimated total: **~2 weeks of focused work** to address
every § above. The current code is a strong foundation —
none of these gaps require schema rewrites, just additive
follow-ups.

---

*End of guide. For the architecture spec that drives this
rollout, see `docs/MMI/02.v2d-erp-mmi-stores-inventory-architecture.md`.*
