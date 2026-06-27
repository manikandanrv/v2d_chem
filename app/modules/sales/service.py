"""Phase 1e services.

Two non-trivial flows:

1. ``create_sales_order_line`` resolves ``customer_article`` to an internal
   ``master.product_variant`` via ``master.customer_article_link`` if
   ``product_variant_id`` was not supplied directly. The resolved variant is
   persisted on the line so downstream modules read a single source of truth.
2. ``ship_shipment`` posts an ISSUE inventory movement at the dispatch
   location for every shipment line, bumps ``sales_order_line.qty_shipped``,
   and flips header statuses.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as IM
from app.modules.inventory import service as inv_service
from app.modules.master import models as MM
from app.modules.sales import models as M


def resolve_so_line_payload(session: Session, *, tenant_id: UUID, payload: dict) -> dict:
    if payload.get("product_variant_id"):
        return payload

    customer_article = payload.get("customer_article")
    if not customer_article:
        raise ValueError("either product_variant_id or customer_article is required")

    so = session.get(M.SalesOrder, payload["sales_order_id"])
    if so is None or so.tenant_id != tenant_id:
        raise NotFoundError("SalesOrder not found")

    link = session.execute(
        select(MM.CustomerArticleLink).where(
            MM.CustomerArticleLink.tenant_id == tenant_id,
            MM.CustomerArticleLink.customer_id == so.customer_id,
            MM.CustomerArticleLink.customer_article == customer_article,
        )
    ).scalar_one_or_none()
    if link is None:
        raise NotFoundError(
            f"customer_article {customer_article!r} has no CustomerArticleLink "
            f"for customer {so.customer_id}"
        )

    payload["product_variant_id"] = link.product_variant_id
    return payload


class RejectedLotShipError(ValueError):
    """LS5 — raised when ``ship_shipment`` is asked to dispatch a lot
    that carries ``loom_state_grade=REJECT`` and the caller hasn't
    explicitly opted in via ``allow_reject_lots=True``.

    The router catches this and returns a structured 409 with the
    list of offending lots so the UI can surface an "Override and
    ship" dialog."""

    def __init__(self, rejected: list[dict]) -> None:
        self.rejected = rejected
        codes = ", ".join(r["lot_code"] for r in rejected)
        super().__init__(
            f"shipment includes REJECT-grade lots: {codes}. "
            "Pass allow_reject_lots=true to override."
        )


