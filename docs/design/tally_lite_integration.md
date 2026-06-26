# [V2D-ANC + V2D-MMI] Tally Prime Lite integration — design & phased plan

**Status:** strategy proposal · scoped from `docs/tally/TallyPrimeLiteRoadmap.md`.
**Author:** Claude (assist) · 2026-05-12.
**Suite alignment:** primarily **V2D-ANC** (accounting lite) with hooks into **V2D-MMI** (stores / stock) and **V2D-SNM** (sales vouchers).

This document maps Tally Prime concepts onto the existing V2D-ERP models, identifies the gaps that need new schema, and sequences the integration into phases that can ship without disrupting the AR/AP/GL surface already in production.

---

## 1. What we already have (don't re-build)

| Tally concept | V2D-ERP equivalent (today) | Status |
|---|---|---|
| **Ledger** | `finance.gl_account` (`code`, `name`, `type`, `parent_account_id`, `is_active`) | ✅ supports hierarchy via `parent_account_id` |
| **Group** (Sundry Debtors / Sundry Creditors / Bank Accounts / Cash-in-Hand / Duties & Taxes / etc.) | `finance.gl_account.parent_account_id` chains | ✅ — just need seeded group ledgers per tenant |
| **Voucher** (Sales / Purchase / Receipt / Payment / Journal / Contra / Debit Note / Credit Note) | `finance.journal_entry` + balanced `journal_line` rows | ⚠️ generic — no voucher-type discriminator yet |
| **Voucher reverse** | `finance.service.reverse_journal` | ✅ |
| **Customer (Sundry Debtor)** | `partner.customer` (with `credit_limit`, `payment_terms_days`, `tax_id`) | ✅ — `tax_id` repurposable for GSTIN |
| **Supplier (Sundry Creditor)** | `partner.supplier` (with `is_subcontractor`, `tax_id`) | ✅ |
| **Stock Item** | `master.product` + `master.product_variant` | ✅ — variants are the SKU level |
| **Godown** (storage location) | `inventory.location` (with `kind`: BIN/STAGING/DISPATCH/QC_HOLD) + parent `core.warehouse` | ✅ |
| **Stock voucher** (Stock Journal, Physical Stock, Material In/Out) | `inventory.inventory_txn` (kinds RECEIPT/CONSUME/PRODUCE/TRANSFER/ADJUST) | ✅ — no top-level "voucher" wrapper, but the txn equivalent exists |
| **Job work (Material Out / Material In)** | `production.subcontract_job` (SC1+SC2) + linked `inventory.inventory_txn` | ✅ |
| **AR invoice** | `finance.customer_invoice` + lines (with `tax_rate` per line, CGST/SGST split in `post_invoice`) | ✅ |
| **AP invoice** | `finance.vendor_invoice` + lines + 3-way match | ✅ |
| **Bill-wise / outstanding** | `customer_payment_application` / `vendor_payment_application` + AR/AP aging | ✅ |
| **Continuous close** | `finance.posting_period` (OPEN / SOFT_CLOSED / HARD_CLOSED) | ✅ — Phase 4d |
| **Tag-based allocations** (cost-centre overlap) | `finance.allocation_rule` + `journal_line.tags` JSON | ⚠️ partial cover — tag-based, not formal cost centres |
| **Trial balance / P&L / Balance sheet** | `finance.trial_balance` service + UI on `/finance · GL` | ✅ |
| **Reverse journal** | `finance.service.reverse_journal` | ✅ |
| **Inventory aging / movement** | `inventory.inventory_txn` history + analytics module | ✅ |

**Verdict:** the V2D GL kernel is already Tally-equivalent at the core. The missing parts are **opinionated masters** that Tally accountants expect (cost centre, bank account, HSN/SAC, GST rate, voucher type, stock group) plus the **GST computation engine** plumbing.

---

## 2. What's missing — the Tally-lite gap

### 2.1 Schema gaps

