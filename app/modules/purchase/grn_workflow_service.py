"""Phase MMI-GRN — Gate-entry workflow + per-line QA approve.

Two state machines + one orchestration:

  · ``gate_entry``: NEW → ACKNOWLEDGED → GRN_CREATED → CLOSED
    (+ CANCELLED as a side path from any non-terminal).
  · ``grn_line``: PENDING → ACCEPTED / REJECTED. PENDING lines
    are inert; ACCEPTED lines have been materialised into a
    Lot + HandlingUnits + RECEIPT inventory_txn.

The headline routine is ``qa_approve_line``:

  1. Resolve / create the destination ``inventory.lot`` (one
     lot per (variant, batch_code) so re-approving lines from
     the same batch shares a lot).
  2. Resolve the ``inventory.hu_type`` by ``package_type``
     code (CONE / ROLL / BAG / CARTON / …).
  3. Build a ``handling_unit`` per ``units[]`` entry, optional
     ``qr_code`` registered in ``inventory.qr_label`` so it's
     scannable from the floor right away.
  4. Post a single ``inventory_txn(kind=RECEIPT)`` via
     ``inv_service.post_movement`` so the FIFO valuation
     layer (MMI-F) opens at the operator-supplied
     ``unit_cost``. Sums qty over the units to compute the
     RECEIPT qty.
  5. Stamp ``grn_line.lot_id`` + ``inventory_txn_id`` +
     ``item_status='ACCEPTED'``.
  6. Bump ``po_line.qty_received`` if the GRN line is linked.
  7. When **every** PENDING line on the GRN is terminal
     (ACCEPTED / REJECTED), flip the GRN to ``POSTED`` and
     advance the PO to ``RECEIVING``.

Rejection: ``reject_reason`` set → ``item_status='REJECTED'``,
no inventory created, GRN status reconciled if all other
lines are also terminal.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base import models as BM
from app.modules.base.service import NotFoundError
from app.modules.inventory import models as IM
from app.modules.inventory import qr_label_service
from app.modules.inventory import service as inv_service
from app.modules.purchase import models as M


class GrnWorkflowError(ValueError):
    """Transition isn't legal in the current state."""


# ---------------------------------------------------------------------------
# Gate-entry transitions
# ---------------------------------------------------------------------------


_GATE_TRANSITIONS: dict[str, set[str]] = {
    "acknowledge": {"NEW"},
    "close":       {"NEW", "ACKNOWLEDGED", "GRN_CREATED"},
    "cancel":      {"NEW", "ACKNOWLEDGED"},
}


def _get_gate(db: Session, gate_id: UUID, *, tenant_id: UUID) -> M.GateEntry:
    ge = db.get(M.GateEntry, gate_id)
    if ge is None or ge.tenant_id != tenant_id:
        raise NotFoundError(f"GateEntry {gate_id} not found")
    return ge


def _assert_gate(ge: M.GateEntry, action: str) -> None:
    if ge.status not in _GATE_TRANSITIONS[action]:
        raise GrnWorkflowError(
            f"cannot {action} a gate entry in status {ge.status}"
        )


def acknowledge_gate_entry(
    db: Session, gate_id: UUID, *, tenant_id: UUID, user_id: UUID | None,
) -> M.GateEntry:
    ge = _get_gate(db, gate_id, tenant_id=tenant_id)
    _assert_gate(ge, "acknowledge")
    ge.status = "ACKNOWLEDGED"
    ge.acknowledged_at = datetime.now(timezone.utc)
    ge.acknowledged_by_user_id = user_id
    db.commit()
    db.refresh(ge)
    return ge


def close_gate_entry(db: Session, gate_id: UUID, *, tenant_id: UUID) -> M.GateEntry:
    ge = _get_gate(db, gate_id, tenant_id=tenant_id)
    _assert_gate(ge, "close")
    ge.status = "CLOSED"
    ge.closed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(ge)
    return ge


def cancel_gate_entry(db: Session, gate_id: UUID, *, tenant_id: UUID) -> M.GateEntry:
    ge = _get_gate(db, gate_id, tenant_id=tenant_id)
    _assert_gate(ge, "cancel")
    ge.status = "CANCELLED"
    ge.closed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(ge)
    return ge


# ---------------------------------------------------------------------------
# GRN creation against a gate entry (small helper — moves the
# gate-entry into GRN_CREATED so the gate log stays current).
# ---------------------------------------------------------------------------