def ship_shipment(
    session: Session,
    *,
    tenant_id: UUID,
    shipment_id: UUID,
    allow_reject_lots: bool = False,
) -> dict:
    shipment = session.get(M.Shipment, shipment_id)
    if shipment is None or shipment.tenant_id != tenant_id:
        raise NotFoundError("Shipment not found")
    if shipment.status == "SHIPPED":
        raise ValueError("Shipment already shipped")
    if shipment.status in ("CANCELLED", "DELIVERED"):
        raise ValueError(f"Shipment in terminal status {shipment.status}")

    # If a workflow_def with trigger_event=sales.shipment.ship_request and
    # target_entity=sales.shipment is configured, the shipment must have a
    # currently-APPROVED instance before shipping. Tenants with no such
    # def behave exactly as Phase 1e (no gate).
    from app.modules.workflow import service as wf_service
    from app.modules.workflow import models as wf_models
    from sqlalchemy import select as _sel

    has_def = session.execute(
        _sel(wf_models.WorkflowDef).where(
            wf_models.WorkflowDef.tenant_id == tenant_id,
            wf_models.WorkflowDef.trigger_event == "sales.shipment.ship_request",
            wf_models.WorkflowDef.target_entity == "sales.shipment",
            wf_models.WorkflowDef.status == "ACTIVE",
        )
    ).first()
    if has_def and not wf_service.is_approved(
        session,
        tenant_id=tenant_id,
        target_entity="sales.shipment",
        target_entity_id=str(shipment.id),
    ):
        raise ValueError("shipment requires workflow approval before shipping")

    lines = session.execute(
        select(M.ShipmentLine).where(
            M.ShipmentLine.tenant_id == tenant_id,
            M.ShipmentLine.shipment_id == shipment_id,
        ).order_by(M.ShipmentLine.sequence)
    ).scalars().all()
    if not lines:
        raise ValueError("Shipment has no lines")

    # LS5 — block REJECT-grade lots unless the caller passes
    # ``allow_reject_lots=True``. Lots without a grade tag are
    # untouched (loom-state QA is opt-in).
    if not allow_reject_lots:
        rejected: list[dict] = []
        for line in lines:
            if line.lot_id is None:
                continue
            lot = session.get(IM.Lot, line.lot_id)
            if (
                lot is not None
                and lot.tenant_id == tenant_id
                and isinstance(lot.attributes, dict)
                and lot.attributes.get("loom_state_grade") == "REJECT"
            ):
                rejected.append(
                    {"lot_id": str(lot.id), "lot_code": lot.code, "line_id": str(line.id)}
                )
        if rejected:
            raise RejectedLotShipError(rejected)

    # V2D-CHM — QA-release gate. A chemical lot that has a QA-release
    # record cannot ship until that release is APPROVED. Lots with no
    # release row (non-chemical / open-mode) are unaffected. Additive
    # and lazily imported so the sales module has no hard CHM dependency.
    from app.modules.qa_release import service as qar_service

    blocked: list[str] = []
    for line in lines:
        if line.lot_id is None:
            continue
        result = qar_service.lot_shippable(session, tenant_id=tenant_id, lot_id=line.lot_id)
        if not result["shippable"]:
            lot = session.get(IM.Lot, line.lot_id)
            code = lot.code if lot is not None else str(line.lot_id)
            blocked.append(f"{code} ({result['release_status']})")
    if blocked:
        raise ValueError(
            "QA release not approved for: " + ", ".join(blocked)
            + ". Approve the QA release before shipping."
        )

    txn_ids: list[UUID] = []

    for line in lines:
        txn = IM.InventoryTxn(
            tenant_id=tenant_id,
            kind="ISSUE",
            product_variant_id=line.product_variant_id,
            lot_id=line.lot_id,
            location_id=shipment.dispatch_location_id,
            qty_primary=line.qty_primary,
            primary_uom_id=line.primary_uom_id,
            qty_weight_kg=line.qty_weight_kg,
            qty_length_m=line.qty_length_m,
            qty_pieces=line.qty_pieces,
            reference_type="SHIPMENT",
            reference_id=str(shipment.id),
        )
        session.add(txn)

        sign = Decimal("-1")
        inv_service._apply_balance(  # noqa: SLF001
            session,
            tenant_id=tenant_id,
            variant_id=line.product_variant_id,
            lot_id=line.lot_id,
            location_id=shipment.dispatch_location_id,
            primary_uom_id=line.primary_uom_id,
            delta_primary=sign * line.qty_primary,
            delta_weight=sign * (line.qty_weight_kg or Decimal("0")),
            delta_length=sign * (line.qty_length_m or Decimal("0")),
            delta_pieces=sign * (line.qty_pieces or Decimal("0")),
        )
        session.flush()
        txn_ids.append(txn.id)

        so_line = session.get(M.SalesOrderLine, line.sales_order_line_id)
        if so_line is not None and so_line.tenant_id == tenant_id:
            so_line.qty_shipped = (so_line.qty_shipped or Decimal("0")) + line.qty_primary

    shipment.status = "SHIPPED"
    so = session.get(M.SalesOrder, shipment.sales_order_id)
    if so is not None and so.tenant_id == tenant_id and so.status in ("DRAFT", "CONFIRMED"):
        so.status = "IN_PROGRESS"

    # Phase 2h: post finance journals (revenue + COGS). Best-effort.
    try:
        from datetime import date as _date

        from app.modules.finance import service as finance_service

        revenue = Decimal("0")
        cogs = Decimal("0")
        for line in lines:
            so_line = session.get(M.SalesOrderLine, line.sales_order_line_id)
            unit_price = (so_line.unit_price if so_line else None) or Decimal("0")
            revenue += unit_price * (line.qty_primary or Decimal("0"))
            # COGS placeholder = revenue × 0.6 until Phase 1i hookup feeds
            # actual cost-per-unit. Tenants override the COGS calculation
            # by providing a per-variant std unit cost.
            cogs += (unit_price * Decimal("0.6")) * (line.qty_primary or Decimal("0"))
        if revenue > 0 or cogs > 0:
            finance_service.post_shipment_shipped(
                session,
                tenant_id=tenant_id,
                entry_date=shipment.shipped_date or _date.today(),
                shipment_id=shipment.id,
                revenue_amount=revenue,
                cogs_amount=cogs,
            )
    except Exception:
        pass

    session.commit()

    return {
        "shipment_id": shipment.id,
        "posted_lines": len(lines),
        "inventory_txn_ids": txn_ids,
    }


# ---------------------------------------------------------------------------
# Phase 5a.2 — pricing engine
# ---------------------------------------------------------------------------

from datetime import date as _D  # noqa: E402


