"""Phase 1f: Production (MES).

Schema: production

A production order targets a ``master.product_variant``. The order's BOM and
routing are resolved (rule-based) from master data, and one operation row is
emitted per routing operation. Material issues consume input lots; outputs
produce a new FG lot whose traceability_link rows record the input -> output
genealogy. Subcontract jobs cover off-site work where a supplier transforms
a dispatched lot.

Outbox events written by the service: ``production.order.created`` and
``production.operation.completed``.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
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


DEMAND_STATES = ("NEW", "FIRMED", "CONSUMED", "CANCELLED")
PO_STATES = ("DRAFT", "RELEASED", "IN_PROGRESS", "COMPLETED", "CLOSED", "CANCELLED")
OP_STATES = ("PLANNED", "IN_PROGRESS", "COMPLETED", "SKIPPED")
SUBCON_STATES = ("PLANNED", "DISPATCHED", "RETURNED", "CLOSED", "CANCELLED")
DEMAND_SOURCES = ("SALES_ORDER", "FORECAST", "MANUAL", "PLANNING")
LOG_KINDS = ("OP_START", "OP_PAUSE", "OP_RESUME", "OP_END", "QTY_GOOD", "QTY_SCRAP")


class ProductionDemand(Base, TenantMixin, TimestampMixin):
    __tablename__ = "production_demand"
    __table_args__ = (
        Index("ix_production_demand_variant", "tenant_id", "product_variant_id"),
        Index("ix_production_demand_so_line", "tenant_id", "sales_order_line_id"),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    source: Mapped[str] = mapped_column(SAEnum(*DEMAND_SOURCES, name="demand_source"), nullable=False)
    sales_order_line_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.sales_order_line.id", ondelete="SET NULL")
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    needed_by: Mapped[Date | None] = mapped_column(Date)
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(SAEnum(*DEMAND_STATES, name="demand_status"), default="NEW", nullable=False)


class ProductionOrder(Base, TenantMixin, TimestampMixin):
    __tablename__ = "production_order"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_production_po_number"),
        Index("ix_production_po_status", "tenant_id", "status"),
        Index("ix_production_po_variant", "tenant_id", "product_variant_id"),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    demand_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("production.production_demand.id", ondelete="SET NULL")
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty_planned: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    qty_produced: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    bom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.bom.id", ondelete="SET NULL")
    )
    routing_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.routing.id", ondelete="SET NULL")
    )
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    planned_start: Mapped[Date | None] = mapped_column(Date)
    planned_end: Mapped[Date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(SAEnum(*PO_STATES, name="prod_po_status"), default="DRAFT", nullable=False)
    is_rework: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rework_source_inspection_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("quality.inspection_lot.id", ondelete="SET NULL")
    )


class ProductionOperation(Base, TenantMixin, TimestampMixin):
    __tablename__ = "production_operation"
    __table_args__ = (
        UniqueConstraint("tenant_id", "production_order_id", "sequence", name="uq_production_op_seq"),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    production_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    routing_operation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.routing_operation.id", ondelete="SET NULL")
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    work_center_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL")
    )
    qty_planned: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    qty_good: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    qty_scrap: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*OP_STATES, name="prod_op_status"), default="PLANNED", nullable=False)
    qc_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ProdOpLog(Base, TenantMixin):
    __tablename__ = "prod_op_log"
    __table_args__ = (
        Index("ix_production_op_log_op", "tenant_id", "production_operation_id"),
        Index("ix_production_op_log_kind", "tenant_id", "kind"),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    production_operation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_operation.id", ondelete="CASCADE"),
        nullable=False,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    kind: Mapped[str] = mapped_column(SAEnum(*LOG_KINDS, name="prod_op_log_kind"), nullable=False)
    operator_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    note: Mapped[str | None] = mapped_column(String(400))


class ProdMaterialIssue(Base, TenantMixin, TimestampMixin):
    __tablename__ = "prod_material_issue"
    __table_args__ = (
        Index("ix_production_mat_iss_po", "tenant_id", "production_order_id"),
        Index("ix_production_mat_iss_lot", "tenant_id", "lot_id"),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    production_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    production_operation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_operation.id", ondelete="SET NULL"),
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty_primary: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    qty_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    qty_length_m: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    inventory_txn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.inventory_txn.id", ondelete="SET NULL")
    )


class ProdOutput(Base, TenantMixin, TimestampMixin):
    __tablename__ = "prod_output"
    __table_args__ = (
        Index("ix_production_output_po", "tenant_id", "production_order_id"),
        Index("ix_production_output_lot", "tenant_id", "lot_id"),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    production_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    production_operation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_operation.id", ondelete="SET NULL"),
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="RESTRICT"), nullable=False
    )
    location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty_primary: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    qty_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    qty_length_m: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    qty_pieces: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    inventory_txn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.inventory_txn.id", ondelete="SET NULL")
    )


class SubcontractJob(Base, TenantMixin, TimestampMixin):
    __tablename__ = "subcontract_job"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_production_subcon_number"),
        Index("ix_production_subcon_supplier", "tenant_id", "supplier_id"),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    production_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    production_operation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_operation.id", ondelete="SET NULL"),
    )
    supplier_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("partner.supplier.id", ondelete="RESTRICT"),
        nullable=False,
    )
    dispatch_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    return_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*SUBCON_STATES, name="subcon_status"), default="PLANNED", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    primary_uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL")
    )
    dispatch_location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL")
    )
    subcontract_location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL")
    )
    # SC1 — cost reconciliation + AP-draft on close.
    expected_return_by: Mapped[Date | None] = mapped_column(Date)
    yield_pct_target: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    invoice_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("finance.vendor_invoice.id", ondelete="SET NULL"),
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SC2 — QC raised on return.
    inspection_lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("quality.inspection_lot.id", ondelete="SET NULL"),
    )


SUBCON_DEVIATION_KINDS = ("SHORTAGE", "DAMAGE", "OFF_SPEC")


class SubcontractRateCard(Base, TenantMixin, TimestampMixin):
    """SC1 — per-supplier × process-family × variant rate. Most-specific
    wins (variant+family > variant > family > supplier-only)."""

    __tablename__ = "subcontract_rate_card"
    __table_args__ = (
        Index(
            "ix_production_subcon_ratecard_supplier",
            "tenant_id",
            "supplier_id",
            "process_family",
        ),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    supplier_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("partner.supplier.id", ondelete="CASCADE"),
        nullable=False,
    )
    process_family: Mapped[str | None] = mapped_column(String(32))
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    rate: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    rate_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    valid_from: Mapped[Date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[Date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


class SubcontractDeviation(Base, TenantMixin, TimestampMixin):
    """SC1 — qty/quality deviations captured at return for cost recon."""

    __tablename__ = "subcontract_deviation"
    __table_args__ = (
        Index(
            "ix_production_subcon_deviation_job",
            "tenant_id",
            "subcontract_job_id",
        ),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    subcontract_job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.subcontract_job.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(
        SAEnum(*SUBCON_DEVIATION_KINDS, name="subcon_deviation_kind"),
        nullable=False,
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    claim_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    notes: Mapped[str | None] = mapped_column(String(400))
