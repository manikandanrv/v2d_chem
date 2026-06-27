"""Pydantic DTOs for the FML (Formulation Lifecycle) module."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


# --------------------------------------------------------------------------
# Formula master
# --------------------------------------------------------------------------
class FormulaMasterIn(_Base):
    code: str
    name: str
    market_segment: str | None = None
    product_family: str | None = None
    product_variant_id: UUID | None = None
    status: str = "ACTIVE"
    description: str | None = None


class FormulaMasterOut(_Base):
    id: UUID
    code: str
    name: str
    market_segment: str | None
    product_family: str | None
    product_variant_id: UUID | None
    status: str
    description: str | None


# --------------------------------------------------------------------------
# Formula revision
# --------------------------------------------------------------------------
class FormulaRevisionIn(_Base):
    confidentiality: str = "STANDARD"
    effective_from: date | None = None
    effective_to: date | None = None
    target_actives_pct: Decimal | None = None
    target_solids_pct: Decimal | None = None
    target_ph: Decimal | None = None
    viscosity_min: Decimal | None = None
    viscosity_max: Decimal | None = None
    target_density: Decimal | None = None
    yield_target_pct: Decimal | None = None
    temperature_min_c: Decimal | None = None
    temperature_max_c: Decimal | None = None
    mixing_time_min: Decimal | None = None
    hold_time_min: Decimal | None = None
    base_qty: Decimal = Decimal("100")
    base_uom_id: UUID | None = None
    notes: str | None = None


class CreateRevisionIn(FormulaRevisionIn):
    """Create a new revision under a master. ``from_revision_id`` clones the
    components + parameters of an existing revision as the starting point."""
    from_revision_id: UUID | None = None


class FormulaRevisionOut(_Base):
    id: UUID
    formula_master_id: UUID
    rev_no: int
    status: str
    confidentiality: str
    effective_from: date | None
    effective_to: date | None
    target_actives_pct: Decimal | None
    target_solids_pct: Decimal | None
    target_ph: Decimal | None
    viscosity_min: Decimal | None
    viscosity_max: Decimal | None
    target_density: Decimal | None
    yield_target_pct: Decimal | None
    temperature_min_c: Decimal | None
    temperature_max_c: Decimal | None
    mixing_time_min: Decimal | None
    hold_time_min: Decimal | None
    base_qty: Decimal
    base_uom_id: UUID | None
    notes: str | None


# --------------------------------------------------------------------------
# Components / parameters
# --------------------------------------------------------------------------
class FormulaComponentIn(_Base):
    formula_revision_id: UUID
    sequence: int
    component_variant_id: UUID
    percent: Decimal
    tolerance_pct: Decimal | None = None
    addition_phase: str | None = None
    substitute_group: str | None = None
    is_active_ingredient: bool = False


class FormulaComponentOut(_Base):
    id: UUID
    formula_revision_id: UUID
    sequence: int
    component_variant_id: UUID
    percent: Decimal
    tolerance_pct: Decimal | None
    addition_phase: str | None
    substitute_group: str | None
    is_active_ingredient: bool


class FormulaParameterIn(_Base):
    formula_revision_id: UUID
    code: str
    target: Decimal | None = None
    lower_limit: Decimal | None = None
    upper_limit: Decimal | None = None
    unit: str | None = None


class FormulaParameterOut(_Base):
    id: UUID
    formula_revision_id: UUID
    code: str
    target: Decimal | None
    lower_limit: Decimal | None
    upper_limit: Decimal | None
    unit: str | None


# --------------------------------------------------------------------------
# Approvals & workflow
# --------------------------------------------------------------------------
class FormulaApprovalOut(_Base):
    id: UUID
    formula_revision_id: UUID
    role: str
    decision: str
    approver_user_id: UUID | None
    decided_at: datetime | None
    comment: str | None


class RecordApprovalIn(_Base):
    role: str
    decision: str  # APPROVED | REJECTED
    comment: str | None = None


class RevisionDetailOut(_Base):
    """A revision with its child grids — the revision-detail screen."""
    revision: FormulaRevisionOut
    components: list[FormulaComponentOut]
    parameters: list[FormulaParameterOut]
    approvals: list[FormulaApprovalOut]


# --------------------------------------------------------------------------
# Cost & scale-up
# --------------------------------------------------------------------------
class CostLineOut(_Base):
    component_variant_id: UUID
    percent: Decimal
    qty: Decimal
    unit_cost: Decimal
    line_cost: Decimal


class CostBreakdownOut(_Base):
    formula_revision_id: UUID
    base_qty: Decimal
    total_cost: Decimal
    cost_per_unit: Decimal
    lines: list[CostLineOut]


class ScaledComponentOut(_Base):
    component_variant_id: UUID
    sequence: int
    percent: Decimal
    qty: Decimal


class ScaleUpOut(_Base):
    formula_revision_id: UUID
    factor: Decimal
    target_qty: Decimal
    components: list[ScaledComponentOut]
