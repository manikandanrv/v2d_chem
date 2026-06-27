from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class ProductIn(_Base):
    code: str = Field(min_length=1, max_length=64)
    name: str
    # Phase MMI-BIZTYPE — verticalized: textile (YARN/FABRIC/…),
    # fishnet (TWINE/NETTING/ROPE), kitchen (INGREDIENT/DISH/BEVERAGE).
    type: str = Field(
        pattern=r"^(RAW|YARN|FABRIC|ACCESSORY|CHEMICAL|FG|GARMENT"
        r"|TWINE|NETTING|ROPE|INGREDIENT|DISH|BEVERAGE)$"
    )
    base_uom_id: UUID
    lifecycle: str = "DRAFT"
    planning_strategy: str = Field(default="MTO", pattern=r"^(MTO|MTS|ETO|ATO)$")
    # Phase MMI-BIZTYPE — links the product to an item category; its
    # ``industry_domain`` is what the ``?domain=`` filter matches on.
    category_id: UUID | None = None
    # Tally-lite Phase 0
    stock_group_id: UUID | None = None
    hsn_sac_code_id: UUID | None = None
    # Phase "Items" — classification flags. Multi-classification
    # is allowed (e.g. Twine = sales + raw). When omitted on create
    # the service auto-seeds from ``type`` so legacy callers behave
    # the same as before.
    usable_as_sales: bool | None = None
    usable_as_raw_material: bool | None = None
    usable_as_wastage: bool | None = None
    # V2D-CHM — chemical physical-property master (all optional).
    chemical_class: str | None = None
    specific_gravity: Decimal | None = None
    viscosity_target_cps: int | None = None
    ph_target_min: Decimal | None = None
    ph_target_max: Decimal | None = None


class ProductOut(ProductIn):
    id: UUID
    is_active: bool = True
    usable_as_sales: bool = False
    usable_as_raw_material: bool = False
    usable_as_wastage: bool = False


class ProductAttributeIn(_Base):
    product_id: UUID
    code: str
    name: str
    data_type: str = Field(pattern=r"^(STRING|NUMBER|BOOL|ENUM)$")
    enum_values: list = []
    is_required: bool = False


class ProductAttributeOut(ProductAttributeIn):
    id: UUID


class ProductVariantIn(_Base):
    product_id: UUID
    code: str
    name: str
    planning_strategy_override: str | None = Field(default=None, pattern=r"^(MTO|MTS|ETO|ATO)$")
    min_order_qty: Decimal | None = None
    lot_multiple: Decimal | None = None
    safety_stock: Decimal | None = None
    lead_time_days: int | None = None
    base_uom_id: UUID
    weight_uom_id: UUID | None = None
    length_uom_id: UUID | None = None
    pack_uom_id: UUID | None = None
    gsm: Decimal | None = None
    width_cm: Decimal | None = None
    lifecycle: str = "DRAFT"


class ProductVariantOut(ProductVariantIn):
    id: UUID
    is_active: bool = True


class ProductAttributeValueIn(_Base):
    product_variant_id: UUID
    attribute_id: UUID
    value_text: str | None = None
    value_number: Decimal | None = None
    value_bool: bool | None = None


class ProductAttributeValueOut(ProductAttributeValueIn):
    id: UUID


class CustomerArticleLinkIn(_Base):
    customer_id: UUID
    product_variant_id: UUID
    customer_article: str
    customer_color: str | None = None
    notes: str | None = None


class CustomerArticleLinkOut(CustomerArticleLinkIn):
    id: UUID


class RoutingIn(_Base):
    code: str
    name: str
    product_id: UUID
    product_variant_id: UUID | None = None
    selector: dict = {}
    is_default: bool = False


class RoutingOut(RoutingIn):
    id: UUID
    is_active: bool = True


class RoutingOperationIn(_Base):
    routing_id: UUID
    sequence: int
    code: str
    name: str
    work_center_id: UUID | None = None
    # Phase Tally-lite P3 (S1) — pattern mirrors PROCESS_FAMILIES.
    process_family: str = Field(
        pattern=r"^(SPINNING|KNITTING|WEAVING|DYEING|FINISHING|"
                r"CUTTING|SEWING|PRESSING|EMBROIDERY|PRINTING|"
                r"WASHING|PACKING|SHIPPING|"
                r"SPIN|KNIT|WEAVE|DYE|FINISH|CUT|SEW|PRESS|PACK|"
                r"EMBROID|PRINT|WASH|SHIP|"
                r"QC|OTHER)$"
    )
    setup_minutes: Decimal = Decimal("0")
    run_minutes_per_uom: Decimal = Decimal("0")
    parameters: dict = {}
    qc_required: bool = False
    recipe_id: UUID | None = None


class RoutingOperationOut(RoutingOperationIn):
    id: UUID


class BomIn(_Base):
    code: str
    name: str
    product_id: UUID
    product_variant_id: UUID | None = None
    selector: dict = {}
    output_qty: Decimal = Decimal("1")
    is_default: bool = False


