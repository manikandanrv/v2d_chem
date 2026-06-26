"""V2D-PPQ · Cutting room — persistence (CR1).

Schema: ``cutting``.

Models:
    Marker       — 2D pattern layout (width × length × pattern_area).
    MarkerSize   — qty per ply per size code (rows of the marker).
    CutOrder     — job that consumes a fabric lot via N plies of a
                   marker → produces M × N cut pieces.
    Bundle       — like-cut-pieces tied together; the WIP unit
                   between cutting and sewing.
    RecutRequest — operator-flagged shortfall; spawns a fresh ply.

Lot lineage: ``CutOrder.fabric_lot_id`` is the consumed roll; each
``Bundle`` derives from that lot through the existing
``inventory.traceability_link`` (DERIVED_FROM) graph — see
``cutting.service.mark_cut`` for the wire-up.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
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


CUT_ORDER_STATES = ("PLANNED", "LAID", "CUT", "BUNDLED", "CLOSED", "CANCELLED")
BUNDLE_STATES = ("NEW", "ISSUED_TO_SEWING", "COMPLETED", "LOST")
RECUT_STATES = ("OPEN", "FULFILLED", "CANCELLED")


class Marker(Base, TenantMixin, TimestampMixin):
    """A 2D pattern layout (DXF/PDF) that places garment pieces on a
    fixed-width fabric. Reused across many CutOrders."""

    __tablename__ = "marker"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_cutting_marker_code"),
        Index("ix_cutting_marker_style", "tenant_id", "style_id"),
        {"schema": "cutting"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    style_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.style.id", ondelete="SET NULL")
    )
    width_cm: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    length_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    pattern_area_sqcm: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    efficiency_pct: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    file_url: Mapped[str | None] = mapped_column(String(400))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class MarkerSize(Base, TenantMixin, TimestampMixin):
    """How many garments of a given size the marker produces per ply.

    A marker that ships 2× M + 3× L + 1× XL per ply has three rows
    here. CutOrder.actual_layers × qty_per_lay = total pieces of that
    size produced by the cut."""

    __tablename__ = "marker_size"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "marker_id", "size_code", name="uq_cutting_marker_size"
        ),
        Index("ix_cutting_marker_size_marker", "tenant_id", "marker_id"),
        {"schema": "cutting"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    marker_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("cutting.marker.id", ondelete="CASCADE"),
        nullable=False,
    )
    size_code: Mapped[str] = mapped_column(String(32), nullable=False)
    qty_per_lay: Mapped[int] = mapped_column(Integer, nullable=False)
    panel_code: Mapped[str | None] = mapped_column(String(32))


class CutOrder(Base, TenantMixin, TimestampMixin):
    """One cutting job. Consumes one fabric lot via N plies of one
    marker → produces M × N cut pieces, materialised as Bundle rows.

    State machine:
        PLANNED  → operator/planner queued the job.
        LAID     → plies actually spread on the table; fabric CONSUMED.
        CUT      → cutter has finished; ready to generate bundles.
        BUNDLED  → Bundle rows + traceability_links created.
        CLOSED   → bundles handed to sewing or accounted for.
        CANCELLED.
    """

    __tablename__ = "cut_order"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_cutting_cut_order_number"),
        Index("ix_cutting_cut_order_status", "tenant_id", "status"),
        Index("ix_cutting_cut_order_marker", "tenant_id", "marker_id"),
        Index("ix_cutting_cut_order_fabric_lot", "tenant_id", "fabric_lot_id"),
        {"schema": "cutting"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    production_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_order.id", ondelete="SET NULL"),
    )
    sales_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sales.sales_order.id", ondelete="SET NULL")
    )
    marker_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("cutting.marker.id", ondelete="RESTRICT"),
        nullable=False,
    )
    plan_layers: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_layers: Mapped[int | None] = mapped_column(Integer)
    fabric_lot_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.lot.id", ondelete="RESTRICT"),
        nullable=False,
    )
    fabric_location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    issued_length_m: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    actual_length_m: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    utilisation_pct: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    status: Mapped[str] = mapped_column(
        SAEnum(*CUT_ORDER_STATES, name="cut_order_status"),
        default="PLANNED",
        nullable=False,
    )
    cut_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    operator_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(String(400))
    consume_txn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.inventory_txn.id", ondelete="SET NULL"),
    )


class Bundle(Base, TenantMixin, TimestampMixin):
    """The WIP unit between cutting and sewing. One bundle = like-cut
    pieces of a single (size, panel, color) tied together."""

    __tablename__ = "bundle"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "cut_order_id", "bundle_no", name="uq_cutting_bundle_no"
        ),
        Index("ix_cutting_bundle_cut_order", "tenant_id", "cut_order_id"),
        Index("ix_cutting_bundle_status", "tenant_id", "status"),
        {"schema": "cutting"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    cut_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("cutting.cut_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    bundle_no: Mapped[str] = mapped_column(String(64), nullable=False)
    size_code: Mapped[str] = mapped_column(String(32), nullable=False)
    panel_code: Mapped[str | None] = mapped_column(String(32))
    color_code: Mapped[str | None] = mapped_column(String(32))
    qty_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    ticket_url: Mapped[str | None] = mapped_column(String(400))
    status: Mapped[str] = mapped_column(
        SAEnum(*BUNDLE_STATES, name="bundle_status"),
        default="NEW",
        nullable=False,
    )


class RecutRequest(Base, TenantMixin, TimestampMixin):
    """A sewing-floor operator flagged a shortfall — request a fresh
    ply from the cutting room. Status fulfilled when a new Bundle is
    linked back."""

    __tablename__ = "recut_request"
    __table_args__ = (
        Index("ix_cutting_recut_cut_order", "tenant_id", "cut_order_id"),
        {"schema": "cutting"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    cut_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("cutting.cut_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    bundle_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("cutting.bundle.id", ondelete="SET NULL")
    )
    size_code: Mapped[str] = mapped_column(String(32), nullable=False)
    panel_code: Mapped[str | None] = mapped_column(String(32))
    qty_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(400))
    status: Mapped[str] = mapped_column(
        SAEnum(*RECUT_STATES, name="recut_request_status"),
        default="OPEN",
        nullable=False,
    )
    fulfilled_bundle_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("cutting.bundle.id", ondelete="SET NULL")
    )
