from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class AssetIn(_Base):
    code: str
    name: str
    kind: str = Field(pattern=r"^(LOOM|DYE_MACHINE|FINISHING|CUTTING|SEWING|PRINTING|OTHER)$")
    work_center_id: UUID | None = None
    psm_machine_id: UUID | None = None
    serial_number: str | None = None
    manufacturer: str | None = None
    install_date: date | None = None
    purchase_cost: Decimal | None = None
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|OUT_OF_SERVICE|RETIRED)$")
    notes: str | None = None


class AssetOut(AssetIn):
    id: UUID


class MaintenancePlanIn(_Base):
    code: str
    name: str
    asset_id: UUID
    kind: str = Field(pattern=r"^(TIME_BASED|USAGE_BASED|CONDITION_BASED)$")
    interval_days: int | None = None
    interval_hours: Decimal | None = None
    duration_minutes: Decimal = Decimal("60")
    next_due_date: date | None = None
    last_completed_date: date | None = None
    checklist: list = []
    is_active: bool = True


class MaintenancePlanOut(MaintenancePlanIn):
    id: UUID


class WorkOrderIn(_Base):
    number: str
    asset_id: UUID
    kind: str = Field(pattern=r"^(PREVENTIVE|CORRECTIVE|INSPECTION|BREAKDOWN)$")
    maintenance_plan_id: UUID | None = None
    breakdown_event_id: UUID | None = None
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    actual_start: datetime | None = None
    actual_end: datetime | None = None
    technician_user_id: UUID | None = None
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|SCHEDULED|IN_PROGRESS|COMPLETED|CANCELLED)$")
    description: str | None = None
    completed_notes: str | None = None


class WorkOrderOut(WorkOrderIn):
    id: UUID


class BreakdownEventIn(_Base):
    number: str
    asset_id: UUID
    severity: str = Field(pattern=r"^(MINOR|MAJOR|CRITICAL)$")
    occurred_at: datetime
    expected_downtime_minutes: Decimal = Decimal("0")
    reported_by_user_id: UUID | None = None
    description: str | None = None
    is_resolved: bool = False
    resolved_at: datetime | None = None


class BreakdownEventOut(BreakdownEventIn):
    id: UUID


class PartUsageIn(_Base):
    work_order_id: UUID
    product_variant_id: UUID
    qty: Decimal
    uom_id: UUID
    location_id: UUID | None = None
    notes: str | None = None


class PartUsageOut(PartUsageIn):
    id: UUID
    inventory_txn_id: UUID | None


class SchedulePreventiveIn(_Base):
    """Trigger: walk active maintenance_plans whose ``next_due_date`` is
    on or before ``through_date``; for each, create a SCHEDULED WO if
    one doesn't already exist for that plan within the window."""

    through_date: date
    plant_id: UUID | None = None


class SchedulePreventiveOut(BaseModel):
    work_orders_created: int
    plans_examined: int


class PostBreakdownIn(_Base):
    breakdown_event_id: UUID


class PostBreakdownOut(BaseModel):
    breakdown_event_id: UUID
    pcm_capacity_buckets_adjusted: int
    work_order_id: UUID | None
    minutes_subtracted: Decimal


class ConsumePartIn(_Base):
    part_usage_id: UUID


class ConsumePartOut(BaseModel):
    part_usage_id: UUID
    inventory_txn_id: UUID