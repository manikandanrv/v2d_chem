from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends

from app.deps import get_scoped_session
from app.modules.base import service as base_service
from app.modules.base.router import _crud_router  # full GET/POST/PATCH/DELETE factory
from app.modules.planning import models as M
from app.modules.planning import schemas as S
from app.modules.planning import service


router = APIRouter(prefix="/api/v1/planning")
router.include_router(_crud_router("/forecasts", "planning.forecasts", M.Forecast, S.ForecastIn, S.ForecastOut))
router.include_router(_crud_router("/demand-buckets", "planning.demand_buckets", M.DemandBucket, S.DemandBucketIn, S.DemandBucketOut))
router.include_router(_crud_router("/material-plans", "planning.material_plans", M.MaterialPlan, S.MaterialPlanIn, S.MaterialPlanOut))
router.include_router(_crud_router("/capacity-plans", "planning.capacity_plans", M.CapacityPlan, S.CapacityPlanIn, S.CapacityPlanOut))
router.include_router(
    _crud_router(
        "/demand-weight-policies",
        "planning.demand_weight_policies",
        M.DemandWeightPolicy,
        S.DemandWeightPolicyIn,
        S.DemandWeightPolicyOut,
    )
)


@router.post("/mrp/run", response_model=S.MrpRunResult, tags=["planning.mrp"])
def run_mrp(body: S.MrpRunIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.run_mrp(
        db,
        tenant_id=principal.tenant_id,
        horizon_days=body.horizon_days,
        plant_id=body.plant_id,
    )


@router.post("/atp", response_model=S.AtpResult, tags=["planning.atp"])
def atp(body: S.AtpQueryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.compute_atp(
        db,
        tenant_id=principal.tenant_id,
        variant_id=body.product_variant_id,
        qty=body.qty,
        requested_date=body.requested_date,
        plant_id=body.plant_id,
    )


@router.post(
    "/material-plans/firm",
    response_model=S.FirmPlansResult,
    tags=["planning.firm"],
)
def firm_plans(body: S.FirmPlansIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.firm_plans(
        db, tenant_id=principal.tenant_id, plan_ids=body.plan_ids
    )


@router.post(
    "/forecast/train",
    response_model=S.TrainForecastOut,
    tags=["planning.forecast"],
)
def train_forecast(body: S.TrainForecastIn, scope=Depends(get_scoped_session)):
    from fastapi import HTTPException
    from app.modules.planning.forecasting import service as fc_service

    db, principal = scope
    try:
        return fc_service.train_forecast(
            db,
            tenant_id=principal.tenant_id,
            variant_id=body.product_variant_id,
            lookback_weeks=body.lookback_weeks,
            horizon_weeks=body.horizon_weeks,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@router.post(
    "/replan-trigger",
    response_model=S.ReplanTriggerOut,
    tags=["planning.replan"],
)
def replan_trigger(body: S.ReplanTriggerIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.request_replan(
        db,
        tenant_id=principal.tenant_id,
        reason=body.reason,
        source_event=body.source_event,
        source_entity_id=body.source_entity_id,
        run_now=body.run_now,
    )


# ---------------------------------------------------------------------------
# Phase 2d PCM endpoints (internally renamed from MCM)
# ---------------------------------------------------------------------------

from app.modules.planning import pcm_service  # noqa: E402


@router.post("/pcm/seed-capacity", response_model=S.PcmSeedOut, tags=["planning.pcm"])
def pcm_seed(body: S.PcmSeedIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return pcm_service.seed_capacity(
        db,
        tenant_id=principal.tenant_id,
        work_center_id=body.work_center_id,
        from_date=body.from_date,
        days=body.days,
        available_minutes_per_day=body.available_minutes_per_day,
        mode=body.mode,
    )


@router.post("/pcm/recompute-load", response_model=S.PcmRecomputeOut, tags=["planning.pcm"])
def pcm_recompute(body: S.PcmRecomputeIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return pcm_service.recompute_load(
        db, tenant_id=principal.tenant_id, plant_id=body.plant_id, days_ahead=body.days_ahead
    )


@router.get("/pcm/heatmap", response_model=S.PcmHeatmapOut, tags=["planning.pcm"])
def pcm_heatmap(
    plant_id: UUID | None = None, days_ahead: int = 14, scope=Depends(get_scoped_session)
):
    db, principal = scope
    return pcm_service.heatmap(
        db, tenant_id=principal.tenant_id, plant_id=plant_id, days_ahead=days_ahead
    )


@router.get("/pcm/overloads", response_model=S.PcmOverloadOut, tags=["planning.pcm"])
def pcm_overloads(
    plant_id: UUID | None = None, days_ahead: int = 30, scope=Depends(get_scoped_session)
):
    db, principal = scope
    return pcm_service.overloads(
        db, tenant_id=principal.tenant_id, plant_id=plant_id, days_ahead=days_ahead
    )


@router.get("/pcm/slack", response_model=S.PcmSlackOut, tags=["planning.pcm"])
def pcm_slack(
    plant_id: UUID | None = None, days_ahead: int = 30, scope=Depends(get_scoped_session)
):
    db, principal = scope
    return pcm_service.slack(
        db, tenant_id=principal.tenant_id, plant_id=plant_id, days_ahead=days_ahead
    )


@router.post("/pcm/balance", response_model=S.PcmBalanceOut, tags=["planning.pcm"])
def pcm_balance(body: S.PcmBalanceIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return pcm_service.balance_multi_plant(
        db,
        tenant_id=principal.tenant_id,
        product_variant_id=body.product_variant_id,
        qty=body.qty,
        needed_by=body.needed_by,
    )


# ---------------------------------------------------------------------------
# Phase 2e PSM endpoints
# ---------------------------------------------------------------------------

from app.modules.planning import psm_service  # noqa: E402

router.include_router(_crud_router("/psm/scenarios", "planning.psm_scenarios", M.PsmScenario, S.PsmScenarioIn, S.PsmScenarioOut))
router.include_router(_crud_router("/psm/machines", "planning.psm_machines", M.PsmMachine, S.PsmMachineIn, S.PsmMachineOut))
router.include_router(_crud_router("/psm/jobs", "planning.psm_jobs", M.PsmJob, S.PsmJobIn, S.PsmJobOut))
router.include_router(
    _crud_router(
        "/psm/changeover-rules",
        "planning.psm_changeover_rules",
        M.PsmChangeoverRule,
        S.PsmChangeoverRuleIn,
        S.PsmChangeoverRuleOut,
    )
)


@router.post("/psm/jobs/build-from-pos", response_model=S.PsmBuildJobsOut, tags=["planning.psm"])
def psm_build_jobs(body: S.PsmBuildJobsIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return psm_service.build_jobs_from_production_orders(
        db, tenant_id=principal.tenant_id, plant_id=body.plant_id, horizon_days=body.horizon_days
    )


@router.post("/psm/optimize", response_model=S.PsmOptimizeOut, tags=["planning.psm"])
def psm_optimize(body: S.PsmOptimizeIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return psm_service.optimize_heuristic(
        db,
        tenant_id=principal.tenant_id,
        scenario_id=body.scenario_id,
        horizon_start=body.horizon_start,
    )


@router.post("/psm/optimize-cp-sat", response_model=S.PsmOptimizeCpSatOut, tags=["planning.psm"])
def psm_optimize_cp_sat(body: S.PsmOptimizeCpSatIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return psm_service.optimize_cp_sat(
            db,
            tenant_id=principal.tenant_id,
            scenario_id=body.scenario_id,
            horizon_start=body.horizon_start,
            time_budget_seconds=body.time_budget_seconds,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@router.post(
    "/psm/scenarios/clone-from-main",
    response_model=S.PsmScenarioOut,
    tags=["planning.psm"],
)
def psm_clone_main(body: S.PsmCloneScenarioIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    result = psm_service.clone_main_to_scenario(
        db, tenant_id=principal.tenant_id, code=body.code, name=body.name, notes=body.notes
    )
    return db.get(M.PsmScenario, result["id"])


@router.post(
    "/psm/scenarios/{scenario_id}/commit",
    response_model=S.PsmCommitOut,
    tags=["planning.psm"],
)
def psm_commit(scenario_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return psm_service.commit_scenario(
            db, tenant_id=principal.tenant_id, scenario_id=scenario_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post(
    "/psm/scenarios/compare",
    response_model=S.PsmCompareOut,
    tags=["planning.psm"],
)
def psm_compare(body: S.PsmCompareIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return psm_service.compare(
        db,
        tenant_id=principal.tenant_id,
        scenario_a_id=body.scenario_a_id,
        scenario_b_id=body.scenario_b_id,
    )


@router.post(
    "/psm/scenarios/compare-narrate",
    response_model=S.PsmCompareNarrateOut,
    tags=["planning.psm"],
)
def psm_compare_narrate(body: S.PsmCompareIn, scope=Depends(get_scoped_session)):
    """Phase 3h "what changed" narrative. Routes the compare deltas
    through Gemini when configured, falls back to a deterministic
    template otherwise. Same shape as :func:`psm_narrate`."""
    db, principal = scope
    return psm_service.compare_narrate(
        db,
        tenant_id=principal.tenant_id,
        scenario_a_id=body.scenario_a_id,
        scenario_b_id=body.scenario_b_id,
    )


@router.get(
    "/psm/scenarios/{scenario_id}/calendar",
    response_model=S.PsmCalendarOut,
    tags=["planning.psm"],
)
def psm_calendar(scenario_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return psm_service.calendar(db, tenant_id=principal.tenant_id, scenario_id=scenario_id)


@router.get(
    "/psm/scenarios/{scenario_id}/critical-path",
    response_model=S.PsmCriticalPathOut,
    tags=["planning.psm"],
)
def psm_critical_path(scenario_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return psm_service.critical_path(db, tenant_id=principal.tenant_id, scenario_id=scenario_id)


@router.get(
    "/psm/scenarios/{scenario_id}/narrate",
    response_model=S.PsmNarrateOut,
    tags=["planning.psm"],
)
def psm_narrate(scenario_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return psm_service.narrate(db, tenant_id=principal.tenant_id, scenario_id=scenario_id)


@router.get(
    "/psm/scenarios/{scenario_id}/load-by-family",
    response_model=S.PsmLoadByFamilyOut,
    tags=["planning.psm"],
)
def psm_load_by_family(
    scenario_id: UUID,
    bucket_minutes: int = 60,
    scope=Depends(get_scoped_session),
):
    """Phase 3l.3 — aggregate scheduled minutes per
    (process_family, time-bucket). Powers the step-row Gantt view."""
    from fastapi import HTTPException

    db, principal = scope
    try:
        return psm_service.load_by_family(
            db,
            tenant_id=principal.tenant_id,
            scenario_id=scenario_id,
            bucket_minutes=bucket_minutes,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.patch(
    "/psm/assignments/{assignment_id}",
    response_model=S.PsmAssignmentOut,
    tags=["planning.psm"],
)
def psm_patch_assignment(
    assignment_id: UUID,
    body: S.PsmAssignmentPatchIn,
    scope=Depends(get_scoped_session),
):
    """Manual drag-reschedule from the Gantt timeline. Recomputes
    ``planned_end`` from the job's required minutes, validates the
    new machine against the job's eligible list, and flips
    ``is_locked=True`` so the next optimize-rerun keeps the edit."""
    from fastapi import HTTPException

    db, principal = scope
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        return psm_service.patch_assignment(
            db,
            tenant_id=principal.tenant_id,
            assignment_id=assignment_id,
            patch=payload,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get(
    "/psm/scenarios/{scenario_id}/assignments",
    response_model=list[S.PsmAssignmentOut],
    tags=["planning.psm"],
)
def psm_list_assignments(scenario_id: UUID, scope=Depends(get_scoped_session)):
    """Phase 3f Gantt feed. Returns every assignment for the scenario
    with full machine + start/end + lock state so the timeline can
    paint the bars without N+1ing through ``/psm/jobs``."""
    db, principal = scope
    from sqlalchemy import select as _select
    from app.modules.planning import models as PM

    rows = db.execute(
        _select(PM.PsmAssignment).where(
            PM.PsmAssignment.tenant_id == principal.tenant_id,
            PM.PsmAssignment.scenario_id == scenario_id,
        )
    ).scalars().all()
    return rows


@router.patch(
    "/psm/assignments-bulk",
    response_model=S.PsmAssignmentBulkPatchOut,
    tags=["planning.psm"],
)
def psm_patch_assignments_bulk(
    body: S.PsmAssignmentBulkPatchIn,
    scope=Depends(get_scoped_session),
):
    """Phase 3g multi-select drag. Validates every item before
    mutating; a single ineligible-machine error aborts the whole
    batch so the front-end can revert the drag cleanly."""
    from fastapi import HTTPException

    db, principal = scope
    payload = [it.model_dump(exclude_none=True) for it in body.items]
    try:
        rows = psm_service.patch_assignments_bulk(
            db, tenant_id=principal.tenant_id, items=payload
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return {"updated": rows}


@router.get(
    "/psm/scenarios/{scenario_id}/heatmap-contributors",
    response_model=S.PsmAssignmentContributorsOut,
    tags=["planning.psm"],
)
def psm_heatmap_contributors(
    scenario_id: UUID,
    work_center_id: UUID,
    period_start: date,
    scope=Depends(get_scoped_session),
):
    """Phase 3g heatmap drill-down. Click a hot cell on the PCM
    heatmap → server returns the assignments contributing the load
    → timeline filters to those bars only."""
    from datetime import date as _date  # noqa: F401 (import keeps the IDE happy)

    db, principal = scope
    ids = psm_service.contributors_for_cell(
        db,
        tenant_id=principal.tenant_id,
        scenario_id=scenario_id,
        work_center_id=work_center_id,
        period_start=period_start,
    )
    return {
        "work_center_id": work_center_id,
        "period_start": period_start,
        "assignment_ids": ids,
    }