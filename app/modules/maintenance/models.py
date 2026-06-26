"""Phase 2f Plant Maintenance.

Schema: maintenance

5 tables: ``asset`` (the physical machine + cost / install info),
``maintenance_plan`` (preventive schedule definitions: interval +
checklist + duration), ``work_order`` (a scheduled or breakdown WO),
``breakdown_event`` (immediate failure log), ``part_usage`` (consumed
inventory parts on a WO).

Cross-module: a posted ``breakdown_event`` reduces ``planning.pcm_capacity``
on the affected machine for the affected period. The hook is
service-layer; the maintenance module owns the breakdown event, the
planning service owns the capacity adjustment.
"""

from datetime import date as DateType, datetime as DateTimeType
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
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


ASSET_KINDS = ("LOOM", "DYE_MACHINE", "FINISHING", "CUTTING", "SEWING", "PRINTING", "OTHER")
ASSET_STATES = ("ACTIVE", "OUT_OF_SERVICE", "RETIRED")
PLAN_KINDS = ("TIME_BASED", "USAGE_BASED", "CONDITION_BASED")
WO_KINDS = ("PREVENTIVE", "CORRECTIVE", "INSPECTION", "BREAKDOWN")
WO_STATES = ("DRAFT", "SCHEDULED", "IN_PROGRESS", "COMPLETED", "CANCELLED")
BREAKDOWN_SEVERITY = ("MINOR", "MAJOR", "CRITICAL")


class Asset(Base, TenantMixin, TimestampMixin):
    """Physical machine. Bound 1:1 to a ``planning.psm_machine`` (where
    PSM cares) and to a ``core.work_center`` (where capacity lives)."""

    __tablename__ = "asset"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_maintenance_asset_code"),
        Index("ix_maintenance_asset_psm_machine", "tenant_id", "psm_machine_id"),
        Index("ix_maintenance_asset_status", "tenant_id", "status"),
        {"schema": "maintenance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    kind: Mapped[str] = mapped_column(SAEnum(*ASSET_KINDS, name="asset_kind"), nullable=False)
    work_center_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL")
    )
    psm_machine_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("planning.psm_machine.id", ondelete="SET NULL")
    )
    serial_number: Mapped[str | None] = mapped_column(String(96))
    manufacturer: Mapped[str | None] = mapped_column(String(120))
    install_date: Mapped[DateType | None] = mapped_column(Date)
    purchase_cost: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    status: Mapped[str] = mapped_column(SAEnum(*ASSET_STATES, name="asset_status"), default="ACTIVE", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000))


class MaintenancePlan(Base, TenantMixin, TimestampMixin):
    """Preventive maintenance plan. ``interval_days`` for time-based,
    ``interval_hours`` for usage-based; either may be NULL when the
    other applies. ``duration_minutes`` lets the planner pre-compute
    capacity blocks. ``checklist`` JSON is a free-form task list the
    technician walks during the WO."""

    __tablename__ = "maintenance_plan"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_maintenance_plan_code"),
        Index("ix_maintenance_plan_asset", "tenant_id", "asset_id"),
        {"schema": "maintenance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("maintenance.asset.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(SAEnum(*PLAN_KINDS, name="maintenance_plan_kind"), nullable=False)
    interval_days: Mapped[int | None] = mapped_column(Integer)
    interval_hours: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    duration_minutes: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("60"), nullable=False)
    next_due_date: Mapped[DateType | None] = mapped_column(Date)
    last_completed_date: Mapped[DateType | None] = mapped_column(Date)
    checklist: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class WorkOrder(Base, TenantMixin, TimestampMixin):
    """A maintenance task — preventive (from a plan), corrective (manual),
    inspection, or breakdown (from a breakdown_event)."""

    __tablename__ = "work_order"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_maintenance_wo_number"),
        Index("ix_maintenance_wo_asset", "tenant_id", "asset_id"),
        Index("ix_maintenance_wo_status", "tenant_id", "status"),
        Index("ix_maintenance_wo_kind", "tenant_id", "kind"),
        {"schema": "maintenance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("maintenance.asset.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(SAEnum(*WO_KINDS, name="wo_kind"), nullable=False)
    maintenance_plan_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("maintenance.maintenance_plan.id", ondelete="SET NULL")
    )
    breakdown_event_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("maintenance.breakdown_event.id", ondelete="SET NULL")
    )
    scheduled_start: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    scheduled_end: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    actual_start: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    actual_end: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    technician_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(SAEnum(*WO_STATES, name="wo_status"), default="DRAFT", nullable=False)
    description: Mapped[str | None] = mapped_column(String(2000))
    completed_notes: Mapped[str | None] = mapped_column(String(2000))


class BreakdownEvent(Base, TenantMixin, TimestampMixin):
    """An unplanned failure. When posted, the service hook reduces
    ``planning.pcm_capacity`` on the affected machine for the period
    starting at ``occurred_at``."""

    __tablename__ = "breakdown_event"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_maintenance_breakdown_number"),
        Index("ix_maintenance_breakdown_asset", "tenant_id", "asset_id"),
        Index("ix_maintenance_breakdown_severity", "tenant_id", "severity"),
        {"schema": "maintenance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("maintenance.asset.id", ondelete="RESTRICT"), nullable=False
    )
    severity: Mapped[str] = mapped_column(
        SAEnum(*BREAKDOWN_SEVERITY, name="breakdown_severity"), nullable=False
    )
    occurred_at: Mapped[DateTimeType] = mapped_column(DateTime(timezone=True), nullable=False)
    expected_downtime_minutes: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=Decimal("0"), nullable=False
    )
    reported_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    description: Mapped[str | None] = mapped_column(String(2000))
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    resolved_at: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))


class PartUsage(Base, TenantMixin):
    """Inventory parts consumed on a WO. Each row optionally posts a
    CONSUME inventory_txn for traceability of MRO consumption against
    spare-parts stock."""

    __tablename__ = "part_usage"
    __table_args__ = (
        Index("ix_maintenance_part_usage_wo", "tenant_id", "work_order_id"),
        Index("ix_maintenance_part_usage_variant", "tenant_id", "product_variant_id"),
        {"schema": "maintenance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    work_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("maintenance.work_order.id", ondelete="CASCADE"),
        nullable=False,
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
    location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL")
    )
    inventory_txn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.inventory_txn.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(String(400))
