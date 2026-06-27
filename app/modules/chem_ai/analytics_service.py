"""V2D-CHM · Specialty-chemical analytics (Phase C4).

Read-model KPIs spanning batch / QA / lab / inventory for the analytics
dashboard (gap-doc §"Integration and reporting needs"):
batch yield variance by formula family, first-pass QA release rate, COA
turnaround, retest/expiry exposure, and trial-to-commercial conversion.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session


def _q2(d: Decimal) -> float:
    return float(Decimal(d).quantize(Decimal("0.01")))


def batch_yield_by_family(session: Session, *, tenant_id: UUID) -> list[dict]:
    """Average realised yield % (actual/target) per formula family."""
    from app.modules.batch import models as BM
    from app.modules.formulation import models as FM

    rows = session.execute(
        select(BM.BatchOrder).where(
            BM.BatchOrder.tenant_id == tenant_id,
            BM.BatchOrder.actual_yield_qty.isnot(None),
            BM.BatchOrder.target_qty > 0,
        )
    ).scalars().all()
    if not rows:
        return []

    # Resolve each order's family via revision → master.product_family.
    rev_ids = {r.formula_revision_id for r in rows}
    revs = {
        rv.id: rv for rv in session.execute(
            select(FM.FormulaRevision).where(FM.FormulaRevision.id.in_(rev_ids))
        ).scalars()
    }
    master_ids = {rv.formula_master_id for rv in revs.values()}
    masters = {
        m.id: m for m in session.execute(
            select(FM.FormulaMaster).where(FM.FormulaMaster.id.in_(master_ids))
        ).scalars()
    }

    agg: dict[str, list[Decimal]] = {}
    for r in rows:
        rev = revs.get(r.formula_revision_id)
        fam = "UNKNOWN"
        if rev is not None:
            m = masters.get(rev.formula_master_id)
            fam = (m.product_family if m and m.product_family else "UNKNOWN")
        pct = Decimal(r.actual_yield_qty) / Decimal(r.target_qty) * Decimal(100)
        agg.setdefault(fam, []).append(pct)

    return [
        {"family": fam, "batches": len(vals), "avg_yield_pct": _q2(sum(vals) / len(vals))}
        for fam, vals in sorted(agg.items())
    ]


def first_pass_qa_rate(session: Session, *, tenant_id: UUID) -> dict:
    """APPROVED / (APPROVED + BLOCKED) — the share of releases that cleared QA."""
    from app.modules.qa_release import models as M

    counts = dict(session.execute(
        select(M.QaRelease.status, func.count())
        .where(M.QaRelease.tenant_id == tenant_id)
        .group_by(M.QaRelease.status)
    ).all())
    approved = counts.get("APPROVED", 0)
    blocked = counts.get("BLOCKED", 0)
    decided = approved + blocked
    rate = _q2(Decimal(approved) / Decimal(decided) * 100) if decided else None
    return {"approved": approved, "blocked": blocked, "first_pass_rate_pct": rate}


def coa_turnaround_hours(session: Session, *, tenant_id: UUID) -> dict:
    """Average hours from QA-release creation to COA issuance."""
    from app.modules.qa_release import models as M

    pairs = session.execute(
        select(M.CoaDocument.created_at, M.QaRelease.created_at)
        .join(M.QaRelease, M.QaRelease.id == M.CoaDocument.qa_release_id)
        .where(M.CoaDocument.tenant_id == tenant_id)
    ).all()
    if not pairs:
        return {"coa_count": 0, "avg_turnaround_hours": None}
    hours = [
        (coa_at - rel_at).total_seconds() / 3600.0
        for coa_at, rel_at in pairs if coa_at and rel_at
    ]
    avg = round(sum(hours) / len(hours), 2) if hours else None
    return {"coa_count": len(pairs), "avg_turnaround_hours": avg}


def retest_exposure(session: Session, *, tenant_id: UUID) -> dict:
    """Lots currently RETEST_DUE or EXPIRED — shelf-life exposure."""
    from app.modules.inventory.models import Lot

    counts = dict(session.execute(
        select(Lot.lot_status, func.count())
        .where(Lot.tenant_id == tenant_id, Lot.lot_status.in_(("RETEST_DUE", "EXPIRED")))
        .group_by(Lot.lot_status)
    ).all())
    return {
        "retest_due": counts.get("RETEST_DUE", 0),
        "expired": counts.get("EXPIRED", 0),
    }


def trial_to_commercial(session: Session, *, tenant_id: UUID) -> dict:
    """Conversion: transferred scale-ups / total trial requests."""
    from app.modules.lab import models as LM

    trials = session.execute(
        select(func.count()).select_from(LM.TrialRequest).where(LM.TrialRequest.tenant_id == tenant_id)
    ).scalar_one()
    transferred = session.execute(
        select(func.count()).select_from(LM.ScaleUpHandoff).where(
            LM.ScaleUpHandoff.tenant_id == tenant_id,
            LM.ScaleUpHandoff.status == "TRANSFERRED",
        )
    ).scalar_one()
    rate = _q2(Decimal(transferred) / Decimal(trials) * 100) if trials else None
    return {"trials": trials, "transferred_scaleups": transferred, "conversion_pct": rate}


def specialty_dashboard(session: Session, *, tenant_id: UUID) -> dict:
    """The full specialty-chemical KPI bundle for the analytics dashboard."""
    return {
        "batch_yield_by_family": batch_yield_by_family(session, tenant_id=tenant_id),
        "first_pass_qa": first_pass_qa_rate(session, tenant_id=tenant_id),
        "coa_turnaround": coa_turnaround_hours(session, tenant_id=tenant_id),
        "retest_exposure": retest_exposure(session, tenant_id=tenant_id),
        "trial_to_commercial": trial_to_commercial(session, tenant_id=tenant_id),
    }
