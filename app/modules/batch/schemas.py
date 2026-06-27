"""Pydantic DTOs for the BMF (batch manufacturing) module."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


# --------------------------------------------------------------------------
# Batch order
# --------------------------------------------------------------------------
class BatchOrderIn(_Base):
    number: str
    formula_revision_id: UUID
    product_variant_id: UUID | None = None
    target_qty: Decimal
    target_uom_id: UUID | None = None
    source: str = "REPLENISH"
    sales_order_id: UUID | None = None
    equipment_id: UUID | None = None
    equipment_label: str | None = None
    planned_start: date | None = None
    planned_end: date | None = None
    notes: str | None = None


class BatchOrderOut(_Base):
    id: UUID
    number: str
    formula_revision_id: UUID
    product_variant_id: UUID | None
    target_qty: Decimal
    target_uom_id: UUID | None
    source: str
    sales_order_id: UUID | None
    equipment_id: UUID | None
    equipment_label: str | None
    status: str
    planned_start: date | None
    planned_end: date | None
    output_lot_id: UUID | None
    actual_yield_qty: Decimal | None
    notes: str | None


class CreateBatchFromFormulaIn(_Base):
    """Create a batch order straight from an APPROVED formula revision."""
    number: str
    formula_revision_id: UUID
    target_qty: Decimal
    target_uom_id: UUID | None = None
    source: str = "REPLENISH"
    sales_order_id: UUID | None = None
    equipment_label: str | None = None


# --------------------------------------------------------------------------
# Ticket + children
# --------------------------------------------------------------------------
class BatchTicketIn(_Base):
    batch_order_id: UUID
    notes: str | None = None


class BatchTicketOut(_Base):
    id: UUID
    batch_order_id: UUID
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    notes: str | None


class BatchStepLogIn(_Base):
    batch_ticket_id: UUID
    sequence: int
    step_name: str
    instruction: str | None = None
    result: str | None = None


class BatchStepLogOut(_Base):
    id: UUID
    batch_ticket_id: UUID
    sequence: int
    step_name: str
    instruction: str | None
    result: str | None
    signed_by_user_id: UUID | None
    signed_at: datetime | None


class MaterialChargeIn(_Base):
    batch_ticket_id: UUID
    component_variant_id: UUID
    lot_id: UUID | None = None
    qty: Decimal
    uom_id: UUID | None = None
    within_tolerance: bool = True


class MaterialChargeOut(_Base):
    id: UUID
    batch_ticket_id: UUID
    component_variant_id: UUID
    lot_id: UUID | None
    qty: Decimal
    uom_id: UUID | None
    within_tolerance: bool
    charged_at: datetime
    charged_by_user_id: UUID | None


class ObservationIn(_Base):
    batch_ticket_id: UUID
    parameter_code: str
    value: Decimal | None = None
    value_text: str | None = None
    unit: str | None = None


class ObservationOut(_Base):
    id: UUID
    batch_ticket_id: UUID
    parameter_code: str
    value: Decimal | None
    value_text: str | None
    unit: str | None
    captured_at: datetime
    captured_by_user_id: UUID | None


class RetainedSampleOut(_Base):
    id: UUID
    batch_order_id: UUID
    code: str
    qty: Decimal | None
    uom_id: UUID | None
    location_id: UUID | None
    drawn_at: datetime
    retain_until: date | None
    status: str


# --------------------------------------------------------------------------
# Lifecycle ops
# --------------------------------------------------------------------------
class SignStepIn(_Base):
    result: str | None = None


class CloseBatchIn(_Base):
    output_lot_code: str | None = None
    actual_yield_qty: Decimal | None = None
    output_location_id: UUID | None = None
    retained_sample_qty: Decimal | None = None
    shelf_life_days: int | None = None


class GenealogyNodeOut(_Base):
    lot_id: UUID
    code: str
    relation: str


class BatchGenealogyOut(_Base):
    batch_order_id: UUID
    output_lot_id: UUID | None
    output_lot_code: str | None
    inputs: list[GenealogyNodeOut]