| Missing entity | Why Tally accountants need it | Closest V2D today |
|---|---|---|
| **`voucher_type`** master | Tally distinguishes Sales / Purchase / Receipt / Payment / Journal / Contra / Debit Note / Credit Note / Stock Journal / Physical Stock / Material In / Material Out — each with its own numbering series, default ledgers, and behaviour. | `journal_entry.source_event` (free-text); enough info to derive a voucher type but no formal master |
| **`cost_centre`** | Department, project, profit-centre dimensions. Tally allows allocating each line to one or more cost centres. | `journal_line.tags['cost_center']` JSON value |
| **`cost_category`** | Parent of cost centres (e.g. *"Department"* contains *Marketing / Production / Admin*). | none |
| **`bank_account`** | Ties a GL ledger to a bank account number, IFSC, branch, opening balance — for bank-rec workflows in Phase 2. | none — bank ledger is just a GL account |
| **`hsn_sac_code`** | GST classification per stock item / service. | none — only `tax_rate` lives on the invoice line |
| **`gst_tax_rate`** master | Catalogue of CGST/SGST/IGST/Cess rates with applicable-from dates. | none — tax_rate hard-coded on each line |
| **`stock_group`** | Hierarchical grouping of stock items (e.g. *Raw materials → Yarn → 30s cotton*); used for stock summary reporting. | `master.product.type` (string only) |
| **GSTIN** on Customer / Supplier | Per-party tax registration; drives CGST/SGST vs IGST split. | `partner.{customer,supplier}.tax_id` (generic string; could be repurposed) |
| **State** on Customer / Supplier address | Determines intra-state vs inter-state (CGST/SGST vs IGST). | `partner.{customer,supplier}.address` (JSON; the state may be inside) |

### 2.2 Engine gaps

| Missing capability | Notes |
|---|---|
| Voucher-type-aware **numbering series** | Tally numbers each voucher type independently (`S/2026-27/0042` for sales, `P/2026-27/0019` for purchase, etc.). V2D currently lets the caller supply a `number` per resource. |
| **GST split engine** | Given a customer's state + tenant's home state + tax rate → emit one of CGST+SGST (intra) or IGST (inter). Today `post_invoice` does a CGST/SGST split but doesn't yet honour IGST. |
| **Cost-centre allocation on voucher** | Today only the allocation-rule run touches `journal_line.tags`. Tally accountants expect to pick a cost centre on each voucher line as they enter it. |
| **Bank statement import + reconciliation** | Phase 2 work — needs the `bank_account` master first. |
| **GSTR-1 / GSTR-3B prep** | Phase 2 — aggregation queries over `customer_invoice` and `vendor_invoice` with HSN summaries. |
| **Stock summary report** | Phase 1 stretch — group-level inventory roll-ups. |

---

## 3. Proposed schema additions (Phase 0)

All under the existing `finance` and `inventory` schemas (no new Postgres schema needed).

### 3.1 `finance.voucher_type`

```python
class VoucherType(Base, TenantMixin, TimestampMixin):
    """Tally-style voucher classifier. Tenants ship with a default
    set seeded at bootstrap; ``is_system`` rows can't be deleted."""

    id: UUID
    code: str                       # SALES, PURCHASE, RECEIPT, PAYMENT, CONTRA, JOURNAL, DEBIT_NOTE, CREDIT_NOTE, STOCK_JOURNAL, PHYSICAL_STOCK, MATERIAL_IN, MATERIAL_OUT
    name: str                       # "Sales" / "Receipt voucher" / etc.
    nature: str                     # ACCOUNTING | INVENTORY | BOTH
    numbering_prefix: str | None    # "S/{FY}/{seq:04d}"
    base_account_id: UUID | None    # opinionated default (e.g. Sales ledger for SALES type)
    is_system: bool                 # cannot delete
    is_active: bool
```

### 3.2 `finance.cost_category` + `finance.cost_centre`

