from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class LocationTypeIn(_Base):
    code: str
    name: str
    is_storage: bool = True


class LocationTypeOut(LocationTypeIn):
    id: UUID


class LocationIn(_Base):
    warehouse_id: UUID
    parent_id: UUID | None = None
    location_type_id: UUID | None = None
    code: str
    name: str
    kind: str = Field(default="BIN", pattern=r"^(ZONE|AISLE|RACK|BIN|STAGING|QC_HOLD|DISPATCH)$")


class LocationOut(LocationIn):
    id: UUID
    is_active: bool = True


class HuTypeIn(_Base):
    code: str = Field(pattern=r"^(CONE|ROLL|BEAM|PALLET|CARTON|BUNDLE|DRUM|BAG)$")
    name: str
    default_weight_kg: Decimal | None = None
    default_length_m: Decimal | None = None


class HuTypeOut(HuTypeIn):
    id: UUID


class LotIn(_Base):
    code: str
    product_variant_id: UUID
    supplier_id: UUID | None = None
    supplier_batch: str | None = None
    shade: str | None = None
    is_quarantined: bool = False
    attributes: dict = {}


class LotOut(LotIn):
    id: UUID
    # LS5 — surface the loom-state grade as a top-level field so the
    # web doesn't need to spelunk into ``attributes`` every render.
    # Derived in :func:`_derive_loom_state_grade` from
    # ``attributes['loom_state_grade']`` (set by
    # ``finalize_loom_state_inspection``).
    loom_state_grade: str | None = None

    @model_validator(mode="after")
    def _derive_loom_state_grade(self) -> "LotOut":
        if self.loom_state_grade is None and isinstance(self.attributes, dict):
            g = self.attributes.get("loom_state_grade")
            if g:
                self.loom_state_grade = str(g)
        return self


class HandlingUnitIn(_Base):
    code: str
    hu_type_id: UUID
    parent_hu_id: UUID | None = None
    lot_id: UUID | None = None
    location_id: UUID | None = None
    weight_kg: Decimal | None = None
    length_m: Decimal | None = None
    pieces: Decimal | None = None
    is_packed: bool = False
    # Phase Tally-lite P3 (S3) — EAN-13 barcode for dispatch scanning.
    # Pydantic-level pattern check mirrors the DB CHECK so bad input
    # is rejected with a 422 before reaching Postgres.
    barcode: str | None = Field(default=None, pattern=r"^\d{13}$")


class HandlingUnitOut(HandlingUnitIn):
    id: UUID


class MovementIn(_Base):
    """Body for /inventory/movements (POST). Maps to one InventoryTxn row plus
    a balance update.

    Phase MMI-F adds optional ``unit_cost`` + ``currency_code`` for
    valuation. RECEIPT / PRODUCE / ADJUST(>0) write these onto the
    new ``valuation_layer``; consume kinds ignore them (cost comes
    from the layers being drained)."""

    kind: str = Field(pattern=r"^(RECEIPT|ISSUE|TRANSFER|ADJUST|PRODUCE|CONSUME|PACK|UNPACK)$")
    product_variant_id: UUID
    lot_id: UUID | None = None
    handling_unit_id: UUID | None = None
    location_id: UUID
    counterparty_location_id: UUID | None = None
    qty_primary: Decimal
    primary_uom_id: UUID
    qty_weight_kg: Decimal | None = None
    qty_length_m: Decimal | None = None
    qty_pieces: Decimal | None = None
    reference_type: str | None = None
    reference_id: str | None = None
    note: str | None = None
    unit_cost: Decimal | None = Field(default=None, ge=0)
    currency_code: str | None = Field(default=None, max_length=10)


class MovementOut(_Base):
    txn_id: UUID
    balance_id: UUID | None = None


