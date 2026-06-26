"""Phase MMI-H — Scan-driven inventory actions.

Wraps the existing workflows so a mobile UI can fire them with
just code-name inputs (the floor operator scans / types codes
rather than picking from drop-downs). All three actions are
thin adapters:

  · ``scan_receive`` resolves codes → ``post_movement(RECEIPT)``
  · ``scan_issue``   resolves codes → ``material_request.issue``
  · ``scan_count``   resolves codes → ``stock_count_line``
                     PATCH (creates a line if none exists)

Errors lifted as :class:`ScanError` so the handler can map
to a 4xx without leaking SQL details.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import material_request_service as mr_service
from app.modules.inventory import models as M
from app.modules.inventory import qr_label_service
from app.modules.inventory import service as inv_service
from app.modules.master import models as MM
from app.modules.base import models as BM


class ScanError(ValueError):
    """Something the operator typed couldn't be resolved."""


def _variant_by_code(db: Session, *, tenant_id: UUID, code: str) -> MM.ProductVariant:
    v = db.execute(
        select(MM.ProductVariant).where(
            MM.ProductVariant.tenant_id == tenant_id,
            MM.ProductVariant.code == code,
        )
    ).scalar_one_or_none()
    if v is None:
        raise ScanError(f"variant code {code!r} not found")
    return v


def _location_by_code(db: Session, *, tenant_id: UUID, code: str) -> M.Location:
    loc = db.execute(
        select(M.Location).where(
            M.Location.tenant_id == tenant_id,
            M.Location.code == code,
        )
    ).scalar_one_or_none()
    if loc is None:
        raise ScanError(f"location code {code!r} not found")
    return loc


def _uom_by_code(db: Session, *, tenant_id: UUID, code: str) -> BM.Uom:
    u = db.execute(
        select(BM.Uom).where(
            BM.Uom.tenant_id == tenant_id,
            BM.Uom.code == code,
        )
    ).scalar_one_or_none()
    if u is None:
        raise ScanError(f"UoM code {code!r} not found")
    return u


def _lot_by_code(db: Session, *, tenant_id: UUID, code: str) -> M.Lot:
    lot = db.execute(
        select(M.Lot).where(
            M.Lot.tenant_id == tenant_id,
            M.Lot.code == code,
        )
    ).scalar_one_or_none()
    if lot is None:
        raise ScanError(f"lot code {code!r} not found")
    return lot


def _cost_centre_id_by_code(db: Session, *, tenant_id: UUID, code: str | None) -> UUID | None:
    """Resolve a cost-centre code → id. Returns ``None`` when ``code``
    is empty or doesn't match an active centre — a missing centre never
    blocks an issue, it just leaves the txn uncharged (e.g. a tenant
    that hasn't set up its Kitchen centre yet)."""
    if not code:
        return None
    from app.modules.finance import models as FM

    cc = db.execute(
        select(FM.CostCentre).where(
            FM.CostCentre.tenant_id == tenant_id,
            FM.CostCentre.code == code,
            FM.CostCentre.is_active.is_(True),
        )
    ).scalar_one_or_none()
    return cc.id if cc else None


def scan_receive(
    db: Session,
    payload: dict,
    *,
    tenant_id: UUID,
) -> dict:
    """``POST /scan/receive`` — record a goods receipt from the
    floor. All identifiers are codes (string) which the service
    resolves to UUIDs before delegating to ``post_movement``."""
    location = _location_by_code(db, tenant_id=tenant_id, code=payload["location_code"])
    variant = _variant_by_code(db, tenant_id=tenant_id, code=payload["variant_code"])
    uom = _uom_by_code(db, tenant_id=tenant_id, code=payload["primary_uom_code"])
    lot_id = None
    if payload.get("lot_code"):
        lot_id = _lot_by_code(db, tenant_id=tenant_id, code=payload["lot_code"]).id

    result = inv_service.post_movement(db, tenant_id=tenant_id, payload={
        "kind": "RECEIPT",
        "product_variant_id": variant.id,
        "location_id": location.id,
        "lot_id": lot_id,
        "qty_primary": Decimal(str(payload["qty"])),
        "primary_uom_id": uom.id,
        "unit_cost": payload.get("unit_cost"),
        "currency_code": payload.get("currency_code"),
        "reference_type": "scan_receive",
        "note": payload.get("note"),
    })
    return {
        "txn_id": result["txn_id"],
        "balance_id": result["balance_id"],
        "location_code": location.code,
        "variant_code": variant.code,
        "qty": str(payload["qty"]),
        "uom_code": uom.code,
    }


