"""Phase 1b: Product & PDM (minimal).

Schema: master

Datatex NOW emphasizes one-to-many transformation and complex variability;
the model below uses Product (family) -> ProductVariant (sellable/produceable
unit) with attributes captured as ``ProductAttribute`` definitions and per-
variant ``ProductAttributeValue`` rows. This keeps SQL filterable for
attribute-driven planning and costing without locking the schema.
"""

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


# Phase MMI-BIZTYPE — the original tuple is textile-centric; the
# trailing values verticalize the catalog for fishnet/twine plants
# (TWINE/NETTING/ROPE) and kitchens (INGREDIENT/DISH/BEVERAGE). The
# enum is additive — every legacy value is retained. The business
# *domain* of a product is derived from its linked item category
# (``Product.category_id`` → ``inventory.item_category.industry_domain``),
# not from this hint enum (see ``app.modules.master.biztype``).
PRODUCT_TYPES = (
    "RAW", "YARN", "FABRIC", "ACCESSORY", "CHEMICAL", "FG", "GARMENT",
    "TWINE", "NETTING", "ROPE",
    "INGREDIENT", "DISH", "BEVERAGE",
)
LIFECYCLE_STATES = ("DRAFT", "SAMPLED", "APPROVED", "ACTIVE", "OBSOLETE")
ATTR_DATA_TYPES = ("STRING", "NUMBER", "BOOL", "ENUM")
STYLE_AXIS_KINDS = ("COLOR", "SIZE", "FIT", "LENGTH", "CUSTOM")
PLANNING_STRATEGIES = ("MTO", "MTS", "ETO", "ATO")
SPEC_SHEET_KINDS = ("POM", "MEASUREMENT", "CONSTRUCTION", "PACKAGING", "FABRIC_SPEC", "RECIPE_REF", "OTHER")
SPEC_SHEET_STATES = ("DRAFT", "ACTIVE", "ARCHIVED")
SPEC_VERSION_STATES = ("DRAFT", "APPROVED", "SUPERSEDED")
RECIPE_KINDS = (
    "DYEING", "FINISHING", "PRINTING", "WASHING", "SOFTENING",
    "MERCERIZING", "OTHER",
    # Phase MMI-BIZTYPE — kitchen prep / cooking recipes.
    "COOKING",
)
RECIPE_STATES = ("DRAFT", "ACTIVE", "ARCHIVED")

# Phase MMI-SRM — "Primary used at" department tag carried on a
# Product. Orthogonal to the item *category* (``Type of Items`` on the
# stock sheet): the category says *what kind* of thing it is
# (Grocery / Consumable / LPG), the usage area says *which department
# consumes it* (kitchen line, cleaning, the shrine/pooja, distribution
# counter, or general/everywhere). Kept as a free string column rather
# than a hard enum so a tenant can add its own department without a
# migration; these are the canonical values the SRM kitchen sheet uses.
USAGE_AREAS = (
    "KITCHEN", "CLEANING", "SHRINE", "DISTRIBUTION", "POOJA", "GENERAL",
)


class Product(Base, TenantMixin, TimestampMixin):
    """Product family. Sellable/produceable units are :class:`ProductVariant`."""

    __tablename__ = "product"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_product_code"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = mapped_column(SAEnum(*PRODUCT_TYPES, name="product_type"), nullable=False)
    base_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    lifecycle: Mapped[str] = mapped_column(
        SAEnum(*LIFECYCLE_STATES, name="lifecycle_state"), default="DRAFT", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    planning_strategy: Mapped[str] = mapped_column(
        SAEnum(*PLANNING_STRATEGIES, name="planning_strategy"), default="MTO", nullable=False
    )
    # Tally-lite Phase 0 — optional FKs that wire the product into the
    # Tally-style stock-group hierarchy and the GST/HSN/SAC catalogue.
    stock_group_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.stock_group.id", ondelete="SET NULL")
    )
    hsn_sac_code_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.hsn_sac_code.id", ondelete="SET NULL")
    )
    # Phase "Items" — classification flags. Drive which ERP flow an
    # item appears in. Multi-classification is allowed (e.g. Twine =
    # sales + raw_material). The legacy ``type`` enum is kept as a
    # hint; the flags are the authoritative source.
    usable_as_sales: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    usable_as_raw_material: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    usable_as_wastage: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Phase MMI-BIZTYPE — the product's business *domain*
    # (textile / fishnet / kitchen / common) is derived from this
    # category's ``industry_domain``. Nullable: legacy products + the
    # ``?domain=`` filter treats an unset category as ``common`` so
    # nothing disappears for tenants created before this phase.
    category_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.item_category.id", ondelete="SET NULL"),
    )
    # Phase MMI-SRM — "Track Yes/No" from the stock sheet. ``False``
    # means the item is cataloged (so it shows on the stock list and
    # carries an estimate) but its on-hand isn't actively reconciled —
    # the kitchen eyeballs it rather than counting it. Defaults True so
    # every existing item keeps being tracked.
    is_tracked: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Phase MMI-SRM — "Primary used at" department. See ``USAGE_AREAS``;
    # nullable because most pre-SRM items have no department tag.
    usage_area: Mapped[str | None] = mapped_column(String(32))
    # V2D-CHM (Phase C0) — chemical physical-property master. Treats a
    # specialty-chemical item as a chemical entity with dynamic physical
    # properties (AI-version gap doc): drives the volumetric↔weight (SG)
    # conversion engine, QC spec anchoring and SDS/TDS metadata. All
    # nullable so non-chemical items are unaffected.
    chemical_class: Mapped[str | None] = mapped_column(String(100))
    specific_gravity: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    viscosity_target_cps: Mapped[int | None] = mapped_column(Integer)
    ph_target_min: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    ph_target_max: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))


