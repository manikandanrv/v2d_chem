"""Phase MMI-C — Stock Count workflow state machine.

The table + status enum already shipped in MMI-A (CRUD-only). This
phase wires the transitions:

    PLANNED → IN_COUNT → VARIANCE_REVIEW → APPROVED → POSTED → CLOSED
       │
       └──cancel──▶ CANCELLED  (from any non-terminal pre-POSTED)

The FROZEN state from the enum stays unused this phase — the
freeze workflow that blocks writes at the location ships later.
Variance posting (writing ``inventory_txn(kind=ADJUST)`` per
non-zero line variance) is also deferred; ``post`` here is a
status flip + ``posted_at`` stamp only. The IAM catalog
description says "Post a count → emit ADJUST txns" which
remains the eventual target; this phase ships the workflow
shape so policies + UI can be written today.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as M
from app.modules.inventory import service as inv_service


_TRANSITIONS: dict[str, set[str]] = {
    "start":   {"PLANNED"},
    "review":  {"IN_COUNT"},
    "approve": {"VARIANCE_REVIEW"},
    "post":    {"APPROVED"},
    "close":   {"POSTED"},
    "cancel":  {"PLANNED", "IN_COUNT", "VARIANCE_REVIEW", "APPROVED"},
    # MMI-UX1: reopen lets the operator correct a wrong count after
    # POST. The next post emits an ADJUST txn for **only the delta**
    # since the prior post (tracked via line.posted_variance_qty).
    "reopen":  {"POSTED"},
}


class WorkflowError(ValueError):
    """Transition isn't legal in the current state."""


def _get_count(db: Session, count_id: UUID, *, tenant_id: UUID) -> M.StockCount:
    sc = db.get(M.StockCount, count_id)
    if sc is None or sc.tenant_id != tenant_id:
        raise NotFoundError(f"StockCount {count_id} not found")
    return sc


def _assert(sc: M.StockCount, name: str) -> None:
    if sc.status not in _TRANSITIONS[name]:
        raise WorkflowError(
            f"cannot {name} a StockCount in status {sc.status}"
        )


def _list_lines(db: Session, sc_id: UUID, *, tenant_id: UUID) -> list[M.StockCountLine]:
    return list(db.execute(
        select(M.StockCountLine).where(
            M.StockCountLine.tenant_id == tenant_id,
            M.StockCountLine.stock_count_id == sc_id,
        )
    ).scalars().all())


def _recompute_variances(db: Session, sc_id: UUID, *, tenant_id: UUID) -> None:
    """Walk the count's lines and stamp ``variance_qty := counted - system``
    so reviewers see deltas without doing the math client-side."""
    for ln in _list_lines(db, sc_id, tenant_id=tenant_id):
        if ln.counted_qty is None:
            ln.variance_qty = None
        else:
            ln.variance_qty = Decimal(str(ln.counted_qty)) - Decimal(str(ln.system_qty))


def start(db: Session, count_id: UUID, *, tenant_id: UUID) -> M.StockCount:
    """PLANNED → IN_COUNT. Operators can now fill in counted_qty."""
    sc = _get_count(db, count_id, tenant_id=tenant_id)
    _assert(sc, "start")
    sc.status = "IN_COUNT"
    db.commit()
    db.refresh(sc)
    return sc


def review(db: Session, count_id: UUID, *, tenant_id: UUID) -> M.StockCount:
    """IN_COUNT → VARIANCE_REVIEW. Computes ``variance_qty`` per line."""
    sc = _get_count(db, count_id, tenant_id=tenant_id)
    _assert(sc, "review")
    _recompute_variances(db, sc.id, tenant_id=tenant_id)
    sc.status = "VARIANCE_REVIEW"
    sc.counted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(sc)
    return sc


def approve(db: Session, count_id: UUID, *, tenant_id: UUID) -> M.StockCount:
    """VARIANCE_REVIEW → APPROVED. Lines are now frozen; the next
    action is ``post`` to emit adjustment txns (deferred to a
    later phase) or ``cancel`` to discard."""
    sc = _get_count(db, count_id, tenant_id=tenant_id)
    _assert(sc, "approve")
    sc.status = "APPROVED"
    db.commit()
    db.refresh(sc)
    return sc


def post(db: Session, count_id: UUID, *, tenant_id: UUID) -> M.StockCount:
    """APPROVED → POSTED.

    MMI-UX1: each line with a counted_qty + variance now emits an
    ``inventory_txn(kind=ADJUST, qty_primary=variance - posted_variance)``
    at the count's location, then stamps the line's
    ``posted_variance_qty := variance_qty``. On a fresh post that
    means the full variance is written; on a re-post after
    ``reopen`` only the delta is written (so historical adjustments
    don't double-count).
    """
    sc = _get_count(db, count_id, tenant_id=tenant_id)
    _assert(sc, "post")

    for ln in _list_lines(db, sc.id, tenant_id=tenant_id):
        if ln.counted_qty is None or ln.variance_qty is None:
            continue
        prior = ln.posted_variance_qty or Decimal("0")
        delta = Decimal(str(ln.variance_qty)) - Decimal(str(prior))
        if delta == 0:
            continue
        # Sign matches qty_delta convention: positive adds stock,
        # negative removes. post_movement applies it to the balance
        # at the count's location.
        inv_service.post_movement(db, tenant_id=tenant_id, payload={
            "kind": "ADJUST",
            "product_variant_id": ln.product_variant_id,
            "lot_id": ln.lot_id,
            "location_id": sc.location_id,
            "qty_primary": delta,
            "primary_uom_id": ln.primary_uom_id,
            "reference_type": "stock_count",
            "reference_id": str(sc.id),
        })
        # post_movement committed; refresh the line + update the
        # posted-variance marker so a subsequent reopen + re-post
        # only emits the next delta.
        ln = db.get(M.StockCountLine, ln.id)
        ln.posted_variance_qty = Decimal(str(ln.variance_qty))
        db.commit()

    db.refresh(sc)
    sc.status = "POSTED"
    sc.posted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(sc)
    return sc


def reopen(db: Session, count_id: UUID, *, tenant_id: UUID) -> M.StockCount:
    """POSTED → VARIANCE_REVIEW. Lets the operator correct an
    incorrect count. The ``posted_variance_qty`` snapshot on each
    line is left untouched so the next post writes only the delta
    relative to what was already booked."""
    sc = _get_count(db, count_id, tenant_id=tenant_id)
    _assert(sc, "reopen")
    sc.status = "VARIANCE_REVIEW"
    # posted_at intentionally left alone — it's the audit
    # timestamp of the last actual posting.
    db.commit()
    db.refresh(sc)
    return sc


def close(db: Session, count_id: UUID, *, tenant_id: UUID) -> M.StockCount:
    """POSTED → CLOSED. Terminal."""
    sc = _get_count(db, count_id, tenant_id=tenant_id)
    _assert(sc, "close")
    sc.status = "CLOSED"
    db.commit()
    db.refresh(sc)
    return sc


def cancel(db: Session, count_id: UUID, *, tenant_id: UUID) -> M.StockCount:
    """Any non-terminal pre-POSTED state → CANCELLED. Terminal."""
    sc = _get_count(db, count_id, tenant_id=tenant_id)
    _assert(sc, "cancel")
    sc.status = "CANCELLED"
    db.commit()
    db.refresh(sc)
    return sc
