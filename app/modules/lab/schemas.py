"""Pydantic DTOs for the LAB (experimentation) module."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class ProjectIn(_Base):
    code: str
    name: str
    market_segment: str | None = None
    product_family: str | None = None
    customer_id: UUID | None = None
    status: str = "OPEN"
    target_date: date | None = None
    notes: str | None = None


class ProjectOut(_Base):
    id: UUID
    code: str
    name: str
    market_segment: str | None
    product_family: str | None
    customer_id: UUID | None
    owner_user_id: UUID | None
    status: str
    target_date: date | None
    notes: str | None


class TrialRequestIn(_Base):
    number: str
    project_id: UUID | None = None
    customer_id: UUID | None = None
    application: str
    product_candidate: str | None = None
    candidate_variant_id: UUID | None = None
    requested_tests: list = []
    source: str = "INTERNAL"
    priority: str = "NORMAL"
    status: str = "NEW"


class TrialRequestOut(_Base):
    id: UUID
    number: str
    project_id: UUID | None
    customer_id: UUID | None
    application: str
    product_candidate: str | None
    candidate_variant_id: UUID | None
    requested_tests: list
    source: str
    priority: str
    status: str


class ExperimentRunIn(_Base):
    number: str
    project_id: UUID | None = None
    trial_request_id: UUID | None = None
    hypothesis: str | None = None
    base_formula_revision_id: UUID | None = None
    variables: list = []
    procedure: str | None = None
    status: str = "PLANNED"


class ExperimentRunOut(_Base):
    id: UUID
    number: str
    project_id: UUID | None
    trial_request_id: UUID | None
    hypothesis: str | None
    base_formula_revision_id: UUID | None
    variables: list
    procedure: str | None
    status: str
    run_at: datetime | None
    operator_user_id: UUID | None
    outcome: str | None


class ObservationIn(_Base):
    experiment_run_id: UUID
    sequence: int = 1
    parameter_code: str
    target: Decimal | None = None
    measured_number: Decimal | None = None
    measured_text: str | None = None
    unit: str | None = None
    verdict: str = "NA"


class ObservationOut(_Base):
    id: UUID
    experiment_run_id: UUID
    sequence: int
    parameter_code: str
    target: Decimal | None
    measured_number: Decimal | None
    measured_text: str | None
    unit: str | None
    verdict: str


class LabSampleIn(_Base):
    code: str
    barcode: str | None = None
    experiment_run_id: UUID | None = None
    trial_request_id: UUID | None = None
    sample_type: str = "TRIAL"
    qty: Decimal | None = None
    uom_id: UUID | None = None
    location_id: UUID | None = None
    status: str = "REGISTERED"


class LabSampleOut(_Base):
    id: UUID
    code: str
    barcode: str | None
    experiment_run_id: UUID | None
    trial_request_id: UUID | None
    sample_type: str
    qty: Decimal | None
    uom_id: UUID | None
    location_id: UUID | None
    custody_user_id: UUID | None
    status: str
    drawn_at: datetime


class ScaleUpIn(_Base):
    number: str
    experiment_run_id: UUID
    level: str = "PILOT"
    notes: str | None = None


class ScaleUpOut(_Base):
    id: UUID
    number: str
    experiment_run_id: UUID
    level: str
    formula_revision_id: UUID | None
    approved_by_user_id: UUID | None
    status: str
    notes: str | None


# ---- custom operations ----
class TrialFromCtsIn(_Base):
    number: str
    application: str
    project_id: UUID | None = None
    customer_id: UUID | None = None
    candidate_variant_id: UUID | None = None


class HandoffIn(_Base):
    to_user_id: UUID | None = None
    action: str = "HANDOFF"  # HANDOFF | RETURN | DISPOSE
    note: str | None = None


class CompareCellOut(_Base):
    run_number: str
    measured: str | None
    verdict: str


class CompareRowOut(_Base):
    parameter_code: str
    target: str | None
    cells: list[CompareCellOut]


class CompareOut(_Base):
    run_ids: list[UUID]
    rows: list[CompareRowOut]
