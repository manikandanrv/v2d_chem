from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class ForecastIn(_Base):
    code: str
    name: str
    product_variant_id: UUID
    plant_id: UUID | None = None
    period_start: date
    period_end: date
    qty: Decimal
    uom_id: UUID
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|ARCHIVED)$")


class ForecastOut(ForecastIn):
    id: UUID


class DemandBucketIn(_Base):
    product_variant_id: UUID
    plant_id: UUID | None = None
    period_start: date
    period_end: date
    qty: Decimal
    uom_id: UUID
    source: str = Field(pattern=r"^(SALES_ORDER|FORECAST|MANUAL)$")
    source_ref: str | None = None


class DemandBucketOut(DemandBucketIn):
    id: UUID


class MaterialPlanIn(_Base):
    kind: str = Field(pattern=r"^(PRODUCE|PURCHASE)$")
    product_variant_id: UUID
    qty: Decimal
    uom_id: UUID
    plant_id: UUID | None = None
    needed_by: date | None = None
    parent_plan_id: UUID | None = None
    status: str = Field(default="PROPOSED", pattern=r"^(PROPOSED|FIRMED|CONSUMED|CANCELLED)$")
    notes: str | None = None


class MaterialPlanOut(MaterialPlanIn):
    id: UUID


class CapacityPlanIn(_Base):
    work_center_id: UUID
    period_start: date
    period_end: date
    load_minutes: Decimal = Decimal("0")
    available_minutes: Decimal = Decimal("0")
    status: str = Field(default="PROPOSED", pattern=r"^(PROPOSED|FIRMED)$")


class CapacityPlanOut(CapacityPlanIn):
    id: UUID


class DemandWeightPolicyIn(_Base):
    code: str
    name: str
    weights: dict = {}
    is_active: bool = False


class DemandWeightPolicyOut(DemandWeightPolicyIn):
    id: UUID


class MrpRunIn(_Base):
    horizon_days: int = 60
    plant_id: UUID | None = None


class MrpRunResult(BaseModel):
    demand_buckets_created: int
    plans_created: int
    plan_ids: list[UUID]


class AtpQueryIn(_Base):
    product_variant_id: UUID
    qty: Decimal
    requested_date: date
    plant_id: UUID | None = None


class AtpResult(BaseModel):
    feasible_date: date
    on_hand: Decimal
    shortage: Decimal
    promise_basis: str


class FirmPlansIn(_Base):
    plan_ids: list[UUID]


class FirmPlansResult(BaseModel):
    firmed_count: int
    production_demand_ids: list[UUID]
    requisition_ids: list[UUID]
    skipped_plan_ids: list[UUID]


class TrainForecastIn(_Base):
    product_variant_id: UUID
    lookback_weeks: int = 52
    horizon_weeks: int = 12


class TrainForecastOut(BaseModel):
    variant_id: UUID
    history_weeks: int
    forecast_weeks: int
    forecast_ids: list[UUID]
    model: str


class ReplanTriggerIn(_Base):
    reason: str = "manual"
    source_event: str | None = None
    source_entity_id: str | None = None
    run_now: bool = True


class ReplanTriggerOut(BaseModel):
    replan_request_id: UUID
    status: str
    summary: dict | None


# ---------------------------------------------------------------------------
# Phase 2d PCM (Production Capacity Planning, internally renamed from MCM)
# ---------------------------------------------------------------------------


class PcmSeedIn(_Base):
    work_center_id: UUID
    from_date: date
    days: int = 30
    available_minutes_per_day: Decimal
    mode: str = Field(default="FINITE", pattern=r"^(FINITE|INFINITE)$")


class PcmSeedOut(BaseModel):
    work_center_id: UUID
    buckets_created: int
    buckets_updated: int


class PcmRecomputeIn(_Base):
    plant_id: UUID | None = None
    days_ahead: int = 30


class PcmRecomputeOut(BaseModel):
    days_ahead: int
    work_centers_touched: int
    buckets_updated: int


class PcmHeatmapCell(BaseModel):
    period_start: date
    available_minutes: Decimal
    committed_minutes: Decimal
    planned_minutes: Decimal
    utilization_pct: Decimal
    overload_minutes: Decimal