class TraceabilityLinkIn(_Base):
    from_lot_id: UUID
    to_lot_id: UUID
    relation: str = Field(pattern=r"^(PARENT_OF|DERIVED_FROM|PACKED_IN|MERGED_FROM|SPLIT_INTO)$")
    note: str | None = None


class TraceabilityLinkOut(TraceabilityLinkIn):
    id: UUID


class TraceabilityNode(BaseModel):
    lot_id: UUID
    code: str
    relation: str | None = None
    depth: int
    # Phase 3l.5 — qty-per-ancestor / descendant. Sums qty_primary across
    # every inventory_balance row for the lot (any location). ``None`` when
    # the lot has no balance rows yet.
    qty_on_hand: Decimal | None = None
    uom_code: str | None = None


class TraceabilityEdge(BaseModel):
    """Phase 3l.4 — explicit DAG edges so the front-end can render
    the lineage as a sankey without inferring topology from
    ``depth`` alone."""

    from_lot_id: UUID
    to_lot_id: UUID
    relation: str | None = None


class TraceabilityGraph(BaseModel):
    root_lot_id: UUID
    direction: str
    nodes: list[TraceabilityNode]
    edges: list[TraceabilityEdge] = []


# ---------------------------------------------------------------------------
# Phase MMI-A — Item Category / Reorder Policy / Stock Count
# ---------------------------------------------------------------------------


class ItemCategoryIn(_Base):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    # Phase MMI-BIZTYPE — added ``fishnet``; this is the single
    # source of truth for a row's business domain (products inherit
    # it via ``Product.category_id``).
    industry_domain: str = Field(
        default="common", pattern=r"^(textile|fishnet|kitchen|common)$",
    )
    parent_id: UUID | None = None
    default_issue_mode: str = Field(
        default="MANUAL", pattern=r"^(MANUAL|RESERVATION|BACKFLUSH)$",
    )
    default_rotation_policy: str = Field(
        default="FIFO", pattern=r"^(FIFO|FEFO|MANUAL)$",
    )
    is_active: bool = True


class ItemCategoryOut(ItemCategoryIn):
    id: UUID


class ReorderPolicyIn(_Base):
    product_variant_id: UUID
    location_id: UUID | None = None
    min_qty: Decimal = Decimal("0")
    max_qty: Decimal | None = None
    reorder_qty: Decimal = Decimal("0")
    reorder_uom_id: UUID | None = None
    lead_time_days: int | None = None
    safety_stock_qty: Decimal = Decimal("0")
    replenishment_type: str = Field(
        default="PURCHASE", pattern=r"^(PURCHASE|TRANSFER|PRODUCTION)$",
    )
    is_active: bool = True


class ReorderPolicyOut(ReorderPolicyIn):
    id: UUID


class StockCountIn(_Base):
    number: str = Field(min_length=1, max_length=64)
    location_id: UUID
    scope: str = Field(default="CYCLE", pattern=r"^(FULL|CYCLE|BLIND)$")
    status: str = Field(
        default="PLANNED",
        pattern=r"^(PLANNED|IN_COUNT|FROZEN|VARIANCE_REVIEW|APPROVED|POSTED|CLOSED|CANCELLED)$",
    )
    freeze_stock: bool = False
    planned_at: datetime | None = None
    counted_at: datetime | None = None
    posted_at: datetime | None = None
    notes: str | None = None


class StockCountOut(StockCountIn):
    id: UUID


class StockCountLineIn(_Base):
    stock_count_id: UUID
    product_variant_id: UUID
    lot_id: UUID | None = None
    system_qty: Decimal = Decimal("0")
    counted_qty: Decimal | None = None
    variance_qty: Decimal | None = None
    primary_uom_id: UUID


class StockCountLineOut(StockCountLineIn):
    id: UUID


# ---------------------------------------------------------------------------
# Phase MMI-B — Material Request workflow
# ---------------------------------------------------------------------------