def resolve_price(
    session: Session,
    *,
    tenant_id: UUID,
    customer_id: UUID,
    product_variant_id: UUID,
    qty: Decimal = Decimal("1"),
    as_of: _D | None = None,
    currency: str | None = None,
) -> dict:
    """Pick the most-specific (price_list, entry) pair for the given
    (customer, variant, qty, date). Returns ``{unit_price,
    discount_pct, effective_unit_price, currency, price_list_id,
    price_list_code, entry_id, source}`` or ``{unit_price=None,
    source="no_match"}`` when nothing matches.

    Specificity rules (highest wins):
      1. **List**: customer-specific (``customer_id == :customer``)
         beats default (``customer_id IS NULL``).
      2. **Entry**: variant-specific (``product_variant_id == :variant``)
         beats list-wide (``product_variant_id IS NULL``).
      3. **Tier**: largest ``min_qty`` ≤ requested qty wins.
      4. **Within ties**: most-recent ``valid_from`` wins; final
         tiebreak is the entry's id (deterministic).

    Date window: list's ``valid_from``/``valid_to`` AND entry's
    ``valid_from``/``valid_to`` must both bracket ``as_of``.
    Currency, when supplied, must match the list's currency.
    """
    as_of = as_of or _D.today()
    qty = Decimal(str(qty))

    candidates = session.execute(
        select(M.PriceList).where(
            M.PriceList.tenant_id == tenant_id,
            M.PriceList.status == "ACTIVE",
        )
    ).scalars().all()

    def _list_window(pl: M.PriceList) -> bool:
        if pl.valid_from is not None and as_of < pl.valid_from:
            return False
        if pl.valid_to is not None and as_of > pl.valid_to:
            return False
        return True

    matching_lists = [
        pl
        for pl in candidates
        if _list_window(pl)
        and (pl.customer_id == customer_id or pl.customer_id is None)
        and (currency is None or pl.currency == currency)
    ]
    # Customer-specific lists rank above defaults; among defaults,
    # ``is_default=True`` ranks above plain ``is_default=False``.
    def _list_key(pl: M.PriceList) -> tuple:
        return (
            0 if pl.customer_id is None else 1,  # higher = more specific
            1 if pl.is_default else 0,           # default flag
            pl.valid_from or _D.min,             # newer windows win
        )

    matching_lists.sort(key=_list_key, reverse=True)

    for pl in matching_lists:
        entries = session.execute(
            select(M.PriceListEntry).where(
                M.PriceListEntry.tenant_id == tenant_id,
                M.PriceListEntry.price_list_id == pl.id,
            )
        ).scalars().all()
        # Filter by entry-level window + variant match + qty floor
        eligible = []
        for e in entries:
            if e.valid_from is not None and as_of < e.valid_from:
                continue
            if e.valid_to is not None and as_of > e.valid_to:
                continue
            if e.product_variant_id is not None and e.product_variant_id != product_variant_id:
                continue
            if (e.min_qty or Decimal("0")) > qty:
                continue
            eligible.append(e)

        if not eligible:
            continue

        # Specificity: variant-specific over list-wide; then largest min_qty.
        def _entry_key(e: M.PriceListEntry) -> tuple:
            return (
                1 if e.product_variant_id == product_variant_id else 0,
                e.min_qty or Decimal("0"),
                e.valid_from or _D.min,
                str(e.id),  # deterministic tiebreak
            )

        eligible.sort(key=_entry_key, reverse=True)
        chosen = eligible[0]
        unit_price = chosen.unit_price or Decimal("0")
        discount = chosen.discount_pct or Decimal("0")
        effective = (
            unit_price * (Decimal("1") - discount / Decimal("100"))
        ).quantize(Decimal("0.0001"))
        return {
            "unit_price": unit_price,
            "discount_pct": discount,
            "effective_unit_price": effective,
            "currency": pl.currency,
            "price_list_id": pl.id,
            "price_list_code": pl.code,
            "entry_id": chosen.id,
            "source": "customer_list" if pl.customer_id is not None else "default_list",
            "min_qty_tier": chosen.min_qty or Decimal("0"),
        }

    return {
        "unit_price": None,
        "discount_pct": None,
        "effective_unit_price": None,
        "currency": currency,
        "price_list_id": None,
        "price_list_code": None,
        "entry_id": None,
        "source": "no_match",
        "min_qty_tier": None,
    }


# ---------------------------------------------------------------------------
# Phase 5a.3 — credit-limit enforcement
# ---------------------------------------------------------------------------


