"""Daily stock report — movements + opening/closing balances.

Two views for a single calendar day (in the tenant's local timezone,
default Asia/Kolkata):

  · **Daily Stock Movement** — every inventory_txn that day (receipt,
    issue, transfer, adjust, produce/consume, pack) with the item, qty
    (normalised to the item's base UoM), location and the source
    reference (invoice / GRN / kitchen issue …).
  · **Daily Stock Balance** — per item: opening balance, receipts,
    issues, adjustments and closing balance.

Balance math is tenant-level (summed across locations), so internal
TRANSFER / PACK / UNPACK movements net to zero and are excluded from
opening/closing; only RECEIPT/PRODUCE (+), ISSUE/CONSUME (−) and ADJUST
(±) change the on-hand. Quantities are converted to each item's base UoM
so GRN/legacy lines recorded in a pack unit roll up correctly.
"""

from __future__ import annotations

from datetime import date as DateType, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.modules.base import models as BM
from app.modules.inventory import models as M
from app.modules.master import models as MM

_PLUS = {"RECEIPT", "PRODUCE"}
_MINUS = {"ISSUE", "CONSUME"}
_BALANCE_KINDS = _PLUS | _MINUS | {"ADJUST"}
_DEFAULT_TZ = "Asia/Kolkata"


def _conversion_map(db: Session, tenant_id: UUID) -> dict[tuple[UUID, UUID], Decimal]:
    """Directed factor map: ``(from_uom, to_uom) -> factor`` (+ inverse),
    from the tenant's global UoM conversions. ``qty_in_to = qty_from *
    factor[(from, to)]``."""
    out: dict[tuple[UUID, UUID], Decimal] = {}
    for cv in db.execute(
        select(BM.UomConversion).where(
            BM.UomConversion.tenant_id == tenant_id,
            BM.UomConversion.product_variant_id.is_(None),
        )
    ).scalars():
        f = Decimal(str(cv.factor))
        out[(cv.from_uom_id, cv.to_uom_id)] = f
        if f != 0:
            out.setdefault((cv.to_uom_id, cv.from_uom_id), Decimal("1") / f)
    return out


def _q(n) -> str:
    return str(Decimal(str(n or 0)).quantize(Decimal("0.001")))


