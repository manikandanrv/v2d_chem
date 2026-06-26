from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

from app.deps import get_scoped_session
from app.modules.base.service import NotFoundError
from app.modules.base import service as base_service
from app.modules.purchase import grn_ocr_service
from app.modules.purchase import grn_workflow_service
from app.modules.purchase import invoice_receipt_service
from app.modules.purchase import models as M
from app.modules.purchase import po_ocr_service
from app.modules.purchase import schemas as S
from app.modules.purchase import service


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


router = APIRouter(prefix="/api/v1/purchasing")
router.include_router(_crud_router("/requisitions", "purchasing.requisitions", M.Requisition, S.RequisitionIn, S.RequisitionOut))
router.include_router(_crud_router("/requisition-lines", "purchasing.requisition_lines", M.RequisitionLine, S.RequisitionLineIn, S.RequisitionLineOut))
router.include_router(_crud_router("/rfqs", "purchasing.rfqs", M.Rfq, S.RfqIn, S.RfqOut))
router.include_router(_crud_router("/rfq-lines", "purchasing.rfq_lines", M.RfqLine, S.RfqLineIn, S.RfqLineOut))
router.include_router(_crud_router("/purchase-orders", "purchasing.purchase_orders", M.PurchaseOrder, S.PurchaseOrderIn, S.PurchaseOrderOut))
router.include_router(_crud_router("/po-lines", "purchasing.po_lines", M.PoLine, S.PoLineIn, S.PoLineOut))
# GRN list/get reuses the generic CRUD; the POST endpoint is custom so
# we can transition the linked gate-entry to GRN_CREATED in the same call.
_grn_crud = _crud_router("/grns", "purchasing.grns", M.Grn, S.GrnIn, S.GrnOut)
_grn_crud.routes = [r for r in _grn_crud.routes if not (
    getattr(r, "name", "") == "create" and "POST" in getattr(r, "methods", set())
)]


