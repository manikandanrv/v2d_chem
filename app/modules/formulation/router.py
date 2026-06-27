"""FML API — ``/api/v1/formulation``."""

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import get_scoped_session
from app.modules.base.router import _crud_router
from app.modules.base.service import NotFoundError
from app.modules.formulation import models as M, schemas as S, service

router = APIRouter(prefix="/api/v1/formulation")

# Plain CRUD for the master + child grids.
router.include_router(_crud_router(
    "/formula-masters", "formulation.masters",
    M.FormulaMaster, S.FormulaMasterIn, S.FormulaMasterOut,
))
router.include_router(_crud_router(
    "/components", "formulation.components",
    M.FormulaComponent, S.FormulaComponentIn, S.FormulaComponentOut,
))
router.include_router(_crud_router(
    "/parameters", "formulation.parameters",
    M.FormulaParameter, S.FormulaParameterIn, S.FormulaParameterOut,
))


@router.post(
    "/formula-masters/{master_id}/revisions",
    response_model=S.FormulaRevisionOut, status_code=201,
    tags=["formulation.revisions"],
)
def create_revision(master_id: UUID, body: S.CreateRevisionIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.create_revision(
            db, tenant_id=principal.tenant_id, master_id=master_id, payload=body.model_dump(),
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get(
    "/formula-masters/{master_id}/revisions",
    response_model=list[S.FormulaRevisionOut], tags=["formulation.revisions"],
)
def list_revisions(master_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.list_revisions(db, tenant_id=principal.tenant_id, master_id=master_id)


@router.get(
    "/revisions/{rev_id}", response_model=S.RevisionDetailOut,
    tags=["formulation.revisions"],
)
def revision_detail(rev_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.get_detail(db, tenant_id=principal.tenant_id, rev_id=rev_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/revisions/{rev_id}/submit", response_model=S.FormulaRevisionOut,
    tags=["formulation.revisions"],
)
def submit_revision(rev_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.submit_for_review(db, tenant_id=principal.tenant_id, rev_id=rev_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post(
    "/revisions/{rev_id}/approvals", response_model=S.FormulaRevisionOut,
    tags=["formulation.revisions"],
)
def record_approval(rev_id: UUID, body: S.RecordApprovalIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.record_approval(
            db, tenant_id=principal.tenant_id, rev_id=rev_id,
            role=body.role, decision=body.decision,
            approver_user_id=principal.user_id, comment=body.comment,
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get(
    "/revisions/{rev_id}/cost", response_model=S.CostBreakdownOut,
    tags=["formulation.revisions"],
)
def revision_cost(rev_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.compute_cost(db, tenant_id=principal.tenant_id, rev_id=rev_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get(
    "/revisions/{rev_id}/scale", response_model=S.ScaleUpOut,
    tags=["formulation.revisions"],
)
def revision_scale(
    rev_id: UUID,
    factor: Decimal = Query(..., gt=0, description="batch-size multiplier"),
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        return service.scale_up(db, tenant_id=principal.tenant_id, rev_id=rev_id, factor=factor)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
