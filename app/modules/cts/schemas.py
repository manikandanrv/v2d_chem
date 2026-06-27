"""Pydantic DTOs for the CTS (customer technical service) module."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class ServiceCaseIn(_Base):
    number: str
    customer_id: UUID
    case_type: str = "INQUIRY"
    subject: str
    status: str = "OPEN"


class ServiceCaseOut(_Base):
    id: UUID
    number: str
    customer_id: UUID
    case_type: str
    subject: str
    status: str
    owner_user_id: UUID | None


class SampleRequestIn(_Base):
    number: str
    case_id: UUID | None = None
    customer_id: UUID
    application: str
    product_candidate: str | None = None
    candidate_variant_id: UUID | None = None
    expected_test: str | None = None
    status: str = "NEW"


class SampleRequestOut(_Base):
    id: UUID
    number: str
    case_id: UUID | None
    customer_id: UUID
    application: str
    product_candidate: str | None
    candidate_variant_id: UUID | None
    expected_test: str | None
    status: str
    trial_request_id: UUID | None


class ComplaintIn(_Base):
    number: str
    case_id: UUID | None = None
    customer_id: UUID
    lot_id: UUID | None = None
    shipment_id: UUID | None = None
    specification_id: UUID | None = None
    issue_type: str
    severity: str = "MAJOR"
    description: str
    status: str = "OPEN"


class ComplaintOut(_Base):
    id: UUID
    number: str
    case_id: UUID | None
    customer_id: UUID
    lot_id: UUID | None
    shipment_id: UUID | None
    specification_id: UUID | None
    issue_type: str
    severity: str
    description: str
    status: str
    root_cause: str | None


class CorrectiveActionIn(_Base):
    number: str
    complaint_id: UUID
    action: str
    due_date: date | None = None
    status: str = "OPEN"
    closure_type: str = "NONE"


class CorrectiveActionOut(_Base):
    id: UUID
    number: str
    complaint_id: UUID
    action: str
    owner_user_id: UUID | None
    due_date: date | None
    status: str
    closure_type: str


class TechVisitNoteIn(_Base):
    customer_id: UUID
    case_id: UUID | None = None
    visit_date: date | None = None
    observations: str


class TechVisitNoteOut(_Base):
    id: UUID
    customer_id: UUID
    case_id: UUID | None
    visit_date: date | None
    observations: str
    author_user_id: UUID | None


class RootCauseLotOut(_Base):
    lot_id: UUID
    code: str
    relation: str


class RootCauseOut(_Base):
    complaint_id: UUID
    lot_id: UUID | None
    lot_code: str | None
    shipment_id: UUID | None
    specification_id: UUID | None
    genealogy: list[RootCauseLotOut]
