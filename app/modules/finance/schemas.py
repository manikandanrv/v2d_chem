from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class GlAccountIn(_Base):
    code: str
    name: str
    type: str = Field(pattern=r"^(ASSET|LIABILITY|EQUITY|REVENUE|EXPENSE|CONTRA)$")
    parent_account_id: UUID | None = None
    is_active: bool = True
    description: str | None = None


class GlAccountOut(GlAccountIn):
    id: UUID


class JournalLineIn(_Base):
    sequence: int
    gl_account_id: UUID
    debit_amount: Decimal = Decimal("0")
    credit_amount: Decimal = Decimal("0")
    description: str | None = None
    cost_center: str | None = None
    plant_id: UUID | None = None


class JournalEntryIn(_Base):
    """Manual journal entry. Auto-posting hooks bypass this and call
    ``service.post_journal`` directly."""

    number: str | None = None
    entry_date: date
    description: str | None = None
    source_event: str | None = None
    source_entity_id: str | None = None
    currency: str = "INR"
    metadata: dict = {}
    lines: list[JournalLineIn]


class JournalLineOut(_Base):
    id: UUID
    journal_entry_id: UUID
    sequence: int
    gl_account_id: UUID
    debit_amount: Decimal
    credit_amount: Decimal
    description: str | None
    cost_center: str | None
    plant_id: UUID | None


class JournalEntryOut(_Base):
    id: UUID
    number: str
    entry_date: date
    description: str | None
    source_event: str | None
    source_entity_id: str | None
    currency: str
    status: str
    reversed_by_journal_id: UUID | None
    external_ref: str | None


class PostJournalOut(BaseModel):
    journal_entry_id: UUID
    number: str
    status: str
    line_count: int
    total_debit: Decimal
    total_credit: Decimal


class ReverseJournalIn(_Base):
    journal_entry_id: UUID
    description: str | None = None


class ExportJournalIn(_Base):
    journal_entry_ids: list[UUID]


class ExportJournalOut(BaseModel):
    exported: list[UUID]
    skipped: list[UUID]
    adapter: str


# ---------------------------------------------------------------------------
# Phase 4b — AR sub-ledger
# ---------------------------------------------------------------------------


class CustomerInvoiceLineIn(_Base):
    sequence: int | None = None
    product_variant_id: UUID | None = None
    description: str | None = None
    qty: Decimal
    uom_id: UUID | None = None
    unit_price: Decimal
    tax_rate: Decimal = Decimal("0")


class CustomerInvoiceIn(_Base):
    number: str
    customer_id: UUID
    sales_order_id: UUID | None = None
    shipment_id: UUID | None = None
    plant_id: UUID | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    payment_terms_days: int | None = None
    currency: str = "INR"
    notes: str | None = None
    lines: list[CustomerInvoiceLineIn]


class CustomerInvoiceLineOut(_Base):
    id: UUID
    invoice_id: UUID
    sequence: int
    product_variant_id: UUID | None
    description: str | None
    qty: Decimal
    uom_id: UUID | None
    unit_price: Decimal
    line_subtotal: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    line_total: Decimal


class CustomerInvoiceOut(_Base):
    id: UUID
    number: str
    customer_id: UUID
    sales_order_id: UUID | None
    shipment_id: UUID | None
    plant_id: UUID | None
    invoice_date: date
    due_date: date
    payment_terms_days: int
    currency: str
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    paid_total: Decimal
    balance: Decimal
    status: str
    posted_journal_id: UUID | None
    notes: str | None


class InvoiceFromShipmentIn(_Base):
    shipment_id: UUID
    number: str
    invoice_date: date | None = None
    payment_terms_days: int | None = None
    tax_rate: Decimal = Decimal("0")


class CustomerPaymentApplicationIn(_Base):
    invoice_id: UUID
    applied_amount: Decimal


class CustomerPaymentIn(_Base):
    number: str
    customer_id: UUID
    payment_date: date | None = None
    amount: Decimal
    currency: str = "INR"
    method: str = Field(default="NEFT", pattern=r"^(BANK|NEFT|RTGS|UPI|CARD|CHEQUE|CASH|OTHER)$")
    bank_gl_account_id: UUID | None = None
    reference: str | None = None
    notes: str | None = None
    applications: list[CustomerPaymentApplicationIn] = []


class CustomerPaymentApplyIn(_Base):
    applications: list[CustomerPaymentApplicationIn]


class CustomerPaymentApplicationOut(_Base):
    id: UUID
    payment_id: UUID
    invoice_id: UUID
    applied_amount: Decimal