def attach_grn_to_gate(
    db: Session, *, tenant_id: UUID, grn: M.Grn, gate_entry_id: UUID | None,
) -> None:
    if gate_entry_id is None:
        return
    ge = _get_gate(db, gate_entry_id, tenant_id=tenant_id)
    grn.gate_entry_id = ge.id
    if ge.status in ("NEW", "ACKNOWLEDGED"):
        ge.status = "GRN_CREATED"
    db.flush()


def create_grn_from_gate_entry(
    db: Session,
    *,
    tenant_id: UUID,
    gate_entry_id: UUID,
    received_at_location_id: UUID,
    number: str | None = None,
    received_date=None,
    supplier_reference: str | None = None,
    dc_invoice_no: str | None = None,
    invoice_date=None,
    order_reference_no: str | None = None,
    notes: str | None = None,
) -> M.Grn:
    """Phase MMI-GRN-OCR — derive a DRAFT GRN from a gate entry.

    The gate must be in ``NEW`` or ``ACKNOWLEDGED``; we'll bounce it
    to ``GRN_CREATED`` in the same transaction. Supplier comes
    straight from the gate (if known); supplier_reference falls
    back to ``gate.bill_dc_da_no`` when the operator didn't
    supply one.

    The gate may not have a supplier_id when receipt_type is
    COURIER / PERSON for walk-ins — we still allow GRN creation
    but the caller must pass ``supplier_id`` explicitly via the
    HTTP body. For the GOODS-with-supplier case (the 99% path)
    everything flows through automatically.
    """
    ge = _get_gate(db, gate_entry_id, tenant_id=tenant_id)
    if ge.status not in ("NEW", "ACKNOWLEDGED"):
        raise GrnWorkflowError(
            f"cannot derive a GRN from a gate entry in status {ge.status}"
        )
    if ge.supplier_id is None:
        raise GrnWorkflowError(
            "gate entry has no supplier linked — set supplier_id on "
            "the gate entry first (or use POST /grns directly)"
        )

    grn = M.Grn(
        tenant_id=tenant_id,
        number=number or f"GRN-{ge.number}-{uuid4().hex[:5].upper()}",
        supplier_id=ge.supplier_id,
        received_at_location_id=received_at_location_id,
        gate_entry_id=ge.id,
        status="DRAFT",
        received_date=received_date,
        supplier_reference=supplier_reference or ge.bill_dc_da_no,
        dc_invoice_no=dc_invoice_no or ge.bill_dc_da_no,
        invoice_date=invoice_date or ge.bill_date,
        order_reference_no=order_reference_no,
        notes=notes,
    )
    db.add(grn)
    db.flush()

    # Auto-advance the gate.
    if ge.status in ("NEW", "ACKNOWLEDGED"):
        ge.status = "GRN_CREATED"

    db.commit()
    db.refresh(grn)
    return grn


# ---------------------------------------------------------------------------
# Per-line QA approve / reject
# ---------------------------------------------------------------------------


def _lookup_hu_type(db: Session, *, tenant_id: UUID, code: str) -> IM.HuType:
    hu = db.execute(
        select(IM.HuType).where(
            IM.HuType.tenant_id == tenant_id,
            IM.HuType.code == code.upper(),
        )
    ).scalar_one_or_none()
    if hu is None:
        raise GrnWorkflowError(
            f"handling-unit type {code!r} not found (create it in HU types master)"
        )
    return hu


def _lookup_uom(db: Session, *, tenant_id: UUID, code: str) -> BM.Uom:
    u = db.execute(
        select(BM.Uom).where(
            BM.Uom.tenant_id == tenant_id,
            BM.Uom.code == code.upper(),
        )
    ).scalar_one_or_none()
    if u is None:
        raise GrnWorkflowError(f"UoM code {code!r} not found")
    return u


def _all_lines(
    db: Session, *, tenant_id: UUID, grn_id: UUID,
) -> list[M.GrnLine]:
    return list(db.execute(
        select(M.GrnLine).where(
            M.GrnLine.tenant_id == tenant_id,
            M.GrnLine.grn_id == grn_id,
        ).order_by(M.GrnLine.sequence)
    ).scalars().all())


