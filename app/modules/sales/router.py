from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import get_scoped_session
from app.modules.base import service as base_service
from app.modules.base.router import _crud_router  # full GET/POST/PATCH/DELETE factory
from app.modules.sales import models as M
from app.modules.sales import schemas as S
from app.modules.sales import service


router = APIRouter(prefix="/api/v1/sales")
router.include_router(_crud_router("/inquiries", "sales.inquiries", M.Inquiry, S.InquiryIn, S.InquiryOut))
router.include_router(_crud_router("/quotes", "sales.quotes", M.Quote, S.QuoteIn, S.QuoteOut))
router.include_router(_crud_router("/orders", "sales.orders", M.SalesOrder, S.SalesOrderIn, S.SalesOrderOut))
router.include_router(_crud_router("/releases", "sales.releases", M.Release, S.ReleaseIn, S.ReleaseOut))
router.include_router(_crud_router("/shipments", "sales.shipments", M.Shipment, S.ShipmentIn, S.ShipmentOut))
router.include_router(_crud_router("/shipment-lines", "sales.shipment_lines", M.ShipmentLine, S.ShipmentLineIn, S.ShipmentLineOut))
router.include_router(_crud_router("/invoice-stubs", "sales.invoice_stubs", M.InvoiceStub, S.InvoiceStubIn, S.InvoiceStubOut))
router.include_router(_crud_router("/claims", "sales.claims", M.Claim, S.ClaimIn, S.ClaimOut))
router.include_router(
    _crud_router(
        "/customer-schedules",
        "sales.customer_schedules",
        M.CustomerSchedule,
        S.CustomerScheduleIn,
        S.CustomerScheduleOut,
    )
)
router.include_router(
    _crud_router(
        "/customer-schedule-buckets",
        "sales.customer_schedule_buckets",
        M.CustomerScheduleBucket,
        S.CustomerScheduleBucketIn,
        S.CustomerScheduleBucketOut,
    )
)
# Phase 5a.2 — pricing engine
router.include_router(
    _crud_router(
        "/price-lists",
        "sales.price_lists",
        M.PriceList,
        S.PriceListIn,
        S.PriceListOut,
    )
)
router.include_router(
    _crud_router(
        "/price-list-entries",
        "sales.price_list_entries",
        M.PriceListEntry,
        S.PriceListEntryIn,
        S.PriceListEntryOut,
    )
)


@router.post(
    "/resolve-price",
    response_model=S.ResolvePriceOut,
    tags=["sales.pricing"],
)
def resolve_price(body: S.ResolvePriceIn, scope=Depends(get_scoped_session)):
    """Pick the most-specific (price-list, entry) for a customer +
    variant + qty + date. Specificity rules: customer-specific list
    over default, variant-specific entry over list-wide, largest
    qty-tier ≤ requested qty wins. Returns ``source="no_match"``
    when nothing fits."""
    db, principal = scope
    return service.resolve_price(
        db,
        tenant_id=principal.tenant_id,
        customer_id=body.customer_id,
        product_variant_id=body.product_variant_id,
        qty=body.qty,
        as_of=body.as_of,
        currency=body.currency,
    )


@router.post("/order-lines", response_model=S.SalesOrderLineOut, status_code=201, tags=["sales.order_lines"])
def create_so_line(body: S.SalesOrderLineIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    payload = body.model_dump()
    try:
        payload = service.resolve_so_line_payload(db, tenant_id=principal.tenant_id, payload=payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    # Phase 5a.2 — auto-price hook. When the caller omits ``unit_price``
    # (or sends a zero), look up the most-specific (price-list, entry)
    # match and stamp the resolved value on the line. ``line_total``
    # is recomputed from qty × resolved price so the SO header total
    # stays consistent.
    from decimal import Decimal as _D

    raw_price = payload.get("unit_price")
    needs_pricing = (
        raw_price is None or _D(str(raw_price)) <= _D("0")
    )
    if needs_pricing:
        from app.modules.sales import models as _M

        so = db.get(_M.SalesOrder, payload.get("sales_order_id"))
        if so is not None and so.tenant_id == principal.tenant_id:
            resolved = service.resolve_price(
                db,
                tenant_id=principal.tenant_id,
                customer_id=so.customer_id,
                product_variant_id=payload["product_variant_id"],
                qty=_D(str(payload.get("qty_ordered") or "1")),
                currency=so.currency,
            )
            if resolved.get("effective_unit_price") is not None:
                payload["unit_price"] = resolved["effective_unit_price"]
                qty = _D(str(payload.get("qty_ordered") or "0"))
                payload["line_total"] = (
                    qty * _D(str(resolved["effective_unit_price"]))
                ).quantize(_D("0.0001"))

    return base_service.create(db, M.SalesOrderLine, payload, tenant_id=principal.tenant_id)


@router.get("/order-lines", response_model=list[S.SalesOrderLineOut], tags=["sales.order_lines"])
def list_so_lines(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.SalesOrderLine, tenant_id=principal.tenant_id)


@router.get("/order-lines/{obj_id}", response_model=S.SalesOrderLineOut, tags=["sales.order_lines"])
def get_so_line(obj_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.get(db, M.SalesOrderLine, obj_id, tenant_id=principal.tenant_id)


@router.post("/shipments/{shipment_id}/ship", response_model=S.ShipmentShipResult, tags=["sales.shipments"])
def ship(
    shipment_id: UUID,
    allow_reject_lots: bool = Query(default=False),
    scope=Depends(get_scoped_session),
):
    """Ship a confirmed shipment.

    LS5: by default, lines whose lot carries
    ``loom_state_grade=REJECT`` block the shipment with a structured
    409 envelope so the operator can see exactly which lots were
    rejected. Pass ``?allow_reject_lots=true`` to override (e.g.
    when shipping rejected stock back to a vendor as a return)."""
    db, principal = scope
    try:
        return service.ship_shipment(
            db,
            tenant_id=principal.tenant_id,
            shipment_id=shipment_id,
            allow_reject_lots=allow_reject_lots,
        )
    except service.RejectedLotShipError as e:
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "shipment.rejected_lot",
                "message": str(e),
                "rejected_lots": e.rejected,
            },
        ) from e
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


# ---------------------------------------------------------------------------
# Phase 5a.3 — credit-limit enforcement
# ---------------------------------------------------------------------------


@router.get(
    "/customers/{customer_id}/credit-exposure",
    response_model=S.CreditExposureOut,
    tags=["sales.credit"],
)
def get_credit_exposure(customer_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.credit_exposure(
            db, tenant_id=principal.tenant_id, customer_id=customer_id
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/orders/{sales_order_id}/confirm",
    response_model=S.ConfirmSalesOrderOut,
    tags=["sales.orders"],
)
def confirm_order(
    sales_order_id: UUID,
    body: S.ConfirmSalesOrderIn,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        return service.confirm_sales_order(
            db,
            tenant_id=principal.tenant_id,
            sales_order_id=sales_order_id,
            override_credit=body.override_credit,
        )
    except service.CreditLimitExceeded as e:
        # Structured 409 envelope so the front-end can show the
        # gap + offer a supervisor override.
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "sales.credit_limit_exceeded",
                "message": str(e),
                "exposure": {
                    **{
                        k: (str(v) if v is not None else None)
                        for k, v in e.exposure.items()
                        if k != "customer_id"
                    },
                    "customer_id": str(e.exposure["customer_id"]),
                },
                "so_total": str(e.so_total),
            },
        ) from e
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e