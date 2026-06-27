"""Phase 1c: Inventory & Logistics.

Schema: inventory

Datatex NOW notes textile inventory may be cones, rolls, pallets, meters,
batches, or containers - so Voice2Data tracks every transaction with three
quantities (primary, weight, length) plus an optional handling-unit FK.

Balances are derived: ``InventoryBalance`` is a denormalized snapshot per
``(variant, lot, location, hu_type)`` keyed for fast queries; transactions
remain the source of truth and are always replayable.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


HU_TYPES = ("CONE", "ROLL", "BEAM", "PALLET", "CARTON", "BUNDLE", "DRUM", "BAG")
LOCATION_TYPES = ("ZONE", "AISLE", "RACK", "BIN", "STAGING", "QC_HOLD", "DISPATCH")
TXN_TYPES = ("RECEIPT", "ISSUE", "TRANSFER", "ADJUST", "PRODUCE", "CONSUME", "PACK", "UNPACK")
TRACE_RELATIONS = ("PARENT_OF", "DERIVED_FROM", "PACKED_IN", "MERGED_FROM", "SPLIT_INTO")


class LocationType(Base, TenantMixin, TimestampMixin):
    __tablename__ = "location_type"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_inventory_loc_type_code"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_storage: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Location(Base, TenantMixin, TimestampMixin):
    __tablename__ = "location"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "code", name="uq_inventory_location_code"),
        Index("ix_inventory_location_path", "tenant_id", "warehouse_id", "parent_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    warehouse_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.warehouse.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL")
    )
    location_type_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location_type.id", ondelete="SET NULL")
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(
        SAEnum(*LOCATION_TYPES, name="location_kind"), default="BIN", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class HuType(Base, TenantMixin, TimestampMixin):
    """Handling-unit classification with default weight/length when packed."""

    __tablename__ = "hu_type"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_inventory_hu_type_code"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(SAEnum(*HU_TYPES, name="hu_type_code"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    default_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    default_length_m: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))


class Lot(Base, TenantMixin, TimestampMixin):
    __tablename__ = "lot"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_inventory_lot_code"),
        Index("ix_inventory_lot_variant", "tenant_id", "product_variant_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(96), nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    supplier_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="SET NULL")
    )
    supplier_batch: Mapped[str | None] = mapped_column(String(96))
    shade: Mapped[str | None] = mapped_column(String(64))
    is_quarantined: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    attributes: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # ------------------------------------------------------------------
    # V2D-CHM (Phase C0) — chemical lot controls. Nullable so textile /
    # kitchen / fishnet lots are unaffected; populated for chemical lots
    # to drive FEFO allocation, quarantine/release, expiry & retest, and
    # hazardous-storage zoning.
    # ------------------------------------------------------------------
    manufactured_at: Mapped[Date | None] = mapped_column(Date)
    expiry_date: Mapped[Date | None] = mapped_column(Date)
    retest_date: Mapped[Date | None] = mapped_column(Date)
    hazard_class: Mapped[str | None] = mapped_column(String(32))
    storage_condition: Mapped[str | None] = mapped_column(String(64))
    lot_status: Mapped[str] = mapped_column(
        SAEnum(
            "RELEASED", "QUARANTINE", "BLOCKED", "EXPIRED",
            "RETEST_DUE", "CONSUMED",
            name="inv_chem_lot_status",
        ),
        default="QUARANTINE",
        nullable=False,
        server_default="QUARANTINE",
    )


class ChemPackagingConfiguration(Base, TenantMixin, TimestampMixin):
    """V2D-CHM (Phase C0) — packaging configurations for a chemical
    product variant: the container hierarchy (tank → bulk → fill → ship
    unit) and the net/tare quantities used for bulk-to-pack and
    pack-to-pack conversion records."""

    __tablename__ = "chem_packaging_configuration"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "code", name="uq_inventory_chem_pkg_code"
        ),
        Index(
            "ix_inventory_chem_pkg_variant",
            "tenant_id", "product_variant_id",
        ),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="CASCADE"),
        nullable=False,
    )
    package_type: Mapped[str] = mapped_column(
        SAEnum(
            "TANK", "BULK", "IBC", "TOTE", "DRUM", "PAIL", "BAG",
            "BOTTLE", "CAN", "CARTON",
            name="inv_chem_package_type",
        ),
        nullable=False,
    )
    container_level: Mapped[str] = mapped_column(
        SAEnum(
            "TANK", "BULK_BATCH", "FILL_LOT", "SHIP_UNIT",
            name="inv_chem_container_level",
        ),
        default="SHIP_UNIT",
        nullable=False,
        server_default="SHIP_UNIT",
    )
    net_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    net_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.uom.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tare_kg: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    units_per_parent: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )


class ChemConversionLog(Base, TenantMixin, TimestampMixin):
    """V2D-CHM (Phase C0, AI-version) — audit trail of the volumetric↔weight
    conversion engine. Preserves both the operator-entered volume and the
    SG-derived accounting mass plus the conversion context (SG, temperature)
    and flags material variance against a prior expectation."""

    __tablename__ = "chem_conversion_log"
    __table_args__ = (
        Index("ix_inventory_chem_conv_variant", "tenant_id", "product_variant_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL"),
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    entered_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    entered_unit: Mapped[str] = mapped_column(String(8), nullable=False)  # GAL | L
    specific_gravity: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False)
    converted_kg: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    temperature_c: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    has_variance: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false",
    )
    variance_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    context: Mapped[str | None] = mapped_column(String(64))


class HandlingUnit(Base, TenantMixin, TimestampMixin):
    __tablename__ = "handling_unit"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_inventory_hu_code"),
        # Phase Tally-lite P3 (S3): per-tenant uniqueness on barcode when
        # set. Two cartons can't share an EAN-13 within a tenant; NULL
        # values are allowed so HUs that haven't been barcoded yet
        # coexist freely. Partial index keeps NULLs out of the unique
        # constraint (Postgres-specific behaviour).
        Index(
            "uq_inventory_hu_barcode",
            "tenant_id", "barcode",
            unique=True,
            postgresql_where=text("barcode IS NOT NULL"),
        ),
        Index("ix_inventory_hu_lot", "tenant_id", "lot_id"),
        CheckConstraint(
            "barcode IS NULL OR barcode ~ '^[0-9]{13}$'",
            name="ck_inventory_hu_barcode_ean13",
        ),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(96), nullable=False)
    hu_type_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.hu_type.id", ondelete="RESTRICT"), nullable=False
    )
    parent_hu_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.handling_unit.id", ondelete="SET NULL")
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL")
    )
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    length_m: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    pieces: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    is_packed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Phase Tally-lite P3 (S3) — EAN-13 barcode for carton scanning at
    # dispatch. CHECK constraint above pins the format (13 digits) so
    # the scanner can't accept malformed inputs.
    barcode: Mapped[str | None] = mapped_column(String(13))


class InventoryTxn(Base, TenantMixin):
    """Append-only ledger of every stock movement."""

    __tablename__ = "inventory_txn"
    __table_args__ = (
        Index("ix_inventory_txn_lot", "tenant_id", "lot_id"),
        Index("ix_inventory_txn_variant", "tenant_id", "product_variant_id"),
        Index("ix_inventory_txn_loc", "tenant_id", "location_id"),
        Index("ix_inventory_txn_kind", "tenant_id", "kind"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    kind: Mapped[str] = mapped_column(SAEnum(*TXN_TYPES, name="inventory_txn_kind"), nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    handling_unit_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.handling_unit.id", ondelete="SET NULL")
    )
    location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL")
    )
    counterparty_location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL")
    )
    qty_primary: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    qty_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    qty_length_m: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    qty_pieces: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    reference_type: Mapped[str | None] = mapped_column(String(64))
    reference_id: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(String(400))
    # Phase MMI-COSTCENTRE — the cost centre a store issue is charged
    # to. Set on ISSUE / kitchen-issue (TRANSFER) movements; an issue
    # to the kitchen carries the Kitchen cost centre. Nullable: receipts
    # / counts / adjustments don't bill a centre.
    cost_centre_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("finance.cost_centre.id", ondelete="SET NULL")
    )
    # The logged-in user who performed this movement (issued / received /
    # counted). Stamped automatically from the request principal via the
    # _current_actor context in post_movement. Nullable: seed / system
    # postings have no interactive user.
    actor_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )


class InventoryBalance(Base, TenantMixin):
    __tablename__ = "inventory_balance"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "product_variant_id",
            "lot_id",
            "location_id",
            name="uq_inventory_balance_key",
        ),
        Index("ix_inventory_balance_lookup", "tenant_id", "product_variant_id", "location_id"),
        CheckConstraint("qty_primary >= 0", name="ck_inventory_balance_nonneg"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="RESTRICT"), nullable=False
    )
    qty_primary: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    qty_weight_kg: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    qty_length_m: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    qty_pieces: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)


class TraceabilityLink(Base, TenantMixin):
    """Edges in the lot/HU genealogy graph."""

    __tablename__ = "traceability_link"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "from_lot_id",
            "to_lot_id",
            "relation",
            name="uq_inventory_trace_unique",
        ),
        Index("ix_inventory_trace_from", "tenant_id", "from_lot_id"),
        Index("ix_inventory_trace_to", "tenant_id", "to_lot_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    from_lot_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="CASCADE"), nullable=False
    )
    to_lot_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="CASCADE"), nullable=False
    )
    relation: Mapped[str] = mapped_column(SAEnum(*TRACE_RELATIONS, name="trace_relation"), nullable=False)
    note: Mapped[str | None] = mapped_column(String(400))


# ---------------------------------------------------------------------------
# Phase MMI-A — Stores & Inventory expansion per
# docs/mmi/02.v2d-erp-mmi-stores-inventory-architecture.md.
#
# Three new tables land in this phase: item_category, reorder_policy,
# stock_count (+ stock_count_line). Workflow state transitions for
# StockCount land in MMI-C. Stock-adjustment-doc, wastage_declaration,
# material_request, reservation, and bom_explosion ship in later phases.
# ---------------------------------------------------------------------------


ROTATION_POLICIES = ("FIFO", "FEFO", "MANUAL")
ISSUE_MODES = ("MANUAL", "RESERVATION", "BACKFLUSH")
STOCK_COUNT_STATES = (
    "PLANNED", "IN_COUNT", "FROZEN", "VARIANCE_REVIEW",
    "APPROVED", "POSTED", "CLOSED", "CANCELLED",
)
STOCK_COUNT_SCOPES = ("FULL", "CYCLE", "BLIND")
REPLENISHMENT_TYPES = ("PURCHASE", "TRANSFER", "PRODUCTION")

# Phase MMI-B — material-request workflow states + types.
MATERIAL_REQUEST_STATES = (
    "DRAFT", "SUBMITTED", "APPROVED", "REJECTED", "RESERVED",
    "PARTIALLY_ISSUED", "ISSUED", "CLOSED", "CANCELLED",
)
MATERIAL_REQUEST_TYPES = (
    "PRODUCTION", "KITCHEN", "MAINTENANCE", "TRANSFER", "MANUAL",
)

# Phase MMI-D — stock-adjustment doc + wastage declaration. Two API
# surfaces share one physical table; ``adjustment_type=WASTAGE``
# is what makes a doc a wastage declaration.
STOCK_ADJUSTMENT_TYPES = (
    "STOCK_VARIANCE", "WASTAGE", "EXPIRY", "DAMAGE", "EXCESS", "SHORTAGE",
)
STOCK_ADJUSTMENT_STATES = (
    "DRAFT", "SUBMITTED", "APPROVED", "REJECTED", "POSTED", "CANCELLED",
)

# Phase MMI-E — reservation + BoM explosion.
RESERVATION_STATES = ("ACTIVE", "PARTIALLY_ISSUED", "CLOSED", "RELEASED")
BOM_EXPLOSION_RUN_MODES = ("SIMULATION", "COMMITTED")
BOM_EXPLOSION_RUN_STATES = ("DRAFT", "COMPLETED", "FAILED")

# Phase MMI-F — valuation methods. Only FIFO is wired this phase;
# WEIGHTED_AVG + STANDARD are reserved for forward compatibility.
VALUATION_METHODS = ("FIFO", "WEIGHTED_AVG", "STANDARD")

# Phase MMI-G — replenishment suggestion lifecycle + urgency.
REPLENISHMENT_STATUSES = ("NEW", "ACKNOWLEDGED", "CONVERTED", "SUPPRESSED")
REPLENISHMENT_URGENCIES = ("MEDIUM", "HIGH", "CRITICAL")

# Phase MMI-H — QR label resolution targets.
QR_LABEL_KINDS = ("LOT", "LOCATION", "HANDLING_UNIT", "VARIANT")


class ItemCategory(Base, TenantMixin, TimestampMixin):
    """Hierarchical category for grouping items (Materials / Spares /
    Consumables / etc.). Per-category defaults — issue mode and
    rotation policy — flow through to items unless the item overrides.

    Industry-agnostic: the same ``industry_domain`` column flags whether
    the category applies to textile, kitchen, or both (shared)."""

    __tablename__ = "item_category"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_inventory_item_category_code"),
        Index("ix_inventory_item_category_parent", "tenant_id", "parent_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    industry_domain: Mapped[str] = mapped_column(
        String(20), default="common", nullable=False,
    )
    parent_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.item_category.id", ondelete="SET NULL"),
    )
    default_issue_mode: Mapped[str] = mapped_column(
        SAEnum(*ISSUE_MODES, name="inv_issue_mode", create_type=False),
        default="MANUAL", nullable=False,
    )
    default_rotation_policy: Mapped[str] = mapped_column(
        SAEnum(*ROTATION_POLICIES, name="inv_rotation_policy", create_type=False),
        default="FIFO", nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ReorderPolicy(Base, TenantMixin, TimestampMixin):
    """Per-(item, location) reorder targets driving replenishment
    suggestions in MMI-G. ``location_id`` NULL means the policy
    applies tenant-wide for the item."""

    __tablename__ = "reorder_policy"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "product_variant_id", "location_id",
            name="uq_inventory_reorder_policy",
        ),
        Index("ix_inventory_reorder_variant", "tenant_id", "product_variant_id"),
        Index("ix_inventory_reorder_location", "tenant_id", "location_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="CASCADE"),
        nullable=False,
    )
    location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="CASCADE"),
    )
    min_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    max_qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    reorder_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    # Phase MMI-SRM — the stock sheet's "Estimate" column: the planner's
    # expected demand over the review period (a month for the SRM
    # kitchen). Distinct from ``reorder_qty`` (how much to buy when the
    # level is hit). Informational input to forecasting; nullable.
    estimate_qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    reorder_uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="SET NULL"),
    )
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    safety_stock_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    replenishment_type: Mapped[str] = mapped_column(
        SAEnum(*REPLENISHMENT_TYPES, name="inv_replenishment_type", create_type=False),
        default="PURCHASE", nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class StockCount(Base, TenantMixin, TimestampMixin):
    """Physical-count document. State machine (workflow lives in
    MMI-C; this phase ships CRUD only):

      PLANNED → IN_COUNT → FROZEN → VARIANCE_REVIEW → APPROVED → POSTED → CLOSED
                                                                       ↘ CANCELLED
    """

    __tablename__ = "stock_count"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_inventory_stock_count_number"),
        Index("ix_inventory_stock_count_status", "tenant_id", "status"),
        Index("ix_inventory_stock_count_location", "tenant_id", "location_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    scope: Mapped[str] = mapped_column(
        SAEnum(*STOCK_COUNT_SCOPES, name="inv_stock_count_scope", create_type=False),
        default="CYCLE", nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*STOCK_COUNT_STATES, name="inv_stock_count_status", create_type=False),
        default="PLANNED", nullable=False,
    )
    freeze_stock: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    planned_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))
    counted_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))
    posted_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(1000))


class StockCountLine(Base, TenantMixin):
    """One row per (item, batch, location) in scope of the count."""

    __tablename__ = "stock_count_line"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "stock_count_id", "product_variant_id", "lot_id",
            name="uq_inventory_stock_count_line",
        ),
        Index("ix_inventory_stock_count_line_parent", "tenant_id", "stock_count_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    stock_count_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.stock_count.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    system_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    counted_qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    variance_qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    # Phase MMI-UX1 — cumulative variance already emitted as ADJUST
    # txns. A reopen + re-post writes only ``variance_qty -
    # posted_variance_qty`` so historical adjustments don't double up.
    posted_variance_qty: Mapped[Decimal] = mapped_column(
        Numeric(20, 6), default=Decimal("0"), nullable=False,
    )
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.uom.id", ondelete="RESTRICT"),
        nullable=False,
    )


# ---------------------------------------------------------------------------
# Phase MMI-B — Material Request workflow doc.
#
# Header + line tables plus a state machine that drives the floor's
# Request → Approve → Reserve → Issue → Close flow. The ``issue``
# transition posts real ``inventory_txn(kind=ISSUE)`` rows; everything
# before that is metadata-only. The full reservation engine (reducing
# ``available_qty`` distinct from on-hand) ships in MMI-E; in MMI-B
# we just stamp ``reserved_qty := required_qty`` on the lines.
# ---------------------------------------------------------------------------


class MaterialRequest(Base, TenantMixin, TimestampMixin):
    """Header for a request to move materials from a supply location
    to a consuming location (production floor, kitchen station,
    maintenance bench, etc.). Carries an optional ``machine_id`` so a
    textile production order can issue against a specific loom /
    sewing machine — wired in MI-4 when production-driven requests
    auto-generate from BoM explosion."""

    __tablename__ = "material_request"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_inventory_material_request_number"),
        Index("ix_inventory_material_request_status", "tenant_id", "status"),
        Index("ix_inventory_material_request_machine", "tenant_id", "machine_id"),
        Index("ix_inventory_material_request_po", "tenant_id", "production_order_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    request_type: Mapped[str] = mapped_column(
        SAEnum(*MATERIAL_REQUEST_TYPES, name="inv_material_request_type", create_type=False),
        default="PRODUCTION", nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*MATERIAL_REQUEST_STATES, name="inv_material_request_status", create_type=False),
        default="DRAFT", nullable=False,
    )
    source_doc_type: Mapped[str | None] = mapped_column(String(40))
    source_doc_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    request_from_location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    supply_from_location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="SET NULL"),
    )
    machine_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.machine.id", ondelete="SET NULL"),
    )
    production_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_order.id", ondelete="SET NULL"),
    )
    requested_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    approved_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(1000))


class MaterialRequestLine(Base, TenantMixin, TimestampMixin):
    """One material on a request. ``required_qty`` is the ask;
    ``reserved_qty`` is stamped on the ``reserve`` transition;
    ``issued_qty`` accumulates as ``issue`` calls land. A line is
    fully issued iff ``issued_qty >= required_qty``."""

    __tablename__ = "material_request_line"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "material_request_id", "line_no",
            name="uq_inventory_material_request_line_no",
        ),
        Index(
            "ix_inventory_material_request_line_parent",
            "tenant_id", "material_request_id",
        ),
        Index(
            "ix_inventory_material_request_line_variant",
            "tenant_id", "product_variant_id",
        ),
        CheckConstraint(
            "required_qty > 0 AND reserved_qty >= 0 AND issued_qty >= 0 "
            "AND issued_qty <= required_qty AND reserved_qty <= required_qty",
            name="ck_inventory_material_request_line_qtys",
        ),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    material_request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.material_request.id", ondelete="CASCADE"),
        nullable=False,
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    required_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    reserved_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    issued_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("core.uom.id", ondelete="RESTRICT"),
        nullable=False,
    )
    need_by_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(400))


# ---------------------------------------------------------------------------
# Phase MMI-D — Stock Adjustment doc + Wastage Declaration.
#
# One physical table, two operator-facing surfaces. ``adjustment_type``
# is the discriminant; ``WASTAGE`` rows surface under the
# Wastage Declarations page, everything else under Adjustments.
#
# State machine: DRAFT → SUBMITTED → APPROVED → POSTED, with
# REJECTED + CANCELLED side paths. POST is the only side-effecting
# transition (writes inventory_txn(ADJUST) per line + updates
# inventory_balance).
# ---------------------------------------------------------------------------


class StockAdjustmentDoc(Base, TenantMixin, TimestampMixin):
    """Reason-coded stock-adjustment header. Wastage Declarations
    are the ``adjustment_type=WASTAGE`` subset of this table."""

    __tablename__ = "stock_adjustment_doc"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_inventory_stock_adjustment_number"),
        Index("ix_inventory_stock_adjustment_status", "tenant_id", "status"),
        Index("ix_inventory_stock_adjustment_type", "tenant_id", "adjustment_type"),
        Index("ix_inventory_stock_adjustment_location", "tenant_id", "location_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    adjustment_type: Mapped[str] = mapped_column(
        SAEnum(*STOCK_ADJUSTMENT_TYPES, name="inv_stock_adjustment_type", create_type=False),
        default="STOCK_VARIANCE", nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*STOCK_ADJUSTMENT_STATES, name="inv_stock_adjustment_status", create_type=False),
        default="DRAFT", nullable=False,
    )
    location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason_code: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(String(1000))
    source_doc_type: Mapped[str | None] = mapped_column(String(40))
    source_doc_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    requested_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    approved_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StockAdjustmentDocLine(Base, TenantMixin, TimestampMixin):
    """One ``qty_delta`` row on an adjustment doc. Sign convention:
    ``qty_delta > 0`` adds stock at the doc's location;
    ``qty_delta < 0`` removes. The CHECK constraint pins
    ``qty_delta <> 0`` so a zero-delta line can't sneak through."""

    __tablename__ = "stock_adjustment_doc_line"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "stock_adjustment_doc_id", "line_no",
            name="uq_inventory_stock_adjustment_line_no",
        ),
        Index(
            "ix_inventory_stock_adjustment_line_parent",
            "tenant_id", "stock_adjustment_doc_id",
        ),
        CheckConstraint("qty_delta <> 0", name="ck_inventory_stock_adjustment_line_nonzero"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    stock_adjustment_doc_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.stock_adjustment_doc.id", ondelete="CASCADE"),
        nullable=False,
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    qty_delta: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False,
    )
    inventory_txn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.inventory_txn.id", ondelete="SET NULL"),
    )
    notes: Mapped[str | None] = mapped_column(String(400))


