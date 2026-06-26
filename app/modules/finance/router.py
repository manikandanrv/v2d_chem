from datetime import date as DateType
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File

from app.deps import get_scoped_session
from app.modules.base import service as base_service
from app.modules.base.router import _crud_router  # full GET/POST/PATCH/DELETE factory
from app.modules.base.service import NotFoundError
from app.modules.finance import models as M
from app.modules.finance import schemas as S
from app.modules.finance import service


router = APIRouter(prefix="/api/v1/finance")
router.include_router(_crud_router("/gl-accounts", "finance.gl_accounts", M.GlAccount, S.GlAccountIn, S.GlAccountOut))
# Tally-lite Phase 0 — five new V2D-ANC masters.
router.include_router(_crud_router(
    "/voucher-types", "finance.voucher_types",
    M.VoucherType, S.VoucherTypeIn, S.VoucherTypeOut,
))
router.include_router(_crud_router(
    "/cost-categories", "finance.cost_categories",
    M.CostCategory, S.CostCategoryIn, S.CostCategoryOut,
))
router.include_router(_crud_router(
    "/cost-centres", "finance.cost_centres",
    M.CostCentre, S.CostCentreIn, S.CostCentreOut,
))
router.include_router(_crud_router(
    "/bank-accounts", "finance.bank_accounts",
    M.BankAccount, S.BankAccountIn, S.BankAccountOut,
))
router.include_router(_crud_router(
    "/gst-tax-rates", "finance.gst_tax_rates",
    M.GstTaxRate, S.GstTaxRateIn, S.GstTaxRateOut,
))


