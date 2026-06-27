"""CAI API — ``/api/v1/chem-ai``."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from app.deps import get_scoped_session
from app.modules.base.router import _crud_router
from app.modules.base.service import NotFoundError
from app.modules.chem_ai import models as M, schemas as S, service

router = APIRouter(prefix="/api/v1/chem-ai")

router.include_router(_crud_router("/sds-documents", "chem_ai.sds", M.SdsDocument, S.SdsDocumentIn, S.SdsDocumentOut))
router.include_router(_crud_router("/compatibility-matrix", "chem_ai.compat", M.CompatibilityMatrix, S.CompatibilityIn, S.CompatibilityOut))


def _err(e):
    if isinstance(e, NotFoundError):
        return HTTPException(status_code=404, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


# ---- recommendation inbox (AI-REC) ----
@router.get("/recommendations", response_model=list[S.RecommendationOut], tags=["chem_ai.inbox"])
def list_recommendations(
    status: str | None = Query(default=None),
    source_kind: str | None = Query(default=None),
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    q = select(M.AiRecommendation).where(M.AiRecommendation.tenant_id == principal.tenant_id)
    if status:
        q = q.where(M.AiRecommendation.status == status)
    if source_kind:
        q = q.where(M.AiRecommendation.source_kind == source_kind)
    return list(db.execute(q.order_by(M.AiRecommendation.created_at.desc()).limit(200)).scalars().all())


@router.post("/recommendations/{rec_id}/decide", response_model=S.RecommendationOut, tags=["chem_ai.inbox"])
def decide_recommendation(rec_id: UUID, body: S.DecideRecommendationIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.decide_recommendation(
            db, tenant_id=principal.tenant_id, rec_id=rec_id,
            decision=body.decision, user_id=principal.user_id, note=body.note,
        )
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


# ---- AI-SDS ----
@router.post("/sds-documents/{sds_id}/extract", response_model=S.SdsExtractionDetailOut, status_code=201, tags=["chem_ai.sds"])
def extract_sds(sds_id: UUID, body: S.ExtractSdsIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        ext = service.extract_sds(db, tenant_id=principal.tenant_id, sds_document_id=sds_id, raw_text=body.raw_text)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    comps = db.execute(
        select(M.SdsComponent).where(
            M.SdsComponent.tenant_id == principal.tenant_id,
            M.SdsComponent.extraction_id == ext.id,
        )
    ).scalars().all()
    return {"extraction": ext, "components": list(comps)}


# ---- AI-YIELD ----
@router.post("/yield/predict", response_model=S.YieldPredictionOut, status_code=201, tags=["chem_ai.yield"])
def predict_yield(batch_order_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.predict_yield(db, tenant_id=principal.tenant_id, batch_order_id=batch_order_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# ---- AI-SCHED ----
@router.post("/schedule/optimize", response_model=S.ScheduleOut, tags=["chem_ai.schedule"])
def optimize_schedule(body: S.OptimizeScheduleIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.optimize_schedule(db, tenant_id=principal.tenant_id, batch_order_ids=body.batch_order_ids)


# ---- Phase C4 — specialty-chemical analytics ----
from app.modules.chem_ai import analytics_service  # noqa: E402


@router.get("/analytics/specialty", tags=["chem_ai.analytics"])
def specialty_analytics(scope=Depends(get_scoped_session)):
    """Specialty-chemical KPI bundle: batch yield by family, first-pass QA
    rate, COA turnaround, retest exposure, trial-to-commercial conversion."""
    db, principal = scope
    return analytics_service.specialty_dashboard(db, tenant_id=principal.tenant_id)