# ---------------------------------------------------------------------------
# Phase MMI-E — Reservation engine + BoM/Recipe explosion.
#
# ``Reservation`` reduces ``available_qty`` distinct from on-hand.
# MMI-B's ``reserve`` transition now creates these rows alongside
# the line-level ``reserved_qty`` stamp; ``issue`` consumes them;
# ``cancel`` / ``close`` releases them.
#
# ``BomExplosionRun`` + ``BomExplosionLine`` capture a multi-level
# walk of ``master.bom`` rooted at a top-level variant × qty.
# Components without an own BoM are leaves; components that do
# trigger another iteration to capture sub-components.
# ---------------------------------------------------------------------------


class Reservation(Base, TenantMixin, TimestampMixin):
    """One reservation per (source doc, line) holding stock at a
    specific (variant, location, optional lot). Active rows reduce
    ``available_qty`` from the parent balance."""

    __tablename__ = "reservation"
    __table_args__ = (
        Index("ix_inventory_reservation_status", "tenant_id", "status"),
        Index(
            "ix_inventory_reservation_variant_loc",
            "tenant_id", "product_variant_id", "location_id",
        ),
        Index(
            "ix_inventory_reservation_source",
            "tenant_id", "source_doc_type", "source_doc_id",
        ),
        CheckConstraint(
            "reserved_qty > 0 AND issued_qty >= 0 AND issued_qty <= reserved_qty",
            name="ck_inventory_reservation_qtys",
        ),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    reserved_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    issued_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*RESERVATION_STATES, name="inv_reservation_status", create_type=False),
        default="ACTIVE", nullable=False,
    )
    source_doc_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_doc_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    source_line_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    notes: Mapped[str | None] = mapped_column(String(400))


