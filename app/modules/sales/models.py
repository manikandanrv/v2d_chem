"""Phase 1e: Sales.

Schema: sales

Flow: Inquiry -> Quote -> SalesOrder -> Release(s) -> Shipment(s) -> InvoiceStub.
Claims are post-shipment QC/return artefacts. Customer article numbers resolve
to internal ``master.product_variant`` ids via ``master.customer_article_link``
during SO line entry; the resolved variant is stored on the line so downstream
modules never need to re-resolve.
"""

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


INQ_STATES = ("NEW", "QUOTED", "WON", "LOST", "CANCELLED")
QUOTE_STATES = ("DRAFT", "SENT", "ACCEPTED", "REJECTED", "EXPIRED")
SO_STATES = ("DRAFT", "CONFIRMED", "IN_PROGRESS", "CLOSED", "CANCELLED")
REL_STATES = ("PLANNED", "RELEASED", "FULFILLED", "CANCELLED")
SHIP_STATES = ("DRAFT", "PICKED", "SHIPPED", "DELIVERED", "CANCELLED")
INV_STATES = ("DRAFT", "ISSUED", "PAID", "CANCELLED")
CLAIM_STATES = ("OPEN", "INVESTIGATING", "RESOLVED", "REJECTED")
SCHEDULE_PERIODS = ("WEEKLY", "MONTHLY", "QUARTERLY", "CUSTOM")
SCHEDULE_STATES = ("DRAFT", "ACTIVE", "EXPIRED", "CANCELLED")
SCHEDULE_TIERS = ("FIRM", "FORECAST", "TENTATIVE")
# Phase 5a.2 — pricing engine
PRICE_LIST_STATES = ("DRAFT", "ACTIVE", "ARCHIVED")


class Inquiry(Base, TenantMixin, TimestampMixin):
    __tablename__ = "inquiry"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_sales_inquiry_number"),
        Index("ix_sales_inquiry_customer", "tenant_id", "customer_id"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False
    )
    summary: Mapped[str | None] = mapped_column(String(400))
    status: Mapped[str] = mapped_column(SAEnum(*INQ_STATES, name="inq_status"), default="NEW", nullable=False)
    # Phase 2c.2: forward-looking demand-signal fields
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    expected_qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    expected_uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL")
    )
    target_delivery: Mapped[Date | None] = mapped_column(Date)
    probability_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    expires_at: Mapped[Date | None] = mapped_column(Date)


class Quote(Base, TenantMixin, TimestampMixin):
    __tablename__ = "quote"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_sales_quote_number"),
        Index("ix_sales_quote_inquiry", "tenant_id", "inquiry_id"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    inquiry_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.inquiry.id", ondelete="SET NULL")
    )
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False
    )
    valid_until: Mapped[Date | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*QUOTE_STATES, name="quote_status"), default="DRAFT", nullable=False)


class SalesOrder(Base, TenantMixin, TimestampMixin):
    __tablename__ = "sales_order"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_sales_so_number"),
        Index("ix_sales_so_customer", "tenant_id", "customer_id"),
        Index("ix_sales_so_status", "tenant_id", "status"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False
    )
    quote_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.quote.id", ondelete="SET NULL")
    )
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    requested_delivery: Mapped[Date | None] = mapped_column(Date)
    promised_delivery: Mapped[Date | None] = mapped_column(Date)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*SO_STATES, name="so_status"), default="DRAFT", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


class SalesOrderLine(Base, TenantMixin):
    __tablename__ = "sales_order_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sales_order_id", "sequence", name="uq_sales_so_line_seq"),
        Index("ix_sales_so_line_variant", "tenant_id", "product_variant_id"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    sales_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.sales_order.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    customer_article: Mapped[str | None] = mapped_column(String(96))
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty_ordered: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    qty_shipped: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)


class Release(Base, TenantMixin, TimestampMixin):
    """Schedule call-off against a confirmed sales order. Multiple releases per
    SO line allow staggered shipping windows."""

    __tablename__ = "release"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_sales_release_number"),
        Index("ix_sales_release_so_line", "tenant_id", "sales_order_line_id"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    sales_order_line_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("sales.sales_order_line.id", ondelete="CASCADE"),
        nullable=False,
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    requested_date: Mapped[Date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(SAEnum(*REL_STATES, name="rel_status"), default="PLANNED", nullable=False)


class Shipment(Base, TenantMixin, TimestampMixin):
    __tablename__ = "shipment"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_sales_shipment_number"),
        Index("ix_sales_shipment_so", "tenant_id", "sales_order_id"),
        Index("ix_sales_shipment_status", "tenant_id", "status"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    sales_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.sales_order.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False
    )
    dispatch_location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    carrier_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.carrier.id", ondelete="SET NULL")
    )
    shipped_date: Mapped[Date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(SAEnum(*SHIP_STATES, name="ship_status"), default="DRAFT", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


class ShipmentLine(Base, TenantMixin):
    __tablename__ = "shipment_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "shipment_id", "sequence", name="uq_sales_ship_line_seq"),
        Index("ix_sales_ship_line_lot", "tenant_id", "lot_id"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    shipment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.shipment.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    sales_order_line_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("sales.sales_order_line.id", ondelete="RESTRICT"),
        nullable=False,
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    qty_primary: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    qty_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    qty_length_m: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    qty_pieces: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))


class InvoiceStub(Base, TenantMixin, TimestampMixin):
    __tablename__ = "invoice_stub"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_sales_invoice_number"),
        Index("ix_sales_invoice_so", "tenant_id", "sales_order_id"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    sales_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.sales_order.id", ondelete="SET NULL")
    )
    shipment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.shipment.id", ondelete="SET NULL")
    )
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_date: Mapped[Date | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*INV_STATES, name="inv_status"), default="DRAFT", nullable=False)