class ProductAttribute(Base, TenantMixin, TimestampMixin):
    """Attribute *definition* available to a product. Values live on variants."""

    __tablename__ = "product_attribute"
    __table_args__ = (
        UniqueConstraint("tenant_id", "product_id", "code", name="uq_master_prod_attr_code"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    data_type: Mapped[str] = mapped_column(SAEnum(*ATTR_DATA_TYPES, name="attr_data_type"), nullable=False)
    enum_values: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ProductVariant(Base, TenantMixin, TimestampMixin):
    """A specific manufactured/sellable item within a product family."""

    __tablename__ = "product_variant"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_product_variant_code"),
        Index("ix_master_pv_product", "tenant_id", "product_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(96), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    base_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    weight_uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL")
    )
    length_uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL")
    )
    # MMI-PACKUOM — composite/pack unit (e.g. BAG) the on-hand balance is
    # decomposed into for display ("N bags + M kg loose"). Stock is still
    # stored canonically in ``base_uom_id``; the base-per-pack factor lives
    # in ``core.uom_conversion``.
    pack_uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL")
    )
    gsm: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    width_cm: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    lifecycle: Mapped[str] = mapped_column(
        SAEnum(*LIFECYCLE_STATES, name="lifecycle_state", create_type=False),
        default="DRAFT",
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    planning_strategy_override: Mapped[str | None] = mapped_column(
        SAEnum(*PLANNING_STRATEGIES, name="planning_strategy", create_type=False)
    )
    # Phase 2c.5 lot sizing + safety stock + lead time
    min_order_qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    lot_multiple: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    safety_stock: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    lead_time_days: Mapped[int | None] = mapped_column(Integer)


class ProductAttributeValue(Base, TenantMixin):
    __tablename__ = "product_attribute_value"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "product_variant_id",
            "attribute_id",
            name="uq_master_pav_unique",
        ),
        Index("ix_master_pav_attr", "tenant_id", "attribute_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="CASCADE"),
        nullable=False,
    )
    attribute_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_attribute.id", ondelete="CASCADE"),
        nullable=False,
    )
    value_text: Mapped[str | None] = mapped_column(String(400))
    value_number: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    value_bool: Mapped[bool | None] = mapped_column(Boolean)


class CustomerArticleLink(Base, TenantMixin, TimestampMixin):
    __tablename__ = "customer_article_link"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "customer_id", "customer_article", name="uq_master_cust_article"
        ),
        Index("ix_master_cal_variant", "tenant_id", "product_variant_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="CASCADE"), nullable=False
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="CASCADE"),
        nullable=False,
    )
    customer_article: Mapped[str] = mapped_column(String(96), nullable=False)
    customer_color: Mapped[str | None] = mapped_column(String(96))
    notes: Mapped[str | None] = mapped_column(String(400))


