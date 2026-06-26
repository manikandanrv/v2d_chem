"""Phase 2h Finance integration stubs.

Schema: finance

Three tables: ``gl_account`` (chart of accounts), ``journal_entry``
(header — date, source event, status), ``journal_line`` (debit/credit
amounts per account on the entry).

Design philosophy: this is a *stub* layer. Auto-posting hooks from
inventory/production/sales/purchase events write balanced journal
entries here. An adapter (``app.modules.finance.adapter``) optionally
forwards them to an external GL (SAP, Oracle, NetSuite, Tally, etc.).
The internal layer never replaces a real general ledger; it lets a
tenant trial-balance until they wire an adapter.
"""

from datetime import date as DateType, datetime as DateTimeType
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


ACCOUNT_TYPES = ("ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE", "CONTRA")
JOURNAL_STATES = ("DRAFT", "POSTED", "REVERSED", "EXPORTED")

# Phase 4b — AR sub-ledger states
INVOICE_STATES = ("DRAFT", "POSTED", "PARTIALLY_PAID", "PAID", "VOIDED", "CANCELLED")
PAYMENT_STATES = ("DRAFT", "POSTED", "VOIDED")
PAYMENT_METHODS = ("BANK", "NEFT", "RTGS", "UPI", "CARD", "CHEQUE", "CASH", "OTHER")
# Phase 4c — AP sub-ledger states. ``ON_HOLD`` is the 3-way-match
# fail state: invoice received but qty / unit-price / total falls
# outside the tenant's tolerance config; sits paused until a human
# reviews. ``MATCHED`` is the green path. POSTED applies after.
VENDOR_INVOICE_STATES = (
    "DRAFT",
    "MATCHED",
    "ON_HOLD",
    "POSTED",
    "PARTIALLY_PAID",
    "PAID",
    "VOIDED",
    "CANCELLED",
)


class GlAccount(Base, TenantMixin, TimestampMixin):
    """Chart of accounts. ``code`` is the human-readable identifier
    (e.g. 1100, 5000, 6300); each tenant defines its own structure.
    Auto-posting hooks rely on tenant-supplied account *codes* via the
    JSON config on ``core.tenant.settings`` — tenants without any
    config get a deterministic placeholder mapping (so the stubs work
    end-to-end without forcing a chart-of-accounts upload)."""

    __tablename__ = "gl_account"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_finance_gl_account_code"),
        Index("ix_finance_gl_account_type", "tenant_id", "type"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = mapped_column(SAEnum(*ACCOUNT_TYPES, name="gl_account_type"), nullable=False)
    parent_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.gl_account.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(400))


class JournalEntry(Base, TenantMixin, TimestampMixin):
    """A balanced posting. ``source_event`` records the upstream
    business event ("purchase.grn.posted", "sales.shipment.shipped",
    "production.output.declared", etc.) so an audit traces every
    posting back to a real-world action. ``source_entity_id`` lets the
    auditor click through to the GRN, shipment, etc."""

    __tablename__ = "journal_entry"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_finance_journal_entry_number"),
        Index("ix_finance_journal_entry_date", "tenant_id", "entry_date"),
        Index("ix_finance_journal_entry_status", "tenant_id", "status"),
        Index("ix_finance_journal_entry_source", "tenant_id", "source_event", "source_entity_id"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_date: Mapped[DateType] = mapped_column(Date, nullable=False)
    description: Mapped[str | None] = mapped_column(String(400))
    source_event: Mapped[str | None] = mapped_column(String(96))
    source_entity_id: Mapped[str | None] = mapped_column(String(96))
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*JOURNAL_STATES, name="journal_status"), default="DRAFT", nullable=False)
    reversed_by_journal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.journal_entry.id", ondelete="SET NULL")
    )
    external_ref: Mapped[str | None] = mapped_column(String(120))
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict, nullable=False)
    # Tally-lite Phase 0 — optional discriminator wiring this journal
    # back to a Tally-style VoucherType (Sales / Purchase / Receipt /
    # Payment / Journal / Contra / Debit Note / Credit Note / etc.).
    # NULL = generic journal (back-compat with every entry posted
    # before the migration).
    voucher_type_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.voucher_type.id", ondelete="SET NULL")
    )