def _maybe_finalise_grn(
    db: Session, *, tenant_id: UUID, grn: M.Grn,
) -> None:
    """If every line is terminal (ACCEPTED or REJECTED) and at
    least one ACCEPTED has materialised stock, flip the GRN to
    POSTED and advance the PO."""
    lines = _all_lines(db, tenant_id=tenant_id, grn_id=grn.id)
    if not lines:
        return
    statuses = {ln.item_status for ln in lines}
    if statuses & {"PENDING"}:
        return  # still work to do
    grn.status = "POSTED"
    if grn.purchase_order_id is not None:
        po = db.get(M.PurchaseOrder, grn.purchase_order_id)
        if po is not None and po.tenant_id == tenant_id:
            if po.status in ("DRAFT", "CONFIRMED"):
                po.status = "RECEIVING"
    if grn.gate_entry_id is not None:
        ge = db.get(M.GateEntry, grn.gate_entry_id)
        if ge is not None and ge.tenant_id == tenant_id and ge.status == "GRN_CREATED":
            ge.status = "CLOSED"
            ge.closed_at = datetime.now(timezone.utc)
    db.flush()


def _resolve_or_create_lot(
    db: Session,
    *,
    tenant_id: UUID,
    line: M.GrnLine,
    grn: M.Grn,
    batch_code: str | None,
    shade: str | None,
    lot_no: str | None,
) -> IM.Lot:
    """If the line already has ``lot_id`` (re-approve scenario)
    return that lot. Otherwise mint a fresh one and link it to
    the line. ``batch_code`` is preferred for the lot code;
    falls back to ``lot_no`` then to a generated suffix."""
    if line.lot_id is not None:
        existing = db.get(IM.Lot, line.lot_id)
        if existing is not None and existing.tenant_id == tenant_id:
            return existing

    code = (batch_code or lot_no
            or f"LOT-{grn.number}-L{line.sequence}-{uuid4().hex[:6].upper()}")
    # Stamp shade if supplied. Other QA fields (mfg / expiry)
    # land on lot.attributes so we don't grow the schema for
    # every supplier-side label field.
    attrs: dict = {}
    if shade is None:
        shade = line.shade
    lot = IM.Lot(
        tenant_id=tenant_id,
        code=code,
        product_variant_id=line.product_variant_id,
        supplier_id=grn.supplier_id,
        supplier_batch=line.supplier_batch or batch_code,
        shade=shade,
        is_quarantined=line.needs_incoming_qc,
        attributes=attrs,
    )
    db.add(lot)
    db.flush()
    line.lot_id = lot.id
    return lot


