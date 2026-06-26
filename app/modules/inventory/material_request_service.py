"""Phase MMI-B — Material Request workflow state machine.

Transitions:

    DRAFT ─submit─▶ SUBMITTED ─approve─▶ APPROVED ─reserve─▶ RESERVED
                                  │
                                  ├─reject─▶ REJECTED
                                  │
                                  └─issue─▶ PARTIALLY_ISSUED ─issue─▶ ISSUED ─close─▶ CLOSED
    (any non-terminal except CLOSED/REJECTED) ─cancel─▶ CANCELLED

``issue`` is the only transition with side-effects on stock: it
calls :func:`app.modules.inventory.service.post_movement` once per
line in the body, writing an ``inventory_txn(kind=ISSUE)`` from
``supply_from_location_id`` and updating ``inventory_balance``.

Reservation in MMI-B stamps ``reserved_qty := required_qty`` on
every line — it does **not** reduce ``available_qty`` distinct
from on-hand. The proper reservation engine ships in MMI-E.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as M
from app.modules.inventory import reservation_service as res_service
from app.modules.inventory import service as inv_service


# Allowed predecessor states per transition. Keeps the
# state-machine declarative — adding a new transition is a one-line
# edit + the matching handler below.
_TRANSITIONS: dict[str, set[str]] = {
    "submit":  {"DRAFT"},
    "approve": {"SUBMITTED"},
    "reject":  {"SUBMITTED"},
    "reserve": {"APPROVED"},
    "issue":   {"APPROVED", "RESERVED", "PARTIALLY_ISSUED"},
    "close":   {"ISSUED"},
    "cancel":  {"DRAFT", "SUBMITTED", "APPROVED", "RESERVED", "PARTIALLY_ISSUED"},
}


class WorkflowError(ValueError):
    """Raised when a transition isn't legal in the current state."""


def _get_request(db: Session, request_id: UUID, *, tenant_id: UUID) -> M.MaterialRequest:
    req = db.get(M.MaterialRequest, request_id)
    if req is None or req.tenant_id != tenant_id:
        raise NotFoundError(f"MaterialRequest {request_id} not found")
    return req


def _assert_transition(req: M.MaterialRequest, name: str) -> None:
    if req.status not in _TRANSITIONS[name]:
        raise WorkflowError(
            f"cannot {name} a MaterialRequest in status {req.status}"
        )


def _list_lines(db: Session, req_id: UUID, *, tenant_id: UUID) -> list[M.MaterialRequestLine]:
    return list(db.execute(
        select(M.MaterialRequestLine).where(
            M.MaterialRequestLine.tenant_id == tenant_id,
            M.MaterialRequestLine.material_request_id == req_id,
        ).order_by(M.MaterialRequestLine.line_no)
    ).scalars().all())


def to_out(db: Session, req: M.MaterialRequest, *, tenant_id: UUID) -> dict:
    """Serialise a request with its lines for the API response."""
    lines = _list_lines(db, req.id, tenant_id=tenant_id)
    return {
        "id": req.id,
        "number": req.number,
        "request_type": req.request_type,
        "status": req.status,
        "source_doc_type": req.source_doc_type,
        "source_doc_id": req.source_doc_id,
        "request_from_location_id": req.request_from_location_id,
        "supply_from_location_id": req.supply_from_location_id,
        "machine_id": req.machine_id,
        "production_order_id": req.production_order_id,
        "requested_by_user_id": req.requested_by_user_id,
        "approved_by_user_id": req.approved_by_user_id,
        "requested_at": req.requested_at,
        "approved_at": req.approved_at,
        "issued_at": req.issued_at,
        "closed_at": req.closed_at,
        "notes": req.notes,
        "lines": [
            {
                "id": ln.id,
                "material_request_id": ln.material_request_id,
                "line_no": ln.line_no,
                "product_variant_id": ln.product_variant_id,
                "required_qty": ln.required_qty,
                "reserved_qty": ln.reserved_qty,
                "issued_qty": ln.issued_qty,
                "primary_uom_id": ln.primary_uom_id,
                "need_by_at": ln.need_by_at,
                "notes": ln.notes,
            }
            for ln in lines
        ],
    }


def create_request(
    db: Session,
    payload: dict,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
) -> M.MaterialRequest:
    """Insert a DRAFT request with the supplied lines in one
    transaction. ``status`` is forced to DRAFT regardless of input."""
    lines_payload = payload.pop("lines", [])
    payload["status"] = "DRAFT"
    payload.setdefault("requested_by_user_id", user_id)
    req = M.MaterialRequest(tenant_id=tenant_id, **payload)
    db.add(req)
    db.flush()  # need req.id for the line FKs

    next_line_no = 1
    for ln in lines_payload:
        line_no = ln.get("line_no") or next_line_no
        next_line_no = max(next_line_no, line_no) + 1
        db.add(M.MaterialRequestLine(
            tenant_id=tenant_id,
            material_request_id=req.id,
            line_no=line_no,
            product_variant_id=ln["product_variant_id"],
            required_qty=Decimal(str(ln["required_qty"])),
            primary_uom_id=ln["primary_uom_id"],
            need_by_at=ln.get("need_by_at"),
            notes=ln.get("notes"),
        ))
    db.commit()
    db.refresh(req)
    return req


