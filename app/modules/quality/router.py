from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select  # noqa: F401  (used by GET /loom-state/{id}/defects)

from app.deps import get_scoped_session
from app.modules.base.router import _crud_router  # Phase 3e factory: full CRUD (GET/POST/PATCH/DELETE)
from app.modules.quality import models as M
from app.modules.quality import schemas as S
from app.modules.quality import service


router = APIRouter(prefix="/api/v1/quality")
router.include_router(_crud_router("/qc-plans", "quality.qc_plans", M.QcPlan, S.QcPlanIn, S.QcPlanOut))
router.include_router(_crud_router("/qc-parameters", "quality.qc_parameters", M.QcParameter, S.QcParameterIn, S.QcParameterOut))
router.include_router(_crud_router("/inspection-lots", "quality.inspection_lots", M.InspectionLot, S.InspectionLotIn, S.InspectionLotOut))
router.include_router(_crud_router("/inspection-results", "quality.inspection_results", M.InspectionResult, S.InspectionResultIn, S.InspectionResultOut))
router.include_router(_crud_router("/non-conformances", "quality.non_conformances", M.NonConformance, S.NonConformanceIn, S.NonConformanceOut))
router.include_router(_crud_router("/capas", "quality.capas", M.Capa, S.CapaIn, S.CapaOut))
router.include_router(_crud_router("/certificates", "quality.certificates", M.Certificate, S.CertificateIn, S.CertificateOut))
router.include_router(_crud_router(
    "/defect-catalog", "quality.defect_catalog",
    M.FabricDefectCatalog, S.FabricDefectCatalogIn, S.FabricDefectCatalogOut,
))
# Phase Tally-lite P3 (M4) — QC checkpoint chain (per Style/Product
# ordered bundle of QcPlan rows).
router.include_router(_crud_router(
    "/qc-checkpoint-chains", "quality.qc_checkpoint_chains",
    M.QcCheckpointChain, S.QcCheckpointChainIn, S.QcCheckpointChainOut,
))
router.include_router(_crud_router(
    "/qc-checkpoint-chain-steps", "quality.qc_checkpoint_chain_steps",
    M.QcCheckpointChainStep, S.QcCheckpointChainStepIn, S.QcCheckpointChainStepOut,
))