@router.post(
    "/journal-entries",
    response_model=S.PostJournalOut,
    status_code=201,
    tags=["finance.journal_entries"],
)
def post_journal_entry(body: S.JournalEntryIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        entry = service.post_journal(
            db,
            tenant_id=principal.tenant_id,
            entry_date=body.entry_date,
            description=body.description,
            source_event=body.source_event,
            source_entity_id=body.source_entity_id,
            currency=body.currency,
            lines=[ln.model_dump() for ln in body.lines],
            number=body.number,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    total_d = sum(ln.debit_amount for ln in body.lines)
    total_c = sum(ln.credit_amount for ln in body.lines)
    return {
        "journal_entry_id": entry.id,
        "number": entry.number,
        "status": entry.status,
        "line_count": len(body.lines),
        "total_debit": total_d,
        "total_credit": total_c,
    }


@router.get(
    "/journal-entries",
    response_model=list[S.JournalEntryOut],
    tags=["finance.journal_entries"],
)
def list_journal_entries(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.JournalEntry, tenant_id=principal.tenant_id, limit=2000)


@router.get(
    "/journal-entries/{entry_id}",
    response_model=S.JournalEntryOut,
    tags=["finance.journal_entries"],
)
def get_journal_entry(entry_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.get(db, M.JournalEntry, entry_id, tenant_id=principal.tenant_id)


@router.get(
    "/journal-lines",
    response_model=list[S.JournalLineOut],
    tags=["finance.journal_lines"],
)
def list_journal_lines(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.JournalLine, tenant_id=principal.tenant_id, limit=5000)


@router.post(
    "/journal-entries/reverse",
    response_model=S.JournalEntryOut,
    tags=["finance.journal_entries"],
)
def reverse_journal_entry(body: S.ReverseJournalIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        rev = service.reverse_journal(
            db,
            tenant_id=principal.tenant_id,
            journal_entry_id=body.journal_entry_id,
            description=body.description,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return rev


@router.post(
    "/journal-entries/export",
    response_model=S.ExportJournalOut,
    tags=["finance.journal_entries"],
)
def export_journal_entries(body: S.ExportJournalIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.export_journal_entries(
        db, tenant_id=principal.tenant_id, journal_entry_ids=body.journal_entry_ids
    )


# ---------------------------------------------------------------------------
# Phase 4b — AR sub-ledger endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/invoices",
    response_model=S.CustomerInvoiceOut,
    status_code=201,
    tags=["finance.invoices"],
)
def create_invoice(body: S.CustomerInvoiceIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.create_invoice(
            db, tenant_id=principal.tenant_id, payload=body.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/invoices/from-shipment",
    response_model=S.CustomerInvoiceOut,
    status_code=201,
    tags=["finance.invoices"],
)
def create_invoice_from_shipment(
    body: S.InvoiceFromShipmentIn, scope=Depends(get_scoped_session)
):
    db, principal = scope
    try:
        return service.create_invoice_from_shipment(
            db,
            tenant_id=principal.tenant_id,
            shipment_id=body.shipment_id,
            number=body.number,
            invoice_date=body.invoice_date,
            payment_terms_days=body.payment_terms_days,
            tax_rate=body.tax_rate,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/invoices", response_model=list[S.CustomerInvoiceOut], tags=["finance.invoices"])
def list_invoices(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.CustomerInvoice, tenant_id=principal.tenant_id, limit=2000)


@router.delete(
    "/invoices/{invoice_id}",
    status_code=204,
    tags=["finance.invoices"],
)
def delete_invoice(invoice_id: UUID, scope=Depends(get_scoped_session)):
    """Delete a DRAFT customer invoice + its lines. POSTed invoices
    cannot be deleted (their journal must be reversed instead).
    Returns 409 with a clear message on status violation."""
    db, principal = scope
    try:
        service.delete_draft_invoice(db, tenant_id=principal.tenant_id, invoice_id=invoice_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return None


@router.patch(
    "/invoices/{invoice_id}",
    response_model=S.CustomerInvoiceOut,
    tags=["finance.invoices"],
)
def update_invoice(
    invoice_id: UUID, body: S.CustomerInvoicePatchIn, scope=Depends(get_scoped_session)
):
    """Edit a DRAFT customer invoice. Header fields patch; if ``lines``
    is present the existing lines are replaced wholesale (drop +
    re-insert) and totals recompute. 409 if the invoice has been
    posted — reverse the journal first."""
    db, principal = scope
    try:
        return service.update_draft_invoice(
            db,
            tenant_id=principal.tenant_id,
            invoice_id=invoice_id,
            payload=body.model_dump(exclude_unset=True),
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get(
    "/invoices/{invoice_id}",
    response_model=S.CustomerInvoiceOut,
    tags=["finance.invoices"],
)
def get_invoice(invoice_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.get(db, M.CustomerInvoice, invoice_id, tenant_id=principal.tenant_id)


@router.get(
    "/invoices/{invoice_id}/lines",
    response_model=list[S.CustomerInvoiceLineOut],
    tags=["finance.invoices"],
)
def list_invoice_lines(invoice_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    rows = base_service.list_all(
        db, M.CustomerInvoiceLine, tenant_id=principal.tenant_id, limit=5000
    )
    return [r for r in rows if r.invoice_id == invoice_id]


@router.post(
    "/invoices/{invoice_id}/post",
    response_model=S.CustomerInvoiceOut,
    tags=["finance.invoices"],
)
def post_invoice(invoice_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.post_invoice(db, tenant_id=principal.tenant_id, invoice_id=invoice_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/payments",
    response_model=S.CustomerPaymentOut,
    status_code=201,
    tags=["finance.payments"],
)
def create_payment(body: S.CustomerPaymentIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.create_payment(
            db, tenant_id=principal.tenant_id, payload=body.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get(
    "/payments",
    response_model=list[S.CustomerPaymentOut],
    tags=["finance.payments"],
)
def list_payments(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.CustomerPayment, tenant_id=principal.tenant_id, limit=2000)


@router.get(
    "/payments/{payment_id}",
    response_model=S.CustomerPaymentOut,
    tags=["finance.payments"],
)
def get_payment(payment_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.get(db, M.CustomerPayment, payment_id, tenant_id=principal.tenant_id)


@router.delete(
    "/payments/{payment_id}",
    status_code=204,
    tags=["finance.payments"],
)
def delete_payment(payment_id: UUID, scope=Depends(get_scoped_session)):
    """Delete a DRAFT customer payment. Posted payments must be
    reversed via reverse_journal instead. Returns 409 on
    non-DRAFT status."""
    db, principal = scope
    try:
        service.delete_draft_payment(db, tenant_id=principal.tenant_id, payment_id=payment_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return None


@router.patch(
    "/payments/{payment_id}",
    response_model=S.CustomerPaymentOut,
    tags=["finance.payments"],
)
def update_payment(
    payment_id: UUID, body: S.CustomerPaymentPatchIn, scope=Depends(get_scoped_session)
):
    """Edit a DRAFT customer payment header. Applications stay
    immutable here — use the existing apply endpoint to re-link
    invoices."""
    db, principal = scope
    try:
        return service.update_draft_payment(
            db,
            tenant_id=principal.tenant_id,
            payment_id=payment_id,
            payload=body.model_dump(exclude_unset=True),
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get(
    "/payments/{payment_id}/applications",
    response_model=list[S.CustomerPaymentApplicationOut],
    tags=["finance.payments"],
)
def list_payment_applications(payment_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    rows = base_service.list_all(
        db, M.CustomerPaymentApplication, tenant_id=principal.tenant_id, limit=5000
    )
    return [r for r in rows if r.payment_id == payment_id]


@router.post(
    "/payments/{payment_id}/apply",
    response_model=S.CustomerPaymentOut,
    tags=["finance.payments"],
)
def apply_payment(
    payment_id: UUID,
    body: S.CustomerPaymentApplyIn,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        return service.apply_payment(
            db,
            tenant_id=principal.tenant_id,
            payment_id=payment_id,
            applications=[a.model_dump() for a in body.applications],
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/payments/{payment_id}/post",
    response_model=S.CustomerPaymentOut,
    tags=["finance.payments"],
)
def post_payment(payment_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.post_payment(db, tenant_id=principal.tenant_id, payment_id=payment_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get(
    "/ar-aging",
    response_model=S.ArAgingOut,
    tags=["finance.ar"],
)
def ar_aging(
    as_of: DateType | None = None,
    customer_id: UUID | None = None,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return service.ar_aging(
        db, tenant_id=principal.tenant_id, as_of=as_of, customer_id=customer_id
    )


@router.get(
    "/ar/late-payment-risk/{customer_id}",
    response_model=S.LatePaymentRiskOut,
    tags=["finance.ar"],
)
def late_payment_risk(customer_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.late_payment_risk(
            db, tenant_id=principal.tenant_id, customer_id=customer_id
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# ---------------------------------------------------------------------------
# Phase 4c — AP sub-ledger endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/vendor-invoices",
    response_model=S.VendorInvoiceOut,
    status_code=201,
    tags=["finance.vendor_invoices"],
)
def create_vendor_invoice(body: S.VendorInvoiceIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.create_vendor_invoice(
            db, tenant_id=principal.tenant_id, payload=body.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get(
    "/vendor-invoices",
    response_model=list[S.VendorInvoiceOut],
    tags=["finance.vendor_invoices"],
)
def list_vendor_invoices(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.VendorInvoice, tenant_id=principal.tenant_id, limit=2000)


@router.get(
    "/vendor-invoices/{invoice_id}",
    response_model=S.VendorInvoiceOut,
    tags=["finance.vendor_invoices"],
)
def get_vendor_invoice(invoice_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.get(db, M.VendorInvoice, invoice_id, tenant_id=principal.tenant_id)


@router.delete(
    "/vendor-invoices/{invoice_id}",
    status_code=204,
    tags=["finance.vendor_invoices"],
)
def delete_vendor_invoice(invoice_id: UUID, scope=Depends(get_scoped_session)):
    """Delete a DRAFT / MATCHED / ON_HOLD vendor invoice + lines.
    Posted invoices must be reversed via reverse_journal instead.
    Returns 409 on status violation."""
    db, principal = scope
    try:
        service.delete_draft_vendor_invoice(
            db, tenant_id=principal.tenant_id, invoice_id=invoice_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return None


@router.patch(
    "/vendor-invoices/{invoice_id}",
    response_model=S.VendorInvoiceOut,
    tags=["finance.vendor_invoices"],
)
def update_vendor_invoice(
    invoice_id: UUID, body: S.VendorInvoicePatchIn, scope=Depends(get_scoped_session)
):
    """Edit a vendor invoice in DRAFT / MATCHED / ON_HOLD. Header
    fields patch; ``lines`` (when present) replace existing rows in
    full, and the 3-way-match status flips to NEEDS_REVIEW so the
    operator re-runs the match explicitly after the edit."""
    db, principal = scope
    try:
        return service.update_draft_vendor_invoice(
            db,
            tenant_id=principal.tenant_id,
            invoice_id=invoice_id,
            payload=body.model_dump(exclude_unset=True),
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get(
    "/vendor-invoices/{invoice_id}/lines",
    response_model=list[S.VendorInvoiceLineOut],
    tags=["finance.vendor_invoices"],
)
def list_vendor_invoice_lines(invoice_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    rows = base_service.list_all(
        db, M.VendorInvoiceLine, tenant_id=principal.tenant_id, limit=5000
    )
    return [r for r in rows if r.invoice_id == invoice_id]


@router.post(
    "/vendor-invoices/{invoice_id}/post",
    response_model=S.VendorInvoiceOut,
    tags=["finance.vendor_invoices"],
)
def post_vendor_invoice(invoice_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.post_vendor_invoice(
            db, tenant_id=principal.tenant_id, invoice_id=invoice_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/vendor-payments",
    response_model=S.VendorPaymentOut,
    status_code=201,
    tags=["finance.vendor_payments"],
)
def create_vendor_payment(body: S.VendorPaymentIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.create_vendor_payment(
            db, tenant_id=principal.tenant_id, payload=body.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get(
    "/vendor-payments",
    response_model=list[S.VendorPaymentOut],
    tags=["finance.vendor_payments"],
)
def list_vendor_payments(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.VendorPayment, tenant_id=principal.tenant_id, limit=2000)


@router.delete(
    "/vendor-payments/{payment_id}",
    status_code=204,
    tags=["finance.vendor_payments"],
)
def delete_vendor_payment(payment_id: UUID, scope=Depends(get_scoped_session)):
    """Delete a DRAFT vendor payment. Posted payments must be
    reversed via reverse_journal. Returns 409 on non-DRAFT."""
    db, principal = scope
    try:
        service.delete_draft_vendor_payment(
            db, tenant_id=principal.tenant_id, payment_id=payment_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return None


@router.patch(
    "/vendor-payments/{payment_id}",
    response_model=S.VendorPaymentOut,
    tags=["finance.vendor_payments"],
)
def update_vendor_payment(
    payment_id: UUID, body: S.VendorPaymentPatchIn, scope=Depends(get_scoped_session)
):
    """Edit a DRAFT vendor payment header."""
    db, principal = scope
    try:
        return service.update_draft_vendor_payment(
            db,
            tenant_id=principal.tenant_id,
            payment_id=payment_id,
            payload=body.model_dump(exclude_unset=True),
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/vendor-payments/{payment_id}/apply",
    response_model=S.VendorPaymentOut,
    tags=["finance.vendor_payments"],
)
def apply_vendor_payment(
    payment_id: UUID,
    body: S.VendorPaymentApplyIn,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        return service.apply_vendor_payment(
            db,
            tenant_id=principal.tenant_id,
            payment_id=payment_id,
            applications=[a.model_dump() for a in body.applications],
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/vendor-payments/{payment_id}/post",
    response_model=S.VendorPaymentOut,
    tags=["finance.vendor_payments"],
)
def post_vendor_payment(payment_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.post_vendor_payment(
            db, tenant_id=principal.tenant_id, payment_id=payment_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/ap-aging", response_model=S.ApAgingOut, tags=["finance.ap"])
def ap_aging(
    as_of: DateType | None = None,
    supplier_id: UUID | None = None,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return service.ap_aging(
        db, tenant_id=principal.tenant_id, as_of=as_of, supplier_id=supplier_id
    )


@router.get(
    "/ap/payment-due-forecast",
    response_model=S.ApPaymentDueForecastOut,
    tags=["finance.ap"],
)
def ap_payment_due_forecast(
    horizon_days: int = 60,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    return service.ap_payment_due_forecast(
        db, tenant_id=principal.tenant_id, horizon_days=horizon_days
    )


@router.post(
    "/vendor-invoices/extract",
    response_model=S.ExtractInvoiceOut,
    tags=["finance.vendor_invoices"],
)
def extract_vendor_invoice(body: S.ExtractInvoiceIn, scope=Depends(get_scoped_session)):
    """OCR-extract a vendor invoice payload (raw_text / image_ref /
    pdf_ref) into a draft body. Returns confidence + extracted lines
    so the web confirm screen can present them; the user clicks
    Create to actually post a draft via /vendor-invoices."""
    return service.extract_vendor_invoice(payload=body.model_dump())


# ---------------------------------------------------------------------------
# Phase 4d — continuous close + allocations + trial balance
# ---------------------------------------------------------------------------


@router.get(
    "/posting-periods",
    response_model=list[S.PostingPeriodOut],
    tags=["finance.gl"],
)
def list_periods(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.PostingPeriod, tenant_id=principal.tenant_id, limit=500)


@router.post(
    "/posting-periods/soft-close",
    response_model=S.PostingPeriodOut,
    tags=["finance.gl"],
)
def soft_close_period(body: S.PeriodCloseIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.soft_close_period(
            db, tenant_id=principal.tenant_id, year_month=body.year_month, notes=body.notes
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post(
    "/posting-periods/hard-close",
    response_model=S.PostingPeriodOut,
    tags=["finance.gl"],
)
def hard_close_period(body: S.PeriodCloseIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.hard_close_period(
        db, tenant_id=principal.tenant_id, year_month=body.year_month, notes=body.notes
    )


@router.post(
    "/posting-periods/reopen",
    response_model=S.PostingPeriodOut,
    tags=["finance.gl"],
)
def reopen_period(body: S.PeriodCloseIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.reopen_period(
        db, tenant_id=principal.tenant_id, year_month=body.year_month
    )


@router.post(
    "/trial-balance",
    response_model=S.TrialBalanceOut,
    tags=["finance.gl"],
)
def trial_balance(body: S.TrialBalanceQueryIn, scope=Depends(get_scoped_session)):
    """Per-account debit/credit/net for the window. Tag filters apply
    exact-key match against ``journal_line.tags`` (e.g.
    ``{"cost_center": "MARKETING"}``)."""
    db, principal = scope
    return service.trial_balance(
        db,
        tenant_id=principal.tenant_id,
        as_of=body.as_of,
        from_date=body.from_date,
        tag_filters=body.tag_filters or None,
    )


@router.post(
    "/allocation-rules",
    response_model=S.AllocationRuleOut,
    status_code=201,
    tags=["finance.allocations"],
)
def create_allocation_rule(body: S.AllocationRuleIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    # ``targets`` is a JSON column; Decimal weights would break the
    # JSON serializer. Stringify before storage so the column carries
    # plain strings (the engine reads them back as Decimal via
    # ``Decimal(str(...))`` in the allocation service).
    payload = body.model_dump()
    payload["targets"] = [
        {**t, "weight": str(t.get("weight"))} for t in (payload.get("targets") or [])
    ]
    return base_service.create(
        db, M.AllocationRule, payload, tenant_id=principal.tenant_id
    )


@router.get(
    "/allocation-rules",
    response_model=list[S.AllocationRuleOut],
    tags=["finance.allocations"],
)
def list_allocation_rules(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.AllocationRule, tenant_id=principal.tenant_id, limit=500)


@router.post(
    "/allocation-rules/{rule_id}/preview",
    response_model=S.AllocationRunOut,
    tags=["finance.allocations"],
)
def preview_allocation(
    rule_id: UUID, body: S.AllocationRunIn, scope=Depends(get_scoped_session)
):
    db, principal = scope
    try:
        out = service.preview_allocation_run(
            db, tenant_id=principal.tenant_id, rule_id=rule_id, year_month=body.year_month
        )
        out.pop("_inner_lines", None)
        return out
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/allocation-rules/{rule_id}/run",
    response_model=S.AllocationRunOut,
    tags=["finance.allocations"],
)
def run_allocation(
    rule_id: UUID, body: S.AllocationRunIn, scope=Depends(get_scoped_session)
):
    db, principal = scope
    try:
        return service.run_allocation(
            db, tenant_id=principal.tenant_id, rule_id=rule_id, year_month=body.year_month
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# ---------------------------------------------------------------------------
# Tally-lite Phase 1 — voucher entry
# ---------------------------------------------------------------------------


@router.post(
    "/vouchers",
    response_model=S.VoucherOut,
    status_code=201,
    tags=["finance.vouchers"],
)
def create_voucher(body: S.VoucherCreateIn, scope=Depends(get_scoped_session)):
    """Create a Tally-style voucher.

    The voucher type's ``code`` (SALES / PURCHASE / RECEIPT / PAYMENT /
    CONTRA / JOURNAL / DEBIT_NOTE / CREDIT_NOTE) determines the
    posting shape. Returns the journal entry that was posted."""
    db, principal = scope
    try:
        entry = service.create_voucher(
            db,
            tenant_id=principal.tenant_id,
            voucher_type_id=body.voucher_type_id,
            payload=body.model_dump(exclude={"voucher_type_id"}, exclude_none=False),
        )
        db.commit()
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return entry


@router.get(
    "/vouchers",
    response_model=list[S.VoucherOut],
    tags=["finance.vouchers"],
)
def list_vouchers(scope=Depends(get_scoped_session)):
    db, principal = scope
    from sqlalchemy import select

    rows = (
        db.execute(
            select(M.JournalEntry)
            .where(
                M.JournalEntry.tenant_id == principal.tenant_id,
                M.JournalEntry.voucher_type_id.is_not(None),
            )
            .order_by(M.JournalEntry.entry_date.desc(), M.JournalEntry.number.desc())
            .limit(500)
        )
        .scalars()
        .all()
    )
    return list(rows)


@router.get(
    "/vouchers/{voucher_id}",
    response_model=S.VoucherOut,
    tags=["finance.vouchers"],
)
def get_voucher(voucher_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    entry = db.get(M.JournalEntry, voucher_id)
    if entry is None or entry.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="Voucher not found")
    return entry


@router.get(
    "/vouchers/{voucher_id}/lines",
    response_model=list[S.JournalLineOut],
    tags=["finance.vouchers"],
)
def get_voucher_lines(voucher_id: UUID, scope=Depends(get_scoped_session)):
    """Per-voucher line view used by the entry-detail screen."""
    from sqlalchemy import select

    db, principal = scope
    rows = (
        db.execute(
            select(M.JournalLine)
            .where(
                M.JournalLine.tenant_id == principal.tenant_id,
                M.JournalLine.journal_entry_id == voucher_id,
            )
            .order_by(M.JournalLine.sequence)
        )
        .scalars()
        .all()
    )
    return list(rows)


@router.post(
    "/vouchers/preview-gst-split",
    response_model=S.GstSplitOut,
    tags=["finance.vouchers"],
)
def preview_gst_split(body: S.GstSplitIn, scope=Depends(get_scoped_session)):
    """Pure GST split preview — the entry UX calls this on each line
    edit to show the operator the CGST/SGST/IGST/Cess breakdown."""
    db, principal = scope
    rate = db.get(M.GstTaxRate, body.gst_rate_id)
    if rate is None or rate.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="GstTaxRate not found")
    intra = service._resolve_intra_state(
        db, tenant_id=principal.tenant_id, party_state_code=body.party_state_code
    )
    split = service.compute_gst_split(taxable=body.taxable, gst_rate=rate, intra_state=intra)
    return {**split, "intra_state": intra}


# ---------------------------------------------------------------------------
# Tally-lite Phase 2 — GSTR-1 / GSTR-3B
# ---------------------------------------------------------------------------


@router.get(
    "/gstr-1",
    tags=["finance.gst_returns"],
)
def gstr1_summary(
    year_month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    scope=Depends(get_scoped_session),
):
    """GSTR-1 (outward supplies) summary for the given fiscal month.

    Aggregates posted Sales / Credit Note vouchers in the period, keyed
    off the auto-account codes (AUTO-REV, AUTO-CGST-OUT, etc.) so the
    figures reconcile with the trial balance for the same window."""
    db, principal = scope
    try:
        return service.gstr1_summary(
            db, tenant_id=principal.tenant_id, year_month=year_month
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get(
    "/gstr-3b",
    tags=["finance.gst_returns"],
)
def gstr3b_summary(
    year_month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    scope=Depends(get_scoped_session),
):
    """GSTR-3B monthly summary (3.1.a outward + 4.A.5 ITC + net
    payable). Net payable is negative when input credit exceeds
    output tax — the surplus carries forward into the next month."""
    db, principal = scope
    try:
        return service.gstr3b_summary(
            db, tenant_id=principal.tenant_id, year_month=year_month
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# ---------------------------------------------------------------------------
# Tally-lite Phase 2 — bank statement parse + propose
# ---------------------------------------------------------------------------


@router.post(
    "/bank-statements/parse",
    tags=["finance.bank_rec"],
)
async def parse_bank_statement(
    file: UploadFile = File(...),
    scope=Depends(get_scoped_session),
):
    """Parse a bank-export CSV and return one row per statement line.

    No persistence yet — the operator reviews the parsed rows on the
    UI and uses ``POST /finance/bank-statements/propose`` to convert
    each row into a Receipt / Payment voucher draft."""
    _ = scope  # tenant context already enforced by middleware
    content = await file.read()
    try:
        rows = service.parse_bank_csv(content=content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return [
        {
            "txn_date": r["txn_date"].isoformat(),
            "description": r["description"],
            "debit_amount": str(r["debit_amount"]),
            "credit_amount": str(r["credit_amount"]),
            "balance": str(r["balance"]),
            "reference": r["reference"],
        }
        for r in rows
    ]


@router.post(
    "/bank-statements/propose",
    tags=["finance.bank_rec"],
)
def propose_bank_match(body: dict, scope=Depends(get_scoped_session)):
    """Heuristic-only proposal for a single bank line. Body shape mirrors
    the rows from ``/bank-statements/parse``; we return the suggested
    voucher kind + amount + via_bank flag the operator can submit to
    ``/finance/vouchers`` directly."""
    _ = scope
    try:
        return service.propose_voucher_for_bank_line(body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