class BomOut(BomIn):
    id: UUID
    is_active: bool = True


class BomLineIn(_Base):
    bom_id: UUID
    sequence: int
    component_variant_id: UUID
    qty: Decimal
    uom_id: UUID
    scrap_pct: Decimal = Decimal("0")
    operation_sequence: int | None = None


class BomLineOut(BomLineIn):
    id: UUID


# ---------------------------------------------------------------------------
# Phase 1k: Style Master
# ---------------------------------------------------------------------------


class StyleSecondaryKeyIn(_Base):
    code: str
    name: str
    sequence: int
    is_required: bool = False
    column_name: str = Field(pattern=r"^(season|brand|garment_type|fabric_type|gender|age_group|fit|collection|style_number)$")


class StyleSecondaryKeyOut(StyleSecondaryKeyIn):
    id: UUID


class StyleIn(_Base):
    style_number: str
    name: str
    product_id: UUID | None = None  # optional; service auto-creates if missing
    season: str | None = None
    brand: str | None = None
    garment_type: str | None = None
    fabric_type: str | None = None
    gender: str | None = None
    age_group: str | None = None
    fit: str | None = None
    collection: str | None = None
    customer_id: UUID | None = None
    lifecycle: str = "DRAFT"
    notes: str | None = None
    base_uom_code: str | None = None  # used when service auto-creates the Product
    planning_strategy_override: str | None = Field(default=None, pattern=r"^(MTO|MTS|ETO|ATO)$")


class StyleOut(_Base):
    id: UUID
    style_number: str
    name: str
    product_id: UUID
    season: str | None
    brand: str | None
    garment_type: str | None
    fabric_type: str | None
    gender: str | None
    age_group: str | None
    fit: str | None
    collection: str | None
    customer_id: UUID | None
    lifecycle: str
    notes: str | None
    planning_strategy_override: str | None


class StyleAxisIn(_Base):
    style_id: UUID
    kind: str = Field(pattern=r"^(COLOR|SIZE|FIT|LENGTH|CUSTOM)$")
    code: str
    name: str
    sequence: int = 0


class StyleAxisOut(StyleAxisIn):
    id: UUID


class StyleAxisValueIn(_Base):
    style_axis_id: UUID
    code: str
    name: str
    sequence: int = 0
    extra: dict = {}


class StyleAxisValueOut(StyleAxisValueIn):
    id: UUID


class ConsumptionRuleIn(_Base):
    style_id: UUID
    component_variant_id: UUID
    axis_predicate: dict = {}
    qty_per_garment: Decimal
    uom_id: UUID
    scrap_pct: Decimal = Decimal("0")
    notes: str | None = None


class ConsumptionRuleOut(ConsumptionRuleIn):
    id: UUID


class StyleSkuOut(_Base):
    id: UUID
    style_id: UUID
    product_variant_id: UUID
    axis_values: dict
    axis_values_key: str


class ExplodeStyleResult(BaseModel):
    style_id: UUID
    created_variants: int
    created_skus: int
    sku_ids: list[UUID]


class ResolveConsumptionIn(_Base):
    axis_values: dict = {}
    qty: Decimal


class ResolveConsumptionLine(BaseModel):
    component_variant_id: UUID
    qty: Decimal
    uom_id: UUID
    rule_id: UUID
    axis_predicate: dict


class ResolveConsumptionOut(BaseModel):
    style_id: UUID
    axis_values: dict
    qty: Decimal
    lines: list[ResolveConsumptionLine]


class GenerateBomIn(_Base):
    code: str
    name: str
    axis_values: dict = {}
    is_default: bool = False


class GenerateBomOut(BaseModel):
    bom_id: UUID
    code: str
    line_count: int


# ---------------------------------------------------------------------------
# Phase 2b: Advanced PDM (spec sheets + recipes)
# ---------------------------------------------------------------------------


class SpecSheetIn(_Base):
    code: str
    name: str
    kind: str = Field(pattern=r"^(POM|MEASUREMENT|CONSTRUCTION|PACKAGING|FABRIC_SPEC|RECIPE_REF|OTHER)$")
    product_id: UUID | None = None
    product_variant_id: UUID | None = None
    style_id: UUID | None = None
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|ACTIVE|ARCHIVED)$")
    notes: str | None = None


class SpecSheetOut(SpecSheetIn):
    id: UUID
    current_version_id: UUID | None = None


class SpecVersionIn(_Base):
    spec_sheet_id: UUID
    content: dict = {}
    change_note: str | None = None


class SpecVersionOut(_Base):
    id: UUID
    spec_sheet_id: UUID
    version_no: int
    status: str
    content: dict
    change_note: str | None
    approved_by_user_id: UUID | None


class ApproveSpecVersionIn(_Base):
    spec_version_id: UUID


class ApproveSpecVersionOut(BaseModel):
    spec_version_id: UUID
    spec_sheet_id: UUID
    version_no: int
    superseded_version_ids: list[UUID]


