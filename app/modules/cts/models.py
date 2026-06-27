"""V2D-CHM · CTS — Customer Technical Service & Complaint Handling.

Schema: ``cts``

Service cases, sample requests (which can spawn a LAB trial), customer
complaints with root-cause linkage to lot genealogy / spec / shipment,
corrective actions, and technical-visit notes.
"""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


class ServiceCase(Base, TenantMixin, TimestampMixin):
    __tablename__ = "service_case"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_cts_case_number"),
        Index("ix_cts_case_customer", "tenant_id", "customer_id"),
        Index("ix_cts_case_status", "tenant_id", "status"),
        {"schema": "cts"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False,
    )
    case_type: Mapped[str] = mapped_column(
        SAEnum("INQUIRY", "TRIAL", "COMPLAINT", "VISIT", name="cts_case_type"),
        default="INQUIRY", nullable=False, server_default="INQUIRY",
    )
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(
        SAEnum("OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED", name="cts_case_status"),
        default="OPEN", nullable=False, server_default="OPEN",
    )
    owner_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )


class SampleRequest(Base, TenantMixin, TimestampMixin):
    __tablename__ = "sample_request"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_cts_sample_req_number"),
        Index("ix_cts_sample_req_case", "tenant_id", "case_id"),
        {"schema": "cts"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    case_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("cts.service_case.id", ondelete="SET NULL"),
    )
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False,
    )
    application: Mapped[str] = mapped_column(String(300), nullable=False)
    product_candidate: Mapped[str | None] = mapped_column(String(200))
    candidate_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL"),
    )
    expected_test: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(
        SAEnum("NEW", "SENT", "EVALUATING", "CLOSED", name="cts_sample_req_status"),
        default="NEW", nullable=False, server_default="NEW",
    )
    # Set when this request spawns a LAB trial (cross-module soft link).
    trial_request_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab.trial_request.id", ondelete="SET NULL"),
    )


class Complaint(Base, TenantMixin, TimestampMixin):
    __tablename__ = "complaint"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_cts_complaint_number"),
        Index("ix_cts_complaint_customer", "tenant_id", "customer_id"),
        Index("ix_cts_complaint_lot", "tenant_id", "lot_id"),
        Index("ix_cts_complaint_status", "tenant_id", "status"),
        {"schema": "cts"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    case_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("cts.service_case.id", ondelete="SET NULL"),
    )
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False,
    )
    # Root-cause linkage to lot genealogy / spec / shipment.
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    shipment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.shipment.id", ondelete="SET NULL"),
    )
    specification_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("qa_release.product_specification.id", ondelete="SET NULL"),
    )
    issue_type: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str] = mapped_column(
        SAEnum("CRITICAL", "MAJOR", "MINOR", name="cts_complaint_severity"),
        default="MAJOR", nullable=False, server_default="MAJOR",
    )
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(
        SAEnum("OPEN", "INVESTIGATING", "RESOLVED", "REJECTED", name="cts_complaint_status"),
        default="OPEN", nullable=False, server_default="OPEN",
    )
    root_cause: Mapped[str | None] = mapped_column(Text)


class CorrectiveAction(Base, TenantMixin, TimestampMixin):
    __tablename__ = "corrective_action"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_cts_capa_number"),
        Index("ix_cts_capa_complaint", "tenant_id", "complaint_id"),
        {"schema": "cts"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    complaint_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("cts.complaint.id", ondelete="CASCADE"), nullable=False,
    )
    action: Mapped[str] = mapped_column(String(1000), nullable=False)
    owner_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        SAEnum("OPEN", "IMPLEMENTED", "VERIFIED", "CLOSED", name="cts_capa_status"),
        default="OPEN", nullable=False, server_default="OPEN",
    )
    closure_type: Mapped[str] = mapped_column(
        SAEnum("NONE", "REPLACEMENT", "CREDIT", "GUIDANCE", name="cts_capa_closure"),
        default="NONE", nullable=False, server_default="NONE",
    )


class TechVisitNote(Base, TenantMixin, TimestampMixin):
    __tablename__ = "tech_visit_note"
    __table_args__ = (
        Index("ix_cts_visit_customer", "tenant_id", "customer_id"),
        {"schema": "cts"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="RESTRICT"), nullable=False,
    )
    case_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("cts.service_case.id", ondelete="SET NULL"),
    )
    visit_date: Mapped[date | None] = mapped_column(Date)
    observations: Mapped[str] = mapped_column(Text, nullable=False)
    author_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