def scan_issue(
    db: Session,
    payload: dict,
    *,
    tenant_id: UUID,
) -> dict:
    """``POST /scan/issue`` — issue against a specific material-
    request line, identified by the request's ``number`` + the
    line's ``line_no`` (printed on the picking slip)."""
    mr = db.execute(
        select(M.MaterialRequest).where(
            M.MaterialRequest.tenant_id == tenant_id,
            M.MaterialRequest.number == payload["material_request_number"],
        )
    ).scalar_one_or_none()
    if mr is None:
        raise ScanError(
            f"material request {payload['material_request_number']!r} not found"
        )
    line = db.execute(
        select(M.MaterialRequestLine).where(
            M.MaterialRequestLine.tenant_id == tenant_id,
            M.MaterialRequestLine.material_request_id == mr.id,
            M.MaterialRequestLine.line_no == payload["line_no"],
        )
    ).scalar_one_or_none()
    if line is None:
        raise ScanError(
            f"line {payload['line_no']} not on request {mr.number}"
        )
    lot_id = None
    if payload.get("lot_code"):
        lot_id = _lot_by_code(db, tenant_id=tenant_id, code=payload["lot_code"]).id

    # Optional cost centre to charge this issue to (resolved best-effort).
    cost_centre_id = _cost_centre_id_by_code(
        db, tenant_id=tenant_id, code=payload.get("cost_centre_code"),
    )
    issues = [{
        "line_id": line.id,
        "qty": str(payload["qty"]),
        "lot_id": lot_id,
    }]
    try:
        updated = mr_service.issue(
            db, mr.id, issues, tenant_id=tenant_id, cost_centre_id=cost_centre_id,
        )
    except mr_service.WorkflowError as e:
        raise ScanError(str(e)) from e
    return {
        "material_request_id": updated.id,
        "number": updated.number,
        "status": updated.status,
        "line_no": line.line_no,
        "issued_qty_after": str(
            next(
                (l.issued_qty for l in mr_service._list_lines(
                    db, updated.id, tenant_id=tenant_id) if l.line_no == line.line_no),
                Decimal("0"),
            )
        ),
    }


