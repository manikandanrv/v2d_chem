"""Phase 2g HR services.

Two non-trivial functions:

- ``is_authorized(user_id, work_center_id, skill_code?)`` resolves the
  user → employee, walks active qualifications, and decides:
    1. If a `skill_code` is supplied, return True iff the employee
       has a matching qualification with `level != 'TRAINEE'` and
       `valid_through` NULL or future.
    2. Else, if a `work_center_id` is supplied, look up
       ``hr.skill.process_family`` rows that match the work_center's
       process_family; return True iff the employee has any matching
       qualification.
    3. Else, return True (no constraint).
- ``approve_labor`` flips PROPOSED/CONFIRMED → APPROVED. APPROVED rows
  are immutable; corrections require a reversing booking.

The ``is_authorized`` helper is callable from
``production.complete_operation`` — opt-in via a tenant-level config.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base import models as BM
from app.modules.base.service import NotFoundError
from app.modules.hr import models as M


def _employee_for_user(session: Session, *, tenant_id: UUID, user_id: UUID) -> M.Employee | None:
    if user_id is None:
        return None
    return session.execute(
        select(M.Employee).where(
            M.Employee.tenant_id == tenant_id,
            M.Employee.user_id == user_id,
            M.Employee.status == "ACTIVE",
        )
    ).scalar_one_or_none()


def is_authorized(
    session: Session,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    work_center_id: UUID | None = None,
    skill_code: str | None = None,
) -> dict:
    """Return ``{is_authorized, employee_id, reason, matched_skills}``.
    Callers gate mutating actions on ``is_authorized=False``."""
    if user_id is None:
        return {
            "user_id": None,
            "employee_id": None,
            "is_authorized": False,
            "reason": "no user_id supplied",
            "matched_skills": [],
        }

    employee = _employee_for_user(session, tenant_id=tenant_id, user_id=user_id)
    if employee is None:
        return {
            "user_id": user_id,
            "employee_id": None,
            "is_authorized": False,
            "reason": "no ACTIVE employee bound to this user",
            "matched_skills": [],
        }

    today = date.today()
    quals = session.execute(
        select(M.Qualification, M.Skill).join(
            M.Skill, M.Skill.id == M.Qualification.skill_id
        ).where(
            M.Qualification.tenant_id == tenant_id,
            M.Qualification.employee_id == employee.id,
        )
    ).all()
    valid_quals = [
        (q, s)
        for q, s in quals
        if (q.valid_through is None or q.valid_through >= today)
        and (q.level != "TRAINEE")
        and s.is_active
    ]

    if skill_code:
        matches = [s.code for q, s in valid_quals if s.code == skill_code]
        return {
            "user_id": user_id,
            "employee_id": employee.id,
            "is_authorized": bool(matches),
            "reason": (
                f"qualified for skill {skill_code}" if matches
                else f"no valid qualification for skill {skill_code}"
            ),
            "matched_skills": matches,
        }

    if work_center_id is not None:
        wc = session.get(BM.WorkCenter, work_center_id)
        if wc is None or wc.tenant_id != tenant_id:
            return {
                "user_id": user_id,
                "employee_id": employee.id,
                "is_authorized": False,
                "reason": "work_center not found",
                "matched_skills": [],
            }
        matches = [
            s.code
            for q, s in valid_quals
            if s.process_family == wc.process_family
        ]
        return {
            "user_id": user_id,
            "employee_id": employee.id,
            "is_authorized": bool(matches),
            "reason": (
                f"qualified for process_family {wc.process_family}"
                if matches
                else f"no valid qualification for process_family {wc.process_family}"
            ),
            "matched_skills": matches,
        }

    # No constraint supplied — any active employee is authorized.
    return {
        "user_id": user_id,
        "employee_id": employee.id,
        "is_authorized": True,
        "reason": "no skill or work_center constraint supplied",
        "matched_skills": [s.code for q, s in valid_quals],
    }


def approve_labor(session: Session, *, tenant_id: UUID, booking_id: UUID) -> dict:
    booking = session.get(M.LaborBooking, booking_id)
    if booking is None or booking.tenant_id != tenant_id:
        raise NotFoundError("LaborBooking not found")
    if booking.status == "APPROVED":
        raise ValueError("booking already approved")
    if booking.status == "REJECTED":
        raise ValueError("booking is REJECTED; post a new one")
    booking.status = "APPROVED"
    session.commit()
    return {"booking_id": booking.id, "status": booking.status}