@router.post("/grns", response_model=S.GrnOut, status_code=201, tags=["purchasing.grns"])
def create_grn(body: S.GrnIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    grn = base_service.create(
        db, M.Grn, body.model_dump(), tenant_id=principal.tenant_id,
    )
    # Phase MMI-GRN — if the GRN cites a gate entry, advance the gate
    # log into GRN_CREATED so the receiving timeline stays current.
    try:
        grn_workflow_service.attach_grn_to_gate(
            db, tenant_id=principal.tenant_id,
            grn=grn, gate_entry_id=grn.gate_entry_id,
        )
        db.commit()
    except grn_workflow_service.GrnWorkflowError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return grn


router.include_router(_grn_crud)
router.include_router(_crud_router("/grn-lines", "purchasing.grn_lines", M.GrnLine, S.GrnLineIn, S.GrnLineOut))
router.include_router(_crud_router("/ap-invoice-stubs", "purchasing.ap_invoice_stubs", M.ApInvoiceStub, S.ApInvoiceStubIn, S.ApInvoiceStubOut))

# Phase MMI-GRN — Gate Entry CRUD.
router.include_router(_crud_router(
    "/gate-entries", "purchasing.gate_entries",
    M.GateEntry, S.GateEntryIn, S.GateEntryOut,
))


@router.post("/grns/{grn_id}/post", response_model=S.GrnPostResult, tags=["purchasing.grns"])
def post_grn(grn_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.post_grn(db, tenant_id=principal.tenant_id, grn_id=grn_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


# ---------------------------------------------------------------------------
# Phase MMI-GRN — Gate-entry transitions + per-line QA approve.
# ---------------------------------------------------------------------------


def _wrap_grn(fn):
    from functools import wraps

    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except grn_workflow_service.GrnWorkflowError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except ValueError as e:
            # post_movement raises ValueError on negative-stock /
            # bad payload; map to 409.
            raise HTTPException(status_code=409, detail=str(e)) from e

    return inner


@router.post(
    "/gate-entries/{gate_id}/acknowledge",
    response_model=S.GateEntryOut, tags=["purchasing.gate_entries"],
)
def acknowledge_gate(gate_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return _wrap_grn(grn_workflow_service.acknowledge_gate_entry)(
        db, gate_id, tenant_id=principal.tenant_id, user_id=principal.user_id,
    )


@router.post(
    "/gate-entries/{gate_id}/close",
    response_model=S.GateEntryOut, tags=["purchasing.gate_entries"],
)
def close_gate(gate_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return _wrap_grn(grn_workflow_service.close_gate_entry)(
        db, gate_id, tenant_id=principal.tenant_id,
    )


@router.post(
    "/gate-entries/{gate_id}/cancel",
    response_model=S.GateEntryOut, tags=["purchasing.gate_entries"],
)
def cancel_gate(gate_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return _wrap_grn(grn_workflow_service.cancel_gate_entry)(
        db, gate_id, tenant_id=principal.tenant_id,
    )


@router.post(
    "/grns/{grn_id}/lines/{line_id}/qa-approve",
    response_model=S.GrnLineQaApproveResult, tags=["purchasing.grns"],
)
def qa_approve_grn_line(
    grn_id: UUID,
    line_id: UUID,
    body: S.GrnLineQaApproveBody,
    scope=Depends(get_scoped_session),
):
    """Materialise one GRN line into a Lot + HandlingUnits + a
    RECEIPT inventory_txn (so FIFO valuation opens). Set
    ``reject_reason`` to mark the line REJECTED instead — no
    inventory is moved.

    When every line on the GRN is terminal (ACCEPTED or REJECTED),
    the GRN flips to POSTED, the PO (if linked) advances to
    RECEIVING, and the gate entry (if linked) closes.
    """
    db, principal = scope
    return _wrap_grn(grn_workflow_service.qa_approve_line)(
        db, tenant_id=principal.tenant_id,
        grn_id=grn_id, line_id=line_id,
        payload=body.model_dump(),
    )


# ---------------------------------------------------------------------------
# Phase MMI-I — PO vision-scan (Gemini-2.5-pro).
# ---------------------------------------------------------------------------


@router.post("/po/ocr-scan", tags=["purchasing.po_ocr"])
async def po_ocr_scan(
    file: UploadFile = File(...),
    scope=Depends(get_scoped_session),
):
    """Upload a PO file (image or PDF page). Returns a proposed
    PO body with codes resolved against the tenant's masters +
    a ``needs`` list flagging fields the operator must fill in
    the review screen before saving.

    The endpoint is **idempotent + non-destructive** — no rows
    are written. Call ``/po/from-ocr`` with the (possibly edited)
    proposed body to persist a DRAFT PurchaseOrder."""
    db, principal = scope
    if file.content_type not in (
        "image/png", "image/jpeg", "image/webp", "image/heic",
        "application/pdf",
    ):
        raise HTTPException(
            status_code=415, detail=f"unsupported media type {file.content_type}",
        )
    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=422, detail="empty upload")
    try:
        return po_ocr_service.extract_and_resolve(
            db, tenant_id=principal.tenant_id,
            image_bytes=contents,
            mime_type=file.content_type or "application/octet-stream",
        )
    except po_ocr_service.PoOcrError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@router.post("/po/from-ocr", response_model=S.PurchaseOrderOut, status_code=201,
             tags=["purchasing.po_ocr"])
def po_create_from_ocr(
    body: dict,
    scope=Depends(get_scoped_session),
):
    """Persist a proposed PO body (typically the OCR output edited
    by the operator) as a DRAFT ``PurchaseOrder`` + ``PoLine`` rows.
    Validates that supplier_id + every line's product_variant_id +
    uom_id are resolved before insertion."""
    db, principal = scope
    try:
        po = po_ocr_service.create_po_from_proposed(
            db, body, tenant_id=principal.tenant_id,
        )
    except po_ocr_service.PoOcrError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return po


# ---------------------------------------------------------------------------
# Phase MMI-GRN-OCR — Gate-entry → GRN derivation + document upload +
# Gemini Vision extraction.
# ---------------------------------------------------------------------------


_DOC_MIMES = (
    "image/png", "image/jpeg", "image/webp", "image/heic",
    "application/pdf",
)


def _wrap_grn_ocr(fn):
    """Map service-level errors to HTTP status codes for the GRN-OCR
    endpoints. 503 when Gemini isn't configured; 422 on validation /
    resolution failures; 404 when a referenced parent isn't found."""
    from functools import wraps

    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except grn_ocr_service.GrnOcrError as e:
            msg = str(e)
            if "Gemini" in msg or "unavailable" in msg:
                raise HTTPException(status_code=503, detail=msg) from e
            raise HTTPException(status_code=422, detail=msg) from e

    return inner


@router.post(
    "/gate-entries/{gate_id}/create-grn",
    response_model=S.GrnOut, status_code=201,
    tags=["purchasing.gate_entries"],
)
def derive_grn_from_gate(
    gate_id: UUID,
    body: S.CreateGrnFromGateBody,
    scope=Depends(get_scoped_session),
):
    """Derive a DRAFT GRN from this gate entry. Supplier, refs and
    invoice date come straight off the gate; the body supplies the
    receiving location and any overrides. Advances the gate to
    ``GRN_CREATED`` in the same transaction."""
    db, principal = scope
    try:
        return grn_workflow_service.create_grn_from_gate_entry(
            db, tenant_id=principal.tenant_id,
            gate_entry_id=gate_id,
            received_at_location_id=body.received_at_location_id,
            number=body.number,
            received_date=body.received_date,
            supplier_reference=body.supplier_reference,
            dc_invoice_no=body.dc_invoice_no,
            invoice_date=body.invoice_date,
            order_reference_no=body.order_reference_no,
            notes=body.notes,
        )
    except grn_workflow_service.GrnWorkflowError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/grns/{grn_id}/documents",
    response_model=S.GrnDocumentOut, status_code=201,
    tags=["purchasing.grn_documents"],
)
async def upload_grn_document(
    grn_id: UUID,
    file: UploadFile = File(...),
    kind: str = Form(default="INVOICE"),
    scope=Depends(get_scoped_session),
):
    """Attach a supplier-printed document (invoice / packing list /
    DC) to a GRN. Bytes go to object storage (MinIO when configured,
    else local-fs). After upload, call ``POST /grns/{id}/documents/
    {doc_id}/ocr-scan`` to run Gemini Vision extraction against it."""
    db, principal = scope
    if file.content_type not in _DOC_MIMES:
        raise HTTPException(status_code=415, detail=f"unsupported media type {file.content_type}")
    contents = await file.read()
    grn = db.get(M.Grn, grn_id)
    if grn is None or grn.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="GRN not found")
    try:
        return grn_ocr_service.upload_document(
            db, tenant_id=principal.tenant_id, user_id=principal.user_id,
            grn_id=grn_id, gate_entry_id=grn.gate_entry_id,
            kind=kind, file_name=file.filename or "upload.bin",
            mime_type=file.content_type or "application/octet-stream",
            data=contents,
        )
    except grn_ocr_service.GrnOcrError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get(
    "/grns/{grn_id}/documents",
    response_model=list[S.GrnDocumentOut],
    tags=["purchasing.grn_documents"],
)
def list_grn_documents(
    grn_id: UUID, scope=Depends(get_scoped_session),
):
    db, principal = scope
    from sqlalchemy import select
    rows = db.execute(
        select(M.GrnDocument).where(
            M.GrnDocument.tenant_id == principal.tenant_id,
            M.GrnDocument.grn_id == grn_id,
        ).order_by(M.GrnDocument.created_at)
    ).scalars().all()
    return list(rows)


@router.post(
    "/grn/ocr-scan",
    response_model=S.GrnOcrScanResult,
    tags=["purchasing.grn_ocr"],
)
async def grn_ocr_scan(
    file: UploadFile = File(...),
    kind: str = Form(default="INVOICE"),
    gate_entry_id: UUID | None = Form(default=None),
    grn_id: UUID | None = Form(default=None),
    scope=Depends(get_scoped_session),
):
    """**One-shot**: upload a supplier delivery doc, persist it as
    a ``GrnDocument`` row, run Gemini Vision against the bytes,
    and return a proposed-GRN body the operator reviews.

    The endpoint is **non-destructive on the GRN side** — no GRN /
    grn_line rows are written. Call ``/grn/from-ocr`` with the
    (possibly edited) proposed body to persist a DRAFT GRN.

    If ``gate_entry_id`` is supplied, the gate's supplier is used
    as the OCR resolution hint (skips supplier fuzzy-match)."""
    db, principal = scope
    if file.content_type not in _DOC_MIMES:
        raise HTTPException(status_code=415, detail=f"unsupported media type {file.content_type}")
    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=422, detail="empty upload")

    # 1. Persist the file.
    doc = _wrap_grn_ocr(grn_ocr_service.upload_document)(
        db, tenant_id=principal.tenant_id, user_id=principal.user_id,
        grn_id=grn_id, gate_entry_id=gate_entry_id,
        kind=kind, file_name=file.filename or "upload.bin",
        mime_type=file.content_type or "application/octet-stream",
        data=contents,
    )

    # 2. Mark RUNNING so callers polling list_documents see progress.
    doc.ocr_status = "RUNNING"
    db.commit()

    # 3. Resolve gate-side supplier as a hint when available.
    hint_supplier_id: UUID | None = None
    if gate_entry_id is not None:
        gate = db.get(M.GateEntry, gate_entry_id)
        if gate is not None and gate.tenant_id == principal.tenant_id:
            hint_supplier_id = gate.supplier_id

    # 4. Run extraction.
    result = _wrap_grn_ocr(grn_ocr_service.extract_and_resolve)(
        db, tenant_id=principal.tenant_id,
        image_bytes=contents,
        mime_type=file.content_type or "application/octet-stream",
        document_id=doc.id,
        hint_supplier_id=hint_supplier_id,
    )
    return result


@router.post(
    "/grns/{grn_id}/documents/{doc_id}/ocr-scan",
    response_model=S.GrnOcrScanResult,
    tags=["purchasing.grn_ocr"],
)
def grn_doc_ocr_scan(
    grn_id: UUID, doc_id: UUID,
    scope=Depends(get_scoped_session),
):
    """Run Gemini Vision against an already-uploaded GRN document.
    The proposed body returned here is **informational** — it
    won't auto-create rows; the operator reviews + edits in the
    GRN page and submits the line edits explicitly via PATCH."""
    db, principal = scope
    doc = db.get(M.GrnDocument, doc_id)
    if doc is None or doc.tenant_id != principal.tenant_id or doc.grn_id != grn_id:
        raise HTTPException(status_code=404, detail="document not found")
    blob = grn_ocr_service.object_storage.fetch(object_key=doc.object_key)
    if blob is None:
        raise HTTPException(status_code=410, detail="document bytes no longer available")
    image_bytes, _ = blob

    grn = db.get(M.Grn, grn_id)
    hint_supplier_id = grn.supplier_id if grn else None

    doc.ocr_status = "RUNNING"
    db.commit()
    return _wrap_grn_ocr(grn_ocr_service.extract_and_resolve)(
        db, tenant_id=principal.tenant_id,
        image_bytes=image_bytes, mime_type=doc.mime_type,
        document_id=doc.id, hint_supplier_id=hint_supplier_id,
    )


class InvoiceReceiptCommitBody(BaseModel):
    """The (operator-confirmed) proposed body from ``/grn/ocr-scan``,
    plus the receiving store and whether to auto-create unmatched
    supplier / items."""
    proposed: dict
    location_code: str
    auto_create: bool = True


@router.post("/invoice-receipt/commit", tags=["purchasing.grn_ocr"])
def invoice_receipt_commit(
    body: InvoiceReceiptCommitBody,
    scope=Depends(get_scoped_session),
):
    """End-to-end: from a scanned supplier invoice, match/create the
    supplier + items, RECEIPT the quantities into the chosen store
    (adjusting tenant stock), and record the bill in Accounts Payable.
    Returns a summary of what was received + created."""
    db, principal = scope
    try:
        return invoice_receipt_service.scan_receive(
            db, tenant_id=principal.tenant_id,
            proposed=body.proposed,
            location_code=body.location_code,
            auto_create=body.auto_create,
        )
    except invoice_receipt_service.InvoiceReceiptError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get("/vendor-invoices", tags=["purchasing.vendor_invoices"])
def list_vendor_invoices_enriched(scope=Depends(get_scoped_session)):
    """Mobile-friendly vendor-invoice list: header + supplier name +
    lines (item code/name, qty, uom, unit price, total) + the received
    inventory txns, so the app can show invoices, invoice items, and
    items received in one call."""
    from sqlalchemy import select
    from app.modules.finance import models as FM
    from app.modules.base.models import Supplier, Uom
    from app.modules.master import models as MM
    from app.modules.inventory import models as IM

    db, principal = scope
    tid = principal.tenant_id
    invoices = db.execute(
        select(FM.VendorInvoice).where(FM.VendorInvoice.tenant_id == tid)
        .order_by(FM.VendorInvoice.invoice_date.desc(), FM.VendorInvoice.created_at.desc())
        .limit(500)
    ).scalars().all()
    if not invoices:
        return []
    suppliers = {s.id: s for s in db.execute(
        select(Supplier).where(Supplier.tenant_id == tid)).scalars()}
    uoms = {u.id: u.code for u in db.execute(
        select(Uom).where(Uom.tenant_id == tid)).scalars()}
    variants = {v.id: v for v in db.execute(
        select(MM.ProductVariant).where(MM.ProductVariant.tenant_id == tid)).scalars()}
    inv_ids = [i.id for i in invoices]
    lines_by_inv: dict = {}
    for ln in db.execute(
        select(FM.VendorInvoiceLine).where(
            FM.VendorInvoiceLine.tenant_id == tid,
            FM.VendorInvoiceLine.invoice_id.in_(inv_ids),
        ).order_by(FM.VendorInvoiceLine.sequence)
    ).scalars():
        v = variants.get(ln.product_variant_id) if ln.product_variant_id else None
        lines_by_inv.setdefault(ln.invoice_id, []).append({
            "sequence": ln.sequence,
            "variant_code": v.code if v else None,
            "item_name": v.name if v else ln.description,
            "qty": str(ln.qty),
            "uom_code": uoms.get(ln.uom_id) if ln.uom_id else None,
            "unit_price": str(ln.unit_price),
            "line_total": str(ln.line_total),
        })
    # Items received (inventory txns) keyed by invoice id.
    recv_by_inv: dict = {}
    for txn in db.execute(
        select(IM.InventoryTxn).where(
            IM.InventoryTxn.tenant_id == tid,
            IM.InventoryTxn.reference_type == "vendor_invoice",
            IM.InventoryTxn.reference_id.in_([str(i) for i in inv_ids]),
        )
    ).scalars():
        v = variants.get(txn.product_variant_id)
        recv_by_inv.setdefault(txn.reference_id, []).append({
            "variant_code": v.code if v else None,
            "qty": str(txn.qty_primary),
            "uom_code": uoms.get(txn.primary_uom_id) if txn.primary_uom_id else None,
        })
    out = []
    for i in invoices:
        sup = suppliers.get(i.supplier_id)
        out.append({
            "id": str(i.id),
            "number": i.number,
            "supplier_name": sup.name if sup else None,
            "invoice_date": i.invoice_date.isoformat() if i.invoice_date else None,
            "status": i.status,
            "subtotal": str(i.subtotal),
            "tax_total": str(i.tax_total),
            "total": str(i.total),
            "balance": str(i.balance),
            "lines": lines_by_inv.get(i.id, []),
            "received": recv_by_inv.get(str(i.id), []),
        })
    return out


@router.post(
    "/grn/from-ocr",
    response_model=S.GrnOut, status_code=201,
    tags=["purchasing.grn_ocr"],
)
def grn_create_from_ocr(
    body: S.GrnFromOcrBody,
    scope=Depends(get_scoped_session),
):
    """Persist a proposed-GRN body (typically the OCR output edited
    by the operator) as a DRAFT GRN + grn_line rows. Validates
    that every line has product_variant_id + uom_id + qty resolved
    — per the user spec, save is blocked until all are resolved."""
    db, principal = scope
    try:
        grn = grn_ocr_service.create_grn_from_proposed(
            db, tenant_id=principal.tenant_id,
            proposed=body.proposed.model_dump(mode="json"),
            gate_entry_id=body.gate_entry_id,
            source_document_id=body.source_document_id,
        )
    except grn_ocr_service.GrnOcrError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return grn


# ---------------------------------------------------------------------------
# Phase MMI-GRN-OCR — PATCH endpoints so OCR-derived rows are editable
# before QA approve. ACCEPTED / REJECTED lines are immutable.
# ---------------------------------------------------------------------------


@router.patch("/grns/{grn_id}", response_model=S.GrnOut, tags=["purchasing.grns"])
def patch_grn(grn_id: UUID, body: S.GrnPatchBody, scope=Depends(get_scoped_session)):
    """Patch the GRN header. Only non-status fields are mutable
    here; transitions go through qa-approve / post / cancel."""
    db, principal = scope
    grn = db.get(M.Grn, grn_id)
    if grn is None or grn.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="GRN not found")
    if grn.status != "DRAFT":
        raise HTTPException(status_code=409, detail=f"GRN in status {grn.status} is immutable")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(grn, k, v)
    db.commit()
    db.refresh(grn)
    return grn


@router.patch("/grn-lines/{line_id}", response_model=S.GrnLineOut, tags=["purchasing.grn_lines"])
def patch_grn_line(line_id: UUID, body: S.GrnLinePatchBody, scope=Depends(get_scoped_session)):
    """Edit a GRN line. Only PENDING lines may be patched — once
    QA-approved (ACCEPTED) or rejected (REJECTED), the line's
    inventory_txn has opened and the row is immutable."""
    db, principal = scope
    ln = db.get(M.GrnLine, line_id)
    if ln is None or ln.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="GRN line not found")
    if ln.item_status != "PENDING":
        raise HTTPException(
            status_code=409,
            detail=f"line is {ln.item_status} — cannot edit; revert via the workflow first",
        )
    grn = db.get(M.Grn, ln.grn_id)
    if grn is not None and grn.status != "DRAFT":
        raise HTTPException(status_code=409, detail=f"parent GRN in status {grn.status} is immutable")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(ln, k, v)
    db.commit()
    db.refresh(ln)
    return ln


@router.delete("/grn-lines/{line_id}", status_code=204, tags=["purchasing.grn_lines"])
def delete_grn_line(line_id: UUID, scope=Depends(get_scoped_session)):
    """Drop a PENDING line entirely (e.g. OCR over-extracted)."""
    db, principal = scope
    ln = db.get(M.GrnLine, line_id)
    if ln is None or ln.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="GRN line not found")
    if ln.item_status != "PENDING":
        raise HTTPException(status_code=409, detail=f"line is {ln.item_status} — cannot delete")
    db.delete(ln)
    db.commit()
    return None


_ = Query  # silence unused-import lint when Query isn't used yet