class Claim(Base, TenantMixin, TimestampMixin):
    __tablename__ = "claim"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_sales_claim_number"),
        Index("ix_sales_claim_so", "tenant_id", "sales_order_id"),
        {"schema": "sales"},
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
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    reason: Mapped[str | None] = mapped_column(String(400))
    requested_qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    is_quality_related: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*CLAIM_STATES, name="claim_status"), default="OPEN", nullable=False)


# ---------------------------------------------------------------------------
# Phase 2c.2: customer schedules (regular buyer call-offs / blanket orders)
# ---------------------------------------------------------------------------


class CustomerSchedule(Base, TenantMixin, TimestampMixin):
    """A recurring/blanket commitment from a customer. One row per
    (customer, variant or style) with rolling buckets in
    :class:`CustomerScheduleBucket`."""

    __tablename__ = "customer_schedule"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_sales_cust_schedule_code"),
        Index("ix_sales_cust_schedule_customer", "tenant_id", "customer_id"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    style_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.style.id", ondelete="SET NULL")
    )
    period_kind: Mapped[str] = mapped_column(SAEnum(*SCHEDULE_PERIODS, name="cs_period_kind"), nullable=False)
    valid_from: Mapped[Date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[Date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(SAEnum(*SCHEDULE_STATES, name="cs_status"), default="DRAFT", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000))


class CustomerScheduleBucket(Base, TenantMixin):
    __tablename__ = "customer_schedule_bucket"
    __table_args__ = (
        Index("ix_sales_cs_bucket_schedule", "tenant_id", "customer_schedule_id"),
        Index("ix_sales_cs_bucket_period", "tenant_id", "period_start"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_schedule_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("sales.customer_schedule.id", ondelete="CASCADE"),
        nullable=False,
    )
    period_start: Mapped[Date] = mapped_column(Date, nullable=False)
    period_end: Mapped[Date] = mapped_column(Date, nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    tier: Mapped[str] = mapped_column(SAEnum(*SCHEDULE_TIERS, name="cs_tier"), nullable=False)
    delivery_date: Mapped[Date | None] = mapped_column(Date)
    consumed_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)


# ---------------------------------------------------------------------------
# Phase 5a.2 — pricing engine
# ---------------------------------------------------------------------------


class PriceList(Base, TenantMixin, TimestampMixin):
    """Header of a customer-pricing scope. ``customer_id == NULL`` is
    a *default* list applied to every customer that has no
    customer-specific list. ``is_default=True`` on a default list
    marks it as the fallback when no other list matches.

    Validity window (``valid_from`` / ``valid_to``) carves a date
    range; entries within the list still carry their own per-row
    window. Currency must match the SO currency at resolve time."""

    __tablename__ = "price_list"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_sales_price_list_code"),
        Index("ix_sales_price_list_customer", "tenant_id", "customer_id"),
        Index("ix_sales_price_list_status", "tenant_id", "status"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    customer_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="CASCADE")
    )
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    valid_from: Mapped[Date | None] = mapped_column(Date)
    valid_to: Mapped[Date | None] = mapped_column(Date)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(
        SAEnum(*PRICE_LIST_STATES, name="price_list_status"),
        default="DRAFT",
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(String(400))


class PriceListEntry(Base, TenantMixin, TimestampMixin):
    """One row per (variant, qty-tier) within a list.

    ``product_variant_id == NULL`` is a list-wide catch-all (rare;
    used when a tenant wants a flat % uplift across the catalogue
    via the resolver's qty-tier fallthrough). Multiple entries per
    variant cover qty-break tiers — the resolver picks the row
    with the largest ``min_qty`` whose value is still ≤ requested
    qty."""

    __tablename__ = "price_list_entry"
    __table_args__ = (
        Index("ix_sales_price_entry_list", "tenant_id", "price_list_id"),
        Index("ix_sales_price_entry_variant", "tenant_id", "product_variant_id"),
        {"schema": "sales"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    price_list_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("sales.price_list.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="CASCADE"),
    )
    min_qty: Mapped[Decimal] = mapped_column(
        Numeric(20, 6), default=Decimal("0"), nullable=False
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), default=Decimal("0"), nullable=False
    )
    valid_from: Mapped[Date | None] = mapped_column(Date)
    valid_to: Mapped[Date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(String(400))
