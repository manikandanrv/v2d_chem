"""V2D-CHM · BMF — Controlled batch manufacturing & process execution.

Schema: ``batch``

An approved ``formulation.formula_revision`` authorises a ``batch_order``.
The batch is executed through a ``batch_ticket`` of signed-off steps, with
raw-material charging by lot (tolerance-checked) and in-process parameter
capture (temperature / pH / viscosity / density / mix duration). On close
the batch materialises an output lot, draws a retained sample
automatically, and writes lot-to-lot genealogy.
"""

from datetime import date, datetime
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
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


class BatchOrder(Base, TenantMixin, TimestampMixin):
    __tablename__ = "batch_order"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_batch_order_number"),
        Index("ix_batch_order_status", "tenant_id", "status"),
        Index("ix_batch_order_revision", "tenant_id", "formula_revision_id"),
        {"schema": "batch"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    formula_revision_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("formulation.formula_revision.id", ondelete="RESTRICT"),
        nullable=False,
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL"),
    )
    target_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    target_uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"),
    )
    source: Mapped[str] = mapped_column(
        SAEnum("SALES", "FORECAST", "REPLENISH", name="bmf_order_source"),
        default="REPLENISH", nullable=False, server_default="REPLENISH",
    )
    sales_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.sales_order.id", ondelete="SET NULL"),
    )
    equipment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL"),
    )
    equipment_label: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(
        SAEnum(
            "PLANNED", "RELEASED", "IN_PROGRESS", "COMPLETED", "CLOSED", "CANCELLED",
            name="bmf_order_status",
        ),
        default="PLANNED", nullable=False, server_default="PLANNED",
    )
    planned_start: Mapped[date | None] = mapped_column(Date)
    planned_end: Mapped[date | None] = mapped_column(Date)
    output_lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    actual_yield_qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    notes: Mapped[str | None] = mapped_column(Text)


class BatchTicket(Base, TenantMixin, TimestampMixin):
    __tablename__ = "batch_ticket"
    __table_args__ = (
        Index("ix_batch_ticket_order", "tenant_id", "batch_order_id"),
        {"schema": "batch"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    batch_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("batch.batch_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum("OPEN", "IN_PROGRESS", "COMPLETED", "CANCELLED", name="bmf_ticket_status"),
        default="OPEN", nullable=False, server_default="OPEN",
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)


class BatchStepLog(Base, TenantMixin, TimestampMixin):
    __tablename__ = "batch_step_log"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "batch_ticket_id", "sequence",
            name="uq_batch_step_seq",
        ),
        Index("ix_batch_step_ticket", "tenant_id", "batch_ticket_id"),
        {"schema": "batch"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    batch_ticket_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("batch.batch_ticket.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    step_name: Mapped[str] = mapped_column(String(200), nullable=False)
    instruction: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str | None] = mapped_column(String(400))
    signed_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BatchMaterialCharge(Base, TenantMixin, TimestampMixin):
    __tablename__ = "batch_material_charge"
    __table_args__ = (
        Index("ix_batch_charge_ticket", "tenant_id", "batch_ticket_id"),
        {"schema": "batch"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    batch_ticket_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("batch.batch_ticket.id", ondelete="CASCADE"),
        nullable=False,
    )
    component_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"),
    )
    within_tolerance: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, server_default="true",
    )
    charged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    charged_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )


class InProcessObservation(Base, TenantMixin, TimestampMixin):
    __tablename__ = "in_process_observation"
    __table_args__ = (
        Index("ix_batch_obs_ticket", "tenant_id", "batch_ticket_id"),
        {"schema": "batch"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    batch_ticket_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("batch.batch_ticket.id", ondelete="CASCADE"),
        nullable=False,
    )
    parameter_code: Mapped[str] = mapped_column(String(40), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    value_text: Mapped[str | None] = mapped_column(String(200))
    unit: Mapped[str | None] = mapped_column(String(24))
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    captured_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )


class RetainedSample(Base, TenantMixin, TimestampMixin):
    __tablename__ = "retained_sample"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_batch_retained_code"),
        Index("ix_batch_retained_order", "tenant_id", "batch_order_id"),
        {"schema": "batch"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    batch_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("batch.batch_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(96), nullable=False)
    qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"),
    )
    location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL"),
    )
    drawn_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    retain_until: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        SAEnum("STORED", "CONSUMED", "DISPOSED", name="bmf_retained_status"),
        default="STORED", nullable=False, server_default="STORED",
    )