```python
class CostCategory(Base, TenantMixin, TimestampMixin):
    id: UUID
    code: str
    name: str
    is_active: bool

class CostCentre(Base, TenantMixin, TimestampMixin):
    id: UUID
    code: str
    name: str
    cost_category_id: UUID | None   # FK
    parent_cost_centre_id: UUID | None  # hierarchy
    is_active: bool
```

Backward-compat: the existing `journal_line.tags['cost_center']` JSON value continues to work for legacy entries. New `journal_line.cost_centre_id` column points at the formal entity when available.

### 3.3 `finance.bank_account`

```python
class BankAccount(Base, TenantMixin, TimestampMixin):
    id: UUID
    code: str                       # "HDFC-01"
    name: str                       # "HDFC Current Account · 50100012345678"
    gl_account_id: UUID             # FK to finance.gl_account (the ledger)
    bank_name: str
    account_number: str
    ifsc: str | None
    branch: str | None
    currency: str = "INR"
    opening_balance: Decimal | None
    is_active: bool
```

Phase 2's bank-rec module hangs off this.

### 3.4 `finance.gst_tax_rate` + `master.hsn_sac_code`

```python
class GstTaxRate(Base, TenantMixin, TimestampMixin):
    id: UUID
    code: str                       # "GST-5", "GST-12", "GST-18", "GST-28", "GST-0", "GST-EXEMPT"
    name: str
    cgst_pct: Decimal               # 2.5 for GST-5
    sgst_pct: Decimal               # 2.5 for GST-5
    igst_pct: Decimal               # 5.0 for GST-5 (mirrors total)
    cess_pct: Decimal               # default 0
    valid_from: date
    valid_to: date | None
    is_active: bool

class HsnSacCode(Base, TenantMixin, TimestampMixin):
    id: UUID
    code: str                       # "5208" (woven cotton), "998365" (textile finishing SAC)
    name: str
    kind: str                       # HSN | SAC
    default_gst_rate_id: UUID | None
    is_active: bool
```

`master.product` gets a nullable `hsn_sac_code_id` FK for default classification.

### 3.5 `master.stock_group`

```python
class StockGroup(Base, TenantMixin, TimestampMixin):
    id: UUID
    code: str
    name: str
    parent_stock_group_id: UUID | None   # hierarchy
    is_active: bool
```

`master.product` gets a nullable `stock_group_id` FK.

### 3.6 `journal_entry.voucher_type_id` + `journal_line.cost_centre_id`

New columns to wire the masters into postings. Both nullable for backward-compat.

### 3.7 GSTIN + state code on parties

`partner.customer` and `partner.supplier` get:
- `gstin: str | None` — 15-char GSTIN
- `state_code: str | None` — 2-digit GST state code (matches the first 2 digits of GSTIN)

