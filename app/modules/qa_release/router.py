"""QAR API — ``/api/v1/qa-release``."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app.deps import get_scoped_session
from app.modules.base.router import _crud_router
from app.modules.base.service import NotFoundError
from app.modules.qa_release import models as M, schemas as S, service

router = APIRouter(prefix="/api/v1/qa-release")

router.include_router(_crud_router(
    "/test-methods", "qa_release.methods", M.TestMethod, S.TestMethodIn, S.TestMethodOut,
))
router.include_router(_crud_router(
    "/specifications", "qa_release.specs", M.ProductSpecification, S.ProductSpecificationIn, S.ProductSpecificationOut,
))
router.include_router(_crud_router(
    "/spec-parameters", "qa_release.spec_params", M.SpecificationParameter, S.SpecParameterIn, S.SpecParameterOut,
))
router.include_router(_crud_router(
    "/samples", "qa_release.samples", M.QaSample, S.QaSampleIn, S.QaSampleOut,
))
router.include_router(_crud_router(
    "/results", "qa_release.results", M.TestResult, S.TestResultIn, S.TestResultOut,
))
router.include_router(_crud_router(
    "/retest-schedules", "qa_release.retest", M.RetestSchedule, S.RetestScheduleIn, S.RetestScheduleOut,
))


def _err(e):
    if isinstance(e, NotFoundError):
        return HTTPException(status_code=404, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


@router.get("/releases", response_model=list[S.QaReleaseOut], tags=["qa_release.releases"])
def list_releases(scope=Depends(get_scoped_session)):
    db, principal = scope
    return db.execute(
        select(M.QaRelease).where(M.QaRelease.tenant_id == principal.tenant_id)
        .order_by(M.QaRelease.created_at.desc()).limit(200)
    ).scalars().all()


@router.post("/releases", response_model=S.QaReleaseOut, status_code=201, tags=["qa_release.releases"])
def open_release(body: S.OpenReleaseIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    rel = service.open_release_for_batch(
        db, tenant_id=principal.tenant_id,
        batch_order_id=body.batch_order_id, lot_id=body.lot_id,
        specification_id=body.specification_id,
    )
    db.commit()
    return rel


@router.get("/releases/{rel_id}", response_model=S.QaReleaseOut, tags=["qa_release.releases"])
def get_release(rel_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    rel = db.get(M.QaRelease, rel_id)
    if rel is None or rel.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="QaRelease not found")
    return rel


@router.post("/releases/{rel_id}/start-testing", response_model=S.QaReleaseOut, tags=["qa_release.releases"])
def start_testing(rel_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.start_testing(db, tenant_id=principal.tenant_id, rel_id=rel_id)
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.post("/releases/{rel_id}/decide", response_model=S.QaReleaseOut, tags=["qa_release.releases"])
def decide_release(rel_id: UUID, body: S.DecideReleaseIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.decide_release(
            db, tenant_id=principal.tenant_id, rel_id=rel_id,
            decision=body.decision, user_id=principal.user_id, notes=body.notes,
        )
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.post("/releases/{rel_id}/coa", response_model=S.CoaDocumentOut, status_code=201, tags=["qa_release.coa"])
def generate_coa(rel_id: UUID, body: S.GenerateCoaIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.generate_coa(db, tenant_id=principal.tenant_id, rel_id=rel_id, issued_to=body.issued_to)
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.get("/coa/{coa_id}", response_model=S.CoaDetailOut, tags=["qa_release.coa"])
def coa_detail(coa_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.get_coa_detail(db, tenant_id=principal.tenant_id, coa_id=coa_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/lots/{lot_id}/shippable", response_model=S.ShippableOut, tags=["qa_release.releases"])
def lot_shippable(lot_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.lot_shippable(db, tenant_id=principal.tenant_id, lot_id=lot_id)


# ---------------------------------------------------------------------------
# Phase C4 — stability & retest scheduler.
# ---------------------------------------------------------------------------
from datetime import date as _date  # noqa: E402

from app.modules.qa_release import stability_service  # noqa: E402


@router.post("/stability/scan", tags=["qa_release.stability"])
def stability_scan(as_of: _date | None = None, scope=Depends(get_scoped_session)):
    """Transition lots by expiry/retest and open retest schedules. Pass
    ``as_of`` to scan against a specific date (defaults to today)."""
    db, principal = scope
    return stability_service.run_stability_scan(db, tenant_id=principal.tenant_id, as_of=as_of)


@router.get("/stability/due", tags=["qa_release.stability"])
def stability_due(scope=Depends(get_scoped_session)):
    db, principal = scope
    return stability_service.list_due(db, tenant_id=principal.tenant_id)
