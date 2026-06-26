"""Phase MMI-F — FIFO valuation layer engine.

A ``ValuationLayer`` is created on RECEIPT and drained FIFO on
ISSUE. The :func:`apply_for_txn` hook is called from
``inv_service.post_movement`` right after the
``inventory_txn`` + ``inventory_balance`` rows are written
(but inside the same SQL transaction).

Sign convention mirrors ``post_movement.SIGN``:
  · RECEIPT, PRODUCE, ADJUST(qty>0) → :func:`_open_layer`
  · ISSUE, CONSUME, ADJUST(qty<0)   → :func:`_consume_fifo`
  · TRANSFER                         → drains source FIFO,
                                        opens a destination layer at
                                        weighted-average cost.
  · PACK / UNPACK                    → no valuation effect.

The consume routine raises :class:`ValuationError` if the
caller asks for more than the open layers can supply — this
should not happen if the balance check passed earlier
(layers + balance are kept in lockstep), but we surface it
defensively so a future skew is loud.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.inventory import models as M


class ValuationError(ValueError):
    """Open layers can't satisfy the requested consumption."""


def _open_layer(
    db: Session,
    *,
    tenant_id: UUID,
    txn: M.InventoryTxn,
    qty: Decimal,
    unit_cost: Decimal,
    currency_code: str,
    location_id: UUID,
) -> M.ValuationLayer:
    """Create a new FIFO bucket. ``qty`` is the receipt amount;
    ``remaining_qty`` starts equal to ``qty`` and decrements on
    consumption."""
    layer = M.ValuationLayer(
        tenant_id=tenant_id,
        product_variant_id=txn.product_variant_id,
        location_id=location_id,
        lot_id=txn.lot_id,
        source_txn_id=txn.id,
        receipt_qty=qty,
        remaining_qty=qty,
        unit_cost=unit_cost,
        currency_code=currency_code,
        valuation_method="FIFO",
        primary_uom_id=txn.primary_uom_id,
    )
    db.add(layer)
    db.flush()
    return layer


def _consume_fifo(
    db: Session,
    *,
    tenant_id: UUID,
    txn: M.InventoryTxn,
    qty: Decimal,
    location_id: UUID,
) -> list[M.ValuationLayerConsumption]:
    """Drain open layers FIFO until ``qty`` is satisfied. Returns
    the consumption rows in the order they were touched (oldest
    layer first). Lot-pinned issues prefer matching-lot layers;
    if none have remaining capacity the walker falls back to
    lot-agnostic layers."""
    consumptions: list[M.ValuationLayerConsumption] = []
    outstanding = qty

    # Two-pass strategy: if the issue carries a lot_id, drain layers
    # for that specific lot first; otherwise drain any open layer
    # at the (variant, location).
    lot_passes: list[UUID | None] = [txn.lot_id, None] if txn.lot_id else [None]

    for lot_filter in lot_passes:
        if outstanding <= 0:
            break
        stmt = select(M.ValuationLayer).where(
            M.ValuationLayer.tenant_id == tenant_id,
            M.ValuationLayer.product_variant_id == txn.product_variant_id,
            M.ValuationLayer.location_id == location_id,
            M.ValuationLayer.remaining_qty > 0,
        ).order_by(M.ValuationLayer.created_at, M.ValuationLayer.id)
        if lot_filter is not None:
            stmt = stmt.where(M.ValuationLayer.lot_id == lot_filter)
        else:
            stmt = stmt.where(M.ValuationLayer.lot_id.is_(None))

        for layer in db.execute(stmt).scalars().all():
            if outstanding <= 0:
                break
            take = min(outstanding, layer.remaining_qty)
            layer.remaining_qty = layer.remaining_qty - take
            outstanding = outstanding - take
            cons = M.ValuationLayerConsumption(
                tenant_id=tenant_id,
                valuation_layer_id=layer.id,
                consuming_txn_id=txn.id,
                qty=take,
                unit_cost=layer.unit_cost,
                cogs_amount=(take * layer.unit_cost),
            )
            db.add(cons)
            consumptions.append(cons)

    if outstanding > 0:
        # The balance check would normally catch this earlier; if we
        # got here it means valuation drifted from balance. Surface
        # loudly rather than silently book a zero-cost ghost layer.
        raise ValuationError(
            f"insufficient open layers to satisfy {qty} for variant "
            f"{txn.product_variant_id} at location {location_id} "
            f"(short by {outstanding})"
        )
    db.flush()
    return consumptions