class JournalLine(Base, TenantMixin):
    """Per-account leg. The ``CHECK`` constraint guarantees a row is
    either a debit-only or credit-only leg, never both populated; the
    posting service further enforces sum(debit) == sum(credit) per
    journal_entry."""

    __tablename__ = "journal_line"
    __table_args__ = (
        Index("ix_finance_journal_line_entry", "tenant_id", "journal_entry_id"),
        Index("ix_finance_journal_line_account", "tenant_id", "gl_account_id"),
        CheckConstraint(
            "(debit_amount = 0) <> (credit_amount = 0)",
            name="ck_finance_journal_line_one_side",
        ),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    journal_entry_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.journal_entry.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    gl_account_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.gl_account.id", ondelete="RESTRICT"),
        nullable=False,
    )
    debit_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    credit_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    description: Mapped[str | None] = mapped_column(String(400))
    cost_center: Mapped[str | None] = mapped_column(String(64))
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    # Phase 4d — multi-tag dimension. Replaces rigid SAP-style
    # cost-center / profit-center hierarchies. Free-form keys; queries
    # filter by exact-key match (``tags->>'cost_center' = 'MKT'``).
    # Legacy ``cost_center`` column kept for back-compat; new code
    # writes both for the transition window.
    tags: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # Set true when this line lands on an entry whose ``entry_date``
    # falls in a soft-closed period — auditors can filter for
    # "what posted after the books were declared closed?".
    late_post: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Tally-lite Phase 0 — formal cost-centre FK that complements the
    # legacy ``cost_center`` string + ``tags['cost_center']`` JSON
    # value. Optional; new vouchers pick one when the operator
    # selects from the cost-centre dropdown.
    cost_centre_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.cost_centre.id", ondelete="SET NULL")
    )


# ---------------------------------------------------------------------------
# Phase 4b — AR sub-ledger
# ---------------------------------------------------------------------------


class CustomerInvoice(Base, TenantMixin, TimestampMixin):
    """Header for a customer-facing invoice. Lifecycle:

    ``DRAFT`` (created) → ``POSTED`` (auto-emits a balanced
    Dr AR / Cr Revenue journal_entry via ``service.post_invoice``).
    Once payments arrive, status moves to ``PARTIALLY_PAID`` and
    ultimately ``PAID``. ``VOIDED`` is a soft-delete after posting.

    The optional ``shipment_id`` link lets the analytics layer
    join AR back into the order-to-cash trail; the optional
    ``sales_order_id`` is useful for invoices that cover multiple
    shipments (one SO, many invoices)."""

    __tablename__ = "customer_invoice"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_finance_customer_invoice_number"),
        Index("ix_finance_cust_invoice_customer", "tenant_id", "customer_id"),
        Index("ix_finance_cust_invoice_due", "tenant_id", "due_date"),
        Index("ix_finance_cust_invoice_status", "tenant_id", "status"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False
    )
    sales_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.sales_order.id", ondelete="SET NULL")
    )
    shipment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.shipment.id", ondelete="SET NULL")
    )
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    invoice_date: Mapped[DateType] = mapped_column(Date, nullable=False)
    due_date: Mapped[DateType] = mapped_column(Date, nullable=False)
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    paid_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(
        SAEnum(*INVOICE_STATES, name="customer_invoice_status"),
        default="DRAFT",
        nullable=False,
    )
    posted_journal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.journal_entry.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(String(1000))


class CustomerInvoiceLine(Base, TenantMixin):
    """One line per (variant, qty, price) on an invoice. Tax is
    captured per line as ``tax_rate`` (single GST-style rate per
    line for v1, per the design study). ``line_total`` =
    ``line_subtotal`` + ``tax_amount`` and is what hits the AR
    sub-ledger when the invoice posts."""

    __tablename__ = "customer_invoice_line"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "invoice_id", "sequence", name="uq_finance_cust_invoice_line_seq"
        ),
        Index("ix_finance_cust_invoice_line_invoice", "tenant_id", "invoice_id"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    invoice_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.customer_invoice.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    description: Mapped[str | None] = mapped_column(String(400))
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL")
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    line_subtotal: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("0"), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)


