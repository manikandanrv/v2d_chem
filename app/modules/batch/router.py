"""BMF API — ``/api/v1/batch``."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.deps import get_scoped_session
from app.modules.base.router import _crud_router
from app.modules.base.service import NotFoundError
from app.modules.batch import models as M, schemas as S, service

router = APIRouter(prefix="/api/v1/batch")

router.include_router(_crud_router(
    "/orders", "batch.orders", M.BatchOrder, S.BatchOrderIn, S.BatchOrderOut,
))
router.include_router(_crud_router(
    "/tickets", "batch.tickets", M.BatchTicket, S.BatchTicketIn, S.BatchTicketOut,
))
router.include_router(_crud_router(
    "/steps", "batch.steps", M.BatchStepLog, S.BatchStepLogIn, S.BatchStepLogOut,
))
router.include_router(_crud_router(
    "/charges", "batch.charges", M.BatchMaterialCharge, S.MaterialChargeIn, S.MaterialChargeOut,
))
router.include_router(_crud_router(
    "/observations", "batch.observations", M.InProcessObservation, S.ObservationIn, S.ObservationOut,
))


def _err(e):
    if isinstance(e, NotFoundError):
        return HTTPException(status_code=404, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


@router.post("/orders/from-formula", response_model=S.BatchOrderOut, status_code=201, tags=["batch.orders"])
def create_from_formula(body: S.CreateBatchFromFormulaIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.create_from_formula(db, tenant_id=principal.tenant_id, payload=body.model_dump())
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.post("/orders/{order_id}/release", response_model=S.BatchOrderOut, tags=["batch.orders"])
def release_order(order_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.release_order(db, tenant_id=principal.tenant_id, order_id=order_id)
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.post("/orders/{order_id}/start-ticket", response_model=S.BatchTicketOut, status_code=201, tags=["batch.tickets"])
def start_ticket(order_id: UUID, body: S.BatchTicketIn | None = None, scope=Depends(get_scoped_session)):
    db, principal = scope
    payload = {"batch_order_id": order_id, "notes": (body.notes if body else None)}
    try:
        return service.start_ticket(db, tenant_id=principal.tenant_id, payload=payload)
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.post("/steps/{step_id}/sign", response_model=S.BatchStepLogOut, tags=["batch.steps"])
def sign_step(step_id: UUID, body: S.SignStepIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.sign_step(
            db, tenant_id=principal.tenant_id, step_id=step_id,
            user_id=principal.user_id, result=body.result,
        )
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.post("/orders/{order_id}/close", response_model=S.BatchOrderOut, tags=["batch.orders"])
def close_batch(order_id: UUID, body: S.CloseBatchIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.close_batch(db, tenant_id=principal.tenant_id, order_id=order_id, payload=body.model_dump())
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.get("/orders/{order_id}/genealogy", response_model=S.BatchGenealogyOut, tags=["batch.orders"])
def genealogy(order_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.get_genealogy(db, tenant_id=principal.tenant_id, order_id=order_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/orders/{order_id}/retained-samples", response_model=list[S.RetainedSampleOut], tags=["batch.orders"])
def retained_samples(order_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    from sqlalchemy import select
    return db.execute(
        select(M.RetainedSample).where(
            M.RetainedSample.tenant_id == principal.tenant_id,
            M.RetainedSample.batch_order_id == order_id,
        )
    ).scalars().all()
