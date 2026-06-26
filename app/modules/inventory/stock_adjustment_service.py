"""Phase MMI-D — Stock Adjustment / Wastage doc workflow.

State machine:

    DRAFT → SUBMITTED → APPROVED → POSTED
              │
              ├─reject─▶ REJECTED
              │
    (DRAFT|SUBMITTED|APPROVED) ─cancel─▶ CANCELLED

``post`` is the side-effecting transition: writes one
``inventory_txn(kind=ADJUST, qty_primary=line.qty_delta)`` per
line at the doc's location and updates ``inventory_balance``.
The line's ``inventory_txn_id`` is stamped back so the lineage
is queryable. The existing
``inventory_balance.ck_inventory_balance_nonneg`` CHECK catches
over-deduction (the post returns 409 with the source error).

Wastage Declarations are an ``adjustment_type=WASTAGE`` filter
on top of the same code path — no separate workflow.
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
    "submit":  {"DRAFT"},
    "approve": {"SUBMITTED"},
    "reject":  {"SUBMITTED"},
    "post":    {"APPROVED"},
    "cancel":  {"DRAFT", "SUBMITTED", "APPROVED"},
}


class WorkflowError(ValueError):
    """Transition isn't legal in the current state."""


def _get_doc(db: Session, doc_id: UUID, *, tenant_id: UUID) -> M.StockAdjustmentDoc:
    doc = db.get(M.StockAdjustmentDoc, doc_id)
    if doc is None or doc.tenant_id != tenant_id:
        raise NotFoundError(f"StockAdjustmentDoc {doc_id} not found")
    return doc


def _assert(doc: M.StockAdjustmentDoc, name: str) -> None:
    if doc.status not in _TRANSITIONS[name]:
        raise WorkflowError(
            f"cannot {name} a StockAdjustmentDoc in status {doc.status}"
        )


def _list_lines(db: Session, doc_id: UUID, *, tenant_id: UUID) -> list[M.StockAdjustmentDocLine]:
    return list(db.execute(
        select(M.StockAdjustmentDocLine).where(
            M.StockAdjustmentDocLine.tenant_id == tenant_id,
            M.StockAdjustmentDocLine.stock_adjustment_doc_id == doc_id,
        ).order_by(M.StockAdjustmentDocLine.line_no)
    ).scalars().all())


def to_out(db: Session, doc: M.StockAdjustmentDoc, *, tenant_id: UUID) -> dict:
    """Serialise with lines for the API response."""
    return {
        "id": doc.id,
        "number": doc.number,
        "adjustment_type": doc.adjustment_type,
        "status": doc.status,
        "location_id": doc.location_id,
        "reason_code": doc.reason_code,
        "notes": doc.notes,
        "source_doc_type": doc.source_doc_type,
        "source_doc_id": doc.source_doc_id,
        "requested_by_user_id": doc.requested_by_user_id,
        "approved_by_user_id": doc.approved_by_user_id,
        "requested_at": doc.requested_at,
        "approved_at": doc.approved_at,
        "posted_at": doc.posted_at,
        "lines": [
            {
                "id": ln.id,
                "stock_adjustment_doc_id": ln.stock_adjustment_doc_id,
                "line_no": ln.line_no,
                "product_variant_id": ln.product_variant_id,
                "lot_id": ln.lot_id,
                "qty_delta": ln.qty_delta,
                "primary_uom_id": ln.primary_uom_id,
                "inventory_txn_id": ln.inventory_txn_id,
                "notes": ln.notes,
            }
            for ln in _list_lines(db, doc.id, tenant_id=tenant_id)
        ],
    }


def create_doc(
    db: Session,
    payload: dict,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    force_type: str | None = None,
) -> M.StockAdjustmentDoc:
    """Insert a DRAFT adjustment with its lines.

    ``force_type`` lets the wastage-declarations API surface override
    the operator-supplied ``adjustment_type`` to WASTAGE so callers
    can't accidentally create a non-wastage doc through it.
    """
    lines_payload = payload.pop("lines", [])
    if force_type is not None:
        payload["adjustment_type"] = force_type
    payload["status"] = "DRAFT"
    payload.setdefault("requested_by_user_id", user_id)
    doc = M.StockAdjustmentDoc(tenant_id=tenant_id, **payload)
    db.add(doc)
    db.flush()

    next_line_no = 1
    for ln in lines_payload:
        line_no = ln.get("line_no") or next_line_no
        next_line_no = max(next_line_no, line_no) + 1
        delta = Decimal(str(ln["qty_delta"]))
        if delta == 0:
            raise WorkflowError("qty_delta must be non-zero")
        db.add(M.StockAdjustmentDocLine(
            tenant_id=tenant_id,
            stock_adjustment_doc_id=doc.id,
            line_no=line_no,
            product_variant_id=ln["product_variant_id"],
            lot_id=ln.get("lot_id"),
            qty_delta=delta,
            primary_uom_id=ln["primary_uom_id"],
            notes=ln.get("notes"),
        ))
    db.commit()
    db.refresh(doc)
    return doc