class BomExplosionRun(Base, TenantMixin, TimestampMixin):
    """One BoM explosion request. The result lines live in
    ``BomExplosionLine`` — re-running an existing row replaces
    its lines (cascade-delete + fresh insert)."""

    __tablename__ = "bom_explosion_run"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_inventory_bom_explosion_run_number"),
        Index("ix_inventory_bom_explosion_run_top", "tenant_id", "top_variant_id"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    source_doc_type: Mapped[str | None] = mapped_column(String(40))
    source_doc_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    top_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    top_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    top_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False,
    )
    location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="SET NULL"),
    )
    run_mode: Mapped[str] = mapped_column(
        SAEnum(*BOM_EXPLOSION_RUN_MODES, name="inv_bom_explosion_run_mode", create_type=False),
        default="SIMULATION", nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*BOM_EXPLOSION_RUN_STATES, name="inv_bom_explosion_run_status", create_type=False),
        default="DRAFT", nullable=False,
    )
    max_depth: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000))
    ran_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BomExplosionLine(Base, TenantMixin, TimestampMixin):
    """One node in the explosion result tree. ``depth=0`` is the
    top-level variant itself; ``depth=1`` are its direct
    BoM components; etc. ``has_own_bom=true`` flags components
    whose own BoM was further exploded (so the UI knows to
    indent the next group). ``explosion_path`` is a slash-joined
    breadcrumb of component codes for human-readable diagnostics."""

    __tablename__ = "bom_explosion_line"
    __table_args__ = (
        Index("ix_inventory_bom_explosion_line_run", "tenant_id", "bom_explosion_run_id"),
        Index(
            "ix_inventory_bom_explosion_line_component",
            "tenant_id", "component_variant_id",
        ),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    bom_explosion_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.bom_explosion_run.id", ondelete="CASCADE"),
        nullable=False,
    )
    depth: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="SET NULL"),
    )
    component_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    gross_required_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    net_required_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    available_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    shortage_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False,
    )
    explosion_path: Mapped[str] = mapped_column(Text, default="", nullable=False)
    has_own_bom: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