_MR_STATUS = r"^(DRAFT|SUBMITTED|APPROVED|REJECTED|RESERVED|PARTIALLY_ISSUED|ISSUED|CLOSED|CANCELLED)$"
_MR_TYPE = r"^(PRODUCTION|KITCHEN|MAINTENANCE|TRANSFER|MANUAL)$"


class MaterialRequestLineCreate(_Base):
    """A line on a new request. ``line_no`` auto-assigns when omitted."""

    product_variant_id: UUID
    required_qty: Decimal = Field(gt=0)
    primary_uom_id: UUID
    line_no: int | None = None
    need_by_at: datetime | None = None
    notes: str | None = None


class MaterialRequestCreate(_Base):
    """POST body for creating a DRAFT request with its lines in one
    call. Status is forced to DRAFT regardless of payload."""

    number: str = Field(min_length=1, max_length=64)
    request_type: str = Field(default="PRODUCTION", pattern=_MR_TYPE)
    request_from_location_id: UUID
    supply_from_location_id: UUID | None = None
    machine_id: UUID | None = None
    production_order_id: UUID | None = None
    source_doc_type: str | None = None
    source_doc_id: UUID | None = None
    notes: str | None = None
    lines: list[MaterialRequestLineCreate] = Field(default_factory=list)


class MaterialRequestHeaderPatch(_Base):
    """Header-level edits allowed while the doc is DRAFT."""

    request_type: str | None = Field(default=None, pattern=_MR_TYPE)
    supply_from_location_id: UUID | None = None
    machine_id: UUID | None = None
    production_order_id: UUID | None = None
    notes: str | None = None


class MaterialRequestLineOut(_Base):
    id: UUID
    material_request_id: UUID
    line_no: int
    product_variant_id: UUID
    required_qty: Decimal
    reserved_qty: Decimal
    issued_qty: Decimal
    primary_uom_id: UUID
    need_by_at: datetime | None = None
    notes: str | None = None


class MaterialRequestOut(_Base):
    id: UUID
    number: str
    request_type: str
    status: str
    source_doc_type: str | None = None
    source_doc_id: UUID | None = None
    request_from_location_id: UUID
    supply_from_location_id: UUID | None = None
    machine_id: UUID | None = None
    production_order_id: UUID | None = None
    requested_by_user_id: UUID | None = None
    approved_by_user_id: UUID | None = None
    requested_at: datetime | None = None
    approved_at: datetime | None = None
    issued_at: datetime | None = None
    closed_at: datetime | None = None
    notes: str | None = None
    lines: list[MaterialRequestLineOut] = Field(default_factory=list)


class MaterialRequestIssueLine(_Base):
    """One issue against a request line. The caller picks which lot
    to pull from; the service writes a single ``inventory_txn(ISSUE)``
    and decrements the balance at ``supply_from_location_id``."""

    line_id: UUID
    qty: Decimal = Field(gt=0)
    lot_id: UUID | None = None


class MaterialRequestIssueBody(_Base):
    issues: list[MaterialRequestIssueLine] = Field(min_length=1)


class MaterialRequestRejectBody(_Base):
    reason: str | None = None


class MaterialRequestLineAdd(MaterialRequestLineCreate):
    """POST body for adding a line to an existing DRAFT request."""

    material_request_id: UUID


# ---------------------------------------------------------------------------
# Phase MMI-D — Stock Adjustment / Wastage docs
# ---------------------------------------------------------------------------


_ADJ_TYPE = r"^(STOCK_VARIANCE|WASTAGE|EXPIRY|DAMAGE|EXCESS|SHORTAGE)$"
_ADJ_STATUS = r"^(DRAFT|SUBMITTED|APPROVED|REJECTED|POSTED|CANCELLED)$"


class StockAdjustmentLineCreate(_Base):
    """A line on a new adjustment. ``qty_delta`` must be non-zero
    (DB CHECK constraint enforces this too); the sign decides
    whether the post adds or removes stock."""

    product_variant_id: UUID
    qty_delta: Decimal
    primary_uom_id: UUID
    lot_id: UUID | None = None
    line_no: int | None = None
    notes: str | None = None


