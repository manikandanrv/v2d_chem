"""Phase Tally-lite P3 (mediums): severity tri-state, POM grade table, qc checkpoint chain

Wraps the three structural medium-sized gaps from
docs/design/us_polo_gap_study.md:

- M1: ``quality.qc_severity`` PG enum (CRITICAL / MAJOR / MINOR).
  Drops ``qc_parameter.is_critical`` (boolean) in favour of a
  ``severity`` column. Backfill rule: True → CRITICAL, False → MINOR.
  ``non_conformance.severity`` and ``fabric_defect_catalog.default_severity``
  flip from String → the enum; unknown values bucket to MINOR.
- M2: ``qc_parameter.grade_table`` (JSON, default ``{}``). Holds
  size-graded POM tolerances; readers use
  ``quality.service.resolve_grade_value`` to look up per-axis values.
- M4: two new tables under ``quality``:
    · ``qc_checkpoint_chain`` (id, code, name, style_id?, product_id?,
       is_active, notes)
    · ``qc_checkpoint_chain_step`` (id, chain_id, sequence, qc_plan_id,
       name?, is_gating)
  Each gets RLS scoped to ``app.tenant_id`` like every other
  tenant-bound table.

Revision ID: f1f88166935d
Revises: ba3899f786dc
Create Date: 2026-05-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f1f88166935d"
down_revision: Union[str, Sequence[str], None] = "ba3899f786dc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SEVERITY_LEVELS = ("CRITICAL", "MAJOR", "MINOR")


def upgrade() -> None:
    bind = op.get_bind()

    # ----- M1: qc_severity enum + column flips --------------------------
    sev = sa.Enum(*SEVERITY_LEVELS, name="qc_severity")
    sev.create(bind, checkfirst=True)

    # qc_parameter.severity: add column, backfill from is_critical, drop boolean.
    op.add_column(
        "qc_parameter",
        sa.Column("severity", sev, nullable=False, server_default="MINOR"),
        schema="quality",
    )
    op.execute(
        sa.text(
            """
            UPDATE quality.qc_parameter
            SET severity = CASE
                WHEN is_critical IS TRUE THEN 'CRITICAL'::qc_severity
                ELSE 'MINOR'::qc_severity
            END
            """
        )
    )
    op.alter_column(
        "qc_parameter", "severity", schema="quality",
        server_default=None,
    )
    op.drop_column("qc_parameter", "is_critical", schema="quality")

    # non_conformance.severity: String(16) → enum. Coerce unknown values to MINOR.
    op.execute(
        sa.text(
            "UPDATE quality.non_conformance "
            "SET severity = 'MINOR' "
            "WHERE severity NOT IN ('CRITICAL', 'MAJOR', 'MINOR')"
        )
    )
    op.alter_column(
        "non_conformance", "severity", schema="quality",
        existing_type=sa.String(length=16),
        type_=sev,
        postgresql_using="severity::qc_severity",
        existing_nullable=False,
        existing_server_default="MINOR",
    )

    # fabric_defect_catalog.default_severity: String(16) → enum.
    op.execute(
        sa.text(
            "UPDATE quality.fabric_defect_catalog "
            "SET default_severity = 'MINOR' "
            "WHERE default_severity NOT IN ('CRITICAL', 'MAJOR', 'MINOR')"
        )
    )
    op.alter_column(
        "fabric_defect_catalog", "default_severity", schema="quality",
        existing_type=sa.String(length=16),
        type_=sev,
        postgresql_using="default_severity::qc_severity",
        existing_nullable=False,
        existing_server_default="MINOR",
    )

    # ----- M2: qc_parameter.grade_table ---------------------------------
    op.add_column(
        "qc_parameter",
        sa.Column(
            "grade_table", sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        schema="quality",
    )
    op.alter_column(
        "qc_parameter", "grade_table", schema="quality",
        server_default=None,
    )

    # ----- M4: qc_checkpoint_chain + qc_checkpoint_chain_step -----------
    op.create_table(
        "qc_checkpoint_chain",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("style_id", sa.UUID(), nullable=True),
        sa.Column("product_id", sa.UUID(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["style_id"], ["master.style.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["master.product.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_quality_qc_chain_code"),
        schema="quality",
    )
    op.create_index(
        "ix_quality_qc_chain_style",
        "qc_checkpoint_chain", ["tenant_id", "style_id"], schema="quality",
    )
    op.create_index(
        "ix_quality_qc_chain_product",
        "qc_checkpoint_chain", ["tenant_id", "product_id"], schema="quality",
    )

    op.create_table(
        "qc_checkpoint_chain_step",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("chain_id", sa.UUID(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("qc_plan_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=True),
        sa.Column("is_gating", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["chain_id"], ["quality.qc_checkpoint_chain.id"], ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["qc_plan_id"], ["quality.qc_plan.id"], ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id", "chain_id", "sequence",
            name="uq_quality_qc_chain_step_seq",
        ),
        schema="quality",
    )
    op.create_index(
        "ix_quality_qc_chain_step_plan",
        "qc_checkpoint_chain_step", ["tenant_id", "qc_plan_id"], schema="quality",
    )

    # ----- RLS on the two new tables ------------------------------------
    for table in ("qc_checkpoint_chain", "qc_checkpoint_chain_step"):
        op.execute(sa.text(
            f"ALTER TABLE quality.{table} ENABLE ROW LEVEL SECURITY"
        ))
        op.execute(sa.text(
            f"""
            CREATE POLICY {table}_rls
            ON quality.{table}
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true))
            """
        ))


def downgrade() -> None:
    bind = op.get_bind()

    # ----- M4: drop checkpoint chain tables ----------------------------
    for table in ("qc_checkpoint_chain_step", "qc_checkpoint_chain"):
        op.execute(sa.text(f"DROP POLICY IF EXISTS {table}_rls ON quality.{table}"))
    op.drop_index(
        "ix_quality_qc_chain_step_plan",
        table_name="qc_checkpoint_chain_step", schema="quality",
    )
    op.drop_table("qc_checkpoint_chain_step", schema="quality")
    op.drop_index(
        "ix_quality_qc_chain_product",
        table_name="qc_checkpoint_chain", schema="quality",
    )
    op.drop_index(
        "ix_quality_qc_chain_style",
        table_name="qc_checkpoint_chain", schema="quality",
    )
    op.drop_table("qc_checkpoint_chain", schema="quality")

    # ----- M2: drop grade_table -----------------------------------------
    op.drop_column("qc_parameter", "grade_table", schema="quality")

    # ----- M1: enum back to strings + restore is_critical --------------
    op.alter_column(
        "fabric_defect_catalog", "default_severity", schema="quality",
        existing_type=sa.Enum(*SEVERITY_LEVELS, name="qc_severity"),
        type_=sa.String(length=16),
        postgresql_using="default_severity::text",
        existing_nullable=False,
        existing_server_default="MINOR",
    )
    op.alter_column(
        "non_conformance", "severity", schema="quality",
        existing_type=sa.Enum(*SEVERITY_LEVELS, name="qc_severity"),
        type_=sa.String(length=16),
        postgresql_using="severity::text",
        existing_nullable=False,
        existing_server_default="MINOR",
    )
    op.add_column(
        "qc_parameter",
        sa.Column("is_critical", sa.Boolean(),
                  nullable=False, server_default=sa.text("false")),
        schema="quality",
    )
    op.execute(
        sa.text(
            """
            UPDATE quality.qc_parameter
            SET is_critical = (severity = 'CRITICAL'::qc_severity)
            """
        )
    )
    op.alter_column(
        "qc_parameter", "is_critical", schema="quality",
        server_default=None,
    )
    op.drop_column("qc_parameter", "severity", schema="quality")
    sa.Enum(name="qc_severity").drop(bind, checkfirst=True)