class CustomerPayment(Base, TenantMixin, TimestampMixin):
    """A receipt — money landed in our bank / cash drawer. Drafts
    are created when the receipt is logged (e.g. operations
    notices a UTR against an open invoice); ``POSTED`` flips the
    journal (Dr Cash / Bank, Cr AR for the applied portion;
    unapplied amount sits as a credit on the customer's account
    and does *not* hit AR until applied)."""

    __tablename__ = "customer_payment"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_finance_customer_payment_number"),
        Index("ix_finance_cust_payment_customer", "tenant_id", "customer_id"),
        Index("ix_finance_cust_payment_status", "tenant_id", "status"),
        Index("ix_finance_cust_payment_date", "tenant_id", "payment_date"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False
    )
    payment_date: Mapped[DateType] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    applied_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    method: Mapped[str] = mapped_column(
        SAEnum(*PAYMENT_METHODS, name="customer_payment_method"),
        default="NEFT",
        nullable=False,
    )
    bank_gl_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.gl_account.id", ondelete="SET NULL")
    )
    reference: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(
        SAEnum(*PAYMENT_STATES, name="customer_payment_status"),
        default="DRAFT",
        nullable=False,
    )
    posted_journal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.journal_entry.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(String(1000))


class CustomerPaymentApplication(Base, TenantMixin):
    """Links a payment to one or more invoices. ``applied_amount``
    on each row sums to ``customer_payment.applied_total``;
    anything beyond that on the parent payment is on-account
    (un-applied) credit. A payment can be DRAFT-applied freely;
    once posted, applications are immutable (further applications
    require a new payment row)."""

    __tablename__ = "customer_payment_application"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "payment_id",
            "invoice_id",
            name="uq_finance_cust_payment_app",
        ),
        Index(
            "ix_finance_cust_payment_app_invoice", "tenant_id", "invoice_id"
        ),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.customer_payment.id", ondelete="CASCADE"),
        nullable=False,
    )
    invoice_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.customer_invoice.id", ondelete="RESTRICT"),
        nullable=False,
    )
    applied_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)


# ---------------------------------------------------------------------------
# Phase 4c — AP sub-ledger
# ---------------------------------------------------------------------------


class VendorInvoice(Base, TenantMixin, TimestampMixin):
    """Header for a supplier-issued invoice. Two paths into the table:

    1. **Manual entry** — the AP clerk types it from paper.
    2. **OCR draft** — the invoice PDF is uploaded; the OCR adapter
       returns a draft VendorInvoice + lines for confirmation.

    A 3-way match runs at draft creation: each line is correlated to a
    ``po_line`` (and the cumulative GRN qty for that PO line). When
    qty / unit-price / total all sit inside the tenant's tolerance
    window the invoice flips to ``MATCHED``; otherwise it lands in
    ``ON_HOLD`` with the per-line discrepancies captured for the
    web reviewer.
    """

    __tablename__ = "vendor_invoice"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_finance_vendor_invoice_number"),
        Index("ix_finance_vend_invoice_supplier", "tenant_id", "supplier_id"),
        Index("ix_finance_vend_invoice_due", "tenant_id", "due_date"),
        Index("ix_finance_vend_invoice_status", "tenant_id", "status"),
        Index("ix_finance_vend_invoice_po", "tenant_id", "purchase_order_id"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="RESTRICT"), nullable=False
    )
    purchase_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.purchase_order.id", ondelete="SET NULL")
    )
    grn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.grn.id", ondelete="SET NULL")
    )
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    invoice_date: Mapped[DateType] = mapped_column(Date, nullable=False)
    due_date: Mapped[DateType] = mapped_column(Date, nullable=False)
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    paid_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(
        SAEnum(*VENDOR_INVOICE_STATES, name="vendor_invoice_status"),
        default="DRAFT",
        nullable=False,
    )
    match_summary: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    posted_journal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.journal_entry.id", ondelete="SET NULL")
    )
    ocr_source_ref: Mapped[str | None] = mapped_column(String(400))
    ocr_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    notes: Mapped[str | None] = mapped_column(String(1000))


