from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class ProductionDemandIn(_Base):
    source: str = Field(pattern=r"^(SALES_ORDER|FORECAST|MANUAL|PLANNING)$")
    sales_order_line_id: UUID | None = None
    product_variant_id: UUID
    qty: Decimal
    uom_id: UUID
    needed_by: date | None = None
    plant_id: UUID | None = None
    status: str = Field(default="NEW", pattern=r"^(NEW|FIRMED|CONSUMED|CANCELLED)$")


class ProductionDemandOut(ProductionDemandIn):
    id: UUID


class ProductionOrderCreateIn(_Base):
    """Body for ``POST /production/orders``. The service resolves the BOM and
    routing if not provided, then explodes routing operations into rows."""

    number: str
    demand_id: UUID | None = None
    product_variant_id: UUID
    qty_planned: Decimal
    uom_id: UUID
    bom_id: UUID | None = None
    routing_id: UUID | None = None
    plant_id: UUID | None = None
    planned_start: date | None = None
    planned_end: date | None = None


class ProductionOrderOut(_Base):
    id: UUID
    number: str
    demand_id: UUID | None
    product_variant_id: UUID
    qty_planned: Decimal
    qty_produced: Decimal
    uom_id: UUID
    bom_id: UUID | None
    routing_id: UUID | None
    plant_id: UUID | None
    planned_start: date | None
    planned_end: date | None
    status: str


class ProductionOperationOut(_Base):
    id: UUID
    production_order_id: UUID
    routing_operation_id: UUID | None
    sequence: int
    code: str
    name: str
    work_center_id: UUID | None
    qty_planned: Decimal
    qty_good: Decimal
    qty_scrap: Decimal
    status: str
    qc_required: bool


class IssueMaterialIn(_Base):
    production_order_id: UUID
    production_operation_id: UUID | None = None
    product_variant_id: UUID
    lot_id: UUID | None = None
    location_id: UUID
    qty_primary: Decimal
    primary_uom_id: UUID
    qty_weight_kg: Decimal | None = None
    qty_length_m: Decimal | None = None
    qty_pieces: Decimal | None = None


class IssueMaterialOut(_Base):
    id: UUID
    production_order_id: UUID
    production_operation_id: UUID | None
    product_variant_id: UUID
    lot_id: UUID | None
    location_id: UUID
    qty_primary: Decimal
    primary_uom_id: UUID
    qty_weight_kg: Decimal | None
    qty_length_m: Decimal | None
    inventory_txn_id: UUID | None


class DeclareOutputIn(_Base):
    """If ``output_lot_code`` is supplied (and ``lot_id`` is not), a new
    inventory.lot row is created. ``input_lot_ids`` populate the
    traceability_link graph as DERIVED_FROM edges."""

    production_order_id: UUID
    production_operation_id: UUID | None = None
    product_variant_id: UUID
    location_id: UUID
    qty_primary: Decimal
    primary_uom_id: UUID
    qty_weight_kg: Decimal | None = None
    qty_length_m: Decimal | None = None
    qty_pieces: Decimal | None = None
    output_lot_code: str | None = None
    lot_id: UUID | None = None
    input_lot_ids: list[UUID] = []


class DeclareOutputOut(_Base):
    id: UUID
    production_order_id: UUID
    production_operation_id: UUID | None
    product_variant_id: UUID
    lot_id: UUID
    location_id: UUID
    qty_primary: Decimal
    inventory_txn_id: UUID | None


class CompleteOperationIn(_Base):
    production_operation_id: UUID
    qty_good: Decimal
    qty_scrap: Decimal = Decimal("0")
    operator_user_id: UUID | None = None
    occurred_at: datetime | None = None
    note: str | None = None
    # Phase 2g: opt-in HR authorization gate. When True, the service
    # consults hr.is_authorized(operator_user_id, work_center_id) and
    # raises if the operator is not qualified for the work_center's
    # process_family. Default False preserves Phase 1 behavior.
    enforce_hr_auth: bool = False


class CompleteOperationOut(_Base):
    production_operation_id: UUID
    status: str
    qty_good: Decimal
    qty_scrap: Decimal
    log_id: UUID


class SubcontractJobIn(_Base):
    number: str
    production_order_id: UUID
    production_operation_id: UUID | None = None
    supplier_id: UUID
    dispatch_qty: Decimal
    return_qty: Decimal = Decimal("0")
    status: str = Field(default="PLANNED", pattern=r"^(PLANNED|DISPATCHED|RETURNED|CLOSED|CANCELLED)$")
    notes: str | None = None
    product_variant_id: UUID | None = None
    lot_id: UUID | None = None
    primary_uom_id: UUID | None = None
    dispatch_location_id: UUID | None = None
    subcontract_location_id: UUID | None = None
    # SC1
    expected_return_by: date | None = None
    yield_pct_target: Decimal | None = None


