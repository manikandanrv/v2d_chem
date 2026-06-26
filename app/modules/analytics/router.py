from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends

from app.deps import get_scoped_session
from app.modules.analytics import schemas as S
from app.modules.analytics import service


router = APIRouter(prefix="/api/v1/analytics")


@router.post("/refresh", response_model=S.RefreshOut, tags=["analytics.etl"])
def refresh(body: S.RefreshIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.refresh_all(
        db,
        tenant_id=principal.tenant_id,
        horizon_days_past=body.horizon_days_past,
        horizon_days_future=body.horizon_days_future,
    )


@router.post("/kpi/otif", response_model=S.OtifKpiOut, tags=["analytics.kpi"])
def kpi_otif(body: S.KpiQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_otif(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
        customer_id=body.customer_id,
        plant_id=body.plant_id,
        product_variant_id=body.product_variant_id,
    )


@router.post("/kpi/first-pass-yield", response_model=S.FirstPassYieldKpiOut, tags=["analytics.kpi"])
def kpi_first_pass_yield(body: S.KpiQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_first_pass_yield(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
        plant_id=body.plant_id,
        product_variant_id=body.product_variant_id,
    )


@router.post("/kpi/defects-per-100m", response_model=S.DefectsPer100mKpiOut, tags=["analytics.kpi"])
def kpi_defects_per_100m(body: S.KpiQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_defects_per_100m(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
        product_variant_id=body.product_variant_id,
    )


@router.post("/kpi/machine-utilization", response_model=S.MachineUtilKpiOut, tags=["analytics.kpi"])
def kpi_machine_utilization(body: S.KpiQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_machine_utilization(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
    )


@router.post("/kpi/plan-adherence", response_model=S.PlanAdherenceKpiOut, tags=["analytics.kpi"])
def kpi_plan_adherence(body: S.KpiQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_plan_adherence(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
        plant_id=body.plant_id,
    )


@router.get("/kpi/margin", response_model=S.MarginKpiOut, tags=["analytics.kpi"])
def kpi_margin(
    from_date: date,
    to_date: date,
    group_by: str = "customer",
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return service.kpi_margin(
        db,
        tenant_id=principal.tenant_id,
        from_date=from_date,
        to_date=to_date,
        group_by=group_by,
    )


# -------------------------------------------------------------------------
# Phase 3m — trend + drill endpoints for the Analytics surface
# -------------------------------------------------------------------------


@router.post("/kpi/otif/trend", response_model=S.OtifTrendOut, tags=["analytics.kpi"])
def kpi_otif_trend(body: S.TrendQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_otif_trend(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
        bucket=body.bucket,
        customer_id=body.customer_id,
        plant_id=body.plant_id,
        product_variant_id=body.product_variant_id,
    )


@router.post("/kpi/first-pass-yield/trend", response_model=S.FpyTrendOut, tags=["analytics.kpi"])
def kpi_fpy_trend(body: S.TrendQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_first_pass_yield_trend(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
        bucket=body.bucket,
        plant_id=body.plant_id,
        product_variant_id=body.product_variant_id,
    )


@router.post("/kpi/plan-adherence/trend", response_model=S.PlanAdherenceTrendOut, tags=["analytics.kpi"])
def kpi_plan_adherence_trend(body: S.TrendQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_plan_adherence_trend(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
        bucket=body.bucket,
        plant_id=body.plant_id,
    )


@router.post("/kpi/defects-per-100m/trend", response_model=S.DefectsTrendOut, tags=["analytics.kpi"])
def kpi_defects_trend(body: S.TrendQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_defects_per_100m_trend(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
        bucket=body.bucket,
        product_variant_id=body.product_variant_id,
    )


@router.post("/kpi/machine-utilization/trend", response_model=S.MachineUtilTrendOut, tags=["analytics.kpi"])
def kpi_machine_util_trend(body: S.TrendQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.kpi_machine_utilization_trend(
        db,
        tenant_id=principal.tenant_id,
        from_date=body.from_date,
        to_date=body.to_date,
        bucket=body.bucket,
    )


@router.get("/drill/sales", response_model=S.DrillSalesOut, tags=["analytics.drill"])
def drill_sales(
    from_date: date,
    to_date: date,
    only_breaches: bool = False,
    customer_id: UUID | None = None,
    plant_id: UUID | None = None,
    product_variant_id: UUID | None = None,
    limit: int = 200,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return service.drill_sales(
        db,
        tenant_id=principal.tenant_id,
        from_date=from_date,
        to_date=to_date,
        only_breaches=only_breaches,
        customer_id=customer_id,
        plant_id=plant_id,
        product_variant_id=product_variant_id,
        limit=limit,
    )


@router.get("/drill/production", response_model=S.DrillProductionOut, tags=["analytics.drill"])
def drill_production(
    from_date: date,
    to_date: date,
    only_under_target: bool = False,
    target_pct: float = 95.0,
    plant_id: UUID | None = None,
    product_variant_id: UUID | None = None,
    limit: int = 200,
    scope=Depends(get_scoped_session),
):
    from decimal import Decimal as _D

    db, principal = scope
    return service.drill_production(
        db,
        tenant_id=principal.tenant_id,
        from_date=from_date,
        to_date=to_date,
        only_under_target=only_under_target,
        target_pct=_D(str(target_pct)),
        plant_id=plant_id,
        product_variant_id=product_variant_id,
        limit=limit,
    )


@router.get("/drill/quality", response_model=S.DrillQualityOut, tags=["analytics.drill"])
def drill_quality(
    from_date: date,
    to_date: date,
    only_with_defects: bool = False,
    product_variant_id: UUID | None = None,
    limit: int = 200,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return service.drill_quality(
        db,
        tenant_id=principal.tenant_id,
        from_date=from_date,
        to_date=to_date,
        only_with_defects=only_with_defects,
        product_variant_id=product_variant_id,
        limit=limit,
    )
