"""Phase 1c services.

The ``post_movement`` function records an :class:`InventoryTxn` and updates
the denormalized :class:`InventoryBalance` for the affected
``(variant, lot, location)`` cell. Sign rules:

- ``RECEIPT`` and ``PRODUCE`` add quantities at ``location_id``.
- ``ISSUE`` and ``CONSUME`` subtract.
- ``TRANSFER`` subtracts from ``counterparty_location_id`` (source) and
  adds at ``location_id`` (destination).
- ``ADJUST`` records a delta as-given (positive or negative).
- ``PACK`` / ``UNPACK`` are zero-net moves used for genealogy only.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.base.service import DuplicateError, NotFoundError
from app.modules.inventory import models as M


SIGN = {
    "RECEIPT": Decimal("1"),
    "PRODUCE": Decimal("1"),
    "ISSUE": Decimal("-1"),
    "CONSUME": Decimal("-1"),
    "ADJUST": Decimal("1"),
    "PACK": Decimal("0"),
    "UNPACK": Decimal("0"),
    "TRANSFER": Decimal("1"),  # destination side; source handled separately
}


def create(session: Session, model_cls, payload: dict, *, tenant_id: UUID):
    obj = model_cls(tenant_id=tenant_id, **payload)
    session.add(obj)
    try:
        session.flush()
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e
    return obj


def list_all(session: Session, model_cls, *, tenant_id: UUID, limit: int = 500):
    return session.execute(
        select(model_cls).where(model_cls.tenant_id == tenant_id).limit(limit)
    ).scalars().all()


def get(session: Session, model_cls, obj_id: UUID, *, tenant_id: UUID):
    obj = session.get(model_cls, obj_id)
    if obj is None or obj.tenant_id != tenant_id:
        raise NotFoundError(f"{model_cls.__name__} not found")
    return obj


def _apply_balance(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    lot_id: UUID | None,
    location_id: UUID,
    primary_uom_id: UUID,
    delta_primary: Decimal,
    delta_weight: Decimal,
    delta_length: Decimal,
    delta_pieces: Decimal,
) -> M.InventoryBalance:
    """Upsert the balance row for the given key; raises if it would go negative."""
    bal = session.execute(
        select(M.InventoryBalance).where(
            M.InventoryBalance.tenant_id == tenant_id,
            M.InventoryBalance.product_variant_id == variant_id,
            M.InventoryBalance.lot_id.is_(lot_id) if lot_id is None else M.InventoryBalance.lot_id == lot_id,
            M.InventoryBalance.location_id == location_id,
        )
    ).scalar_one_or_none()
    if bal is None:
        bal = M.InventoryBalance(
            tenant_id=tenant_id,
            product_variant_id=variant_id,
            lot_id=lot_id,
            location_id=location_id,
            primary_uom_id=primary_uom_id,
            qty_primary=Decimal("0"),
            qty_weight_kg=Decimal("0"),
            qty_length_m=Decimal("0"),
            qty_pieces=Decimal("0"),
        )
        session.add(bal)

    bal.qty_primary = (bal.qty_primary or Decimal("0")) + delta_primary
    bal.qty_weight_kg = (bal.qty_weight_kg or Decimal("0")) + delta_weight
    bal.qty_length_m = (bal.qty_length_m or Decimal("0")) + delta_length
    bal.qty_pieces = (bal.qty_pieces or Decimal("0")) + delta_pieces
    if bal.qty_primary < 0:
        raise ValueError(
            f"insufficient stock at location {location_id} for variant {variant_id}"
        )
    return bal


def base_uom_id_for_variant(session: Session, *, tenant_id: UUID, variant_id: UUID) -> UUID | None:
    """The canonical stock UoM for an item (``master.product_variant.base_uom_id``)."""
    from app.modules.master import models as MM

    return session.execute(
        select(MM.ProductVariant.base_uom_id).where(
            MM.ProductVariant.tenant_id == tenant_id,
            MM.ProductVariant.id == variant_id,
        )
    ).scalar_one_or_none()


def to_base_qty(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    qty: Decimal,
    from_uom_id: UUID,
) -> tuple[Decimal, UUID]:
    """Phase MMI-PACKUOM — convert ``qty`` (in ``from_uom_id``) into the
    item's canonical base UoM so stock is always stored in one unit
    (composite ``BAG`` and loose ``KG`` collapse to KG). Returns
    ``(base_qty, base_uom_id)``.

    Identity when ``from_uom_id`` already is the base. If the units differ
    but no conversion is configured, falls back to storing as-given (legacy
    behaviour — no worse than before) rather than blocking the movement.
    """
    from app.modules.base import service as base_service

    base_uom_id = base_uom_id_for_variant(session, tenant_id=tenant_id, variant_id=variant_id)
    if base_uom_id is None or from_uom_id == base_uom_id:
        return Decimal(str(qty)), (base_uom_id or from_uom_id)
    try:
        converted = base_service.convert_uom(
            session, tenant_id=tenant_id, qty=Decimal(str(qty)),
            from_uom_id=from_uom_id, to_uom_id=base_uom_id,
            product_variant_id=variant_id,
        )
    except base_service.NotFoundError:
        return Decimal(str(qty)), from_uom_id  # no conversion → keep as-given
    return converted, base_uom_id


def post_movement(session: Session, *, tenant_id: UUID, payload: dict) -> dict:
    kind = payload["kind"]
    if kind not in SIGN:
        raise ValueError(f"unknown movement kind: {kind}")

    # Phase MMI-PACKUOM — normalise the qty to the item's base UoM up front
    # so every movement (receipt / issue / transfer, from any caller) is
    # stored canonically. A receipt of "10 BAG" lands as 250 KG; an issue
    # of "30 KG" subtracts 30 KG from the same balance.
    if payload.get("product_variant_id") and payload.get("primary_uom_id"):
        base_qty, base_uom = to_base_qty(
            session, tenant_id=tenant_id,
            variant_id=payload["product_variant_id"],
            qty=Decimal(str(payload["qty_primary"])),
            from_uom_id=payload["primary_uom_id"],
        )
        payload["qty_primary"] = base_qty
        payload["primary_uom_id"] = base_uom

    # Phase MMI-F — strip valuation-only fields before constructing
    # the InventoryTxn (the model doesn't have these columns; the
    # valuation_service consumes them downstream).
    valuation_payload = {
        "unit_cost": payload.pop("unit_cost", None),
        "currency_code": payload.pop("currency_code", None),
        "qty_primary": payload.get("qty_primary"),
    }

    # Stamp who performed the movement (issued / received / counted) from
    # the request principal bound on the session, unless a caller passed
    # one explicitly. Seed / system postings leave it NULL.
    payload.setdefault("actor_user_id", session.info.get("actor_user_id"))

    txn = M.InventoryTxn(tenant_id=tenant_id, **payload)
    session.add(txn)

    qty_primary = Decimal(str(payload["qty_primary"]))
    qty_weight = Decimal(str(payload.get("qty_weight_kg") or "0"))
    qty_length = Decimal(str(payload.get("qty_length_m") or "0"))
    qty_pieces = Decimal(str(payload.get("qty_pieces") or "0"))

    balance: M.InventoryBalance | None = None

    if kind == "TRANSFER":
        if not payload.get("counterparty_location_id"):
            raise ValueError("TRANSFER requires counterparty_location_id (source)")
        # A self-transfer (source == destination) is a net no-op: it
        # subtracts then re-adds the same qty at one location, so the
        # balance never changes yet the movement reports success — the
        # stock silently "vanishes" from the operator's point of view.
        # Reject it loudly rather than book a meaningless ledger row.
        if payload["counterparty_location_id"] == payload["location_id"]:
            raise ValueError(
                "TRANSFER source and destination are the same location — "
                "nothing would move"
            )
        # subtract from source
        _apply_balance(
            session,
            tenant_id=tenant_id,
            variant_id=payload["product_variant_id"],
            lot_id=payload.get("lot_id"),
            location_id=payload["counterparty_location_id"],
            primary_uom_id=payload["primary_uom_id"],
            delta_primary=-qty_primary,
            delta_weight=-qty_weight,
            delta_length=-qty_length,
            delta_pieces=-qty_pieces,
        )
        # add at destination
        balance = _apply_balance(
            session,
            tenant_id=tenant_id,
            variant_id=payload["product_variant_id"],
            lot_id=payload.get("lot_id"),
            location_id=payload["location_id"],
            primary_uom_id=payload["primary_uom_id"],
            delta_primary=qty_primary,
            delta_weight=qty_weight,
            delta_length=qty_length,
            delta_pieces=qty_pieces,
        )
    elif kind in ("PACK", "UNPACK"):
        # No balance change; the HU FK on the txn captures the relation.
        pass
    else:
        sign = SIGN[kind]
        balance = _apply_balance(
            session,
            tenant_id=tenant_id,
            variant_id=payload["product_variant_id"],
            lot_id=payload.get("lot_id"),
            location_id=payload["location_id"],
            primary_uom_id=payload["primary_uom_id"],
            delta_primary=sign * qty_primary,
            delta_weight=sign * qty_weight,
            delta_length=sign * qty_length,
            delta_pieces=sign * qty_pieces,
        )

    session.flush()

    # Phase MMI-F — drive the valuation engine off the same txn.
    # Done before commit so a valuation failure rolls the whole
    # movement back. PACK/UNPACK no-op inside apply_for_txn.
    from app.modules.inventory import valuation_service  # local import: avoid cycle.

    try:
        valuation_service.apply_for_txn(
            session, tenant_id=tenant_id, txn=txn, payload=valuation_payload,
        )
    except valuation_service.ValuationError as e:
        session.rollback()
        raise ValueError(str(e)) from e

    session.commit()
    return {"txn_id": txn.id, "balance_id": balance.id if balance else None}


def fifo_lot_plan(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    location_id: UUID,
) -> list[tuple[UUID | None, Decimal]]:
    """FIFO plan for issuing ``variant`` at ``location``: the open
    quantity available per lot, ordered oldest-first.

    Order + quantity both come from the FIFO valuation layers (the
    same source the valuation engine drains), so the plan stays in
    lockstep with how cost is consumed. Lots are ordered by their
    earliest open layer; the lot-less bucket (``lot_id is None``) takes
    its place in that same timeline. Returns ``[(lot_id, qty), …]``.
    """
    rows = session.execute(
        select(M.ValuationLayer.lot_id, M.ValuationLayer.remaining_qty)
        .where(
            M.ValuationLayer.tenant_id == tenant_id,
            M.ValuationLayer.product_variant_id == variant_id,
            M.ValuationLayer.location_id == location_id,
            M.ValuationLayer.remaining_qty > 0,
        )
        .order_by(M.ValuationLayer.created_at, M.ValuationLayer.id)
    ).all()
    order: list[UUID | None] = []
    agg: dict[UUID | None, Decimal] = {}
    for lot_id, remaining in rows:
        if lot_id not in agg:
            agg[lot_id] = Decimal("0")
            order.append(lot_id)
        agg[lot_id] += Decimal(str(remaining))
    return [(lot_id, agg[lot_id]) for lot_id in order]


def consume_fifo_across_lots(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    location_id: UUID,
    qty: Decimal,
    primary_uom_id: UUID,
    reference_type: str | None = None,
    reference_id: str | None = None,
    cost_centre_id: UUID | None = None,
    note: str | None = None,
) -> list[dict]:
    """Issue ``qty`` of ``variant`` at ``location``, draining lots FIFO
    (oldest first). Posts one ``ISSUE`` movement per lot touched and
    returns one result dict per leg — ``{txn_id, balance_id, lot_id,
    qty}``. Raises ``ValueError`` if the lots together can't cover
    ``qty`` (nothing is posted in that case — the shortfall is checked
    up front).

    ``qty``/``primary_uom_id`` may be a composite unit (e.g. 2 BAG); it is
    converted to the item's base UoM before planning, because the FIFO plan
    and balances are all in base units."""
    qty, primary_uom_id = to_base_qty(
        session, tenant_id=tenant_id, variant_id=variant_id,
        qty=Decimal(str(qty)), from_uom_id=primary_uom_id,
    )
    plan = fifo_lot_plan(
        session, tenant_id=tenant_id, variant_id=variant_id, location_id=location_id,
    )
    available = sum((q for _, q in plan), Decimal("0"))
    if available < qty:
        raise ValueError(
            f"insufficient stock at location {location_id} for variant "
            f"{variant_id} (need {qty}, have {available} across "
            f"{len(plan)} lot(s))"
        )
    legs: list[dict] = []
    remaining = qty
    for lot_id, lot_avail in plan:
        if remaining <= 0:
            break
        take = min(remaining, lot_avail)
        res = post_movement(
            session, tenant_id=tenant_id, payload={
                "kind": "ISSUE",
                "product_variant_id": variant_id,
                "lot_id": lot_id,
                "location_id": location_id,
                "qty_primary": take,
                "primary_uom_id": primary_uom_id,
                "reference_type": reference_type,
                "reference_id": reference_id,
                "cost_centre_id": cost_centre_id,
                "note": note,
            },
        )
        res["lot_id"] = lot_id
        res["qty"] = take
        legs.append(res)
        remaining -= take
    return legs


def traceability_graph(
    session: Session,
    *,
    tenant_id: UUID,
    root_lot_id: UUID,
    direction: str = "BACKWARD",
    max_depth: int = 10,
) -> dict:
    """Walk the traceability graph and return a flat node list.

    BACKWARD walks edges where ``to_lot_id == current``; FORWARD walks edges
    where ``from_lot_id == current``.
    """
    if direction not in ("BACKWARD", "FORWARD"):
        raise ValueError("direction must be BACKWARD or FORWARD")

    visited: dict[UUID, dict] = {}
    frontier: list[tuple[UUID, int, str | None]] = [(root_lot_id, 0, None)]
    nodes: list[dict] = []
    out_edges: list[dict] = []
    seen_edges: set[tuple[UUID, UUID]] = set()

    # Phase 3l.5 — cache UoM codes for the qty_on_hand display label.
    from app.modules.base import models as BM

    uom_codes: dict[UUID, str] = {}

    while frontier:
        lot_id, depth, relation = frontier.pop(0)
        if lot_id in visited or depth > max_depth:
            continue
        lot = session.get(M.Lot, lot_id)
        if lot is None or lot.tenant_id != tenant_id:
            continue

        # Sum on-hand across every balance row for this lot. ``None`` when
        # the lot has never carried stock so the UI can distinguish 0 from
        # "no balance row".
        bal_rows = session.execute(
            select(M.InventoryBalance.qty_primary, M.InventoryBalance.primary_uom_id).where(
                M.InventoryBalance.tenant_id == tenant_id,
                M.InventoryBalance.lot_id == lot_id,
            )
        ).all()
        qty_on_hand: Decimal | None = None
        uom_code: str | None = None
        if bal_rows:
            qty_on_hand = sum(
                (Decimal(str(r.qty_primary or 0)) for r in bal_rows), Decimal("0")
            )
            uom_id = bal_rows[0].primary_uom_id
            if uom_id is not None:
                if uom_id not in uom_codes:
                    uom = session.get(BM.Uom, uom_id)
                    uom_codes[uom_id] = uom.code if uom else ""
                uom_code = uom_codes.get(uom_id) or None

        node = {
            "lot_id": lot.id,
            "code": lot.code,
            "relation": relation,
            "depth": depth,
            "qty_on_hand": qty_on_hand,
            "uom_code": uom_code,
        }
        visited[lot_id] = node
        nodes.append(node)

        if direction == "BACKWARD":
            edges = session.execute(
                select(M.TraceabilityLink).where(
                    M.TraceabilityLink.tenant_id == tenant_id,
                    M.TraceabilityLink.to_lot_id == lot_id,
                )
            ).scalars().all()
            for e in edges:
                frontier.append((e.from_lot_id, depth + 1, e.relation))
                key = (e.from_lot_id, e.to_lot_id)
                if key not in seen_edges:
                    seen_edges.add(key)
                    out_edges.append({
                        "from_lot_id": e.from_lot_id,
                        "to_lot_id": e.to_lot_id,
                        "relation": e.relation,
                    })
        else:
            edges = session.execute(
                select(M.TraceabilityLink).where(
                    M.TraceabilityLink.tenant_id == tenant_id,
                    M.TraceabilityLink.from_lot_id == lot_id,
                )
            ).scalars().all()
            for e in edges:
                frontier.append((e.to_lot_id, depth + 1, e.relation))
                key = (e.from_lot_id, e.to_lot_id)
                if key not in seen_edges:
                    seen_edges.add(key)
                    out_edges.append({
                        "from_lot_id": e.from_lot_id,
                        "to_lot_id": e.to_lot_id,
                        "relation": e.relation,
                    })

    return {
        "root_lot_id": root_lot_id,
        "direction": direction,
        "nodes": nodes,
        "edges": out_edges,
    }
