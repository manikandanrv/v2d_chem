from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field  # noqa: F401


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class QcPlanIn(_Base):
    code: str
    name: str
    product_variant_id: UUID | None = None
    process_family: str | None = None
    inspection_kind: str = Field(pattern=r"^(INCOMING|IN_PROCESS|FINAL|PERIODIC)$")
    sampling_rule: str | None = None
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|ARCHIVED)$")


class QcPlanOut(QcPlanIn):
    id: UUID


class QcParameterIn(_Base):
    qc_plan_id: UUID
    sequence: int
    code: str
    name: str
    data_type: str = Field(pattern=r"^(NUMBER|BOOL|ENUM|STRING)$")
    target_value: str | None = None
    lower_limit: Decimal | None = None
    upper_limit: Decimal | None = None
    # Phase Tally-lite P3 (M1) — Critical / Major / Minor classifier.
    severity: str = Field(default="MINOR", pattern=r"^(CRITICAL|MAJOR|MINOR)$")
    # Phase Tally-lite P3 (M2) — size-graded tolerance table. See
    # ``QcParameter.grade_table`` docstring for the JSON shape.
    grade_table: dict = {}


class QcParameterOut(QcParameterIn):
    id: UUID


class InspectionLotIn(_Base):
    number: str
    qc_plan_id: UUID | None = None
    kind: str = Field(pattern=r"^(INCOMING|IN_PROCESS|FINAL|PERIODIC)$")
    lot_id: UUID | None = None
    grn_line_id: UUID | None = None
    production_operation_id: UUID | None = None
    product_variant_id: UUID | None = None
    status: str = Field(default="PLANNED", pattern=r"^(PLANNED|IN_PROGRESS|PASSED|FAILED|CANCELLED)$")
    inspected_date: date | None = None
    inspector_user_id: UUID | None = None
    notes: str | None = None


class InspectionLotOut(InspectionLotIn):
    id: UUID


class InspectionResultIn(_Base):
    inspection_lot_id: UUID
    qc_parameter_id: UUID | None = None
    parameter_code: str
    measured_text: str | None = None
    measured_number: Decimal | None = None
    measured_bool: bool | None = None
    verdict: str = Field(pattern=r"^(OK|NOT_OK|NOT_APPLICABLE)$")
    notes: str | None = None


class InspectionResultOut(InspectionResultIn):
    id: UUID


class NonConformanceIn(_Base):
    number: str
    inspection_lot_id: UUID | None = None
    lot_id: UUID | None = None
    severity: str = Field(default="MINOR", pattern=r"^(CRITICAL|MAJOR|MINOR)$")
    description: str | None = None
    status: str = Field(default="OPEN", pattern=r"^(OPEN|INVESTIGATING|RESOLVED|REJECTED)$")


class NonConformanceOut(NonConformanceIn):
    id: UUID


class CapaIn(_Base):
    number: str
    non_conformance_id: UUID | None = None
    description: str | None = None
    owner_user_id: UUID | None = None
    target_date: date | None = None
    status: str = Field(default="OPEN", pattern=r"^(OPEN|IMPLEMENTED|VERIFIED|CLOSED)$")


class CapaOut(CapaIn):
    id: UUID


class CertificateIn(_Base):
    number: str
    lot_id: UUID | None = None
    inspection_lot_id: UUID | None = None
    issued_date: date | None = None
    issued_to: str | None = None
    notes: str | None = None
    status: str = Field(default="ISSUED", pattern=r"^(ISSUED|REVOKED)$")


class CertificateOut(CertificateIn):
    id: UUID


class CloseInspectionIn(_Base):
    inspection_lot_id: UUID
    verdict: str = Field(pattern=r"^(PASSED|FAILED)$")
    inspected_date: date | None = None
    notes: str | None = None


class CloseInspectionOut(BaseModel):
    inspection_lot_id: UUID
    status: str
    lot_released: bool


class SpawnReworkIn(_Base):
    inspection_lot_id: UUID
    qty: Decimal
    number: str


class SpawnReworkOut(BaseModel):
    production_order_id: UUID
    number: str
    is_rework: bool
    source_inspection_lot_id: UUID


# Phase 3k -----------------------------------------------------------------

class InspectionResultUpsertItem(_Base):
    """One measurement row for the bulk upsert. ``verdict`` is
    optional: when omitted, the service auto-verdicts against the
    parameter's limits. ``id`` is optional too — supply it to
    update an existing row, omit to insert."""

    id: UUID | None = None
    qc_parameter_id: UUID
    parameter_code: str | None = None
    measured_text: str | None = None
    measured_number: Decimal | None = None
    measured_bool: bool | None = None
    verdict: str | None = Field(default=None, pattern=r"^(OK|NOT_OK|NOT_APPLICABLE)$")
    notes: str | None = None


class InspectionResultsBulkIn(_Base):
    items: list[InspectionResultUpsertItem]


# ---------------------------------------------------------------------------
# R6 / V2D-AID — loom-state fabric grading (4-point system)
# ---------------------------------------------------------------------------


class FabricDefectCatalogIn(_Base):
    code: str
    name: str
    # Phase Tally-lite P3 (M1) — Critical / Major / Minor classifier.
    default_severity: str = Field(default="MINOR", pattern=r"^(CRITICAL|MAJOR|MINOR)$")
    points_override: int | None = None
    is_active: bool = True


class FabricDefectCatalogOut(FabricDefectCatalogIn):
    id: UUID


class LoomStateStartIn(_Base):
    lot_id: UUID
    roll_number: str
    length_m: Decimal
    width_cm: Decimal
    gsm: Decimal | None = None
    qc_plan_id: UUID | None = None
    product_variant_id: UUID | None = None
    inspector_user_id: UUID | None = None
    notes: str | None = None


class LoomStateStartOut(BaseModel):
    inspection_lot_id: UUID
    number: str
    status: str
    roll_number: str | None
    length_m: Decimal | None
    width_cm: Decimal | None


class FabricDefectIn(_Base):
    defect_type: str
    position_m: Decimal | None = None
    width_position_cm: Decimal | None = None
    length_in: Decimal | None = None
    is_hole: bool = False
    photo_url: str | None = None
    notes: str | None = None


class FabricDefectsBulkIn(_Base):
    defects: list[FabricDefectIn]


class FabricDefectOut(FabricDefectIn):
    id: UUID
    inspection_lot_id: UUID
    points: int


class LoomStateFinalizeOut(BaseModel):
    inspection_lot_id: UUID
    total_points: int
    points_per_100sqyd: Decimal
    final_grade: str
    status: str


class LoomStateInspectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    number: str
    lot_id: UUID | None
    roll_number: str | None
    length_m: Decimal | None
    width_cm: Decimal | None
    gsm: Decimal | None
    total_points: int | None
    points_per_100sqyd: Decimal | None
    final_grade: str | None
    status: str
    inspected_date: date | None


# ---------------------------------------------------------------------------
# Phase Tally-lite P3 (M4) — QC checkpoint chain
# ---------------------------------------------------------------------------


class QcCheckpointChainIn(_Base):
    code: str
    name: str
    style_id: UUID | None = None
    product_id: UUID | None = None
    is_active: bool = True
    notes: str | None = None


class QcCheckpointChainOut(QcCheckpointChainIn):
    id: UUID


class QcCheckpointChainStepIn(_Base):
    chain_id: UUID
    sequence: int
    qc_plan_id: UUID
    name: str | None = None
    is_gating: bool = True


class QcCheckpointChainStepOut(QcCheckpointChainStepIn):
    id: UUID
