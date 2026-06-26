from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from app.deps import get_scoped_session
from app.modules.base.service import NotFoundError
from app.modules.base import service as base_service
from app.modules.inventory import material_request_service as mr_service
from app.modules.production import auto_mr_service
from app.modules.production import models as M
from app.modules.production import schemas as S
from app.modules.production import service


def _crud_router(prefix: str, tag: str, model, schema_in, schema_out):
    r = APIRouter(prefix=prefix, tags=[tag])

    @r.post("", response_model=schema_out, status_code=201)
    def create(body: schema_in, scope=Depends(get_scoped_session)):
        db, principal = scope
        return base_service.create(db, model, body.model_dump(), tenant_id=principal.tenant_id)

    @r.get("", response_model=list[schema_out])
    def list_(scope=Depends(get_scoped_session)):
        db, principal = scope
        return base_service.list_all(db, model, tenant_id=principal.tenant_id)

    @r.get("/{obj_id}", response_model=schema_out)
    def get(obj_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        return base_service.get(db, model, obj_id, tenant_id=principal.tenant_id)

    return r


router = APIRouter(prefix="/api/v1/production")
router.include_router(_crud_router("/demands", "production.demands", M.ProductionDemand, S.ProductionDemandIn, S.ProductionDemandOut))
router.include_router(_crud_router("/subcontract-jobs", "production.subcontract_jobs", M.SubcontractJob, S.SubcontractJobIn, S.SubcontractJobOut))
router.include_router(_crud_router(
    "/subcontract-rate-cards", "production.subcontract_rate_cards",
    M.SubcontractRateCard, S.SubcontractRateCardIn, S.SubcontractRateCardOut,
))
router.include_router(_crud_router(
    "/subcontract-deviations", "production.subcontract_deviations",
    M.SubcontractDeviation, S.SubcontractDeviationIn, S.SubcontractDeviationOut,
))


@router.post("/orders", response_model=S.ProductionOrderOut, status_code=201, tags=["production.orders"])
def create_order(body: S.ProductionOrderCreateIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.create_production_order(
            db, tenant_id=principal.tenant_id, payload=body.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/orders", response_model=list[S.ProductionOrderOut], tags=["production.orders"])
def list_orders(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.ProductionOrder, tenant_id=principal.tenant_id)


@router.get(
    "/dashboard-summary",
    response_model=S.DashboardSummaryOut,
    tags=["production.dashboard"],
)
def dashboard_summary(scope=Depends(get_scoped_session)):
    """Phase 3n — counts for the landing ``/`` tiles."""
    db, principal = scope
    return service.dashboard_summary(db, tenant_id=principal.tenant_id)


@router.get("/orders/{po_id}", response_model=S.ProductionOrderOut, tags=["production.orders"])
def get_order(po_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.get(db, M.ProductionOrder, po_id, tenant_id=principal.tenant_id)


@router.post("/orders/{po_id}/release", response_model=S.ReleaseOrderResult, tags=["production.orders"])
def release_order(po_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.release_production_order(db, tenant_id=principal.tenant_id, po_id=po_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.delete("/orders/{po_id}", status_code=204, tags=["production.orders"])
def delete_order(po_id: UUID, scope=Depends(get_scoped_session)):
    """Delete a DRAFT MO + its exploded operations. RELEASED and later
    statuses can't be deleted (have child material issues / op logs /
    outputs). Returns 409 with a clear message on status violation."""
    db, principal = scope
    try:
        service.delete_production_order(db, tenant_id=principal.tenant_id, po_id=po_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return None


# ---------------------------------------------------------------------------
# Phase MMI-X — Production Order → auto Material Request.
#
# Walks the PO's BoM, builds a DRAFT MR with one line per
# component (scaled by qty_planned × scrap_pct). The MR plugs
# into the MMI-B workflow unchanged; the source_doc_type +
# production_order_id markers let reports tie consumption back
# to the originating PO.
# ---------------------------------------------------------------------------


class RequestMaterialsBody(BaseModel):
    """POST body for ``/orders/{po_id}/request-materials``.

    ``request_from_location_id`` is mandatory — the supervisor
    has to pick the consuming bench. The rest are optional and
    flow straight onto the resulting MR header."""

    model_config = ConfigDict(extra="forbid")

    request_from_location_id: UUID
    supply_from_location_id: UUID | None = None
    machine_id: UUID | None = None
    number: str | None = None


@router.post(
    "/orders/{po_id}/request-materials",
    tags=["production.orders"],
)
def request_materials_from_bom(
    po_id: UUID,
    body: RequestMaterialsBody = Body(...),
    scope=Depends(get_scoped_session),
):
    """Walks the production order's BoM and creates a DRAFT
    material request with one line per component."""
    db, principal = scope
    try:
        mr = auto_mr_service.create_mr_from_production_order(
            db, po_id, tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            request_from_location_id=body.request_from_location_id,
            supply_from_location_id=body.supply_from_location_id,
            machine_id=body.machine_id,
            number=body.number,
        )
    except auto_mr_service.AutoMrError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return mr_service.to_out(db, mr, tenant_id=principal.tenant_id)


@router.get("/orders/{po_id}/operations", response_model=list[S.ProductionOperationOut], tags=["production.orders"])
def list_order_operations(po_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    rows = base_service.list_all(db, M.ProductionOperation, tenant_id=principal.tenant_id, limit=2000)
    return [r for r in rows if r.production_order_id == po_id]


@router.get(
    "/orders/{po_id}/route-critical-path",
    response_model=S.RouteCriticalPathOut,
    tags=["production.orders"],
)
def order_route_critical_path(po_id: UUID, scope=Depends(get_scoped_session)):
    """Phase 3l.2 per-MO route critical path. Walks the MO's
    operations in sequence, computes per-step duration from the
    parent ``RoutingOperation``'s ``setup_minutes`` +
    ``run_minutes_per_uom * qty_planned``, and reports cumulative
    slack against the MO's ``planned_end``."""
    db, principal = scope
    return service.route_critical_path(db, tenant_id=principal.tenant_id, po_id=po_id)


@router.get(
    "/orders/{po_id}/material-flow",
    response_model=S.MaterialFlowOut,
    tags=["production.orders"],
)
def order_material_flow(po_id: UUID, scope=Depends(get_scoped_session)):
    """Phase 3l.4 — sankey-shaped material flow for a single MO.
    Inputs (variants/lots) flow into operation steps via
    ``prod_material_issue`` (or BOM-planned consumption when no
    issues yet exist for an op); operations flow into output lots
    via ``prod_output``."""
    db, principal = scope
    return service.material_flow(db, tenant_id=principal.tenant_id, po_id=po_id)


@router.get("/operations/{op_id}", response_model=S.ProductionOperationOut, tags=["production.operations"])
def get_operation(op_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.get(db, M.ProductionOperation, op_id, tenant_id=principal.tenant_id)


@router.post("/material-issues", response_model=S.IssueMaterialOut, status_code=201, tags=["production.material"])
def issue_material(body: S.IssueMaterialIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.issue_material(db, tenant_id=principal.tenant_id, payload=body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get(
    "/material-issues",
    response_model=list[S.IssueMaterialOut],
    tags=["production.material"],
)
def list_material_issues(scope=Depends(get_scoped_session)):
    """Phase 3i — feed for the production "Material issues" surface.
    Issuing material itself is a one-shot mutation (Phase 1f); this
    list endpoint backs the history view + drill-down."""
    db, principal = scope
    return base_service.list_all(
        db, M.ProdMaterialIssue, tenant_id=principal.tenant_id, limit=500
    )


@router.post("/outputs", response_model=S.DeclareOutputOut, status_code=201, tags=["production.outputs"])
def declare_output(body: S.DeclareOutputIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.declare_output(db, tenant_id=principal.tenant_id, payload=body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get(
    "/outputs",
    response_model=list[S.DeclareOutputOut],
    tags=["production.outputs"],
)
def list_outputs(scope=Depends(get_scoped_session)):
    """Phase 3i — feed for the production "Declared output" surface."""
    db, principal = scope
    return base_service.list_all(
        db, M.ProdOutput, tenant_id=principal.tenant_id, limit=500
    )


@router.post("/operations/complete", response_model=S.CompleteOperationOut, tags=["production.operations"])
def complete_operation(body: S.CompleteOperationIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.complete_operation(db, tenant_id=principal.tenant_id, payload=body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post(
    "/subcontract-jobs/{job_id}/dispatch",
    response_model=S.SubcontractDispatchOut,
    tags=["production.subcontract_jobs"],
)
def dispatch_subcontract(job_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.dispatch_subcontract(
            db, tenant_id=principal.tenant_id, subcontract_id=job_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post(
    "/subcontract-jobs/{job_id}/return",
    response_model=S.SubcontractReturnOut,
    tags=["production.subcontract_jobs"],
)
def return_subcontract(
    job_id: UUID,
    body: S.SubcontractReturnIn,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        return service.return_subcontract(
            db,
            tenant_id=principal.tenant_id,
            subcontract_id=job_id,
            return_qty=body.return_qty,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post(
    "/subcontract-jobs/{job_id}/close",
    response_model=S.SubcontractCloseOut,
    tags=["production.subcontract_jobs"],
)
def close_subcontract(
    job_id: UUID,
    body: S.SubcontractCloseIn,
    scope=Depends(get_scoped_session),
):
    """SC1 — flip RETURNED → CLOSED. When ``draft_invoice`` is true
    (default) also drafts an idempotent AP vendor invoice computed
    from the most-specific active rate card."""
    db, principal = scope
    try:
        return service.close_subcontract(
            db,
            tenant_id=principal.tenant_id,
            subcontract_id=job_id,
            draft_invoice=body.draft_invoice,
            invoice_number=body.invoice_number,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
