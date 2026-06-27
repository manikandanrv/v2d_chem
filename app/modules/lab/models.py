"""V2D-CHM · LAB — Laboratory & Application Development (experimentation).

Schema: ``lab``

The R&D-to-commercialisation layer: development projects, trial intake (from
CTS), experiment runs that vary a base formula revision, comparable
observations, lab-sample chain-of-custody, and a scale-up handoff that
clones a winning run into a new FML formula revision. See
docs/goulston/goulston-experimentation-module.md.
"""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


class DevelopmentProject(Base, TenantMixin, TimestampMixin):
    __tablename__ = "development_project"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_lab_project_code"),
        Index("ix_lab_project_status", "tenant_id", "status"),
        {"schema": "lab"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    market_segment: Mapped[str | None] = mapped_column(String(80))
    product_family: Mapped[str | None] = mapped_column(String(80))
    customer_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="SET NULL"),
    )
    owner_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    status: Mapped[str] = mapped_column(
        SAEnum("OPEN", "ACTIVE", "ON_HOLD", "COMMERCIALIZED", "DROPPED", name="lab_project_status"),
        default="OPEN", nullable=False, server_default="OPEN",
    )
    target_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)


class TrialRequest(Base, TenantMixin, TimestampMixin):
    __tablename__ = "trial_request"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_lab_trial_number"),
        Index("ix_lab_trial_project", "tenant_id", "project_id"),
        {"schema": "lab"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    project_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab.development_project.id", ondelete="SET NULL"),
    )
    customer_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="SET NULL"),
    )
    application: Mapped[str] = mapped_column(String(300), nullable=False)
    product_candidate: Mapped[str | None] = mapped_column(String(200))
    candidate_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL"),
    )
    requested_tests: Mapped[list] = mapped_column(JSON, default=list, nullable=False, server_default="[]")
    source: Mapped[str] = mapped_column(
        SAEnum("SALES", "TECH_SERVICE", "INTERNAL", name="lab_trial_source"),
        default="INTERNAL", nullable=False, server_default="INTERNAL",
    )
    priority: Mapped[str] = mapped_column(
        SAEnum("LOW", "NORMAL", "HIGH", "URGENT", name="lab_trial_priority"),
        default="NORMAL", nullable=False, server_default="NORMAL",
    )
    status: Mapped[str] = mapped_column(
        SAEnum("NEW", "ACCEPTED", "IN_PROGRESS", "COMPLETED", "REJECTED", name="lab_trial_status"),
        default="NEW", nullable=False, server_default="NEW",
    )


class ExperimentRun(Base, TenantMixin, TimestampMixin):
    __tablename__ = "experiment_run"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_lab_run_number"),
        Index("ix_lab_run_project", "tenant_id", "project_id"),
        Index("ix_lab_run_trial", "tenant_id", "trial_request_id"),
        {"schema": "lab"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    project_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab.development_project.id", ondelete="SET NULL"),
    )
    trial_request_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab.trial_request.id", ondelete="SET NULL"),
    )
    hypothesis: Mapped[str | None] = mapped_column(String(1000))
    base_formula_revision_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("formulation.formula_revision.id", ondelete="SET NULL"),
    )
    variables: Mapped[list] = mapped_column(JSON, default=list, nullable=False, server_default="[]")
    procedure: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        SAEnum("PLANNED", "RUNNING", "DONE", "ABANDONED", name="lab_run_status"),
        default="PLANNED", nullable=False, server_default="PLANNED",
    )
    run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    operator_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    outcome: Mapped[str | None] = mapped_column(String(1000))


class ExperimentObservation(Base, TenantMixin, TimestampMixin):
    __tablename__ = "experiment_observation"
    __table_args__ = (
        Index("ix_lab_obs_run", "tenant_id", "experiment_run_id"),
        {"schema": "lab"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    experiment_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab.experiment_run.id", ondelete="CASCADE"), nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, default=1, nullable=False, server_default="1")
    parameter_code: Mapped[str] = mapped_column(String(40), nullable=False)
    target: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    measured_number: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    measured_text: Mapped[str | None] = mapped_column(String(200))
    unit: Mapped[str | None] = mapped_column(String(24))
    verdict: Mapped[str] = mapped_column(
        SAEnum("OK", "NOT_OK", "NA", name="lab_obs_verdict"),
        default="NA", nullable=False, server_default="NA",
    )


class LabSample(Base, TenantMixin, TimestampMixin):
    __tablename__ = "lab_sample"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_lab_sample_code"),
        Index("ix_lab_sample_run", "tenant_id", "experiment_run_id"),
        {"schema": "lab"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(96), nullable=False)
    barcode: Mapped[str | None] = mapped_column(String(64))
    experiment_run_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab.experiment_run.id", ondelete="SET NULL"),
    )
    trial_request_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab.trial_request.id", ondelete="SET NULL"),
    )
    sample_type: Mapped[str] = mapped_column(
        SAEnum("RAW", "INTERMEDIATE", "TRIAL", "RETAINED", "CUSTOMER", name="lab_sample_type"),
        default="TRIAL", nullable=False, server_default="TRIAL",
    )
    qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"),
    )
    location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL"),
    )
    custody_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    status: Mapped[str] = mapped_column(
        SAEnum("REGISTERED", "IN_TEST", "CONSUMED", "ARCHIVED", "DISPOSED", name="lab_sample_status"),
        default="REGISTERED", nullable=False, server_default="REGISTERED",
    )
    drawn_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )


class LabSampleCustody(Base, TenantMixin, TimestampMixin):
    __tablename__ = "lab_sample_custody"
    __table_args__ = (
        Index("ix_lab_custody_sample", "tenant_id", "sample_id"),
        {"schema": "lab"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    sample_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab.lab_sample.id", ondelete="CASCADE"), nullable=False,
    )
    from_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    to_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    action: Mapped[str] = mapped_column(
        SAEnum("DRAWN", "HANDOFF", "RETURN", "DISPOSE", name="lab_custody_action"),
        nullable=False,
    )
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    note: Mapped[str | None] = mapped_column(String(400))


class ScaleUpHandoff(Base, TenantMixin, TimestampMixin):
    __tablename__ = "scale_up_handoff"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_lab_scaleup_number"),
        Index("ix_lab_scaleup_run", "tenant_id", "experiment_run_id"),
        {"schema": "lab"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    experiment_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab.experiment_run.id", ondelete="RESTRICT"), nullable=False,
    )
    level: Mapped[str] = mapped_column(
        SAEnum("LAB", "PILOT", "COMMERCIAL", name="lab_scaleup_level"),
        default="PILOT", nullable=False, server_default="PILOT",
    )
    formula_revision_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("formulation.formula_revision.id", ondelete="SET NULL"),
    )
    approved_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    status: Mapped[str] = mapped_column(
        SAEnum("PROPOSED", "APPROVED", "REJECTED", "TRANSFERRED", name="lab_scaleup_status"),
        default="PROPOSED", nullable=False, server_default="PROPOSED",
    )
    notes: Mapped[str | None] = mapped_column(String(1000))