class Routing(Base, TenantMixin, TimestampMixin):
    """Process route header. A routing is a list of operations executed in
    sequence to produce ``product_variant_id`` (or any variant of
    ``product_id`` if ``product_variant_id`` is NULL)."""

    __tablename__ = "routing"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_routing_code"),
        Index("ix_master_routing_target", "tenant_id", "product_id", "product_variant_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product.id", ondelete="CASCADE"), nullable=False
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="CASCADE")
    )
    selector: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class RoutingOperation(Base, TenantMixin, TimestampMixin):
    __tablename__ = "routing_operation"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "routing_id", "sequence", name="uq_master_routing_op_seq"
        ),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    routing_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.routing.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    work_center_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL")
    )
    process_family: Mapped[str] = mapped_column(
        SAEnum(
            "SPINNING", "KNITTING", "WEAVING", "DYEING", "FINISHING",
            "CUTTING", "SEWING", "PRESSING", "EMBROIDERY", "PRINTING",
            "WASHING", "PACKING", "SHIPPING",
            "SPIN", "KNIT", "WEAVE", "DYE", "FINISH",
            "CUT", "SEW", "PRESS", "PACK",
            "EMBROID", "PRINT", "WASH", "SHIP",
            "QC", "OTHER",
            name="process_family", create_type=False,
        ),
        nullable=False,
    )
    setup_minutes: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"), nullable=False)
    run_minutes_per_uom: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=Decimal("0"), nullable=False)
    parameters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    qc_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    recipe_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.recipe.id", ondelete="SET NULL")
    )


class Bom(Base, TenantMixin, TimestampMixin):
    """Bill of materials header. Optional variant-level binding allows
    rule-based BOM selection (e.g., specific shade variants pull a different
    BOM than the default)."""

    __tablename__ = "bom"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_bom_code"),
        Index("ix_master_bom_target", "tenant_id", "product_id", "product_variant_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product.id", ondelete="CASCADE"), nullable=False
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="CASCADE")
    )
    selector: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    output_qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("1"), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class StyleSecondaryKey(Base, TenantMixin, TimestampMixin):
    """Tenant-configurable catalog of the up-to-9 secondary keys that a
    Style row carries. Datatex NOW lets retailers tailor the keying
    convention (Season/Brand/Garment/Fabric/...); this table stores their
    chosen names + ordering. The actual values live as columns on
    :class:`Style`."""

    __tablename__ = "style_secondary_key"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_style_skey_code"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    column_name: Mapped[str] = mapped_column(String(32), nullable=False)


