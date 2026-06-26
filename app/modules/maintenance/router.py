from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.deps import get_scoped_session
from app.modules.base import service as base_service
from app.modules.maintenance import models as M
from app.modules.maintenance import schemas as S
from app.modules.maintenance import service


def _crud_router(prefix: str, tag: str, model, schema_in, schema_out):
    r = APIRouter(prefix=prefix, tags=[tag])

    @r.post("", response_model=schema_out, status_code=201)
    def create(body: schema_in, scope=Depends(get_scoped_session)):
        db, principal = scope
        return base_service.create(db, model, body.model_dump(), tenant_id=principal.tenant_id)

    @r.get("", response_model=list[schema_out])
    def list_(scope=Depends(get_scoped_session)):
        db, principal = scope
        return base_service.list_all(db, model, tenant_id=principal.tenant_id, limit=2000)

    @r.get("/{obj_id}", response_model=schema_out)
    def get(obj_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        return base_service.get(db, model, obj_id, tenant_id=principal.tenant_id)

    return r


router = APIRouter(prefix="/api/v1/maintenance")
router.include_router(_crud_router("/assets", "maintenance.assets", M.Asset, S.AssetIn, S.AssetOut))
router.include_router(
    _crud_router("/plans", "maintenance.plans", M.MaintenancePlan, S.MaintenancePlanIn, S.MaintenancePlanOut)
)
router.include_router(
    _crud_router("/work-orders", "maintenance.work_orders", M.WorkOrder, S.WorkOrderIn, S.WorkOrderOut)
)
router.include_router(
    _crud_router(
        "/breakdown-events",
        "maintenance.breakdown_events",
        M.BreakdownEvent,
        S.BreakdownEventIn,
        S.BreakdownEventOut,
    )
)
router.include_router(
    _crud_router("/part-usages", "maintenance.part_usages", M.PartUsage, S.PartUsageIn, S.PartUsageOut)
)


@router.post(
    "/plans/schedule-preventive",
    response_model=S.SchedulePreventiveOut,
    tags=["maintenance.plans"],
)
def schedule_preventive(body: S.SchedulePreventiveIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.schedule_preventive_work_orders(
        db,
        tenant_id=principal.tenant_id,
        through_date=body.through_date,
        plant_id=body.plant_id,
    )


@router.post(
    "/breakdown-events/post",
    response_model=S.PostBreakdownOut,
    tags=["maintenance.breakdown_events"],
)
def post_breakdown(body: S.PostBreakdownIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.post_breakdown(
            db,
            tenant_id=principal.tenant_id,
            breakdown_event_id=body.breakdown_event_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post(
    "/part-usages/consume",
    response_model=S.ConsumePartOut,
    tags=["maintenance.part_usages"],
)
def consume_part(body: S.ConsumePartIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.consume_part(
            db, tenant_id=principal.tenant_id, part_usage_id=body.part_usage_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
