"""Phase 1g: Planning (APS-lite).

Schema: planning

The MRP-lite service explodes top-level BOMs against open sales_order lines
and active forecasts, nets against current inventory_balance, and proposes
``material_plan`` rows for each shortage. Variants with a BOM resolve to a
PRODUCE plan; bare components fall back to PURCHASE. Capacity is bucketed
per work-center per period in ``capacity_plan``; the Phase 2d PCM module
(Production Capacity Planning, internally renamed from "MCM") will
graduate these into finite/infinite scheduling.

The ATP-lite endpoint is a single-call lookup that returns the earliest
feasible date a given (variant, qty) request can be promised. Today the
formula is conservative: if on-hand >= qty, the requested date is feasible;
otherwise the latest planned production needed_by date is returned.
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


FORECAST_STATES = ("ACTIVE", "ARCHIVED")
DEMAND_BUCKET_SOURCES = (
    "SALES_ORDER",
    "FORECAST",
    "MANUAL",
    "INQUIRY",
    "QUOTE",
    "CUSTOMER_SCHEDULE",
)
PLAN_KINDS = ("PRODUCE", "PURCHASE")
PLAN_STATES = ("PROPOSED", "FIRMED", "CONSUMED", "CANCELLED")
CAPACITY_STATES = ("PROPOSED", "FIRMED")


class Forecast(Base, TenantMixin, TimestampMixin):
    __tablename__ = "forecast"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_planning_forecast_code"),
        Index("ix_planning_forecast_variant", "tenant_id", "product_variant_id"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    period_start: Mapped[DateType] = mapped_column(Date, nullable=False)
    period_end: Mapped[DateType] = mapped_column(Date, nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(SAEnum(*FORECAST_STATES, name="forecast_status"), default="ACTIVE", nullable=False)


class DemandBucket(Base, TenantMixin):
    """Aggregated demand per (variant, plant, period). Populated by an MRP run."""

    __tablename__ = "demand_bucket"
    __table_args__ = (
        Index("ix_planning_demand_bucket_variant", "tenant_id", "product_variant_id"),
        Index("ix_planning_demand_bucket_period", "tenant_id", "period_start"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    period_start: Mapped[DateType] = mapped_column(Date, nullable=False)
    period_end: Mapped[DateType] = mapped_column(Date, nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    source: Mapped[str] = mapped_column(SAEnum(*DEMAND_BUCKET_SOURCES, name="demand_bucket_source"), nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(96))


class MaterialPlan(Base, TenantMixin, TimestampMixin):
    """A proposed PRODUCE or PURCHASE order from an MRP run."""

    __tablename__ = "material_plan"
    __table_args__ = (
        Index("ix_planning_mp_variant", "tenant_id", "product_variant_id"),
        Index("ix_planning_mp_status", "tenant_id", "status"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(SAEnum(*PLAN_KINDS, name="plan_kind"), nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    needed_by: Mapped[DateType | None] = mapped_column(Date)
    parent_plan_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("planning.material_plan.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(SAEnum(*PLAN_STATES, name="plan_status"), default="PROPOSED", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


class CapacityPlan(Base, TenantMixin):
    """Work-center load by period. Populated by an MRP run; finite/infinite
    distinction lands in Phase 2d PCM."""

    __tablename__ = "capacity_plan"
    __table_args__ = (
        Index("ix_planning_cap_wc_period", "tenant_id", "work_center_id", "period_start"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    work_center_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.work_center.id", ondelete="CASCADE"),
        nullable=False,
    )
    period_start: Mapped[DateType] = mapped_column(Date, nullable=False)
    period_end: Mapped[DateType] = mapped_column(Date, nullable=False)
    load_minutes: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    available_minutes: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*CAPACITY_STATES, name="cap_status"), default="PROPOSED", nullable=False)


class DemandWeightPolicy(Base, TenantMixin, TimestampMixin):
    """Tenant-configurable weights applied to each demand source bucket
    when MRP aggregates demand. Exactly one ACTIVE policy per tenant; if
    none is active, MRP falls back to the seeded defaults in
    :mod:`planning.service`."""

    __tablename__ = "demand_weight_policy"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_planning_dwp_code"),
        Index("ix_planning_dwp_active", "tenant_id", "is_active"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    weights: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


REPLAN_STATES = ("PENDING", "PROCESSING", "COMPLETED", "FAILED", "SKIPPED")
PCM_MODES = ("FINITE", "INFINITE")
PSM_SCENARIO_STATES = ("DRAFT", "COMMITTED", "ARCHIVED")
PSM_SLOT_STATES = ("PROPOSED", "PLANNED", "ACTIVE", "COMPLETED", "CANCELLED")


class ReplanRequest(Base, TenantMixin, TimestampMixin):
    """Audit + queue row for an event-driven MRP re-run. Phase 2c.7
    invokes ``run_mrp`` synchronously inline; Phase 2 (when Arq+Redis
    lands) drains PENDING rows asynchronously and supports the
    cross-tenant debouncing window."""

    __tablename__ = "replan_request"
    __table_args__ = (
        Index("ix_planning_replan_status", "tenant_id", "status"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    reason: Mapped[str] = mapped_column(String(120), nullable=False)
    source_event: Mapped[str | None] = mapped_column(String(120))
    source_entity_id: Mapped[str | None] = mapped_column(String(96))
    status: Mapped[str] = mapped_column(SAEnum(*REPLAN_STATES, name="replan_status"), default="PENDING", nullable=False)
    summary: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class PcmCapacity(Base, TenantMixin, TimestampMixin):
    """Phase 2d PCM (Production Capacity Planning, internally renamed from
    "MCM"): per-work-center per-day capacity bucket.

    ``available_minutes`` is the theoretical ceiling (from calendar +
    shift); ``committed_minutes`` is sum of RELEASED/IN_PROGRESS
    production-order load that's already firm; ``planned_minutes`` is
    sum of PROPOSED/FIRMED material-plan load that hasn't released yet.
    Utilization = (committed + planned) / available. ``mode`` controls
    overload behavior: FINITE rejects allocations above the ceiling
    (overload reported for human attention); INFINITE lets it pile up
    and only logs the breach as slack-negative."""

    __tablename__ = "pcm_capacity"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "work_center_id", "period_start", name="uq_planning_pcm_wc_day"
        ),
        Index("ix_planning_pcm_wc_period", "tenant_id", "work_center_id", "period_start"),
        Index("ix_planning_pcm_period", "tenant_id", "period_start"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    work_center_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.work_center.id", ondelete="CASCADE"),
        nullable=False,
    )
    period_start: Mapped[DateType] = mapped_column(Date, nullable=False)
    period_end: Mapped[DateType] = mapped_column(Date, nullable=False)
    available_minutes: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    committed_minutes: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    planned_minutes: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    mode: Mapped[str] = mapped_column(SAEnum(*PCM_MODES, name="pcm_mode"), default="FINITE", nullable=False)


# ---------------------------------------------------------------------------
# Phase 2e PSM (Production Scheduling Management, internally renamed from MQM)
# ---------------------------------------------------------------------------


class PsmScenario(Base, TenantMixin, TimestampMixin):
    """A schedule snapshot. NULL ``parent_scenario_id`` means MAIN; cloned
    scenarios point at their parent for diffing. ``kpis`` JSON caches the
    last-computed makespan / on-time% / utilization% / changeover minutes
    so a scenarios-list page renders without re-running the optimizer."""

    __tablename__ = "psm_scenario"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_planning_psm_scenario_code"),
        Index("ix_planning_psm_scenario_status", "tenant_id", "status"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*PSM_SCENARIO_STATES, name="psm_scenario_status"), default="DRAFT", nullable=False)
    parent_scenario_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("planning.psm_scenario.id", ondelete="SET NULL")
    )
    is_main: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    kpis: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000))


class PsmMachine(Base, TenantMixin, TimestampMixin):
    """Per-machine scheduling config. Bound to a ``core.work_center`` row;
    each work_center can host multiple physical machines (looms, dye
    machines, sewing lines). The optimizer treats each PsmMachine as a
    distinct resource."""

    __tablename__ = "psm_machine"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_planning_psm_machine_code"),
        Index("ix_planning_psm_machine_wc", "tenant_id", "work_center_id"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    work_center_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.work_center.id", ondelete="CASCADE"),
        nullable=False,
    )
    eligible_process_families: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    available_minutes_per_day: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("480"), nullable=False)
    default_setup_minutes: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class PsmJob(Base, TenantMixin, TimestampMixin):
    """One row per (production_order × routing_operation). The optimizer's
    input is a list of these; ``required_minutes`` is the cached
    setup+run figure, ``eligible_machine_ids`` constrains placement,
    ``attribute_context`` carries the variant attributes used for
    changeover rule lookup, and ``due_date`` drives EDD priority."""

    __tablename__ = "psm_job"
    __table_args__ = (
        Index("ix_planning_psm_job_po", "tenant_id", "production_order_id"),
        Index("ix_planning_psm_job_due", "tenant_id", "due_date"),
        Index("ix_planning_psm_job_status", "tenant_id", "status"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    production_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_order.id", ondelete="SET NULL"),
    )
    production_operation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_operation.id", ondelete="SET NULL"),
    )
    code: Mapped[str] = mapped_column(String(96), nullable=False)
    process_family: Mapped[str] = mapped_column(String(32), nullable=False)
    required_minutes: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    eligible_machine_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    due_date: Mapped[DateType | None] = mapped_column(Date)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    attribute_context: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*PSM_SLOT_STATES, name="psm_slot_status"), default="PROPOSED", nullable=False)


class PsmAssignment(Base, TenantMixin, TimestampMixin):
    """Optimizer output. One row per job per scenario. ``sequence_in_machine``
    is the queue position on the assigned machine; ``planned_start /
    planned_end`` are clock times computed from the sequence + machine
    calendar + changeover lookups."""

    __tablename__ = "psm_assignment"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "scenario_id", "psm_job_id", name="uq_planning_psm_assignment_job"
        ),
        Index("ix_planning_psm_assignment_scenario", "tenant_id", "scenario_id"),
        Index("ix_planning_psm_assignment_machine_seq",
              "tenant_id", "scenario_id", "psm_machine_id", "sequence_in_machine"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    scenario_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("planning.psm_scenario.id", ondelete="CASCADE"),
        nullable=False,
    )
    psm_job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("planning.psm_job.id", ondelete="CASCADE"),
        nullable=False,
    )
    psm_machine_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("planning.psm_machine.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence_in_machine: Mapped[int] = mapped_column(Integer, nullable=False)
    planned_start: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    planned_end: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    changeover_minutes: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"), nullable=False)
    is_late: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Phase 3f: when True, the planner manually moved this row in the
    # Gantt UI. Optimizer (heuristic + CP-SAT) keeps these rows fixed
    # on their machines + start times and schedules everything else
    # around them. Cleared by ``commit_scenario`` so a freshly-cloned
    # scenario starts fully fluid.
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class PsmChangeoverRule(Base, TenantMixin, TimestampMixin):
    """Sequence-dependent setup-time rule. Resolution: rules with the
    most-specific ``from_attributes`` + ``to_attributes`` match win;
    ties broken by ``priority`` then ``id``. A rule with empty attrs
    on both sides is the family default. Optional ``machine_id`` /
    ``process_family`` narrows scope."""

    __tablename__ = "psm_changeover_rule"
    __table_args__ = (
        Index("ix_planning_psm_co_machine", "tenant_id", "psm_machine_id"),
        Index("ix_planning_psm_co_family", "tenant_id", "process_family"),
        {"schema": "planning"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    psm_machine_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("planning.psm_machine.id", ondelete="CASCADE")
    )
    process_family: Mapped[str | None] = mapped_column(String(32))
    from_attributes: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    to_attributes: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    changeover_minutes: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))
