"""V2D-CHM · FML — Formulation Lifecycle Management.

Schema: ``formulation``

A chemical formula is intellectual property *and* an executable
manufacturing instruction. Unlike a textile BOM/recipe, a formula needs
confidentiality tiers, revision history with effective dating, target
actives/solids/viscosity envelopes, tolerance-bounded component lines with
addition phases and substitution groups, and a multi-function approval
workflow (R&D / QA / Manufacturing / Regulatory). Approved revisions are
what authorise a batch order (see the ``batch`` module).
"""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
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
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


class FormulaMaster(Base, TenantMixin, TimestampMixin):
    __tablename__ = "formula_master"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_formulation_master_code"),
        Index("ix_formulation_master_status", "tenant_id", "status"),
        {"schema": "formulation"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    market_segment: Mapped[str | None] = mapped_column(String(80))
    product_family: Mapped[str | None] = mapped_column(String(80))
    product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="SET NULL"),
    )
    status: Mapped[str] = mapped_column(
        SAEnum("ACTIVE", "OBSOLETE", name="fml_master_status"),
        default="ACTIVE", nullable=False, server_default="ACTIVE",
    )
    description: Mapped[str | None] = mapped_column(Text)


class FormulaRevision(Base, TenantMixin, TimestampMixin):
    __tablename__ = "formula_revision"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "formula_master_id", "rev_no",
            name="uq_formulation_revision_no",
        ),
        Index("ix_formulation_revision_master", "tenant_id", "formula_master_id"),
        Index("ix_formulation_revision_status", "tenant_id", "status"),
        {"schema": "formulation"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    formula_master_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("formulation.formula_master.id", ondelete="CASCADE"),
        nullable=False,
    )
    rev_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        SAEnum(
            "DRAFT", "UNDER_REVIEW", "APPROVED", "OBSOLETE",
            name="fml_revision_status",
        ),
        default="DRAFT", nullable=False, server_default="DRAFT",
    )
    confidentiality: Mapped[str] = mapped_column(
        SAEnum("STANDARD", "RESTRICTED", "SECRET", name="fml_confidentiality"),
        default="STANDARD", nullable=False, server_default="STANDARD",
    )
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    # Processing envelope / targets.
    target_actives_pct: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    target_solids_pct: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    target_ph: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    viscosity_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    viscosity_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    target_density: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    yield_target_pct: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))
    temperature_min_c: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    temperature_max_c: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    mixing_time_min: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    hold_time_min: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    base_qty: Mapped[Decimal] = mapped_column(
        Numeric(20, 6), nullable=False, server_default="100",
    )
    base_uom_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"),
    )
    notes: Mapped[str | None] = mapped_column(Text)


class FormulaComponent(Base, TenantMixin, TimestampMixin):
    __tablename__ = "formula_component"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "formula_revision_id", "sequence",
            name="uq_formulation_component_seq",
        ),
        Index("ix_formulation_component_rev", "tenant_id", "formula_revision_id"),
        {"schema": "formulation"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    formula_revision_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("formulation.formula_revision.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    component_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    percent: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    tolerance_pct: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))
    addition_phase: Mapped[str | None] = mapped_column(String(40))
    substitute_group: Mapped[str | None] = mapped_column(String(40))
    is_active_ingredient: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false",
    )


class FormulaParameter(Base, TenantMixin, TimestampMixin):
    __tablename__ = "formula_parameter"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "formula_revision_id", "code",
            name="uq_formulation_parameter_code",
        ),
        Index("ix_formulation_parameter_rev", "tenant_id", "formula_revision_id"),
        {"schema": "formulation"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    formula_revision_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("formulation.formula_revision.id", ondelete="CASCADE"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    target: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    lower_limit: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    upper_limit: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    unit: Mapped[str | None] = mapped_column(String(24))


class FormulaApproval(Base, TenantMixin, TimestampMixin):
    __tablename__ = "formula_approval"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "formula_revision_id", "role",
            name="uq_formulation_approval_role",
        ),
        Index("ix_formulation_approval_rev", "tenant_id", "formula_revision_id"),
        {"schema": "formulation"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    formula_revision_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("formulation.formula_revision.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(
        SAEnum("RND", "QA", "MANUFACTURING", "REGULATORY", name="fml_approval_role"),
        nullable=False,
    )
    decision: Mapped[str] = mapped_column(
        SAEnum("PENDING", "APPROVED", "REJECTED", name="fml_approval_decision"),
        default="PENDING", nullable=False, server_default="PENDING",
    )
    approver_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(String(1000))


# The four sign-off functions a revision must clear before it can be
# APPROVED and drive a batch order.
APPROVAL_ROLES: tuple[str, ...] = ("RND", "QA", "MANUFACTURING", "REGULATORY")
