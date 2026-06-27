"""Pydantic DTOs for the REG (regulatory & compliance) module."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class DocumentIn(_Base):
    code: str
    title: str
    doc_type: str
    product_variant_id: UUID | None = None
    status: str = "DRAFT"
    notes: str | None = None


class DocumentOut(_Base):
    id: UUID
    code: str
    title: str
    doc_type: str
    product_variant_id: UUID | None
    status: str
    notes: str | None


class DocumentRevisionIn(_Base):
    document_id: UUID | None = None  # taken from the path on create
    effective_from: date | None = None
    effective_to: date | None = None
    file_url: str | None = None
    object_key: str | None = None
    status: str = "DRAFT"


class DocumentRevisionOut(_Base):
    id: UUID
    document_id: UUID
    rev_no: int
    effective_from: date | None
    effective_to: date | None
    file_url: str | None
    object_key: str | None
    status: str


class ApplicabilityIn(_Base):
    document_id: UUID
    country: str | None = None
    market: str | None = None
    customer_id: UUID | None = None


class ApplicabilityOut(_Base):
    id: UUID
    document_id: UUID
    country: str | None
    market: str | None
    customer_id: UUID | None


class ComplianceAttributeIn(_Base):
    product_variant_id: UUID | None = None
    formula_revision_id: UUID | None = None
    key: str
    value: str | None = None


class ComplianceAttributeOut(_Base):
    id: UUID
    product_variant_id: UUID | None
    formula_revision_id: UUID | None
    key: str
    value: str | None


class PackIn(_Base):
    number: str
    shipment_id: UUID | None = None
    customer_id: UUID | None = None
    destination_country: str | None = None
    status: str = "DRAFT"


class PackOut(_Base):
    id: UUID
    number: str
    shipment_id: UUID | None
    customer_id: UUID | None
    destination_country: str | None
    status: str
    issued_at: datetime | None


class PackItemIn(_Base):
    pack_id: UUID
    document_id: UUID | None = None
    document_revision_id: UUID | None = None
    label: str


class PackItemOut(_Base):
    id: UUID
    pack_id: UUID
    document_id: UUID | None
    document_revision_id: UUID | None
    label: str


class AssemblePackIn(_Base):
    number: str
    shipment_id: UUID | None = None
    customer_id: UUID | None = None
    destination_country: str | None = None
    product_variant_ids: list[UUID] = []


class PackDetailOut(_Base):
    pack: PackOut
    items: list[PackItemOut]
