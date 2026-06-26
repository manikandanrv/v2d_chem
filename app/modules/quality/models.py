"""Phase 1h: Quality.

Schema: quality

QC plans bind a (variant or process_family) to a list of qc_parameters
(parameter name, target value, tolerances, sampling rule). Inspection lots
are spawned from a GRN line (incoming QC) or a production operation
(in-process QC); each carries inspection_result rows mirroring the plan's
parameters. A non_conformance can be raised from a failed inspection and
drive a CAPA. Certificates close out a passed lot for shipment.
"""

from datetime import date as DateType
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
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


PLAN_STATES = ("ACTIVE", "ARCHIVED")
PARAM_DATA_TYPES = ("NUMBER", "BOOL", "ENUM", "STRING")
INSP_KINDS = ("INCOMING", "IN_PROCESS", "FINAL", "PERIODIC")
INSP_STATES = ("PLANNED", "IN_PROGRESS", "PASSED", "FAILED", "CANCELLED")
RESULT_VERDICTS = ("OK", "NOT_OK", "NOT_APPLICABLE")
NC_STATES = ("OPEN", "INVESTIGATING", "RESOLVED", "REJECTED")
CAPA_STATES = ("OPEN", "IMPLEMENTED", "VERIFIED", "CLOSED")
CERT_STATES = ("ISSUED", "REVOKED")

# R6 / V2D-AID — loom-state fabric grading (4-point system).
LOOM_STATE_GRADES = ("A", "B", "C", "REJECT")

# Phase Tally-lite P3 (M1) — Critical / Major / Minor classification.
# Auto-disposition convention: CRITICAL → quarantine the lot,
# MAJOR → rework gate, MINOR → pass.
SEVERITY_LEVELS = ("CRITICAL", "MAJOR", "MINOR")