class StockAdjustmentCreate(_Base):
    """POST body for creating a DRAFT adjustment with lines."""

    number: str = Field(min_length=1, max_length=64)
    adjustment_type: str = Field(default="STOCK_VARIANCE", pattern=_ADJ_TYPE)
    location_id: UUID
    reason_code: str | None = None
    notes: str | None = None
    source_doc_type: str | None = None
    source_doc_id: UUID | None = None
    lines: list[StockAdjustmentLineCreate] = Field(default_factory=list)


class StockAdjustmentHeaderPatch(_Base):
    """Header-level edits permitted while DRAFT."""

    adjustment_type: str | None = Field(default=None, pattern=_ADJ_TYPE)
    reason_code: str | None = None
    notes: str | None = None
    source_doc_type: str | None = None
    source_doc_id: UUID | None = None


class StockAdjustmentLineOut(_Base):
    id: UUID
    stock_adjustment_doc_id: UUID
    line_no: int
    product_variant_id: UUID
    lot_id: UUID | None = None
    qty_delta: Decimal
    primary_uom_id: UUID
    inventory_txn_id: UUID | None = None
    notes: str | None = None


class StockAdjustmentOut(_Base):
    id: UUID
    number: str
    adjustment_type: str
    status: str
    location_id: UUID
    reason_code: str | None = None
    notes: str | None = None
    source_doc_type: str | None = None
    source_doc_id: UUID | None = None
    requested_by_user_id: UUID | None = None
    approved_by_user_id: UUID | None = None
    requested_at: datetime | None = None
    approved_at: datetime | None = None
    posted_at: datetime | None = None
    lines: list[StockAdjustmentLineOut] = Field(default_factory=list)


class StockAdjustmentLineAdd(StockAdjustmentLineCreate):
    stock_adjustment_doc_id: UUID


# ---------------------------------------------------------------------------
# Phase MMI-E — Reservation + BoM explosion
# ---------------------------------------------------------------------------


_RES_STATUS = r"^(ACTIVE|PARTIALLY_ISSUED|CLOSED|RELEASED)$"
_RUN_MODE = r"^(SIMULATION|COMMITTED)$"
_RUN_STATUS = r"^(DRAFT|COMPLETED|FAILED)$"


class ReservationCreate(_Base):
    product_variant_id: UUID
    location_id: UUID
    lot_id: UUID | None = None
    reserved_qty: Decimal = Field(gt=0)
    primary_uom_id: UUID
    source_doc_type: str = Field(min_length=1, max_length=40)
    source_doc_id: UUID
    source_line_id: UUID | None = None
    notes: str | None = None


class ReservationOut(_Base):
    id: UUID
    product_variant_id: UUID
    location_id: UUID
    lot_id: UUID | None = None
    reserved_qty: Decimal
    issued_qty: Decimal
    primary_uom_id: UUID
    status: str
    source_doc_type: str
    source_doc_id: UUID
    source_line_id: UUID | None = None
    notes: str | None = None


class BomExplosionRunCreate(_Base):
    number: str = Field(min_length=1, max_length=64)
    top_variant_id: UUID
    top_qty: Decimal = Field(gt=0)
    top_uom_id: UUID
    location_id: UUID | None = None
    run_mode: str = Field(default="SIMULATION", pattern=_RUN_MODE)
    max_depth: int = Field(default=10, ge=1, le=25)
    source_doc_type: str | None = None
    source_doc_id: UUID | None = None
    notes: str | None = None


class BomExplosionLineOut(_Base):
    id: UUID
    bom_explosion_run_id: UUID
    depth: int
    parent_variant_id: UUID | None = None
    component_variant_id: UUID
    gross_required_qty: Decimal
    net_required_qty: Decimal
    available_qty: Decimal
    shortage_qty: Decimal
    primary_uom_id: UUID
    explosion_path: str
    has_own_bom: bool


