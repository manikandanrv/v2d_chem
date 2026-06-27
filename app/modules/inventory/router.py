from datetime import date as _date, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import cast, or_, select
from sqlalchemy.types import String

from app.deps import get_scoped_session
from app.modules.base.models import Uom as CoreUom
from app.modules.base.router import _crud_router  # full GET/POST/PATCH/DELETE factory
from app.modules.base.service import NotFoundError
from app.modules.base import service as service_base
from app.modules.finance.models import CostCentre as FinanceCostCentre
from app.modules.master import models as M_master
from app.modules.inventory import material_request_service as mr_service
from app.modules.inventory import models as M
from app.modules.inventory import schemas as S
from app.modules.inventory import bom_explosion_service as bom_service
from app.modules.inventory import qr_label_service as qr_service
from app.modules.inventory import replenishment_service as rep_service
from app.modules.inventory import reservation_service as res_service
from app.modules.inventory import scan_service as scan_service
from app.modules.inventory import service
from app.modules.inventory import stock_adjustment_service as adj_service
from app.modules.inventory import stock_count_service as sc_service
from app.modules.inventory import valuation_service as val_service
from app.modules.inventory import voice_service as voice_service


router = APIRouter(prefix="/api/v1/inventory")
router.include_router(_crud_router("/location-types", "inventory.location_types", M.LocationType, S.LocationTypeIn, S.LocationTypeOut))
router.include_router(_crud_router("/locations", "inventory.locations", M.Location, S.LocationIn, S.LocationOut))
router.include_router(_crud_router("/hu-types", "inventory.hu_types", M.HuType, S.HuTypeIn, S.HuTypeOut))
router.include_router(_crud_router("/lots", "inventory.lots", M.Lot, S.LotIn, S.LotOut))
router.include_router(_crud_router("/handling-units", "inventory.handling_units", M.HandlingUnit, S.HandlingUnitIn, S.HandlingUnitOut))


# Phase Tally-lite P3 (S3) — fast EAN-13 lookup for dispatch scanning.
@router.get(
    "/handling-units/by-barcode/{barcode}",
    response_model=S.HandlingUnitOut,
    tags=["inventory.handling_units"],
)
def get_hu_by_barcode(
    barcode: str,
    scope=Depends(get_scoped_session),
):
    """Fetch a handling unit by its EAN-13 barcode. Used at dispatch
    when the operator scans a carton — the scan-to-pack flow needs
    sub-100ms lookups, so this endpoint hits the partial unique index
    on ``(tenant_id, barcode WHERE barcode IS NOT NULL)``."""
    db, principal = scope
    hu = db.execute(
        select(M.HandlingUnit).where(
            M.HandlingUnit.tenant_id == principal.tenant_id,
            M.HandlingUnit.barcode == barcode,
        )
    ).scalar_one_or_none()
    if hu is None:
        raise HTTPException(status_code=404, detail=f"No handling unit with barcode {barcode}")
    return hu
router.include_router(_crud_router("/traceability-links", "inventory.traceability_links", M.TraceabilityLink, S.TraceabilityLinkIn, S.TraceabilityLinkOut))
# V2D-MMI · MMI-A — Stores & Inventory expansion masters + docs.
router.include_router(_crud_router(
    "/item-categories", "inventory.item_categories",
    M.ItemCategory, S.ItemCategoryIn, S.ItemCategoryOut,
))
router.include_router(_crud_router(
    "/reorder-policies", "inventory.reorder_policies",
    M.ReorderPolicy, S.ReorderPolicyIn, S.ReorderPolicyOut,
))
router.include_router(_crud_router(
    "/stock-counts", "inventory.stock_counts",
    M.StockCount, S.StockCountIn, S.StockCountOut,
))
router.include_router(_crud_router(
    "/stock-count-lines", "inventory.stock_count_lines",
    M.StockCountLine, S.StockCountLineIn, S.StockCountLineOut,
))


# ---------------------------------------------------------------------------
# Phase MMI-C — Stock Count state-machine transitions.
#
# Schema + status enum landed in MMI-A; this phase adds the workflow
# verbs. Each transition wraps a service call and surfaces
# WorkflowError → 409. ``post`` writes no inventory_txn yet — the
# variance-adjustment side effect ships in a follow-up phase.
# ---------------------------------------------------------------------------


def _wrap_sc(fn):
    """Same try/except wrap as the material-request endpoints —
    keep the handler bodies a single line each."""
    from functools import wraps

    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except sc_service.WorkflowError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    return inner


for _verb in ("start", "review", "approve", "post", "close", "cancel", "reopen"):
    # Closure-binding shim so each handler captures its own verb.
    def _make(verb=_verb):
        @router.post(
            f"/stock-counts/{{count_id}}/{verb}",
            response_model=S.StockCountOut,
            tags=["inventory.stock_counts"],
        )
        def _transition(count_id: UUID, scope=Depends(get_scoped_session)):  # noqa: ANN201
            db, principal = scope
            handler = getattr(sc_service, verb)
            return _wrap_sc(handler)(db, count_id, tenant_id=principal.tenant_id)

        _transition.__name__ = f"stock_count_{verb}"
        return _transition

    _make()


# ---------------------------------------------------------------------------
# Phase MMI-B — Material Request workflow endpoints.
#
# These don't use ``_crud_router`` because the doc has a state
# machine: create / patch / delete are DRAFT-only, and the
# submit/approve/reject/reserve/issue/close/cancel transitions are
# distinct POST actions. Each handler maps a HTTP request onto a
# matching service function and wraps WorkflowError → 409.
# ---------------------------------------------------------------------------

_mr = APIRouter(prefix="/material-requests", tags=["inventory.material_requests"])


def _serialise(db, principal, req: M.MaterialRequest) -> dict:
    return mr_service.to_out(db, req, tenant_id=principal.tenant_id)


def _wrap_workflow(fn):
    """Wrap a service function so that WorkflowError → 409 and
    NotFoundError → 404. Lets the handlers stay one-liners."""
    from functools import wraps

    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except mr_service.WorkflowError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    return inner