class CustomerPaymentOut(_Base):
    id: UUID
    number: str
    customer_id: UUID
    payment_date: date
    amount: Decimal
    applied_total: Decimal
    currency: str
    method: str
    bank_gl_account_id: UUID | None
    reference: str | None
    status: str
    posted_journal_id: UUID | None
    notes: str | None


class ArAgingBuckets(BaseModel):
    CURRENT: Decimal
    D1_30: Decimal
    D31_60: Decimal
    D61_90: Decimal
    D90_PLUS: Decimal


class ArAgingRow(BaseModel):
    customer_id: UUID
    customer_code: str
    current: Decimal
    d1_30: Decimal
    d31_60: Decimal
    d61_90: Decimal
    d90_plus: Decimal
    total: Decimal
    invoice_count: int


class ArAgingOut(BaseModel):
    as_of: date
    total_outstanding: Decimal
    buckets: ArAgingBuckets
    rows: list[ArAgingRow]


class LatePaymentRiskOut(BaseModel):
    customer_id: UUID
    score: Decimal
    mean_days_late: Decimal
    paid_invoice_count: int
    overdue_open_count: int
    explanation: str


# ---------------------------------------------------------------------------
# Phase 4c — AP sub-ledger
# ---------------------------------------------------------------------------


class VendorInvoiceLineIn(_Base):
    sequence: int | None = None
    po_line_id: UUID | None = None
    product_variant_id: UUID | None = None
    description: str | None = None
    qty: Decimal
    uom_id: UUID | None = None
    unit_price: Decimal
    tax_rate: Decimal = Decimal("0")


class VendorInvoiceIn(_Base):
    number: str
    supplier_id: UUID
    purchase_order_id: UUID | None = None
    grn_id: UUID | None = None
    plant_id: UUID | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    payment_terms_days: int | None = None
    currency: str = "INR"
    notes: str | None = None
    ocr_source_ref: str | None = None
    ocr_confidence: Decimal | None = None
    lines: list[VendorInvoiceLineIn]


class VendorInvoiceLineOut(_Base):
    id: UUID
    invoice_id: UUID
    sequence: int
    po_line_id: UUID | None
    product_variant_id: UUID | None
    description: str | None
    qty: Decimal
    uom_id: UUID | None
    unit_price: Decimal
    line_subtotal: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    line_total: Decimal
    match_status: str | None


class VendorInvoiceOut(_Base):
    id: UUID
    number: str
    supplier_id: UUID
    purchase_order_id: UUID | None
    grn_id: UUID | None
    plant_id: UUID | None
    invoice_date: date
    due_date: date
    payment_terms_days: int
    currency: str
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    paid_total: Decimal
    balance: Decimal
    status: str
    match_summary: dict
    posted_journal_id: UUID | None
    ocr_source_ref: str | None
    ocr_confidence: Decimal | None
    notes: str | None


class VendorPaymentApplicationIn(_Base):
    invoice_id: UUID
    applied_amount: Decimal


class VendorPaymentIn(_Base):
    number: str
    supplier_id: UUID
    payment_date: date | None = None
    amount: Decimal
    currency: str = "INR"
    method: str = Field(default="NEFT", pattern=r"^(BANK|NEFT|RTGS|UPI|CARD|CHEQUE|CASH|OTHER)$")
    bank_gl_account_id: UUID | None = None
    reference: str | None = None
    notes: str | None = None
    applications: list[VendorPaymentApplicationIn] = []


# ---------------------------------------------------------------------------
# Phase Tally-lite P3 — DRAFT edit shapes (all fields optional)
# ---------------------------------------------------------------------------


class CustomerInvoicePatchIn(_Base):
    """PATCH body for DRAFT customer invoices. Every field optional;
    ``lines`` when present replaces existing rows in full (semantic
    documented on the route)."""
    number: str | None = None
    customer_id: UUID | None = None
    sales_order_id: UUID | None = None
    shipment_id: UUID | None = None
    plant_id: UUID | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    payment_terms_days: int | None = None
    currency: str | None = None
    notes: str | None = None
    lines: list[CustomerInvoiceLineIn] | None = None


class CustomerPaymentPatchIn(_Base):
    """PATCH body for DRAFT customer payments (header only)."""
    number: str | None = None
    customer_id: UUID | None = None
    payment_date: date | None = None
    amount: Decimal | None = None
    currency: str | None = None
    method: str | None = Field(default=None, pattern=r"^(BANK|NEFT|RTGS|UPI|CARD|CHEQUE|CASH|OTHER)$")
    bank_gl_account_id: UUID | None = None
    reference: str | None = None
    notes: str | None = None


