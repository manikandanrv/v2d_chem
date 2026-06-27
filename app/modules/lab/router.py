"""LAB API — ``/api/v1/lab``."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import get_scoped_session
from app.modules.base.router import _crud_router
from app.modules.base.service import NotFoundError
from app.modules.lab import models as M, schemas as S, service

router = APIRouter(prefix="/api/v1/lab")

router.include_router(_crud_router("/projects", "lab.projects", M.DevelopmentProject, S.ProjectIn, S.ProjectOut))
router.include_router(_crud_router("/trial-requests", "lab.trials", M.TrialRequest, S.TrialRequestIn, S.TrialRequestOut))
router.include_router(_crud_router("/experiment-runs", "lab.runs", M.ExperimentRun, S.ExperimentRunIn, S.ExperimentRunOut))
router.include_router(_crud_router("/observations", "lab.observations", M.ExperimentObservation, S.ObservationIn, S.ObservationOut))
router.include_router(_crud_router("/lab-samples", "lab.samples", M.LabSample, S.LabSampleIn, S.LabSampleOut))
router.include_router(_crud_router("/scale-ups", "lab.scaleups", M.ScaleUpHandoff, S.ScaleUpIn, S.ScaleUpOut))


def _err(e):
    if isinstance(e, NotFoundError):
        return HTTPException(status_code=404, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


@router.post("/trial-requests/from-cts/{sample_request_id}", response_model=S.TrialRequestOut, status_code=201, tags=["lab.trials"])
def trial_from_cts(sample_request_id: UUID, body: S.TrialFromCtsIn, scope=Depends(get_scoped_session)):
    """Intake a LAB trial from a CTS sample request (cross-module link)."""
    db, principal = scope
    tr = M.TrialRequest(
        tenant_id=principal.tenant_id,
        number=body.number,
        project_id=body.project_id,
        customer_id=body.customer_id,
        application=body.application,
        candidate_variant_id=body.candidate_variant_id,
        source="TECH_SERVICE",
        status="ACCEPTED",
    )
    db.add(tr)
    db.flush()
    # back-link the CTS sample request when present
    from app.modules.cts.models import SampleRequest as _SR
    sr = db.get(_SR, sample_request_id)
    if sr is not None and sr.tenant_id == principal.tenant_id:
        sr.trial_request_id = tr.id
        sr.status = "EVALUATING"
    db.commit()
    return tr


@router.post("/experiment-runs/{run_id}/start", response_model=S.ExperimentRunOut, tags=["lab.runs"])
def start_run(run_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.start_run(db, tenant_id=principal.tenant_id, run_id=run_id, user_id=principal.user_id)
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.post("/experiment-runs/{run_id}/complete", response_model=S.ExperimentRunOut, tags=["lab.runs"])
def complete_run(run_id: UUID, outcome: str | None = None, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.complete_run(db, tenant_id=principal.tenant_id, run_id=run_id, outcome=outcome)
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.post("/experiment-runs/{run_id}/abandon", response_model=S.ExperimentRunOut, tags=["lab.runs"])
def abandon_run(run_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.abandon_run(db, tenant_id=principal.tenant_id, run_id=run_id)
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.get("/experiment-run-compare", response_model=S.CompareOut, tags=["lab.runs"])
def compare(ids: str = Query(..., description="comma-separated run ids"), scope=Depends(get_scoped_session)):
    db, principal = scope
    run_ids = [UUID(x) for x in ids.split(",") if x.strip()]
    return service.compare_runs(db, tenant_id=principal.tenant_id, run_ids=run_ids)


@router.post("/lab-samples/{sample_id}/handoff", response_model=S.LabSampleOut, tags=["lab.samples"])
def handoff(sample_id: UUID, body: S.HandoffIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.handoff_sample(
            db, tenant_id=principal.tenant_id, sample_id=sample_id,
            from_user_id=principal.user_id, to_user_id=body.to_user_id,
            action=body.action, note=body.note,
        )
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e


@router.post("/scale-ups/{handoff_id}/transfer", response_model=S.ScaleUpOut, tags=["lab.scaleups"])
def transfer_scale_up(handoff_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.transfer_scale_up(db, tenant_id=principal.tenant_id, handoff_id=handoff_id, user_id=principal.user_id)
    except (NotFoundError, ValueError) as e:
        raise _err(e) from e