class Style(Base, TenantMixin, TimestampMixin):
    """Apparel style header. The matrix of color/size/... lives in
    :class:`StyleAxis` + :class:`StyleAxisValue`; the materialized cells in
    :class:`StyleSku`. A Style is bound to a ``Product`` (type=GARMENT) so
    the existing variant/BOM/routing/inventory plumbing applies unchanged."""

    __tablename__ = "style"
    __table_args__ = (
        UniqueConstraint("tenant_id", "style_number", name="uq_master_style_number"),
        Index("ix_master_style_product", "tenant_id", "product_id"),
        Index("ix_master_style_season_garment", "tenant_id", "season", "garment_type"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    style_number: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product.id", ondelete="CASCADE"), nullable=False
    )
    season: Mapped[str | None] = mapped_column(String(32))
    brand: Mapped[str | None] = mapped_column(String(64))
    garment_type: Mapped[str | None] = mapped_column(String(64))
    fabric_type: Mapped[str | None] = mapped_column(String(64))
    gender: Mapped[str | None] = mapped_column(String(16))
    age_group: Mapped[str | None] = mapped_column(String(16))
    fit: Mapped[str | None] = mapped_column(String(32))
    collection: Mapped[str | None] = mapped_column(String(64))
    customer_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.customer.id", ondelete="SET NULL")
    )
    lifecycle: Mapped[str] = mapped_column(
        SAEnum(*LIFECYCLE_STATES, name="lifecycle_state", create_type=False),
        default="DRAFT",
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(String(1000))
    planning_strategy_override: Mapped[str | None] = mapped_column(
        SAEnum(*PLANNING_STRATEGIES, name="planning_strategy", create_type=False)
    )


class StyleAxis(Base, TenantMixin, TimestampMixin):
    """A variability dimension on a Style (COLOR / SIZE / FIT / LENGTH /
    CUSTOM). The Cartesian product of axis values defines the SKU matrix."""

    __tablename__ = "style_axis"
    __table_args__ = (
        UniqueConstraint("tenant_id", "style_id", "code", name="uq_master_style_axis_code"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    style_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.style.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(SAEnum(*STYLE_AXIS_KINDS, name="style_axis_kind"), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class StyleAxisValue(Base, TenantMixin):
    __tablename__ = "style_axis_value"
    __table_args__ = (
        UniqueConstraint("tenant_id", "style_axis_id", "code", name="uq_master_style_axis_value_code"),
        Index("ix_master_style_axis_value_axis", "tenant_id", "style_axis_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    style_axis_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.style_axis.id", ondelete="CASCADE"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    extra: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class StyleSku(Base, TenantMixin, TimestampMixin):
    """A materialized cell of the Style x axis matrix. Each row binds a
    ``ProductVariant`` to the (style, axis-values) combination so existing
    Sales/Inventory/Production code uses variant FKs without caring about
    the Style abstraction."""

    __tablename__ = "style_sku"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "style_id", "axis_values_key", name="uq_master_style_sku_axes"
        ),
        Index("ix_master_style_sku_variant", "tenant_id", "product_variant_id"),
        Index("ix_master_style_sku_style", "tenant_id", "style_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    style_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.style.id", ondelete="CASCADE"), nullable=False
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    axis_values: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    axis_values_key: Mapped[str] = mapped_column(String(400), nullable=False)


class ConsumptionRule(Base, TenantMixin, TimestampMixin):
    """Per-style component consumption. ``axis_predicate`` is a JSON
    sub-key match: ``{}`` matches every cell, ``{SIZE: "L"}`` matches only
    L-sized SKUs. When multiple rules target the same component, the most
    specific predicate wins (longest matching key set)."""

    __tablename__ = "consumption_rule"
    __table_args__ = (
        Index("ix_master_consumption_style", "tenant_id", "style_id"),
        Index("ix_master_consumption_component", "tenant_id", "component_variant_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    style_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.style.id", ondelete="CASCADE"), nullable=False
    )
    component_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    axis_predicate: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    qty_per_garment: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    scrap_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


class BomLine(Base, TenantMixin):
    __tablename__ = "bom_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "bom_id", "sequence", name="uq_master_bom_line_seq"),
        Index("ix_master_bom_line_component", "tenant_id", "component_variant_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    bom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.bom.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    component_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    scrap_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), default=Decimal("0"), nullable=False
    )
    operation_sequence: Mapped[int | None] = mapped_column(Integer)


# ---------------------------------------------------------------------------
# Phase 2b: Advanced PDM (spec sheets + recipes)
# ---------------------------------------------------------------------------


class SpecSheet(Base, TenantMixin, TimestampMixin):
    """Technical spec sheet header. The actual content (POM table,
    construction notes, packaging, etc.) lives on versioned
    ``SpecVersion`` rows so a sheet can be amended without losing the
    APPROVED snapshot used by an in-flight production order."""

    __tablename__ = "spec_sheet"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_spec_sheet_code"),
        Index("ix_master_spec_sheet_product", "tenant_id", "product_id"),
        Index("ix_master_spec_sheet_style", "tenant_id", "style_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    kind: Mapped[str] = mapped_column(SAEnum(*SPEC_SHEET_KINDS, name="spec_sheet_kind"), nullable=False)
    product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product.id", ondelete="SET NULL")
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    style_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.style.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(SAEnum(*SPEC_SHEET_STATES, name="spec_sheet_status"), default="DRAFT", nullable=False)
    current_version_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    notes: Mapped[str | None] = mapped_column(String(1000))


class SpecVersion(Base, TenantMixin, TimestampMixin):
    __tablename__ = "spec_version"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "spec_sheet_id", "version_no", name="uq_master_spec_version_no"
        ),
        Index("ix_master_spec_version_sheet", "tenant_id", "spec_sheet_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    spec_sheet_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.spec_sheet.id", ondelete="CASCADE"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*SPEC_VERSION_STATES, name="spec_version_status"), default="DRAFT", nullable=False)
    content: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    change_note: Mapped[str | None] = mapped_column(String(1000))
    approved_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )


class Recipe(Base, TenantMixin, TimestampMixin):
    """Process spec sheet for transforming inputs into a finished output:
    dyeing, finishing, printing, washing, etc. Steps are kept in
    :class:`RecipeStep` so the same parameter cassette pattern as a
    routing applies."""

    __tablename__ = "recipe"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_recipe_code"),
        Index("ix_master_recipe_kind", "tenant_id", "kind"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    kind: Mapped[str] = mapped_column(SAEnum(*RECIPE_KINDS, name="recipe_kind"), nullable=False)
    product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product.id", ondelete="SET NULL")
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    selector: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    parameters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*RECIPE_STATES, name="recipe_status"), default="DRAFT", nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class RecipeStep(Base, TenantMixin):
    __tablename__ = "recipe_step"
    __table_args__ = (
        UniqueConstraint("tenant_id", "recipe_id", "sequence", name="uq_master_recipe_step_seq"),
        Index("ix_master_recipe_step_recipe", "tenant_id", "recipe_id"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    recipe_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.recipe.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    work_center_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL")
    )
    duration_minutes: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"), nullable=False)
    temperature_c: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    parameters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    component_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="SET NULL"),
    )
    qty_per_unit: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL")
    )


# ---------------------------------------------------------------------------
# Phase 3l.1 — Routing template library
# ---------------------------------------------------------------------------


class RoutingTemplate(Base, TenantMixin, TimestampMixin):
    """Phase 3l.1 preset routing chain — TEE / SHIRT / TROUSER /
    DENIM / SAREE / WOVEN / KNITTED. Cloning a template into a real
    Routing for a product/variant resolves each step's
    ``process_family`` to the tenant's matching ``work_center`` so
    the planner doesn't have to wire every step by hand for each new
    style."""

    __tablename__ = "routing_template"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_routing_template_code"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    garment_type: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str | None] = mapped_column(String(1000))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class RoutingTemplateStep(Base, TenantMixin):
    """One step inside a ``RoutingTemplate``. ``process_family`` is the
    join key when the template is materialised into a routing — the
    cloner picks the first ``WorkCenter`` whose ``process_family``
    matches. ``default_run_minutes_per_uom`` is copied verbatim onto
    the new ``RoutingOperation``; planners can tweak it per-routing
    afterwards."""

    __tablename__ = "routing_template_step"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "routing_template_id",
            "sequence",
            name="uq_master_routing_template_step_seq",
        ),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    routing_template_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.routing_template.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    process_family: Mapped[str] = mapped_column(String(32), nullable=False)
    default_setup_minutes: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"), nullable=False)
    default_run_minutes_per_uom: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("0"), nullable=False)
    qc_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