def scan_count(
    db: Session,
    payload: dict,
    *,
    tenant_id: UUID,
) -> dict:
    """``POST /scan/count`` — record a counted_qty against a
    stock-count line. Creates the line if the operator scans a
    variant that wasn't in the count's planned scope. The count
    must be in IN_COUNT or VARIANCE_REVIEW (the latter is the
    re-count window after a reopen)."""
    sc = db.execute(
        select(M.StockCount).where(
            M.StockCount.tenant_id == tenant_id,
            M.StockCount.number == payload["stock_count_number"],
        )
    ).scalar_one_or_none()
    if sc is None:
        raise ScanError(
            f"stock count {payload['stock_count_number']!r} not found"
        )
    if sc.status not in ("IN_COUNT", "VARIANCE_REVIEW"):
        raise ScanError(
            f"count {sc.number} is not editable (status {sc.status})"
        )
    location = _location_by_code(db, tenant_id=tenant_id, code=payload["location_code"])
    if location.id != sc.location_id:
        raise ScanError(
            f"location {location.code} doesn't match the count's location"
        )
    variant = _variant_by_code(db, tenant_id=tenant_id, code=payload["variant_code"])
    uom = _uom_by_code(db, tenant_id=tenant_id, code=payload["primary_uom_code"])
    lot_id = None
    if payload.get("lot_code"):
        lot_id = _lot_by_code(db, tenant_id=tenant_id, code=payload["lot_code"]).id

    line = db.execute(
        select(M.StockCountLine).where(
            M.StockCountLine.tenant_id == tenant_id,
            M.StockCountLine.stock_count_id == sc.id,
            M.StockCountLine.product_variant_id == variant.id,
            M.StockCountLine.lot_id.is_(lot_id) if lot_id is None
            else M.StockCountLine.lot_id == lot_id,
        )
    ).scalar_one_or_none()

    counted = Decimal(str(payload["counted_qty"]))

    if line is None:
        # Scan-discovered item: pull current on-hand as the
        # system_qty so the variance is meaningful.
        from sqlalchemy import func as _func
        on_hand_q = db.execute(
            select(_func.coalesce(_func.sum(M.InventoryBalance.qty_primary), 0)).where(
                M.InventoryBalance.tenant_id == tenant_id,
                M.InventoryBalance.product_variant_id == variant.id,
                M.InventoryBalance.location_id == location.id,
            )
        ).scalar() or 0
        system_qty = Decimal(str(on_hand_q))
        line = M.StockCountLine(
            tenant_id=tenant_id,
            stock_count_id=sc.id,
            product_variant_id=variant.id,
            lot_id=lot_id,
            system_qty=system_qty,
            counted_qty=counted,
            variance_qty=counted - system_qty,
            primary_uom_id=uom.id,
        )
        db.add(line)
    else:
        line.counted_qty = counted
        line.variance_qty = counted - Decimal(str(line.system_qty))

    db.commit()
    db.refresh(line)
    return {
        "stock_count_id": sc.id,
        "line_id": line.id,
        "system_qty": str(line.system_qty),
        "counted_qty": str(line.counted_qty),
        "variance_qty": str(line.variance_qty),
    }


# ---------------------------------------------------------------------------
# Phase MMI-MOBILE — batch handler with per-item idempotency.
# ---------------------------------------------------------------------------


_DISPATCH = {
    "receive": scan_receive,
    "issue":   scan_issue,
    "count":   scan_count,
}


def _resolve_action(db: Session, payload: dict, *, tenant_id: UUID) -> dict:
    code = (payload or {}).get("code")
    if not code:
        raise ScanError("code is required for resolve")
    return qr_label_service.resolve(db, tenant_id=tenant_id, code=str(code).strip().upper())


_DISPATCH["resolve"] = _resolve_action


def batch_dispatch(
    db: Session,
    items: list[dict],
    *,
    tenant_id: UUID,
) -> dict:
    """Drain a batch of scan actions from the mobile offline queue.

    Per item:
      1. Check ``scan_idempotency`` for a prior response under the
         same ``(tenant, idempotency_key)``. If found → replay
         (return cached body, set ``replayed=True``).
      2. Otherwise dispatch the matching action. On 2xx, write the
         idempotency row carrying the response. On 4xx (ScanError)
         we **also cache the error** so a retry doesn't re-execute
         a known-bad request (the client should change the params
         + use a fresh key to retry).
      3. Any other exception bubbles up untouched — the whole batch
         transaction is rolled back so partial commits don't
         confuse the offline queue.

    Returns a per-item result list + counts. The handler never
    raises for normal action errors; only DB / programming
    failures escape so the mobile client can drain the batch in
    one round trip.
    """
    results: list[dict] = []
    accepted = 0
    replayed = 0
    failed = 0

    for item in items:
        key = item.get("idempotency_key")
        action = item.get("action")
        params = item.get("parameters") or {}

        # Replay check.
        prior = db.execute(
            select(M.ScanIdempotency).where(
                M.ScanIdempotency.tenant_id == tenant_id,
                M.ScanIdempotency.idempotency_key == key,
            )
        ).scalar_one_or_none()
        if prior is not None:
            results.append({
                "idempotency_key": key,
                "action": prior.action,
                "status_code": prior.status_code,
                "response": prior.response_json,
                "replayed": True,
            })
            replayed += 1
            continue

        handler = _DISPATCH.get(action)
        if handler is None:
            results.append({
                "idempotency_key": key,
                "action": action or "",
                "status_code": 422,
                "response": {"detail": f"unknown action {action!r}"},
                "replayed": False,
            })
            failed += 1
            continue

        try:
            response = handler(db, params, tenant_id=tenant_id)
            status_code = 200
        except ScanError as e:
            response = {"detail": str(e)}
            status_code = 400
            failed += 1
        except qr_label_service.QrLabelError as e:
            response = {"detail": str(e)}
            status_code = 400
            failed += 1
        except NotFoundError as e:
            response = {"detail": str(e)}
            status_code = 404
            failed += 1
        except ValueError as e:
            # post_movement raises ValueError on insufficient stock etc.
            response = {"detail": str(e)}
            status_code = 409
            failed += 1
        else:
            accepted += 1

        # Cache the outcome so a retry under the same key returns
        # the same shape — including cached errors so the mobile
        # client doesn't quietly double-receive on a flaky network.
        db.add(M.ScanIdempotency(
            tenant_id=tenant_id,
            idempotency_key=key,
            action=action,
            response_json=_jsonify(response),
            status_code=status_code,
        ))
        db.commit()

        results.append({
            "idempotency_key": key,
            "action": action,
            "status_code": status_code,
            "response": _jsonify(response),
            "replayed": False,
        })

    return {
        "accepted": accepted,
        "replayed": replayed,
        "failed": failed,
        "results": results,
    }


