from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.deps import get_scoped_session
from app.modules.base import service as base_service
from app.modules.base.router import _crud_router  # full GET/POST/PATCH/DELETE factory
from app.modules.hr import models as M
from app.modules.hr import schemas as S
from app.modules.hr import service


router = APIRouter(prefix="/api/v1/hr")
router.include_router(_crud_router("/employees", "hr.employees", M.Employee, S.EmployeeIn, S.EmployeeOut))
router.include_router(_crud_router("/skills", "hr.skills", M.Skill, S.SkillIn, S.SkillOut))
router.include_router(
    _crud_router("/qualifications", "hr.qualifications", M.Qualification, S.QualificationIn, S.QualificationOut)
)
router.include_router(
    _crud_router(
        "/shift-assignments",
        "hr.shift_assignments",
        M.ShiftAssignment,
        S.ShiftAssignmentIn,
        S.ShiftAssignmentOut,
    )
)
router.include_router(
    _crud_router("/labor-bookings", "hr.labor_bookings", M.LaborBooking, S.LaborBookingIn, S.LaborBookingOut)
)


@router.post("/authorize", response_model=S.AuthorizeCheckOut, tags=["hr.authorize"])
def authorize(body: S.AuthorizeCheckIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.is_authorized(
        db,
        tenant_id=principal.tenant_id,
        user_id=body.user_id,
        work_center_id=body.work_center_id,
        skill_code=body.skill_code,
    )


@router.post("/labor-bookings/approve", response_model=S.ApproveLaborOut, tags=["hr.labor_bookings"])
def approve_labor(body: S.ApproveLaborIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.approve_labor(
            db, tenant_id=principal.tenant_id, booking_id=body.booking_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e