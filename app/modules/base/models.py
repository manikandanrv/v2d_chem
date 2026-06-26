"""Phase 1a: Base / Foundation models.

Schemas:
- core: org_unit, plant, warehouse, work_center, calendar, shift, uom, uom_conversion
- partner: customer, supplier, carrier, agent

Notes:
- All tables tenant-scoped (RLS) except those already exempted in Phase 0.
- ``code`` columns are uppercase strings, unique within (tenant, parent).
- UoM conversions are directional and item-optional. A NULL ``product_variant_id``
  is the global default for that uom pair; per-variant rows override it.
"""

from datetime import date, time
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Time,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


class OrgUnit(Base, TenantMixin, TimestampMixin):
    """Generic organisational unit (company / division / department / cost center)."""

    __tablename__ = "org_unit"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_core_org_unit_code"),
        Index("ix_core_org_unit_parent", "tenant_id", "parent_id"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    parent_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.org_unit.id", ondelete="SET NULL")
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Plant(Base, TenantMixin, TimestampMixin):
    __tablename__ = "plant"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_core_plant_code"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    org_unit_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.org_unit.id", ondelete="SET NULL")
    )
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)
    address: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Warehouse(Base, TenantMixin, TimestampMixin):
    __tablename__ = "warehouse"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_core_warehouse_code"),
        Index("ix_core_warehouse_plant", "tenant_id", "plant_id"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    plant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default="STD", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


# Phase Tally-lite P3 (smalls) — process_family vocabulary. The textile
# manufacturing flow goes through these stages in canonical order. New
# stages must be appended to the tuple (alembic ADD VALUE keeps existing
# tenants forward-compatible). "OTHER" is the back-stop for tenant-
# specific stages that don't fit the canonical list — keeps the column
# strict without forcing a migration for every edge case.
PROCESS_FAMILIES = (
    # Full names (preferred for new code)
    "SPINNING", "KNITTING", "WEAVING", "DYEING", "FINISHING",
    "CUTTING", "SEWING", "PRESSING", "EMBROIDERY", "PRINTING",
    "WASHING", "PACKING", "SHIPPING",
    # Short / verb forms — pre-existing tenant data + legacy test
    # fixtures use these. Keep both legal so the vocabulary covers
    # the common industry shorthand without forcing a rename.
    "SPIN", "KNIT", "WEAVE", "DYE", "FINISH",
    "CUT", "SEW", "PRESS", "PACK",
    "EMBROID", "PRINT", "WASH", "SHIP",
    # Catch-all
    "QC", "OTHER",
)


class WorkCenter(Base, TenantMixin, TimestampMixin):
    """A grouping of machines used for capacity rough-cuts and routing operations."""

    __tablename__ = "work_center"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_core_work_center_code"),
        Index("ix_core_work_center_plant", "tenant_id", "plant_id"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    plant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    process_family: Mapped[str] = mapped_column(
        SAEnum(*PROCESS_FAMILIES, name="process_family", create_type=False),
        nullable=False,
    )
    capacity_per_hour: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    capacity_uom: Mapped[str | None] = mapped_column(String(16))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


# V2D-MMI · MI-1 — first-class machine master.
#
# Distinct from ``planning.psm_machine`` (which is a scheduling
# artifact). Material Requests + Material Issues attach to a Machine
# so the operator can see which physical asset consumed a lot. A
# Machine optionally references ``maintenance.asset`` so MTTR /
# breakdown rollups see the same row.

MACHINE_STATES = ("ACTIVE", "MAINTENANCE", "DECOMMISSIONED")


class Machine(Base, TenantMixin, TimestampMixin):
    """A single physical machine on a plant floor. Lives under a
    WorkCenter; capacity / asset-id are optional. The Machine table
    is queryable from production (material issue → machine), from
    planning (psm_machine.core_machine_id wires the scheduler to the
    master row), and from maintenance (work_order.asset_id ↔
    Machine.asset_id)."""

    __tablename__ = "machine"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_core_machine_code"),
        Index("ix_core_machine_plant", "tenant_id", "plant_id"),
        Index("ix_core_machine_work_center", "tenant_id", "work_center_id"),
        Index("ix_core_machine_status", "tenant_id", "status"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    plant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="RESTRICT"), nullable=False,
    )
    work_center_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="RESTRICT"), nullable=False,
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    machine_type: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(
        SAEnum(*MACHINE_STATES, name="machine_status", create_type=False),
        default="ACTIVE", nullable=False,
    )
    capacity_per_hour: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    capacity_uom: Mapped[str | None] = mapped_column(String(16))
    asset_id: Mapped[UUID | None] = mapped_column(
        # Cross-module FK string ref — maintenance.asset is owned by a
        # different SQLAlchemy registry but Postgres doesn't care.
        PG_UUID(as_uuid=True), ForeignKey("maintenance.asset.id", ondelete="SET NULL"),
    )
    notes: Mapped[str | None] = mapped_column(String(1000))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Calendar(Base, TenantMixin, TimestampMixin):
    __tablename__ = "calendar"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_core_calendar_code"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="CASCADE")
    )