class VendorInvoiceLine(Base, TenantMixin):
    """Per-line vendor-invoice detail. ``po_line_id`` is the anchor
    for the 3-way match; when present we cross-check qty +
    unit_price against the PO + the cumulative GRN."""

    __tablename__ = "vendor_invoice_line"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "invoice_id", "sequence", name="uq_finance_vendor_invoice_line_seq"
        ),
        Index("ix_finance_vend_invoice_line_invoice", "tenant_id", "invoice_id"),
        Index("ix_finance_vend_invoice_line_po_line", "tenant_id", "po_line_id"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    invoice_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.vendor_invoice.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    po_line_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.po_line.id", ondelete="SET NULL")
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    description: Mapped[str | None] = mapped_column(String(400))
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL")
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    line_subtotal: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("0"), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    match_status: Mapped[str | None] = mapped_column(String(16))  # MATCHED / OVER_QTY / OVER_PRICE / NO_PO_LINE


class VendorPayment(Base, TenantMixin, TimestampMixin):
    """Money leaving our bank — vendor payouts. Mirrors
    CustomerPayment in shape; the journal flips sign (Dr AP,
    Cr Cash/Bank)."""

    __tablename__ = "vendor_payment"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_finance_vendor_payment_number"),
        Index("ix_finance_vend_payment_supplier", "tenant_id", "supplier_id"),
        Index("ix_finance_vend_payment_status", "tenant_id", "status"),
        Index("ix_finance_vend_payment_date", "tenant_id", "payment_date"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="RESTRICT"), nullable=False
    )
    payment_date: Mapped[DateType] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    applied_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    method: Mapped[str] = mapped_column(
        SAEnum(*PAYMENT_METHODS, name="vendor_payment_method"),
        default="NEFT",
        nullable=False,
    )
    bank_gl_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.gl_account.id", ondelete="SET NULL")
    )
    reference: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(
        SAEnum(*PAYMENT_STATES, name="vendor_payment_status"),
        default="DRAFT",
        nullable=False,
    )
    posted_journal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.journal_entry.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(String(1000))


class VendorPaymentApplication(Base, TenantMixin):
    """Links a vendor payment to one or more vendor invoices."""

    __tablename__ = "vendor_payment_application"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "payment_id",
            "invoice_id",
            name="uq_finance_vend_payment_app",
        ),
        Index(
            "ix_finance_vend_payment_app_invoice", "tenant_id", "invoice_id"
        ),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.vendor_payment.id", ondelete="CASCADE"),
        nullable=False,
    )
    invoice_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.vendor_invoice.id", ondelete="RESTRICT"),
        nullable=False,
    )
    applied_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)


# ---------------------------------------------------------------------------
# Phase 4d — continuous close + tag-based allocations
# ---------------------------------------------------------------------------


PERIOD_STATES = ("OPEN", "SOFT_CLOSED", "HARD_CLOSED")
ALLOCATION_STATES = ("DRAFT", "ACTIVE", "ARCHIVED")