class VendorInvoicePatchIn(_Base):
    """PATCH body for editable vendor invoices (status in DRAFT /
    MATCHED / ON_HOLD)."""
    number: str | None = None
    supplier_id: UUID | None = None
    purchase_order_id: UUID | None = None
    grn_id: UUID | None = None
    plant_id: UUID | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    payment_terms_days: int | None = None
    currency: str | None = None
    notes: str | None = None
    lines: list[VendorInvoiceLineIn] | None = None


class VendorPaymentPatchIn(_Base):
    """PATCH body for DRAFT vendor payments (header only)."""
    number: str | None = None
    supplier_id: UUID | None = None
    payment_date: date | None = None
    amount: Decimal | None = None
    currency: str | None = None
    method: str | None = Field(default=None, pattern=r"^(BANK|NEFT|RTGS|UPI|CARD|CHEQUE|CASH|OTHER)$")
    bank_gl_account_id: UUID | None = None
    reference: str | None = None
    notes: str | None = None


class VendorPaymentApplyIn(_Base):
    applications: list[VendorPaymentApplicationIn]


class VendorPaymentApplicationOut(_Base):
    id: UUID
    payment_id: UUID
    invoice_id: UUID
    applied_amount: Decimal


class VendorPaymentOut(_Base):
    id: UUID
    number: str
    supplier_id: UUID
    payment_date: date
    amount: Decimal
    applied_total: Decimal
    currency: str
    method: str
    bank_gl_account_id: UUID | None
    reference: str | None
    status: str
    posted_journal_id: UUID | None
    notes: str | None


class ApAgingRow(BaseModel):
    supplier_id: UUID
    supplier_code: str
    current: Decimal
    d1_30: Decimal
    d31_60: Decimal
    d61_90: Decimal
    d90_plus: Decimal
    total: Decimal
    invoice_count: int


class ApAgingOut(BaseModel):
    as_of: date
    total_outstanding: Decimal
    buckets: ArAgingBuckets  # same shape as AR — keep the alias
    rows: list[ApAgingRow]


class ApPaymentDueBucket(BaseModel):
    bucket_start: date
    bucket_end: date
    due_amount: Decimal
    invoice_count: int


class ApPaymentDueForecastOut(BaseModel):
    horizon_days: int
    as_of: date
    total_due: Decimal
    buckets: list[ApPaymentDueBucket]


class ExtractInvoiceIn(_Base):
    raw_text: str | None = None
    image_ref: str | None = None  # storage path / URL — provider-specific
    pdf_ref: str | None = None


class ExtractInvoiceOut(BaseModel):
    number: str
    confidence: Decimal
    extracted_total: str | None
    lines: list[dict]


# ---------------------------------------------------------------------------
# Phase 4d — continuous close + allocations
# ---------------------------------------------------------------------------


class PostingPeriodOut(_Base):
    id: UUID
    year_month: str
    status: str
    notes: str | None


class PeriodCloseIn(_Base):
    year_month: str
    notes: str | None = None


class TrialBalanceQueryIn(_Base):
    as_of: date | None = None
    from_date: date | None = None
    tag_filters: dict = {}


class TrialBalanceRow(BaseModel):
    gl_account_id: UUID
    code: str
    name: str
    type: str
    debit: Decimal
    credit: Decimal
    net: Decimal


class TrialBalanceOut(BaseModel):
    as_of: date
    from_date: date | None
    tag_filters: dict
    rows: list[TrialBalanceRow]
    total_debit: Decimal
    total_credit: Decimal
    is_balanced: bool


class AllocationTargetIn(_Base):
    tags: dict = {}
    weight: Decimal


class AllocationRuleIn(_Base):
    code: str
    name: str
    description: str | None = None
    source_account_tag: str
    source_filter_tags: dict = {}
    target_account_tag: str | None = None
    targets: list[AllocationTargetIn]
    priority: int = 100
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|ACTIVE|ARCHIVED)$")


class AllocationRuleOut(_Base):
    id: UUID
    code: str
    name: str
    description: str | None
    source_account_tag: str
    source_filter_tags: dict
    target_account_tag: str | None
    targets: list[dict]
    priority: int
    status: str


class AllocationRunIn(_Base):
    year_month: str


class AllocationRunOut(BaseModel):
    rule_id: UUID
    year_month: str
    source_total: Decimal
    lines: list[dict]
    balanced: bool
    journal_entry_id: UUID | None = None
    executed: bool = False
    note: str | None = None


# ============================================================
# Tally-lite Phase 0 — master schemas
# ============================================================


class VoucherTypeIn(_Base):
    code: str
    name: str
    nature: str = Field(pattern=r"^(ACCOUNTING|INVENTORY|BOTH)$")
    numbering_prefix: str | None = None
    base_account_id: UUID | None = None
    is_active: bool = True