def daily_stock(
    db: Session, *, tenant_id: UUID, on_date: DateType, tz: str = _DEFAULT_TZ,
) -> dict:
    variants = {
        v.id: v for v in db.execute(
            select(MM.ProductVariant).where(MM.ProductVariant.tenant_id == tenant_id)
        ).scalars()
    }
    uom_code = {
        u.id: u.code for u in db.execute(
            select(BM.Uom).where(BM.Uom.tenant_id == tenant_id)
        ).scalars()
    }
    loc_code = {
        l.id: l.code for l in db.execute(
            select(M.Location).where(M.Location.tenant_id == tenant_id)
        ).scalars()
    }
    conv = _conversion_map(db, tenant_id)

    def to_base(qty: Decimal, from_uom: UUID, variant_id: UUID) -> Decimal:
        v = variants.get(variant_id)
        base = v.base_uom_id if v else None
        if base is None or from_uom == base:
            return qty
        f = conv.get((from_uom, base))
        return qty * f if f is not None else qty  # best-effort if no conversion

    # ── Aggregations grouped by (variant, uom, kind) ──
    # ``local_date`` does the tz conversion in Postgres so a "day" is the
    # tenant's calendar day, not UTC.
    agg_sql = text("""
        SELECT product_variant_id AS vid, primary_uom_id AS uid, kind,
               SUM(qty_primary) AS s
        FROM inventory.inventory_txn
        WHERE tenant_id = :t
          AND kind IN ('RECEIPT','PRODUCE','ISSUE','CONSUME','ADJUST')
          AND (occurred_at AT TIME ZONE :tz)::date {op} :d
        GROUP BY product_variant_id, primary_uom_id, kind
    """.replace("{op}", "<"))
    opening_rows = db.execute(agg_sql, {"t": str(tenant_id), "tz": tz, "d": on_date}).all()
    onday_sql = text(str(agg_sql).replace("< :d", "= :d"))
    onday_rows = db.execute(onday_sql, {"t": str(tenant_id), "tz": tz, "d": on_date}).all()

    # Per-variant accumulators.
    opening: dict[UUID, Decimal] = {}
    receipts: dict[UUID, Decimal] = {}
    issues: dict[UUID, Decimal] = {}
    adjust: dict[UUID, Decimal] = {}

    for r in opening_rows:
        if r.vid is None:
            continue
        q = to_base(Decimal(str(r.s or 0)), r.uid, r.vid)
        sign = Decimal("1") if r.kind in _PLUS or r.kind == "ADJUST" else Decimal("-1")
        opening[r.vid] = opening.get(r.vid, Decimal("0")) + sign * q
    for r in onday_rows:
        if r.vid is None:
            continue
        q = to_base(Decimal(str(r.s or 0)), r.uid, r.vid)
        if r.kind in _PLUS:
            receipts[r.vid] = receipts.get(r.vid, Decimal("0")) + q
        elif r.kind in _MINUS:
            issues[r.vid] = issues.get(r.vid, Decimal("0")) + q
        else:  # ADJUST
            adjust[r.vid] = adjust.get(r.vid, Decimal("0")) + q

    item_ids = set(opening) | set(receipts) | set(issues) | set(adjust)
    balances = []
    for vid in item_ids:
        v = variants.get(vid)
        op = opening.get(vid, Decimal("0"))
        rc = receipts.get(vid, Decimal("0"))
        iss = issues.get(vid, Decimal("0"))
        adj = adjust.get(vid, Decimal("0"))
        closing = op + rc - iss + adj
        balances.append({
            "variant_code": v.code if v else str(vid),
            "item_name": v.name if v else None,
            "uom_code": uom_code.get(v.base_uom_id) if v else None,
            "opening": _q(op),
            "receipts": _q(rc),
            "issues": _q(iss),
            "adjustments": _q(adj),
            "closing": _q(closing),
        })
    balances.sort(key=lambda b: (b["variant_code"] or ""))

    # ── Movement detail (all kinds) for the day ──
    detail = db.execute(text("""
        SELECT id, occurred_at, kind, product_variant_id AS vid,
               primary_uom_id AS uid, qty_primary AS qty,
               location_id AS loc, counterparty_location_id AS cloc,
               reference_type AS rtype, reference_id AS rid,
               actor_user_id AS actor, cost_centre_id AS ccid
        FROM inventory.inventory_txn
        WHERE tenant_id = :t AND (occurred_at AT TIME ZONE :tz)::date = :d
        ORDER BY occurred_at
    """), {"t": str(tenant_id), "tz": tz, "d": on_date}).all()

    # Resolve the cost centre a movement is charged to (issues / consumption).
    cc_ids = {r.ccid for r in detail if r.ccid}
    cc_name: dict = {}
    if cc_ids:
        from app.modules.finance import models as FM
        for c in db.execute(
            select(FM.CostCentre.id, FM.CostCentre.name, FM.CostCentre.code).where(
                FM.CostCentre.tenant_id == tenant_id, FM.CostCentre.id.in_(list(cc_ids))
            )
        ).all():
            cc_name[c[0]] = c[1] or c[2]

    # Resolve the acting user (who issued / received) → display name.
    actor_ids = {r.actor for r in detail if r.actor}
    actor_name: dict = {}
    if actor_ids:
        from app.modules.core_ import models as CM
        for u in db.execute(
            select(CM.User.id, CM.User.full_name, CM.User.email).where(
                CM.User.tenant_id == tenant_id, CM.User.id.in_(list(actor_ids))
            )
        ).all():
            actor_name[u[0]] = u[1] or u[2]

    # Resolve invoice / GRN reference numbers for the day's movements.
    inv_ids = {r.rid for r in detail if r.rtype == "vendor_invoice" and r.rid}
    grn_ids = {r.rid for r in detail if r.rtype == "GRN" and r.rid}
    inv_no: dict[str, str] = {}
    grn_no: dict[str, str] = {}
    if inv_ids:
        from app.modules.finance import models as FM
        for i in db.execute(
            select(FM.VendorInvoice.id, FM.VendorInvoice.number).where(
                FM.VendorInvoice.tenant_id == tenant_id,
                FM.VendorInvoice.id.in_([UUID(x) for x in inv_ids]),
            )
        ).all():
            inv_no[str(i[0])] = i[1]
    if grn_ids:
        from app.modules.purchase import models as PM
        for g in db.execute(
            select(PM.Grn.id, PM.Grn.number).where(
                PM.Grn.tenant_id == tenant_id,
                PM.Grn.id.in_([UUID(x) for x in grn_ids]),
            )
        ).all():
            grn_no[str(g[0])] = g[1]

    def reference(rtype, rid) -> str | None:
        if not rtype:
            return None
        if rtype == "vendor_invoice" and rid in inv_no:
            return f"Invoice {inv_no[rid]}"
        if rtype == "GRN" and rid in grn_no:
            return f"GRN {grn_no[rid]}"
        # Legacy reference_type for a consume-to-cost-centre issue. The
        # actual centre (Kitchen / Temple / Office…) is its own column now,
        # so don't hard-code "kitchen" in the reference.
        if rtype == "issue_to_kitchen":
            return "Consumption"
        return rtype.replace("_", " ")

    zone = ZoneInfo(tz)

    def _local_iso(dt):
        """occurred_at is stored UTC (timestamptz). Emit it in the
        report timezone (IST) so clients show local time, not GMT."""
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(zone).isoformat()

    movements = []
    for r in detail:
        v = variants.get(r.vid)
        movements.append({
            "time": _local_iso(r.occurred_at),
            "kind": r.kind,
            "variant_code": v.code if v else (str(r.vid) if r.vid else None),
            "item_name": v.name if v else None,
            "qty": _q(to_base(Decimal(str(r.qty or 0)), r.uid, r.vid) if r.vid else r.qty),
            "uom_code": uom_code.get(v.base_uom_id) if v else uom_code.get(r.uid),
            "location_code": loc_code.get(r.loc),
            "counterparty_code": loc_code.get(r.cloc) if r.cloc else None,
            "reference": reference(r.rtype, str(r.rid) if r.rid else None),
            "cost_centre": cc_name.get(r.ccid) if r.ccid else None,
            "by": actor_name.get(r.actor) if r.actor else None,
        })

    return {
        "date": on_date.isoformat(),
        "tz": tz,
        "summary": {
            "items": len(balances),
            "movements": len(movements),
            "total_receipts": _q(sum(receipts.values(), Decimal("0"))),
            "total_issues": _q(sum(issues.values(), Decimal("0"))),
        },
        "balances": balances,
        "movements": movements,
    }


