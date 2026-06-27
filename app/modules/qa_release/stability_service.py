"""V2D-CHM · QAR — stability & retest scheduler (Phase C4).

Scans chemical lots against their expiry / retest dates and transitions
``inventory.lot.lot_status`` accordingly: a lot past its expiry becomes
EXPIRED; a lot past its retest date becomes RETEST_DUE and gets a
``qa_release.retest_schedule`` row opened (idempotently). Runnable on demand
or by the Arq worker cron. Returns a tally for dashboards.
"""

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.core_.models import OutboxEvent
from app.modules.inventory.models import Lot
from app.modules.qa_release import models as M

# Lots in these statuses are still "live" and worth scanning.
_SCANNABLE = ("RELEASED", "QUARANTINE", "RETEST_DUE")


def run_stability_scan(session: Session, *, tenant_id: UUID, as_of: date | None = None) -> dict:
    """Transition lots by expiry/retest and open retest schedules. ``as_of``
    defaults to today (overridable for tests)."""
    today = as_of or date.today()

    lots = session.execute(
        select(Lot).where(
            Lot.tenant_id == tenant_id,
            Lot.lot_status.in_(_SCANNABLE),
        )
    ).scalars().all()

    expired = 0
    retest_due = 0
    scheduled = 0
    for lot in lots:
        if lot.expiry_date is not None and lot.expiry_date <= today:
            if lot.lot_status != "EXPIRED":
                lot.lot_status = "EXPIRED"
                lot.is_quarantined = True
                expired += 1
            continue
        if lot.retest_date is not None and lot.retest_date <= today:
            if lot.lot_status != "RETEST_DUE":
                lot.lot_status = "RETEST_DUE"
                retest_due += 1
            # Open a retest schedule if none is outstanding for this lot.
            existing = session.execute(
                select(M.RetestSchedule).where(
                    M.RetestSchedule.tenant_id == tenant_id,
                    M.RetestSchedule.lot_id == lot.id,
                    M.RetestSchedule.status == "SCHEDULED",
                )
            ).scalars().first()
            if existing is None:
                session.add(M.RetestSchedule(
                    tenant_id=tenant_id, lot_id=lot.id,
                    due_date=lot.retest_date, status="SCHEDULED",
                    notes="auto-opened by stability scan",
                ))
                scheduled += 1

    if expired or retest_due:
        session.add(OutboxEvent(
            tenant_id=tenant_id,
            event_type="qa_release.stability.scanned",
            aggregate_type="StabilityScan",
            aggregate_id=str(tenant_id),
            payload={"expired": expired, "retest_due": retest_due, "scheduled": scheduled},
        ))
    session.commit()
    return {
        "as_of": today.isoformat(),
        "scanned": len(lots),
        "expired": expired,
        "retest_due": retest_due,
        "retest_scheduled": scheduled,
    }


def list_due(session: Session, *, tenant_id: UUID) -> list[dict]:
    """Lots currently EXPIRED or RETEST_DUE — the stability/retest dashboard."""
    lots = session.execute(
        select(Lot).where(
            Lot.tenant_id == tenant_id,
            Lot.lot_status.in_(("EXPIRED", "RETEST_DUE")),
        )
    ).scalars().all()
    return [{
        "lot_id": lot.id,
        "code": lot.code,
        "lot_status": lot.lot_status,
        "expiry_date": lot.expiry_date.isoformat() if lot.expiry_date else None,
        "retest_date": lot.retest_date.isoformat() if lot.retest_date else None,
    } for lot in lots]
