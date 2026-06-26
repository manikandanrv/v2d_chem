from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class CostVersionIn(_Base):
    code: str
    name: str
    valid_from: date | None = None
    valid_to: date | None = None
    currency: str = "INR"
    labor_rate_per_minute: Decimal = Decimal("0")
    overhead_pct: Decimal = Decimal("0")
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|ACTIVE|ARCHIVED)$")


class CostVersionOut(CostVersionIn):
    id: UUID
    is_active: bool = True


class StdCostComponentIn(_Base):
    cost_version_id: UUID
    product_variant_id: UUID
    cost_kind: str = Field(pattern=r"^(MATERIAL|LABOR|OVERHEAD|PURCHASE_PRICE)$")
    qty_per_unit: Decimal = Decimal("1")
    rate: Decimal = Decimal("0")
    amount: Decimal = Decimal("0")
    uom_id: UUID | None = None
    notes: str | None = None


class StdCostComponentOut(StdCostComponentIn):
    id: UUID


class ActualCostComponentIn(_Base):
    production_order_id: UUID
    cost_kind: str = Field(pattern=r"^(MATERIAL|LABOR|OVERHEAD|PURCHASE_PRICE)$")
    qty: Decimal
    rate: Decimal = Decimal("0")
    amount: Decimal = Decimal("0")
    source_ref: str | None = None
    notes: str | None = None


class ActualCostComponentOut(ActualCostComponentIn):
    id: UUID


class CostVarianceOut(_Base):
    id: UUID
    production_order_id: UUID
    cost_version_id: UUID
    cost_kind: str
    std_amount: Decimal
    actual_amount: Decimal
    variance_amount: Decimal
    status: str


class RollupRequest(_Base):
    cost_version_id: UUID
    product_variant_id: UUID


class RollupResult(BaseModel):
    product_variant_id: UUID
    cost_version_id: UUID
    material: Decimal
    labor: Decimal
    overhead: Decimal
    total: Decimal


class AccumulateRequest(_Base):
    production_order_id: UUID
    cost_version_id: UUID


class AccumulateResult(BaseModel):
    production_order_id: UUID
    actuals_created: int
    material: Decimal
    labor: Decimal
    overhead: Decimal
    total: Decimal


class VarianceRequest(_Base):
    production_order_id: UUID
    cost_version_id: UUID


class VarianceResult(BaseModel):
    production_order_id: UUID
    cost_version_id: UUID
    rows: list[CostVarianceOut]
    total_std: Decimal
    total_actual: Decimal
    total_variance: Decimal


class StyleRollupRequest(_Base):
    style_id: UUID
    cost_version_id: UUID


class StyleRollupSku(BaseModel):
    style_sku_id: UUID
    product_variant_id: UUID
    axis_values: dict
    material: Decimal
    labor: Decimal
    overhead: Decimal
    total: Decimal


class StyleRollupResult(BaseModel):
    style_id: UUID
    cost_version_id: UUID
    sku_count: int
    skus: list[StyleRollupSku]
    total_material: Decimal
    total_labor: Decimal
    total_overhead: Decimal