class PostingPeriod(Base, TenantMixin, TimestampMixin):
    """Lightweight monthly period gate. Three states:

      OPEN          — anything posts; no audit flag.
      SOFT_CLOSED   — posts allowed but ``journal_line.late_post=True``
                       so auditors can filter for late entries.
      HARD_CLOSED   — posts blocked entirely (raises 409).

    No SAP-style fiscal-year variants in v1; ``year_month`` is a
    plain ``YYYY-MM`` string. Tenants on a non-Apr-Mar fiscal year
    keep the same string layout."""

    __tablename__ = "posting_period"
    __table_args__ = (
        UniqueConstraint("tenant_id", "year_month", name="uq_finance_posting_period_ym"),
        Index("ix_finance_posting_period_state", "tenant_id", "status"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    year_month: Mapped[str] = mapped_column(String(7), nullable=False)  # "YYYY-MM"
    status: Mapped[str] = mapped_column(
        SAEnum(*PERIOD_STATES, name="posting_period_status"),
        default="OPEN",
        nullable=False,
    )
    soft_closed_at: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    hard_closed_at: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(1000))


class AllocationRule(Base, TenantMixin, TimestampMixin):
    """Driver-based allocation. Replaces SAP's rigid cost-center
    cycles (KSU3 / KSV5 / KSII).

    Worked example: rent goes from a single account
    (cost_center=ADMIN) to many cost centers proportional to
    headcount.

    Concretely, the rule says:

      * **Source filter** — pick GL lines for a given ``year_month``
        whose ``account_tag`` matches (e.g. RENT_EXPENSE) AND whose
        ``tags`` carry ``filter_tags`` (e.g. {"cost_center": "ADMIN"}).
      * **Target buckets** — list of ``(target_tags, weight)`` pairs.
        Weights sum to anything; the engine normalises.
      * **Run** posts a balanced reversal-and-reposting journal:
        Cr source account/tags (full amount), Dr target account /
        tags (each prorated). The source amount stays in books;
        the rule just *re-tags* it.

    Run order is the rule's ``priority`` (lower runs first) so chained
    allocations are deterministic."""

    __tablename__ = "allocation_rule"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_finance_allocation_rule_code"),
        Index("ix_finance_allocation_rule_status", "tenant_id", "status"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(400))
    source_account_tag: Mapped[str] = mapped_column(String(64), nullable=False)
    source_filter_tags: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    target_account_tag: Mapped[str | None] = mapped_column(String(64))
    targets: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    status: Mapped[str] = mapped_column(
        SAEnum(*ALLOCATION_STATES, name="allocation_rule_status"),
        default="DRAFT",
        nullable=False,
    )


# ============================================================
# Tally-lite Phase 0 — V2D-ANC foundation masters
# ============================================================
# See ``docs/design/tally_lite_integration.md`` for the full
# Tally→V2D mapping. These tables formalise concepts that V2D
# previously expressed via tags or generic JSON.

VOUCHER_TYPE_NATURE = ("ACCOUNTING", "INVENTORY", "BOTH")
VOUCHER_TYPE_CODES = (
    "SALES", "PURCHASE",
    "RECEIPT", "PAYMENT", "CONTRA",
    "JOURNAL",
    "DEBIT_NOTE", "CREDIT_NOTE",
    "STOCK_JOURNAL", "PHYSICAL_STOCK",
    "MATERIAL_IN", "MATERIAL_OUT",
)


class VoucherType(Base, TenantMixin, TimestampMixin):
    """Tally-style voucher classifier. The 12 system rows are seeded
    at migration time and cannot be deleted (``is_system=True``).
    Tenants may add custom voucher types (e.g. "Cash Sales", "Bank
    Receipt" sub-types) with their own numbering prefixes."""

    __tablename__ = "voucher_type"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_finance_voucher_type_code"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    nature: Mapped[str] = mapped_column(
        SAEnum(*VOUCHER_TYPE_NATURE, name="voucher_type_nature"),
        nullable=False,
    )
    numbering_prefix: Mapped[str | None] = mapped_column(String(64))
    base_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.gl_account.id", ondelete="SET NULL")
    )
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class CostCategory(Base, TenantMixin, TimestampMixin):
    """Tally cost-category — the parent of one or more cost centres.
    Examples: *Department*, *Project*, *Profit Centre*."""

    __tablename__ = "cost_category"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_finance_cost_category_code"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class CostCentre(Base, TenantMixin, TimestampMixin):
    """Tally cost-centre — a dimension on which postings get
    allocated. Hierarchical via ``parent_cost_centre_id``. Optional
    ``cost_category_id`` groups centres by purpose (e.g. all
    Department centres under one category)."""

    __tablename__ = "cost_centre"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_finance_cost_centre_code"),
        Index("ix_finance_cost_centre_category", "tenant_id", "cost_category_id"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    cost_category_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.cost_category.id", ondelete="SET NULL")
    )
    parent_cost_centre_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.cost_centre.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class BankAccount(Base, TenantMixin, TimestampMixin):
    """A real-world bank account, tied 1:1 to a Bank GL ledger. Used
    by Phase 2 bank reconciliation. Tenants may run multiple bank
    accounts (one HDFC current, one ICICI savings, one OD limit)."""

    __tablename__ = "bank_account"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_finance_bank_account_code"),
        Index("ix_finance_bank_account_gl", "tenant_id", "gl_account_id"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    gl_account_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.gl_account.id", ondelete="RESTRICT"),
        nullable=False,
    )
    bank_name: Mapped[str] = mapped_column(String(120), nullable=False)
    account_number: Mapped[str] = mapped_column(String(40), nullable=False)
    ifsc: Mapped[str | None] = mapped_column(String(20))
    branch: Mapped[str | None] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    opening_balance: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class GstTaxRate(Base, TenantMixin, TimestampMixin):
    """Catalogue of Indian GST rates (CGST+SGST for intra-state, IGST
    for inter-state). Tenants ship with defaults (0/5/12/18/28 +
    EXEMPT) but may add bespoke combinations (e.g. compensation
    cess on luxury goods)."""

    __tablename__ = "gst_tax_rate"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_finance_gst_tax_rate_code"),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    cgst_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False)
    sgst_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False)
    igst_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False)
    cess_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False)
    valid_from: Mapped[DateType] = mapped_column(Date, nullable=False)
    valid_to: Mapped[DateType | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