The existing `tax_id` stays (it's used by non-Indian tenants for other tax IDs). New tenants populate `gstin` directly.

---

## 4. Phased delivery plan

### Phase 0 — Tally-lite foundations (this commit)

**Scope:** ship the schema additions in §3 + minimal CRUD. No new business logic; no UI yet (uses generic CRUD endpoints).

**Deliverables:**
- New `app.modules.tally_lite` package — or extend `finance` + `master` in place? Decision: **extend in place** (existing modules; no new top-level module). Adds new model classes inside `finance/models.py` and `master/models.py`.
- Alembic migration (one revision) with RLS + reverse downgrade.
- `_crud_router` mounts for each new master under existing routers.
- Seed helper that creates the 12 system voucher types + 6 default GST rates (0/5/12/18/28/exempt) at tenant bootstrap.
- 3-4 integration tests verifying the new tables wire correctly + the seed runs idempotently.

**Tests pass count target:** 252+ (current 252 + 4 new). No regression.

### Phase 1 — Tally-style voucher entry surface (next commit)

**Scope:** a single web page `/anc/vouchers` modelled on Tally's voucher entry form with type tabs (Sales/Purchase/Receipt/Payment/Contra/Journal/Debit Note/Credit Note).

**Deliverables:**
- New service functions in `finance.service`:
  - `create_voucher(voucher_type_id, lines, party_id?, inventory_lines?)` — emits a `JournalEntry` with the right CGST/SGST/IGST split based on customer state vs tenant state.
  - `compute_gst_split(lines, party_state, tenant_state, gst_rate)` — pure func.
  - `next_voucher_number(voucher_type_id, fy)` — Tally-style numbering.
- New endpoints: `POST/GET /api/v1/finance/vouchers`, `GET /api/v1/finance/vouchers/{id}`.
- Web: `/anc/vouchers` page (Tally-style F4/F5/F6/F7/F8/F9 keyboard nav).
- Stock voucher subset (Stock Journal, Physical Stock, Material In/Out) emits `inventory.inventory_txn` rows alongside the journal entry.
- Tally import: `POST /api/v1/finance/vouchers/import-tally` accepts the JSON export from Tally's `JSONExport` schema and creates draft vouchers.

### Phase 2 — Bank rec + GST returns

**Scope:**
- Bank statement import (CSV/XLSX) → fuzzy match → draft voucher proposals → operator approval.
- GSTR-1 + GSTR-3B aggregation views + JSON export aligned with GSTN spec.
- AR/AP follow-up bot (template-based reminders, with HITL approval).

### Phase 3 — Connected services

- e-Invoice + e-Way Bill integration via adapter pattern (mirrors the OCR adapter from Phase 4i).
- Direct bank payment initiation (host-to-host).
- Multi-country tax pluggable packs.

---

## 5. Implementation notes

### 5.1 Backward compatibility

- The existing AR/AP/GL surface continues to work unchanged. New `voucher_type_id` defaults to NULL on existing entries; new code treats NULL as the implicit "JOURNAL" voucher type.
- The existing `journal_line.tags` JSON keeps working; queries that filter by `cost_center` tag work even when the new `cost_centre_id` is NULL.
- The existing `tax_rate` on invoice lines stays. New GST split engine populates it from the `gst_tax_rate` master when an HSN/SAC is set.

### 5.2 Seed strategy

System voucher types are seeded at **migration time** as `INSERT … ON CONFLICT DO NOTHING` for *every existing tenant* so the running app picks them up immediately. New tenants get them at bootstrap.

GST tax rates (0/5/12/18/28/exempt) are seeded per-tenant via `scripts/seed_demo.py` only — they're optional and tenant-specific.

### 5.3 Test coverage

- Phase 0: model imports, alembic round-trip, CRUD on each new master, default voucher-type seed verification.
- Phase 1: GST split engine pure tests (intra-state, inter-state, exempt, multi-rate per voucher), end-to-end voucher creation + journal posting verification, Tally JSON import sample.
- Phase 2: bank-statement import test, GSTR-1 aggregation test against a seeded month.

### 5.4 Suite mapping

The Tally-lite work is the canonical V2D-ANC content; cost centres + GST flow into V2D-PPQ (production allocations) and V2D-SNM (sales pricing). The license gate in `app/middleware/license_gate.py` already routes `/finance/*` under V2D-ANC, so no gate changes needed.

---

## 6. Recommendation

**Phase 0 is mandatory** before any voucher UX work — without the masters, every voucher form has nothing to select from. Once Phase 0 lands, Phase 1's voucher entry page is the next milestone (~1 sprint of focused work). Phase 2 and Phase 3 are independent and can be sequenced based on customer pull (a tenant onboarding from Tally will want Phase 2 fast; greenfield tenants can defer it).

**Counter-arg:** if the immediate need is a *demo* of "V2D supports Tally-style accounting" without real data, Phase 0 alone is enough to show the Chart of Accounts, voucher type list, GST rate table, etc. The voucher entry page is the differentiating UX though — without it the integration feels skeletal.

---

*End of design study · awaits direction to schedule Phase 1.*
