"""Phase 2i BI / Analytics.

Schema: analytics

A small star schema: 6 dim_* tables (date, customer, article=variant,
plant, machine, supplier) and 4 fact_* tables (sales, production,
quality, maintenance). Source rows are flattened into the facts via
the ``analytics.service.refresh_*`` ETL helpers; KPI queries read only
the facts.

Why a separate star schema instead of querying source tables directly:
- KPI queries scan rows for whole quarters; fact tables are
  pre-aggregated and indexed for that.
- Source rows mutate (status flips, late-arriving updates). Facts are
  point-in-time; tenants who re-run a KPI a year later get the same
  number.
- Tenants can plug a downstream OLAP adapter (BigQuery, Snowflake,
  Looker) on the fact tables without exposing the OLTP schemas.
"""

from datetime import date as DateType
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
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


# --------------------------------------------------------------------------
# Dimensions
# --------------------------------------------------------------------------


class DimDate(Base, TenantMixin):
    """Calendar dimension. One row per date per tenant; pre-populated by
    ETL on first refresh and incrementally extended."""

    __tablename__ = "dim_date"
    __table_args__ = (
        UniqueConstraint("tenant_id", "date_key", name="uq_analytics_dim_date_key"),
        Index("ix_analytics_dim_date_iso", "tenant_id", "iso_year", "iso_week"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    date_key: Mapped[DateType] = mapped_column(Date, nullable=False)
    iso_year: Mapped[int] = mapped_column(Integer, nullable=False)
    iso_week: Mapped[int] = mapped_column(Integer, nullable=False)
    iso_dow: Mapped[int] = mapped_column(Integer, nullable=False)  # 1=Mon..7=Sun
    quarter: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    is_weekend: Mapped[bool] = mapped_column(Boolean, nullable=False)


class DimCustomer(Base, TenantMixin, TimestampMixin):
    __tablename__ = "dim_customer"
    __table_args__ = (
        UniqueConstraint("tenant_id", "customer_id", name="uq_analytics_dim_customer"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    incoterm: Mapped[str | None] = mapped_column(String(8))
    payment_terms_days: Mapped[int | None] = mapped_column(Integer)


class DimArticle(Base, TenantMixin, TimestampMixin):
    """Article = product_variant in OLTP terminology."""

    __tablename__ = "dim_article"
    __table_args__ = (
        UniqueConstraint("tenant_id", "product_variant_id", name="uq_analytics_dim_article"),
        Index("ix_analytics_dim_article_product", "tenant_id", "product_id"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product.id", ondelete="RESTRICT"), nullable=False
    )
    product_code: Mapped[str] = mapped_column(String(64), nullable=False)
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_type: Mapped[str] = mapped_column(String(16), nullable=False)
    variant_code: Mapped[str] = mapped_column(String(96), nullable=False)
    variant_name: Mapped[str] = mapped_column(String(240), nullable=False)
    gsm: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    width_cm: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))


class DimPlant(Base, TenantMixin, TimestampMixin):
    __tablename__ = "dim_plant"
    __table_args__ = (
        UniqueConstraint("tenant_id", "plant_id", name="uq_analytics_dim_plant"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    plant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)


class DimMachine(Base, TenantMixin, TimestampMixin):
    """Bound to ``planning.psm_machine`` (Phase 2e). Carries the
    process_family + work_center for KPI grouping."""

    __tablename__ = "dim_machine"
    __table_args__ = (
        UniqueConstraint("tenant_id", "psm_machine_id", name="uq_analytics_dim_machine"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    psm_machine_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("planning.psm_machine.id", ondelete="CASCADE"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    work_center_code: Mapped[str | None] = mapped_column(String(32))
    process_family: Mapped[str | None] = mapped_column(String(32))


class DimSupplier(Base, TenantMixin, TimestampMixin):
    __tablename__ = "dim_supplier"
    __table_args__ = (
        UniqueConstraint("tenant_id", "supplier_id", name="uq_analytics_dim_supplier"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    supplier_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)


# --------------------------------------------------------------------------
# Facts
# --------------------------------------------------------------------------


class FactSales(Base, TenantMixin):
    """One row per (sales_order_line × shipment_line) — i.e. each
    realised shipment increment. Promised vs. actual delivery dates +
    line revenue feed OTIF + margin KPIs."""

    __tablename__ = "fact_sales"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "sales_order_line_id", "shipment_line_id", name="uq_analytics_fact_sales"
        ),
        Index("ix_analytics_fact_sales_ship_date", "tenant_id", "shipped_date"),
        Index("ix_analytics_fact_sales_customer", "tenant_id", "customer_id"),
        Index("ix_analytics_fact_sales_article", "tenant_id", "product_variant_id"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    sales_order_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    sales_order_line_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    shipment_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    shipment_line_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    customer_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    plant_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    requested_delivery: Mapped[DateType | None] = mapped_column(Date)
    promised_delivery: Mapped[DateType | None] = mapped_column(Date)
    shipped_date: Mapped[DateType | None] = mapped_column(Date)
    qty_shipped: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    revenue: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    cogs: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    margin: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    is_on_time: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_in_full: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class FactProduction(Base, TenantMixin):
    """One row per production_operation. ``qty_planned``, ``qty_good``,
    ``qty_scrap``, planned vs. actual run minutes feed first-pass
    yield, plan adherence, and machine utilization."""

    __tablename__ = "fact_production"
    __table_args__ = (
        UniqueConstraint("tenant_id", "production_operation_id", name="uq_analytics_fact_prod_op"),
        Index("ix_analytics_fact_prod_completed", "tenant_id", "completed_date"),
        Index("ix_analytics_fact_prod_article", "tenant_id", "product_variant_id"),
        Index("ix_analytics_fact_prod_machine", "tenant_id", "psm_machine_id"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    production_order_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    production_operation_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    plant_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    work_center_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    psm_machine_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    completed_date: Mapped[DateType | None] = mapped_column(Date)
    qty_planned: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    qty_good: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    qty_scrap: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    planned_minutes: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    actual_minutes: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)


class FactQuality(Base, TenantMixin):
    """One row per inspection_lot."""

    __tablename__ = "fact_quality"
    __table_args__ = (
        UniqueConstraint("tenant_id", "inspection_lot_id", name="uq_analytics_fact_quality"),
        Index("ix_analytics_fact_quality_date", "tenant_id", "inspected_date"),
        Index("ix_analytics_fact_quality_kind", "tenant_id", "kind"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    inspection_lot_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    product_variant_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    inspected_date: Mapped[DateType | None] = mapped_column(Date)
    defect_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    qty_inspected_m: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    # Phase Tally-lite P3 (S2): materialised DHU (Defects per Hundred
    # Units) for the quality dashboard. Stored 4dp so the BI tool can
    # render it without recomputing on every read. ``NULL`` when the
    # inspection-lot has no qty_inspected_m (zero-divide guard).
    dhu_value: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))


class FactMaintenance(Base, TenantMixin):
    """One row per work_order. Gives MTTR / breakdown frequency / labor
    minutes by asset."""

    __tablename__ = "fact_maintenance"
    __table_args__ = (
        UniqueConstraint("tenant_id", "work_order_id", name="uq_analytics_fact_maintenance"),
        Index("ix_analytics_fact_maintenance_completed", "tenant_id", "completed_date"),
        Index("ix_analytics_fact_maintenance_kind", "tenant_id", "kind"),
        {"schema": "analytics"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    work_order_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    psm_machine_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    breakdown_severity: Mapped[str | None] = mapped_column(String(16))
    completed_date: Mapped[DateType | None] = mapped_column(Date)
    downtime_minutes: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