def _jsonify(obj: object) -> dict:
    """Coerce a service response (possibly with UUIDs / Decimals) into
    a JSON-friendly dict. Round-trips through JSON since each service
    already returns dicts with primitive-leaf values."""
    import json as _json
    from uuid import UUID as _UUID
    from decimal import Decimal as _Decimal

    def _default(o):
        if isinstance(o, _UUID):
            return str(o)
        if isinstance(o, _Decimal):
            return str(o)
        if hasattr(o, "isoformat"):
            return o.isoformat()
        raise TypeError(f"unserialisable: {type(o)}")

    return _json.loads(_json.dumps(obj, default=_default))


# ---------------------------------------------------------------------------
# Phase MMI-VOICE2 — issue a finished dish to the kitchen, BoM-exploded.
# ---------------------------------------------------------------------------


def _lot_breakdown(db: Session, *, tenant_id: UUID, legs: list[dict]) -> list[dict]:
    """Render the FIFO consume legs as a per-lot summary for the UI:
    ``[{lot_id, lot_code, qty}, …]`` (oldest lot first). ``lot_code`` is
    ``None`` for the lot-less bucket."""
    out: list[dict] = []
    for leg in legs:
        lot_id = leg.get("lot_id")
        lot_code = None
        if lot_id is not None:
            lot = db.get(M.Lot, lot_id)
            lot_code = lot.code if lot is not None else None
        out.append({
            "lot_id": str(lot_id) if lot_id else None,
            "lot_code": lot_code,
            "qty": str(leg["qty"]),
        })
    return out


