from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class RefreshIn(_Base):
    """Trigger ETL: refresh dimensions then facts. Idempotent — facts
    upsert on the natural key (e.g. inspection_lot_id)."""

    horizon_days_past: int = 365
    horizon_days_future: int = 30


class RefreshOut(BaseModel):
    dim_dates: int
    dim_customers: int
    dim_articles: int
    dim_plants: int
    dim_machines: int
    dim_suppliers: int
    fact_sales: int
    fact_production: int
    fact_quality: int
    fact_maintenance: int


class KpiQueryIn(_Base):
    from_date: date
    to_date: date
    customer_id: UUID | None = None
    plant_id: UUID | None = None
    product_variant_id: UUID | None = None


class OtifKpiOut(BaseModel):
    period_from: date
    period_to: date
    rows_evaluated: int
    on_time_pct: Decimal
    in_full_pct: Decimal
    otif_pct: Decimal


class FirstPassYieldKpiOut(BaseModel):
    period_from: date
    period_to: date
    operations_evaluated: int
    qty_good: Decimal
    qty_scrap: Decimal
    first_pass_yield_pct: Decimal


class DefectsPer100mKpiOut(BaseModel):
    period_from: date
    period_to: date
    inspections_evaluated: int
    total_defects: int
    total_qty_inspected_m: Decimal
    defects_per_100m: Decimal


class MachineUtilKpiRow(BaseModel):
    psm_machine_id: UUID
    machine_code: str
    planned_minutes: Decimal
    actual_minutes: Decimal
    utilization_pct: Decimal


class MachineUtilKpiOut(BaseModel):
    period_from: date
    period_to: date
    rows: list[MachineUtilKpiRow]


class PlanAdherenceKpiOut(BaseModel):
    period_from: date
    period_to: date
    operations_evaluated: int
    qty_planned: Decimal
    qty_completed: Decimal
    plan_adherence_pct: Decimal


class MarginKpiRow(BaseModel):
    grouping_key: str
    grouping_value: str
    revenue: Decimal
    cogs: Decimal
    margin: Decimal
    margin_pct: Decimal


class MarginKpiOut(BaseModel):
    period_from: date
    period_to: date
    group_by: str
    rows: list[MarginKpiRow]


# -------------------------------------------------------------------------
# Phase 3m — trend buckets + drill-downs
# -------------------------------------------------------------------------


class TrendQueryIn(_Base):
    from_date: date
    to_date: date
    bucket: str = "WEEK"  # WEEK | DAY
    customer_id: UUID | None = None
    plant_id: UUID | None = None
    product_variant_id: UUID | None = None


class OtifTrendBucket(BaseModel):
    bucket_start: date
    bucket_end: date
    rows_evaluated: int
    on_time_pct: Decimal
    in_full_pct: Decimal
    otif_pct: Decimal


class OtifTrendOut(BaseModel):
    period_from: date
    period_to: date
    bucket: str
    buckets: list[OtifTrendBucket]


class FpyTrendBucket(BaseModel):
    bucket_start: date
    bucket_end: date
    operations_evaluated: int
    qty_good: Decimal
    qty_scrap: Decimal
    first_pass_yield_pct: Decimal


class FpyTrendOut(BaseModel):
    period_from: date
    period_to: date
    bucket: str
    buckets: list[FpyTrendBucket]


class PlanAdherenceTrendBucket(BaseModel):
    bucket_start: date
    bucket_end: date
    operations_evaluated: int
    qty_planned: Decimal
    qty_completed: Decimal
    plan_adherence_pct: Decimal


class PlanAdherenceTrendOut(BaseModel):
    period_from: date
    period_to: date
    bucket: str
    buckets: list[PlanAdherenceTrendBucket]


class DefectsTrendBucket(BaseModel):
    bucket_start: date
    bucket_end: date
    inspections_evaluated: int
    total_defects: int
    total_qty_inspected_m: Decimal
    defects_per_100m: Decimal


class DefectsTrendOut(BaseModel):
    period_from: date
    period_to: date
    bucket: str
    buckets: list[DefectsTrendBucket]


class MachineUtilTrendBucket(BaseModel):
    bucket_start: date
    bucket_end: date
    planned_minutes: Decimal
    actual_minutes: Decimal
    utilization_pct: Decimal


class MachineUtilTrendOut(BaseModel):
    period_from: date
    period_to: date
    bucket: str
    buckets: list[MachineUtilTrendBucket]


# Drill-down rows ----------------------------------------------------------


class DrillSalesRow(BaseModel):
    fact_id: UUID
    shipped_date: date | None
    requested_delivery: date | None
    customer_code: str | None
    article_code: str | None
    qty_shipped: Decimal
    revenue: Decimal
    margin: Decimal
    is_on_time: bool
    is_in_full: bool


class DrillSalesOut(BaseModel):
    period_from: date
    period_to: date
    rows: list[DrillSalesRow]
    row_count: int


class DrillProductionRow(BaseModel):
    fact_id: UUID
    completed_date: date | None
    production_order_id: UUID
    production_operation_id: UUID
    article_code: str | None
    qty_planned: Decimal
    qty_good: Decimal
    qty_scrap: Decimal
    first_pass_yield_pct: Decimal
    planned_minutes: Decimal
    actual_minutes: Decimal


class DrillProductionOut(BaseModel):
    period_from: date
    period_to: date
    rows: list[DrillProductionRow]
    row_count: int


class DrillQualityRow(BaseModel):
    fact_id: UUID
    inspection_lot_id: UUID
    inspected_date: date | None
    kind: str
    status: str
    article_code: str | None
    defect_count: int
    qty_inspected_m: Decimal


class DrillQualityOut(BaseModel):
    period_from: date
    period_to: date
    rows: list[DrillQualityRow]
    row_count: int
