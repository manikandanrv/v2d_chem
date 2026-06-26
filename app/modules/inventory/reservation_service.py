"""Phase MMI-E — Reservation engine.

A ``Reservation`` row holds stock at a specific (variant,
location, optional lot) on behalf of a source document
(typically a material-request line). Active rows reduce
``available_qty`` distinct from on-hand:

    available_qty(variant, location)
        = balance.qty_primary
          - SUM(reservation.reserved_qty - reservation.issued_qty
                WHERE status IN ('ACTIVE','PARTIALLY_ISSUED'))

Status transitions are implicit:
  · ACTIVE             — initial; full reserved_qty still held.
  · PARTIALLY_ISSUED   — issued_qty > 0 but < reserved_qty.
  · CLOSED             — issued_qty == reserved_qty.
  · RELEASED           — explicit release (cancel / close source).

MMI-B integration:
  · ``MaterialRequest.reserve`` calls :func:`reserve_for_request`
    to create rows; the legacy ``reserved_qty`` stamp on
    ``material_request_line`` stays for UI convenience.
  · ``MaterialRequest.issue`` calls :func:`consume_for_line`
    to bump ``issued_qty`` on the matching reservation (and
    flip status when it lands at reserved_qty).
  · ``MaterialRequest.cancel`` releases the source's active
    reservations.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as M


class ReservationError(ValueError):
    """Operation isn't legal in the reservation's current state."""


def reserve_for_request(
    db: Session,
    *,
    tenant_id: UUID,
    material_request: M.MaterialRequest,
    line: M.MaterialRequestLine,
    qty: Decimal,
) -> M.Reservation:
    """Create an ACTIVE reservation for a material-request line at
    the request's supply_from_location_id. ``qty`` is the
    outstanding amount to reserve (typically ``required_qty -
    issued_qty``).
    """
    if material_request.supply_from_location_id is None:
        raise ReservationError(
            "cannot reserve without supply_from_location_id on the request"
        )
    res = M.Reservation(
        tenant_id=tenant_id,
        product_variant_id=line.product_variant_id,
        location_id=material_request.supply_from_location_id,
        reserved_qty=qty,
        primary_uom_id=line.primary_uom_id,
        source_doc_type="material_request",
        source_doc_id=material_request.id,
        source_line_id=line.id,
        status="ACTIVE",
    )
    db.add(res)
    db.flush()
    return res


def consume_for_line(
    db: Session,
    *,
    tenant_id: UUID,
    source_doc_type: str,
    source_doc_id: UUID,
    source_line_id: UUID,
    qty: Decimal,
) -> M.Reservation | None:
    """Bump ``issued_qty`` on the active reservation that backs the
    given source line. Returns the (now-updated) reservation, or
    ``None`` if no reservation exists for the line (the issue is
    valid against on-hand without a reservation — e.g. when
    MMI-B's ``issue`` runs directly from APPROVED without going
    through ``reserve``)."""
    res = db.execute(
        select(M.Reservation).where(
            M.Reservation.tenant_id == tenant_id,
            M.Reservation.source_doc_type == source_doc_type,
            M.Reservation.source_doc_id == source_doc_id,
            M.Reservation.source_line_id == source_line_id,
            M.Reservation.status.in_(("ACTIVE", "PARTIALLY_ISSUED")),
        )
    ).scalar_one_or_none()
    if res is None:
        return None
    new_issued = res.issued_qty + qty
    if new_issued > res.reserved_qty:
        raise ReservationError(
            f"issuing {qty} would exceed reserved {res.reserved_qty} on reservation {res.id}"
        )
    res.issued_qty = new_issued
    if res.issued_qty >= res.reserved_qty:
        res.status = "CLOSED"
    else:
        res.status = "PARTIALLY_ISSUED"
    db.flush()
    return res


def release_for_source(
    db: Session,
    *,
    tenant_id: UUID,
    source_doc_type: str,
    source_doc_id: UUID,
) -> int:
    """Mark every active reservation for the given source document
    as RELEASED. Returns the count. Idempotent — already-released
    rows are skipped."""
    rows = list(db.execute(
        select(M.Reservation).where(
            M.Reservation.tenant_id == tenant_id,
            M.Reservation.source_doc_type == source_doc_type,
            M.Reservation.source_doc_id == source_doc_id,
            M.Reservation.status.in_(("ACTIVE", "PARTIALLY_ISSUED")),
        )
    ).scalars().all())
    for r in rows:
        r.status = "RELEASED"
    db.flush()
    return len(rows)


def get(db: Session, reservation_id: UUID, *, tenant_id: UUID) -> M.Reservation:
    res = db.get(M.Reservation, reservation_id)
    if res is None or res.tenant_id != tenant_id:
        raise NotFoundError(f"Reservation {reservation_id} not found")
    return res


def release_one(db: Session, reservation_id: UUID, *, tenant_id: UUID) -> M.Reservation:
    res = get(db, reservation_id, tenant_id=tenant_id)
    if res.status in ("CLOSED", "RELEASED"):
        raise ReservationError(
            f"cannot release a reservation in status {res.status}"
        )
    res.status = "RELEASED"
    db.commit()
    db.refresh(res)
    return res


def list_reservations(
    db: Session,
    *,
    tenant_id: UUID,
    status: str | None = None,
    variant_id: UUID | None = None,
    location_id: UUID | None = None,
    limit: int = 200,
) -> list[M.Reservation]:
    stmt = select(M.Reservation).where(M.Reservation.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(M.Reservation.status == status)
    if variant_id:
        stmt = stmt.where(M.Reservation.product_variant_id == variant_id)
    if location_id:
        stmt = stmt.where(M.Reservation.location_id == location_id)
    return list(db.execute(stmt.order_by(M.Reservation.created_at.desc()).limit(limit)).scalars().all())


def available_qty_map(
    db: Session,
    *,
    tenant_id: UUID,
) -> dict[tuple[UUID, UUID | None, UUID], Decimal]:
    """Sum the outstanding reservation hold per (variant, lot, location).
    Lookup table used by ``/inventory/balances`` to compute
    ``available_qty = balance.qty_primary - hold``.

    Lot is part of the key because reservations can pin a specific
    lot; reservations with NULL lot apply to "any lot" at the
    location and use ``lot=None`` in the key. The
    ``InventoryBalance`` row's own ``lot_id`` matches the
    reservation's ``lot_id`` (or both are None) for the deduction.
    """
    rows = db.execute(
        select(
            M.Reservation.product_variant_id,
            M.Reservation.lot_id,
            M.Reservation.location_id,
            func.sum(M.Reservation.reserved_qty - M.Reservation.issued_qty),
        ).where(
            M.Reservation.tenant_id == tenant_id,
            M.Reservation.status.in_(("ACTIVE", "PARTIALLY_ISSUED")),
        ).group_by(
            M.Reservation.product_variant_id,
            M.Reservation.lot_id,
            M.Reservation.location_id,
        )
    ).all()
    return {
        (variant_id, lot_id, location_id): Decimal(str(qty or 0))
        for variant_id, lot_id, location_id, qty in rows
    }