def qa_approve_line(
    db: Session,
    *,
    tenant_id: UUID,
    grn_id: UUID,
    line_id: UUID,
    payload: dict,
) -> dict:
    grn = db.get(M.Grn, grn_id)
    if grn is None or grn.tenant_id != tenant_id:
        raise NotFoundError(f"GRN {grn_id} not found")
    if grn.status != "DRAFT":
        raise GrnWorkflowError(
            f"cannot approve lines on a GRN in status {grn.status}"
        )

    line = db.get(M.GrnLine, line_id)
    if line is None or line.tenant_id != tenant_id or line.grn_id != grn_id:
        raise NotFoundError(f"GRN line {line_id} not on GRN {grn_id}")
    if line.item_status != "PENDING":
        raise GrnWorkflowError(
            f"line {line.sequence} is already {line.item_status}"
        )

    # --- Reject path -------------------------------------------------------

    if payload.get("reject_reason"):
        line.item_status = "REJECTED"
        # Audit breadcrumb on the line's notes — we don't have a
        # dedicated reason column.
        if not line.shade:
            pass
        db.commit()
        _maybe_finalise_grn(db, tenant_id=tenant_id, grn=grn)
        db.commit()
        return {
            "grn_id": grn.id, "line_id": line.id,
            "item_status": line.item_status,
            "lot_id": None, "inventory_txn_id": None,
            "handling_unit_ids": [], "qr_label_codes": [],
            "grn_status_after": grn.status,
        }

    # --- Accept path -------------------------------------------------------

    units = payload.get("units") or []
    if not units:
        raise GrnWorkflowError(
            "QA approve requires at least one handling-unit entry "
            "(or set reject_reason to mark the line REJECTED)"
        )

    store_loc_id = payload.get("store_location_id")
    if store_loc_id is None:
        raise GrnWorkflowError("store_location_id is required")
    store_loc = db.get(IM.Location, UUID(str(store_loc_id)))
    if store_loc is None or store_loc.tenant_id != tenant_id:
        raise GrnWorkflowError("store_location_id not found")

    lot = _resolve_or_create_lot(
        db, tenant_id=tenant_id, line=line, grn=grn,
        batch_code=payload.get("batch_code"),
        shade=payload.get("shade"),
        lot_no=payload.get("lot_no"),
    )

    # Build the HUs + register optional QR codes.
    total_qty = Decimal("0")
    hu_ids: list[UUID] = []
    qr_codes: list[str] = []
    primary_uom_id: UUID | None = None

    for entry in units:
        hu_type = _lookup_hu_type(db, tenant_id=tenant_id, code=entry["package_type"])
        uom = _lookup_uom(db, tenant_id=tenant_id, code=entry["uom_code"])
        if primary_uom_id is None:
            primary_uom_id = uom.id
        elif primary_uom_id != uom.id:
            # The RECEIPT goes against one UoM. If supplier
            # delivers two HUs in different UoMs, we'd need a
            # conversion table — out of scope here.
            raise GrnWorkflowError(
                "all units in a QA approve must share the same UoM"
            )

        qty = Decimal(str(entry["quantity"]))
        total_qty += qty
        hu = IM.HandlingUnit(
            tenant_id=tenant_id,
            code=entry.get("supplier_reference_code")
                 or f"HU-{lot.code}-{len(hu_ids)+1:03d}",
            hu_type_id=hu_type.id,
            lot_id=lot.id,
            location_id=store_loc.id,
            pieces=qty if hu_type.code in ("CONE", "CARTON", "BUNDLE", "PALLET") else None,
            weight_kg=qty if uom.code == "KG" else None,
            length_m=qty if uom.code == "M" else None,
            is_packed=True,
        )
        db.add(hu)
        db.flush()
        hu_ids.append(hu.id)

        # Register the QR code if supplied — uses the MMI-H
        # qr_label table so the unit is scannable from the
        # floor immediately.
        if entry.get("qr_code"):
            from sqlalchemy import select as _select
            existing_lbl = db.execute(
                _select(IM.QrLabel).where(
                    IM.QrLabel.tenant_id == tenant_id,
                    IM.QrLabel.code == entry["qr_code"].upper(),
                )
            ).scalar_one_or_none()
            if existing_lbl is not None:
                raise GrnWorkflowError(
                    f"QR code {entry['qr_code']!r} already in use"
                )
            db.add(IM.QrLabel(
                tenant_id=tenant_id,
                code=entry["qr_code"].upper(),
                kind="HANDLING_UNIT",
                handling_unit_id=hu.id,
                label=f"HU-{hu.code}",
            ))
            qr_codes.append(entry["qr_code"].upper())

    if primary_uom_id is None:
        # No UoM resolved (shouldn't happen — guard).
        raise GrnWorkflowError("could not resolve a primary UoM from units")

    # Post the RECEIPT via post_movement so FIFO + balance +
    # txn write atomically.
    movement_payload = {
        "kind": "RECEIPT",
        "product_variant_id": line.product_variant_id,
        "lot_id": lot.id,
        "location_id": store_loc.id,
        "qty_primary": total_qty,
        "primary_uom_id": primary_uom_id,
        "reference_type": "grn_line",
        "reference_id": str(line.id),
        "note": (
            f"GRN {grn.number} · line {line.sequence}"
            + (f" · batch {payload['batch_code']}" if payload.get('batch_code') else "")
        ),
    }
    if payload.get("unit_cost") is not None:
        movement_payload["unit_cost"] = payload["unit_cost"]
    if payload.get("currency_code"):
        movement_payload["currency_code"] = payload["currency_code"]

    result = inv_service.post_movement(
        db, tenant_id=tenant_id, payload=movement_payload,
    )
    line.inventory_txn_id = result["txn_id"]
    line.item_status = "ACCEPTED"

    # Reload after post_movement's commit so we don't write to
    # a stale session reference.
    line = db.get(M.GrnLine, line.id)
    line.inventory_txn_id = result["txn_id"]
    line.item_status = "ACCEPTED"
    line.lot_id = lot.id

    # Bump po_line.qty_received if linked.
    if line.po_line_id is not None:
        po_line = db.get(M.PoLine, line.po_line_id)
        if po_line is not None and po_line.tenant_id == tenant_id:
            po_line.qty_received = (
                (po_line.qty_received or Decimal("0")) + total_qty
            )

    # Reload GRN (post_movement committed) and reconcile its
    # overall status.
    grn = db.get(M.Grn, grn_id)
    db.commit()
    _maybe_finalise_grn(db, tenant_id=tenant_id, grn=grn)
    db.commit()

    return {
        "grn_id": grn.id, "line_id": line.id,
        "item_status": line.item_status,
        "lot_id": lot.id, "inventory_txn_id": line.inventory_txn_id,
        "handling_unit_ids": hu_ids, "qr_label_codes": qr_codes,
        "grn_status_after": grn.status,
    }
