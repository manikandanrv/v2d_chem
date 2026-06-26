"""Phase 1i: Costing.

Schema: costing

A ``cost_version`` is a snapshot of standard costs (and the labor + overhead
rates used to compute them). ``std_cost_component`` rows hold either
purchased-component unit costs (input) or produced-variant rolled-up
components (output: MATERIAL, LABOR, OVERHEAD). ``actual_cost_component``
rows are accumulated from production_material_issue + prod_op_log when a
production order completes; ``cost_variance`` projects std-vs-actual deltas.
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
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


VERSION_STATES = ("DRAFT", "ACTIVE", "ARCHIVED")
COST_KINDS = ("MATERIAL", "LABOR", "OVERHEAD", "PURCHASE_PRICE")
VARIANCE_STATES = ("OPEN", "REVIEWED", "CLOSED")


class CostVersion(Base, TenantMixin, TimestampMixin):
    __tablename__ = "cost_version"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_costing_version_code"),
        {"schema": "costing"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    valid_from: Mapped[DateType | None] = mapped_column(Date)
    valid_to: Mapped[DateType | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    labor_rate_per_minute: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    overhead_pct: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*VERSION_STATES, name="cost_version_status"), default="DRAFT", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class StdCostComponent(Base, TenantMixin):
    """One row per (version, variant, cost_kind). For purchased materials
    we store ``PURCHASE_PRICE`` rows as inputs; rollup writes MATERIAL,
    LABOR, OVERHEAD rows as outputs."""

    __tablename__ = "std_cost_component"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "cost_version_id",
            "product_variant_id",
            "cost_kind",
            name="uq_costing_std_cost_component",
        ),
        Index("ix_costing_std_variant", "tenant_id", "product_variant_id"),
        {"schema": "costing"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    cost_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("costing.cost_version.id", ondelete="CASCADE"), nullable=False
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    cost_kind: Mapped[str] = mapped_column(SAEnum(*COST_KINDS, name="cost_kind"), nullable=False)
    qty_per_unit: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("1"), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(String(400))


class ActualCostComponent(Base, TenantMixin, TimestampMixin):
    __tablename__ = "actual_cost_component"
    __table_args__ = (
        Index("ix_costing_actual_po", "tenant_id", "production_order_id"),
        Index("ix_costing_actual_kind", "tenant_id", "cost_kind"),
        {"schema": "costing"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    production_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    cost_kind: Mapped[str] = mapped_column(
        SAEnum(*COST_KINDS, name="cost_kind", create_type=False), nullable=False
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(96))
    notes: Mapped[str | None] = mapped_column(String(400))


class CostVariance(Base, TenantMixin, TimestampMixin):
    __tablename__ = "cost_variance"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "production_order_id",
            "cost_version_id",
            "cost_kind",
            name="uq_costing_variance_key",
        ),
        Index("ix_costing_variance_po", "tenant_id", "production_order_id"),
        {"schema": "costing"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    production_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    cost_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("costing.cost_version.id", ondelete="RESTRICT"),
        nullable=False,
    )
    cost_kind: Mapped[str] = mapped_column(
        SAEnum(*COST_KINDS, name="cost_kind", create_type=False), nullable=False
    )
    std_amount: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    actual_amount: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    variance_amount: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*VARIANCE_STATES, name="cost_variance_status"), default="OPEN", nullable=False)
