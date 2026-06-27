"""Pydantic DTOs for the CAI (embedded AI) module."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


# ---- recommendation inbox ----
class RecommendationOut(_Base):
    id: UUID
    number: str
    source_kind: str
    title: str
    summary: str | None
    payload: dict
    confidence: Decimal | None
    model_version: str | None
    ref_type: str | None
    ref_id: str | None
    status: str
    decided_by_user_id: UUID | None
    decided_at: datetime | None
    decision_note: str | None


class DecideRecommendationIn(_Base):
    decision: str  # ACKNOWLEDGED | ACTED | DISMISSED
    note: str | None = None


# ---- SDS ----
class SdsDocumentIn(_Base):
    number: str
    supplier_id: UUID | None = None
    product_variant_id: UUID | None = None
    file_url: str | None = None
    object_key: str | None = None
    status: str = "UPLOADED"


class SdsDocumentOut(_Base):
    id: UUID
    number: str
    supplier_id: UUID | None
    product_variant_id: UUID | None
    file_url: str | None
    object_key: str | None
    status: str
    extraction_confidence: Decimal | None


class ExtractSdsIn(_Base):
    raw_text: str | None = None


class SdsComponentOut(_Base):
    id: UUID
    name: str
    cas_number: str | None
    concentration_min: Decimal | None
    concentration_max: Decimal | None


class SdsExtractionOut(_Base):
    id: UUID
    sds_document_id: UUID
    product_name: str | None
    supplier_name: str | None
    ghs_codes: list
    ppe: list
    hazard_statements: list
    storage_warnings: str | None


class SdsExtractionDetailOut(_Base):
    extraction: SdsExtractionOut
    components: list[SdsComponentOut]


# ---- yield ----
class YieldPredictionOut(_Base):
    id: UUID
    batch_order_id: UUID | None
    formula_revision_id: UUID | None
    model_version: str
    features: dict
    predicted: dict


# ---- schedule / compatibility ----
class CompatibilityIn(_Base):
    from_family: str
    to_family: str
    cleanout_cost: Decimal = Decimal("0")
    requires_flush: bool = True
    contamination_risk: str | None = None


class CompatibilityOut(_Base):
    id: UUID
    from_family: str
    to_family: str
    cleanout_cost: Decimal
    requires_flush: bool
    contamination_risk: str | None


class OptimizeScheduleIn(_Base):
    batch_order_ids: list[UUID]


class ScheduleStepOut(_Base):
    batch_order_id: str
    position: int
    family: str


class ScheduleOut(_Base):
    sequence: list[ScheduleStepOut]
    total_flush_cost: str
    naive_flush_cost: str
    savings_vs_naive: str
