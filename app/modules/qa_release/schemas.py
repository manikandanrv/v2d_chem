"""Pydantic DTOs for the QAR (QA release) module."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


# --------------------------------------------------------------------------
# Test methods + specifications
# --------------------------------------------------------------------------
class TestMethodIn(_Base):
    code: str
    name: str
    equipment: str | None = None
    procedure_ref: str | None = None


class TestMethodOut(_Base):
    id: UUID
    code: str
    name: str
    equipment: str | None
    procedure_ref: str | None


class ProductSpecificationIn(_Base):
    code: str
    name: str
    product_variant_id: UUID
    rev_no: int = 1
    customer_id: UUID | None = None
    status: str = "ACTIVE"
    description: str | None = None


class ProductSpecificationOut(_Base):
    id: UUID
    code: str
    name: str
    product_variant_id: UUID
    rev_no: int
    customer_id: UUID | None
    status: str
    description: str | None


class SpecParameterIn(_Base):
    specification_id: UUID
    code: str
    method_id: UUID | None = None
    target: Decimal | None = None
    lower_limit: Decimal | None = None
    upper_limit: Decimal | None = None
    unit: str | None = None
    severity: str = "MAJOR"


class SpecParameterOut(_Base):
    id: UUID
    specification_id: UUID
    code: str
    method_id: UUID | None
    target: Decimal | None
    lower_limit: Decimal | None
    upper_limit: Decimal | None
    unit: str | None
    severity: str


# --------------------------------------------------------------------------
# Samples + results
# --------------------------------------------------------------------------
class QaSampleIn(_Base):
    number: str
    kind: str
    batch_order_id: UUID | None = None
    lot_id: UUID | None = None


class QaSampleOut(_Base):
    id: UUID
    number: str
    kind: str
    batch_order_id: UUID | None
    lot_id: UUID | None
    drawn_at: datetime
    drawn_by_user_id: UUID | None
    status: str


class TestResultIn(_Base):
    qa_sample_id: UUID
    spec_parameter_id: UUID | None = None
    parameter_code: str
    value: Decimal | None = None
    value_text: str | None = None
    unit: str | None = None
    verdict: str = "NA"


class TestResultOut(_Base):
    id: UUID
    qa_sample_id: UUID
    spec_parameter_id: UUID | None
    parameter_code: str
    value: Decimal | None
    value_text: str | None
    unit: str | None
    verdict: str
    tested_by_user_id: UUID | None
    tested_at: datetime | None


# --------------------------------------------------------------------------
# Release decision + COA
# --------------------------------------------------------------------------
class QaReleaseOut(_Base):
    id: UUID
    number: str
    batch_order_id: UUID | None
    lot_id: UUID | None
    specification_id: UUID | None
    status: str
    decided_by_user_id: UUID | None
    decided_at: datetime | None
    notes: str | None


class OpenReleaseIn(_Base):
    batch_order_id: UUID | None = None
    lot_id: UUID | None = None
    specification_id: UUID | None = None


class DecideReleaseIn(_Base):
    decision: str  # APPROVED | BLOCKED
    notes: str | None = None


class CoaLineOut(_Base):
    id: UUID
    parameter_code: str
    spec_range: str | None
    measured: str | None
    unit: str | None
    verdict: str | None


class CoaDocumentOut(_Base):
    id: UUID
    number: str
    qa_release_id: UUID | None
    lot_id: UUID | None
    batch_order_id: UUID | None
    issued_to: str | None
    issued_at: datetime
    status: str


class CoaDetailOut(_Base):
    document: CoaDocumentOut
    lines: list[CoaLineOut]


class GenerateCoaIn(_Base):
    issued_to: str | None = None


class RetestScheduleIn(_Base):
    lot_id: UUID
    due_date: date
    status: str = "SCHEDULED"
    notes: str | None = None


class RetestScheduleOut(_Base):
    id: UUID
    lot_id: UUID
    due_date: date
    status: str
    notes: str | None


class ShippableOut(_Base):
    lot_id: UUID
    shippable: bool
    release_status: str | None
    reason: str | None