class SubcontractJobOut(SubcontractJobIn):
    id: UUID
    # SC1 / SC2 — only readable; populated by service actions.
    invoice_id: UUID | None = None
    closed_at: datetime | None = None
    inspection_lot_id: UUID | None = None


class SubcontractDispatchOut(BaseModel):
    subcontract_id: UUID
    status: str
    txn_id: UUID


class SubcontractReturnIn(_Base):
    return_qty: Decimal


class SubcontractReturnOut(BaseModel):
    subcontract_id: UUID
    status: str
    return_qty_total: Decimal
    txn_id: UUID
    # SC2 — set when the return triggers an INCOMING inspection.
    inspection_lot_id: UUID | None = None


class SubcontractCloseIn(_Base):
    draft_invoice: bool = True
    invoice_number: str | None = None


class SubcontractCloseOut(BaseModel):
    subcontract_id: UUID
    status: str
    closed_at: datetime | None = None
    invoice_id: UUID | None = None
    invoice_total: Decimal | None = None


class SubcontractRateCardIn(_Base):
    supplier_id: UUID
    process_family: str | None = None
    product_variant_id: UUID | None = None
    rate: Decimal
    rate_uom_id: UUID
    currency: str = "INR"
    valid_from: date
    valid_to: date | None = None
    is_active: bool = True
    notes: str | None = None


class SubcontractRateCardOut(SubcontractRateCardIn):
    id: UUID


class SubcontractDeviationIn(_Base):
    subcontract_job_id: UUID
    kind: str = Field(pattern=r"^(SHORTAGE|DAMAGE|OFF_SPEC)$")
    qty: Decimal
    claim_amount: Decimal | None = None
    notes: str | None = None


class SubcontractDeviationOut(SubcontractDeviationIn):
    id: UUID


class ReleaseOrderResult(BaseModel):
    production_order_id: UUID
    status: str


# ---------------------------------------------------------------------------
# Phase 3l.2 — per-MO route critical path
# ---------------------------------------------------------------------------


class RouteCriticalPathStepOut(BaseModel):
    production_operation_id: UUID
    sequence: int
    code: str
    name: str
    process_family: str | None
    work_center_id: UUID | None
    duration_minutes: Decimal
    slack_minutes: Decimal
    qty_planned: Decimal
    qty_good: Decimal
    status: str
    qc_required: bool
    # Phase 3l.5 — actuals from prod_op_log when available.
    # ``actual_minutes`` is ``None`` for ops that haven't started;
    # ``is_actual=True`` distinguishes a final OP_START→OP_END
    # measurement from a live in-progress estimate.
    actual_minutes: Decimal | None = None
    variance_minutes: Decimal | None = None
    is_actual: bool = False


class RouteCriticalPathOut(BaseModel):
    production_order_id: UUID
    number: str
    total_minutes: Decimal
    planned_start: date | None
    planned_end: date | None
    steps: list[RouteCriticalPathStepOut]


# Phase 3l.4 — sankey-shaped material flow ------------------------------

class MaterialFlowNode(BaseModel):
    id: str
    kind: str  # "input" | "step" | "output"
    label: str
    sublabel: str | None = None


class MaterialFlowEdge(BaseModel):
    source: str
    target: str
    qty: Decimal
    uom_code: str
    # Phase 3l.4 / 3l.5 / sankey-UX kinds:
    #   "issued"     — actual prod_material_issue row
    #   "planned"    — bom_line consumption (when no actuals yet)
    #   "recipe"     — recipe_step (chemicals/dyes; can coexist with BOM)
    #   "output"     — declared output qty
    #   "transition" — synthetic step→step edge so the chain reads as
    #                  a connected flow even when no material is moving
    kind: str
    lot_id: UUID | None = None


class MaterialFlowOut(BaseModel):
    production_order_id: UUID
    number: str
    nodes: list[MaterialFlowNode]
    edges: list[MaterialFlowEdge]


# ---------------------------------------------------------------------------
# Phase 3n — landing-page dashboard summary tiles
# ---------------------------------------------------------------------------


class DashboardSummaryOut(BaseModel):
    """Single round-trip for the / landing page tiles. Cheap counts; no
    aggregation that would force a long-running query."""

    open_mos: int
    draft_mos: int
    released_mos: int
    in_progress_mos: int
    today_captures: int
    active_devices: int
    enrolled_devices: int
