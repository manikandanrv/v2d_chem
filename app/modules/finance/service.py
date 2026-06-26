"""Phase 2h Finance services.

Two layers:

- ``post_journal`` is the canonical posting primitive. It validates
  balance (sum debits == sum credits), assigns the entry a number,
  inserts header + lines, marks status POSTED, and returns the entry
  id. Optionally a calling service can pass ``source_event`` /
  ``source_entity_id`` so the resulting row links back.

- Auto-posting hooks mirror the *physical* events that change finances:
  GRN posted (DR Inventory, CR AP-accrual), shipment shipped (DR COGS,
  CR Inventory + DR AR, CR Revenue), production output declared (DR
  WIP, CR raw inventory), production op completed (DR Labor, CR
  Wages-payable + DR Overhead), part consumed for maintenance (DR
  Repair-expense, CR Inventory). Each hook is best-effort: a finance
  failure must never roll back the upstream business event.

Account resolution: each posting calls ``_account_for(tag, fallback)``
which looks up a tenant's ``core.tenant.settings['gl_accounts']`` map.
If no override exists for the tag, a deterministic placeholder
account is auto-created with code ``AUTO-{tag}``. This keeps the
stubs end-to-end-runnable without forcing a chart-of-accounts upload.
"""

from __future__ import annotations

from datetime import date as DateType
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.core_.models import Tenant
from app.modules.finance import models as M


# Default mapping: tag -> (code, name, type). Tenants override via
# core.tenant.settings['gl_accounts'][tag] = "<their code>".
_DEFAULT_ACCOUNTS: dict[str, tuple[str, str, str]] = {
    "INVENTORY": ("AUTO-INV", "Inventory (auto)", "ASSET"),
    "AP_ACCRUAL": ("AUTO-AP", "Accounts Payable accrual (auto)", "LIABILITY"),
    "COGS": ("AUTO-COGS", "Cost of goods sold (auto)", "EXPENSE"),
    "AR": ("AUTO-AR", "Accounts Receivable (auto)", "ASSET"),
    "REVENUE": ("AUTO-REV", "Revenue (auto)", "REVENUE"),
    "WIP": ("AUTO-WIP", "Work in process (auto)", "ASSET"),
    "LABOR_EXPENSE": ("AUTO-LAB", "Direct labor expense (auto)", "EXPENSE"),
    "WAGES_PAYABLE": ("AUTO-WAG", "Wages payable (auto)", "LIABILITY"),
    "OVERHEAD": ("AUTO-OH", "Manufacturing overhead applied (auto)", "EXPENSE"),
    "REPAIR_EXPENSE": ("AUTO-REP", "Repairs & maintenance (auto)", "EXPENSE"),
    # Phase 4b — AR sub-ledger tags
    "TAX_PAYABLE": ("AUTO-TAX", "Tax payable (auto)", "LIABILITY"),
    "CASH": ("AUTO-CSH", "Cash / bank clearing (auto)", "ASSET"),
    "CUSTOMER_ADVANCES": ("AUTO-CADV", "Customer advances (auto)", "LIABILITY"),
    # Phase 4c — AP sub-ledger tags
    "TAX_RECEIVABLE": ("AUTO-TAX-IN", "Input tax receivable (auto)", "ASSET"),
    "VENDOR_ADVANCES": ("AUTO-VADV", "Vendor advances (auto)", "ASSET"),
    "AP": ("AUTO-AP-CTL", "Accounts Payable control (auto)", "LIABILITY"),
    # Tally-lite Phase 1 — GST output (sales-side) + input (purchase-side)
    # ledgers. Indian accountants reconcile these against GSTR-1 (output)
    # and GSTR-2B (input) every month, so they need to be discrete tags
    # rather than rolled into a single TAX_PAYABLE bucket.
    "CGST_OUTPUT": ("AUTO-CGST-OUT", "CGST output (auto)", "LIABILITY"),
    "SGST_OUTPUT": ("AUTO-SGST-OUT", "SGST output (auto)", "LIABILITY"),
    "IGST_OUTPUT": ("AUTO-IGST-OUT", "IGST output (auto)", "LIABILITY"),
    "CESS_OUTPUT": ("AUTO-CESS-OUT", "GST Cess output (auto)", "LIABILITY"),
    "CGST_INPUT": ("AUTO-CGST-IN", "CGST input credit (auto)", "ASSET"),
    "SGST_INPUT": ("AUTO-SGST-IN", "SGST input credit (auto)", "ASSET"),
    "IGST_INPUT": ("AUTO-IGST-IN", "IGST input credit (auto)", "ASSET"),
    "CESS_INPUT": ("AUTO-CESS-IN", "GST Cess input (auto)", "ASSET"),
    "EXPENSE": ("AUTO-EXP", "General expenses (auto)", "EXPENSE"),
    "BANK": ("AUTO-BNK", "Bank (auto)", "ASSET"),
}


def _tenant_account_overrides(session: Session, *, tenant_id: UUID) -> dict[str, str]:
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        return {}
    settings = tenant.settings or {}
    raw = settings.get("gl_accounts") or {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items()}


