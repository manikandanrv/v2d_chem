from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class EmployeeIn(_Base):
    code: str
    user_id: UUID | None = None
    full_name: str
    plant_id: UUID | None = None
    role_title: str | None = None
    hired_date: date | None = None
    terminated_date: date | None = None
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|ON_LEAVE|TERMINATED)$")
    contact: dict = {}


class EmployeeOut(EmployeeIn):
    id: UUID


class SkillIn(_Base):
    code: str
    name: str
    process_family: str | None = None
    description: str | None = None
    is_active: bool = True


class SkillOut(SkillIn):
    id: UUID


class QualificationIn(_Base):
    employee_id: UUID
    skill_id: UUID
    level: str = Field(pattern=r"^(TRAINEE|QUALIFIED|EXPERT|TRAINER)$")
    awarded_date: date | None = None
    valid_through: date | None = None
    issued_by: str | None = None
    notes: str | None = None


class QualificationOut(QualificationIn):
    id: UUID


class ShiftAssignmentIn(_Base):
    employee_id: UUID
    shift_date: date
    shift_id: UUID
    work_center_id: UUID | None = None
    psm_machine_id: UUID | None = None
    is_active: bool = True
    notes: str | None = None


class ShiftAssignmentOut(ShiftAssignmentIn):
    id: UUID


class LaborBookingIn(_Base):
    employee_id: UUID
    started_at: datetime
    ended_at: datetime | None = None
    minutes: Decimal = Decimal("0")
    work_center_id: UUID | None = None
    psm_machine_id: UUID | None = None
    production_operation_id: UUID | None = None
    work_order_id: UUID | None = None
    status: str = Field(default="PROPOSED", pattern=r"^(PROPOSED|CONFIRMED|APPROVED|REJECTED)$")
    notes: str | None = None


class LaborBookingOut(LaborBookingIn):
    id: UUID


class AuthorizeCheckIn(_Base):
    user_id: UUID
    work_center_id: UUID | None = None
    skill_code: str | None = None


class AuthorizeCheckOut(BaseModel):
    user_id: UUID
    employee_id: UUID | None
    is_authorized: bool
    reason: str
    matched_skills: list[str]


class ApproveLaborIn(_Base):
    booking_id: UUID


class ApproveLaborOut(BaseModel):
    booking_id: UUID
    status: str
