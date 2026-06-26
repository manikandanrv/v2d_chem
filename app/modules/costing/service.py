"""Phase 1i services.

``roll_up_standard_cost``: for the chosen variant + version, find its BOM and
walk component lines. Each component contributes ``qty * unit_cost`` where
``unit_cost`` comes from a previously-stored ``std_cost_component`` row in
the version (PURCHASE_PRICE for purchased items, MATERIAL/LABOR/OVERHEAD
totalled for produced items). Routing operations contribute LABOR (run
minutes per unit × labor_rate_per_minute) and OVERHEAD (LABOR × overhead_pct).
The result is upserted as MATERIAL/LABOR/OVERHEAD rows.

``accumulate_actual``: aggregates actuals from prod_material_issue (priced
at the version's PURCHASE_PRICE/MATERIAL row), prod_op_log OP_END entries
(LABOR via labor_rate_per_minute), and applies overhead_pct to LABOR.
Results upsert into actual_cost_component.

``compute_variance``: pairs std vs actual by cost_kind for the PO and emits
cost_variance rows.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.costing import models as M
from app.modules.master import models as MM
from app.modules.master import service as master_service
from app.modules.production import models as PRDM


def _get_version(session: Session, *, tenant_id: UUID, version_id: UUID) -> M.CostVersion:
    v = session.get(M.CostVersion, version_id)
    if v is None or v.tenant_id != tenant_id:
        raise NotFoundError("CostVersion not found")
    return v


def _component_unit_cost(
    session: Session, *, tenant_id: UUID, version_id: UUID, variant_id: UUID
) -> Decimal:
    """Either the variant's PURCHASE_PRICE row, or the sum of its produced
    MATERIAL+LABOR+OVERHEAD rows (already rolled up)."""
    rows = session.execute(
        select(M.StdCostComponent).where(
            M.StdCostComponent.tenant_id == tenant_id,
            M.StdCostComponent.cost_version_id == version_id,
            M.StdCostComponent.product_variant_id == variant_id,
        )
    ).scalars().all()
    pp = next((r for r in rows if r.cost_kind == "PURCHASE_PRICE"), None)
    if pp is not None:
        return pp.amount or Decimal("0")
    total = sum(
        (r.amount or Decimal("0")) for r in rows if r.cost_kind in ("MATERIAL", "LABOR", "OVERHEAD")
    )
    return Decimal(total)


def _upsert_std_component(
    session: Session,
    *,
    tenant_id: UUID,
    version_id: UUID,
    variant_id: UUID,
    kind: str,
    qty_per_unit: Decimal,
    rate: Decimal,
    amount: Decimal,
) -> M.StdCostComponent:
    existing = session.execute(
        select(M.StdCostComponent).where(
            M.StdCostComponent.tenant_id == tenant_id,
            M.StdCostComponent.cost_version_id == version_id,
            M.StdCostComponent.product_variant_id == variant_id,
            M.StdCostComponent.cost_kind == kind,
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = M.StdCostComponent(
            tenant_id=tenant_id,
            cost_version_id=version_id,
            product_variant_id=variant_id,
            cost_kind=kind,
            qty_per_unit=qty_per_unit,
            rate=rate,
            amount=amount,
        )
        session.add(existing)
    else:
        existing.qty_per_unit = qty_per_unit
        existing.rate = rate
        existing.amount = amount
    session.flush()
    return existing


def roll_up_standard_cost(
    session: Session, *, tenant_id: UUID, version_id: UUID, variant_id: UUID
) -> dict:
    version = _get_version(session, tenant_id=tenant_id, version_id=version_id)

    try:
        bom = master_service.resolve_bom(
            session, tenant_id=tenant_id, product_variant_id=variant_id
        )
    except NotFoundError:
        bom = None
    try:
        routing = master_service.resolve_routing(
            session, tenant_id=tenant_id, product_variant_id=variant_id
        )
    except NotFoundError:
        routing = None

    material = Decimal("0")
    if bom is not None:
        bom_lines = session.execute(
            select(MM.BomLine).where(
                MM.BomLine.tenant_id == tenant_id,
                MM.BomLine.bom_id == bom.id,
            )
        ).scalars().all()
        for ln in bom_lines:
            unit = _component_unit_cost(
                session,
                tenant_id=tenant_id,
                version_id=version_id,
                variant_id=ln.component_variant_id,
            )
            qty = ln.qty * (Decimal("1") + (ln.scrap_pct or Decimal("0")))
            material += unit * qty

    labor_minutes = Decimal("0")
    if routing is not None:
        ops = session.execute(
            select(MM.RoutingOperation).where(
                MM.RoutingOperation.tenant_id == tenant_id,
                MM.RoutingOperation.routing_id == routing.id,
            )
        ).scalars().all()
        for op in ops:
            labor_minutes += op.run_minutes_per_uom or Decimal("0")
    labor = labor_minutes * (version.labor_rate_per_minute or Decimal("0"))
    overhead = labor * ((version.overhead_pct or Decimal("0")) / Decimal("100"))

    _upsert_std_component(
        session,
        tenant_id=tenant_id,
        version_id=version_id,
        variant_id=variant_id,
        kind="MATERIAL",
        qty_per_unit=Decimal("1"),
        rate=material,
        amount=material,
    )
    _upsert_std_component(
        session,
        tenant_id=tenant_id,
        version_id=version_id,
        variant_id=variant_id,
        kind="LABOR",
        qty_per_unit=labor_minutes,
        rate=version.labor_rate_per_minute or Decimal("0"),
        amount=labor,
    )
    _upsert_std_component(
        session,
        tenant_id=tenant_id,
        version_id=version_id,
        variant_id=variant_id,
        kind="OVERHEAD",
        qty_per_unit=Decimal("1"),
        rate=version.overhead_pct or Decimal("0"),
        amount=overhead,
    )
    session.commit()

    return {
        "product_variant_id": variant_id,
        "cost_version_id": version_id,
        "material": material,
        "labor": labor,
        "overhead": overhead,
        "total": material + labor + overhead,
    }


def _upsert_actual(
    session: Session,
    *,
    tenant_id: UUID,
    po_id: UUID,
    kind: str,
    qty: Decimal,
    rate: Decimal,
    amount: Decimal,
    source_ref: str | None = None,
) -> M.ActualCostComponent:
    existing = session.execute(
        select(M.ActualCostComponent).where(
            M.ActualCostComponent.tenant_id == tenant_id,
            M.ActualCostComponent.production_order_id == po_id,
            M.ActualCostComponent.cost_kind == kind,
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = M.ActualCostComponent(
            tenant_id=tenant_id,
            production_order_id=po_id,
            cost_kind=kind,
            qty=qty,
            rate=rate,
            amount=amount,
            source_ref=source_ref,
        )
        session.add(existing)
    else:
        existing.qty = qty
        existing.rate = rate
        existing.amount = amount
        if source_ref:
            existing.source_ref = source_ref
    session.flush()
    return existing


def accumulate_actual(
    session: Session, *, tenant_id: UUID, po_id: UUID, version_id: UUID
) -> dict:
    po = session.get(PRDM.ProductionOrder, po_id)
    if po is None or po.tenant_id != tenant_id:
        raise NotFoundError("ProductionOrder not found")
    version = _get_version(session, tenant_id=tenant_id, version_id=version_id)

    issues = session.execute(
        select(PRDM.ProdMaterialIssue).where(
            PRDM.ProdMaterialIssue.tenant_id == tenant_id,
            PRDM.ProdMaterialIssue.production_order_id == po_id,
        )
    ).scalars().all()
    material_total = Decimal("0")
    material_qty = Decimal("0")
    for issue in issues:
        unit = _component_unit_cost(
            session,
            tenant_id=tenant_id,
            version_id=version_id,
            variant_id=issue.product_variant_id,
        )
        material_total += unit * (issue.qty_primary or Decimal("0"))
        material_qty += issue.qty_primary or Decimal("0")

    op_logs = session.execute(
        select(PRDM.ProdOpLog).join(
            PRDM.ProductionOperation,
            PRDM.ProductionOperation.id == PRDM.ProdOpLog.production_operation_id,
        ).where(
            PRDM.ProdOpLog.tenant_id == tenant_id,
            PRDM.ProductionOperation.production_order_id == po_id,
            PRDM.ProdOpLog.kind == "OP_END",
        )
    ).scalars().all()
    op_minutes_total = Decimal("0")
    ops = session.execute(
        select(PRDM.ProductionOperation).where(
            PRDM.ProductionOperation.tenant_id == tenant_id,
            PRDM.ProductionOperation.production_order_id == po_id,
        )
    ).scalars().all()
    op_by_id = {o.id: o for o in ops}
    for log in op_logs:
        op = op_by_id.get(log.production_operation_id)
        if op is None or op.routing_operation_id is None:
            continue
        ro = session.get(MM.RoutingOperation, op.routing_operation_id)
        if ro is None or ro.tenant_id != tenant_id:
            continue
        units_run = log.qty or Decimal("0")
        op_minutes_total += (ro.run_minutes_per_uom or Decimal("0")) * units_run
    labor_total = op_minutes_total * (version.labor_rate_per_minute or Decimal("0"))
    overhead_total = labor_total * ((version.overhead_pct or Decimal("0")) / Decimal("100"))

    actuals_created = 0
    if material_total > 0:
        _upsert_actual(
            session,
            tenant_id=tenant_id,
            po_id=po_id,
            kind="MATERIAL",
            qty=material_qty,
            rate=(material_total / material_qty) if material_qty else Decimal("0"),
            amount=material_total,
        )
        actuals_created += 1
    if labor_total > 0:
        _upsert_actual(
            session,
            tenant_id=tenant_id,
            po_id=po_id,
            kind="LABOR",
            qty=op_minutes_total,
            rate=version.labor_rate_per_minute or Decimal("0"),
            amount=labor_total,
        )
        actuals_created += 1
    if overhead_total > 0:
        _upsert_actual(
            session,
            tenant_id=tenant_id,
            po_id=po_id,
            kind="OVERHEAD",
            qty=Decimal("1"),
            rate=version.overhead_pct or Decimal("0"),
            amount=overhead_total,
        )
        actuals_created += 1

    session.commit()
    return {
        "production_order_id": po_id,
        "actuals_created": actuals_created,
        "material": material_total,
        "labor": labor_total,
        "overhead": overhead_total,
        "total": material_total + labor_total + overhead_total,
    }


def compute_variance(
    session: Session, *, tenant_id: UUID, po_id: UUID, version_id: UUID
) -> dict:
    po = session.get(PRDM.ProductionOrder, po_id)
    if po is None or po.tenant_id != tenant_id:
        raise NotFoundError("ProductionOrder not found")

    std_rows = session.execute(
        select(M.StdCostComponent).where(
            M.StdCostComponent.tenant_id == tenant_id,
            M.StdCostComponent.cost_version_id == version_id,
            M.StdCostComponent.product_variant_id == po.product_variant_id,
        )
    ).scalars().all()
    actual_rows = session.execute(
        select(M.ActualCostComponent).where(
            M.ActualCostComponent.tenant_id == tenant_id,
            M.ActualCostComponent.production_order_id == po_id,
        )
    ).scalars().all()

    qty = po.qty_planned or Decimal("0")
    by_kind_std = {r.cost_kind: (r.amount or Decimal("0")) * qty for r in std_rows if r.cost_kind in ("MATERIAL", "LABOR", "OVERHEAD")}
    by_kind_actual = {r.cost_kind: (r.amount or Decimal("0")) for r in actual_rows if r.cost_kind in ("MATERIAL", "LABOR", "OVERHEAD")}

    session.execute(
        delete(M.CostVariance).where(
            M.CostVariance.tenant_id == tenant_id,
            M.CostVariance.production_order_id == po_id,
            M.CostVariance.cost_version_id == version_id,
        )
    )

    rows: list[M.CostVariance] = []
    total_std = Decimal("0")
    total_actual = Decimal("0")
    for kind in ("MATERIAL", "LABOR", "OVERHEAD"):
        std_amt = by_kind_std.get(kind, Decimal("0"))
        act_amt = by_kind_actual.get(kind, Decimal("0"))
        total_std += std_amt
        total_actual += act_amt
        cv = M.CostVariance(
            tenant_id=tenant_id,
            production_order_id=po_id,
            cost_version_id=version_id,
            cost_kind=kind,
            std_amount=std_amt,
            actual_amount=act_amt,
            variance_amount=act_amt - std_amt,
            status="OPEN",
        )
        session.add(cv)
        rows.append(cv)
    session.flush()
    session.commit()

    return {
        "production_order_id": po_id,
        "cost_version_id": version_id,
        "rows": rows,
        "total_std": total_std,
        "total_actual": total_actual,
        "total_variance": total_actual - total_std,
    }


def rollup_style(
    session: Session, *, tenant_id: UUID, style_id: UUID, version_id: UUID
) -> dict:
    """Loop over every ``style_sku`` for a Style and call the per-variant
    standard rollup. Returns a list of per-SKU results so a margin pivot
    by color/size has all the data it needs in one call."""
    from app.modules.master import models as MM2

    skus = session.execute(
        select(MM2.StyleSku).where(
            MM2.StyleSku.tenant_id == tenant_id,
            MM2.StyleSku.style_id == style_id,
        )
    ).scalars().all()
    if not skus:
        raise NotFoundError("style has no SKUs; explode the matrix first")

    results = []
    total_material = Decimal("0")
    total_labor = Decimal("0")
    total_overhead = Decimal("0")
    for sku in skus:
        r = roll_up_standard_cost(
            session,
            tenant_id=tenant_id,
            version_id=version_id,
            variant_id=sku.product_variant_id,
        )
        total_material += r["material"]
        total_labor += r["labor"]
        total_overhead += r["overhead"]
        results.append(
            {
                "style_sku_id": sku.id,
                "product_variant_id": sku.product_variant_id,
                "axis_values": sku.axis_values,
                "material": r["material"],
                "labor": r["labor"],
                "overhead": r["overhead"],
                "total": r["total"],
            }
        )

    return {
        "style_id": style_id,
        "cost_version_id": version_id,
        "sku_count": len(results),
        "skus": results,
        "total_material": total_material,
        "total_labor": total_labor,
        "total_overhead": total_overhead,
    }