# ---------------------------------------------------------------------------
# R6 / V2D-AID — loom-state fabric grading endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/loom-state/start",
    response_model=S.LoomStateStartOut,
    status_code=201,
    tags=["quality.loom_state"],
)
def loom_state_start(body: S.LoomStateStartIn, scope=Depends(get_scoped_session)):
    """R6 LS3 — open an IN_PROCESS InspectionLot for one fabric roll."""
    db, principal = scope
    try:
        insp = service.start_loom_state_inspection(
            db, tenant_id=principal.tenant_id, payload=body.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return S.LoomStateStartOut(
        inspection_lot_id=insp.id,
        number=insp.number,
        status=insp.status,
        roll_number=insp.roll_number,
        length_m=insp.length_m,
        width_cm=insp.width_cm,
    )


@router.post(
    "/loom-state/{inspection_lot_id}/defects",
    response_model=list[S.FabricDefectOut],
    status_code=201,
    tags=["quality.loom_state"],
)
def loom_state_add_defects(
    inspection_lot_id: UUID,
    body: S.FabricDefectsBulkIn,
    scope=Depends(get_scoped_session),
):
    """R6 LS3 — bulk-add FabricDefect rows; each row's ``points`` is
    auto-computed via the 4-point rule (unless the catalog has a
    ``points_override``)."""
    db, principal = scope
    try:
        rows = service.add_fabric_defects(
            db,
            tenant_id=principal.tenant_id,
            inspection_lot_id=inspection_lot_id,
            defects=[d.model_dump() for d in body.defects],
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return rows


@router.post(
    "/loom-state/{inspection_lot_id}/finalize",
    response_model=S.LoomStateFinalizeOut,
    tags=["quality.loom_state"],
)
def loom_state_finalize(
    inspection_lot_id: UUID,
    scope=Depends(get_scoped_session),
):
    """R6 LS3 — sum points, normalise to 100 sq.yd, map to grade
    (A/B/C/REJECT), close the inspection, and tag the inventory.lot."""
    db, principal = scope
    try:
        return service.finalize_loom_state_inspection(
            db,
            tenant_id=principal.tenant_id,
            inspection_lot_id=inspection_lot_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get(
    "/loom-state",
    response_model=list[S.LoomStateInspectionOut],
    tags=["quality.loom_state"],
)
def loom_state_list(
    grade: str | None = Query(default=None, pattern=r"^(A|B|C|REJECT)$"),
    status: str | None = Query(default=None, pattern=r"^(PLANNED|IN_PROGRESS|PASSED|FAILED|CANCELLED)$"),
    limit: int = Query(default=200, ge=1, le=2000),
    scope=Depends(get_scoped_session),
):
    """R6 LS3 — filter loom-state inspections by grade/status."""
    db, principal = scope
    return service.list_loom_state_inspections(
        db,
        tenant_id=principal.tenant_id,
        grade=grade,
        status=status,
        limit=limit,
    )


@router.get(
    "/loom-state/{inspection_lot_id}/defects",
    response_model=list[S.FabricDefectOut],
    tags=["quality.loom_state"],
)
def loom_state_list_defects(
    inspection_lot_id: UUID,
    scope=Depends(get_scoped_session),
):
    """R6 LS4 — list every FabricDefect for an inspection. Used by the
    web roll-detail panel to render the defect log."""
    db, principal = scope
    rows = db.execute(
        select(M.FabricDefect)
        .where(
            M.FabricDefect.tenant_id == principal.tenant_id,
            M.FabricDefect.inspection_lot_id == inspection_lot_id,
        )
        .order_by(M.FabricDefect.position_m.asc().nulls_last())
    ).scalars().all()
    return list(rows)


# Phase 3k: filter helpers so the parameter / measurement drawers
# don't have to pull every row in the tenant. The shared
# ``_crud_router`` already exposes flat list endpoints; these scoped
# variants stack alongside them under the same prefixes.

@router.get(
    "/qc-plans/{plan_id}/parameters",
    response_model=list[S.QcParameterOut],
    tags=["quality.qc_parameters"],
)
def list_parameters_for_plan(plan_id: UUID, scope=Depends(get_scoped_session)):
    """All ``QcParameter`` rows for a single plan, ordered by
    ``sequence`` so the drawer renders in the planner's intended
    order."""
    db, principal = scope
    rows = db.execute(
        select(M.QcParameter)
        .where(
            M.QcParameter.tenant_id == principal.tenant_id,
            M.QcParameter.qc_plan_id == plan_id,
        )
        .order_by(M.QcParameter.sequence, M.QcParameter.code)
    ).scalars().all()
    return rows


@router.get(
    "/inspection-lots/{lot_id}/results",
    response_model=list[S.InspectionResultOut],
    tags=["quality.inspection_results"],
)
def list_results_for_inspection(lot_id: UUID, scope=Depends(get_scoped_session)):
    """All ``InspectionResult`` rows captured against an inspection
    lot. Used by the measurement drawer + the close-inspection
    sanity check (``service.close_inspection`` already does its own
    DB lookup but the web side wants the rows for display)."""
    db, principal = scope
    rows = db.execute(
        select(M.InspectionResult)
        .where(
            M.InspectionResult.tenant_id == principal.tenant_id,
            M.InspectionResult.inspection_lot_id == lot_id,
        )
        .order_by(M.InspectionResult.parameter_code)
    ).scalars().all()
    return rows


@router.post(
    "/inspection-lots/{lot_id}/results/upsert",
    response_model=list[S.InspectionResultOut],
    tags=["quality.inspection_results"],
)
def upsert_inspection_results(
    lot_id: UUID,
    body: S.InspectionResultsBulkIn,
    scope=Depends(get_scoped_session),
):
    """Phase 3k bulk save from the measurement drawer. Each item is
    keyed by (inspection_lot_id, qc_parameter_id); existing rows are
    updated, new rows are inserted. The auto-verdict helper
    populates ``verdict`` against the parameter's limits when the
    caller leaves it blank — the inspector can override on a per-
    row basis."""
    db, principal = scope
    try:
        return service.upsert_inspection_results(
            db,
            tenant_id=principal.tenant_id,
            inspection_lot_id=lot_id,
            items=[i.model_dump() for i in body.items],
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get(
    "/certificates/{cert_id}/pdf",
    tags=["quality.certificates"],
    responses={200: {"content": {"application/pdf": {}, "text/html": {}}}},
)
def export_certificate_pdf(cert_id: UUID, scope=Depends(get_scoped_session)):
    """Phase 3k certificate export. Renders the certificate row +
    its bound lot + inspection details into either a PDF (when the
    optional ``[reporting]`` extras are installed) or an HTML
    document (always available). The browser/Download button on
    the web side just opens the URL — content-type negotiation
    handles the rest."""
    db, principal = scope
    out = service.render_certificate(
        db, tenant_id=principal.tenant_id, certificate_id=cert_id
    )
    return Response(content=out["body"], media_type=out["media_type"], headers=out["headers"])


@router.post("/inspection-lots/close", response_model=S.CloseInspectionOut, tags=["quality.inspection_lots"])
def close_inspection(body: S.CloseInspectionIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.close_inspection(db, tenant_id=principal.tenant_id, payload=body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post("/inspection-lots/spawn-rework", response_model=S.SpawnReworkOut, tags=["quality.rework"])
def spawn_rework(body: S.SpawnReworkIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.spawn_rework(
            db,
            tenant_id=principal.tenant_id,
            inspection_lot_id=body.inspection_lot_id,
            qty=body.qty,
            number=body.number,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