def daily_stock_xlsx(db: Session, *, tenant_id: UUID, on_date: DateType, tz: str = _DEFAULT_TZ) -> bytes:
    """Render :func:`daily_stock` as a two-sheet .xlsx workbook."""
    import io
    import openpyxl
    from openpyxl.styles import Font

    data = daily_stock(db, tenant_id=tenant_id, on_date=on_date, tz=tz)
    wb = openpyxl.Workbook()

    def _sheet(ws, headers, rows):
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append(row)
        ws.freeze_panes = "A2"
        for i, h in enumerate(headers, start=1):
            width = max(len(str(h)), *(len(str(r[i - 1])) for r in rows)) if rows else len(str(h))
            ws.column_dimensions[chr(64 + i)].width = min(max(width + 2, 10), 48)

    ws1 = wb.active
    ws1.title = "Daily Stock Movement"
    _sheet(
        ws1,
        ["Time", "Item Code", "Item", "Type", "Qty", "UoM", "Location", "From/To",
         "Cost centre", "Reference", "By"],
        [
            [
                (m["time"] or "")[11:19], m["variant_code"], m["item_name"], m["kind"],
                m["qty"], m["uom_code"], m["location_code"], m["counterparty_code"] or "",
                m["cost_centre"] or "", m["reference"] or "", m["by"] or "",
            ]
            for m in data["movements"]
        ],
    )

    ws2 = wb.create_sheet("Daily Stock Balance")
    _sheet(
        ws2,
        ["Item Code", "Item", "UoM", "Opening", "Receipts", "Issues", "Adjustments", "Closing"],
        [
            [
                b["variant_code"], b["item_name"], b["uom_code"],
                b["opening"], b["receipts"], b["issues"], b["adjustments"], b["closing"],
            ]
            for b in data["balances"]
        ],
    )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
