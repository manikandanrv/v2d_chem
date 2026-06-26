from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.deps import get_scoped_session
from app.modules.base import service as base_service
from app.modules.base.router import _crud_router  # full GET/POST/PATCH/DELETE factory
from app.modules.costing import models as M
from app.modules.costing import schemas as S
from app.modules.costing import service


router = APIRouter(prefix="/api/v1/costing")
router.include_router(_crud_router("/cost-versions", "costing.cost_versions", M.CostVersion, S.CostVersionIn, S.CostVersionOut))
router.include_router(_crud_router("/std-cost-components", "costing.std_components", M.StdCostComponent, S.StdCostComponentIn, S.StdCostComponentOut))
router.include_router(_crud_router("/actual-cost-components", "costing.actual_components", M.ActualCostComponent, S.ActualCostComponentIn, S.ActualCostComponentOut))


@router.post("/rollup", response_model=S.RollupResult, tags=["costing.rollup"])
def rollup(body: S.RollupRequest, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.roll_up_standard_cost(
            db,
            tenant_id=principal.tenant_id,
            version_id=body.cost_version_id,
            variant_id=body.product_variant_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/accumulate", response_model=S.AccumulateResult, tags=["costing.actual"])
def accumulate(body: S.AccumulateRequest, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.accumulate_actual(
            db,
            tenant_id=principal.tenant_id,
            po_id=body.production_order_id,
            version_id=body.cost_version_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/variance", response_model=S.VarianceResult, tags=["costing.variance"])
def variance(body: S.VarianceRequest, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.compute_variance(
        db,
        tenant_id=principal.tenant_id,
        po_id=body.production_order_id,
        version_id=body.cost_version_id,
    )


@router.post("/rollup-style", response_model=S.StyleRollupResult, tags=["costing.rollup"])
def rollup_style(body: S.StyleRollupRequest, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.rollup_style(
            db,
            tenant_id=principal.tenant_id,
            style_id=body.style_id,
            version_id=body.cost_version_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e