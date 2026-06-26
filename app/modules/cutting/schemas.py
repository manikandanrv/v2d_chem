"""V2D-PPQ · Cutting room — Pydantic schemas (CR3)."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


# ---- Marker -------------------------------------------------------------


class MarkerIn(_Base):
    code: str
    name: str
    style_id: UUID | None = None
    width_cm: Decimal
    length_cm: Decimal
    pattern_area_sqcm: Decimal | None = None
    efficiency_pct: Decimal | None = None
    file_url: str | None = None
    is_active: bool = True


class MarkerOut(MarkerIn):
    id: UUID


class MarkerSizeIn(_Base):
    marker_id: UUID
    size_code: str
    qty_per_lay: int
    panel_code: str | None = None


class MarkerSizeOut(MarkerSizeIn):
    id: UUID


# ---- CutOrder -----------------------------------------------------------


class CutOrderPlanIn(_Base):
    """Body for POST /cutting/orders — creates a PLANNED CutOrder.
    ``issued_length_m`` is auto-derived from layers × marker length
    when omitted; pass an explicit value to override."""

    number: str
    marker_id: UUID
    plan_layers: int = Field(gt=0)
    fabric_lot_id: UUID
    fabric_location_id: UUID
    primary_uom_id: UUID
    production_order_id: UUID | None = None
    sales_order_id: UUID | None = None
    issued_length_m: Decimal | None = None
    notes: str | None = None


class CutOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    number: str
    production_order_id: UUID | None
    sales_order_id: UUID | None
    marker_id: UUID
    plan_layers: int
    actual_layers: int | None
    fabric_lot_id: UUID
    fabric_location_id: UUID
    primary_uom_id: UUID
    issued_length_m: Decimal | None
    actual_length_m: Decimal | None
    utilisation_pct: Decimal | None
    status: str
    cut_at: datetime | None
    notes: str | None


class CutOrderLayIn(_Base):
    actual_layers: int = Field(gt=0)
    actual_length_m: Decimal


class CutOrderLayOut(BaseModel):
    cut_order_id: UUID
    status: str
    consume_txn_id: UUID
    actual_layers: int
    actual_length_m: Decimal


class CutOrderCutOut(BaseModel):
    cut_order_id: UUID
    status: str
    bundles_created: int
    total_pieces: int
    utilisation_pct: Decimal | None


class CutOrderCloseOut(BaseModel):
    cut_order_id: UUID
    status: str


# ---- Bundle -------------------------------------------------------------


class BundleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    cut_order_id: UUID
    bundle_no: str
    size_code: str
    panel_code: str | None
    color_code: str | None
    qty_pieces: int
    ticket_url: str | None
    status: str


# ---- RecutRequest -------------------------------------------------------


class RecutRequestIn(_Base):
    cut_order_id: UUID
    bundle_id: UUID | None = None
    size_code: str
    panel_code: str | None = None
    qty_pieces: int = Field(gt=0)
    reason: str | None = None


class RecutRequestOut(RecutRequestIn):
    id: UUID
    status: str
    fulfilled_bundle_id: UUID | None