# ---------------------------------------------------------------------------
# Phase MMI-F — FIFO valuation layers.
#
# Each RECEIPT inventory_txn creates one ``ValuationLayer`` row with
# the receipt's unit_cost; each ISSUE drains layers FIFO, writing one
# ``ValuationLayerConsumption`` row per layer touched (carrying the
# layer's unit_cost so historical COGS stays accurate even if the
# layer's remaining_qty changes later).
# ---------------------------------------------------------------------------


class ValuationLayer(Base, TenantMixin, TimestampMixin):
    """One bucket per receipt. Drained FIFO on issue / negative-adjust."""

    __tablename__ = "valuation_layer"
    __table_args__ = (
        Index(
            "ix_inventory_valuation_layer_fifo",
            "tenant_id", "product_variant_id", "location_id", "created_at",
        ),
        Index(
            "ix_inventory_valuation_layer_open",
            "tenant_id", "product_variant_id", "location_id",
            postgresql_where=text("remaining_qty > 0"),
        ),
        Index("ix_inventory_valuation_layer_source", "tenant_id", "source_txn_id"),
        CheckConstraint(
            "receipt_qty > 0 AND remaining_qty >= 0 AND remaining_qty <= receipt_qty",
            name="ck_inventory_valuation_layer_qtys",
        ),
        CheckConstraint("unit_cost >= 0", name="ck_inventory_valuation_layer_cost"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL"),
    )
    source_txn_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.inventory_txn.id", ondelete="RESTRICT"),
        nullable=False,
    )
    receipt_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    remaining_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(10), default="INR", nullable=False)
    valuation_method: Mapped[str] = mapped_column(
        SAEnum(*VALUATION_METHODS, name="inv_valuation_method", create_type=False),
        default="FIFO", nullable=False,
    )
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False,
    )


