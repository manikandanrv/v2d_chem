"""CTS API — ``/api/v1/cts``."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app.deps import get_scoped_session
from app.modules.base.router import _crud_router
from app.modules.cts import models as M, schemas as S
from app.modules.inventory.models import Lot, TraceabilityLink

router = APIRouter(prefix="/api/v1/cts")

router.include_router(_crud_router("/cases", "cts.cases", M.ServiceCase, S.ServiceCaseIn, S.ServiceCaseOut))
router.include_router(_crud_router("/sample-requests", "cts.sample_requests", M.SampleRequest, S.SampleRequestIn, S.SampleRequestOut))
router.include_router(_crud_router("/complaints", "cts.complaints", M.Complaint, S.ComplaintIn, S.ComplaintOut))
router.include_router(_crud_router("/corrective-actions", "cts.capa", M.CorrectiveAction, S.CorrectiveActionIn, S.CorrectiveActionOut))
router.include_router(_crud_router("/visit-notes", "cts.visits", M.TechVisitNote, S.TechVisitNoteIn, S.TechVisitNoteOut))


@router.get("/complaints/{complaint_id}/root-cause", response_model=S.RootCauseOut, tags=["cts.complaints"])
def root_cause(complaint_id: UUID, scope=Depends(get_scoped_session)):
    """Root-cause workspace: surface the complaint's lot genealogy (the raw
    lots that fed the complained-about lot), plus its spec and shipment links."""
    db, principal = scope
    tid = principal.tenant_id
    c = db.get(M.Complaint, complaint_id)
    if c is None or c.tenant_id != tid:
        raise HTTPException(status_code=404, detail="Complaint not found")

    genealogy = []
    lot_code = None
    if c.lot_id:
        lot = db.get(Lot, c.lot_id)
        lot_code = lot.code if lot else None
        links = db.execute(
            select(TraceabilityLink).where(
                TraceabilityLink.tenant_id == tid,
                TraceabilityLink.to_lot_id == c.lot_id,
            )
        ).scalars().all()
        for link in links:
            src = db.get(Lot, link.from_lot_id)
            genealogy.append({
                "lot_id": link.from_lot_id,
                "code": src.code if src else "",
                "relation": link.relation,
            })
    return {
        "complaint_id": c.id,
        "lot_id": c.lot_id,
        "lot_code": lot_code,
        "shipment_id": c.shipment_id,
        "specification_id": c.specification_id,
        "genealogy": genealogy,
    }


@router.get("/analytics/complaint-summary", tags=["cts.analytics"])
def complaint_summary(scope=Depends(get_scoped_session)):
    """Complaint counts by status and severity — feeds the analytics dashboard."""
    db, principal = scope
    tid = principal.tenant_id
    rows = db.execute(
        select(M.Complaint).where(M.Complaint.tenant_id == tid)
    ).scalars().all()
    by_status: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    for c in rows:
        by_status[c.status] = by_status.get(c.status, 0) + 1
        by_severity[c.severity] = by_severity.get(c.severity, 0) + 1
    return {"total": len(rows), "by_status": by_status, "by_severity": by_severity}