def apply_for_txn(
    db: Session,
    *,
    tenant_id: UUID,
    txn: M.InventoryTxn,
    payload: dict,
) -> None:
    """Side-effect entry point called from ``post_movement``.

    The caller has already inserted ``txn`` and updated the
    balance. We layer the valuation step on top so it commits
    atomically with the rest.
    """
    kind = txn.kind
    if kind in ("PACK", "UNPACK"):
        return  # zero-net moves carry no cost.

    qty = Decimal(str(payload["qty_primary"]))
    unit_cost = Decimal(str(payload.get("unit_cost") or 0))
    currency = str(payload.get("currency_code") or "INR")

    if kind in ("RECEIPT", "PRODUCE"):
        _open_layer(
            db, tenant_id=tenant_id, txn=txn,
            qty=qty, unit_cost=unit_cost, currency_code=currency,
            location_id=txn.location_id,
        )
        return

    if kind in ("ISSUE", "CONSUME"):
        _consume_fifo(
            db, tenant_id=tenant_id, txn=txn,
            qty=qty, location_id=txn.location_id,
        )
        return

    if kind == "ADJUST":
        if qty > 0:
            _open_layer(
                db, tenant_id=tenant_id, txn=txn,
                qty=qty, unit_cost=unit_cost, currency_code=currency,
                location_id=txn.location_id,
            )
        elif qty < 0:
            _consume_fifo(
                db, tenant_id=tenant_id, txn=txn,
                qty=-qty, location_id=txn.location_id,
            )
        return

    if kind == "TRANSFER":
        if txn.counterparty_location_id is None:
            return  # post_movement already raised on this case.
        # Source side: consume FIFO at counterparty_location_id.
        consumptions = _consume_fifo(
            db, tenant_id=tenant_id, txn=txn,
            qty=qty, location_id=txn.counterparty_location_id,
        )
        # Destination side: open a single layer with weighted-average
        # cost derived from the consumed legs.
        total_cogs = sum((c.cogs_amount for c in consumptions), Decimal("0"))
        unit = (total_cogs / qty) if qty > 0 else Decimal("0")
        currency_code = "INR"
        if consumptions:
            # Pick currency from the first source layer (rare to mix).
            src_layer = db.get(M.ValuationLayer, consumptions[0].valuation_layer_id)
            if src_layer is not None:
                currency_code = src_layer.currency_code
        _open_layer(
            db, tenant_id=tenant_id, txn=txn,
            qty=qty, unit_cost=unit, currency_code=currency_code,
            location_id=txn.location_id,
        )
        return


def list_open_layers(
    db: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID | None = None,
    location_id: UUID | None = None,
    limit: int = 500,
) -> list[M.ValuationLayer]:
    stmt = select(M.ValuationLayer).where(
        M.ValuationLayer.tenant_id == tenant_id,
        M.ValuationLayer.remaining_qty > 0,
    ).order_by(M.ValuationLayer.created_at)
    if variant_id is not None:
        stmt = stmt.where(M.ValuationLayer.product_variant_id == variant_id)
    if location_id is not None:
        stmt = stmt.where(M.ValuationLayer.location_id == location_id)
    return list(db.execute(stmt.limit(limit)).scalars().all())


def list_consumptions_for_txn(
    db: Session,
    *,
    tenant_id: UUID,
    txn_id: UUID,
) -> list[M.ValuationLayerConsumption]:
    return list(db.execute(
        select(M.ValuationLayerConsumption).where(
            M.ValuationLayerConsumption.tenant_id == tenant_id,
            M.ValuationLayerConsumption.consuming_txn_id == txn_id,
        ).order_by(M.ValuationLayerConsumption.created_at)
    ).scalars().all())


def cogs_for_txn(db: Session, *, tenant_id: UUID, txn_id: UUID) -> Decimal:
    """Sum ``cogs_amount`` across every consumption row for the txn."""
    return sum(
        (c.cogs_amount for c in list_consumptions_for_txn(
            db, tenant_id=tenant_id, txn_id=txn_id,
        )),
        Decimal("0"),
    )