# ============================================================
# Tally-lite Phase 0 — V2D-MMI stock catalogue masters
# ============================================================
# See ``docs/design/tally_lite_integration.md`` §3 for the Tally→V2D
# mapping. StockGroup brings hierarchy to the product master (Tally
# accountants expect *Raw materials → Yarn → 30s cotton* trees);
# HsnSacCode brings the GST classification table that Indian
# accountants drive every invoice from.


HSN_SAC_KINDS = ("HSN", "SAC")


class StockGroup(Base, TenantMixin, TimestampMixin):
    """Tally stock-group — a hierarchy node above ``product``. Used
    by stock-summary reports. Optional on ``product.stock_group_id``;
    products without a group sit at the root of the tree."""

    __tablename__ = "stock_group"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_stock_group_code"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    parent_stock_group_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.stock_group.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class HsnSacCode(Base, TenantMixin, TimestampMixin):
    """Tally HSN/SAC code master. ``HSN`` codes classify goods (used
    on Sales/Purchase of stock items); ``SAC`` codes classify services
    (used on accounting-mode invoices). ``default_gst_rate_id`` is
    the rate picked up automatically by a voucher when the line's
    product carries this code."""

    __tablename__ = "hsn_sac_code"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_master_hsn_sac_code_code"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(SAEnum(*HSN_SAC_KINDS, name="hsn_sac_kind"), nullable=False)
    default_gst_rate_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.gst_tax_rate.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


# V2D-MMI · MI-1 — supplier ↔ material M:N.
#
# Same material can come from many suppliers; same supplier can
# supply many materials. The row captures the operator's curated
# relationship: preferred supplier, last quoted price, lead time.
# Buyers consult this at PO creation time. Lot still records the
# actual supplier of a specific delivery (the truth of "this batch
# came from X"); this table captures "we can buy this from X".


class MaterialSupplier(Base, TenantMixin, TimestampMixin):
    __tablename__ = "material_supplier"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "product_variant_id", "supplier_id",
            name="uq_master_material_supplier",
        ),
        Index("ix_master_material_supplier_variant", "tenant_id", "product_variant_id"),
        Index("ix_master_material_supplier_supplier", "tenant_id", "supplier_id"),
        Index("ix_master_material_supplier_preferred", "tenant_id", "is_preferred"),
        {"schema": "master"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="CASCADE"),
        nullable=False,
    )
    supplier_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("partner.supplier.id", ondelete="CASCADE"),
        nullable=False,
    )
    supplier_part_number: Mapped[str | None] = mapped_column(String(120))
    last_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    is_preferred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000))