class PcmHeatmapRow(BaseModel):
    work_center_id: UUID
    work_center_code: str
    plant_id: UUID | None
    mode: str
    cells: list[PcmHeatmapCell]


class PcmHeatmapOut(BaseModel):
    plant_id: UUID | None
    days_ahead: int
    rows: list[PcmHeatmapRow]


class PcmOverloadEntry(BaseModel):
    work_center_id: UUID
    work_center_code: str
    period_start: date
    overload_minutes: Decimal
    available_minutes: Decimal
    committed_minutes: Decimal
    planned_minutes: Decimal


class PcmOverloadOut(BaseModel):
    plant_id: UUID | None
    entries: list[PcmOverloadEntry]


class PcmSlackEntry(BaseModel):
    work_center_id: UUID
    work_center_code: str
    period_start: date
    slack_minutes: Decimal


class PcmSlackOut(BaseModel):
    plant_id: UUID | None
    entries: list[PcmSlackEntry]


class PcmBalanceIn(_Base):
    product_variant_id: UUID
    qty: Decimal
    needed_by: date | None = None


class PcmBalancePlantScore(BaseModel):
    plant_id: UUID
    plant_code: str
    aggregate_slack_minutes: Decimal
    required_minutes: Decimal
    feasible: bool


class PcmBalanceOut(BaseModel):
    chosen_plant_id: UUID | None
    reasoning: str
    scores: list[PcmBalancePlantScore]


# ---------------------------------------------------------------------------
# Phase 2e PSM (Production Scheduling Management, internally renamed from MQM)
# ---------------------------------------------------------------------------


from datetime import datetime  # noqa: E402


class PsmScenarioIn(_Base):
    code: str
    name: str
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|COMMITTED|ARCHIVED)$")
    parent_scenario_id: UUID | None = None
    is_main: bool = False
    notes: str | None = None


class PsmScenarioOut(_Base):
    id: UUID
    code: str
    name: str
    status: str
    parent_scenario_id: UUID | None
    is_main: bool
    kpis: dict
    notes: str | None


class PsmMachineIn(_Base):
    code: str
    name: str
    work_center_id: UUID
    eligible_process_families: list = []
    available_minutes_per_day: Decimal = Decimal("480")
    default_setup_minutes: Decimal = Decimal("0")


class PsmMachineOut(PsmMachineIn):
    id: UUID
    is_active: bool = True


class PsmJobIn(_Base):
    production_order_id: UUID | None = None
    production_operation_id: UUID | None = None
    code: str
    process_family: str
    required_minutes: Decimal
    eligible_machine_ids: list = []
    due_date: date | None = None
    priority: int = 100
    attribute_context: dict = {}
    status: str = Field(default="PROPOSED", pattern=r"^(PROPOSED|PLANNED|ACTIVE|COMPLETED|CANCELLED)$")


class PsmJobOut(PsmJobIn):
    id: UUID


class PsmAssignmentOut(_Base):
    id: UUID
    scenario_id: UUID
    psm_job_id: UUID
    psm_machine_id: UUID
    sequence_in_machine: int
    planned_start: datetime | None
    planned_end: datetime | None
    changeover_minutes: Decimal
    is_late: bool
    is_locked: bool


class PsmAssignmentPatchIn(_Base):
    """Phase 3f drag-reschedule payload from the Gantt timeline. The
    UI sends a new ``planned_start`` (and optionally a new
    ``psm_machine_id`` when the bar is dropped on a different
    machine row); the server recomputes ``planned_end`` from the
    job's ``required_minutes`` and flips ``is_locked`` so the next
    optimize-rerun keeps this row in place.

    Set ``is_locked=False`` explicitly to release a manual lock so
    the next optimize-rerun can reschedule it freely."""

    planned_start: datetime | None = None
    psm_machine_id: UUID | None = None
    is_locked: bool | None = None


class PsmAssignmentBulkPatchItem(_Base):
    id: UUID
    planned_start: datetime | None = None
    psm_machine_id: UUID | None = None
    is_locked: bool | None = None


class PsmAssignmentBulkPatchIn(_Base):
    """Phase 3g multi-select drag. Ship one transaction so a partial
    failure (e.g. one bar dropped on an ineligible machine) reverts
    the whole batch — keeps the planner's mental model intact."""

    items: list[PsmAssignmentBulkPatchItem]