def add_line(
    db: Session,
    payload: dict,
    *,
    tenant_id: UUID,
) -> M.MaterialRequestLine:
    """Add a line to an existing DRAFT request."""
    req = _get_request(db, payload["material_request_id"], tenant_id=tenant_id)
    if req.status != "DRAFT":
        raise WorkflowError("can only add lines to a DRAFT request")
    line_no = payload.get("line_no")
    if line_no is None:
        existing = _list_lines(db, req.id, tenant_id=tenant_id)
        line_no = (max((ln.line_no for ln in existing), default=0)) + 1
    line = M.MaterialRequestLine(
        tenant_id=tenant_id,
        material_request_id=req.id,
        line_no=line_no,
        product_variant_id=payload["product_variant_id"],
        required_qty=Decimal(str(payload["required_qty"])),
        primary_uom_id=payload["primary_uom_id"],
        need_by_at=payload.get("need_by_at"),
        notes=payload.get("notes"),
    )
    db.add(line)
    db.commit()
    db.refresh(line)
    return line


def update_header(
    db: Session,
    request_id: UUID,
    patch: dict,
    *,
    tenant_id: UUID,
) -> M.MaterialRequest:
    """PATCH the editable subset of a DRAFT request's header."""
    req = _get_request(db, request_id, tenant_id=tenant_id)
    if req.status != "DRAFT":
        raise WorkflowError("can only edit a DRAFT request")
    for k, v in patch.items():
        setattr(req, k, v)
    db.commit()
    db.refresh(req)
    return req


def delete_request(db: Session, request_id: UUID, *, tenant_id: UUID) -> None:
    """Hard-delete a DRAFT request. CASCADE drops the lines."""
    req = _get_request(db, request_id, tenant_id=tenant_id)
    if req.status != "DRAFT":
        raise WorkflowError("can only delete a DRAFT request")
    db.delete(req)
    db.commit()


def submit(db: Session, request_id: UUID, *, tenant_id: UUID) -> M.MaterialRequest:
    req = _get_request(db, request_id, tenant_id=tenant_id)
    _assert_transition(req, "submit")
    if not _list_lines(db, req.id, tenant_id=tenant_id):
        raise WorkflowError("cannot submit a request with no lines")
    req.status = "SUBMITTED"
    req.requested_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(req)
    return req


def approve(
    db: Session,
    request_id: UUID,
    *,
    tenant_id: UUID,
    approver_user_id: UUID | None,
) -> M.MaterialRequest:
    req = _get_request(db, request_id, tenant_id=tenant_id)
    _assert_transition(req, "approve")
    req.status = "APPROVED"
    req.approved_at = datetime.now(timezone.utc)
    req.approved_by_user_id = approver_user_id
    db.commit()
    db.refresh(req)
    return req


def reject(db: Session, request_id: UUID, *, tenant_id: UUID) -> M.MaterialRequest:
    req = _get_request(db, request_id, tenant_id=tenant_id)
    _assert_transition(req, "reject")
    req.status = "REJECTED"
    db.commit()
    db.refresh(req)
    return req


def reserve(db: Session, request_id: UUID, *, tenant_id: UUID) -> M.MaterialRequest:
    """Stamp ``reserved_qty := required_qty - issued_qty`` on every
    line AND create an ACTIVE ``inventory.reservation`` row per
    line (MMI-E integration). Reservations are what reduce
    ``available_qty``; the line column stays as a denorm + UI
    convenience."""
    req = _get_request(db, request_id, tenant_id=tenant_id)
    _assert_transition(req, "reserve")
    if req.supply_from_location_id is None:
        raise WorkflowError(
            "cannot reserve without supply_from_location_id on the request"
        )
    for ln in _list_lines(db, req.id, tenant_id=tenant_id):
        outstanding = ln.required_qty - ln.issued_qty
        if outstanding <= 0:
            continue
        ln.reserved_qty = outstanding
        res_service.reserve_for_request(
            db, tenant_id=tenant_id, material_request=req, line=ln, qty=outstanding,
        )
    req.status = "RESERVED"
    db.commit()
    db.refresh(req)
    return req