class ValuationLayerConsumption(Base, TenantMixin):
    """One (issue × layer) leg. Multiple legs per consuming_txn when
    the issue qty spans several layers. ``unit_cost`` is the layer's
    snapshot at consumption time so historical COGS stays accurate."""

    __tablename__ = "valuation_layer_consumption"
    __table_args__ = (
        Index(
            "ix_inventory_valuation_consumption_txn",
            "tenant_id", "consuming_txn_id",
        ),
        Index(
            "ix_inventory_valuation_consumption_layer",
            "tenant_id", "valuation_layer_id",
        ),
        CheckConstraint(
            "qty > 0 AND unit_cost >= 0 AND cogs_amount >= 0",
            name="ck_inventory_valuation_consumption_qtys",
        ),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    valuation_layer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.valuation_layer.id", ondelete="CASCADE"),
        nullable=False,
    )
    consuming_txn_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.inventory_txn.id", ondelete="CASCADE"),
        nullable=False,
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    cogs_amount: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )


# ---------------------------------------------------------------------------
# Phase MMI-G — Replenishment suggestions.
#
# Engine output rows produced by the reorder-policy walker. Refresh
# is idempotent: a partial unique index pins one NEW suggestion per
# policy, so re-running the engine just updates the existing row.
# ACKNOWLEDGED / CONVERTED / SUPPRESSED rows are sticky — they
# survive refreshes and only become stale when the operator acts.
# ---------------------------------------------------------------------------