class PsmAssignmentBulkPatchOut(BaseModel):
    updated: list[PsmAssignmentOut]


class PsmAssignmentContributorsOut(BaseModel):
    """Phase 3g heatmap drill-down. Returns the assignment ids that
    contribute to a given (work_center, day) cell so the timeline
    can filter to just those bars on click."""

    work_center_id: UUID
    period_start: date
    assignment_ids: list[UUID]


class PsmChangeoverRuleIn(_Base):
    code: str
    psm_machine_id: UUID | None = None
    process_family: str | None = None
    from_attributes: dict = {}
    to_attributes: dict = {}
    changeover_minutes: Decimal
    priority: int = 100
    notes: str | None = None


class PsmChangeoverRuleOut(PsmChangeoverRuleIn):
    id: UUID


class PsmBuildJobsIn(_Base):
    plant_id: UUID | None = None
    horizon_days: int = 30


class PsmBuildJobsOut(BaseModel):
    jobs_created: int
    jobs_archived: int


class PsmOptimizeIn(_Base):
    scenario_id: UUID
    horizon_start: datetime | None = None


class PsmOptimizeOut(BaseModel):
    scenario_id: UUID
    assignments_created: int
    kpis: dict


class PsmOptimizeCpSatIn(_Base):
    scenario_id: UUID
    horizon_start: datetime | None = None
    time_budget_seconds: int = 10


class PsmOptimizeCpSatOut(BaseModel):
    scenario_id: UUID
    assignments_created: int
    kpis: dict
    solver_status: str


class PsmCloneScenarioIn(_Base):
    code: str
    name: str
    notes: str | None = None


class PsmCommitOut(BaseModel):
    scenario_id: UUID
    main_scenario_id: UUID
    assignments_replaced: int


class PsmCompareIn(_Base):
    scenario_a_id: UUID
    scenario_b_id: UUID


class PsmCompareJobDelta(BaseModel):
    psm_job_id: UUID
    job_code: str
    a_machine_id: UUID | None
    a_machine_code: str | None = None
    b_machine_id: UUID | None
    b_machine_code: str | None = None
    a_start: datetime | None
    b_start: datetime | None
    changed: bool


class PsmCompareOut(BaseModel):
    scenario_a_id: UUID
    scenario_b_id: UUID
    a_code: str | None = None
    b_code: str | None = None
    a_kpis: dict
    b_kpis: dict
    deltas: list[PsmCompareJobDelta]


class PsmCompareNarrateOut(BaseModel):
    scenario_a_id: UUID
    scenario_b_id: UUID
    summary: str
    highlights: list[str]


# Phase 3l.3 — load aggregated by process_family --------------------------

class PsmLoadByFamilyBucket(BaseModel):
    process_family: str
    bucket_start: datetime
    minutes: Decimal


class PsmLoadByFamilyOut(BaseModel):
    scenario_id: UUID
    bucket_minutes: int
    horizon_start: datetime | None
    horizon_end: datetime | None
    families: list[str]
    buckets: list[PsmLoadByFamilyBucket]


class PsmCalendarSlot(BaseModel):
    machine_id: UUID
    machine_code: str
    sequence: int
    job_code: str
    process_family: str
    planned_start: datetime | None
    planned_end: datetime | None
    changeover_minutes: Decimal
    is_late: bool
    due_date: date | None


class PsmCalendarOut(BaseModel):
    scenario_id: UUID
    slots: list[PsmCalendarSlot]
    kpis: dict


class PsmCriticalPathStep(BaseModel):
    job_code: str
    machine_code: str
    duration_minutes: Decimal
    slack_minutes: Decimal
    # Phase 3l.2 — included so the Gantt overlay can highlight the
    # bars without round-tripping through ``/psm/jobs``. Optional to
    # preserve back-compat with older clients.
    assignment_id: UUID | None = None


class PsmCriticalPathOut(BaseModel):
    scenario_id: UUID
    makespan_minutes: Decimal
    path: list[PsmCriticalPathStep]


class PsmNarrateOut(BaseModel):
    scenario_id: UUID
    summary: str
    highlights: list[str]
