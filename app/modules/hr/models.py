"""Phase 2g HR/Time.

Schema: hr

5 tables: ``employee`` (workforce identity, optional FK to a
``core.user`` for system access), ``skill`` (catalog of tenant skills),
``qualification`` (employee × skill with level + valid-through),
``shift_assignment`` (roster: who works which calendar.shift on which
date at which work_center / asset), ``labor_booking`` (actual time
worked, optionally linked to a production_operation or maintenance
work_order — the authoritative timesheet).

The cross-module hook is operator-machine authorization: a
``production.complete_operation`` call optionally consults
``hr.is_authorized(operator_user_id, work_center_id)`` and rejects
declarations from unauthorized operators. Gate is opt-in via tenant
config so backwards-compat is preserved.
"""

from datetime import date as DateType, datetime as DateTimeType
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


EMPLOYMENT_STATES = ("ACTIVE", "ON_LEAVE", "TERMINATED")
QUAL_LEVELS = ("TRAINEE", "QUALIFIED", "EXPERT", "TRAINER")
LABOR_STATES = ("PROPOSED", "CONFIRMED", "APPROVED", "REJECTED")


class Employee(Base, TenantMixin, TimestampMixin):
    """Workforce identity. Optional FK to ``core.user`` when the
    employee logs into the system; the employee row is the source of
    truth for HR data even when the user FK is null (contractors,
    temporary staff)."""

    __tablename__ = "employee"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_hr_employee_code"),
        Index("ix_hr_employee_user", "tenant_id", "user_id"),
        Index("ix_hr_employee_status", "tenant_id", "status"),
        {"schema": "hr"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    role_title: Mapped[str | None] = mapped_column(String(120))
    hired_date: Mapped[DateType | None] = mapped_column(Date)
    terminated_date: Mapped[DateType | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        SAEnum(*EMPLOYMENT_STATES, name="employment_status"), default="ACTIVE", nullable=False
    )
    contact: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class Skill(Base, TenantMixin, TimestampMixin):
    """Tenant catalog of skills (e.g. LOOM_OP, DYE_OP, CUTTER, SEW_M2)."""

    __tablename__ = "skill"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_hr_skill_code"),
        {"schema": "hr"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    process_family: Mapped[str | None] = mapped_column(String(32))
    description: Mapped[str | None] = mapped_column(String(1000))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Qualification(Base, TenantMixin, TimestampMixin):
    """Employee × skill with proficiency level and an expiry date.

    The authorization gate (``is_authorized``) walks rows where
    ``valid_through`` is NULL or in the future."""

    __tablename__ = "qualification"
    __table_args__ = (
        UniqueConstraint("tenant_id", "employee_id", "skill_id", name="uq_hr_qualification_unique"),
        Index("ix_hr_qualification_skill", "tenant_id", "skill_id"),
        Index("ix_hr_qualification_employee", "tenant_id", "employee_id"),
        {"schema": "hr"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("hr.employee.id", ondelete="CASCADE"), nullable=False
    )
    skill_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("hr.skill.id", ondelete="CASCADE"), nullable=False
    )
    level: Mapped[str] = mapped_column(SAEnum(*QUAL_LEVELS, name="qual_level"), nullable=False)
    awarded_date: Mapped[DateType | None] = mapped_column(Date)
    valid_through: Mapped[DateType | None] = mapped_column(Date)
    issued_by: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(String(400))


class ShiftAssignment(Base, TenantMixin, TimestampMixin):
    """Roster row: employee × date × shift × (optional) work_center
    or asset binding. ``shift_id`` references ``core.shift`` (the
    shift template carries start/end times)."""

    __tablename__ = "shift_assignment"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "employee_id", "shift_date", "shift_id", name="uq_hr_shift_assignment"
        ),
        Index("ix_hr_shift_assignment_date", "tenant_id", "shift_date"),
        Index("ix_hr_shift_assignment_employee", "tenant_id", "employee_id"),
        Index("ix_hr_shift_assignment_wc", "tenant_id", "work_center_id"),
        {"schema": "hr"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("hr.employee.id", ondelete="CASCADE"), nullable=False
    )
    shift_date: Mapped[DateType] = mapped_column(Date, nullable=False)
    shift_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.shift.id", ondelete="RESTRICT"), nullable=False
    )
    work_center_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL")
    )
    psm_machine_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("planning.psm_machine.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


class LaborBooking(Base, TenantMixin, TimestampMixin):
    """Authoritative timesheet row. Bound to a production_operation or
    maintenance.work_order so labor cost rolls back to the cost object.
    ``status`` walks PROPOSED → CONFIRMED → APPROVED (payroll-ready).
    Approved bookings can never be edited; corrections post a reversing
    booking."""

    __tablename__ = "labor_booking"
    __table_args__ = (
        Index("ix_hr_labor_booking_employee", "tenant_id", "employee_id"),
        Index("ix_hr_labor_booking_op", "tenant_id", "production_operation_id"),
        Index("ix_hr_labor_booking_wo", "tenant_id", "work_order_id"),
        Index("ix_hr_labor_booking_status", "tenant_id", "status"),
        {"schema": "hr"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    employee_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("hr.employee.id", ondelete="RESTRICT"), nullable=False
    )
    started_at: Mapped[DateTimeType] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    minutes: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"), nullable=False)
    work_center_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL")
    )
    psm_machine_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("planning.psm_machine.id", ondelete="SET NULL")
    )
    production_operation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_operation.id", ondelete="SET NULL"),
    )
    work_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("maintenance.work_order.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*LABOR_STATES, name="labor_status"), default="PROPOSED", nullable=False
    )
    notes: Mapped[str | None] = mapped_column(String(400))
