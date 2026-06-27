"""V2D-CHM · CAI — Embedded AI layer (Phase C3).

Schema: ``chem_ai``

Four AI capabilities surfaced through one human-in-the-loop recommendation
inbox: AI-SDS (SDS extraction & compliance intelligence), AI-YIELD (predictive
batch yield), AI-SCHED (flush-minimisation scheduling), and AI-REC (the
recommendation inbox). Reuses app/genai, app/modules/ai and app/worker; every
path is Gemini-or-stub so it degrades gracefully offline. See
docs/goulston/goulston-ai-modules.md.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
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


class AiRecommendation(Base, TenantMixin, TimestampMixin):
    """The single auditable human-in-the-loop surface for all AI output."""

    __tablename__ = "ai_recommendation"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_chem_ai_rec_number"),
        Index("ix_chem_ai_rec_status", "tenant_id", "status"),
        Index("ix_chem_ai_rec_kind", "tenant_id", "source_kind"),
        {"schema": "chem_ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    source_kind: Mapped[str] = mapped_column(
        SAEnum("YIELD", "SDS", "SCHEDULE", name="chem_ai_rec_kind"), nullable=False,
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False, server_default="{}")
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    model_version: Mapped[str | None] = mapped_column(String(64))
    ref_type: Mapped[str | None] = mapped_column(String(64))
    ref_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(
        SAEnum("PENDING", "ACKNOWLEDGED", "ACTED", "DISMISSED", name="chem_ai_rec_status"),
        default="PENDING", nullable=False, server_default="PENDING",
    )
    decided_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(1000))


class SdsDocument(Base, TenantMixin, TimestampMixin):
    __tablename__ = "sds_document"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_chem_ai_sds_number"),
        Index("ix_chem_ai_sds_variant", "tenant_id", "product_variant_id"),
        {"schema": "chem_ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="SET NULL"),
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL"),
    )
    file_url: Mapped[str | None] = mapped_column(String(500))
    object_key: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(
        SAEnum("UPLOADED", "EXTRACTED", "REVIEWED", "REJECTED", name="chem_ai_sds_status"),
        default="UPLOADED", nullable=False, server_default="UPLOADED",
    )
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))


class SdsExtraction(Base, TenantMixin, TimestampMixin):
    __tablename__ = "sds_extraction"
    __table_args__ = (
        Index("ix_chem_ai_sds_ext_doc", "tenant_id", "sds_document_id"),
        {"schema": "chem_ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    sds_document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("chem_ai.sds_document.id", ondelete="CASCADE"), nullable=False,
    )
    product_name: Mapped[str | None] = mapped_column(String(300))
    supplier_name: Mapped[str | None] = mapped_column(String(200))
    ghs_codes: Mapped[list] = mapped_column(JSON, default=list, nullable=False, server_default="[]")
    ppe: Mapped[list] = mapped_column(JSON, default=list, nullable=False, server_default="[]")
    hazard_statements: Mapped[list] = mapped_column(JSON, default=list, nullable=False, server_default="[]")
    storage_warnings: Mapped[str | None] = mapped_column(Text)
    raw: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False, server_default="{}")


class SdsComponent(Base, TenantMixin, TimestampMixin):
    __tablename__ = "sds_component"
    __table_args__ = (
        Index("ix_chem_ai_sds_comp_ext", "tenant_id", "extraction_id"),
        {"schema": "chem_ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    extraction_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("chem_ai.sds_extraction.id", ondelete="CASCADE"), nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    cas_number: Mapped[str | None] = mapped_column(String(20))
    concentration_min: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))
    concentration_max: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))


class YieldPrediction(Base, TenantMixin, TimestampMixin):
    __tablename__ = "yield_prediction"
    __table_args__ = (
        Index("ix_chem_ai_yield_batch", "tenant_id", "batch_order_id"),
        {"schema": "chem_ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    batch_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("batch.batch_order.id", ondelete="SET NULL"),
    )
    formula_revision_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("formulation.formula_revision.id", ondelete="SET NULL"),
    )
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    features: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False, server_default="{}")
    predicted: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False, server_default="{}")


class CompatibilityMatrix(Base, TenantMixin, TimestampMixin):
    __tablename__ = "compatibility_matrix"
    __table_args__ = (
        UniqueConstraint("tenant_id", "from_family", "to_family", name="uq_chem_ai_compat_pair"),
        {"schema": "chem_ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    from_family: Mapped[str] = mapped_column(String(80), nullable=False)
    to_family: Mapped[str] = mapped_column(String(80), nullable=False)
    cleanout_cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=0, nullable=False, server_default="0")
    requires_flush: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, server_default="true")
    contamination_risk: Mapped[str | None] = mapped_column(String(16))
