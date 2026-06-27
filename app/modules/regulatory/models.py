"""V2D-CHM · REG — Regulatory & Document Compliance.

Schema: ``regulatory``

Controlled documents (SDS / TDS / labels / declarations / application notes)
with versioning, applicability rules (country / market / customer), compliance
attributes on products/formulas, and shipment document packs assembled per
order with an issuance audit log.
"""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


class ControlledDocument(Base, TenantMixin, TimestampMixin):
    __tablename__ = "controlled_document"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_reg_doc_code"),
        Index("ix_reg_doc_type", "tenant_id", "doc_type"),
        Index("ix_reg_doc_variant", "tenant_id", "product_variant_id"),
        {"schema": "regulatory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    doc_type: Mapped[str] = mapped_column(
        SAEnum("SDS", "TDS", "LABEL", "DECLARATION", "APP_NOTE", name="reg_doc_type"),
        nullable=False,
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL"),
    )
    status: Mapped[str] = mapped_column(
        SAEnum("DRAFT", "ACTIVE", "SUPERSEDED", "RETIRED", name="reg_doc_status"),
        default="DRAFT", nullable=False, server_default="DRAFT",
    )
    notes: Mapped[str | None] = mapped_column(Text)


class DocumentRevision(Base, TenantMixin, TimestampMixin):
    __tablename__ = "document_revision"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_id", "rev_no", name="uq_reg_doc_rev_no"),
        Index("ix_reg_doc_rev_doc", "tenant_id", "document_id"),
        {"schema": "regulatory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("regulatory.controlled_document.id", ondelete="CASCADE"), nullable=False,
    )
    rev_no: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    file_url: Mapped[str | None] = mapped_column(String(500))
    object_key: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(
        SAEnum("DRAFT", "ACTIVE", "SUPERSEDED", name="reg_doc_rev_status"),
        default="DRAFT", nullable=False, server_default="DRAFT",
    )


class DocumentApplicability(Base, TenantMixin, TimestampMixin):
    __tablename__ = "document_applicability"
    __table_args__ = (
        Index("ix_reg_applic_doc", "tenant_id", "document_id"),
        {"schema": "regulatory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("regulatory.controlled_document.id", ondelete="CASCADE"), nullable=False,
    )
    country: Mapped[str | None] = mapped_column(String(2))
    market: Mapped[str | None] = mapped_column(String(80))
    customer_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="SET NULL"),
    )


class ComplianceAttribute(Base, TenantMixin, TimestampMixin):
    __tablename__ = "compliance_attribute"
    __table_args__ = (
        Index("ix_reg_compliance_variant", "tenant_id", "product_variant_id"),
        {"schema": "regulatory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="CASCADE"),
    )
    formula_revision_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("formulation.formula_revision.id", ondelete="CASCADE"),
    )
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    value: Mapped[str | None] = mapped_column(String(400))


class ShipmentDocumentPack(Base, TenantMixin, TimestampMixin):
    __tablename__ = "shipment_document_pack"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_reg_pack_number"),
        Index("ix_reg_pack_shipment", "tenant_id", "shipment_id"),
        {"schema": "regulatory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    shipment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.shipment.id", ondelete="SET NULL"),
    )
    customer_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="SET NULL"),
    )
    destination_country: Mapped[str | None] = mapped_column(String(2))
    status: Mapped[str] = mapped_column(
        SAEnum("DRAFT", "ISSUED", "REVOKED", name="reg_pack_status"),
        default="DRAFT", nullable=False, server_default="DRAFT",
    )
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ShipmentDocumentPackItem(Base, TenantMixin, TimestampMixin):
    __tablename__ = "shipment_document_pack_item"
    __table_args__ = (
        Index("ix_reg_pack_item_pack", "tenant_id", "pack_id"),
        {"schema": "regulatory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    pack_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("regulatory.shipment_document_pack.id", ondelete="CASCADE"), nullable=False,
    )
    document_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("regulatory.controlled_document.id", ondelete="SET NULL"),
    )
    document_revision_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("regulatory.document_revision.id", ondelete="SET NULL"),
    )
    label: Mapped[str] = mapped_column(String(200), nullable=False)


class DocumentIssuanceLog(Base, TenantMixin, TimestampMixin):
    __tablename__ = "document_issuance_log"
    __table_args__ = (
        Index("ix_reg_issuance_doc", "tenant_id", "document_id"),
        {"schema": "regulatory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    document_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("regulatory.controlled_document.id", ondelete="SET NULL"),
    )
    pack_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("regulatory.shipment_document_pack.id", ondelete="SET NULL"),
    )
    issued_to: Mapped[str | None] = mapped_column(String(200))
    channel: Mapped[str | None] = mapped_column(String(40))
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
