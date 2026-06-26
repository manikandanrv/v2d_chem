"""Phase 2i analytics ETL + KPI helpers.

ETL: ``refresh_all`` flattens source rows into the fact tables. Idempotent
on the natural key — re-running picks up the latest source state without
duplicating rows.

KPIs: each helper queries the fact tables with optional filters
(date range, customer, plant, variant). Computations stay in Decimal so
the API surface returns clean numeric strings to the client.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.modules.analytics import models as A
from app.modules.base import models as BM
from app.modules.maintenance import models as MNT
from app.modules.master import models as MM
from app.modules.planning import models as PLM
from app.modules.production import models as PRDM
from app.modules.quality import models as QM
from app.modules.sales import models as SLM


# --------------------------------------------------------------------------
# ETL
# --------------------------------------------------------------------------


def _upsert(session: Session, model_cls, *, lookup: dict, defaults: dict, tenant_id: UUID):
    """Find by `lookup` keys (with tenant_id), update with defaults if
    present, else insert. Returns the row."""
    q = select(model_cls).where(model_cls.tenant_id == tenant_id)
    for k, v in lookup.items():
        q = q.where(getattr(model_cls, k) == v)
    existing = session.execute(q).scalar_one_or_none()
    if existing is not None:
        for k, v in defaults.items():
            setattr(existing, k, v)
        return existing
    row = model_cls(tenant_id=tenant_id, **lookup, **defaults)
    session.add(row)
    session.flush()
    return row


def refresh_dim_date(
    session: Session, *, tenant_id: UUID, horizon_days_past: int, horizon_days_future: int
) -> int:
    today = date.today()
    start = today - timedelta(days=horizon_days_past)
    end = today + timedelta(days=horizon_days_future)
    existing = {
        d.date_key
        for d in session.execute(
            select(A.DimDate).where(
                A.DimDate.tenant_id == tenant_id,
                A.DimDate.date_key >= start,
                A.DimDate.date_key <= end,
            )
        ).scalars().all()
    }
    inserted = 0
    cur = start
    while cur <= end:
        if cur not in existing:
            iso_year, iso_week, iso_dow = cur.isocalendar()
            session.add(
                A.DimDate(
                    tenant_id=tenant_id,
                    date_key=cur,
                    iso_year=iso_year,
                    iso_week=iso_week,
                    iso_dow=iso_dow,
                    quarter=((cur.month - 1) // 3) + 1,
                    month=cur.month,
                    is_weekend=iso_dow >= 6,
                )
            )
            inserted += 1
        cur += timedelta(days=1)
    session.flush()
    return inserted


def refresh_dim_customer(session: Session, *, tenant_id: UUID) -> int:
    customers = session.execute(
        select(BM.Customer).where(BM.Customer.tenant_id == tenant_id)
    ).scalars().all()
    for c in customers:
        _upsert(
            session,
            A.DimCustomer,
            lookup={"customer_id": c.id},
            defaults={
                "code": c.code,
                "name": c.name,
                "incoterm": c.incoterm,
                "payment_terms_days": c.payment_terms_days,
            },
            tenant_id=tenant_id,
        )
    session.flush()
    return len(customers)


def refresh_dim_article(session: Session, *, tenant_id: UUID) -> int:
    rows = session.execute(
        select(MM.ProductVariant, MM.Product).join(
            MM.Product, MM.Product.id == MM.ProductVariant.product_id
        ).where(MM.ProductVariant.tenant_id == tenant_id)
    ).all()
    for variant, product in rows:
        _upsert(
            session,
            A.DimArticle,
            lookup={"product_variant_id": variant.id},
            defaults={
                "product_id": product.id,
                "product_code": product.code,
                "product_name": product.name,
                "product_type": product.type,
                "variant_code": variant.code,
                "variant_name": variant.name,
                "gsm": variant.gsm,
                "width_cm": variant.width_cm,
            },
            tenant_id=tenant_id,
        )
    session.flush()
    return len(rows)


def refresh_dim_plant(session: Session, *, tenant_id: UUID) -> int:
    plants = session.execute(
        select(BM.Plant).where(BM.Plant.tenant_id == tenant_id)
    ).scalars().all()
    for p in plants:
        _upsert(
            session,
            A.DimPlant,
            lookup={"plant_id": p.id},
            defaults={"code": p.code, "name": p.name},
            tenant_id=tenant_id,
        )
    session.flush()
    return len(plants)


def refresh_dim_machine(session: Session, *, tenant_id: UUID) -> int:
    rows = session.execute(
        select(PLM.PsmMachine, BM.WorkCenter).join(
            BM.WorkCenter, BM.WorkCenter.id == PLM.PsmMachine.work_center_id
        ).where(PLM.PsmMachine.tenant_id == tenant_id)
    ).all()
    for machine, wc in rows:
        _upsert(
            session,
            A.DimMachine,
            lookup={"psm_machine_id": machine.id},
            defaults={
                "code": machine.code,
                "name": machine.name,
                "work_center_code": wc.code if wc else None,
                "process_family": wc.process_family if wc else None,
            },
            tenant_id=tenant_id,
        )
    session.flush()
    return len(rows)


def refresh_dim_supplier(session: Session, *, tenant_id: UUID) -> int:
    sups = session.execute(
        select(BM.Supplier).where(BM.Supplier.tenant_id == tenant_id)
    ).scalars().all()
    for s in sups:
        _upsert(
            session,
            A.DimSupplier,
            lookup={"supplier_id": s.id},
            defaults={"code": s.code, "name": s.name},
            tenant_id=tenant_id,
        )
    session.flush()
    return len(sups)


def refresh_fact_sales(session: Session, *, tenant_id: UUID) -> int:
    """Walk shipment_line × sales_order_line. Each row is a realised
    shipment increment. on_time = shipped_date <= requested_delivery;
    in_full = qty_shipped >= qty_ordered."""
    rows = session.execute(
        select(SLM.ShipmentLine, SLM.Shipment, SLM.SalesOrderLine, SLM.SalesOrder).join(
            SLM.Shipment, SLM.Shipment.id == SLM.ShipmentLine.shipment_id
        ).join(
            SLM.SalesOrderLine, SLM.SalesOrderLine.id == SLM.ShipmentLine.sales_order_line_id
        ).join(
            SLM.SalesOrder, SLM.SalesOrder.id == SLM.SalesOrderLine.sales_order_id
        ).where(
            SLM.ShipmentLine.tenant_id == tenant_id,
            SLM.Shipment.status.in_(("SHIPPED", "DELIVERED")),
        )
    ).all()
    count = 0
    for ship_line, shipment, so_line, so in rows:
        revenue = (so_line.unit_price or Decimal("0")) * (ship_line.qty_primary or Decimal("0"))
        cogs = revenue * Decimal("0.6")  # placeholder, see Phase 2h notes
        on_time = (
            shipment.shipped_date is not None
            and so.requested_delivery is not None
            and shipment.shipped_date <= so.requested_delivery
        )
        in_full = (ship_line.qty_primary or Decimal("0")) >= (so_line.qty_ordered or Decimal("0"))
        _upsert(
            session,
            A.FactSales,
            lookup={
                "sales_order_line_id": so_line.id,
                "shipment_line_id": ship_line.id,
            },
            defaults={
                "sales_order_id": so.id,
                "shipment_id": shipment.id,
                "customer_id": so.customer_id,
                "product_variant_id": so_line.product_variant_id,
                "plant_id": so.plant_id,
                "requested_delivery": so.requested_delivery,
                "promised_delivery": so.promised_delivery,
                "shipped_date": shipment.shipped_date,
                "qty_shipped": ship_line.qty_primary or Decimal("0"),
                "revenue": revenue,
                "cogs": cogs,
                "margin": revenue - cogs,
                "is_on_time": on_time,
                "is_in_full": in_full,
            },
            tenant_id=tenant_id,
        )
        count += 1
    session.flush()
    return count


def refresh_fact_production(session: Session, *, tenant_id: UUID) -> int:
    rows = session.execute(
        select(PRDM.ProductionOperation, PRDM.ProductionOrder).join(
            PRDM.ProductionOrder,
            PRDM.ProductionOrder.id == PRDM.ProductionOperation.production_order_id,
        ).where(PRDM.ProductionOperation.tenant_id == tenant_id)
    ).all()
    count = 0
    for op, po in rows:
        # planned_minutes / actual_minutes from the routing op + log
        planned_min = Decimal("0")
        actual_min = Decimal("0")
        if op.routing_operation_id is not None:
            ro = session.get(MM.RoutingOperation, op.routing_operation_id)
            if ro is not None:
                planned_min = (ro.setup_minutes or Decimal("0")) + (
                    (ro.run_minutes_per_uom or Decimal("0")) * (op.qty_planned or Decimal("0"))
                )
                actual_min = (ro.setup_minutes or Decimal("0")) + (
                    (ro.run_minutes_per_uom or Decimal("0")) * (op.qty_good or Decimal("0"))
                )
        # completed_date from the most recent OP_END log
        completed_date = None
        log = session.execute(
            select(PRDM.ProdOpLog).where(
                PRDM.ProdOpLog.tenant_id == tenant_id,
                PRDM.ProdOpLog.production_operation_id == op.id,
                PRDM.ProdOpLog.kind == "OP_END",
            ).order_by(PRDM.ProdOpLog.occurred_at.desc()).limit(1)
        ).scalar_one_or_none()
        if log is not None:
            completed_date = log.occurred_at.date()
        _upsert(
            session,
            A.FactProduction,
            lookup={"production_operation_id": op.id},
            defaults={
                "production_order_id": po.id,
                "product_variant_id": po.product_variant_id,
                "plant_id": po.plant_id,
                "work_center_id": op.work_center_id,
                "psm_machine_id": None,
                "completed_date": completed_date,
                "qty_planned": op.qty_planned or Decimal("0"),
                "qty_good": op.qty_good or Decimal("0"),
                "qty_scrap": op.qty_scrap or Decimal("0"),
                "planned_minutes": planned_min,
                "actual_minutes": actual_min,
            },
            tenant_id=tenant_id,
        )
        count += 1
    session.flush()
    return count


def refresh_fact_quality(session: Session, *, tenant_id: UUID) -> int:
    lots = session.execute(
        select(QM.InspectionLot).where(QM.InspectionLot.tenant_id == tenant_id)
    ).scalars().all()
    count = 0
    for lot in lots:
        results = session.execute(
            select(QM.InspectionResult).where(
                QM.InspectionResult.tenant_id == tenant_id,
                QM.InspectionResult.inspection_lot_id == lot.id,
            )
        ).scalars().all()
        defect_count = sum(1 for r in results if r.verdict == "NOT_OK")
        # Phase Tally-lite P3 (S2): materialise DHU at write time so the
        # quality dashboard reads it directly. Falls back to NULL when
        # qty_inspected_m is zero (no divide-by-zero), preserving the
        # "we measured zero" semantics.
        qty_inspected = Decimal("0")  # tenant-supplied via API in Phase 2-Plus
        dhu = (
            (Decimal(defect_count) * Decimal("100") / qty_inspected).quantize(Decimal("0.0001"))
            if qty_inspected > 0
            else None
        )
        _upsert(
            session,
            A.FactQuality,
            lookup={"inspection_lot_id": lot.id},
            defaults={
                "product_variant_id": lot.product_variant_id,
                "kind": lot.kind,
                "status": lot.status,
                "inspected_date": lot.inspected_date,
                "defect_count": defect_count,
                "qty_inspected_m": qty_inspected,
                "dhu_value": dhu,
            },
            tenant_id=tenant_id,
        )
        count += 1
    session.flush()
    return count


def refresh_fact_maintenance(session: Session, *, tenant_id: UUID) -> int:
    wos = session.execute(
        select(MNT.WorkOrder).where(MNT.WorkOrder.tenant_id == tenant_id)
    ).scalars().all()
    count = 0
    for wo in wos:
        downtime = Decimal("0")
        severity = None
        if wo.breakdown_event_id is not None:
            event = session.get(MNT.BreakdownEvent, wo.breakdown_event_id)
            if event is not None:
                downtime = event.expected_downtime_minutes or Decimal("0")
                severity = event.severity
        completed_date = None
        if wo.actual_end is not None:
            completed_date = wo.actual_end.date()
        _upsert(
            session,
            A.FactMaintenance,
            lookup={"work_order_id": wo.id},
            defaults={
                "asset_id": wo.asset_id,
                "psm_machine_id": None,  # resolved later via asset.psm_machine_id
                "kind": wo.kind,
                "status": wo.status,
                "breakdown_severity": severity,
                "completed_date": completed_date,
                "downtime_minutes": downtime,
            },
            tenant_id=tenant_id,
        )
        count += 1
    session.flush()
    return count


def refresh_all(
    session: Session,
    *,
    tenant_id: UUID,
    horizon_days_past: int = 365,
    horizon_days_future: int = 30,
) -> dict:
    out = {
        "dim_dates": refresh_dim_date(
            session,
            tenant_id=tenant_id,
            horizon_days_past=horizon_days_past,
            horizon_days_future=horizon_days_future,
        ),
        "dim_customers": refresh_dim_customer(session, tenant_id=tenant_id),
        "dim_articles": refresh_dim_article(session, tenant_id=tenant_id),
        "dim_plants": refresh_dim_plant(session, tenant_id=tenant_id),
        "dim_machines": refresh_dim_machine(session, tenant_id=tenant_id),
        "dim_suppliers": refresh_dim_supplier(session, tenant_id=tenant_id),
        "fact_sales": refresh_fact_sales(session, tenant_id=tenant_id),
        "fact_production": refresh_fact_production(session, tenant_id=tenant_id),
        "fact_quality": refresh_fact_quality(session, tenant_id=tenant_id),
        "fact_maintenance": refresh_fact_maintenance(session, tenant_id=tenant_id),
    }
    session.commit()
    return out


# --------------------------------------------------------------------------
# KPI queries
# --------------------------------------------------------------------------


def _filter_sales(q, *, tenant_id: UUID, from_date: date, to_date: date,
                  customer_id=None, plant_id=None, product_variant_id=None):
    q = q.where(
        A.FactSales.tenant_id == tenant_id,
        A.FactSales.shipped_date >= from_date,
        A.FactSales.shipped_date <= to_date,
    )
    if customer_id is not None:
        q = q.where(A.FactSales.customer_id == customer_id)
    if plant_id is not None:
        q = q.where(A.FactSales.plant_id == plant_id)
    if product_variant_id is not None:
        q = q.where(A.FactSales.product_variant_id == product_variant_id)
    return q


def kpi_otif(session: Session, *, tenant_id: UUID, from_date: date, to_date: date,
             customer_id=None, plant_id=None, product_variant_id=None) -> dict:
    rows = session.execute(
        _filter_sales(
            select(A.FactSales),
            tenant_id=tenant_id,
            from_date=from_date,
            to_date=to_date,
            customer_id=customer_id,
            plant_id=plant_id,
            product_variant_id=product_variant_id,
        )
    ).scalars().all()
    n = len(rows)
    if n == 0:
        return {
            "period_from": from_date,
            "period_to": to_date,
            "rows_evaluated": 0,
            "on_time_pct": Decimal("0"),
            "in_full_pct": Decimal("0"),
            "otif_pct": Decimal("0"),
        }
    on_time = sum(1 for r in rows if r.is_on_time)
    in_full = sum(1 for r in rows if r.is_in_full)
    otif = sum(1 for r in rows if r.is_on_time and r.is_in_full)
    pct = lambda x: (Decimal(x) / Decimal(n) * Decimal("100")).quantize(Decimal("0.01"))
    return {
        "period_from": from_date,
        "period_to": to_date,
        "rows_evaluated": n,
        "on_time_pct": pct(on_time),
        "in_full_pct": pct(in_full),
        "otif_pct": pct(otif),
    }


def kpi_first_pass_yield(session: Session, *, tenant_id: UUID, from_date: date, to_date: date,
                         plant_id=None, product_variant_id=None) -> dict:
    q = select(A.FactProduction).where(
        A.FactProduction.tenant_id == tenant_id,
        A.FactProduction.completed_date.isnot(None),
        A.FactProduction.completed_date >= from_date,
        A.FactProduction.completed_date <= to_date,
    )
    if plant_id is not None:
        q = q.where(A.FactProduction.plant_id == plant_id)
    if product_variant_id is not None:
        q = q.where(A.FactProduction.product_variant_id == product_variant_id)
    rows = session.execute(q).scalars().all()
    qty_good = sum((r.qty_good or Decimal("0")) for r in rows)
    qty_scrap = sum((r.qty_scrap or Decimal("0")) for r in rows)
    total = qty_good + qty_scrap
    fpy = (qty_good / total * Decimal("100")) if total > 0 else Decimal("0")
    return {
        "period_from": from_date,
        "period_to": to_date,
        "operations_evaluated": len(rows),
        "qty_good": qty_good,
        "qty_scrap": qty_scrap,
        "first_pass_yield_pct": fpy.quantize(Decimal("0.01")),
    }


def kpi_defects_per_100m(session: Session, *, tenant_id: UUID, from_date: date, to_date: date,
                          product_variant_id=None) -> dict:
    q = select(A.FactQuality).where(
        A.FactQuality.tenant_id == tenant_id,
        A.FactQuality.inspected_date.isnot(None),
        A.FactQuality.inspected_date >= from_date,
        A.FactQuality.inspected_date <= to_date,
    )
    if product_variant_id is not None:
        q = q.where(A.FactQuality.product_variant_id == product_variant_id)
    rows = session.execute(q).scalars().all()
    total_defects = sum(r.defect_count or 0 for r in rows)
    total_qty = sum((r.qty_inspected_m or Decimal("0")) for r in rows)
    rate = (Decimal(total_defects) / total_qty * Decimal("100")) if total_qty > 0 else Decimal("0")
    return {
        "period_from": from_date,
        "period_to": to_date,
        "inspections_evaluated": len(rows),
        "total_defects": total_defects,
        "total_qty_inspected_m": total_qty,
        "defects_per_100m": rate.quantize(Decimal("0.01")),
    }


def kpi_machine_utilization(session: Session, *, tenant_id: UUID, from_date: date, to_date: date) -> dict:
    rows = session.execute(
        select(A.FactProduction).where(
            A.FactProduction.tenant_id == tenant_id,
            A.FactProduction.completed_date.isnot(None),
            A.FactProduction.completed_date >= from_date,
            A.FactProduction.completed_date <= to_date,
            A.FactProduction.psm_machine_id.isnot(None),
        )
    ).scalars().all()
    by_machine: dict[UUID, dict[str, Decimal]] = {}
    for r in rows:
        if r.psm_machine_id is None:
            continue
        agg = by_machine.setdefault(
            r.psm_machine_id, {"planned_minutes": Decimal("0"), "actual_minutes": Decimal("0")}
        )
        agg["planned_minutes"] += r.planned_minutes or Decimal("0")
        agg["actual_minutes"] += r.actual_minutes or Decimal("0")
    out_rows = []
    for mid, agg in by_machine.items():
        machine = session.execute(
            select(A.DimMachine).where(
                A.DimMachine.tenant_id == tenant_id,
                A.DimMachine.psm_machine_id == mid,
            )
        ).scalar_one_or_none()
        util = (
            (agg["actual_minutes"] / agg["planned_minutes"] * Decimal("100"))
            if agg["planned_minutes"] > 0
            else Decimal("0")
        )
        out_rows.append({
            "psm_machine_id": mid,
            "machine_code": machine.code if machine else "?",
            "planned_minutes": agg["planned_minutes"],
            "actual_minutes": agg["actual_minutes"],
            "utilization_pct": util.quantize(Decimal("0.01")),
        })
    return {"period_from": from_date, "period_to": to_date, "rows": out_rows}


def kpi_plan_adherence(session: Session, *, tenant_id: UUID, from_date: date, to_date: date,
                       plant_id=None) -> dict:
    q = select(A.FactProduction).where(
        A.FactProduction.tenant_id == tenant_id,
        A.FactProduction.completed_date.isnot(None),
        A.FactProduction.completed_date >= from_date,
        A.FactProduction.completed_date <= to_date,
    )
    if plant_id is not None:
        q = q.where(A.FactProduction.plant_id == plant_id)
    rows = session.execute(q).scalars().all()
    qty_planned = sum((r.qty_planned or Decimal("0")) for r in rows)
    qty_completed = sum((r.qty_good or Decimal("0")) for r in rows)
    pct = (qty_completed / qty_planned * Decimal("100")) if qty_planned > 0 else Decimal("0")
    return {
        "period_from": from_date,
        "period_to": to_date,
        "operations_evaluated": len(rows),
        "qty_planned": qty_planned,
        "qty_completed": qty_completed,
        "plan_adherence_pct": pct.quantize(Decimal("0.01")),
    }


def kpi_margin(session: Session, *, tenant_id: UUID, from_date: date, to_date: date,
               group_by: str = "customer") -> dict:
    """Margin pivoted by customer or article. ``group_by`` ∈
    {customer, article}."""
    rows = session.execute(
        _filter_sales(
            select(A.FactSales),
            tenant_id=tenant_id,
            from_date=from_date,
            to_date=to_date,
        )
    ).scalars().all()
    bucket: dict[UUID, dict[str, Decimal]] = {}
    for r in rows:
        key = r.customer_id if group_by == "customer" else r.product_variant_id
        agg = bucket.setdefault(
            key, {"revenue": Decimal("0"), "cogs": Decimal("0"), "margin": Decimal("0")}
        )
        agg["revenue"] += r.revenue or Decimal("0")
        agg["cogs"] += r.cogs or Decimal("0")
        agg["margin"] += r.margin or Decimal("0")

    out = []
    for key, agg in bucket.items():
        if group_by == "customer":
            dim = session.execute(
                select(A.DimCustomer).where(
                    A.DimCustomer.tenant_id == tenant_id,
                    A.DimCustomer.customer_id == key,
                )
            ).scalar_one_or_none()
            label = dim.code if dim else str(key)
        else:
            dim = session.execute(
                select(A.DimArticle).where(
                    A.DimArticle.tenant_id == tenant_id,
                    A.DimArticle.product_variant_id == key,
                )
            ).scalar_one_or_none()
            label = dim.variant_code if dim else str(key)
        margin_pct = (
            (agg["margin"] / agg["revenue"] * Decimal("100"))
            if agg["revenue"] > 0
            else Decimal("0")
        )
        out.append({
            "grouping_key": str(key),
            "grouping_value": label,
            "revenue": agg["revenue"],
            "cogs": agg["cogs"],
            "margin": agg["margin"],
            "margin_pct": margin_pct.quantize(Decimal("0.01")),
        })
    return {
        "period_from": from_date,
        "period_to": to_date,
        "group_by": group_by,
        "rows": out,
    }


# --------------------------------------------------------------------------
# Phase 3m — KPI trends + drill-downs
# --------------------------------------------------------------------------


def _iter_buckets(from_date: date, to_date: date, *, bucket: str):
    """Yield (bucket_start, bucket_end) tuples covering [from_date,
    to_date]. Supported buckets: ``WEEK`` (ISO week, Monday-anchored)
    and ``DAY``.
    """
    if bucket not in ("WEEK", "DAY"):
        raise ValueError("bucket must be WEEK or DAY")
    if bucket == "DAY":
        cur = from_date
        while cur <= to_date:
            yield cur, cur
            cur += timedelta(days=1)
        return
    # WEEK — anchor to Monday
    cur = from_date - timedelta(days=from_date.weekday())
    while cur <= to_date:
        end = cur + timedelta(days=6)
        yield cur, end
        cur += timedelta(days=7)


def kpi_otif_trend(
    session: Session,
    *,
    tenant_id: UUID,
    from_date: date,
    to_date: date,
    bucket: str = "WEEK",
    customer_id=None,
    plant_id=None,
    product_variant_id=None,
) -> dict:
    """Per-bucket OTIF percentages over the window. Mirrors
    :func:`kpi_otif` per bucket so the chart line is comparable to
    the headline number."""
    rows = session.execute(
        _filter_sales(
            select(A.FactSales),
            tenant_id=tenant_id,
            from_date=from_date,
            to_date=to_date,
            customer_id=customer_id,
            plant_id=plant_id,
            product_variant_id=product_variant_id,
        )
    ).scalars().all()
    by_bucket: dict[date, list] = {}
    for r in rows:
        if r.shipped_date is None:
            continue
        key = r.shipped_date - timedelta(days=r.shipped_date.weekday()) if bucket == "WEEK" else r.shipped_date
        by_bucket.setdefault(key, []).append(r)

    out_buckets = []
    for b_from, b_to in _iter_buckets(from_date, to_date, bucket=bucket):
        rs = by_bucket.get(b_from, [])
        n = len(rs)
        if n == 0:
            on_time_pct = in_full_pct = otif_pct = Decimal("0")
        else:
            on_time = sum(1 for r in rs if r.is_on_time)
            in_full = sum(1 for r in rs if r.is_in_full)
            otif = sum(1 for r in rs if r.is_on_time and r.is_in_full)
            on_time_pct = (Decimal(on_time) / Decimal(n) * Decimal("100")).quantize(Decimal("0.01"))
            in_full_pct = (Decimal(in_full) / Decimal(n) * Decimal("100")).quantize(Decimal("0.01"))
            otif_pct = (Decimal(otif) / Decimal(n) * Decimal("100")).quantize(Decimal("0.01"))
        out_buckets.append(
            {
                "bucket_start": b_from,
                "bucket_end": b_to,
                "rows_evaluated": n,
                "on_time_pct": on_time_pct,
                "in_full_pct": in_full_pct,
                "otif_pct": otif_pct,
            }
        )
    return {
        "period_from": from_date,
        "period_to": to_date,
        "bucket": bucket,
        "buckets": out_buckets,
    }


def _bucket_production(
    session: Session,
    *,
    tenant_id: UUID,
    from_date: date,
    to_date: date,
    plant_id=None,
    product_variant_id=None,
):
    q = select(A.FactProduction).where(
        A.FactProduction.tenant_id == tenant_id,
        A.FactProduction.completed_date.isnot(None),
        A.FactProduction.completed_date >= from_date,
        A.FactProduction.completed_date <= to_date,
    )
    if plant_id is not None:
        q = q.where(A.FactProduction.plant_id == plant_id)
    if product_variant_id is not None:
        q = q.where(A.FactProduction.product_variant_id == product_variant_id)
    return session.execute(q).scalars().all()


def kpi_first_pass_yield_trend(
    session: Session,
    *,
    tenant_id: UUID,
    from_date: date,
    to_date: date,
    bucket: str = "WEEK",
    plant_id=None,
    product_variant_id=None,
) -> dict:
    rows = _bucket_production(
        session,
        tenant_id=tenant_id,
        from_date=from_date,
        to_date=to_date,
        plant_id=plant_id,
        product_variant_id=product_variant_id,
    )
    by_bucket: dict[date, list] = {}
    for r in rows:
        d = r.completed_date
        key = d - timedelta(days=d.weekday()) if bucket == "WEEK" else d
        by_bucket.setdefault(key, []).append(r)
    out = []
    for b_from, b_to in _iter_buckets(from_date, to_date, bucket=bucket):
        rs = by_bucket.get(b_from, [])
        qty_good = sum((r.qty_good or Decimal("0")) for r in rs)
        qty_scrap = sum((r.qty_scrap or Decimal("0")) for r in rs)
        total = qty_good + qty_scrap
        fpy = (qty_good / total * Decimal("100")) if total > 0 else Decimal("0")
        out.append(
            {
                "bucket_start": b_from,
                "bucket_end": b_to,
                "operations_evaluated": len(rs),
                "qty_good": qty_good,
                "qty_scrap": qty_scrap,
                "first_pass_yield_pct": fpy.quantize(Decimal("0.01")),
            }
        )
    return {"period_from": from_date, "period_to": to_date, "bucket": bucket, "buckets": out}


def kpi_plan_adherence_trend(
    session: Session,
    *,
    tenant_id: UUID,
    from_date: date,
    to_date: date,
    bucket: str = "WEEK",
    plant_id=None,
) -> dict:
    rows = _bucket_production(
        session,
        tenant_id=tenant_id,
        from_date=from_date,
        to_date=to_date,
        plant_id=plant_id,
    )
    by_bucket: dict[date, list] = {}
    for r in rows:
        d = r.completed_date
        key = d - timedelta(days=d.weekday()) if bucket == "WEEK" else d
        by_bucket.setdefault(key, []).append(r)
    out = []
    for b_from, b_to in _iter_buckets(from_date, to_date, bucket=bucket):
        rs = by_bucket.get(b_from, [])
        qty_planned = sum((r.qty_planned or Decimal("0")) for r in rs)
        qty_completed = sum((r.qty_good or Decimal("0")) for r in rs)
        pct = (qty_completed / qty_planned * Decimal("100")) if qty_planned > 0 else Decimal("0")
        out.append(
            {
                "bucket_start": b_from,
                "bucket_end": b_to,
                "operations_evaluated": len(rs),
                "qty_planned": qty_planned,
                "qty_completed": qty_completed,
                "plan_adherence_pct": pct.quantize(Decimal("0.01")),
            }
        )
    return {"period_from": from_date, "period_to": to_date, "bucket": bucket, "buckets": out}


def kpi_defects_per_100m_trend(
    session: Session,
    *,
    tenant_id: UUID,
    from_date: date,
    to_date: date,
    bucket: str = "WEEK",
    product_variant_id=None,
) -> dict:
    q = select(A.FactQuality).where(
        A.FactQuality.tenant_id == tenant_id,
        A.FactQuality.inspected_date.isnot(None),
        A.FactQuality.inspected_date >= from_date,
        A.FactQuality.inspected_date <= to_date,
    )
    if product_variant_id is not None:
        q = q.where(A.FactQuality.product_variant_id == product_variant_id)
    rows = session.execute(q).scalars().all()
    by_bucket: dict[date, list] = {}
    for r in rows:
        d = r.inspected_date
        key = d - timedelta(days=d.weekday()) if bucket == "WEEK" else d
        by_bucket.setdefault(key, []).append(r)
    out = []
    for b_from, b_to in _iter_buckets(from_date, to_date, bucket=bucket):
        rs = by_bucket.get(b_from, [])
        defects = sum(r.defect_count or 0 for r in rs)
        qty = sum((r.qty_inspected_m or Decimal("0")) for r in rs)
        rate = (Decimal(defects) / qty * Decimal("100")) if qty > 0 else Decimal("0")
        out.append(
            {
                "bucket_start": b_from,
                "bucket_end": b_to,
                "inspections_evaluated": len(rs),
                "total_defects": defects,
                "total_qty_inspected_m": qty,
                "defects_per_100m": rate.quantize(Decimal("0.01")),
            }
        )
    return {"period_from": from_date, "period_to": to_date, "bucket": bucket, "buckets": out}


def kpi_machine_utilization_trend(
    session: Session,
    *,
    tenant_id: UUID,
    from_date: date,
    to_date: date,
    bucket: str = "WEEK",
) -> dict:
    """Aggregated across all machines per bucket (planned vs actual
    minutes, util %). Per-machine breakout still lives on the
    non-trend endpoint."""
    rows = session.execute(
        select(A.FactProduction).where(
            A.FactProduction.tenant_id == tenant_id,
            A.FactProduction.completed_date.isnot(None),
            A.FactProduction.completed_date >= from_date,
            A.FactProduction.completed_date <= to_date,
        )
    ).scalars().all()
    by_bucket: dict[date, list] = {}
    for r in rows:
        d = r.completed_date
        key = d - timedelta(days=d.weekday()) if bucket == "WEEK" else d
        by_bucket.setdefault(key, []).append(r)
    out = []
    for b_from, b_to in _iter_buckets(from_date, to_date, bucket=bucket):
        rs = by_bucket.get(b_from, [])
        planned = sum((r.planned_minutes or Decimal("0")) for r in rs)
        actual = sum((r.actual_minutes or Decimal("0")) for r in rs)
        util = (actual / planned * Decimal("100")) if planned > 0 else Decimal("0")
        out.append(
            {
                "bucket_start": b_from,
                "bucket_end": b_to,
                "planned_minutes": planned,
                "actual_minutes": actual,
                "utilization_pct": util.quantize(Decimal("0.01")),
            }
        )
    return {"period_from": from_date, "period_to": to_date, "bucket": bucket, "buckets": out}


# --- Drill-downs -----------------------------------------------------------


def drill_sales(
    session: Session,
    *,
    tenant_id: UUID,
    from_date: date,
    to_date: date,
    only_breaches: bool = False,
    customer_id=None,
    plant_id=None,
    product_variant_id=None,
    limit: int = 200,
) -> dict:
    """Return up to ``limit`` underlying ``FactSales`` rows for the
    window, optionally narrowed to OTIF breaches (where on_time or
    in_full is false). Used by the analytics drill drawer."""
    q = _filter_sales(
        select(A.FactSales),
        tenant_id=tenant_id,
        from_date=from_date,
        to_date=to_date,
        customer_id=customer_id,
        plant_id=plant_id,
        product_variant_id=product_variant_id,
    ).order_by(A.FactSales.shipped_date.desc()).limit(limit)
    rows = session.execute(q).scalars().all()
    if only_breaches:
        rows = [r for r in rows if not (r.is_on_time and r.is_in_full)]
    out = []
    for r in rows:
        cust = session.execute(
            select(A.DimCustomer).where(
                A.DimCustomer.tenant_id == tenant_id,
                A.DimCustomer.customer_id == r.customer_id,
            )
        ).scalar_one_or_none()
        art = session.execute(
            select(A.DimArticle).where(
                A.DimArticle.tenant_id == tenant_id,
                A.DimArticle.product_variant_id == r.product_variant_id,
            )
        ).scalar_one_or_none()
        out.append(
            {
                "fact_id": r.id,
                "shipped_date": r.shipped_date,
                "requested_delivery": r.requested_delivery,
                "customer_code": cust.code if cust else None,
                "article_code": art.variant_code if art else None,
                "qty_shipped": r.qty_shipped,
                "revenue": r.revenue,
                "margin": r.margin,
                "is_on_time": r.is_on_time,
                "is_in_full": r.is_in_full,
            }
        )
    return {
        "period_from": from_date,
        "period_to": to_date,
        "rows": out,
        "row_count": len(out),
    }


def drill_production(
    session: Session,
    *,
    tenant_id: UUID,
    from_date: date,
    to_date: date,
    only_under_target: bool = False,
    target_pct: Decimal = Decimal("95"),
    plant_id=None,
    product_variant_id=None,
    limit: int = 200,
) -> dict:
    """Underlying ``FactProduction`` rows. ``only_under_target``
    filters to ops whose first-pass yield (qty_good / (good+scrap))
    falls below ``target_pct``."""
    q = select(A.FactProduction).where(
        A.FactProduction.tenant_id == tenant_id,
        A.FactProduction.completed_date.isnot(None),
        A.FactProduction.completed_date >= from_date,
        A.FactProduction.completed_date <= to_date,
    )
    if plant_id is not None:
        q = q.where(A.FactProduction.plant_id == plant_id)
    if product_variant_id is not None:
        q = q.where(A.FactProduction.product_variant_id == product_variant_id)
    rows = session.execute(q.order_by(A.FactProduction.completed_date.desc()).limit(limit)).scalars().all()
    out = []
    for r in rows:
        good = r.qty_good or Decimal("0")
        scrap = r.qty_scrap or Decimal("0")
        total = good + scrap
        fpy = (good / total * Decimal("100")) if total > 0 else Decimal("0")
        if only_under_target and fpy >= target_pct:
            continue
        art = session.execute(
            select(A.DimArticle).where(
                A.DimArticle.tenant_id == tenant_id,
                A.DimArticle.product_variant_id == r.product_variant_id,
            )
        ).scalar_one_or_none()
        out.append(
            {
                "fact_id": r.id,
                "completed_date": r.completed_date,
                "production_order_id": r.production_order_id,
                "production_operation_id": r.production_operation_id,
                "article_code": art.variant_code if art else None,
                "qty_planned": r.qty_planned,
                "qty_good": good,
                "qty_scrap": scrap,
                "first_pass_yield_pct": fpy.quantize(Decimal("0.01")),
                "planned_minutes": r.planned_minutes,
                "actual_minutes": r.actual_minutes,
            }
        )
    return {
        "period_from": from_date,
        "period_to": to_date,
        "rows": out,
        "row_count": len(out),
    }


def drill_quality(
    session: Session,
    *,
    tenant_id: UUID,
    from_date: date,
    to_date: date,
    only_with_defects: bool = False,
    product_variant_id=None,
    limit: int = 200,
) -> dict:
    """Underlying ``FactQuality`` rows for the defects-per-100m drill."""
    q = select(A.FactQuality).where(
        A.FactQuality.tenant_id == tenant_id,
        A.FactQuality.inspected_date.isnot(None),
        A.FactQuality.inspected_date >= from_date,
        A.FactQuality.inspected_date <= to_date,
    )
    if product_variant_id is not None:
        q = q.where(A.FactQuality.product_variant_id == product_variant_id)
    rows = session.execute(q.order_by(A.FactQuality.inspected_date.desc()).limit(limit)).scalars().all()
    out = []
    for r in rows:
        if only_with_defects and (r.defect_count or 0) == 0:
            continue
        art = (
            session.execute(
                select(A.DimArticle).where(
                    A.DimArticle.tenant_id == tenant_id,
                    A.DimArticle.product_variant_id == r.product_variant_id,
                )
            ).scalar_one_or_none()
            if r.product_variant_id
            else None
        )
        out.append(
            {
                "fact_id": r.id,
                "inspection_lot_id": r.inspection_lot_id,
                "inspected_date": r.inspected_date,
                "kind": r.kind,
                "status": r.status,
                "article_code": art.variant_code if art else None,
                "defect_count": r.defect_count,
                "qty_inspected_m": r.qty_inspected_m,
            }
        )
    return {
        "period_from": from_date,
        "period_to": to_date,
        "rows": out,
        "row_count": len(out),
    }