class CalendarException(Base, TenantMixin):
    __tablename__ = "calendar_exception"
    __table_args__ = (
        UniqueConstraint("tenant_id", "calendar_id", "exception_date", name="uq_core_cal_exc"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    calendar_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.calendar.id", ondelete="CASCADE"), nullable=False
    )
    exception_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_working: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    note: Mapped[str | None] = mapped_column(String(200))


class Shift(Base, TenantMixin, TimestampMixin):
    __tablename__ = "shift"
    __table_args__ = (
        UniqueConstraint("tenant_id", "plant_id", "code", name="uq_core_shift_code"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    plant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Uom(Base, TenantMixin, TimestampMixin):
    """Unit of measure. Code is the canonical identifier (KG, M, PCS, ROLL, CONE, PALLET, YARD)."""

    __tablename__ = "uom"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_core_uom_code"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    dimension: Mapped[str] = mapped_column(String(16), nullable=False)
    is_base: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class UomConversion(Base, TenantMixin):
    """Convert ``factor`` ``from_uom`` -> 1 ``to_uom``.

    Optional ``product_variant_id`` allows item-specific conversions (e.g.
    GSM-aware kg<->m). Resolution order: variant-specific then global.
    """

    __tablename__ = "uom_conversion"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "from_uom_id",
            "to_uom_id",
            "product_variant_id",
            name="uq_core_uom_conv",
        ),
        Index("ix_core_uom_conv_pair", "tenant_id", "from_uom_id", "to_uom_id"),
        {"schema": "core"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    from_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="CASCADE"), nullable=False
    )
    to_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="CASCADE"), nullable=False
    )
    factor: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    product_variant_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))


class _PartnerBase(Base, TenantMixin, TimestampMixin):
    __abstract__ = True

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    address: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    tax_id: Mapped[str | None] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Tally-lite Phase 0 — Indian GST identifiers. ``gstin`` is the
    # 15-char GST registration; ``state_code`` is the 2-digit prefix
    # (matches the first 2 chars of GSTIN) used by the GST split
    # engine to decide CGST+SGST vs IGST. Both nullable so non-Indian
    # tenants keep their existing ``tax_id`` flow.
    gstin: Mapped[str | None] = mapped_column(String(15))
    state_code: Mapped[str | None] = mapped_column(String(2))


class Customer(_PartnerBase):
    __tablename__ = "customer"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_partner_customer_code"),
        {"schema": "partner"},
    )

    credit_limit: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    incoterm: Mapped[str | None] = mapped_column(String(8))
    default_win_rate_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    default_lead_time_days: Mapped[int | None] = mapped_column(Integer)


class Supplier(_PartnerBase):
    __tablename__ = "supplier"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_partner_supplier_code"),
        {"schema": "partner"},
    )

    payment_terms_days: Mapped[int] = mapped_column(Integer, default=45, nullable=False)
    is_subcontractor: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Carrier(_PartnerBase):
    __tablename__ = "carrier"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_partner_carrier_code"),
        {"schema": "partner"},
    )


class Agent(_PartnerBase):
    __tablename__ = "agent"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_partner_agent_code"),
        {"schema": "partner"},
    )

    commission_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"), nullable=False)