class BomExplosionRunOut(_Base):
    id: UUID
    number: str
    source_doc_type: str | None = None
    source_doc_id: UUID | None = None
    top_variant_id: UUID
    top_qty: Decimal
    top_uom_id: UUID
    location_id: UUID | None = None
    run_mode: str
    status: str
    max_depth: int
    notes: str | None = None
    ran_at: datetime | None = None
    lines: list[BomExplosionLineOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Phase MMI-F — Valuation layer
# ---------------------------------------------------------------------------


class ValuationLayerOut(_Base):
    id: UUID
    product_variant_id: UUID
    location_id: UUID
    lot_id: UUID | None = None
    source_txn_id: UUID
    receipt_qty: Decimal
    remaining_qty: Decimal
    unit_cost: Decimal
    currency_code: str
    valuation_method: str
    primary_uom_id: UUID


class ValuationLayerConsumptionOut(_Base):
    id: UUID
    valuation_layer_id: UUID
    consuming_txn_id: UUID
    qty: Decimal
    unit_cost: Decimal
    cogs_amount: Decimal


class CogsForTxn(_Base):
    consuming_txn_id: UUID
    total_qty: Decimal
    total_cogs: Decimal
    currency_code: str
    legs: list[ValuationLayerConsumptionOut]


# ---------------------------------------------------------------------------
# Phase MMI-G — Replenishment suggestion
# ---------------------------------------------------------------------------


class ReplenishmentSuggestionOut(_Base):
    id: UUID
    reorder_policy_id: UUID
    product_variant_id: UUID
    location_id: UUID | None = None
    on_hand_qty: Decimal
    reserved_qty: Decimal
    available_qty: Decimal
    min_qty: Decimal
    safety_stock_qty: Decimal
    trigger_qty: Decimal
    target_qty: Decimal
    suggested_qty: Decimal
    primary_uom_id: UUID
    replenishment_type: str
    status: str
    urgency: str
    computed_at: datetime
    acknowledged_at: datetime | None = None
    acknowledged_by_user_id: UUID | None = None
    converted_at: datetime | None = None
    converted_to_doc_type: str | None = None
    converted_to_doc_id: UUID | None = None
    notes: str | None = None


class ReplenishmentRefreshOut(_Base):
    """Summary returned by ``POST /replenishment/refresh``."""

    policies_evaluated: int
    suggestions_created: int
    suggestions_updated: int
    suggestions_resolved: int  # NEW rows whose shortage is gone now → deleted


class ReplenishmentConvertBody(_Base):
    converted_to_doc_type: str = Field(min_length=1, max_length=40)
    converted_to_doc_id: UUID
    notes: str | None = None


# ---------------------------------------------------------------------------
# Phase MMI-H — QR label + scan + voice
# ---------------------------------------------------------------------------


_QR_KIND = r"^(LOT|LOCATION|HANDLING_UNIT|VARIANT)$"


class QrLabelGenerate(_Base):
    """POST body for the bulk-generate helper. Pass IDs of the
    entities you want codes for; one row per ID is returned."""

    kind: str = Field(pattern=_QR_KIND)
    entity_ids: list[UUID] = Field(min_length=1)
    label_prefix: str | None = None


class QrLabelOut(_Base):
    id: UUID
    code: str
    kind: str
    lot_id: UUID | None = None
    location_id: UUID | None = None
    handling_unit_id: UUID | None = None
    product_variant_id: UUID | None = None
    label: str | None = None
    is_active: bool


class ScanResolveOut(_Base):
    """Returned by ``POST /scan/resolve``. ``context`` is a free-form
    dict the operator UI uses to render the entity nicely (e.g.
    on-hand qty for a lot, supplier batch, etc.)."""

    code: str
    kind: str
    entity_id: UUID
    label: str | None = None
    context: dict


class ScanReceiveBody(_Base):
    """Scan-driven receipt. The operator scans the destination
    location and the variant code (or its QR), enters qty."""

    location_code: str = Field(min_length=1)
    variant_code: str = Field(min_length=1)
    qty: Decimal = Field(gt=0)
    primary_uom_code: str = Field(min_length=1)
    unit_cost: Decimal | None = Field(default=None, ge=0)
    currency_code: str | None = None
    lot_code: str | None = None
    note: str | None = None


class ScanIssueBody(_Base):
    """Scan-driven issue against an open material request. The
    operator scans the material-request number (or types it) +
    optionally a lot scan to pin the issue."""

    material_request_number: str = Field(min_length=1)
    line_no: int = Field(ge=1)
    qty: Decimal = Field(gt=0)
    lot_code: str | None = None


class ScanCountBody(_Base):
    """Scan-driven stock-count line update. Operator scans the
    location + variant (or lot) and types the physical qty.
    Returns the patched line."""

    stock_count_number: str = Field(min_length=1)
    location_code: str = Field(min_length=1)
    variant_code: str = Field(min_length=1)
    counted_qty: Decimal = Field(ge=0)
    primary_uom_code: str = Field(min_length=1)
    lot_code: str | None = None


class VoiceParseBody(_Base):
    """POST body for the voice-transcript parser. ``locale`` is
    advisory — Tamil tokens are recognised unconditionally.
    ``defaults`` is the operator's pre-selected location / lot /
    destination so commands can omit them (Phase MMI-VOICE2)."""

    transcript: str = Field(min_length=1, max_length=500)
    locale: str | None = None
    defaults: dict = Field(default_factory=dict)


class VoiceProposedAction(_Base):
    """Output of the voice parser. ``action`` is the matching scan
    endpoint name (``receive`` / ``issue`` / ``count`` /
    ``issue_to_kitchen``); ``parameters`` is a partial body ready
    to be ratified by the operator + submitted to the matching
    ``/scan/*`` endpoint. ``confidence`` is a coarse 0..1 score
    from the regex matcher. ``defaults_applied`` echoes the
    subset of the caller's defaults that ended up filling
    parameters (so the UI can show 'location: BIN-A (default)')."""

    transcript: str
    action: str | None = None
    confidence: float
    parameters: dict
    needs: list[str]  # parameters the parser couldn't extract
    error: str | None = None
    defaults_applied: dict = Field(default_factory=dict)


class VoiceExecuteBody(_Base):
    """Confirmed voice action — operator reviewed the proposed
    parameters and is dispatching them. ``issue_to_kitchen``
    (Phase MMI-VOICE2) explodes the supplied dish's default
    BoM + issues components from the source location."""

    action: str = Field(pattern=r"^(receive|issue|issue_to_kitchen|count)$")
    parameters: dict


# ---------------------------------------------------------------------------
# Phase MMI-MOBILE — scan batch + idempotency
# ---------------------------------------------------------------------------


class ScanBatchItem(_Base):
    """One action in a batch upload from the mobile offline queue.

    ``idempotency_key`` must be unique per tenant; replays return
    the same response without re-executing. ``action`` is validated
    per-item inside the handler (we keep the pattern loose so an
    unknown action returns 422 *for that item* rather than blowing
    up the whole batch — the offline queue can then surface the
    bad row to the operator).
    """

    idempotency_key: str = Field(min_length=8, max_length=128)
    action: str = Field(min_length=1, max_length=32)
    parameters: dict


class ScanBatchItemResult(_Base):
    idempotency_key: str
    action: str
    status_code: int
    response: dict
    replayed: bool  # True when the response came from the cache


class ScanBatchOut(_Base):
    accepted: int
    replayed: int
    failed: int
    results: list[ScanBatchItemResult]