def issue(
    db: Session,
    request_id: UUID,
    issues: list[dict],
    *,
    tenant_id: UUID,
    cost_centre_id: UUID | None = None,
) -> M.MaterialRequest:
    """Post one ``inventory_txn(ISSUE)`` per body line, decrement the
    matching ``inventory_balance``, and bump ``issued_qty`` on the
    request line. Advances status to ``PARTIALLY_ISSUED`` or
    ``ISSUED`` based on cumulative ``issued_qty`` vs ``required_qty``."""
    req = _get_request(db, request_id, tenant_id=tenant_id)
    _assert_transition(req, "issue")
    if req.supply_from_location_id is None:
        raise WorkflowError(
            "cannot issue without supply_from_location_id on the request"
        )

    # Pre-load lines into a {id → line} map for O(1) lookups.
    line_by_id: dict[UUID, M.MaterialRequestLine] = {
        ln.id: ln for ln in _list_lines(db, req.id, tenant_id=tenant_id)
    }

    for body in issues:
        ln = line_by_id.get(body["line_id"])
        if ln is None:
            raise WorkflowError(f"line {body['line_id']} not on request {req.id}")
        qty = Decimal(str(body["qty"]))
        new_issued = ln.issued_qty + qty
        if new_issued > ln.required_qty:
            raise WorkflowError(
                f"issuing {qty} would exceed required {ln.required_qty} on line {ln.line_no}"
            )
        # post_movement does its own commit; we let it handle the txn
        # + balance update in a single SQL transaction.
        inv_service.post_movement(db, tenant_id=tenant_id, payload={
            "kind": "ISSUE",
            "product_variant_id": ln.product_variant_id,
            "lot_id": body.get("lot_id"),
            "location_id": req.supply_from_location_id,
            "qty_primary": qty,
            "primary_uom_id": ln.primary_uom_id,
            "reference_type": "material_request",
            "reference_id": str(req.id),
            # Per-line cost centre overrides the call-level default
            # (e.g. a kitchen MR charged to the Kitchen cost centre).
            "cost_centre_id": body.get("cost_centre_id") or cost_centre_id,
        })
        # post_movement committed; reload the line via the still-open
        # session and bump issued_qty.
        ln = db.get(M.MaterialRequestLine, ln.id)
        ln.issued_qty = new_issued
        line_by_id[ln.id] = ln
        # MMI-E — consume against the matching reservation if one
        # exists (no-op if the operator went APPROVED → ISSUE
        # without RESERVE). ReservationError → WorkflowError so the
        # handler still 409s cleanly.
        try:
            res_service.consume_for_line(
                db, tenant_id=tenant_id,
                source_doc_type="material_request",
                source_doc_id=req.id,
                source_line_id=ln.id,
                qty=qty,
            )
        except res_service.ReservationError as e:
            raise WorkflowError(str(e)) from e
        db.commit()

    # Recompute status against the (refreshed) lines.
    db.refresh(req)
    final_lines = _list_lines(db, req.id, tenant_id=tenant_id)
    fully = all(ln.issued_qty >= ln.required_qty for ln in final_lines)
    any_issued = any(ln.issued_qty > 0 for ln in final_lines)
    if fully:
        req.status = "ISSUED"
        req.issued_at = datetime.now(timezone.utc)
    elif any_issued:
        req.status = "PARTIALLY_ISSUED"
    db.commit()
    db.refresh(req)
    return req


def close(db: Session, request_id: UUID, *, tenant_id: UUID) -> M.MaterialRequest:
    req = _get_request(db, request_id, tenant_id=tenant_id)
    _assert_transition(req, "close")
    # MMI-E — release any active reservations backing this request.
    # ``consume_for_line`` marks them CLOSED on full issue, but
    # defensively release any stragglers so ``available_qty`` stays
    # accurate.
    res_service.release_for_source(
        db, tenant_id=tenant_id,
        source_doc_type="material_request",
        source_doc_id=req.id,
    )
    req.status = "CLOSED"
    req.closed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(req)
    return req


def cancel(db: Session, request_id: UUID, *, tenant_id: UUID) -> M.MaterialRequest:
    req = _get_request(db, request_id, tenant_id=tenant_id)
    _assert_transition(req, "cancel")
    # MMI-E — release any active reservations backing this request.
    res_service.release_for_source(
        db, tenant_id=tenant_id,
        source_doc_type="material_request",
        source_doc_id=req.id,
    )
    req.status = "CANCELLED"
    db.commit()
    db.refresh(req)
    return req


def list_requests(
    db: Session,
    *,
    tenant_id: UUID,
    status: str | None = None,
    limit: int = 200,
) -> list[M.MaterialRequest]:
    stmt = select(M.MaterialRequest).where(
        M.MaterialRequest.tenant_id == tenant_id
    ).order_by(M.MaterialRequest.created_at.desc())
    if status:
        stmt = stmt.where(M.MaterialRequest.status == status)
    return list(db.execute(stmt.limit(limit)).scalars().all())