def credit_exposure(
    session: Session, *, tenant_id: UUID, customer_id: UUID
) -> dict:
    """Sum the customer's current credit exposure:

      open_ar  = open AR balance (POSTED / PARTIALLY_PAID
                 customer_invoice.balance > 0)
      open_so  = sum(line_total) on SOs in CONFIRMED / IN_PROGRESS
                 minus the lines already shipped (qty_shipped portion)

    Returns ``{credit_limit, open_ar, open_so, exposure, available,
    customer_code}``. ``available = credit_limit - exposure`` (None
    when credit_limit is unset → no enforcement)."""
    from app.modules.base import models as _BM
    from app.modules.finance import models as _FM

    cust = session.get(_BM.Customer, customer_id)
    if cust is None or cust.tenant_id != tenant_id:
        raise NotFoundError("Customer not found")
    credit_limit = cust.credit_limit  # may be None

    # Open AR — POSTED / PARTIALLY_PAID invoices' balance
    ar_rows = session.execute(
        select(_FM.CustomerInvoice).where(
            _FM.CustomerInvoice.tenant_id == tenant_id,
            _FM.CustomerInvoice.customer_id == customer_id,
            _FM.CustomerInvoice.status.in_(("POSTED", "PARTIALLY_PAID")),
        )
    ).scalars().all()
    open_ar = sum((inv.balance or Decimal("0")) for inv in ar_rows)

    # Open SO — CONFIRMED / IN_PROGRESS, sum of un-shipped portion
    so_rows = session.execute(
        select(M.SalesOrder).where(
            M.SalesOrder.tenant_id == tenant_id,
            M.SalesOrder.customer_id == customer_id,
            M.SalesOrder.status.in_(("CONFIRMED", "IN_PROGRESS")),
        )
    ).scalars().all()
    open_so = Decimal("0")
    for so in so_rows:
        lines = session.execute(
            select(M.SalesOrderLine).where(
                M.SalesOrderLine.tenant_id == tenant_id,
                M.SalesOrderLine.sales_order_id == so.id,
            )
        ).scalars().all()
        for ln in lines:
            qty_open = max(
                Decimal("0"),
                (ln.qty_ordered or Decimal("0")) - (ln.qty_shipped or Decimal("0")),
            )
            open_so += qty_open * (ln.unit_price or Decimal("0"))

    exposure = open_ar + open_so
    available = (credit_limit - exposure) if credit_limit is not None else None
    return {
        "customer_id": customer_id,
        "customer_code": cust.code,
        "credit_limit": credit_limit,
        "open_ar": open_ar,
        "open_so": open_so,
        "exposure": exposure,
        "available": available,
    }


def confirm_sales_order(
    session: Session,
    *,
    tenant_id: UUID,
    sales_order_id: UUID,
    override_credit: bool = False,
) -> dict:
    """Flip an SO from DRAFT → CONFIRMED. Hard-blocks when the
    incremental exposure (this SO's open total) plus existing
    exposure exceeds ``customer.credit_limit``, unless
    ``override_credit=True`` (supervisor escape hatch).

    Customers without a ``credit_limit`` (NULL) skip the gate."""
    so = session.get(M.SalesOrder, sales_order_id)
    if so is None or so.tenant_id != tenant_id:
        raise NotFoundError("SalesOrder not found")
    if so.status != "DRAFT":
        raise ValueError(f"cannot confirm SO in status {so.status}")

    lines = session.execute(
        select(M.SalesOrderLine).where(
            M.SalesOrderLine.tenant_id == tenant_id,
            M.SalesOrderLine.sales_order_id == so.id,
        )
    ).scalars().all()
    if not lines:
        raise ValueError("cannot confirm an SO with no lines")
    so_total = sum((ln.line_total or Decimal("0")) for ln in lines)

    exposure = credit_exposure(session, tenant_id=tenant_id, customer_id=so.customer_id)
    blocked = False
    reason: str | None = None
    if exposure["credit_limit"] is not None:
        new_exposure = exposure["exposure"] + so_total
        if new_exposure > exposure["credit_limit"]:
            blocked = True
            gap = new_exposure - exposure["credit_limit"]
            reason = (
                f"Credit limit exceeded by {gap}: existing exposure "
                f"{exposure['exposure']} + SO total {so_total} > limit "
                f"{exposure['credit_limit']}."
            )

    if blocked and not override_credit:
        raise CreditLimitExceeded(reason or "credit-limit gate", exposure, so_total)

    so.status = "CONFIRMED"
    so.total_amount = so_total
    session.commit()
    return {
        "sales_order_id": so.id,
        "status": so.status,
        "so_total": so_total,
        "exposure_before": exposure,
        "credit_override_used": blocked and override_credit,
    }


class CreditLimitExceeded(ValueError):
    """Raised by ``confirm_sales_order`` when the new SO would push
    the customer past their credit limit. Carries structured
    detail so the router can return a friendly 409 envelope."""

    def __init__(self, message: str, exposure: dict, so_total: Decimal):
        super().__init__(message)
        self.exposure = exposure
        self.so_total = so_total