@_mr.post("", response_model=S.MaterialRequestOut, status_code=201)
def create_material_request(
    body: S.MaterialRequestCreate, scope=Depends(get_scoped_session),
):
    db, principal = scope
    payload = body.model_dump()
    req = _wrap_workflow(mr_service.create_request)(
        db, payload, tenant_id=principal.tenant_id, user_id=principal.user_id,
    )
    return _serialise(db, principal, req)


@_mr.get("", response_model=list[S.MaterialRequestOut])
def list_material_requests(
    scope=Depends(get_scoped_session),
    status: str | None = Query(default=None),
):
    db, principal = scope
    rows = mr_service.list_requests(db, tenant_id=principal.tenant_id, status=status)
    return [_serialise(db, principal, r) for r in rows]


@_mr.get("/{request_id}", response_model=S.MaterialRequestOut)
def get_material_request(request_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    req = _wrap_workflow(mr_service._get_request)(
        db, request_id, tenant_id=principal.tenant_id,
    )
    return _serialise(db, principal, req)


@_mr.patch("/{request_id}", response_model=S.MaterialRequestOut)
def patch_material_request(
    request_id: UUID,
    body: S.MaterialRequestHeaderPatch,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    req = _wrap_workflow(mr_service.update_header)(
        db, request_id, patch, tenant_id=principal.tenant_id,
    )
    return _serialise(db, principal, req)


@_mr.delete("/{request_id}", status_code=204)
def delete_material_request(request_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    _wrap_workflow(mr_service.delete_request)(
        db, request_id, tenant_id=principal.tenant_id,
    )


@_mr.post("/{request_id}/submit", response_model=S.MaterialRequestOut)
def submit_material_request(request_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    req = _wrap_workflow(mr_service.submit)(
        db, request_id, tenant_id=principal.tenant_id,
    )
    return _serialise(db, principal, req)


@_mr.post("/{request_id}/approve", response_model=S.MaterialRequestOut)
def approve_material_request(request_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    req = _wrap_workflow(mr_service.approve)(
        db, request_id, tenant_id=principal.tenant_id,
        approver_user_id=principal.user_id,
    )
    return _serialise(db, principal, req)


@_mr.post("/{request_id}/reject", response_model=S.MaterialRequestOut)
def reject_material_request(
    request_id: UUID,
    body: S.MaterialRequestRejectBody | None = None,  # noqa: ARG001 — reserved for future audit
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    req = _wrap_workflow(mr_service.reject)(
        db, request_id, tenant_id=principal.tenant_id,
    )
    return _serialise(db, principal, req)


@_mr.post("/{request_id}/reserve", response_model=S.MaterialRequestOut)
def reserve_material_request(request_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    req = _wrap_workflow(mr_service.reserve)(
        db, request_id, tenant_id=principal.tenant_id,
    )
    return _serialise(db, principal, req)


@_mr.post("/{request_id}/issue", response_model=S.MaterialRequestOut)
def issue_material_request(
    request_id: UUID,
    body: S.MaterialRequestIssueBody,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    issues_payload = [i.model_dump() for i in body.issues]
    req = _wrap_workflow(mr_service.issue)(
        db, request_id, issues_payload, tenant_id=principal.tenant_id,
    )
    return _serialise(db, principal, req)


@_mr.post("/{request_id}/close", response_model=S.MaterialRequestOut)
def close_material_request(request_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    req = _wrap_workflow(mr_service.close)(
        db, request_id, tenant_id=principal.tenant_id,
    )
    return _serialise(db, principal, req)


@_mr.post("/{request_id}/cancel", response_model=S.MaterialRequestOut)
def cancel_material_request(request_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    req = _wrap_workflow(mr_service.cancel)(
        db, request_id, tenant_id=principal.tenant_id,
    )
    return _serialise(db, principal, req)


# Line management — only legal while the parent is DRAFT.
_mrl = APIRouter(prefix="/material-request-lines", tags=["inventory.material_request_lines"])


@_mrl.post("", response_model=S.MaterialRequestLineOut, status_code=201)
def add_material_request_line(
    body: S.MaterialRequestLineAdd, scope=Depends(get_scoped_session),
):
    db, principal = scope
    line = _wrap_workflow(mr_service.add_line)(
        db, body.model_dump(), tenant_id=principal.tenant_id,
    )
    return line


router.include_router(_mr)
router.include_router(_mrl)


# ---------------------------------------------------------------------------
# Phase MMI-D — Stock Adjustment + Wastage Declaration endpoints.
#
# One physical doc with two operator-facing surfaces. The wastage
# surface forces ``adjustment_type=WASTAGE`` on create and filters
# the list to that subset; everything else flows through
# ``/adjustments``.
# ---------------------------------------------------------------------------


def _wrap_adj(fn):
    from functools import wraps

    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except adj_service.WorkflowError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    return inner


def _adj_to_out(db, principal, doc) -> dict:
    return adj_service.to_out(db, doc, tenant_id=principal.tenant_id)


def _register_adjustment_routes(
    prefix: str,
    tag: str,
    *,
    force_type: str | None,
    list_type_filter: str | None,
) -> APIRouter:
    """Build the workflow router. ``force_type`` constrains the doc
    type on create + filters the list; ``list_type_filter`` does the
    same filter but allows mixed-type creates. The wastage surface
    sets both to ``WASTAGE``; the general surface leaves both
    ``None`` (any type permitted, list shows everything)."""
    r = APIRouter(prefix=prefix, tags=[tag])

    @r.post("", response_model=S.StockAdjustmentOut, status_code=201)
    def create_doc(body: S.StockAdjustmentCreate, scope=Depends(get_scoped_session)):
        db, principal = scope
        payload = body.model_dump()
        if (
            force_type
            and "adjustment_type" in body.model_fields_set
            and body.adjustment_type != force_type
        ):
            raise HTTPException(
                status_code=400,
                detail=f"this endpoint accepts only adjustment_type={force_type}",
            )
        doc = _wrap_adj(adj_service.create_doc)(
            db, payload, tenant_id=principal.tenant_id,
            user_id=principal.user_id, force_type=force_type,
        )
        return _adj_to_out(db, principal, doc)

    @r.get("", response_model=list[S.StockAdjustmentOut])
    def list_docs(
        scope=Depends(get_scoped_session),
        status: str | None = Query(default=None),
    ):
        db, principal = scope
        rows = adj_service.list_docs(
            db, tenant_id=principal.tenant_id,
            adjustment_type=list_type_filter, status=status,
        )
        return [_adj_to_out(db, principal, d) for d in rows]

    @r.get("/{doc_id}", response_model=S.StockAdjustmentOut)
    def get_doc(doc_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        doc = _wrap_adj(adj_service._get_doc)(db, doc_id, tenant_id=principal.tenant_id)
        if list_type_filter and doc.adjustment_type != list_type_filter:
            raise HTTPException(status_code=404, detail="document not found in this surface")
        return _adj_to_out(db, principal, doc)

    @r.patch("/{doc_id}", response_model=S.StockAdjustmentOut)
    def patch_doc(
        doc_id: UUID,
        body: S.StockAdjustmentHeaderPatch,
        scope=Depends(get_scoped_session),
    ):
        db, principal = scope
        patch = {k: v for k, v in body.model_dump().items() if v is not None}
        if force_type and "adjustment_type" in patch and patch["adjustment_type"] != force_type:
            raise HTTPException(
                status_code=400,
                detail=f"this endpoint accepts only adjustment_type={force_type}",
            )
        doc = _wrap_adj(adj_service.update_header)(
            db, doc_id, patch, tenant_id=principal.tenant_id,
        )
        return _adj_to_out(db, principal, doc)

    @r.delete("/{doc_id}", status_code=204)
    def delete_doc(doc_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        _wrap_adj(adj_service.delete_doc)(db, doc_id, tenant_id=principal.tenant_id)

    @r.post("/{doc_id}/submit", response_model=S.StockAdjustmentOut)
    def submit_doc(doc_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        doc = _wrap_adj(adj_service.submit)(db, doc_id, tenant_id=principal.tenant_id)
        return _adj_to_out(db, principal, doc)

    @r.post("/{doc_id}/approve", response_model=S.StockAdjustmentOut)
    def approve_doc(doc_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        doc = _wrap_adj(adj_service.approve)(
            db, doc_id, tenant_id=principal.tenant_id,
            approver_user_id=principal.user_id,
        )
        return _adj_to_out(db, principal, doc)

    @r.post("/{doc_id}/reject", response_model=S.StockAdjustmentOut)
    def reject_doc(doc_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        doc = _wrap_adj(adj_service.reject)(db, doc_id, tenant_id=principal.tenant_id)
        return _adj_to_out(db, principal, doc)

    @r.post("/{doc_id}/post", response_model=S.StockAdjustmentOut)
    def post_doc(doc_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        doc = _wrap_adj(adj_service.post)(db, doc_id, tenant_id=principal.tenant_id)
        return _adj_to_out(db, principal, doc)

    @r.post("/{doc_id}/cancel", response_model=S.StockAdjustmentOut)
    def cancel_doc(doc_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        doc = _wrap_adj(adj_service.cancel)(db, doc_id, tenant_id=principal.tenant_id)
        return _adj_to_out(db, principal, doc)

    return r


router.include_router(_register_adjustment_routes(
    "/adjustments", "inventory.stock_adjustments",
    force_type=None, list_type_filter=None,
))
router.include_router(_register_adjustment_routes(
    "/wastage-declarations", "inventory.wastage_declarations",
    force_type="WASTAGE", list_type_filter="WASTAGE",
))


# Line management — only legal while parent is DRAFT (one endpoint
# serves both surfaces because the line table has no type field).
_adj_lines = APIRouter(
    prefix="/stock-adjustment-doc-lines",
    tags=["inventory.stock_adjustment_doc_lines"],
)


@_adj_lines.post("", response_model=S.StockAdjustmentLineOut, status_code=201)
def add_adjustment_line(
    body: S.StockAdjustmentLineAdd, scope=Depends(get_scoped_session),
):
    db, principal = scope
    line = _wrap_adj(adj_service.add_line)(
        db, body.model_dump(), tenant_id=principal.tenant_id,
    )
    return line


router.include_router(_adj_lines)


# ---------------------------------------------------------------------------
# Phase MMI-E — Reservation + BoM/Recipe explosion endpoints.
# ---------------------------------------------------------------------------


def _wrap_res(fn):
    from functools import wraps

    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except res_service.ReservationError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    return inner


_res = APIRouter(prefix="/reservations", tags=["inventory.reservations"])


@_res.post("", response_model=S.ReservationOut, status_code=201)
def create_reservation(
    body: S.ReservationCreate, scope=Depends(get_scoped_session),
):
    db, principal = scope
    res = M.Reservation(
        tenant_id=principal.tenant_id,
        status="ACTIVE",
        **body.model_dump(),
    )
    db.add(res)
    db.commit()
    db.refresh(res)
    return res


@_res.get("", response_model=list[S.ReservationOut])
def list_reservations(
    scope=Depends(get_scoped_session),
    status: str | None = Query(default=None),
    variant_id: UUID | None = Query(default=None),
    location_id: UUID | None = Query(default=None),
):
    db, principal = scope
    return res_service.list_reservations(
        db, tenant_id=principal.tenant_id,
        status=status, variant_id=variant_id, location_id=location_id,
    )


@_res.get("/{reservation_id}", response_model=S.ReservationOut)
def get_reservation(reservation_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return _wrap_res(res_service.get)(db, reservation_id, tenant_id=principal.tenant_id)


@_res.post("/{reservation_id}/release", response_model=S.ReservationOut)
def release_reservation(reservation_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return _wrap_res(res_service.release_one)(
        db, reservation_id, tenant_id=principal.tenant_id,
    )


router.include_router(_res)


# --- BoM/Recipe explosion --------------------------------------------------


def _wrap_bom(fn):
    from functools import wraps

    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except bom_service.ExplosionError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    return inner


_bom = APIRouter(prefix="/bom-explosions", tags=["inventory.bom_explosions"])


@_bom.post("", response_model=S.BomExplosionRunOut, status_code=201)
def create_explosion(body: S.BomExplosionRunCreate, scope=Depends(get_scoped_session)):
    db, principal = scope
    run = bom_service.create_run(
        db, body.model_dump(), tenant_id=principal.tenant_id,
    )
    return bom_service.to_out(db, run, tenant_id=principal.tenant_id)


@_bom.get("", response_model=list[S.BomExplosionRunOut])
def list_explosions(scope=Depends(get_scoped_session)):
    db, principal = scope
    runs = bom_service.list_runs(db, tenant_id=principal.tenant_id)
    return [bom_service.to_out(db, r, tenant_id=principal.tenant_id) for r in runs]


@_bom.get("/{run_id}", response_model=S.BomExplosionRunOut)
def get_explosion(run_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    run = _wrap_bom(bom_service.get_run)(db, run_id, tenant_id=principal.tenant_id)
    return bom_service.to_out(db, run, tenant_id=principal.tenant_id)


@_bom.post("/{run_id}/execute", response_model=S.BomExplosionRunOut)
def execute_explosion(run_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    run = _wrap_bom(bom_service.execute_run)(db, run_id, tenant_id=principal.tenant_id)
    return bom_service.to_out(db, run, tenant_id=principal.tenant_id)


router.include_router(_bom)


# ---------------------------------------------------------------------------
# Phase MMI-F — Valuation layer endpoints.
# ---------------------------------------------------------------------------

_val = APIRouter(prefix="/valuation", tags=["inventory.valuation"])


@_val.get("/layers", response_model=list[S.ValuationLayerOut])
def list_valuation_layers(
    scope=Depends(get_scoped_session),
    variant_id: UUID | None = Query(default=None),
    location_id: UUID | None = Query(default=None),
    open_only: bool = Query(default=True),
):
    """List FIFO valuation layers. ``open_only=true`` (default)
    returns only layers with remaining capacity; pass false to
    include exhausted (audit) layers."""
    db, principal = scope
    if open_only:
        return val_service.list_open_layers(
            db, tenant_id=principal.tenant_id,
            variant_id=variant_id, location_id=location_id,
        )
    stmt = select(M.ValuationLayer).where(M.ValuationLayer.tenant_id == principal.tenant_id)
    if variant_id is not None:
        stmt = stmt.where(M.ValuationLayer.product_variant_id == variant_id)
    if location_id is not None:
        stmt = stmt.where(M.ValuationLayer.location_id == location_id)
    return list(db.execute(stmt.order_by(M.ValuationLayer.created_at).limit(500)).scalars().all())


@_val.get("/cogs/{txn_id}", response_model=S.CogsForTxn)
def cogs_for_txn(txn_id: UUID, scope=Depends(get_scoped_session)):
    """COGS breakdown for one consuming inventory_txn: total qty,
    total COGS, and the per-layer legs."""
    db, principal = scope
    legs = val_service.list_consumptions_for_txn(
        db, tenant_id=principal.tenant_id, txn_id=txn_id,
    )
    total_qty = sum((c.qty for c in legs), Decimal(0)) if legs else Decimal(0)
    total_cogs = sum((c.cogs_amount for c in legs), Decimal(0)) if legs else Decimal(0)
    currency = "INR"
    if legs:
        first_layer = db.get(M.ValuationLayer, legs[0].valuation_layer_id)
        if first_layer is not None:
            currency = first_layer.currency_code
    return {
        "consuming_txn_id": txn_id,
        "total_qty": total_qty,
        "total_cogs": total_cogs,
        "currency_code": currency,
        "legs": legs,
    }


router.include_router(_val)


# ---------------------------------------------------------------------------
# Phase MMI-G — Replenishment suggestion engine endpoints.
# ---------------------------------------------------------------------------

_rep = APIRouter(prefix="/replenishment", tags=["inventory.replenishment"])


def _wrap_rep(fn):
    from functools import wraps

    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except rep_service.WorkflowError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    return inner


@_rep.post("/refresh", response_model=S.ReplenishmentRefreshOut)
def refresh_replenishment(scope=Depends(get_scoped_session)):
    """Walk active reorder policies, upsert NEW suggestions where
    available drops below ``min + safety``, and drop NEW rows whose
    shortage has resolved. ACKNOWLEDGED / CONVERTED / SUPPRESSED
    rows are sticky and unaffected."""
    db, principal = scope
    return rep_service.refresh(db, tenant_id=principal.tenant_id)


@_rep.get("/suggestions", response_model=list[S.ReplenishmentSuggestionOut])
def list_replenishment_suggestions(
    scope=Depends(get_scoped_session),
    status: str | None = Query(default=None),
    urgency: str | None = Query(default=None),
):
    db, principal = scope
    return rep_service.list_suggestions(
        db, tenant_id=principal.tenant_id, status=status, urgency=urgency,
    )


@_rep.get("/suggestions/{suggestion_id}", response_model=S.ReplenishmentSuggestionOut)
def get_replenishment_suggestion(suggestion_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return _wrap_rep(rep_service.get)(db, suggestion_id, tenant_id=principal.tenant_id)


@_rep.post("/suggestions/{suggestion_id}/acknowledge", response_model=S.ReplenishmentSuggestionOut)
def acknowledge_suggestion(suggestion_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return _wrap_rep(rep_service.acknowledge)(
        db, suggestion_id,
        tenant_id=principal.tenant_id, user_id=principal.user_id,
    )


@_rep.post("/suggestions/{suggestion_id}/convert", response_model=S.ReplenishmentSuggestionOut)
def convert_suggestion(
    suggestion_id: UUID,
    body: S.ReplenishmentConvertBody,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return _wrap_rep(rep_service.convert)(
        db, suggestion_id,
        tenant_id=principal.tenant_id,
        converted_to_doc_type=body.converted_to_doc_type,
        converted_to_doc_id=body.converted_to_doc_id,
        notes=body.notes,
    )


@_rep.post("/suggestions/{suggestion_id}/suppress", response_model=S.ReplenishmentSuggestionOut)
def suppress_suggestion(suggestion_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return _wrap_rep(rep_service.suppress)(
        db, suggestion_id, tenant_id=principal.tenant_id,
    )


router.include_router(_rep)


# ---------------------------------------------------------------------------
# Phase MMI-H — QR scan + voice endpoints.
# ---------------------------------------------------------------------------


def _wrap_scan(fn):
    from functools import wraps

    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except scan_service.ScanError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except qr_service.QrLabelError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except ValueError as e:
            # post_movement throws ValueError for insufficient stock etc.
            raise HTTPException(status_code=409, detail=str(e)) from e

    return inner


# --- QR labels ---------------------------------------------------------------

_qr = APIRouter(prefix="/qr-labels", tags=["inventory.qr_labels"])


@_qr.get("", response_model=list[S.QrLabelOut])
def list_qr_labels(
    scope=Depends(get_scoped_session),
    kind: str | None = Query(default=None),
):
    db, principal = scope
    return qr_service.list_labels(db, tenant_id=principal.tenant_id, kind=kind)


@_qr.post("/generate", response_model=list[S.QrLabelOut], status_code=201)
def generate_qr_labels(
    body: S.QrLabelGenerate,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return _wrap_scan(qr_service.bulk_generate)(
        db, tenant_id=principal.tenant_id,
        kind=body.kind, entity_ids=body.entity_ids, label_prefix=body.label_prefix,
    )


router.include_router(_qr)


# --- Scan: resolve + 3 actions ----------------------------------------------

_scan = APIRouter(prefix="/scan", tags=["inventory.scan"])


@_scan.post("/resolve", response_model=S.ScanResolveOut)
def scan_resolve(
    body: dict, scope=Depends(get_scoped_session),
):
    """POST body: ``{"code": "ABC23456"}``. Returns the resolved
    entity + context."""
    db, principal = scope
    code = (body or {}).get("code")
    if not code:
        raise HTTPException(status_code=422, detail="code is required")
    return _wrap_scan(qr_service.resolve)(
        db, tenant_id=principal.tenant_id, code=str(code).strip().upper(),
    )


@_scan.post("/receive")
def scan_receive_endpoint(
    body: S.ScanReceiveBody,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return _wrap_scan(scan_service.scan_receive)(
        db, body.model_dump(), tenant_id=principal.tenant_id,
    )


@_scan.post("/issue")
def scan_issue_endpoint(
    body: S.ScanIssueBody,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return _wrap_scan(scan_service.scan_issue)(
        db, body.model_dump(), tenant_id=principal.tenant_id,
    )


@_scan.post("/count")
def scan_count_endpoint(
    body: S.ScanCountBody,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return _wrap_scan(scan_service.scan_count)(
        db, body.model_dump(), tenant_id=principal.tenant_id,
    )


@_scan.post("/batch", response_model=S.ScanBatchOut)
def scan_batch_endpoint(
    body: list[S.ScanBatchItem],
    scope=Depends(get_scoped_session),
):
    """Drain a batch of scan actions from a mobile offline queue.

    Per item the server checks ``inventory.scan_idempotency`` for a
    prior response under the same ``(tenant, idempotency_key)``.
    Replays return the cached body; first-time keys execute the
    underlying action and persist the response for 24h. Action
    errors are cached too, so a retry of a known-bad request
    doesn't accidentally re-execute.

    The endpoint always returns 200 with per-item ``status_code``
    + ``response`` shapes — the mobile client uses those to
    decide whether to drop a row from its queue or retain it
    for operator review.
    """
    db, principal = scope
    items = [it.model_dump() for it in body]
    return scan_service.batch_dispatch(
        db, items, tenant_id=principal.tenant_id,
    )


router.include_router(_scan)


# --- Voice: parse + execute --------------------------------------------------

_voice = APIRouter(prefix="/voice", tags=["inventory.voice"])

# Phase MMI-VOICE4 — the mobile voice screen calls Gemini *directly*
# (gemini-3.1-flash-lite) to turn a spoken command + a grounding list
# of the tenant's items into an exact inventory action. The model id is
# overridable via ``V2DTEX_VOICE_GEMINI_MODEL``.
_VOICE_GEMINI_MODEL_DEFAULT = "gemini-3.1-flash-lite"


@_voice.get("/genai-config")
def voice_genai_config(scope=Depends(get_scoped_session)):
    """Vend the Gemini API key + model to an authenticated operator
    session so the handset can call Gemini directly. The key comes from
    the server's ``V2DTEX_GEMINI_API_KEY`` env (.env) — it never lives
    in the app bundle. ``configured=false`` (key omitted) when the
    server has no key set, so the app degrades to the rule-based parser.

    NOTE: this deliberately exposes the key to paired handsets (per
    product decision). Scope it to a low-privilege Gemini key.
    """
    from app.config import Settings

    # Fresh Settings() (not the cached get_settings) so the key is read
    # from ``.env`` even when it isn't exported to the process env; a
    # real env var still wins (pydantic precedence).
    s = Settings()
    key = (s.gemini_api_key or "").strip()
    model = (s.voice_gemini_model or "").strip() or _VOICE_GEMINI_MODEL_DEFAULT
    return {
        "configured": bool(key),
        "api_key": key or None,
        "model": model,
    }


@_voice.get("/items")
def voice_items(scope=Depends(get_scoped_session)):
    """Lean grounding list for the voice parser: every active item
    variant as ``{variant_id, code, name, uom_code}``. Gemini matches
    the spoken item against ``name``/``code`` and returns the exact
    ``code`` for the execute call."""
    db, principal = scope
    rows = db.execute(
        select(
            M_master.ProductVariant.id,
            M_master.ProductVariant.code,
            M_master.ProductVariant.name,
            CoreUom.code,
        )
        .join(CoreUom, CoreUom.id == M_master.ProductVariant.base_uom_id)
        .where(
            M_master.ProductVariant.tenant_id == principal.tenant_id,
            M_master.ProductVariant.is_active.is_(True),
        )
        .order_by(M_master.ProductVariant.name)
        .limit(2000)
    ).all()
    return [
        {"variant_id": str(r[0]), "code": r[1], "name": r[2], "uom_code": r[3]}
        for r in rows
    ]


@_voice.get("/grounding")
def voice_grounding(scope=Depends(get_scoped_session)):
    """Full grounding bundle for the multi-order Gemini parser:
    ``{items: [...], stores: [...]}``. ``stores`` are the storage
    locations the operator issues / receives against (the execute
    endpoints key on ``location_code``); Gemini matches a spoken store
    name to the exact ``code``."""
    db, principal = scope
    items = db.execute(
        select(
            M_master.ProductVariant.id,
            M_master.ProductVariant.code,
            M_master.ProductVariant.name,
            CoreUom.code,
        )
        .join(CoreUom, CoreUom.id == M_master.ProductVariant.base_uom_id)
        .where(
            M_master.ProductVariant.tenant_id == principal.tenant_id,
            M_master.ProductVariant.is_active.is_(True),
        )
        .order_by(M_master.ProductVariant.name)
        .limit(2000)
    ).all()
    stores = db.execute(
        select(M.Location.id, M.Location.code, M.Location.name, M.Location.kind)
        .where(
            M.Location.tenant_id == principal.tenant_id,
            M.Location.is_active.is_(True),
        )
        .order_by(M.Location.name)
        .limit(1000)
    ).all()
    cost_centres = db.execute(
        select(FinanceCostCentre.code, FinanceCostCentre.name)
        .where(
            FinanceCostCentre.tenant_id == principal.tenant_id,
            FinanceCostCentre.is_active.is_(True),
        )
        .order_by(FinanceCostCentre.name)
        .limit(500)
    ).all()
    return {
        "items": [
            {"variant_id": str(r[0]), "code": r[1], "name": r[2], "uom_code": r[3]}
            for r in items
        ],
        "stores": [
            {"location_id": str(r[0]), "code": r[1], "name": r[2], "kind": r[3]}
            for r in stores
        ],
        "cost_centres": [
            {"code": r[0], "name": r[1]} for r in cost_centres
        ],
    }


@_voice.post("/parse", response_model=S.VoiceProposedAction)
def voice_parse(body: S.VoiceParseBody):
    """Pure rule-based parser — no DB hit. Returns the proposed
    action + parameters for the operator to confirm + submit
    via the matching ``/scan/*`` endpoint. Accepts ``locale`` +
    ``defaults`` so single-lot / single-location kitchens can
    omit those fields out loud (Phase MMI-VOICE2)."""
    return voice_service.parse(
        body.transcript,
        locale=body.locale,
        defaults=body.defaults or None,
    )


@_voice.post("/execute")
def voice_execute(
    body: S.VoiceExecuteBody,
    scope=Depends(get_scoped_session),
):
    """Convenience pass-through — same body shape the parser
    returned + a confirmed ``action``. Dispatches to the matching
    scan_service function so the operator can fire-and-forget."""
    db, principal = scope
    if body.action == "receive":
        return _wrap_scan(scan_service.scan_receive)(
            db, body.parameters, tenant_id=principal.tenant_id,
        )
    if body.action == "issue":
        return _wrap_scan(scan_service.scan_issue)(
            db, body.parameters, tenant_id=principal.tenant_id,
        )
    if body.action == "issue_to_kitchen":
        return _wrap_scan(scan_service.scan_issue_to_kitchen)(
            db, body.parameters, tenant_id=principal.tenant_id,
        )
    if body.action == "count":
        return _wrap_scan(scan_service.scan_count)(
            db, body.parameters, tenant_id=principal.tenant_id,
        )
    raise HTTPException(status_code=422, detail=f"unknown action {body.action}")


router.include_router(_voice)


# LS5 — filter lots by loom-state grade (A | B | C | REJECT). The grade
# tag lives in ``Lot.attributes['loom_state_grade']``; this endpoint
# does the JSON-key extract so cut-order pickers can query
# ``?grade=A`` to see only first-quality fabric.
@router.get(
    "/lots-by-grade",
    response_model=list[S.LotOut],
    tags=["inventory.lots"],
)
def list_lots_by_grade(
    grade: str | None = Query(default=None, pattern=r"^(A|B|C|REJECT)$"),
    only_unrejected: bool = Query(default=False),
    scope=Depends(get_scoped_session),
):
    """Filter ``inventory.lot`` rows by their loom-state grade.

    - ``grade=A`` returns only A-grade lots.
    - ``only_unrejected=true`` (without ``grade``) excludes REJECT lots
      and untagged lots that have a ``loom_state_grade`` of REJECT;
      lots with no grade tag at all are returned (they pre-date QA).
    """
    db, principal = scope
    q = select(M.Lot).where(M.Lot.tenant_id == principal.tenant_id)
    if grade:
        # JSON ->> operator returns text; compare against the requested grade.
        q = q.where(
            cast(M.Lot.attributes["loom_state_grade"], String) == f'"{grade}"'
        )
    elif only_unrejected:
        # Keep untagged lots (NULL) in the result; only drop lots
        # whose grade is explicitly REJECT.
        grade_col = cast(M.Lot.attributes["loom_state_grade"], String)
        q = q.where(or_(grade_col.is_(None), grade_col != '"REJECT"'))
    return list(db.execute(q.limit(2000)).scalars().all())


@router.post("/movements", response_model=S.MovementOut, status_code=201, tags=["inventory.movements"])
def post_movement(body: S.MovementIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        result = service.post_movement(
            db, tenant_id=principal.tenant_id, payload=body.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return result


@router.get("/balances", tags=["inventory.balances"])
def list_balances(scope=Depends(get_scoped_session)):
    """Balance rows enriched with MMI-E ``available_qty`` =
    ``qty_primary`` minus the outstanding reservation hold for the
    same (variant, lot, location) key. Lot-specific reservations
    apply to their lot's balance row; lot-NULL reservations apply
    to the lot-NULL row at the same (variant, location).
    """
    db, principal = scope
    rows = service.list_all(db, M.InventoryBalance, tenant_id=principal.tenant_id, limit=2000)
    holds = res_service.available_qty_map(db, tenant_id=principal.tenant_id)
    out = []
    for r in rows:
        on_hand = r.qty_primary
        hold = holds.get((r.product_variant_id, r.lot_id, r.location_id), 0)
        available = on_hand - hold
        out.append({
            "id": str(r.id),
            "product_variant_id": str(r.product_variant_id),
            "lot_id": str(r.lot_id) if r.lot_id else None,
            "location_id": str(r.location_id),
            "qty_primary": str(on_hand),
            "qty_weight_kg": str(r.qty_weight_kg),
            "qty_length_m": str(r.qty_length_m),
            "qty_pieces": str(r.qty_pieces),
            "reserved_qty": str(hold),
            "available_qty": str(available),
        })
    return out


@router.get("/balances/by-item", tags=["inventory.balances"])
def list_balances_by_item(scope=Depends(get_scoped_session)):
    """Balances consolidated to ONE row per (item, location): the
    cumulative on-hand summed across lots, with a ``lots`` breakdown
    ordered FIFO (oldest first — the order an issue consumes them).
    Enriched with item / location / warehouse / uom codes so a thin
    client (mobile) needs no extra master lookups.

    Shape: ``[{product_variant_id, variant_code, variant_name, uom_code,
    location_id, location_code, location_name, warehouse_code,
    qty_primary, reserved_qty, available_qty, lots: [{lot_id, lot_code,
    qty_primary, reserved_qty, available_qty}, …]}]``.
    """
    from app.modules.base.models import Warehouse

    db, principal = scope
    tid = principal.tenant_id
    rows = service.list_all(db, M.InventoryBalance, tenant_id=tid, limit=5000)
    holds = res_service.available_qty_map(db, tenant_id=tid)

    variants = {
        v.id: v for v in db.execute(
            select(M_master.ProductVariant).where(M_master.ProductVariant.tenant_id == tid)
        ).scalars()
    }
    uoms_by_id = {
        u.id: u for u in db.execute(
            select(CoreUom).where(CoreUom.tenant_id == tid)
        ).scalars()
    }
    uom_codes = {uid: u.code for uid, u in uoms_by_id.items()}
    # Global UoM conversions keyed by source unit (from_uom -> [(to_uom,
    # factor)]). Used to find the "loose" simple unit when an item's BASE
    # unit is itself a composite (1 BAG26 = 26 KG → break fractional bags
    # into KG for display).
    from app.modules.base.models import UomConversion as _UomConversion

    convs_from: dict = {}
    for cv in db.execute(
        select(_UomConversion).where(
            _UomConversion.tenant_id == tid,
            _UomConversion.product_variant_id.is_(None),
        )
    ).scalars():
        convs_from.setdefault(cv.from_uom_id, []).append((cv.to_uom_id, cv.factor))
    locations = {
        l.id: l for l in db.execute(
            select(M.Location).where(M.Location.tenant_id == tid)
        ).scalars()
    }
    warehouses = {
        w.id: w for w in db.execute(
            select(Warehouse).where(Warehouse.tenant_id == tid)
        ).scalars()
    }
    lots = {
        lt.id: lt for lt in db.execute(
            select(M.Lot).where(M.Lot.tenant_id == tid)
        ).scalars()
    }

    groups: dict[tuple, dict] = {}
    for r in rows:
        key = (r.product_variant_id, r.location_id)
        hold = Decimal(str(holds.get((r.product_variant_id, r.lot_id, r.location_id), 0)))
        on_hand = r.qty_primary or Decimal("0")
        g = groups.get(key)
        if g is None:
            v = variants.get(r.product_variant_id)
            loc = locations.get(r.location_id)
            wh = warehouses.get(loc.warehouse_id) if loc else None
            g = groups[key] = {
                "product_variant_id": str(r.product_variant_id),
                "variant_code": v.code if v else None,
                "variant_name": v.name if v else None,
                "uom_code": uom_codes.get(v.base_uom_id) if v else None,
                "location_id": str(r.location_id),
                "location_code": loc.code if loc else None,
                "location_name": loc.name if loc else None,
                "warehouse_code": wh.code if wh else None,
                "qty_primary": Decimal("0"),
                "reserved_qty": Decimal("0"),
                "available_qty": Decimal("0"),
                "_lots": {},
                "_pack_uom_id": v.pack_uom_id if v else None,
                "_base_uom_id": v.base_uom_id if v else None,
                "_base_is_base": (
                    uoms_by_id[v.base_uom_id].is_base
                    if (v and v.base_uom_id in uoms_by_id) else True
                ),
            }
        g["qty_primary"] += on_hand
        g["reserved_qty"] += hold
        g["available_qty"] += (on_hand - hold)
        g["_lots"][r.lot_id] = {
            "lot_id": str(r.lot_id) if r.lot_id else None,
            "lot_code": lots[r.lot_id].code if (r.lot_id and r.lot_id in lots) else None,
            "qty_primary": on_hand,
            "reserved_qty": hold,
            "available_qty": on_hand - hold,
        }

    out = []
    for (variant_id, location_id), g in groups.items():
        # FIFO lot order (oldest first) straight from the valuation engine,
        # so the displayed breakup matches the order an issue would drain.
        order = [
            lot_id for lot_id, _ in service.fifo_lot_plan(
                db, tenant_id=tid, variant_id=variant_id, location_id=location_id,
            )
        ]
        lots_map = g.pop("_lots")
        ordered_lots = [lots_map.pop(lot_id) for lot_id in order if lot_id in lots_map]
        ordered_lots.extend(lots_map.values())  # balance w/o open layer — append last

        # Composite decomposition → "N composite + M loose simple" (e.g.
        # 9 BAG26 + 21 KG), never a fractional pack. Two shapes:
        #   A) item has an explicit pack UoM; the BASE is the simple unit
        #      (stock in KG, pack BAG). whole = floor(qty / factor).
        #   B) the BASE unit is itself a composite (stock in BAG26) with a
        #      conversion to a simpler unit (1 BAG26 = 26 KG). whole =
        #      floor(qty); the fraction becomes loose simple units.
        pack_uom_id = g.pop("_pack_uom_id")
        base_uom_id = g.pop("_base_uom_id")
        base_is_base = g.pop("_base_is_base")
        total = g["qty_primary"]
        g["pack_uom_code"] = None
        g["pack_factor"] = None
        g["pack_count"] = None
        g["loose_qty"] = None
        g["loose_uom_code"] = None
        g["simple_qty"] = None  # whole on-hand expressed in the simple unit

        comp_uom_id = loose_uom_id = None
        factor = None
        if pack_uom_id is not None and base_uom_id is not None:
            try:  # Case A — base per pack
                factor = service_base.convert_uom(
                    db, tenant_id=tid, qty=Decimal("1"),
                    from_uom_id=pack_uom_id, to_uom_id=base_uom_id,
                    product_variant_id=variant_id,
                )
            except service_base.NotFoundError:
                factor = None
            comp_uom_id, loose_uom_id = pack_uom_id, base_uom_id
        elif base_uom_id is not None and not base_is_base:
            # Case B — pick the base composite's simpler unit (prefer a
            # standard/base target, e.g. KG over LB).
            for to_uom, f in convs_from.get(base_uom_id, []):
                factor, comp_uom_id, loose_uom_id = f, base_uom_id, to_uom
                if uoms_by_id.get(to_uom) and uoms_by_id[to_uom].is_base:
                    break

        if factor and factor > 0 and comp_uom_id is not None and loose_uom_id is not None:
            if comp_uom_id == base_uom_id and loose_uom_id != base_uom_id:
                whole = int(total // 1)                      # qty is in composite units
                loose = (total - whole) * factor
            else:
                whole = int(total // factor)                 # qty is in simple units
                loose = total - (whole * factor)
            loose = loose.quantize(Decimal("0.001"))
            simple_total = (whole * factor + loose).quantize(Decimal("0.001"))
            g["pack_uom_code"] = uom_codes.get(comp_uom_id)
            g["pack_factor"] = str(factor)
            g["pack_count"] = whole
            g["loose_qty"] = str(loose)
            g["loose_uom_code"] = uom_codes.get(loose_uom_id)
            g["simple_qty"] = str(simple_total)

        for k in ("qty_primary", "reserved_qty", "available_qty"):
            g[k] = str(g[k])
        for lt in ordered_lots:
            for k in ("qty_primary", "reserved_qty", "available_qty"):
                lt[k] = str(lt[k])
        g["lots"] = ordered_lots
        out.append(g)

    out.sort(key=lambda g: (g["variant_code"] or "", g["location_code"] or ""))
    return out


_REPORT_TZ = "Asia/Kolkata"


def _report_date(date: str | None) -> _date:
    if date:
        try:
            return _date.fromisoformat(date)
        except ValueError as e:
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD") from e
    return datetime.now(ZoneInfo(_REPORT_TZ)).date()


@router.get("/reports/daily-stock", tags=["inventory.reports"])
def daily_stock_report(
    date: str | None = Query(default=None, description="YYYY-MM-DD; defaults to today (IST)"),
    scope=Depends(get_scoped_session),
):
    """Daily stock movement + opening/closing balance report (JSON)."""
    from app.modules.inventory import stock_report_service as srs

    db, principal = scope
    return srs.daily_stock(db, tenant_id=principal.tenant_id, on_date=_report_date(date), tz=_REPORT_TZ)


@router.get("/reports/daily-stock.xlsx", tags=["inventory.reports"])
def daily_stock_report_xlsx(
    date: str | None = Query(default=None),
    scope=Depends(get_scoped_session),
):
    """Same report as a downloadable .xlsx (sheets: Daily Stock Movement,
    Daily Stock Balance)."""
    from app.modules.inventory import stock_report_service as srs

    db, principal = scope
    on_date = _report_date(date)
    data = srs.daily_stock_xlsx(db, tenant_id=principal.tenant_id, on_date=on_date, tz=_REPORT_TZ)
    fname = f"stock-report-{on_date.isoformat()}.xlsx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/traceability/{lot_id}", response_model=S.TraceabilityGraph, tags=["inventory.traceability"])
def trace(lot_id: UUID, direction: str = "BACKWARD", max_depth: int = 10, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.traceability_graph(
            db,
            tenant_id=principal.tenant_id,
            root_lot_id=lot_id,
            direction=direction,
            max_depth=max_depth,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# ---------------------------------------------------------------------------
# V2D-CHM — volumetric↔weight (SG) conversion engine.
# ---------------------------------------------------------------------------
from pydantic import BaseModel as _ChemBaseModel, ConfigDict as _ChemConfigDict  # noqa: E402

from app.modules.inventory import chem_conversion as chem_conv  # noqa: E402


class ChemConvertIn(_ChemBaseModel):
    model_config = _ChemConfigDict(extra="forbid")
    volume: Decimal
    unit: str = "GAL"
    specific_gravity: Decimal | None = None
    product_variant_id: UUID | None = None
    lot_id: UUID | None = None
    temperature_c: Decimal | None = None
    expansion_coeff_per_c: Decimal | None = None
    reference_temperature_c: Decimal | None = None
    expected_kg: Decimal | None = None
    context: str | None = None


class ChemConvertOut(_ChemBaseModel):
    model_config = _ChemConfigDict(from_attributes=True)
    id: UUID
    entered_qty: Decimal
    entered_unit: str
    specific_gravity: Decimal
    converted_kg: Decimal
    has_variance: bool
    variance_pct: Decimal | None


@router.post("/chem-convert", response_model=ChemConvertOut, status_code=201, tags=["inventory.chem"])
def chem_convert(body: ChemConvertIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return chem_conv.convert_and_log(
            db, tenant_id=principal.tenant_id,
            volume=body.volume, unit=body.unit,
            specific_gravity=body.specific_gravity,
            product_variant_id=body.product_variant_id,
            lot_id=body.lot_id, temperature_c=body.temperature_c,
            expansion_coeff_per_c=body.expansion_coeff_per_c,
            reference_temperature_c=body.reference_temperature_c,
            expected_kg=body.expected_kg, context=body.context,
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/chem-conversion-logs", response_model=list[ChemConvertOut], tags=["inventory.chem"])
def chem_conversion_logs(scope=Depends(get_scoped_session)):
    db, principal = scope
    return list(db.execute(
        select(M.ChemConversionLog)
        .where(M.ChemConversionLog.tenant_id == principal.tenant_id)
        .order_by(M.ChemConversionLog.created_at.desc())
        .limit(200)
    ).scalars().all())