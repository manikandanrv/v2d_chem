"""V2D-CHM · QAR — Quality Assurance Release.

Schema: ``qa_release``

QA release sits between batch completion and shipment eligibility: a batch
is QUARANTINE on close and cannot move commercially until it is tested
against a ``product_specification`` and a ``qa_release`` decision promotes
it to APPROVED. COA documents are generated from an approved release.
``test_method`` is shared with the LAB module.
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


class TestMethod(Base, TenantMixin, TimestampMixin):
    __tablename__ = "test_method"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_qar_test_method_code"),
        {"schema": "qa_release"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    equipment: Mapped[str | None] = mapped_column(String(120))
    procedure_ref: Mapped[str | None] = mapped_column(String(200))


class ProductSpecification(Base, TenantMixin, TimestampMixin):
    __tablename__ = "product_specification"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_qar_spec_code"),
        Index("ix_qar_spec_variant", "tenant_id", "product_variant_id"),
        Index("ix_qar_spec_customer", "tenant_id", "customer_id"),
        {"schema": "qa_release"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="CASCADE"),
        nullable=False,
    )
    rev_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False, server_default="1")
    # Phase C2 — customer-specific specifications. NULL = generic spec.
    customer_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="SET NULL"),
    )
    status: Mapped[str] = mapped_column(
        SAEnum("DRAFT", "ACTIVE", "ARCHIVED", name="qar_spec_status"),
        default="ACTIVE", nullable=False, server_default="ACTIVE",
    )
    description: Mapped[str | None] = mapped_column(Text)


class SpecificationParameter(Base, TenantMixin, TimestampMixin):
    __tablename__ = "specification_parameter"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "specification_id", "code",
            name="uq_qar_spec_param_code",
        ),
        Index("ix_qar_spec_param_spec", "tenant_id", "specification_id"),
        {"schema": "qa_release"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    specification_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("qa_release.product_specification.id", ondelete="CASCADE"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    method_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("qa_release.test_method.id", ondelete="SET NULL"),
    )
    target: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    lower_limit: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    upper_limit: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    unit: Mapped[str | None] = mapped_column(String(24))
    severity: Mapped[str] = mapped_column(
        SAEnum("CRITICAL", "MAJOR", "MINOR", name="qar_param_severity"),
        default="MAJOR", nullable=False, server_default="MAJOR",
    )


class QaSample(Base, TenantMixin, TimestampMixin):
    __tablename__ = "qa_sample"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_qar_sample_number"),
        Index("ix_qar_sample_batch", "tenant_id", "batch_order_id"),
        Index("ix_qar_sample_lot", "tenant_id", "lot_id"),
        {"schema": "qa_release"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(
        SAEnum(
            "RAW", "IN_PROCESS", "FINISHED", "RETAINED", "STABILITY",
            name="qar_sample_kind",
        ),
        nullable=False,
    )
    batch_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("batch.batch_order.id", ondelete="SET NULL"),
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    drawn_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    drawn_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    status: Mapped[str] = mapped_column(
        SAEnum("DRAWN", "IN_TEST", "COMPLETE", name="qar_sample_status"),
        default="DRAWN", nullable=False, server_default="DRAWN",
    )


class TestResult(Base, TenantMixin, TimestampMixin):
    __tablename__ = "test_result"
    __table_args__ = (
        Index("ix_qar_result_sample", "tenant_id", "qa_sample_id"),
        {"schema": "qa_release"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    qa_sample_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("qa_release.qa_sample.id", ondelete="CASCADE"),
        nullable=False,
    )
    spec_parameter_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("qa_release.specification_parameter.id", ondelete="SET NULL"),
    )
    parameter_code: Mapped[str] = mapped_column(String(40), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    value_text: Mapped[str | None] = mapped_column(String(200))
    unit: Mapped[str | None] = mapped_column(String(24))
    verdict: Mapped[str] = mapped_column(
        SAEnum("OK", "NOT_OK", "NA", name="qar_result_verdict"),
        default="NA", nullable=False, server_default="NA",
    )
    tested_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class QaRelease(Base, TenantMixin, TimestampMixin):
    __tablename__ = "qa_release"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_qar_release_number"),
        Index("ix_qar_release_batch", "tenant_id", "batch_order_id"),
        Index("ix_qar_release_lot", "tenant_id", "lot_id"),
        Index("ix_qar_release_status", "tenant_id", "status"),
        {"schema": "qa_release"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("batch.batch_order.id", ondelete="SET NULL"),
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    specification_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("qa_release.product_specification.id", ondelete="SET NULL"),
    )
    status: Mapped[str] = mapped_column(
        SAEnum(
            "QUARANTINE", "UNDER_TEST", "APPROVED", "BLOCKED", "EXPIRED", "RETEST_DUE",
            name="qar_release_status",
        ),
        default="QUARANTINE", nullable=False, server_default="QUARANTINE",
    )
    decided_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)


class CoaDocument(Base, TenantMixin, TimestampMixin):
    __tablename__ = "coa_document"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_qar_coa_number"),
        Index("ix_qar_coa_lot", "tenant_id", "lot_id"),
        {"schema": "qa_release"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    qa_release_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("qa_release.qa_release.id", ondelete="CASCADE"),
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    batch_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("batch.batch_order.id", ondelete="SET NULL"),
    )
    issued_to: Mapped[str | None] = mapped_column(String(200))
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum("ISSUED", "REVOKED", name="qar_coa_status"),
        default="ISSUED", nullable=False, server_default="ISSUED",
    )


class CoaLine(Base, TenantMixin, TimestampMixin):
    __tablename__ = "coa_line"
    __table_args__ = (
        Index("ix_qar_coa_line_doc", "tenant_id", "coa_document_id"),
        {"schema": "qa_release"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    coa_document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("qa_release.coa_document.id", ondelete="CASCADE"),
        nullable=False,
    )
    parameter_code: Mapped[str] = mapped_column(String(40), nullable=False)
    spec_range: Mapped[str | None] = mapped_column(String(120))
    measured: Mapped[str | None] = mapped_column(String(120))
    unit: Mapped[str | None] = mapped_column(String(24))
    verdict: Mapped[str | None] = mapped_column(String(16))


class RetestSchedule(Base, TenantMixin, TimestampMixin):
    __tablename__ = "retest_schedule"
    __table_args__ = (
        Index("ix_qar_retest_lot", "tenant_id", "lot_id"),
        Index("ix_qar_retest_due", "tenant_id", "due_date"),
        {"schema": "qa_release"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    lot_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="CASCADE"),
        nullable=False,
    )
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        SAEnum("SCHEDULED", "DONE", "OVERDUE", name="qar_retest_status"),
        default="SCHEDULED", nullable=False, server_default="SCHEDULED",
    )
    notes: Mapped[str | None] = mapped_column(String(400))