class ReplenishmentSuggestion(Base, TenantMixin, TimestampMixin):
    """One suggestion per shortfall. ``trigger_qty = min_qty +
    safety_stock_qty``; ``target_qty = max_qty if set else
    min_qty + reorder_qty``; ``suggested_qty = max(reorder_qty,
    target − available)``."""

    __tablename__ = "replenishment_suggestion"
    __table_args__ = (
        Index("ix_inventory_replenishment_status", "tenant_id", "status"),
        Index("ix_inventory_replenishment_urgency", "tenant_id", "urgency"),
        CheckConstraint("suggested_qty > 0", name="ck_inventory_replenishment_suggested_pos"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    reorder_policy_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.reorder_policy.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="SET NULL"),
    )
    on_hand_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    reserved_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    available_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    min_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    safety_stock_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    trigger_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    target_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    suggested_qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False,
    )
    replenishment_type: Mapped[str] = mapped_column(
        SAEnum(*REPLENISHMENT_TYPES, name="inv_replenishment_type", create_type=False),
        default="PURCHASE", nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*REPLENISHMENT_STATUSES, name="inv_replenishment_status", create_type=False),
        default="NEW", nullable=False,
    )
    urgency: Mapped[str] = mapped_column(
        SAEnum(*REPLENISHMENT_URGENCIES, name="inv_replenishment_urgency", create_type=False),
        default="MEDIUM", nullable=False,
    )
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    converted_to_doc_type: Mapped[str | None] = mapped_column(String(40))
    converted_to_doc_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    notes: Mapped[str | None] = mapped_column(String(400))