class VoucherTypeOut(VoucherTypeIn):
    id: UUID
    is_system: bool


class CostCategoryIn(_Base):
    code: str
    name: str
    is_active: bool = True


class CostCategoryOut(CostCategoryIn):
    id: UUID


class CostCentreIn(_Base):
    code: str
    name: str
    cost_category_id: UUID | None = None
    parent_cost_centre_id: UUID | None = None
    is_active: bool = True


class CostCentreOut(CostCentreIn):
    id: UUID


class BankAccountIn(_Base):
    code: str
    name: str
    gl_account_id: UUID
    bank_name: str
    account_number: str
    ifsc: str | None = None
    branch: str | None = None
    currency: str = "INR"
    opening_balance: Decimal | None = None
    is_active: bool = True


class BankAccountOut(BankAccountIn):
    id: UUID


class GstTaxRateIn(_Base):
    code: str
    name: str
    cgst_pct: Decimal = Decimal("0")
    sgst_pct: Decimal = Decimal("0")
    igst_pct: Decimal = Decimal("0")
    cess_pct: Decimal = Decimal("0")
    valid_from: date
    valid_to: date | None = None
    is_active: bool = True


class GstTaxRateOut(GstTaxRateIn):
    id: UUID


# ============================================================
# Tally-lite Phase 1 — voucher entry schemas
# ============================================================


class VoucherLineIn(_Base):
    """A single line on a Tally voucher.

    The same line schema covers every voucher shape — extra fields are
    ignored when not relevant to the type, and validated server-side.

    Sales / Purchase / Notes: ``taxable`` + ``gst_rate_id``.
    Journal: ``debit_amount`` / ``credit_amount`` + ``tag`` or
    ``gl_account_id`` (like ``JournalLineIn``).
    Stock vouchers (Phase 1b):
      - STOCK_JOURNAL:  ``product_variant_id``, ``primary_uom_id``,
        ``qty_primary``, ``from_location_id``, ``to_location_id``,
        ``lot_id?``.
      - PHYSICAL_STOCK: ``product_variant_id``, ``primary_uom_id``,
        ``location_id``, ``counted_qty``, ``lot_id?``.
      - MATERIAL_IN:    ``product_variant_id``, ``primary_uom_id``,
        ``qty_primary``, ``to_location_id``, ``lot_id?``.
      - MATERIAL_OUT:   ``product_variant_id``, ``primary_uom_id``,
        ``qty_primary``, ``from_location_id``, ``lot_id?``.
    """

    # Sales / Purchase shape
    taxable: Decimal | None = None
    gst_rate_id: UUID | None = None
    narration: str | None = None
    # Journal pass-through shape
    sequence: int | None = None
    tag: str | None = None
    gl_account_id: UUID | None = None
    debit_amount: Decimal | None = None
    credit_amount: Decimal | None = None
    description: str | None = None
    cost_centre_id: UUID | None = None
    # Stock-voucher shape (Phase 1b)
    product_variant_id: UUID | None = None
    primary_uom_id: UUID | None = None
    qty_primary: Decimal | None = None
    counted_qty: Decimal | None = None
    location_id: UUID | None = None
    from_location_id: UUID | None = None
    to_location_id: UUID | None = None
    lot_id: UUID | None = None
    note: str | None = None


class VoucherCreateIn(_Base):
    """Tally-style voucher payload. Field semantics depend on the
    voucher type's ``nature`` and ``code`` — see ``service.create_voucher``."""

    voucher_type_id: UUID
    entry_date: date | None = None
    currency: str = "INR"
    number: str | None = None
    narration: str | None = None
    party_id: UUID | None = None
    party_state_code: str | None = None
    cash: bool = False
    via_bank: bool = False
    amount: Decimal | None = None  # Receipt / Payment / Contra
    direction: str | None = None  # Contra: CASH_TO_BANK | BANK_TO_CASH
    lines: list[VoucherLineIn] = []


class VoucherOut(_Base):
    """Lightweight view of the journal_entry that a voucher emitted."""

    id: UUID
    number: str
    entry_date: date
    description: str | None
    source_event: str | None
    currency: str
    status: str
    voucher_type_id: UUID | None


class GstSplitIn(_Base):
    """Pure preview of the GST split engine — useful for the voucher
    entry UX to show the operator the CGST/SGST/IGST/Cess breakdown
    before they commit."""

    taxable: Decimal
    gst_rate_id: UUID
    party_state_code: str | None = None


class GstSplitOut(_Base):
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal
    total_tax: Decimal
    grand_total: Decimal
    intra_state: bool