def add_line(db: Session, payload: dict, *, tenant_id: UUID) -> M.StockAdjustmentDocLine:
    doc = _get_doc(db, payload["stock_adjustment_doc_id"], tenant_id=tenant_id)
    if doc.status != "DRAFT":
        raise WorkflowError("can only add lines to a DRAFT adjustment")
    delta = Decimal(str(payload["qty_delta"]))
    if delta == 0:
        raise WorkflowError("qty_delta must be non-zero")
    line_no = payload.get("line_no")
    if line_no is None:
        existing = _list_lines(db, doc.id, tenant_id=tenant_id)
        line_no = (max((ln.line_no for ln in existing), default=0)) + 1
    line = M.StockAdjustmentDocLine(
        tenant_id=tenant_id,
        stock_adjustment_doc_id=doc.id,
        line_no=line_no,
        product_variant_id=payload["product_variant_id"],
        lot_id=payload.get("lot_id"),
        qty_delta=delta,
        primary_uom_id=payload["primary_uom_id"],
        notes=payload.get("notes"),
    )
    db.add(line)
    db.commit()
    db.refresh(line)
    return line


def update_header(
    db: Session,
    doc_id: UUID,
    patch: dict,
    *,
    tenant_id: UUID,
) -> M.StockAdjustmentDoc:
    doc = _get_doc(db, doc_id, tenant_id=tenant_id)
    if doc.status != "DRAFT":
        raise WorkflowError("can only edit a DRAFT adjustment")
    for k, v in patch.items():
        setattr(doc, k, v)
    db.commit()
    db.refresh(doc)
    return doc


def delete_doc(db: Session, doc_id: UUID, *, tenant_id: UUID) -> None:
    doc = _get_doc(db, doc_id, tenant_id=tenant_id)
    if doc.status != "DRAFT":
        raise WorkflowError("can only delete a DRAFT adjustment")
    db.delete(doc)
    db.commit()


def submit(db: Session, doc_id: UUID, *, tenant_id: UUID) -> M.StockAdjustmentDoc:
    doc = _get_doc(db, doc_id, tenant_id=tenant_id)
    _assert(doc, "submit")
    if not _list_lines(db, doc.id, tenant_id=tenant_id):
        raise WorkflowError("cannot submit an adjustment with no lines")
    doc.status = "SUBMITTED"
    doc.requested_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(doc)
    return doc


def approve(
    db: Session,
    doc_id: UUID,
    *,
    tenant_id: UUID,
    approver_user_id: UUID | None,
) -> M.StockAdjustmentDoc:
    doc = _get_doc(db, doc_id, tenant_id=tenant_id)
    _assert(doc, "approve")
    doc.status = "APPROVED"
    doc.approved_at = datetime.now(timezone.utc)
    doc.approved_by_user_id = approver_user_id
    db.commit()
    db.refresh(doc)
    return doc


def reject(db: Session, doc_id: UUID, *, tenant_id: UUID) -> M.StockAdjustmentDoc:
    doc = _get_doc(db, doc_id, tenant_id=tenant_id)
    _assert(doc, "reject")
    doc.status = "REJECTED"
    db.commit()
    db.refresh(doc)
    return doc


def post(db: Session, doc_id: UUID, *, tenant_id: UUID) -> M.StockAdjustmentDoc:
    """APPROVED → POSTED. Writes one inventory_txn(kind=ADJUST) per
    line at the doc's location and updates inventory_balance.

    The balance non-negative CHECK catches over-deduction; the
    error bubbles up as a WorkflowError (handler maps it to 409)."""
    doc = _get_doc(db, doc_id, tenant_id=tenant_id)
    _assert(doc, "post")
    lines = _list_lines(db, doc.id, tenant_id=tenant_id)
    if not lines:
        raise WorkflowError("cannot post an adjustment with no lines")

    for ln in lines:
        try:
            result = inv_service.post_movement(db, tenant_id=tenant_id, payload={
                "kind": "ADJUST",
                "product_variant_id": ln.product_variant_id,
                "lot_id": ln.lot_id,
                "location_id": doc.location_id,
                "qty_primary": ln.qty_delta,
                "primary_uom_id": ln.primary_uom_id,
                "reference_type": "stock_adjustment_doc",
                "reference_id": str(doc.id),
            })
        except ValueError as e:
            # ``_apply_balance`` raises ValueError on negative-stock;
            # post_movement already rolled back. Surface as workflow.
            raise WorkflowError(f"adjustment post failed on line {ln.line_no}: {e}") from e
        # post_movement committed; reload the line and stamp the txn id.
        ln = db.get(M.StockAdjustmentDocLine, ln.id)
        ln.inventory_txn_id = result["txn_id"]
        db.commit()

    db.refresh(doc)
    doc.status = "POSTED"
    doc.posted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(doc)
    return doc


def cancel(db: Session, doc_id: UUID, *, tenant_id: UUID) -> M.StockAdjustmentDoc:
    doc = _get_doc(db, doc_id, tenant_id=tenant_id)
    _assert(doc, "cancel")
    doc.status = "CANCELLED"
    db.commit()
    db.refresh(doc)
    return doc


def list_docs(
    db: Session,
    *,
    tenant_id: UUID,
    adjustment_type: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> list[M.StockAdjustmentDoc]:
    stmt = select(M.StockAdjustmentDoc).where(
        M.StockAdjustmentDoc.tenant_id == tenant_id
    ).order_by(M.StockAdjustmentDoc.created_at.desc())
    if adjustment_type:
        stmt = stmt.where(M.StockAdjustmentDoc.adjustment_type == adjustment_type)
    if status:
        stmt = stmt.where(M.StockAdjustmentDoc.status == status)
    return list(db.execute(stmt.limit(limit)).scalars().all())