class QcPlan(Base, TenantMixin, TimestampMixin):
    __tablename__ = "qc_plan"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_quality_qc_plan_code"),
        Index("ix_quality_qc_plan_variant", "tenant_id", "product_variant_id"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    process_family: Mapped[str | None] = mapped_column(String(32))
    inspection_kind: Mapped[str] = mapped_column(SAEnum(*INSP_KINDS, name="qc_insp_kind"), nullable=False)
    sampling_rule: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(SAEnum(*PLAN_STATES, name="qc_plan_status"), default="ACTIVE", nullable=False)


class QcParameter(Base, TenantMixin):
    __tablename__ = "qc_parameter"
    __table_args__ = (
        UniqueConstraint("tenant_id", "qc_plan_id", "code", name="uq_quality_qc_param_code"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    qc_plan_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("quality.qc_plan.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    data_type: Mapped[str] = mapped_column(SAEnum(*PARAM_DATA_TYPES, name="qc_param_data_type"), nullable=False)
    target_value: Mapped[str | None] = mapped_column(String(120))
    lower_limit: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    upper_limit: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    # Phase Tally-lite P3 (M1) — Critical / Major / Minor classification.
    # Replaces the older binary ``is_critical`` boolean so the
    # "Quarantine / Rework / Pass" disposition rule from the gap study
    # can run off the enum directly (CRITICAL → quarantine, MAJOR →
    # rework, MINOR → pass). Default MINOR keeps existing rows behaving
    # as before once the column flips.
    severity: Mapped[str] = mapped_column(
        SAEnum(*SEVERITY_LEVELS, name="qc_severity", create_type=False),
        default="MINOR",
        nullable=False,
    )
    # Phase Tally-lite P3 (M2) — size-graded POM tolerance table.
    # Shape: ``{"<axis_code>": {"<value_code>": {"target": str,
    # "lower": str, "upper": str}}}``. When set the application reads
    # the size-specific values via ``resolve_grade_value`` and falls
    # back to ``target_value`` / ``lower_limit`` / ``upper_limit`` when
    # the lookup misses.
    grade_table: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class InspectionLot(Base, TenantMixin, TimestampMixin):
    __tablename__ = "inspection_lot"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_quality_insp_lot_number"),
        Index("ix_quality_insp_lot_status", "tenant_id", "status"),
        Index("ix_quality_insp_lot_lot", "tenant_id", "lot_id"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    qc_plan_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("quality.qc_plan.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(SAEnum(*INSP_KINDS, name="qc_insp_kind", create_type=False), nullable=False)
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    grn_line_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.grn_line.id", ondelete="SET NULL")
    )
    production_operation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("production.production_operation.id", ondelete="SET NULL")
    )
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product_variant.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(SAEnum(*INSP_STATES, name="qc_insp_status"), default="PLANNED", nullable=False)
    inspected_date: Mapped[DateType | None] = mapped_column(Date)
    inspector_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(String(400))
    # R6 / V2D-AID — loom-state per-roll fields. NULL on non-loom-state
    # inspections; populated when ``kind=IN_PROCESS`` and the inspection
    # is started via /quality/loom-state/start.
    roll_number: Mapped[str | None] = mapped_column(String(64))
    length_m: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    width_cm: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    gsm: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    total_points: Mapped[int | None] = mapped_column(Integer)
    points_per_100sqyd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    final_grade: Mapped[str | None] = mapped_column(
        SAEnum(*LOOM_STATE_GRADES, name="loom_state_grade")
    )


class FabricDefectCatalog(Base, TenantMixin, TimestampMixin):
    """R6 LS1 — per-tenant catalog of recognised fabric-defect types.

    Tenants seed this with industry standards (SLUB, BROKEN_END,
    BROKEN_PICK, OIL_STAIN, KNOT, HOLE, MISSING_PICK, SHADE_BAR,
    BIRDSEYE, SLOUGH_OFF, …). ``points_override`` lets a tenant
    pin a specific defect at a fixed penalty regardless of length
    (e.g. force HOLE to always be 4 points)."""

    __tablename__ = "fabric_defect_catalog"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_quality_fabric_defect_code"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    default_severity: Mapped[str] = mapped_column(
        SAEnum(*SEVERITY_LEVELS, name="qc_severity", create_type=False),
        default="MINOR",
        nullable=False,
    )
    points_override: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class FabricDefect(Base, TenantMixin, TimestampMixin):
    """R6 LS1 — one row per defect logged on a loom-state inspection.

    ``points`` is computed by ``compute_defect_points`` from
    ``length_in`` and ``is_hole`` at insert time so the grade
    calculation is a fast SUM."""

    __tablename__ = "fabric_defect"
    __table_args__ = (
        Index("ix_quality_fabric_defect_lot", "tenant_id", "inspection_lot_id"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    inspection_lot_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("quality.inspection_lot.id", ondelete="CASCADE"),
        nullable=False,
    )
    position_m: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    width_position_cm: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    defect_type: Mapped[str] = mapped_column(String(32), nullable=False)
    length_in: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    is_hole: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    photo_url: Mapped[str | None] = mapped_column(String(400))
    notes: Mapped[str | None] = mapped_column(String(400))


class InspectionResult(Base, TenantMixin):
    __tablename__ = "inspection_result"
    __table_args__ = (
        UniqueConstraint("tenant_id", "inspection_lot_id", "qc_parameter_id", name="uq_quality_insp_result_param"),
        Index("ix_quality_insp_result_lot", "tenant_id", "inspection_lot_id"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    inspection_lot_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("quality.inspection_lot.id", ondelete="CASCADE"),
        nullable=False,
    )
    qc_parameter_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("quality.qc_parameter.id", ondelete="SET NULL")
    )
    parameter_code: Mapped[str] = mapped_column(String(32), nullable=False)
    measured_text: Mapped[str | None] = mapped_column(String(400))
    measured_number: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    measured_bool: Mapped[bool | None] = mapped_column(Boolean)
    verdict: Mapped[str] = mapped_column(SAEnum(*RESULT_VERDICTS, name="qc_result_verdict"), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


class NonConformance(Base, TenantMixin, TimestampMixin):
    __tablename__ = "non_conformance"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_quality_nc_number"),
        Index("ix_quality_nc_lot", "tenant_id", "lot_id"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    inspection_lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("quality.inspection_lot.id", ondelete="SET NULL")
    )
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    severity: Mapped[str] = mapped_column(
        SAEnum(*SEVERITY_LEVELS, name="qc_severity", create_type=False),
        default="MINOR",
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(SAEnum(*NC_STATES, name="qc_nc_status"), default="OPEN", nullable=False)


class Capa(Base, TenantMixin, TimestampMixin):
    __tablename__ = "capa"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_quality_capa_number"),
        Index("ix_quality_capa_nc", "tenant_id", "non_conformance_id"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    non_conformance_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("quality.non_conformance.id", ondelete="SET NULL")
    )
    description: Mapped[str | None] = mapped_column(String(1000))
    owner_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    target_date: Mapped[DateType | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(SAEnum(*CAPA_STATES, name="qc_capa_status"), default="OPEN", nullable=False)


class Certificate(Base, TenantMixin, TimestampMixin):
    __tablename__ = "certificate"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_quality_cert_number"),
        Index("ix_quality_cert_lot", "tenant_id", "lot_id"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    inspection_lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("quality.inspection_lot.id", ondelete="SET NULL")
    )
    issued_date: Mapped[DateType | None] = mapped_column(Date)
    issued_to: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(SAEnum(*CERT_STATES, name="qc_cert_status"), default="ISSUED", nullable=False)


# ---------------------------------------------------------------------------
# Phase Tally-lite P3 (M4) — QC checkpoint chain
# ---------------------------------------------------------------------------
#
# A chain orders the four-stage QC workflow (yarn-incoming → fabric-in-
# process → sewing in-line → end-of-line) into a single named bundle
# per style or per product. Analytics roll-ups join on this so a
# "pass-rate per gate" report can render per-style without guessing
# which QcPlan rows belong together.


class QcCheckpointChain(Base, TenantMixin, TimestampMixin):
    """Ordered bundle of ``QcPlan`` rows for a Style or Product. Either
    ``style_id`` OR ``product_id`` is set; both NULL means the chain
    is a tenant-wide default (e.g. "All fabric inspections")."""

    __tablename__ = "qc_checkpoint_chain"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_quality_qc_chain_code"),
        Index("ix_quality_qc_chain_style", "tenant_id", "style_id"),
        Index("ix_quality_qc_chain_product", "tenant_id", "product_id"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    style_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.style.id", ondelete="CASCADE")
    )
    product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("master.product.id", ondelete="CASCADE")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000))


class QcCheckpointChainStep(Base, TenantMixin):
    """One step in a checkpoint chain. ``sequence`` orders the gates;
    the same QcPlan can appear at multiple sequences (e.g. fabric
    inspection at both pre-cut and post-finish)."""

    __tablename__ = "qc_checkpoint_chain_step"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "chain_id", "sequence",
            name="uq_quality_qc_chain_step_seq",
        ),
        Index("ix_quality_qc_chain_step_plan", "tenant_id", "qc_plan_id"),
        {"schema": "quality"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    chain_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("quality.qc_checkpoint_chain.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    qc_plan_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("quality.qc_plan.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str | None] = mapped_column(String(200))
    is_gating: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