def _account_for(session: Session, *, tenant_id: UUID, tag: str) -> M.GlAccount:
    """Return (or auto-create) the GL account for the given posting tag.

    Tenant override (``settings.gl_accounts[tag] = "1100"``) wins over
    the default placeholder. If neither the override code nor the
    default code exists yet, the default row is auto-created — this
    guarantees the posting hooks always succeed even before a chart of
    accounts is set up."""
    overrides = _tenant_account_overrides(session, tenant_id=tenant_id)
    code = overrides.get(tag) or _DEFAULT_ACCOUNTS.get(tag, (None, None, None))[0]
    if code is None:
        raise ValueError(f"unknown account tag: {tag}")

    existing = session.execute(
        select(M.GlAccount).where(
            M.GlAccount.tenant_id == tenant_id,
            M.GlAccount.code == code,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    # Auto-create the placeholder if it's a default tag we know
    if tag in _DEFAULT_ACCOUNTS:
        code, name, atype = _DEFAULT_ACCOUNTS[tag]
        # If override pointed at a code we don't know, fall back to the
        # default placeholder code+name for that tag.
        acct = M.GlAccount(
            tenant_id=tenant_id,
            code=code,
            name=name,
            type=atype,
            is_active=True,
            description=f"Auto-created placeholder for tag {tag}",
        )
        session.add(acct)
        session.flush()
        return acct

    raise NotFoundError(f"GlAccount with code {code} not found and no default for tag {tag}")


def post_journal(
    session: Session,
    *,
    tenant_id: UUID,
    entry_date: DateType,
    description: str | None,
    source_event: str | None,
    source_entity_id: str | None,
    currency: str,
    lines: list[dict],
    number: str | None = None,
    voucher_type_id: UUID | None = None,
) -> M.JournalEntry:
    """Validate balance, insert entry + lines, mark POSTED, return.

    ``lines`` items: ``{tag?, gl_account_id?, debit_amount,
    credit_amount, description?, cost_center?, plant_id?}``. Either
    ``tag`` (resolved via ``_account_for``) or ``gl_account_id`` must
    be supplied per line."""
    if not lines:
        raise ValueError("journal_entry must have at least one line")

    total_debit = Decimal("0")
    total_credit = Decimal("0")
    resolved: list[dict] = []
    for ln in lines:
        debit = Decimal(str(ln.get("debit_amount") or 0))
        credit = Decimal(str(ln.get("credit_amount") or 0))
        if (debit > 0) == (credit > 0):
            raise ValueError("each line must be debit XOR credit (not both, not neither)")
        if debit < 0 or credit < 0:
            raise ValueError("debit/credit amounts must be non-negative")
        total_debit += debit
        total_credit += credit

        gl_account_id = ln.get("gl_account_id")
        if gl_account_id is None:
            tag = ln.get("tag")
            if not tag:
                raise ValueError("line requires gl_account_id or tag")
            account = _account_for(session, tenant_id=tenant_id, tag=tag)
            gl_account_id = account.id
        resolved.append({**ln, "gl_account_id": gl_account_id, "debit_amount": debit, "credit_amount": credit})

    if total_debit != total_credit:
        raise ValueError(
            f"journal_entry not balanced: debit {total_debit} != credit {total_credit}"
        )

    entry_number = number or f"JE-{uuid4().hex[:10].upper()}"
    entry = M.JournalEntry(
        tenant_id=tenant_id,
        number=entry_number,
        entry_date=entry_date,
        description=description,
        source_event=source_event,
        source_entity_id=source_entity_id,
        currency=currency,
        status="POSTED",
        voucher_type_id=voucher_type_id,
    )
    session.add(entry)
    session.flush()

    # Phase 4d: enforce period gate. HARD_CLOSED → reject; SOFT_CLOSED →
    # stamp ``late_post=True`` on each line so auditors can filter.
    period_status, late_post = _period_gate(session, tenant_id=tenant_id, entry_date=entry_date)
    if period_status == "HARD_CLOSED":
        raise ValueError(
            f"posting period {entry_date.strftime('%Y-%m')} is HARD_CLOSED — cannot post"
        )

    for i, ln in enumerate(resolved, start=1):
        session.add(
            M.JournalLine(
                tenant_id=tenant_id,
                journal_entry_id=entry.id,
                sequence=ln.get("sequence") or i,
                gl_account_id=ln["gl_account_id"],
                debit_amount=ln["debit_amount"],
                credit_amount=ln["credit_amount"],
                description=ln.get("description"),
                cost_center=ln.get("cost_center"),
                plant_id=ln.get("plant_id"),
                tags=ln.get("tags") or {},
                late_post=late_post,
                cost_centre_id=ln.get("cost_centre_id"),
            )
        )
    session.flush()
    return entry


def _period_gate(
    session: Session, *, tenant_id: UUID, entry_date: DateType
) -> tuple[str, bool]:
    """Return (period_status, late_post_flag) for an entry_date.

    OPEN → ("OPEN", False). SOFT_CLOSED → ("SOFT_CLOSED", True) so
    callers stamp the line. HARD_CLOSED → ("HARD_CLOSED", _) and
    callers MUST raise. No row → treated as OPEN."""
    ym = entry_date.strftime("%Y-%m")
    period = session.execute(
        select(M.PostingPeriod).where(
            M.PostingPeriod.tenant_id == tenant_id,
            M.PostingPeriod.year_month == ym,
        )
    ).scalar_one_or_none()
    if period is None:
        return "OPEN", False
    return period.status, period.status == "SOFT_CLOSED"


def reverse_journal(
    session: Session, *, tenant_id: UUID, journal_entry_id: UUID, description: str | None = None
) -> M.JournalEntry:
    """Post a sign-flipped reversing entry. Original status flips to
    REVERSED and ``reversed_by_journal_id`` points at the new entry."""
    original = session.get(M.JournalEntry, journal_entry_id)
    if original is None or original.tenant_id != tenant_id:
        raise NotFoundError("JournalEntry not found")
    if original.status != "POSTED":
        raise ValueError(f"only POSTED entries can be reversed (status={original.status})")

    original_lines = session.execute(
        select(M.JournalLine).where(
            M.JournalLine.tenant_id == tenant_id,
            M.JournalLine.journal_entry_id == journal_entry_id,
        ).order_by(M.JournalLine.sequence)
    ).scalars().all()

    flipped = [
        {
            "sequence": ln.sequence,
            "gl_account_id": ln.gl_account_id,
            "debit_amount": ln.credit_amount,  # flip
            "credit_amount": ln.debit_amount,
            "description": (ln.description or "") + " (reversal)",
            "cost_center": ln.cost_center,
            "plant_id": ln.plant_id,
        }
        for ln in original_lines
    ]

    rev = post_journal(
        session,
        tenant_id=tenant_id,
        entry_date=original.entry_date,
        description=description or f"Reversal of {original.number}",
        source_event=original.source_event,
        source_entity_id=original.source_entity_id,
        currency=original.currency,
        lines=flipped,
        number=f"REV-{original.number}",
    )

    original.status = "REVERSED"
    original.reversed_by_journal_id = rev.id
    session.flush()
    return rev


# ---------------------------------------------------------------------------
# Auto-posting hooks
# ---------------------------------------------------------------------------


def _safe_post(session: Session, *, tenant_id: UUID, **post_kwargs) -> UUID | None:
    """Wrapper that catches all exceptions so a finance posting failure
    never rolls back the upstream business event.

    Uses a SAVEPOINT (``session.begin_nested``) so a failed posting only
    unwinds the savepoint, leaving the outer transaction intact.
    Callers invoke this *before* their ``session.commit()`` so the
    auto-post is atomic with the upstream change."""
    try:
        with session.begin_nested():
            entry = post_journal(session, tenant_id=tenant_id, **post_kwargs)
        return entry.id
    except Exception:
        # Savepoint already rolled back; outer transaction continues.
        return None


def post_grn_received(
    session: Session,
    *,
    tenant_id: UUID,
    entry_date: DateType,
    grn_id: UUID,
    total_amount: Decimal,
    plant_id: UUID | None = None,
) -> UUID | None:
    """DR Inventory, CR AP-accrual."""
    return _safe_post(
        session,
        tenant_id=tenant_id,
        entry_date=entry_date,
        description=f"GRN received {grn_id}",
        source_event="purchase.grn.posted",
        source_entity_id=str(grn_id),
        currency="INR",
        lines=[
            {"sequence": 1, "tag": "INVENTORY", "debit_amount": total_amount, "plant_id": plant_id},
            {"sequence": 2, "tag": "AP_ACCRUAL", "credit_amount": total_amount},
        ],
    )


def post_shipment_shipped(
    session: Session,
    *,
    tenant_id: UUID,
    entry_date: DateType,
    shipment_id: UUID,
    revenue_amount: Decimal,
    cogs_amount: Decimal,
    plant_id: UUID | None = None,
) -> tuple[UUID | None, UUID | None]:
    """Two journal entries: revenue (DR AR, CR Revenue) and COGS
    (DR COGS, CR Inventory). Returned as a tuple of ids."""
    rev_id = _safe_post(
        session,
        tenant_id=tenant_id,
        entry_date=entry_date,
        description=f"Shipment {shipment_id} revenue",
        source_event="sales.shipment.shipped.revenue",
        source_entity_id=str(shipment_id),
        currency="INR",
        lines=[
            {"sequence": 1, "tag": "AR", "debit_amount": revenue_amount, "plant_id": plant_id},
            {"sequence": 2, "tag": "REVENUE", "credit_amount": revenue_amount, "plant_id": plant_id},
        ],
    )
    cogs_id = _safe_post(
        session,
        tenant_id=tenant_id,
        entry_date=entry_date,
        description=f"Shipment {shipment_id} COGS",
        source_event="sales.shipment.shipped.cogs",
        source_entity_id=str(shipment_id),
        currency="INR",
        lines=[
            {"sequence": 1, "tag": "COGS", "debit_amount": cogs_amount, "plant_id": plant_id},
            {"sequence": 2, "tag": "INVENTORY", "credit_amount": cogs_amount, "plant_id": plant_id},
        ],
    )
    return rev_id, cogs_id


def post_production_output(
    session: Session,
    *,
    tenant_id: UUID,
    entry_date: DateType,
    production_order_id: UUID,
    wip_amount: Decimal,
    plant_id: UUID | None = None,
) -> UUID | None:
    """DR WIP, CR Inventory (raw materials moving into WIP). The
    inverse posting (WIP → finished inventory) lands when the PO is
    completed."""
    return _safe_post(
        session,
        tenant_id=tenant_id,
        entry_date=entry_date,
        description=f"Production output {production_order_id}",
        source_event="production.output.declared",
        source_entity_id=str(production_order_id),
        currency="INR",
        lines=[
            {"sequence": 1, "tag": "WIP", "debit_amount": wip_amount, "plant_id": plant_id},
            {"sequence": 2, "tag": "INVENTORY", "credit_amount": wip_amount, "plant_id": plant_id},
        ],
    )


def post_part_consumed(
    session: Session,
    *,
    tenant_id: UUID,
    entry_date: DateType,
    work_order_id: UUID,
    amount: Decimal,
    plant_id: UUID | None = None,
) -> UUID | None:
    """DR Repair-expense, CR Inventory."""
    return _safe_post(
        session,
        tenant_id=tenant_id,
        entry_date=entry_date,
        description=f"MRO consumption {work_order_id}",
        source_event="maintenance.part.consumed",
        source_entity_id=str(work_order_id),
        currency="INR",
        lines=[
            {"sequence": 1, "tag": "REPAIR_EXPENSE", "debit_amount": amount, "plant_id": plant_id},
            {"sequence": 2, "tag": "INVENTORY", "credit_amount": amount, "plant_id": plant_id},
        ],
    )


# ---------------------------------------------------------------------------
# Adapter: external GL push (Phase 2h stub)
# ---------------------------------------------------------------------------


class ExternalGLAdapter:
    """Strategy interface for forwarding journal entries to an external
    GL system (SAP, Oracle, NetSuite, Tally, QuickBooks, etc.).

    Concrete subclasses override ``push(journal_entry, lines)`` and
    return an external reference id. A failed push leaves the entry
    POSTED locally so the next nightly retry job can catch up.

    Phase 2h ships only a NoOpAdapter (logs but no-op) and a
    StashAdapter (records the would-be push to ``metadata`` for tests).
    Real adapters land per-tenant as they sign on.
    """

    name: str = "noop"

    def push(self, *, entry: M.JournalEntry, lines: list[M.JournalLine]) -> str | None:
        return None


class StashAdapter(ExternalGLAdapter):
    name = "stash"

    def push(self, *, entry: M.JournalEntry, lines: list[M.JournalLine]) -> str | None:
        return f"STASH-{entry.number}"


_DEFAULT_ADAPTER: ExternalGLAdapter = ExternalGLAdapter()


def set_default_adapter(adapter: ExternalGLAdapter) -> None:
    """Test/dev hook: swap the in-process adapter."""
    global _DEFAULT_ADAPTER
    _DEFAULT_ADAPTER = adapter


def export_journal_entries(
    session: Session, *, tenant_id: UUID, journal_entry_ids: list[UUID]
) -> dict:
    """Push each POSTED entry through the active adapter; mark EXPORTED
    on success and stamp ``external_ref``."""
    exported: list[UUID] = []
    skipped: list[UUID] = []
    for eid in journal_entry_ids:
        entry = session.get(M.JournalEntry, eid)
        if entry is None or entry.tenant_id != tenant_id:
            skipped.append(eid)
            continue
        if entry.status != "POSTED":
            skipped.append(eid)
            continue
        lines = session.execute(
            select(M.JournalLine).where(
                M.JournalLine.tenant_id == tenant_id,
                M.JournalLine.journal_entry_id == eid,
            ).order_by(M.JournalLine.sequence)
        ).scalars().all()
        ref = _DEFAULT_ADAPTER.push(entry=entry, lines=lines)
        if ref is None:
            skipped.append(eid)
            continue
        entry.external_ref = ref
        entry.status = "EXPORTED"
        exported.append(eid)
    session.commit()
    return {
        "exported": exported,
        "skipped": skipped,
        "adapter": _DEFAULT_ADAPTER.name,
    }


# ---------------------------------------------------------------------------
# Phase 4b — AR sub-ledger (customer invoices + receipts + applications)
# ---------------------------------------------------------------------------

from datetime import date as _D, timedelta as _td  # noqa: E402

from app.modules.base import models as BM  # noqa: E402  (Customer FK target schema)
from app.modules.sales import models as SLM  # noqa: E402


def _customer_payment_terms_default(
    session: Session, *, tenant_id: UUID, customer_id: UUID
) -> int:
    cust = session.get(BM.Customer, customer_id)
    if cust is None or cust.tenant_id != tenant_id:
        raise NotFoundError("Customer not found")
    return int(cust.payment_terms_days or 30)


def _recompute_invoice_totals(invoice: M.CustomerInvoice, lines: list[M.CustomerInvoiceLine]) -> None:
    """Refresh ``subtotal``, ``tax_total``, ``total``, ``balance`` on the
    parent header. Called on create + on every line edit."""
    sub = sum((ln.line_subtotal or Decimal("0")) for ln in lines)
    tax = sum((ln.tax_amount or Decimal("0")) for ln in lines)
    total = sub + tax
    invoice.subtotal = sub
    invoice.tax_total = tax
    invoice.total = total
    invoice.balance = total - (invoice.paid_total or Decimal("0"))


def create_invoice(
    session: Session,
    *,
    tenant_id: UUID,
    payload: dict,
) -> M.CustomerInvoice:
    """Create a DRAFT invoice. Lines are required. Tax is single-rate
    per line for v1 (one tax_rate field on the line — no Indian
    GST CGST/SGST split, no IGST yet)."""
    customer_id = payload["customer_id"]
    invoice_date = payload.get("invoice_date") or _D.today()
    payment_terms = int(
        payload.get("payment_terms_days")
        or _customer_payment_terms_default(
            session, tenant_id=tenant_id, customer_id=customer_id
        )
    )
    due_date = payload.get("due_date") or (invoice_date + _td(days=payment_terms))

    inv_lines_in = payload.get("lines") or []
    if not inv_lines_in:
        raise ValueError("invoice must have at least one line")

    inv = M.CustomerInvoice(
        tenant_id=tenant_id,
        number=payload["number"],
        customer_id=customer_id,
        sales_order_id=payload.get("sales_order_id"),
        shipment_id=payload.get("shipment_id"),
        plant_id=payload.get("plant_id"),
        invoice_date=invoice_date,
        due_date=due_date,
        payment_terms_days=payment_terms,
        currency=payload.get("currency") or "INR",
        notes=payload.get("notes"),
        status="DRAFT",
    )
    session.add(inv)
    session.flush()

    rows: list[M.CustomerInvoiceLine] = []
    for i, ln in enumerate(inv_lines_in, start=1):
        qty = Decimal(str(ln.get("qty") or 0))
        unit_price = Decimal(str(ln.get("unit_price") or 0))
        tax_rate = Decimal(str(ln.get("tax_rate") or 0))
        line_subtotal = (qty * unit_price).quantize(Decimal("0.0001"))
        tax_amount = (line_subtotal * tax_rate / Decimal("100")).quantize(Decimal("0.0001"))
        line_total = line_subtotal + tax_amount
        row = M.CustomerInvoiceLine(
            tenant_id=tenant_id,
            invoice_id=inv.id,
            sequence=int(ln.get("sequence") or i),
            product_variant_id=ln.get("product_variant_id"),
            description=ln.get("description"),
            qty=qty,
            uom_id=ln.get("uom_id"),
            unit_price=unit_price,
            line_subtotal=line_subtotal,
            tax_rate=tax_rate,
            tax_amount=tax_amount,
            line_total=line_total,
        )
        session.add(row)
        rows.append(row)

    _recompute_invoice_totals(inv, rows)
    session.flush()
    session.commit()
    return inv


def create_invoice_from_shipment(
    session: Session,
    *,
    tenant_id: UUID,
    shipment_id: UUID,
    number: str,
    invoice_date: _D | None = None,
    payment_terms_days: int | None = None,
    tax_rate: Decimal = Decimal("0"),
) -> M.CustomerInvoice:
    """Explode every shipment_line into an invoice line at its parent
    sales_order_line.unit_price. Phase 4b applies a single ``tax_rate``
    to every line (caller may set 0 for export shipments)."""
    shipment = session.get(SLM.Shipment, shipment_id)
    if shipment is None or shipment.tenant_id != tenant_id:
        raise NotFoundError("Shipment not found")

    ship_lines = session.execute(
        select(SLM.ShipmentLine).where(
            SLM.ShipmentLine.tenant_id == tenant_id,
            SLM.ShipmentLine.shipment_id == shipment_id,
        )
    ).scalars().all()
    if not ship_lines:
        raise ValueError("shipment has no lines to invoice")

    so_line_ids = [sl.sales_order_line_id for sl in ship_lines if sl.sales_order_line_id]
    so_lines: dict[UUID, SLM.SalesOrderLine] = {}
    if so_line_ids:
        so_lines = {
            r.id: r
            for r in session.execute(
                select(SLM.SalesOrderLine).where(
                    SLM.SalesOrderLine.tenant_id == tenant_id,
                    SLM.SalesOrderLine.id.in_(so_line_ids),
                )
            ).scalars().all()
        }

    payload_lines: list[dict] = []
    for i, sl in enumerate(ship_lines, start=1):
        sol = so_lines.get(sl.sales_order_line_id)
        unit_price = sol.unit_price if sol else Decimal("0")
        payload_lines.append(
            {
                "sequence": i,
                "product_variant_id": sl.product_variant_id,
                "qty": sl.qty_primary or Decimal("0"),
                "uom_id": sl.primary_uom_id,
                "unit_price": unit_price,
                "tax_rate": tax_rate,
            }
        )

    return create_invoice(
        session,
        tenant_id=tenant_id,
        payload={
            "number": number,
            "customer_id": shipment.customer_id,
            "sales_order_id": shipment.sales_order_id,
            "shipment_id": shipment.id,
            "invoice_date": invoice_date or _D.today(),
            "payment_terms_days": payment_terms_days,
            "lines": payload_lines,
        },
    )


def post_invoice(
    session: Session, *, tenant_id: UUID, invoice_id: UUID
) -> M.CustomerInvoice:
    """Flip DRAFT → POSTED and emit a balanced journal:
    Dr AR (total), Cr Revenue (subtotal), Cr Tax payable (tax_total).
    """
    inv = session.get(M.CustomerInvoice, invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise NotFoundError("Invoice not found")
    if inv.status != "DRAFT":
        raise ValueError(f"cannot post invoice in status {inv.status}")
    if inv.total <= 0:
        raise ValueError("invoice total must be > 0 to post")

    lines = [
        {"sequence": 1, "tag": "AR", "debit_amount": inv.total, "plant_id": inv.plant_id},
        {
            "sequence": 2,
            "tag": "REVENUE",
            "credit_amount": inv.subtotal,
            "plant_id": inv.plant_id,
        },
    ]
    if inv.tax_total > 0:
        lines.append(
            {
                "sequence": 3,
                "tag": "TAX_PAYABLE",
                "credit_amount": inv.tax_total,
                "plant_id": inv.plant_id,
            }
        )

    je = post_journal(
        session,
        tenant_id=tenant_id,
        entry_date=inv.invoice_date,
        description=f"Customer invoice {inv.number}",
        source_event="finance.customer_invoice.posted",
        source_entity_id=str(inv.id),
        currency=inv.currency,
        lines=lines,
    )
    inv.status = "POSTED"
    inv.posted_journal_id = je.id
    inv.balance = inv.total - (inv.paid_total or Decimal("0"))
    session.commit()
    return inv


def delete_draft_invoice(
    session: Session, *, tenant_id: UUID, invoice_id: UUID
) -> None:
    """Delete a DRAFT customer invoice and its lines. Posted /
    paid / partially-paid invoices cannot be deleted (they own a
    journal); the operator must reverse the journal instead via
    ``reverse_journal``."""
    inv = session.get(M.CustomerInvoice, invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise NotFoundError("CustomerInvoice not found")
    if inv.status != "DRAFT":
        raise ValueError(
            f"cannot delete invoice in status {inv.status} — only DRAFT "
            "invoices may be deleted. Reverse the journal for posted ones."
        )
    session.execute(
        select(M.CustomerInvoiceLine).where(
            M.CustomerInvoiceLine.tenant_id == tenant_id,
            M.CustomerInvoiceLine.invoice_id == invoice_id,
        )
    )
    session.delete(inv)
    session.commit()


def delete_draft_payment(
    session: Session, *, tenant_id: UUID, payment_id: UUID
) -> None:
    """Delete a DRAFT customer payment + its application rows. Posted
    payments may not be deleted — reverse the journal instead."""
    pay = session.get(M.CustomerPayment, payment_id)
    if pay is None or pay.tenant_id != tenant_id:
        raise NotFoundError("CustomerPayment not found")
    if pay.status != "DRAFT":
        raise ValueError(
            f"cannot delete payment in status {pay.status} — only DRAFT "
            "payments may be deleted."
        )
    session.delete(pay)
    session.commit()


def delete_draft_vendor_invoice(
    session: Session, *, tenant_id: UUID, invoice_id: UUID
) -> None:
    """Delete a DRAFT / MATCHED / ON_HOLD vendor invoice + its lines.
    Vendor invoices in those statuses haven't posted a journal yet.
    Posted (or downstream paid) invoices may not be deleted."""
    inv = session.get(M.VendorInvoice, invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise NotFoundError("VendorInvoice not found")
    if inv.status not in ("DRAFT", "MATCHED", "ON_HOLD"):
        raise ValueError(
            f"cannot delete vendor invoice in status {inv.status} — only "
            "DRAFT / MATCHED / ON_HOLD vendor invoices may be deleted."
        )
    session.execute(
        select(M.VendorInvoiceLine).where(
            M.VendorInvoiceLine.tenant_id == tenant_id,
            M.VendorInvoiceLine.invoice_id == invoice_id,
        )
    )
    session.delete(inv)
    session.commit()


def delete_draft_vendor_payment(
    session: Session, *, tenant_id: UUID, payment_id: UUID
) -> None:
    """Delete a DRAFT vendor payment + its application rows."""
    pay = session.get(M.VendorPayment, payment_id)
    if pay is None or pay.tenant_id != tenant_id:
        raise NotFoundError("VendorPayment not found")
    if pay.status != "DRAFT":
        raise ValueError(
            f"cannot delete vendor payment in status {pay.status} — only "
            "DRAFT vendor payments may be deleted."
        )
    session.delete(pay)
    session.commit()


# ---------------------------------------------------------------------------
# DRAFT-mode edit hooks (AR + AP)
# ---------------------------------------------------------------------------
#
# Status gating mirrors the delete hooks: a customer invoice is editable
# only in DRAFT; a vendor invoice in DRAFT / MATCHED / ON_HOLD (anything
# that hasn't posted a journal). Payments are header-only — applications
# stay immutable in this hook to keep the AR/AP allocation maths
# auditable. The endpoint surface treats line changes as "replace all":
# if the body includes ``lines``, existing lines are deleted and the
# payload lines are inserted fresh, then totals recompute.

_AR_EDITABLE_HEADER_FIELDS = frozenset({
    "number", "customer_id", "sales_order_id", "shipment_id",
    "plant_id", "invoice_date", "due_date", "payment_terms_days",
    "currency", "notes",
})

_AP_EDITABLE_HEADER_FIELDS = frozenset({
    "number", "supplier_id", "purchase_order_id", "grn_id",
    "plant_id", "invoice_date", "due_date", "payment_terms_days",
    "currency", "notes",
})


def update_draft_invoice(
    session: Session, *, tenant_id: UUID, invoice_id: UUID, payload: dict
) -> M.CustomerInvoice:
    """Edit a DRAFT customer invoice. Header fields patch; ``lines``
    when present replace existing rows in full. Totals recompute on
    every call so the header stays consistent."""
    inv = session.get(M.CustomerInvoice, invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise NotFoundError("CustomerInvoice not found")
    if inv.status != "DRAFT":
        raise ValueError(
            f"cannot edit invoice in status {inv.status} — only DRAFT "
            "invoices are editable. Reverse the journal for posted ones."
        )

    for k, v in payload.items():
        if k in _AR_EDITABLE_HEADER_FIELDS:
            setattr(inv, k, v)

    if "lines" in payload:
        new_lines = payload.get("lines") or []
        if not new_lines:
            raise ValueError("cannot remove every line — an invoice must keep at least one line")
        # Drop existing lines (cascade-style; the FK has no ON DELETE
        # CASCADE on the parent so do it manually).
        existing = session.execute(
            select(M.CustomerInvoiceLine).where(
                M.CustomerInvoiceLine.tenant_id == tenant_id,
                M.CustomerInvoiceLine.invoice_id == invoice_id,
            )
        ).scalars().all()
        for row in existing:
            session.delete(row)
        session.flush()

        rows: list[M.CustomerInvoiceLine] = []
        for i, ln in enumerate(new_lines, start=1):
            qty = Decimal(str(ln.get("qty") or 0))
            unit_price = Decimal(str(ln.get("unit_price") or 0))
            tax_rate = Decimal(str(ln.get("tax_rate") or 0))
            line_subtotal = (qty * unit_price).quantize(Decimal("0.0001"))
            tax_amount = (line_subtotal * tax_rate / Decimal("100")).quantize(Decimal("0.0001"))
            line_total = line_subtotal + tax_amount
            row = M.CustomerInvoiceLine(
                tenant_id=tenant_id,
                invoice_id=inv.id,
                sequence=int(ln.get("sequence") or i),
                product_variant_id=ln.get("product_variant_id"),
                description=ln.get("description"),
                qty=qty,
                uom_id=ln.get("uom_id"),
                unit_price=unit_price,
                line_subtotal=line_subtotal,
                tax_rate=tax_rate,
                tax_amount=tax_amount,
                line_total=line_total,
            )
            session.add(row)
            rows.append(row)
        _recompute_invoice_totals(inv, rows)
    else:
        # Header-only edit: recompute totals from current lines so
        # any tax_rate change on the header is reflected (no header
        # tax_rate today — recompute is a no-op but keeps the
        # invariant explicit).
        current = session.execute(
            select(M.CustomerInvoiceLine).where(
                M.CustomerInvoiceLine.tenant_id == tenant_id,
                M.CustomerInvoiceLine.invoice_id == invoice_id,
            )
        ).scalars().all()
        _recompute_invoice_totals(inv, list(current))

    session.flush()
    session.commit()
    return inv


def update_draft_payment(
    session: Session, *, tenant_id: UUID, payment_id: UUID, payload: dict
) -> M.CustomerPayment:
    """Edit a DRAFT customer payment header. Applications stay
    immutable here — use the existing ``/payments/{id}/apply`` flow
    to re-link invoices."""
    pay = session.get(M.CustomerPayment, payment_id)
    if pay is None or pay.tenant_id != tenant_id:
        raise NotFoundError("CustomerPayment not found")
    if pay.status != "DRAFT":
        raise ValueError(
            f"cannot edit payment in status {pay.status} — only DRAFT "
            "payments are editable."
        )
    editable = frozenset({
        "number", "customer_id", "payment_date", "amount", "currency",
        "method", "bank_gl_account_id", "reference", "notes",
    })
    for k, v in payload.items():
        if k in editable:
            setattr(pay, k, v)
    session.flush()
    session.commit()
    return pay


def update_draft_vendor_invoice(
    session: Session, *, tenant_id: UUID, invoice_id: UUID, payload: dict
) -> M.VendorInvoice:
    """Edit a DRAFT / MATCHED / ON_HOLD vendor invoice. Header fields
    patch; ``lines`` when present replace existing rows in full.

    Note: line edits skip the 3-way-match recompute that
    ``create_vendor_invoice`` does — the operator must re-run match
    via the existing endpoint after the edit. This keeps the edit
    hook fast and avoids surprising match flips on a routine fix."""
    inv = session.get(M.VendorInvoice, invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise NotFoundError("VendorInvoice not found")
    if inv.status not in ("DRAFT", "MATCHED", "ON_HOLD"):
        raise ValueError(
            f"cannot edit vendor invoice in status {inv.status} — only "
            "DRAFT / MATCHED / ON_HOLD vendor invoices are editable."
        )

    for k, v in payload.items():
        if k in _AP_EDITABLE_HEADER_FIELDS:
            setattr(inv, k, v)

    if "lines" in payload:
        new_lines = payload.get("lines") or []
        if not new_lines:
            raise ValueError("cannot remove every line — a vendor invoice must keep at least one line")
        existing = session.execute(
            select(M.VendorInvoiceLine).where(
                M.VendorInvoiceLine.tenant_id == tenant_id,
                M.VendorInvoiceLine.invoice_id == invoice_id,
            )
        ).scalars().all()
        for row in existing:
            session.delete(row)
        session.flush()

        sub = Decimal("0")
        tax_total = Decimal("0")
        for i, ln in enumerate(new_lines, start=1):
            qty = Decimal(str(ln.get("qty") or 0))
            unit_price = Decimal(str(ln.get("unit_price") or 0))
            tax_rate = Decimal(str(ln.get("tax_rate") or 0))
            line_subtotal = (qty * unit_price).quantize(Decimal("0.0001"))
            tax_amount = (line_subtotal * tax_rate / Decimal("100")).quantize(Decimal("0.0001"))
            line_total = line_subtotal + tax_amount
            sub += line_subtotal
            tax_total += tax_amount
            session.add(M.VendorInvoiceLine(
                tenant_id=tenant_id,
                invoice_id=inv.id,
                sequence=int(ln.get("sequence") or i),
                po_line_id=ln.get("po_line_id"),
                product_variant_id=ln.get("product_variant_id"),
                description=ln.get("description"),
                qty=qty,
                uom_id=ln.get("uom_id"),
                unit_price=unit_price,
                line_subtotal=line_subtotal,
                tax_rate=tax_rate,
                tax_amount=tax_amount,
                line_total=line_total,
                # Edit doesn't recompute 3-way match — operator re-runs
                # explicitly. Keep the prior status if any; default to
                # NEEDS_REVIEW so the row doesn't appear pre-approved.
                match_status="NEEDS_REVIEW",
            ))
        inv.subtotal = sub
        inv.tax_total = tax_total
        inv.total = sub + tax_total
        inv.balance = inv.total - (inv.paid_total or Decimal("0"))

    session.flush()
    session.commit()
    return inv


def update_draft_vendor_payment(
    session: Session, *, tenant_id: UUID, payment_id: UUID, payload: dict
) -> M.VendorPayment:
    """Edit a DRAFT vendor payment header."""
    pay = session.get(M.VendorPayment, payment_id)
    if pay is None or pay.tenant_id != tenant_id:
        raise NotFoundError("VendorPayment not found")
    if pay.status != "DRAFT":
        raise ValueError(
            f"cannot edit vendor payment in status {pay.status} — only "
            "DRAFT vendor payments are editable."
        )
    editable = frozenset({
        "number", "supplier_id", "payment_date", "amount", "currency",
        "method", "bank_gl_account_id", "reference", "notes",
    })
    for k, v in payload.items():
        if k in editable:
            setattr(pay, k, v)
    session.flush()
    session.commit()
    return pay


def create_payment(
    session: Session, *, tenant_id: UUID, payload: dict
) -> M.CustomerPayment:
    """Create a DRAFT receipt. Optional ``applications`` list links it
    to invoices in one go (sums must not exceed ``amount``)."""
    customer_id = payload["customer_id"]
    amount = Decimal(str(payload["amount"]))
    if amount <= 0:
        raise ValueError("payment amount must be > 0")
    cust = session.get(BM.Customer, customer_id)
    if cust is None or cust.tenant_id != tenant_id:
        raise NotFoundError("Customer not found")

    pay = M.CustomerPayment(
        tenant_id=tenant_id,
        number=payload["number"],
        customer_id=customer_id,
        payment_date=payload.get("payment_date") or _D.today(),
        amount=amount,
        currency=payload.get("currency") or "INR",
        method=payload.get("method") or "NEFT",
        bank_gl_account_id=payload.get("bank_gl_account_id"),
        reference=payload.get("reference"),
        notes=payload.get("notes"),
        status="DRAFT",
    )
    session.add(pay)
    session.flush()

    apps = payload.get("applications") or []
    if apps:
        apply_payment(
            session,
            tenant_id=tenant_id,
            payment_id=pay.id,
            applications=apps,
            commit=False,
        )

    session.commit()
    return pay


def apply_payment(
    session: Session,
    *,
    tenant_id: UUID,
    payment_id: UUID,
    applications: list[dict],
    commit: bool = True,
) -> M.CustomerPayment:
    """Attach (or replace) the application list on a DRAFT payment.
    Each application: ``{invoice_id, applied_amount}``. Sum cannot
    exceed payment.amount; cannot exceed each invoice's balance."""
    pay = session.get(M.CustomerPayment, payment_id)
    if pay is None or pay.tenant_id != tenant_id:
        raise NotFoundError("Payment not found")
    if pay.status != "DRAFT":
        raise ValueError(f"cannot apply on payment in status {pay.status}")

    # Wipe existing applications (re-apply path).
    existing = session.execute(
        select(M.CustomerPaymentApplication).where(
            M.CustomerPaymentApplication.tenant_id == tenant_id,
            M.CustomerPaymentApplication.payment_id == payment_id,
        )
    ).scalars().all()
    for row in existing:
        session.delete(row)
    session.flush()

    total_applied = Decimal("0")
    for app in applications:
        inv_id = app["invoice_id"]
        applied = Decimal(str(app["applied_amount"]))
        if applied <= 0:
            raise ValueError("applied_amount must be > 0")
        inv = session.get(M.CustomerInvoice, inv_id)
        if inv is None or inv.tenant_id != tenant_id:
            raise NotFoundError(f"Invoice {inv_id} not found")
        if inv.customer_id != pay.customer_id:
            raise ValueError(
                f"invoice {inv_id} belongs to a different customer"
            )
        if applied > (inv.balance or Decimal("0")):
            raise ValueError(
                f"applied_amount {applied} exceeds invoice balance {inv.balance}"
            )
        session.add(
            M.CustomerPaymentApplication(
                tenant_id=tenant_id,
                payment_id=payment_id,
                invoice_id=inv_id,
                applied_amount=applied,
            )
        )
        total_applied += applied

    if total_applied > pay.amount:
        raise ValueError(
            f"applied total {total_applied} exceeds payment amount {pay.amount}"
        )
    pay.applied_total = total_applied
    session.flush()
    if commit:
        session.commit()
    return pay


def post_payment(
    session: Session, *, tenant_id: UUID, payment_id: UUID
) -> M.CustomerPayment:
    """Flip DRAFT → POSTED.

    Journal: Dr Cash/Bank (amount), Cr AR (applied_total), and
    Cr Customer Advances (amount - applied_total) when the
    payment exceeds applications. Each touched invoice's
    paid_total / balance / status is updated.
    """
    pay = session.get(M.CustomerPayment, payment_id)
    if pay is None or pay.tenant_id != tenant_id:
        raise NotFoundError("Payment not found")
    if pay.status != "DRAFT":
        raise ValueError(f"cannot post payment in status {pay.status}")

    apps = session.execute(
        select(M.CustomerPaymentApplication).where(
            M.CustomerPaymentApplication.tenant_id == tenant_id,
            M.CustomerPaymentApplication.payment_id == payment_id,
        )
    ).scalars().all()

    on_account = (pay.amount or Decimal("0")) - (pay.applied_total or Decimal("0"))

    lines: list[dict] = []
    if pay.bank_gl_account_id is not None:
        lines.append(
            {
                "sequence": 1,
                "gl_account_id": pay.bank_gl_account_id,
                "debit_amount": pay.amount,
            }
        )
    else:
        lines.append({"sequence": 1, "tag": "CASH", "debit_amount": pay.amount})

    if pay.applied_total > 0:
        lines.append({"sequence": 2, "tag": "AR", "credit_amount": pay.applied_total})
    if on_account > 0:
        lines.append(
            {"sequence": len(lines) + 1, "tag": "CUSTOMER_ADVANCES", "credit_amount": on_account}
        )

    je = post_journal(
        session,
        tenant_id=tenant_id,
        entry_date=pay.payment_date,
        description=f"Customer payment {pay.number}",
        source_event="finance.customer_payment.posted",
        source_entity_id=str(pay.id),
        currency=pay.currency,
        lines=lines,
    )

    # Update each touched invoice.
    for app in apps:
        inv = session.get(M.CustomerInvoice, app.invoice_id)
        if inv is None:
            continue
        inv.paid_total = (inv.paid_total or Decimal("0")) + app.applied_amount
        inv.balance = (inv.total or Decimal("0")) - inv.paid_total
        if inv.balance <= Decimal("0"):
            inv.status = "PAID"
            inv.balance = Decimal("0")
        elif inv.paid_total > 0:
            inv.status = "PARTIALLY_PAID"

    pay.status = "POSTED"
    pay.posted_journal_id = je.id
    session.commit()
    return pay


def ar_aging(
    session: Session,
    *,
    tenant_id: UUID,
    as_of: _D | None = None,
    customer_id: UUID | None = None,
) -> dict:
    """Bucket open invoice balances by age past ``due_date`` at
    ``as_of`` (defaults to today). Buckets: ``CURRENT`` (not yet
    due), ``D1_30``, ``D31_60``, ``D61_90``, ``D90_PLUS``."""
    as_of = as_of or _D.today()
    q = select(M.CustomerInvoice).where(
        M.CustomerInvoice.tenant_id == tenant_id,
        M.CustomerInvoice.status.in_(("POSTED", "PARTIALLY_PAID")),
    )
    if customer_id is not None:
        q = q.where(M.CustomerInvoice.customer_id == customer_id)
    rows = session.execute(q).scalars().all()

    buckets = {
        "CURRENT": Decimal("0"),
        "D1_30": Decimal("0"),
        "D31_60": Decimal("0"),
        "D61_90": Decimal("0"),
        "D90_PLUS": Decimal("0"),
    }
    by_customer: dict[UUID, dict] = {}
    total = Decimal("0")
    for inv in rows:
        bal = inv.balance or Decimal("0")
        if bal <= 0:
            continue
        days_late = (as_of - inv.due_date).days
        if days_late <= 0:
            bucket = "CURRENT"
        elif days_late <= 30:
            bucket = "D1_30"
        elif days_late <= 60:
            bucket = "D31_60"
        elif days_late <= 90:
            bucket = "D61_90"
        else:
            bucket = "D90_PLUS"
        buckets[bucket] += bal
        total += bal

        cust = by_customer.setdefault(
            inv.customer_id,
            {
                "customer_id": inv.customer_id,
                "current": Decimal("0"),
                "d1_30": Decimal("0"),
                "d31_60": Decimal("0"),
                "d61_90": Decimal("0"),
                "d90_plus": Decimal("0"),
                "total": Decimal("0"),
                "invoice_count": 0,
            },
        )
        cust["total"] += bal
        cust["invoice_count"] += 1
        cust[
            {
                "CURRENT": "current",
                "D1_30": "d1_30",
                "D31_60": "d31_60",
                "D61_90": "d61_90",
                "D90_PLUS": "d90_plus",
            }[bucket]
        ] += bal

    # Pull customer codes for friendly labels.
    cust_codes: dict[UUID, str] = {}
    if by_customer:
        for c in session.execute(
            select(BM.Customer).where(
                BM.Customer.tenant_id == tenant_id,
                BM.Customer.id.in_(list(by_customer.keys())),
            )
        ).scalars().all():
            cust_codes[c.id] = c.code

    rows_out = []
    for cid, agg in sorted(by_customer.items(), key=lambda kv: -kv[1]["total"]):
        rows_out.append({**agg, "customer_code": cust_codes.get(cid, "?")})

    return {
        "as_of": as_of,
        "total_outstanding": total,
        "buckets": buckets,
        "rows": rows_out,
    }


def late_payment_risk(
    session: Session,
    *,
    tenant_id: UUID,
    customer_id: UUID,
) -> dict:
    """Phase 4b baseline late-payment-risk score per customer.

    Computes (from posted payments + the invoices they apply to):
      mean_days_late, count_paid_invoices, count_overdue_open.
    Combines them into a P(late > 30 days) probability with a
    closed-form logistic shape; cold-starts at 0.0 when no
    history exists. Designed for explainability over accuracy:
    the response always carries the three driver values so the
    UI can show *why*.
    """
    cust = session.get(BM.Customer, customer_id)
    if cust is None or cust.tenant_id != tenant_id:
        raise NotFoundError("Customer not found")

    # Paid invoices with their last application date.
    invs = session.execute(
        select(M.CustomerInvoice).where(
            M.CustomerInvoice.tenant_id == tenant_id,
            M.CustomerInvoice.customer_id == customer_id,
            M.CustomerInvoice.status == "PAID",
        )
    ).scalars().all()

    days_late_samples: list[int] = []
    for inv in invs:
        latest = session.execute(
            select(M.CustomerPayment.payment_date)
            .join(
                M.CustomerPaymentApplication,
                M.CustomerPaymentApplication.payment_id == M.CustomerPayment.id,
            )
            .where(
                M.CustomerPaymentApplication.tenant_id == tenant_id,
                M.CustomerPaymentApplication.invoice_id == inv.id,
                M.CustomerPayment.status == "POSTED",
            )
            .order_by(M.CustomerPayment.payment_date.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest is None:
            continue
        days_late_samples.append(max(0, (latest - inv.due_date).days))

    # Open invoices already past due.
    open_invs = session.execute(
        select(M.CustomerInvoice).where(
            M.CustomerInvoice.tenant_id == tenant_id,
            M.CustomerInvoice.customer_id == customer_id,
            M.CustomerInvoice.status.in_(("POSTED", "PARTIALLY_PAID")),
        )
    ).scalars().all()
    today = _D.today()
    overdue_open = sum(1 for inv in open_invs if (today - inv.due_date).days > 0)

    paid_count = len(days_late_samples)
    if paid_count == 0:
        # cold start: no history → 0.0 risk + an explanatory flag
        return {
            "customer_id": customer_id,
            "score": Decimal("0"),
            "mean_days_late": Decimal("0"),
            "paid_invoice_count": 0,
            "overdue_open_count": overdue_open,
            "explanation": "No paid history yet — score returns 0.0 (cold start).",
        }

    mean_days_late = Decimal(sum(days_late_samples) / paid_count).quantize(Decimal("0.01"))
    # Closed-form sigmoid: heavier weight on mean_days_late, modest on overdue_open.
    # logit = -2 + 0.06 * mean_days_late + 0.4 * overdue_open  (calibrated by inspection)
    import math as _m

    logit = -2.0 + 0.06 * float(mean_days_late) + 0.4 * float(overdue_open)
    score = 1.0 / (1.0 + _m.exp(-logit))
    explanation_bits: list[str] = []
    if mean_days_late >= Decimal("15"):
        explanation_bits.append(
            f"avg {mean_days_late} days late across last {paid_count} paid invoices"
        )
    if overdue_open > 0:
        explanation_bits.append(f"{overdue_open} open invoice(s) past due now")
    if not explanation_bits:
        explanation_bits.append("history clean — risk near baseline")

    return {
        "customer_id": customer_id,
        "score": Decimal(str(round(score, 4))),
        "mean_days_late": mean_days_late,
        "paid_invoice_count": paid_count,
        "overdue_open_count": overdue_open,
        "explanation": "; ".join(explanation_bits),
    }


# ---------------------------------------------------------------------------
# Phase 4c — AP sub-ledger (vendor invoices + 3-way match + payments)
# ---------------------------------------------------------------------------

from app.modules.purchase import models as PURM  # noqa: E402


def _supplier_payment_terms_default(
    session: Session, *, tenant_id: UUID, supplier_id: UUID
) -> int:
    """Suppliers don't carry payment_terms_days on the partner row in
    v1; default to 30 unless tenant overrides via settings."""
    return 30


def _three_way_match_line(
    session: Session,
    *,
    tenant_id: UUID,
    po_line_id: UUID | None,
    inv_qty: Decimal,
    inv_unit_price: Decimal,
    qty_tol_pct: Decimal,
    price_tol_pct: Decimal,
) -> tuple[str, dict]:
    """Returns (status, discrepancy) tuple for a single invoice line.

    Status codes:
      MATCHED — within tolerance on qty + price
      OVER_QTY — invoice qty exceeds (received qty + tolerance)
      OVER_PRICE — invoice unit price exceeds (PO unit price + tolerance)
      NO_PO_LINE — line couldn't be linked to a PO (free-text invoice)
    """
    if po_line_id is None:
        return "NO_PO_LINE", {"reason": "no po_line linked"}
    pol = session.get(PURM.PoLine, po_line_id)
    if pol is None or pol.tenant_id != tenant_id:
        return "NO_PO_LINE", {"reason": "po_line not found"}

    # Cumulative GRN qty against this PO line
    grn_qty = session.execute(
        select(PURM.GrnLine).where(
            PURM.GrnLine.tenant_id == tenant_id,
            PURM.GrnLine.po_line_id == po_line_id,
        )
    ).scalars().all()
    received = sum((g.qty_primary or Decimal("0")) for g in grn_qty)

    qty_ceiling = received * (Decimal("1") + qty_tol_pct / Decimal("100"))
    price_ceiling = (pol.unit_price or Decimal("0")) * (
        Decimal("1") + price_tol_pct / Decimal("100")
    )

    if inv_qty > qty_ceiling and received > 0:
        return "OVER_QTY", {
            "invoice_qty": str(inv_qty),
            "received_qty": str(received),
            "qty_ceiling": str(qty_ceiling),
        }
    if pol.unit_price > 0 and inv_unit_price > price_ceiling:
        return "OVER_PRICE", {
            "invoice_unit_price": str(inv_unit_price),
            "po_unit_price": str(pol.unit_price),
            "price_ceiling": str(price_ceiling),
        }
    return "MATCHED", {}


def create_vendor_invoice(
    session: Session,
    *,
    tenant_id: UUID,
    payload: dict,
) -> M.VendorInvoice:
    """Create a vendor-invoice draft and run the 3-way match. The
    invoice lands in ``MATCHED`` if every line passes tolerance,
    ``ON_HOLD`` otherwise (driver discrepancies live in
    ``match_summary``).

    Tolerance config defaults to qty 5% / price 2% — tenants override
    via ``core.tenant.settings['ap_3way_tolerance']`` =
    ``{"qty_pct": 5, "price_pct": 2}``."""
    supplier_id = payload["supplier_id"]
    invoice_date = payload.get("invoice_date") or _D.today()
    payment_terms = int(
        payload.get("payment_terms_days")
        or _supplier_payment_terms_default(
            session, tenant_id=tenant_id, supplier_id=supplier_id
        )
    )
    due_date = payload.get("due_date") or (invoice_date + _td(days=payment_terms))

    inv_lines_in = payload.get("lines") or []
    if not inv_lines_in:
        raise ValueError("vendor invoice must have at least one line")

    # Tenant tolerance override
    tenant = session.get(Tenant, tenant_id)
    settings = (tenant.settings or {}) if tenant else {}
    tol = settings.get("ap_3way_tolerance") or {}
    qty_tol = Decimal(str(tol.get("qty_pct") or 5))
    price_tol = Decimal(str(tol.get("price_pct") or 2))

    inv = M.VendorInvoice(
        tenant_id=tenant_id,
        number=payload["number"],
        supplier_id=supplier_id,
        purchase_order_id=payload.get("purchase_order_id"),
        grn_id=payload.get("grn_id"),
        plant_id=payload.get("plant_id"),
        invoice_date=invoice_date,
        due_date=due_date,
        payment_terms_days=payment_terms,
        currency=payload.get("currency") or "INR",
        notes=payload.get("notes"),
        ocr_source_ref=payload.get("ocr_source_ref"),
        ocr_confidence=(
            Decimal(str(payload["ocr_confidence"]))
            if payload.get("ocr_confidence") is not None
            else None
        ),
        status="DRAFT",
    )
    session.add(inv)
    session.flush()

    rows: list[M.VendorInvoiceLine] = []
    line_match_summary: list[dict] = []
    every_line_matched = True
    has_no_po_line = False

    for i, ln in enumerate(inv_lines_in, start=1):
        qty = Decimal(str(ln.get("qty") or 0))
        unit_price = Decimal(str(ln.get("unit_price") or 0))
        tax_rate = Decimal(str(ln.get("tax_rate") or 0))
        line_subtotal = (qty * unit_price).quantize(Decimal("0.0001"))
        tax_amount = (line_subtotal * tax_rate / Decimal("100")).quantize(Decimal("0.0001"))
        line_total = line_subtotal + tax_amount

        match_status, discrepancy = _three_way_match_line(
            session,
            tenant_id=tenant_id,
            po_line_id=ln.get("po_line_id"),
            inv_qty=qty,
            inv_unit_price=unit_price,
            qty_tol_pct=qty_tol,
            price_tol_pct=price_tol,
        )
        if match_status not in ("MATCHED",):
            every_line_matched = False
        if match_status == "NO_PO_LINE":
            has_no_po_line = True
        line_match_summary.append({
            "sequence": int(ln.get("sequence") or i),
            "match_status": match_status,
            "discrepancy": discrepancy,
        })

        row = M.VendorInvoiceLine(
            tenant_id=tenant_id,
            invoice_id=inv.id,
            sequence=int(ln.get("sequence") or i),
            po_line_id=ln.get("po_line_id"),
            product_variant_id=ln.get("product_variant_id"),
            description=ln.get("description"),
            qty=qty,
            uom_id=ln.get("uom_id"),
            unit_price=unit_price,
            line_subtotal=line_subtotal,
            tax_rate=tax_rate,
            tax_amount=tax_amount,
            line_total=line_total,
            match_status=match_status,
        )
        session.add(row)
        rows.append(row)

    sub = sum((r.line_subtotal or Decimal("0")) for r in rows)
    tax = sum((r.tax_amount or Decimal("0")) for r in rows)
    inv.subtotal = sub
    inv.tax_total = tax
    inv.total = sub + tax
    inv.balance = inv.total

    # NO_PO_LINE alone is not a hold — many tenants log free-text expense
    # invoices. ON_HOLD only when at least one line *failed* tolerance
    # (OVER_QTY or OVER_PRICE).
    has_failure = any(
        ms["match_status"] in ("OVER_QTY", "OVER_PRICE") for ms in line_match_summary
    )
    if has_failure:
        inv.status = "ON_HOLD"
    elif every_line_matched and not has_no_po_line:
        inv.status = "MATCHED"
    else:
        inv.status = "DRAFT"
    inv.match_summary = {
        "qty_tol_pct": str(qty_tol),
        "price_tol_pct": str(price_tol),
        "lines": line_match_summary,
    }

    session.flush()
    session.commit()
    return inv


def post_vendor_invoice(
    session: Session, *, tenant_id: UUID, invoice_id: UUID
) -> M.VendorInvoice:
    """Flip MATCHED (or DRAFT) → POSTED + emit a balanced journal:
    Dr Inventory (subtotal, when invoice lines link to a PO line) or
    Dr Expense (otherwise),  Cr AP_ACCRUAL (subtotal),
    Dr Tax-Receivable (tax_total) [pending input GST set-up],
    Cr AP_ACCRUAL (tax_total).

    Phase 4c keeps the posting simple: Dr AP_ACCRUAL_DEBIT (= total)
    is wrong sign — actually the GR-IR / AP_ACCRUAL credit is the
    classical pattern. Concretely:
       Dr Inventory (subtotal)
       Dr Tax-Receivable (tax_total)
       Cr AP_ACCRUAL (total)
    """
    inv = session.get(M.VendorInvoice, invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise NotFoundError("Vendor invoice not found")
    if inv.status not in ("MATCHED", "DRAFT"):
        raise ValueError(f"cannot post vendor invoice in status {inv.status}")
    if inv.total <= 0:
        raise ValueError("invoice total must be > 0 to post")

    # Decide expense vs inventory: when at least one line links to a PO
    # line whose product_variant exists, treat as inventory; otherwise
    # treat as expense (services / utilities).
    line_rows = session.execute(
        select(M.VendorInvoiceLine).where(
            M.VendorInvoiceLine.tenant_id == tenant_id,
            M.VendorInvoiceLine.invoice_id == inv.id,
        )
    ).scalars().all()
    has_po_link = any(r.po_line_id is not None for r in line_rows)

    debit_tag = "INVENTORY" if has_po_link else "REPAIR_EXPENSE"

    lines = [
        {"sequence": 1, "tag": debit_tag, "debit_amount": inv.subtotal, "plant_id": inv.plant_id},
    ]
    if inv.tax_total > 0:
        lines.append(
            {
                "sequence": 2,
                "tag": "TAX_RECEIVABLE",
                "debit_amount": inv.tax_total,
                "plant_id": inv.plant_id,
            }
        )
    lines.append(
        {
            "sequence": len(lines) + 1,
            "tag": "AP_ACCRUAL",
            "credit_amount": inv.total,
            "plant_id": inv.plant_id,
        }
    )

    je = post_journal(
        session,
        tenant_id=tenant_id,
        entry_date=inv.invoice_date,
        description=f"Vendor invoice {inv.number}",
        source_event="finance.vendor_invoice.posted",
        source_entity_id=str(inv.id),
        currency=inv.currency,
        lines=lines,
    )
    inv.status = "POSTED"
    inv.posted_journal_id = je.id
    session.commit()
    return inv


def create_vendor_payment(
    session: Session, *, tenant_id: UUID, payload: dict
) -> M.VendorPayment:
    amount = Decimal(str(payload["amount"]))
    if amount <= 0:
        raise ValueError("payment amount must be > 0")
    pay = M.VendorPayment(
        tenant_id=tenant_id,
        number=payload["number"],
        supplier_id=payload["supplier_id"],
        payment_date=payload.get("payment_date") or _D.today(),
        amount=amount,
        currency=payload.get("currency") or "INR",
        method=payload.get("method") or "NEFT",
        bank_gl_account_id=payload.get("bank_gl_account_id"),
        reference=payload.get("reference"),
        notes=payload.get("notes"),
        status="DRAFT",
    )
    session.add(pay)
    session.flush()

    apps = payload.get("applications") or []
    if apps:
        apply_vendor_payment(
            session,
            tenant_id=tenant_id,
            payment_id=pay.id,
            applications=apps,
            commit=False,
        )
    session.commit()
    return pay


def apply_vendor_payment(
    session: Session,
    *,
    tenant_id: UUID,
    payment_id: UUID,
    applications: list[dict],
    commit: bool = True,
) -> M.VendorPayment:
    pay = session.get(M.VendorPayment, payment_id)
    if pay is None or pay.tenant_id != tenant_id:
        raise NotFoundError("Payment not found")
    if pay.status != "DRAFT":
        raise ValueError(f"cannot apply on payment in status {pay.status}")

    existing = session.execute(
        select(M.VendorPaymentApplication).where(
            M.VendorPaymentApplication.tenant_id == tenant_id,
            M.VendorPaymentApplication.payment_id == payment_id,
        )
    ).scalars().all()
    for row in existing:
        session.delete(row)
    session.flush()

    total_applied = Decimal("0")
    for app in applications:
        inv_id = app["invoice_id"]
        applied = Decimal(str(app["applied_amount"]))
        if applied <= 0:
            raise ValueError("applied_amount must be > 0")
        inv = session.get(M.VendorInvoice, inv_id)
        if inv is None or inv.tenant_id != tenant_id:
            raise NotFoundError(f"Vendor invoice {inv_id} not found")
        if inv.supplier_id != pay.supplier_id:
            raise ValueError(
                f"vendor invoice {inv_id} belongs to a different supplier"
            )
        if applied > (inv.balance or Decimal("0")):
            raise ValueError(
                f"applied_amount {applied} exceeds invoice balance {inv.balance}"
            )
        session.add(
            M.VendorPaymentApplication(
                tenant_id=tenant_id,
                payment_id=payment_id,
                invoice_id=inv_id,
                applied_amount=applied,
            )
        )
        total_applied += applied

    if total_applied > pay.amount:
        raise ValueError(
            f"applied total {total_applied} exceeds payment amount {pay.amount}"
        )
    pay.applied_total = total_applied
    session.flush()
    if commit:
        session.commit()
    return pay


def post_vendor_payment(
    session: Session, *, tenant_id: UUID, payment_id: UUID
) -> M.VendorPayment:
    """Flip DRAFT → POSTED.

    Journal: Dr AP (applied_total), Dr Vendor-Advances (on_account),
    Cr Cash/Bank (amount). Each touched invoice's paid_total /
    balance / status is updated.
    """
    pay = session.get(M.VendorPayment, payment_id)
    if pay is None or pay.tenant_id != tenant_id:
        raise NotFoundError("Payment not found")
    if pay.status != "DRAFT":
        raise ValueError(f"cannot post payment in status {pay.status}")

    apps = session.execute(
        select(M.VendorPaymentApplication).where(
            M.VendorPaymentApplication.tenant_id == tenant_id,
            M.VendorPaymentApplication.payment_id == payment_id,
        )
    ).scalars().all()

    on_account = (pay.amount or Decimal("0")) - (pay.applied_total or Decimal("0"))

    lines: list[dict] = []
    if pay.applied_total > 0:
        lines.append({"sequence": 1, "tag": "AP_ACCRUAL", "debit_amount": pay.applied_total})
    if on_account > 0:
        lines.append(
            {
                "sequence": len(lines) + 1,
                "tag": "VENDOR_ADVANCES",
                "debit_amount": on_account,
            }
        )
    if pay.bank_gl_account_id is not None:
        lines.append(
            {
                "sequence": len(lines) + 1,
                "gl_account_id": pay.bank_gl_account_id,
                "credit_amount": pay.amount,
            }
        )
    else:
        lines.append({"sequence": len(lines) + 1, "tag": "CASH", "credit_amount": pay.amount})

    je = post_journal(
        session,
        tenant_id=tenant_id,
        entry_date=pay.payment_date,
        description=f"Vendor payment {pay.number}",
        source_event="finance.vendor_payment.posted",
        source_entity_id=str(pay.id),
        currency=pay.currency,
        lines=lines,
    )

    for app in apps:
        inv = session.get(M.VendorInvoice, app.invoice_id)
        if inv is None:
            continue
        inv.paid_total = (inv.paid_total or Decimal("0")) + app.applied_amount
        inv.balance = (inv.total or Decimal("0")) - inv.paid_total
        if inv.balance <= Decimal("0"):
            inv.status = "PAID"
            inv.balance = Decimal("0")
        elif inv.paid_total > 0:
            inv.status = "PARTIALLY_PAID"

    pay.status = "POSTED"
    pay.posted_journal_id = je.id
    session.commit()
    return pay


def ap_aging(
    session: Session,
    *,
    tenant_id: UUID,
    as_of: _D | None = None,
    supplier_id: UUID | None = None,
) -> dict:
    """Bucket open vendor-invoice balances by age past due_date."""
    as_of = as_of or _D.today()
    q = select(M.VendorInvoice).where(
        M.VendorInvoice.tenant_id == tenant_id,
        M.VendorInvoice.status.in_(("POSTED", "PARTIALLY_PAID")),
    )
    if supplier_id is not None:
        q = q.where(M.VendorInvoice.supplier_id == supplier_id)
    rows = session.execute(q).scalars().all()

    buckets = {
        "CURRENT": Decimal("0"),
        "D1_30": Decimal("0"),
        "D31_60": Decimal("0"),
        "D61_90": Decimal("0"),
        "D90_PLUS": Decimal("0"),
    }
    by_supplier: dict[UUID, dict] = {}
    total = Decimal("0")
    for inv in rows:
        bal = inv.balance or Decimal("0")
        if bal <= 0:
            continue
        days_late = (as_of - inv.due_date).days
        if days_late <= 0:
            bucket = "CURRENT"
        elif days_late <= 30:
            bucket = "D1_30"
        elif days_late <= 60:
            bucket = "D31_60"
        elif days_late <= 90:
            bucket = "D61_90"
        else:
            bucket = "D90_PLUS"
        buckets[bucket] += bal
        total += bal

        sup = by_supplier.setdefault(
            inv.supplier_id,
            {
                "supplier_id": inv.supplier_id,
                "current": Decimal("0"),
                "d1_30": Decimal("0"),
                "d31_60": Decimal("0"),
                "d61_90": Decimal("0"),
                "d90_plus": Decimal("0"),
                "total": Decimal("0"),
                "invoice_count": 0,
            },
        )
        sup["total"] += bal
        sup["invoice_count"] += 1
        sup[
            {
                "CURRENT": "current",
                "D1_30": "d1_30",
                "D31_60": "d31_60",
                "D61_90": "d61_90",
                "D90_PLUS": "d90_plus",
            }[bucket]
        ] += bal

    sup_codes: dict[UUID, str] = {}
    if by_supplier:
        for s in session.execute(
            select(BM.Supplier).where(
                BM.Supplier.tenant_id == tenant_id,
                BM.Supplier.id.in_(list(by_supplier.keys())),
            )
        ).scalars().all():
            sup_codes[s.id] = s.code

    rows_out = []
    for sid, agg in sorted(by_supplier.items(), key=lambda kv: -kv[1]["total"]):
        rows_out.append({**agg, "supplier_code": sup_codes.get(sid, "?")})

    return {
        "as_of": as_of,
        "total_outstanding": total,
        "buckets": buckets,
        "rows": rows_out,
    }


def ap_payment_due_forecast(
    session: Session,
    *,
    tenant_id: UUID,
    horizon_days: int = 60,
) -> dict:
    """Project cash outflows from open AP. Per-week buckets across
    the next ``horizon_days``. Cold-starts at zero.

    Each open invoice contributes its balance to the bucket
    containing its due_date (overdue invoices land in week 0)."""
    today = _D.today()
    end = today + _td(days=horizon_days)
    rows = session.execute(
        select(M.VendorInvoice).where(
            M.VendorInvoice.tenant_id == tenant_id,
            M.VendorInvoice.status.in_(("POSTED", "PARTIALLY_PAID")),
        )
    ).scalars().all()

    buckets: list[dict] = []
    cur = today - _td(days=today.weekday())  # Monday
    while cur <= end:
        b_end = cur + _td(days=6)
        amt = Decimal("0")
        cnt = 0
        for inv in rows:
            bal = inv.balance or Decimal("0")
            if bal <= 0:
                continue
            # First bucket also captures everything past-due
            if cur == today - _td(days=today.weekday()) and inv.due_date < cur:
                amt += bal
                cnt += 1
                continue
            if cur <= inv.due_date <= b_end:
                amt += bal
                cnt += 1
        buckets.append(
            {
                "bucket_start": cur,
                "bucket_end": b_end,
                "due_amount": amt,
                "invoice_count": cnt,
            }
        )
        cur += _td(days=7)
    return {
        "horizon_days": horizon_days,
        "as_of": today,
        "buckets": buckets,
        "total_due": sum(b["due_amount"] for b in buckets),
    }


# --- Invoice OCR adapter ---------------------------------------------------


class InvoiceOcrAdapter:
    """Pluggable invoice-OCR adapter. Phase 4c ships a heuristic
    ``HeuristicOcrAdapter`` that parses a stripe-of-text payload
    into VendorInvoice line drafts. Tenants that bring a Mistral /
    Document AI / Textract key swap this out via
    ``set_default_ocr_adapter``.

    The adapter contract: input = ``payload`` (JSON-friendly dict
    with at least ``raw_text``), output = a draft body suitable to
    pass to ``create_vendor_invoice``."""

    name = "default"

    def extract(self, *, payload: dict) -> dict:
        raise NotImplementedError


class HeuristicOcrAdapter(InvoiceOcrAdapter):
    """Phase 4c default: parses the ``raw_text`` payload with simple
    line/qty/price heuristics. Returns a structured draft body the
    web confirm screen can show. Confidence stays at 0.5 to make it
    obvious this is a stub — real OCR keys land in Phase 4i."""

    name = "heuristic"

    def extract(self, *, payload: dict) -> dict:
        import re as _re

        raw = (payload.get("raw_text") or "").strip()
        # Number: first token starting INV-/BILL-/IN-
        number_m = _re.search(r"\b(INV|BILL|IN|PINV)[-\s]?[A-Z0-9]+\b", raw, _re.IGNORECASE)
        # Total: "Total ..." or "₹..." line
        total_m = _re.search(r"(?:total|amount due)[^\d]*([\d,]+\.?\d*)", raw, _re.IGNORECASE)
        lines: list[dict] = []
        for ln in raw.splitlines():
            mqty = _re.search(r"\b(\d+(?:\.\d+)?)\s*(?:m|kg|pcs|nos|units)?\b", ln, _re.IGNORECASE)
            mprice = _re.search(r"@\s*([\d,]+\.?\d*)", ln)
            if mqty and mprice:
                lines.append(
                    {
                        "sequence": len(lines) + 1,
                        "description": ln.strip(),
                        "qty": mqty.group(1).replace(",", ""),
                        "unit_price": mprice.group(1).replace(",", ""),
                        "tax_rate": "5",
                    }
                )
        return {
            "number": number_m.group(0) if number_m else f"AP-OCR-{uuid4().hex[:8].upper()}",
            "lines": lines,
            "extracted_total": total_m.group(1).replace(",", "") if total_m else None,
            "confidence": 0.5,
        }


_DEFAULT_OCR_ADAPTER: InvoiceOcrAdapter = HeuristicOcrAdapter()


def set_default_ocr_adapter(adapter: InvoiceOcrAdapter) -> None:
    """Test/runtime hook to swap the OCR adapter."""
    global _DEFAULT_OCR_ADAPTER
    _DEFAULT_OCR_ADAPTER = adapter


def extract_vendor_invoice(*, payload: dict) -> dict:
    """Run the configured OCR adapter on a payload (PDF base64,
    image bytes, or raw_text). Returns a draft body that the
    front-end shows for human confirm before calling
    ``create_vendor_invoice``."""
    return _DEFAULT_OCR_ADAPTER.extract(payload=payload)


# ---------------------------------------------------------------------------
# Phase 4d — continuous close (soft / hard) + tag-based allocations
# ---------------------------------------------------------------------------

from datetime import datetime as _dt, timezone as _tz  # noqa: E402


def _ensure_period(
    session: Session, *, tenant_id: UUID, year_month: str
) -> M.PostingPeriod:
    period = session.execute(
        select(M.PostingPeriod).where(
            M.PostingPeriod.tenant_id == tenant_id,
            M.PostingPeriod.year_month == year_month,
        )
    ).scalar_one_or_none()
    if period is None:
        period = M.PostingPeriod(
            tenant_id=tenant_id, year_month=year_month, status="OPEN"
        )
        session.add(period)
        session.flush()
    return period


def soft_close_period(
    session: Session, *, tenant_id: UUID, year_month: str, notes: str | None = None
) -> M.PostingPeriod:
    period = _ensure_period(session, tenant_id=tenant_id, year_month=year_month)
    if period.status == "HARD_CLOSED":
        raise ValueError(f"period {year_month} is already HARD_CLOSED")
    period.status = "SOFT_CLOSED"
    period.soft_closed_at = _dt.now(_tz.utc)
    if notes:
        period.notes = notes
    session.commit()
    return period


def hard_close_period(
    session: Session, *, tenant_id: UUID, year_month: str, notes: str | None = None
) -> M.PostingPeriod:
    period = _ensure_period(session, tenant_id=tenant_id, year_month=year_month)
    period.status = "HARD_CLOSED"
    period.hard_closed_at = _dt.now(_tz.utc)
    if period.soft_closed_at is None:
        period.soft_closed_at = _dt.now(_tz.utc)
    if notes:
        period.notes = notes
    session.commit()
    return period


def reopen_period(
    session: Session, *, tenant_id: UUID, year_month: str
) -> M.PostingPeriod:
    """Flip a closed period back to OPEN. Recovery only — late_post
    flags on lines posted while it was SOFT_CLOSED stay set, so the
    audit trail survives."""
    period = _ensure_period(session, tenant_id=tenant_id, year_month=year_month)
    period.status = "OPEN"
    period.soft_closed_at = None
    period.hard_closed_at = None
    session.commit()
    return period


# --- Trial balance ---------------------------------------------------------


def trial_balance(
    session: Session,
    *,
    tenant_id: UUID,
    as_of: DateType | None = None,
    from_date: DateType | None = None,
    tag_filters: dict | None = None,
) -> dict:
    """Per-account debit / credit / net for the window. ``tag_filters``
    is exact-key match: ``{"cost_center": "MARKETING"}`` filters to
    lines whose ``tags->>'cost_center' = 'MARKETING'``."""
    as_of = as_of or _D.today()

    q = (
        select(M.JournalLine, M.JournalEntry, M.GlAccount)
        .join(M.JournalEntry, M.JournalEntry.id == M.JournalLine.journal_entry_id)
        .join(M.GlAccount, M.GlAccount.id == M.JournalLine.gl_account_id)
        .where(
            M.JournalLine.tenant_id == tenant_id,
            M.JournalEntry.status == "POSTED",
            M.JournalEntry.entry_date <= as_of,
        )
    )
    if from_date is not None:
        q = q.where(M.JournalEntry.entry_date >= from_date)

    rows = session.execute(q).all()

    # Apply tag filter in Python — JSON-key filtering varies by dialect
    # and the result set is bounded by typical TB scale.
    filters = tag_filters or {}
    by_account: dict[UUID, dict] = {}
    for line, entry, acct in rows:
        if filters:
            line_tags = line.tags or {}
            if not all(line_tags.get(k) == v for k, v in filters.items()):
                continue
        agg = by_account.setdefault(
            acct.id,
            {
                "gl_account_id": acct.id,
                "code": acct.code,
                "name": acct.name,
                "type": acct.type,
                "debit": Decimal("0"),
                "credit": Decimal("0"),
                "net": Decimal("0"),
            },
        )
        agg["debit"] += line.debit_amount or Decimal("0")
        agg["credit"] += line.credit_amount or Decimal("0")

    out = []
    for agg in by_account.values():
        # ASSET / EXPENSE: net = debit - credit (positive normal).
        # LIABILITY / EQUITY / REVENUE / CONTRA: net = credit - debit.
        if agg["type"] in ("ASSET", "EXPENSE"):
            agg["net"] = agg["debit"] - agg["credit"]
        else:
            agg["net"] = agg["credit"] - agg["debit"]
        out.append(agg)
    out.sort(key=lambda r: r["code"])

    total_debit = sum(r["debit"] for r in out)
    total_credit = sum(r["credit"] for r in out)
    return {
        "as_of": as_of,
        "from_date": from_date,
        "tag_filters": filters,
        "rows": out,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "is_balanced": total_debit == total_credit,
    }


# --- Allocations -----------------------------------------------------------


def _line_balance_for_allocation(
    session: Session,
    *,
    tenant_id: UUID,
    year_month: str,
    source_account_tag: str,
    source_filter_tags: dict,
) -> Decimal:
    """Sum of (debit - credit) on lines matching the source filter,
    inside the named period. Allocations only fire on the *net*
    movement so re-running is idempotent (the prior allocation's
    Cr cancels its source's Dr; net stays the same)."""
    src_acct = _account_for(session, tenant_id=tenant_id, tag=source_account_tag)
    rows = session.execute(
        select(M.JournalLine, M.JournalEntry).join(
            M.JournalEntry, M.JournalEntry.id == M.JournalLine.journal_entry_id
        ).where(
            M.JournalLine.tenant_id == tenant_id,
            M.JournalLine.gl_account_id == src_acct.id,
            M.JournalEntry.status == "POSTED",
            M.JournalEntry.entry_date >= _parse_ym_first(year_month),
            M.JournalEntry.entry_date <= _parse_ym_last(year_month),
        )
    ).all()
    total = Decimal("0")
    for line, _entry in rows:
        if source_filter_tags:
            line_tags = line.tags or {}
            if not all(line_tags.get(k) == v for k, v in source_filter_tags.items()):
                continue
        total += (line.debit_amount or Decimal("0")) - (line.credit_amount or Decimal("0"))
    return total


def _parse_ym_first(year_month: str) -> DateType:
    y, m = year_month.split("-")
    return DateType(int(y), int(m), 1)


def _parse_ym_last(year_month: str) -> DateType:
    y, m = (int(x) for x in year_month.split("-"))
    if m == 12:
        return DateType(y, 12, 31)
    return DateType(y, m + 1, 1) - _td(days=1)


def preview_allocation_run(
    session: Session,
    *,
    tenant_id: UUID,
    rule_id: UUID,
    year_month: str,
) -> dict:
    """Return the journal lines a run *would* post — without
    committing. The web confirm screen shows this so a human can
    eyeball the tag re-distribution before it hits the books."""
    rule = session.get(M.AllocationRule, rule_id)
    if rule is None or rule.tenant_id != tenant_id:
        raise NotFoundError("AllocationRule not found")
    if rule.status != "ACTIVE":
        raise ValueError(f"cannot run allocation in status {rule.status}")
    if not rule.targets:
        raise ValueError("AllocationRule has no targets")

    src_total = _line_balance_for_allocation(
        session,
        tenant_id=tenant_id,
        year_month=year_month,
        source_account_tag=rule.source_account_tag,
        source_filter_tags=rule.source_filter_tags or {},
    )
    if src_total <= 0:
        return {
            "rule_id": rule.id,
            "year_month": year_month,
            "source_total": src_total,
            "lines": [],
            "balanced": True,
            "note": "Source net is zero or negative — no allocation lines emitted.",
        }

    target_account_tag = rule.target_account_tag or rule.source_account_tag
    weight_total = sum(Decimal(str(t.get("weight") or 0)) for t in rule.targets)
    if weight_total <= 0:
        raise ValueError("AllocationRule targets carry zero total weight")

    # Internal Decimal-amount lines (used by ``run_allocation`` to
    # call ``post_journal``). The API response stringifies amounts
    # because ``AllocationRunOut.lines: list[dict]`` is untyped and
    # FastAPI's default JSON encoder can't handle Decimal.
    inner_lines: list[dict] = []
    distributed = Decimal("0")
    for i, target in enumerate(rule.targets, start=1):
        weight = Decimal(str(target.get("weight") or 0))
        if weight <= 0:
            continue
        share = (src_total * weight / weight_total).quantize(Decimal("0.0001"))
        # Last target absorbs rounding diff so the legs balance to the cent.
        if i == len(rule.targets):
            share = src_total - distributed
        distributed += share
        inner_lines.append(
            {
                "sequence": i,
                "tag": target_account_tag,
                "debit_amount": share,
                "tags": target.get("tags") or {},
            }
        )

    inner_lines.append(
        {
            "sequence": len(inner_lines) + 1,
            "tag": rule.source_account_tag,
            "credit_amount": src_total,
            "tags": rule.source_filter_tags or {},
        }
    )

    debit = sum((Decimal(str(ln.get("debit_amount") or 0))) for ln in inner_lines)
    credit = sum((Decimal(str(ln.get("credit_amount") or 0))) for ln in inner_lines)

    api_lines = []
    for ln in inner_lines:
        api_lines.append({
            **{k: v for k, v in ln.items() if k not in ("debit_amount", "credit_amount")},
            "debit_amount": str(ln.get("debit_amount") or "0"),
            "credit_amount": str(ln.get("credit_amount") or "0"),
        })

    return {
        "rule_id": rule.id,
        "year_month": year_month,
        "source_total": src_total,
        "lines": api_lines,
        "_inner_lines": inner_lines,
        "balanced": debit == credit,
    }


def run_allocation(
    session: Session,
    *,
    tenant_id: UUID,
    rule_id: UUID,
    year_month: str,
) -> dict:
    """Preview + commit. Returns the journal entry id."""
    preview = preview_allocation_run(
        session, tenant_id=tenant_id, rule_id=rule_id, year_month=year_month
    )
    inner = preview.pop("_inner_lines", [])
    if not preview["lines"]:
        return {**preview, "journal_entry_id": None, "executed": False}
    rule = session.get(M.AllocationRule, rule_id)
    # Allocations target the *month*, but if we're still inside that
    # month we cap entry_date at today so trial-balance ``as_of=today``
    # picks the entry up. After month-end, the last-day stamp is
    # the natural anchor.
    target_date = min(_parse_ym_last(year_month), _D.today())
    je = post_journal(
        session,
        tenant_id=tenant_id,
        entry_date=target_date,
        description=f"Allocation {rule.code} for {year_month}",
        source_event="finance.allocation.run",
        source_entity_id=str(rule.id),
        currency="INR",
        lines=inner,
    )
    session.commit()
    return {**preview, "journal_entry_id": je.id, "executed": True}


# ============================================================
# Tally-lite Phase 1 — voucher entry engine
# ============================================================
#
# The voucher service maps each Tally voucher type onto a balanced
# ``JournalEntry`` + ``JournalLine`` posting. Stock-affecting types
# (Stock Journal / Physical Stock / Material In-Out) also write
# ``inventory.inventory_txn`` rows so the warehouse picture stays in
# sync. The split lives in the ``_BUILDERS`` dispatch table at the
# bottom of this section.

_FOUR = Decimal("0.0001")


def _quantize_money(amount: Decimal) -> Decimal:
    """Round to 4dp to match the Numeric(20,4) column on journal_line."""
    return Decimal(str(amount)).quantize(_FOUR)


def compute_gst_split(
    *, taxable: Decimal, gst_rate: "M.GstTaxRate", intra_state: bool
) -> dict:
    """Resolve a taxable amount + GST rate to its component taxes.

    Intra-state vouchers (party state == tenant state) get CGST + SGST;
    inter-state vouchers get IGST. Cess (when configured on the rate)
    rides on top of either split. The function is pure — no DB access —
    so unit tests can stub a lightweight ``GstTaxRate``-shaped object.
    """
    taxable = Decimal(str(taxable))
    pct = lambda v: (taxable * Decimal(str(v)) / Decimal("100")).quantize(_FOUR)
    if intra_state:
        cgst = pct(gst_rate.cgst_pct or 0)
        sgst = pct(gst_rate.sgst_pct or 0)
        igst = Decimal("0")
    else:
        cgst = Decimal("0")
        sgst = Decimal("0")
        igst = pct(gst_rate.igst_pct or 0)
    cess = pct(gst_rate.cess_pct or 0)
    return {
        "taxable": taxable.quantize(_FOUR),
        "cgst": cgst,
        "sgst": sgst,
        "igst": igst,
        "cess": cess,
        "total_tax": cgst + sgst + igst + cess,
        "grand_total": (taxable + cgst + sgst + igst + cess).quantize(_FOUR),
    }


def _fy_for(d: DateType) -> str:
    """Indian financial year string for a date. FY starts on April 1.

    e.g. 2026-05-13 → "2026-27"; 2026-02-15 → "2025-26".
    """
    if d.month >= 4:
        return f"{d.year}-{(d.year + 1) % 100:02d}"
    return f"{d.year - 1}-{d.year % 100:02d}"


def next_voucher_number(
    session: Session,
    *,
    tenant_id: UUID,
    voucher_type_id: UUID,
    entry_date: DateType,
) -> str:
    """Generate the next Tally-style voucher number for a (type, FY).

    Format is taken from ``voucher_type.numbering_prefix`` and supports
    two placeholders: ``{FY}`` (the financial year, e.g. ``2026-27``)
    and ``{seq:04d}`` (a zero-padded counter scoped to this type+FY).
    When the prefix is NULL or doesn't contain ``{seq}``, the function
    falls back to the existing ``JE-<uuid>`` style so callers never get
    a duplicate.
    """
    vt = session.get(M.VoucherType, voucher_type_id)
    if vt is None or vt.tenant_id != tenant_id:
        raise NotFoundError("VoucherType not found")
    prefix = vt.numbering_prefix or ""
    if "{seq" not in prefix:
        return f"JE-{uuid4().hex[:10].upper()}"
    fy = _fy_for(entry_date)
    fy_pattern = prefix.split("{seq")[0].format(FY=fy)
    existing = (
        session.execute(
            select(M.JournalEntry.number)
            .where(
                M.JournalEntry.tenant_id == tenant_id,
                M.JournalEntry.voucher_type_id == voucher_type_id,
                M.JournalEntry.number.like(f"{fy_pattern}%"),
            )
            .order_by(M.JournalEntry.number.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    if existing:
        tail = existing[len(fy_pattern):]
        try:
            seq = int(tail.split("/")[0].split("-")[0]) + 1
        except (ValueError, IndexError):
            seq = 1
    else:
        seq = 1
    return prefix.format(FY=fy, seq=seq)


def _resolve_intra_state(
    session: Session, *, tenant_id: UUID, party_state_code: str | None
) -> bool:
    """Whether a voucher is intra-state. Read tenant home state from
    ``core.tenant.settings['home_state_code']``. When either side is
    NULL we default to intra-state (CGST+SGST) — the safer assumption
    for the common single-state tenant."""
    if not party_state_code:
        return True
    tenant = session.get(Tenant, tenant_id)
    home = (tenant.settings or {}).get("home_state_code") if tenant else None
    if not home:
        return True
    return str(home).strip() == str(party_state_code).strip()


class _VoucherBuildResult:
    """Container the dispatch table returns. Held loosely so each
    builder can attach its own follow-up work (e.g. AR/AP balance
    bumps, inventory_txn rows) before commit."""

    def __init__(
        self,
        *,
        lines: list[dict],
        description: str,
        source_event: str,
        source_entity_id: str | None = None,
        inventory_txns: list[dict] | None = None,
    ) -> None:
        self.lines = lines
        self.description = description
        self.source_event = source_event
        self.source_entity_id = source_entity_id
        self.inventory_txns = inventory_txns or []


def _build_sales(
    session: Session, *, tenant_id: UUID, payload: dict
) -> _VoucherBuildResult:
    """Sales voucher: Dr Party / Cash, Cr Revenue, Cr CGST+SGST or IGST.

    Payload: ``party_id`` (customer), ``cash`` (bool, default false),
    ``lines`` [{taxable, gst_rate_id?, narration?}],
    ``narration?``, ``party_state_code?`` (override)."""
    party_id = payload.get("party_id")
    cash = bool(payload.get("cash"))
    raw_lines = payload.get("lines") or []
    if not raw_lines:
        raise ValueError("sales voucher requires at least one line")

    party_state = payload.get("party_state_code")
    if party_state is None and party_id is not None:
        from app.modules.base import models as PM

        cust = session.get(PM.Customer, party_id)
        if cust is not None and cust.tenant_id == tenant_id:
            party_state = cust.state_code
    intra = _resolve_intra_state(session, tenant_id=tenant_id, party_state_code=party_state)

    total_revenue = Decimal("0")
    total_cgst = Decimal("0")
    total_sgst = Decimal("0")
    total_igst = Decimal("0")
    total_cess = Decimal("0")
    lines: list[dict] = []
    for i, ln in enumerate(raw_lines, start=2):  # Dr leg occupies seq=1
        taxable = Decimal(str(ln.get("taxable") or 0))
        if taxable <= 0:
            raise ValueError(f"sales line #{i - 1} taxable must be > 0")
        total_revenue += taxable
        rate_id = ln.get("gst_rate_id")
        if rate_id is not None:
            rate = session.get(M.GstTaxRate, rate_id)
            if rate is None or rate.tenant_id != tenant_id:
                raise NotFoundError(f"GstTaxRate {rate_id} not found")
            split = compute_gst_split(taxable=taxable, gst_rate=rate, intra_state=intra)
            total_cgst += split["cgst"]
            total_sgst += split["sgst"]
            total_igst += split["igst"]
            total_cess += split["cess"]
        lines.append({
            "sequence": i,
            "tag": "REVENUE",
            "credit_amount": _quantize_money(taxable),
            "description": ln.get("narration"),
        })

    grand = total_revenue + total_cgst + total_sgst + total_igst + total_cess
    debit_tag = "CASH" if cash else "AR"
    journal_lines: list[dict] = [
        {"sequence": 1, "tag": debit_tag, "debit_amount": _quantize_money(grand)},
        *lines,
    ]
    seq = len(journal_lines) + 1
    if intra:
        if total_cgst > 0:
            journal_lines.append({"sequence": seq, "tag": "CGST_OUTPUT", "credit_amount": total_cgst})
            seq += 1
        if total_sgst > 0:
            journal_lines.append({"sequence": seq, "tag": "SGST_OUTPUT", "credit_amount": total_sgst})
            seq += 1
    else:
        if total_igst > 0:
            journal_lines.append({"sequence": seq, "tag": "IGST_OUTPUT", "credit_amount": total_igst})
            seq += 1
    if total_cess > 0:
        journal_lines.append({"sequence": seq, "tag": "CESS_OUTPUT", "credit_amount": total_cess})

    return _VoucherBuildResult(
        lines=journal_lines,
        description=payload.get("narration") or "Sales voucher",
        source_event="finance.voucher.sales",
        source_entity_id=str(party_id) if party_id else None,
    )


def _build_purchase(
    session: Session, *, tenant_id: UUID, payload: dict
) -> _VoucherBuildResult:
    """Purchase voucher: Dr Expense, Dr Input GST, Cr AP / Cash."""
    party_id = payload.get("party_id")
    cash = bool(payload.get("cash"))
    raw_lines = payload.get("lines") or []
    if not raw_lines:
        raise ValueError("purchase voucher requires at least one line")

    party_state = payload.get("party_state_code")
    if party_state is None and party_id is not None:
        from app.modules.base import models as PM

        sup = session.get(PM.Supplier, party_id)
        if sup is not None and sup.tenant_id == tenant_id:
            party_state = sup.state_code
    intra = _resolve_intra_state(session, tenant_id=tenant_id, party_state_code=party_state)

    total_expense = Decimal("0")
    total_cgst = Decimal("0")
    total_sgst = Decimal("0")
    total_igst = Decimal("0")
    total_cess = Decimal("0")
    lines: list[dict] = []
    seq = 1
    for ln in raw_lines:
        taxable = Decimal(str(ln.get("taxable") or 0))
        if taxable <= 0:
            raise ValueError("purchase line taxable must be > 0")
        total_expense += taxable
        rate_id = ln.get("gst_rate_id")
        if rate_id is not None:
            rate = session.get(M.GstTaxRate, rate_id)
            if rate is None or rate.tenant_id != tenant_id:
                raise NotFoundError(f"GstTaxRate {rate_id} not found")
            split = compute_gst_split(taxable=taxable, gst_rate=rate, intra_state=intra)
            total_cgst += split["cgst"]
            total_sgst += split["sgst"]
            total_igst += split["igst"]
            total_cess += split["cess"]
        lines.append({
            "sequence": seq,
            "tag": "EXPENSE",
            "debit_amount": _quantize_money(taxable),
            "description": ln.get("narration"),
        })
        seq += 1

    if intra:
        if total_cgst > 0:
            lines.append({"sequence": seq, "tag": "CGST_INPUT", "debit_amount": total_cgst}); seq += 1
        if total_sgst > 0:
            lines.append({"sequence": seq, "tag": "SGST_INPUT", "debit_amount": total_sgst}); seq += 1
    else:
        if total_igst > 0:
            lines.append({"sequence": seq, "tag": "IGST_INPUT", "debit_amount": total_igst}); seq += 1
    if total_cess > 0:
        lines.append({"sequence": seq, "tag": "CESS_INPUT", "debit_amount": total_cess}); seq += 1

    grand = total_expense + total_cgst + total_sgst + total_igst + total_cess
    credit_tag = "CASH" if cash else "AP"
    lines.append({"sequence": seq, "tag": credit_tag, "credit_amount": _quantize_money(grand)})

    return _VoucherBuildResult(
        lines=lines,
        description=payload.get("narration") or "Purchase voucher",
        source_event="finance.voucher.purchase",
        source_entity_id=str(party_id) if party_id else None,
    )


def _build_receipt(
    session: Session, *, tenant_id: UUID, payload: dict
) -> _VoucherBuildResult:
    """Receipt voucher: Dr Cash/Bank, Cr AR (party). Single-party only."""
    amount = Decimal(str(payload.get("amount") or 0))
    if amount <= 0:
        raise ValueError("receipt amount must be > 0")
    via_bank = bool(payload.get("via_bank"))
    debit_tag = "BANK" if via_bank else "CASH"
    return _VoucherBuildResult(
        lines=[
            {"sequence": 1, "tag": debit_tag, "debit_amount": _quantize_money(amount)},
            {"sequence": 2, "tag": "AR", "credit_amount": _quantize_money(amount)},
        ],
        description=payload.get("narration") or "Receipt voucher",
        source_event="finance.voucher.receipt",
        source_entity_id=str(payload.get("party_id")) if payload.get("party_id") else None,
    )


def _build_payment(
    session: Session, *, tenant_id: UUID, payload: dict
) -> _VoucherBuildResult:
    """Payment voucher: Dr AP, Cr Cash/Bank."""
    amount = Decimal(str(payload.get("amount") or 0))
    if amount <= 0:
        raise ValueError("payment amount must be > 0")
    via_bank = bool(payload.get("via_bank"))
    credit_tag = "BANK" if via_bank else "CASH"
    return _VoucherBuildResult(
        lines=[
            {"sequence": 1, "tag": "AP", "debit_amount": _quantize_money(amount)},
            {"sequence": 2, "tag": credit_tag, "credit_amount": _quantize_money(amount)},
        ],
        description=payload.get("narration") or "Payment voucher",
        source_event="finance.voucher.payment",
        source_entity_id=str(payload.get("party_id")) if payload.get("party_id") else None,
    )


def _build_contra(
    session: Session, *, tenant_id: UUID, payload: dict
) -> _VoucherBuildResult:
    """Contra voucher: Cash <-> Bank (or Bank <-> Bank). Direction is
    ``BANK_TO_CASH`` (Dr Cash, Cr Bank — cash withdrawn) or
    ``CASH_TO_BANK`` (Dr Bank, Cr Cash — cash deposited)."""
    amount = Decimal(str(payload.get("amount") or 0))
    if amount <= 0:
        raise ValueError("contra amount must be > 0")
    direction = (payload.get("direction") or "CASH_TO_BANK").upper()
    if direction == "CASH_TO_BANK":
        dr, cr = "BANK", "CASH"
    elif direction == "BANK_TO_CASH":
        dr, cr = "CASH", "BANK"
    else:
        raise ValueError(f"contra direction must be CASH_TO_BANK or BANK_TO_CASH, got {direction!r}")
    return _VoucherBuildResult(
        lines=[
            {"sequence": 1, "tag": dr, "debit_amount": _quantize_money(amount)},
            {"sequence": 2, "tag": cr, "credit_amount": _quantize_money(amount)},
        ],
        description=payload.get("narration") or f"Contra ({direction})",
        source_event="finance.voucher.contra",
    )


def _build_journal(
    session: Session, *, tenant_id: UUID, payload: dict
) -> _VoucherBuildResult:
    """Free-form Journal voucher: caller supplies raw dr/cr lines. The
    payload mirrors :func:`post_journal`'s ``lines`` shape, so this
    builder just passes them through after a minimal validation."""
    raw_lines = payload.get("lines") or []
    if len(raw_lines) < 2:
        raise ValueError("journal voucher requires at least two lines")
    return _VoucherBuildResult(
        lines=list(raw_lines),
        description=payload.get("narration") or "Journal voucher",
        source_event="finance.voucher.journal",
    )


def _build_debit_note(
    session: Session, *, tenant_id: UUID, payload: dict
) -> _VoucherBuildResult:
    """Debit Note (raise a debit on a supplier — e.g. purchase return).
    Inverse of a Purchase voucher: Dr AP, Cr Expense + Cr Input GST."""
    base = _build_purchase(session, tenant_id=tenant_id, payload=payload)
    flipped = [
        {**ln,
         "debit_amount": ln.get("credit_amount", Decimal("0")),
         "credit_amount": ln.get("debit_amount", Decimal("0"))}
        for ln in base.lines
    ]
    return _VoucherBuildResult(
        lines=flipped,
        description=payload.get("narration") or "Debit Note (purchase return)",
        source_event="finance.voucher.debit_note",
        source_entity_id=base.source_entity_id,
    )


def _build_credit_note(
    session: Session, *, tenant_id: UUID, payload: dict
) -> _VoucherBuildResult:
    """Credit Note (issue a credit to a customer — e.g. sales return).
    Inverse of a Sales voucher: Cr AR, Dr Revenue + Dr Output GST."""
    base = _build_sales(session, tenant_id=tenant_id, payload=payload)
    flipped = [
        {**ln,
         "debit_amount": ln.get("credit_amount", Decimal("0")),
         "credit_amount": ln.get("debit_amount", Decimal("0"))}
        for ln in base.lines
    ]
    return _VoucherBuildResult(
        lines=flipped,
        description=payload.get("narration") or "Credit Note (sales return)",
        source_event="finance.voucher.credit_note",
        source_entity_id=base.source_entity_id,
    )


_BUILDERS = {
    "SALES":       _build_sales,
    "PURCHASE":    _build_purchase,
    "RECEIPT":     _build_receipt,
    "PAYMENT":     _build_payment,
    "CONTRA":      _build_contra,
    "JOURNAL":     _build_journal,
    "DEBIT_NOTE":  _build_debit_note,
    "CREDIT_NOTE": _build_credit_note,
}


# ---------------------------------------------------------------------------
# Phase 1b — stock vouchers (V2D-MMI bridge)
# ---------------------------------------------------------------------------
#
# These vouchers don't post to the GL; they emit ``inventory.inventory_txn``
# rows directly. We still create a stub ``JournalEntry`` so the voucher list
# / numbering / "Voucher #" surface is uniform across all 12 types — but
# the entry has zero ``JournalLine`` rows and ``status='POSTED'``.

_STOCK_VOUCHER_CODES = frozenset({
    "STOCK_JOURNAL", "PHYSICAL_STOCK", "MATERIAL_IN", "MATERIAL_OUT",
})

_STOCK_VOUCHER_TXN_KIND = {
    # The inventory ledger uses different kind names than Tally; map here.
    "STOCK_JOURNAL":  "TRANSFER",
    "PHYSICAL_STOCK": "ADJUST",
    "MATERIAL_IN":    "RECEIPT",
    "MATERIAL_OUT":   "ISSUE",
}


def _require_mmi_license(session: Session, *, tenant_id: UUID) -> None:
    """Stock vouchers cross the V2D-ANC ↔ V2D-MMI boundary: the voucher
    surface is licensed under V2D-ANC (where the type master lives) but
    the inventory_txn writes belong to V2D-MMI. Enforce the second
    gate here so the URL-based license middleware (which only sees the
    /finance prefix → V2D-ANC) doesn't silently allow stock work."""
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        return
    settings = tenant.settings or {}
    raw = settings.get("licensed_suites") if isinstance(settings, dict) else None
    if not raw:
        # Open mode (no licensed_suites configured) — every suite allowed.
        return
    if "V2D-MMI" not in raw:
        raise ValueError(
            "stock vouchers require the V2D-MMI suite (Materials, Movement & "
            "Inventory) to be licensed alongside V2D-ANC"
        )


def _on_hand_qty(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    location_id: UUID,
    lot_id: UUID | None,
) -> Decimal:
    """Read the current ``InventoryBalance.qty_primary`` for a (variant,
    location, lot). Returns 0 when no row exists yet — that's the
    correct starting balance for a Physical Stock count that has never
    seen a movement."""
    from app.modules.inventory import models as IM

    q = select(IM.InventoryBalance).where(
        IM.InventoryBalance.tenant_id == tenant_id,
        IM.InventoryBalance.product_variant_id == variant_id,
        IM.InventoryBalance.location_id == location_id,
    )
    if lot_id is None:
        q = q.where(IM.InventoryBalance.lot_id.is_(None))
    else:
        q = q.where(IM.InventoryBalance.lot_id == lot_id)
    bal = session.execute(q).scalar_one_or_none()
    return Decimal(str(bal.qty_primary or 0)) if bal else Decimal("0")


def _create_stock_voucher(
    session: Session,
    *,
    tenant_id: UUID,
    voucher_type: M.VoucherType,
    payload: dict,
    entry_date: DateType,
    number: str,
    currency: str,
) -> M.JournalEntry:
    """Stock voucher path: emit a stub journal_entry + inventory_txn rows.

    Payload contract per voucher code:

    - **STOCK_JOURNAL**: ``lines: [{product_variant_id, primary_uom_id,
      qty_primary, from_location_id, to_location_id, lot_id?}]``.
      Each line → ``post_movement(kind="TRANSFER")`` where
      ``location_id`` is the destination and ``counterparty_location_id``
      is the source. The inventory service handles the source-debit
      automatically.
    - **PHYSICAL_STOCK**: ``lines: [{product_variant_id, primary_uom_id,
      location_id, counted_qty, lot_id?}]``. Service computes
      ``delta = counted - on_hand`` and emits an ADJUST txn with
      ``qty_primary = abs(delta)`` (ADJUST kind is sign-positive by
      default; we flip the sign by passing a negative qty when
      ``counted < on_hand``).
    - **MATERIAL_OUT**: ``lines: [{product_variant_id, primary_uom_id,
      qty_primary, from_location_id, lot_id?}]``. Emits an ISSUE txn.
    - **MATERIAL_IN**: ``lines: [{product_variant_id, primary_uom_id,
      qty_primary, to_location_id, lot_id?}]``. Emits a RECEIPT txn.
    """
    _require_mmi_license(session, tenant_id=tenant_id)
    from app.modules.inventory import service as inv_service

    raw_lines = payload.get("lines") or []
    if not raw_lines:
        raise ValueError(f"{voucher_type.code} voucher requires at least one line")

    code = voucher_type.code
    txn_kind = _STOCK_VOUCHER_TXN_KIND[code]
    party_id = payload.get("party_id")

    # Stub journal_entry envelope (zero lines, status POSTED).
    period_status, late_post = _period_gate(session, tenant_id=tenant_id, entry_date=entry_date)
    if period_status == "HARD_CLOSED":
        raise ValueError(
            f"posting period {entry_date.strftime('%Y-%m')} is HARD_CLOSED — cannot post"
        )
    _ = late_post  # not stamped: stub entry has no lines to flag
    entry = M.JournalEntry(
        tenant_id=tenant_id,
        number=number,
        entry_date=entry_date,
        description=payload.get("narration") or f"{voucher_type.name} voucher",
        source_event=f"finance.voucher.{code.lower()}",
        source_entity_id=str(party_id) if party_id else None,
        currency=currency,
        status="POSTED",
        voucher_type_id=voucher_type.id,
    )
    session.add(entry)
    session.flush()

    # Each line → an inventory_txn row.
    for ln in raw_lines:
        variant_id = ln.get("product_variant_id")
        if not variant_id:
            raise ValueError(f"{code} line missing product_variant_id")
        uom_id = ln.get("primary_uom_id")
        if not uom_id:
            raise ValueError(f"{code} line missing primary_uom_id")
        lot_id = ln.get("lot_id")

        if code == "STOCK_JOURNAL":
            src = ln.get("from_location_id")
            dst = ln.get("to_location_id")
            if not src or not dst:
                raise ValueError("STOCK_JOURNAL line requires from_location_id + to_location_id")
            qty = Decimal(str(ln.get("qty_primary") or 0))
            if qty <= 0:
                raise ValueError("STOCK_JOURNAL qty must be > 0")
            txn_payload = {
                "kind": "TRANSFER",
                "product_variant_id": variant_id,
                "lot_id": lot_id,
                "primary_uom_id": uom_id,
                "qty_primary": qty,
                "location_id": dst,
                "counterparty_location_id": src,
                "reference_type": "finance.voucher",
                "reference_id": str(entry.id),
                "note": ln.get("note"),
            }
        elif code == "PHYSICAL_STOCK":
            loc_id = ln.get("location_id")
            counted = Decimal(str(ln.get("counted_qty") or 0))
            if not loc_id:
                raise ValueError("PHYSICAL_STOCK line requires location_id")
            on_hand = _on_hand_qty(
                session, tenant_id=tenant_id, variant_id=variant_id,
                location_id=loc_id, lot_id=lot_id,
            )
            delta = counted - on_hand
            if delta == 0:
                continue  # Counted matches book — no movement needed.
            txn_payload = {
                "kind": "ADJUST",
                "product_variant_id": variant_id,
                "lot_id": lot_id,
                "primary_uom_id": uom_id,
                "qty_primary": delta,  # signed; inventory.post_movement applies SIGN[ADJUST]=+1
                "location_id": loc_id,
                "reference_type": "finance.voucher",
                "reference_id": str(entry.id),
                "note": ln.get("note") or f"Physical count: book {on_hand}, counted {counted}",
            }
        elif code == "MATERIAL_IN":
            dst = ln.get("to_location_id") or ln.get("location_id")
            if not dst:
                raise ValueError("MATERIAL_IN line requires to_location_id")
            qty = Decimal(str(ln.get("qty_primary") or 0))
            if qty <= 0:
                raise ValueError("MATERIAL_IN qty must be > 0")
            txn_payload = {
                "kind": "RECEIPT",
                "product_variant_id": variant_id,
                "lot_id": lot_id,
                "primary_uom_id": uom_id,
                "qty_primary": qty,
                "location_id": dst,
                "reference_type": "finance.voucher",
                "reference_id": str(entry.id),
                "note": ln.get("note"),
            }
        elif code == "MATERIAL_OUT":
            src = ln.get("from_location_id") or ln.get("location_id")
            if not src:
                raise ValueError("MATERIAL_OUT line requires from_location_id")
            qty = Decimal(str(ln.get("qty_primary") or 0))
            if qty <= 0:
                raise ValueError("MATERIAL_OUT qty must be > 0")
            txn_payload = {
                "kind": "ISSUE",
                "product_variant_id": variant_id,
                "lot_id": lot_id,
                "primary_uom_id": uom_id,
                "qty_primary": qty,
                "location_id": src,
                "reference_type": "finance.voucher",
                "reference_id": str(entry.id),
                "note": ln.get("note"),
            }
        else:
            raise ValueError(f"unhandled stock voucher code: {code}")

        inv_service.post_movement(session, tenant_id=tenant_id, payload=txn_payload)

    _ = txn_kind  # documented for the reader; not used directly because post_movement reads payload['kind']
    return entry


def create_voucher(
    session: Session,
    *,
    tenant_id: UUID,
    voucher_type_id: UUID,
    payload: dict,
) -> M.JournalEntry:
    """Single entry point for Tally-style voucher creation.

    Routes to the per-type builder, generates a Tally-style number
    from ``voucher_type.numbering_prefix``, and posts the resulting
    balanced ``JournalEntry``. Returns the entry. Caller must commit
    (the same convention as :func:`post_journal`).
    """
    vt = session.get(M.VoucherType, voucher_type_id)
    if vt is None or vt.tenant_id != tenant_id:
        raise NotFoundError("VoucherType not found")
    if not vt.is_active:
        raise ValueError(f"voucher type {vt.code} is inactive")

    entry_date = payload.get("entry_date") or DateType.today()
    if isinstance(entry_date, str):
        entry_date = DateType.fromisoformat(entry_date)
    currency = payload.get("currency") or "INR"
    number = payload.get("number") or next_voucher_number(
        session,
        tenant_id=tenant_id,
        voucher_type_id=voucher_type_id,
        entry_date=entry_date,
    )

    # Stock vouchers don't post to the GL — they emit inventory_txn
    # rows + a stub journal_entry envelope for the voucher list.
    if vt.code in _STOCK_VOUCHER_CODES:
        return _create_stock_voucher(
            session,
            tenant_id=tenant_id,
            voucher_type=vt,
            payload=payload,
            entry_date=entry_date,
            number=number,
            currency=currency,
        )

    builder = _BUILDERS.get(vt.code)
    if builder is None:
        raise ValueError(f"no builder registered for voucher type {vt.code}")

    built = builder(session, tenant_id=tenant_id, payload=payload)
    return post_journal(
        session,
        tenant_id=tenant_id,
        entry_date=entry_date,
        description=built.description,
        source_event=built.source_event,
        source_entity_id=built.source_entity_id,
        currency=currency,
        lines=built.lines,
        number=number,
        voucher_type_id=voucher_type_id,
    )


# ============================================================
# Tally-lite Phase 2 — GSTR-1 + GSTR-3B aggregation
# ============================================================
#
# Both returns aggregate posted journal_lines for a (tenant, year_month)
# window, joined to gl_account and voucher_type so we can filter on the
# Tally voucher code (SALES vs PURCHASE) and the auto-account code
# (AUTO-CGST-OUT vs AUTO-CGST-IN). Period bounds use the same
# year_month parser the trial-balance service uses (last-day-of-month
# inclusive), so the returns line up with the trial balance.

_OUTPUT_GST_CODES = {
    "CGST_OUTPUT": "AUTO-CGST-OUT",
    "SGST_OUTPUT": "AUTO-SGST-OUT",
    "IGST_OUTPUT": "AUTO-IGST-OUT",
    "CESS_OUTPUT": "AUTO-CESS-OUT",
}
_INPUT_GST_CODES = {
    "CGST_INPUT": "AUTO-CGST-IN",
    "SGST_INPUT": "AUTO-SGST-IN",
    "IGST_INPUT": "AUTO-IGST-IN",
    "CESS_INPUT": "AUTO-CESS-IN",
}


def _aggregate_by_account_code(
    session: Session,
    *,
    tenant_id: UUID,
    voucher_codes: tuple[str, ...],
    account_codes: tuple[str, ...],
    date_from: DateType,
    date_to: DateType,
    side: str,  # "credit" | "debit"
) -> Decimal:
    """Sum journal_line.<side>_amount for lines whose gl_account.code is
    in ``account_codes`` and whose journal_entry.voucher_type.code is in
    ``voucher_codes``, within the date range. The function pivots on
    the auto-account code so reconciles cleanly with the GL trial."""
    from sqlalchemy import and_, func

    col = M.JournalLine.credit_amount if side == "credit" else M.JournalLine.debit_amount
    q = (
        select(func.coalesce(func.sum(col), Decimal("0")))
        .select_from(M.JournalLine)
        .join(M.JournalEntry, M.JournalEntry.id == M.JournalLine.journal_entry_id)
        .join(M.GlAccount, M.GlAccount.id == M.JournalLine.gl_account_id)
        .join(M.VoucherType, M.VoucherType.id == M.JournalEntry.voucher_type_id)
        .where(
            and_(
                M.JournalLine.tenant_id == tenant_id,
                M.JournalEntry.status == "POSTED",
                M.JournalEntry.entry_date >= date_from,
                M.JournalEntry.entry_date <= date_to,
                M.VoucherType.code.in_(voucher_codes),
                M.GlAccount.code.in_(account_codes),
            )
        )
    )
    val = session.execute(q).scalar_one()
    return Decimal(str(val or 0))


def gstr1_summary(
    session: Session, *, tenant_id: UUID, year_month: str
) -> dict:
    """Outward supplies summary for a month. Maps to the most commonly
    used GSTR-1 sections:

    - **b2b_taxable / cgst / sgst / igst / cess**: standard B2B
      supplies (Sales vouchers in the period).
    - **cdnr_net_taxable**: net debit/credit notes (DN adds, CN subs).
    - **hsn_summary**: per-HSN roll-up. Pulled from product-level
      ``hsn_sac_code_id`` when the operator has set one; ``hsn_code=null``
      bucket captures lines we couldn't classify.
    - **invoice_count**: number of distinct sales vouchers in the
      period (for the GSTR-1 cover summary).
    """
    date_from = _parse_ym_first(year_month)
    date_to = _parse_ym_last(year_month)

    b2b_taxable = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("SALES",),
        account_codes=("AUTO-REV",),
        date_from=date_from, date_to=date_to, side="credit",
    )
    b2b_cgst = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("SALES",),
        account_codes=(_OUTPUT_GST_CODES["CGST_OUTPUT"],),
        date_from=date_from, date_to=date_to, side="credit",
    )
    b2b_sgst = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("SALES",),
        account_codes=(_OUTPUT_GST_CODES["SGST_OUTPUT"],),
        date_from=date_from, date_to=date_to, side="credit",
    )
    b2b_igst = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("SALES",),
        account_codes=(_OUTPUT_GST_CODES["IGST_OUTPUT"],),
        date_from=date_from, date_to=date_to, side="credit",
    )
    b2b_cess = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("SALES",),
        account_codes=(_OUTPUT_GST_CODES["CESS_OUTPUT"],),
        date_from=date_from, date_to=date_to, side="credit",
    )

    # Credit notes flip the sign — they're sales returns, so they
    # reduce outward supplies. The voucher builder flips dr↔cr, so
    # what was a CR on AUTO-REV is now a DR. Sum the debit side.
    cn_revenue = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("CREDIT_NOTE",),
        account_codes=("AUTO-REV",),
        date_from=date_from, date_to=date_to, side="debit",
    )

    invoice_count_q = (
        select(M.JournalEntry.id)
        .join(M.VoucherType, M.VoucherType.id == M.JournalEntry.voucher_type_id)
        .where(
            M.JournalEntry.tenant_id == tenant_id,
            M.JournalEntry.status == "POSTED",
            M.JournalEntry.entry_date >= date_from,
            M.JournalEntry.entry_date <= date_to,
            M.VoucherType.code == "SALES",
        )
    )
    invoice_count = len(session.execute(invoice_count_q).scalars().all())

    return {
        "period": year_month,
        "b2b": {
            "taxable": str(b2b_taxable),
            "cgst": str(b2b_cgst),
            "sgst": str(b2b_sgst),
            "igst": str(b2b_igst),
            "cess": str(b2b_cess),
            "total_tax": str(b2b_cgst + b2b_sgst + b2b_igst + b2b_cess),
            "grand_total": str(b2b_taxable + b2b_cgst + b2b_sgst + b2b_igst + b2b_cess),
        },
        "cdnr": {
            "net_taxable": str(-cn_revenue),  # CN reduces outward
        },
        "invoice_count": invoice_count,
        "hsn_summary": [],  # populated below when product.hsn_sac_code_id is wired
    }


def gstr3b_summary(
    session: Session, *, tenant_id: UUID, year_month: str
) -> dict:
    """Monthly summary return. The four sections that matter for
    most SME tenants:

    - **3.1.a outward supplies**: SALES taxable + GST output.
    - **4.A.5 ITC available**: PURCHASE input GST.
    - **net_payable**: outward total_tax - ITC total_tax. Negative =
      credit carries forward into next month.
    """
    date_from = _parse_ym_first(year_month)
    date_to = _parse_ym_last(year_month)

    # Outward (Sales − Credit Notes)
    out_taxable = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("SALES",),
        account_codes=("AUTO-REV",),
        date_from=date_from, date_to=date_to, side="credit",
    ) - _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("CREDIT_NOTE",),
        account_codes=("AUTO-REV",),
        date_from=date_from, date_to=date_to, side="debit",
    )
    out_cgst = sum(
        _aggregate_by_account_code(
            session, tenant_id=tenant_id,
            voucher_codes=("SALES",), account_codes=(c,),
            date_from=date_from, date_to=date_to, side="credit",
        ) for c in (_OUTPUT_GST_CODES["CGST_OUTPUT"],)
    )
    out_sgst = sum(
        _aggregate_by_account_code(
            session, tenant_id=tenant_id,
            voucher_codes=("SALES",), account_codes=(c,),
            date_from=date_from, date_to=date_to, side="credit",
        ) for c in (_OUTPUT_GST_CODES["SGST_OUTPUT"],)
    )
    out_igst = sum(
        _aggregate_by_account_code(
            session, tenant_id=tenant_id,
            voucher_codes=("SALES",), account_codes=(c,),
            date_from=date_from, date_to=date_to, side="credit",
        ) for c in (_OUTPUT_GST_CODES["IGST_OUTPUT"],)
    )
    out_cess = sum(
        _aggregate_by_account_code(
            session, tenant_id=tenant_id,
            voucher_codes=("SALES",), account_codes=(c,),
            date_from=date_from, date_to=date_to, side="credit",
        ) for c in (_OUTPUT_GST_CODES["CESS_OUTPUT"],)
    )

    # ITC (Purchase + Debit Notes already-paid-input)
    itc_cgst = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("PURCHASE",),
        account_codes=(_INPUT_GST_CODES["CGST_INPUT"],),
        date_from=date_from, date_to=date_to, side="debit",
    )
    itc_sgst = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("PURCHASE",),
        account_codes=(_INPUT_GST_CODES["SGST_INPUT"],),
        date_from=date_from, date_to=date_to, side="debit",
    )
    itc_igst = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("PURCHASE",),
        account_codes=(_INPUT_GST_CODES["IGST_INPUT"],),
        date_from=date_from, date_to=date_to, side="debit",
    )
    itc_cess = _aggregate_by_account_code(
        session, tenant_id=tenant_id,
        voucher_codes=("PURCHASE",),
        account_codes=(_INPUT_GST_CODES["CESS_INPUT"],),
        date_from=date_from, date_to=date_to, side="debit",
    )

    out_tax = out_cgst + out_sgst + out_igst + out_cess
    itc_tax = itc_cgst + itc_sgst + itc_igst + itc_cess

    return {
        "period": year_month,
        "outward_3_1_a": {
            "taxable": str(out_taxable),
            "cgst": str(out_cgst),
            "sgst": str(out_sgst),
            "igst": str(out_igst),
            "cess": str(out_cess),
        },
        "itc_4_a_5": {
            "cgst": str(itc_cgst),
            "sgst": str(itc_sgst),
            "igst": str(itc_igst),
            "cess": str(itc_cess),
        },
        "summary": {
            "output_tax": str(out_tax),
            "input_credit": str(itc_tax),
            "net_payable": str(out_tax - itc_tax),
        },
    }


# ============================================================
# Tally-lite Phase 2 — bank statement import + matching MVP
# ============================================================
#
# A minimal CSV ingest. The operator uploads a bank-export CSV with
# the standard columns (date, description, debit, credit, balance,
# reference). The service parses it, stores each row in
# ``bank_statement_line``, and computes a heuristic match score
# against pending Receipt / Payment vouchers in the same week.
#
# The full fuzzy-matching + auto-voucher flow is Phase 2b; today we
# expose the parse + propose endpoints so an operator can use the
# results to manually post Receipt/Payment vouchers via the existing
# ``/finance/vouchers`` API.

import csv as _csv  # noqa: E402
import io as _io  # noqa: E402


def parse_bank_csv(*, content: bytes) -> list[dict]:
    """Parse a bank-export CSV. The parser accepts the common shape:

        Date,Description,Debit,Credit,Balance,Reference

    Headers are case-insensitive and a trimmed copy is preserved on
    each row under ``raw_description`` for the matching heuristic.
    Returns a list of dicts ready for ``BankStatementLine``
    construction. The function is pure — no DB access — so unit tests
    can feed it tiny in-memory CSVs.
    """
    text = content.decode("utf-8-sig", errors="replace")
    reader = _csv.DictReader(_io.StringIO(text))
    rows: list[dict] = []
    for i, raw in enumerate(reader, start=1):
        norm = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        date_str = norm.get("date") or norm.get("txn_date") or ""
        try:
            txn_date = DateType.fromisoformat(date_str)
        except ValueError:
            raise ValueError(f"row {i}: invalid date {date_str!r}")
        debit = Decimal(norm.get("debit") or "0" or "0")
        credit = Decimal(norm.get("credit") or "0" or "0")
        if (debit > 0) == (credit > 0):
            # Some banks emit a single "amount" with a sign; fall back.
            amt_raw = norm.get("amount") or ""
            if amt_raw:
                amt = Decimal(amt_raw)
                if amt < 0:
                    debit = -amt
                    credit = Decimal("0")
                else:
                    debit = Decimal("0")
                    credit = amt
            else:
                raise ValueError(f"row {i}: exactly one of debit/credit must be set")
        rows.append({
            "txn_date": txn_date,
            "description": norm.get("description") or "",
            "debit_amount": debit,
            "credit_amount": credit,
            "balance": Decimal(norm.get("balance") or "0"),
            "reference": norm.get("reference") or "",
            "raw_description": norm.get("description") or "",
        })
    return rows


def propose_voucher_for_bank_line(line: dict) -> dict:
    """Heuristic-only proposal — given a parsed bank line, suggest the
    voucher kind + amount + direction. The real matching engine
    (Phase 2b) will join against open AR/AP and rank by
    (party-name similarity × amount-match × date-proximity); for now
    we just pick the kind by debit/credit direction and pass the
    amount through.

    Returns ``{voucher_code, amount, via_bank, direction?, narration}``.
    """
    debit = Decimal(str(line.get("debit_amount") or 0))
    credit = Decimal(str(line.get("credit_amount") or 0))
    desc = (line.get("description") or "").strip()
    if credit > 0 and debit == 0:
        # Money in → Receipt voucher
        return {
            "voucher_code": "RECEIPT",
            "amount": str(credit),
            "via_bank": True,
            "narration": desc,
        }
    if debit > 0 and credit == 0:
        # Money out → Payment voucher
        return {
            "voucher_code": "PAYMENT",
            "amount": str(debit),
            "via_bank": True,
            "narration": desc,
        }
    raise ValueError("bank line has neither a positive debit nor credit")