class RecipeIn(_Base):
    code: str
    name: str
    kind: str = Field(pattern=r"^(DYEING|FINISHING|PRINTING|WASHING|SOFTENING|MERCERIZING|COOKING|OTHER)$")
    product_id: UUID | None = None
    product_variant_id: UUID | None = None
    selector: dict = {}
    parameters: dict = {}
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|ACTIVE|ARCHIVED)$")
    is_default: bool = False


class RecipeOut(RecipeIn):
    id: UUID


class RecipeStepIn(_Base):
    recipe_id: UUID
    sequence: int
    code: str
    name: str
    work_center_id: UUID | None = None
    duration_minutes: Decimal = Decimal("0")
    temperature_c: Decimal | None = None
    parameters: dict = {}
    component_variant_id: UUID | None = None
    qty_per_unit: Decimal | None = None
    uom_id: UUID | None = None


class RecipeStepOut(RecipeStepIn):
    id: UUID


class ResolveRecipeIn(_Base):
    product_variant_id: UUID
    kind: str
    context: dict = {}


class ResolveResultOut(BaseModel):
    id: UUID
    code: str
    name: str
    kind: str
    matched_priority: int
    matched_keys: int


# ---------------------------------------------------------------------------
# Phase 3l.1 — Routing template library
# ---------------------------------------------------------------------------


class RoutingTemplateIn(_Base):
    code: str
    name: str
    garment_type: str | None = None
    notes: str | None = None


class RoutingTemplateOut(RoutingTemplateIn):
    id: UUID
    is_active: bool = True


class RoutingTemplateStepIn(_Base):
    routing_template_id: UUID
    sequence: int
    code: str
    name: str
    process_family: str
    default_setup_minutes: Decimal = Decimal("0")
    default_run_minutes_per_uom: Decimal = Decimal("0")
    qc_required: bool = False
    notes: str | None = None


class RoutingTemplateStepOut(RoutingTemplateStepIn):
    id: UUID


class CloneRoutingFromTemplateIn(_Base):
    """Phase 3l.1 — instantiate a ``RoutingTemplate`` into a real
    ``Routing`` row + per-step ``RoutingOperation`` rows for the
    target product/variant. Each template step's
    ``process_family`` is resolved against the tenant's
    ``WorkCenter`` table; missing families short-circuit with a
    409 listing the unmatched families so the planner can create
    the work-centre and retry.
    """

    template_id: UUID
    product_id: UUID
    product_variant_id: UUID | None = None
    code: str
    name: str
    is_default: bool = False


class CloneRoutingFromTemplateOut(BaseModel):
    routing_id: UUID
    routing_code: str
    operations_created: int
    unmatched_process_families: list[str] = []


# ---------------------------------------------------------------------------
# C-pre — recursive BOM explode + where-used
# ---------------------------------------------------------------------------


class BomExplodeQueryIn(_Base):
    qty: Decimal = Decimal("1")
    max_depth: int = 6


class BomExplodeLine(BaseModel):
    sequence: int
    component_variant_id: UUID
    variant_code: str | None
    variant_name: str | None
    qty: Decimal
    qty_extended: Decimal
    uom_id: UUID
    uom_code: str | None
    scrap_pct: Decimal
    operation_sequence: int | None
    sub_bom: "BomExplodeNode | None" = None


class BomExplodeNode(BaseModel):
    bom_id: UUID
    code: str
    name: str
    product_variant_id: UUID | None
    output_qty: Decimal
    requested_qty: Decimal
    depth: int
    lines: list[BomExplodeLine]


BomExplodeLine.model_rebuild()


class BomWhereUsedRow(BaseModel):
    bom_id: UUID
    bom_code: str
    bom_name: str
    product_variant_id: UUID | None
    parent_variant_code: str | None
    parent_variant_name: str | None
    is_default: bool
    is_active: bool
    line_id: UUID
    sequence: int
    qty: Decimal
    uom_id: UUID
    scrap_pct: Decimal
    operation_sequence: int | None


class BomWhereUsedOut(BaseModel):
    component_variant_id: UUID
    row_count: int
    rows: list[BomWhereUsedRow]


# ============================================================
# Tally-lite Phase 0 — stock catalogue schemas
# ============================================================


class StockGroupIn(_Base):
    code: str
    name: str
    parent_stock_group_id: UUID | None = None
    is_active: bool = True


class StockGroupOut(StockGroupIn):
    id: UUID


class HsnSacCodeIn(_Base):
    code: str
    name: str
    kind: str = Field(pattern=r"^(HSN|SAC)$")
    default_gst_rate_id: UUID | None = None
    is_active: bool = True


class HsnSacCodeOut(HsnSacCodeIn):
    id: UUID


# V2D-MMI · MI-1 — material ↔ supplier M:N
class MaterialSupplierIn(_Base):
    product_variant_id: UUID
    supplier_id: UUID
    supplier_part_number: str | None = None
    last_unit_price: Decimal | None = None
    currency: str = "INR"
    lead_time_days: int | None = None
    is_preferred: bool = False
    notes: str | None = None


class MaterialSupplierOut(MaterialSupplierIn):
    id: UUID