def scan_issue_to_kitchen(
    db: Session, payload: dict, *, tenant_id: UUID,
) -> dict:
    """``POST /scan/voice/execute`` with action ``issue_to_kitchen``.

    *Issuing to the kitchen is a CONSUMPTION.* The kitchen is a cost
    centre, not a stock-holding location: when material is issued to it
    the material is used up (cooked), so we post an ``ISSUE`` that
    **reduces net stock** at the source location and charges it to the
    Kitchen cost centre. There is no destination location.

    Resolves ``variant_code`` to a *dish* (the finished menu item,
    e.g. ``DISH_IDLI`` or its variant ``DISH_IDLI-V1``), walks its
    default Bill of Materials, and posts one ``ISSUE`` movement per
    component — consuming the operator's source location — scaled by
    ``qty / bom.output_qty × (1 + line.scrap_pct/100)``. A raw item
    with no recipe is consumed directly.

    Required payload keys:

      * ``variant_code`` — dish product OR product-variant code.
      * ``qty`` — how many dishes / how much raw material to consume.
      * ``location_code`` — source location the material is drawn from
        (e.g. the kitchen store). Stock here is reduced.

    Optional:

      * ``cost_centre_code`` — defaults to ``KITCHEN``.
      * ``destination_code`` — accepted but **ignored** (legacy callers);
        a consumption has no destination.

    Returns a structured summary so the mobile UI can show
    "Consumed 7.15 KG idli rice, 1.925 KG urad dal …" without
    chasing inventory_txn rows.
    """
    from app.modules.master import models as MM

    # ── 1. Resolve the dish (variant first, fall back to product) ──
    dish_variant = db.execute(
        select(MM.ProductVariant).where(
            MM.ProductVariant.tenant_id == tenant_id,
            MM.ProductVariant.code == payload["variant_code"],
        )
    ).scalar_one_or_none()
    if dish_variant is None:
        # Maybe the operator said the product code ("DISH_IDLI"
        # instead of "DISH_IDLI-V1"). Look for a product, then its
        # default variant.
        product = db.execute(
            select(MM.Product).where(
                MM.Product.tenant_id == tenant_id,
                MM.Product.code == payload["variant_code"],
            )
        ).scalar_one_or_none()
        if product is None:
            raise ScanError(
                f"dish {payload['variant_code']!r} not found "
                "(neither as a variant nor as a product code)"
            )
        dish_variant = db.execute(
            select(MM.ProductVariant)
            .where(
                MM.ProductVariant.tenant_id == tenant_id,
                MM.ProductVariant.product_id == product.id,
            )
            .order_by(MM.ProductVariant.code)
            .limit(1)
        ).scalar_one_or_none()
        if dish_variant is None:
            raise ScanError(
                f"product {product.code!r} has no variants — cannot explode"
            )

    # ── 2. Find the default BoM for this dish ───────────────────
    bom = db.execute(
        select(MM.Bom).where(
            MM.Bom.tenant_id == tenant_id,
            MM.Bom.product_variant_id == dish_variant.id,
            MM.Bom.is_default == True,  # noqa: E712
            MM.Bom.is_active == True,   # noqa: E712
        )
    ).scalar_one_or_none()
    if bom is None:
        # Fall back to any active BoM bound to the same product.
        bom = db.execute(
            select(MM.Bom).where(
                MM.Bom.tenant_id == tenant_id,
                MM.Bom.product_id == dish_variant.product_id,
                MM.Bom.is_active == True,  # noqa: E712
            )
            .order_by(MM.Bom.is_default.desc())
            .limit(1)
        ).scalar_one_or_none()
    # ``bom is None`` is NOT an error: a raw item (ingredient / spare)
    # with no recipe is consumed directly (handled below). Only a dish
    # with a BoM gets exploded into its components.

    # ── 3. Resolve the source location ──────────────────────────
    #    Consumption draws from one location and reduces its net stock.
    #    There is no destination — the kitchen is a cost centre, not a
    #    location — so a ``destination_code`` from legacy callers is
    #    accepted but ignored.
    if not payload.get("location_code"):
        raise ScanError("location_code (source) is required")
    source = _location_by_code(
        db, tenant_id=tenant_id, code=payload["location_code"],
    )

    # ── Cost centre — an issue to the kitchen is charged to the
    #    Kitchen cost centre by default; an explicit ``cost_centre_code``
    #    overrides. Recorded on every component ISSUE below.
    cost_centre_code = payload.get("cost_centre_code") or "KITCHEN"
    cost_centre_id = _cost_centre_id_by_code(
        db, tenant_id=tenant_id, code=cost_centre_code,
    )
    requested_qty = Decimal(str(payload["qty"]))

    # ── 3b. No BoM → consume the raw item itself ────────────────
    #    "issue 10 kg raw rice to kitchen" consumes 10 kg from the
    #    source; no recipe explosion.
    if bom is None:
        if payload.get("primary_uom_code"):
            uom = _uom_by_code(db, tenant_id=tenant_id, code=payload["primary_uom_code"])
        else:
            uom = db.get(BM.Uom, dish_variant.base_uom_id)
        if uom is None:
            raise ScanError("could not resolve a unit of measure for the issue")
        try:
            # Drain lots FIFO (oldest first) across the source location —
            # one ISSUE per lot touched.
            legs = inv_service.consume_fifo_across_lots(
                db, tenant_id=tenant_id,
                variant_id=dish_variant.id, location_id=source.id,
                qty=requested_qty, primary_uom_id=uom.id,
                reference_type="issue_to_kitchen", cost_centre_id=cost_centre_id,
                note=(
                    f"kitchen consume · {dish_variant.code} × "
                    f"{requested_qty} {uom.code} (FIFO from {source.code})"
                ),
            )
        except ValueError as e:
            raise ScanError(str(e)) from e
        return {
            "action": "issue_to_kitchen",
            "mode": "direct",
            "dish_code": dish_variant.code,
            "dish_qty": str(requested_qty),
            "bom_code": None,
            "source_code": source.code,
            "destination_code": None,
            "cost_centre_code": cost_centre_code if cost_centre_id else None,
            "issued": [{
                "sequence": 1,
                "component_code": dish_variant.code,
                "qty": str(requested_qty),
                "uom": uom.code,
                "txn_id": legs[0]["txn_id"],
                "txn_ids": [str(leg["txn_id"]) for leg in legs],
                "lots": _lot_breakdown(db, tenant_id=tenant_id, legs=legs),
            }],
            "skipped": [],
        }

    # ── 4. Explode + post ISSUE (consume) per line ──────────────
    scale = requested_qty / bom.output_qty if bom.output_qty else Decimal("0")

    lines = db.execute(
        select(MM.BomLine).where(
            MM.BomLine.tenant_id == tenant_id,
            MM.BomLine.bom_id == bom.id,
        ).order_by(MM.BomLine.sequence)
    ).scalars().all()

    issued: list[dict] = []
    skipped: list[dict] = []
    for ln in lines:
        component = db.get(MM.ProductVariant, ln.component_variant_id)
        uom = db.get(BM.Uom, ln.uom_id)
        if component is None or uom is None:
            skipped.append({
                "sequence": ln.sequence,
                "reason": "component variant or UoM missing",
            })
            continue
        scrap = Decimal("1") + (ln.scrap_pct / Decimal("100"))
        qty = scale * ln.qty * scrap
        try:
            # Each component drains its lots FIFO across the source.
            legs = inv_service.consume_fifo_across_lots(
                db, tenant_id=tenant_id,
                variant_id=component.id, location_id=source.id,
                qty=qty, primary_uom_id=uom.id,
                reference_type="issue_to_kitchen", reference_id=str(bom.id),
                cost_centre_id=cost_centre_id,
                note=(
                    f"kitchen consume · dish {dish_variant.code} × "
                    f"{requested_qty} (BoM {bom.code} scale={scale})"
                ),
            )
        except ValueError as e:
            # consume_fifo_across_lots raises on insufficient stock /
            # bad payload BEFORE posting anything; capture and continue
            # so the operator sees a full report instead of an opaque
            # error.
            skipped.append({
                "sequence": ln.sequence,
                "component_code": component.code,
                "required_qty": str(qty),
                "uom": uom.code,
                "reason": str(e),
            })
            continue
        issued.append({
            "sequence": ln.sequence,
            "component_code": component.code,
            "qty": str(qty),
            "uom": uom.code,
            "txn_id": legs[0]["txn_id"],
            "txn_ids": [str(leg["txn_id"]) for leg in legs],
            "lots": _lot_breakdown(db, tenant_id=tenant_id, legs=legs),
        })

    return {
        "action": "issue_to_kitchen",
        "dish_code": dish_variant.code,
        "dish_qty": str(requested_qty),
        "bom_code": bom.code,
        "bom_output_qty": str(bom.output_qty),
        "source_code": source.code,
        "destination_code": None,
        "cost_centre_code": cost_centre_code if cost_centre_id else None,
        "issued": issued,
        "skipped": skipped,
    }
