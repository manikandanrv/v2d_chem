"""V2D-PPQ · Cutting room — HTTP surface (CR3).

The cutting suite exposes:

- ``GET/POST /cutting/markers``     — marker master.
- ``GET/POST /cutting/marker-sizes``— per-marker size rows.
- ``POST    /cutting/orders``       — plan a new cut order.
- ``GET     /cutting/orders``       — list.
- ``GET     /cutting/orders/{id}``  — detail.
- ``POST    /cutting/orders/{id}/lay``   — record actual layers + post fabric CONSUME.
- ``POST    /cutting/orders/{id}/cut``   — generate bundles + compute utilisation.
- ``POST    /cutting/orders/{id}/close`` — flip BUNDLED → CLOSED.
- ``GET     /cutting/orders/{id}/bundles`` — list bundles for an order.
- ``GET/POST /cutting/bundles``     — generic CRUD (post-bundle status moves go here).
- ``GET/POST /cutting/recut-requests`` — operator-flagged shortfalls.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse

from app.deps import get_scoped_session
from app.modules.base import service as base_service
from app.modules.base.router import _crud_router
from app.modules.cutting import models as M
from app.modules.cutting import schemas as S
from app.modules.cutting import service


router = APIRouter(prefix="/api/v1/cutting")

# Generic CRUD surfaces.
router.include_router(
    _crud_router("/markers", "cutting.markers", M.Marker, S.MarkerIn, S.MarkerOut)
)
router.include_router(
    _crud_router(
        "/marker-sizes",
        "cutting.marker_sizes",
        M.MarkerSize,
        S.MarkerSizeIn,
        S.MarkerSizeOut,
    )
)
router.include_router(
    _crud_router(
        "/recut-requests",
        "cutting.recut_requests",
        M.RecutRequest,
        S.RecutRequestIn,
        S.RecutRequestOut,
    )
)
router.include_router(
    _crud_router(
        "/bundles", "cutting.bundles", M.Bundle, S.BundleOut, S.BundleOut
    )
)


# ----- Cut orders --------------------------------------------------------


@router.post(
    "/orders",
    response_model=S.CutOrderOut,
    status_code=201,
    tags=["cutting.cut_orders"],
)
def plan_cut_order(body: S.CutOrderPlanIn, scope=Depends(get_scoped_session)):
    """CR3 — plan a new cut order. Resolves the marker, computes
    issued_length_m if not supplied, and stamps PLANNED status."""
    db, principal = scope
    try:
        co = service.plan_cut_order(
            db, tenant_id=principal.tenant_id, payload=body.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return co


@router.get(
    "/orders",
    response_model=list[S.CutOrderOut],
    tags=["cutting.cut_orders"],
)
def list_cut_orders(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.CutOrder, tenant_id=principal.tenant_id)


@router.get(
    "/orders/{obj_id}",
    response_model=S.CutOrderOut,
    tags=["cutting.cut_orders"],
)
def get_cut_order(obj_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.get(db, M.CutOrder, obj_id, tenant_id=principal.tenant_id)


@router.post(
    "/orders/{cut_order_id}/lay",
    response_model=S.CutOrderLayOut,
    tags=["cutting.cut_orders"],
)
def lay_cut_order(
    cut_order_id: UUID,
    body: S.CutOrderLayIn,
    scope=Depends(get_scoped_session),
):
    """CR3 — record the lay. Posts a CONSUME inventory txn and
    flips PLANNED → LAID."""
    db, principal = scope
    try:
        return service.mark_laid(
            db,
            tenant_id=principal.tenant_id,
            cut_order_id=cut_order_id,
            actual_layers=body.actual_layers,
            actual_length_m=body.actual_length_m,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post(
    "/orders/{cut_order_id}/cut",
    response_model=S.CutOrderCutOut,
    tags=["cutting.cut_orders"],
)
def cut_cut_order(cut_order_id: UUID, scope=Depends(get_scoped_session)):
    """CR3 — generate bundles + compute utilisation. LAID → BUNDLED."""
    db, principal = scope
    try:
        return service.mark_cut(
            db, tenant_id=principal.tenant_id, cut_order_id=cut_order_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post(
    "/orders/{cut_order_id}/close",
    response_model=S.CutOrderCloseOut,
    tags=["cutting.cut_orders"],
)
def close_cut_order(cut_order_id: UUID, scope=Depends(get_scoped_session)):
    """CR3 — flip BUNDLED → CLOSED."""
    db, principal = scope
    try:
        return service.close_cut_order(
            db, tenant_id=principal.tenant_id, cut_order_id=cut_order_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get(
    "/orders/{cut_order_id}/bundles",
    response_model=list[S.BundleOut],
    tags=["cutting.cut_orders"],
)
def list_cut_order_bundles(
    cut_order_id: UUID, scope=Depends(get_scoped_session)
):
    db, principal = scope
    return service.list_bundles_for_cut_order(
        db, tenant_id=principal.tenant_id, cut_order_id=cut_order_id
    )


# ----- Bundle tickets (CR4) ---------------------------------------------


@router.get(
    "/bundles/{bundle_id}/ticket",
    response_class=HTMLResponse,
    tags=["cutting.bundles"],
)
def get_bundle_ticket(bundle_id: UUID, scope=Depends(get_scoped_session)):
    """CR4 — printable bundle ticket (HTML + inline SVG QR).

    Open in a browser tab, hit Cmd/Ctrl+P, send to a 4×6" label
    printer. The QR encodes ``v2dtex://bundle/<id>`` so the mobile
    scanner can route directly to the bundle context."""
    db, principal = scope
    try:
        html = service.render_bundle_ticket(
            db, tenant_id=principal.tenant_id, bundle_id=bundle_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return HTMLResponse(content=html)


@router.get(
    "/orders/{cut_order_id}/tickets",
    response_class=HTMLResponse,
    tags=["cutting.cut_orders"],
)
def get_cut_order_tickets(
    cut_order_id: UUID, scope=Depends(get_scoped_session)
):
    """CR4 — bulk tickets: every bundle for a cut order, one per
    page (CSS page-break-after). Print once, peel + tie all the
    labels onto the bundles in a single pass."""
    db, principal = scope
    try:
        html = service.render_cut_order_tickets(
            db, tenant_id=principal.tenant_id, cut_order_id=cut_order_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return HTMLResponse(content=html)
