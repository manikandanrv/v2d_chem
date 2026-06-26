from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class InquiryIn(_Base):
    number: str
    customer_id: UUID
    summary: str | None = None
    status: str = Field(default="NEW", pattern=r"^(NEW|QUOTED|WON|LOST|CANCELLED)$")
    product_variant_id: UUID | None = None
    expected_qty: Decimal | None = None
    expected_uom_id: UUID | None = None
    target_delivery: date | None = None
    probability_pct: Decimal | None = None
    expires_at: date | None = None


class InquiryOut(InquiryIn):
    id: UUID


class CustomerScheduleIn(_Base):
    code: str
    name: str
    customer_id: UUID
    product_variant_id: UUID | None = None
    style_id: UUID | None = None
    period_kind: str = Field(pattern=r"^(WEEKLY|MONTHLY|QUARTERLY|CUSTOM)$")
    valid_from: date
    valid_to: date | None = None
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|ACTIVE|EXPIRED|CANCELLED)$")
    notes: str | None = None


class CustomerScheduleOut(CustomerScheduleIn):
    id: UUID


class CustomerScheduleBucketIn(_Base):
    customer_schedule_id: UUID
    period_start: date
    period_end: date
    qty: Decimal
    uom_id: UUID
    tier: str = Field(pattern=r"^(FIRM|FORECAST|TENTATIVE)$")
    delivery_date: date | None = None
    consumed_qty: Decimal = Decimal("0")


class CustomerScheduleBucketOut(CustomerScheduleBucketIn):
    id: UUID


class QuoteIn(_Base):
    number: str
    inquiry_id: UUID | None = None
    customer_id: UUID
    valid_until: date | None = None
    currency: str = "INR"
    total_amount: Decimal = Decimal("0")
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|SENT|ACCEPTED|REJECTED|EXPIRED)$")


class QuoteOut(QuoteIn):
    id: UUID


class SalesOrderIn(_Base):
    number: str
    customer_id: UUID
    quote_id: UUID | None = None
    plant_id: UUID | None = None
    currency: str = "INR"
    requested_delivery: date | None = None
    promised_delivery: date | None = None
    total_amount: Decimal = Decimal("0")
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|CONFIRMED|IN_PROGRESS|CLOSED|CANCELLED)$")
    notes: str | None = None


class SalesOrderOut(SalesOrderIn):
    id: UUID


class SalesOrderLineIn(_Base):
    """Either ``product_variant_id`` is supplied directly, or
    ``customer_article`` is given alongside the parent SO's customer; the
    service resolves the latter to an internal variant."""

    sales_order_id: UUID
    sequence: int
    customer_article: str | None = None
    product_variant_id: UUID | None = None
    qty_ordered: Decimal
    qty_shipped: Decimal = Decimal("0")
    uom_id: UUID
    unit_price: Decimal = Decimal("0")
    line_total: Decimal = Decimal("0")


class SalesOrderLineOut(_Base):
    id: UUID
    sales_order_id: UUID
    sequence: int
    customer_article: str | None = None
    product_variant_id: UUID
    qty_ordered: Decimal
    qty_shipped: Decimal
    uom_id: UUID
    unit_price: Decimal
    line_total: Decimal


class ReleaseIn(_Base):
    number: str
    sales_order_line_id: UUID
    qty: Decimal
    requested_date: date | None = None
    status: str = Field(default="PLANNED", pattern=r"^(PLANNED|RELEASED|FULFILLED|CANCELLED)$")


class ReleaseOut(ReleaseIn):
    id: UUID


class ShipmentIn(_Base):
    number: str
    sales_order_id: UUID
    customer_id: UUID
    dispatch_location_id: UUID
    carrier_id: UUID | None = None
    shipped_date: date | None = None
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|PICKED|SHIPPED|DELIVERED|CANCELLED)$")
    notes: str | None = None


class ShipmentOut(ShipmentIn):
    id: UUID


class ShipmentLineIn(_Base):
    shipment_id: UUID
    sequence: int
    sales_order_line_id: UUID
    product_variant_id: UUID
    lot_id: UUID | None = None
    qty_primary: Decimal
    primary_uom_id: UUID
    qty_weight_kg: Decimal | None = None
    qty_length_m: Decimal | None = None
    qty_pieces: Decimal | None = None


class ShipmentLineOut(ShipmentLineIn):
    id: UUID


class InvoiceStubIn(_Base):
    number: str
    sales_order_id: UUID | None = None
    shipment_id: UUID | None = None
    customer_id: UUID
    invoice_date: date | None = None
    currency: str = "INR"
    total_amount: Decimal = Decimal("0")
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|ISSUED|PAID|CANCELLED)$")


class InvoiceStubOut(InvoiceStubIn):
    id: UUID


class ClaimIn(_Base):
    number: str
    customer_id: UUID
    sales_order_id: UUID | None = None
    shipment_id: UUID | None = None
    lot_id: UUID | None = None
    reason: str | None = None
    requested_qty: Decimal | None = None
    is_quality_related: bool = False
    status: str = Field(default="OPEN", pattern=r"^(OPEN|INVESTIGATING|RESOLVED|REJECTED)$")


class ClaimOut(ClaimIn):
    id: UUID


class ShipmentShipResult(BaseModel):
    shipment_id: UUID
    posted_lines: int
    inventory_txn_ids: list[UUID]


# ---------------------------------------------------------------------------
# Phase 5a.2 — pricing engine
# ---------------------------------------------------------------------------


class PriceListIn(_Base):
    code: str
    name: str
    customer_id: UUID | None = None
    currency: str = "INR"
    valid_from: date | None = None
    valid_to: date | None = None
    is_default: bool = False
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|ACTIVE|ARCHIVED)$")
    notes: str | None = None


class PriceListOut(PriceListIn):
    id: UUID


class PriceListEntryIn(_Base):
    price_list_id: UUID
    product_variant_id: UUID | None = None
    min_qty: Decimal = Decimal("0")
    unit_price: Decimal
    discount_pct: Decimal = Decimal("0")
    valid_from: date | None = None
    valid_to: date | None = None
    notes: str | None = None


class PriceListEntryOut(PriceListEntryIn):
    id: UUID


class ResolvePriceIn(_Base):
    customer_id: UUID
    product_variant_id: UUID
    qty: Decimal = Decimal("1")
    as_of: date | None = None
    currency: str | None = None


class ResolvePriceOut(BaseModel):
    unit_price: Decimal | None
    discount_pct: Decimal | None
    effective_unit_price: Decimal | None
    currency: str | None
    price_list_id: UUID | None
    price_list_code: str | None
    entry_id: UUID | None
    source: str
    min_qty_tier: Decimal | None


# ---------------------------------------------------------------------------
# Phase 5a.3 — credit-limit enforcement
# ---------------------------------------------------------------------------


class CreditExposureOut(BaseModel):
    customer_id: UUID
    customer_code: str
    credit_limit: Decimal | None
    open_ar: Decimal
    open_so: Decimal
    exposure: Decimal
    available: Decimal | None


class ConfirmSalesOrderIn(_Base):
    override_credit: bool = False


class ConfirmSalesOrderOut(BaseModel):
    sales_order_id: UUID
    status: str
    so_total: Decimal
    exposure_before: CreditExposureOut
    credit_override_used: bool