# ---------------------------------------------------------------------------
# Phase MMI-H — QR label resolver.
#
# One opaque short code → one of {LOT, LOCATION, HANDLING_UNIT, VARIANT}.
# Mobile scans hit ``POST /scan/resolve`` which dereferences the
# code and returns the target entity + relevant context (on-hand
# qty for a lot, grade for a loom-state-inspected lot, etc.).
#
# CHECK constraint pins exactly one of the four FK columns per row
# so the kind field can't lie.
# ---------------------------------------------------------------------------


class QrLabel(Base, TenantMixin, TimestampMixin):
    """One scan code → one entity. Codes are tenant-scoped + unique."""

    __tablename__ = "qr_label"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_inventory_qr_label_code"),
        Index("ix_inventory_qr_label_kind", "tenant_id", "kind"),
        Index(
            "ix_inventory_qr_label_lot",
            "tenant_id", "lot_id",
            postgresql_where=text("lot_id IS NOT NULL"),
        ),
        Index(
            "ix_inventory_qr_label_location",
            "tenant_id", "location_id",
            postgresql_where=text("location_id IS NOT NULL"),
        ),
        CheckConstraint(
            "(CASE WHEN lot_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN location_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN handling_unit_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN product_variant_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_inventory_qr_label_one_target",
        ),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(
        SAEnum(*QR_LABEL_KINDS, name="inv_qr_label_kind", create_type=False),
        nullable=False,
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="CASCADE"),
    )
    location_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.location.id", ondelete="CASCADE"),
    )
    handling_unit_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.handling_unit.id", ondelete="CASCADE"),
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="CASCADE"),
    )
    label: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


# ---------------------------------------------------------------------------
# Phase MMI-MOBILE — scan batch idempotency.
#
# The Flutter offline queue drains its pending sqflite table on every
# connectivity tick; a retry of an already-processed scan would
# otherwise double-receive / double-issue stock. We dedup by
# ``(tenant, idempotency_key)`` and replay the cached response.
# ---------------------------------------------------------------------------


class ScanIdempotency(Base, TenantMixin):
    """One row per (tenant, idempotency_key) pair, carrying the
    cached response so replays can short-circuit."""

    __tablename__ = "scan_idempotency"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "idempotency_key",
            name="uq_inventory_scan_idempotency_key",
        ),
        Index("ix_inventory_scan_idempotency_expires", "expires_at"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    response_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, default=200, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now() + interval '24 hours'"),
        nullable=False,
    )
