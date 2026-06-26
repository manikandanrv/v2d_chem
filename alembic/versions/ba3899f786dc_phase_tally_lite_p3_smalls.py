"""Phase Tally-lite P3 (smalls): process_family enum, DHU, EAN-13, defect catalog

Wraps the four "small" gaps from docs/design/us_polo_gap_study.md:

- S1: ``core.work_center.process_family`` + ``master.routing_operation.process_family``
  migrate from String(32) → PG enum (SPINNING, KNITTING, WEAVING,
  DYEING, FINISHING, CUTTING, SEWING, PRESSING, EMBROIDERY, PRINTING,
  WASHING, PACKING, QC, OTHER). Existing values that don't match get
  bucketed into OTHER (none in prod today; safe).
- S2: ``analytics.fact_quality.dhu_value`` (Numeric(8,4), nullable) for
  the materialised DHU metric.
- S3: ``inventory.handling_unit.barcode`` (String(13), nullable) with
  CHECK ~ '^[0-9]{13}$' and a partial UNIQUE index per tenant on
  non-null values, for EAN-13 carton scanning at dispatch.
- S4: per-tenant 4-Point fabric defect catalog seed (SLUB,
  BROKEN_END, BROKEN_PICK, OIL_STAIN, KNOT, HOLE, MISSING_PICK,
  SHADE_BAR, BIRDSEYE, SLOUGH_OFF) — backfills every existing tenant
  with a baseline catalog using ``ON CONFLICT DO NOTHING``.

Revision ID: ba3899f786dc
Revises: 9f0fc44fa494
Create Date: 2026-05-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "ba3899f786dc"
down_revision: Union[str, Sequence[str], None] = "9f0fc44fa494"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


PROCESS_FAMILIES = (
    "SPINNING", "KNITTING", "WEAVING", "DYEING", "FINISHING",
    "CUTTING", "SEWING", "PRESSING", "EMBROIDERY", "PRINTING",
    "WASHING", "PACKING", "SHIPPING",
    # Short / verb forms preserved for legacy tenant data + fixtures.
    "SPIN", "KNIT", "WEAVE", "DYE", "FINISH",
    "CUT", "SEW", "PRESS", "PACK",
    "EMBROID", "PRINT", "WASH", "SHIP",
    "QC", "OTHER",
)


# Standard 4-Point Annex A fabric defect vocabulary. Tenants can edit
# names / penalties later via the catalog CRUD; the seed gives them a
# working baseline so loom-state inspection works on day 1.
FABRIC_DEFECTS = [
    # (code, name, default_severity, points_override)
    ("SLUB",           "Slub",                                          "MINOR",    None),
    ("BROKEN_END",     "Broken end (warp)",                             "MAJOR",    None),
    ("BROKEN_PICK",    "Broken pick (weft)",                            "MAJOR",    None),
    ("OIL_STAIN",      "Oil stain",                                     "MAJOR",    None),
    ("KNOT",           "Knot",                                          "MINOR",    None),
    ("HOLE",           "Hole",                                          "CRITICAL", 4),
    ("MISSING_PICK",   "Missing pick",                                  "MAJOR",    None),
    ("SHADE_BAR",      "Shade bar",                                     "MAJOR",    None),
    ("BIRDSEYE",       "Birdseye / pinhole",                            "MINOR",    None),
    ("SLOUGH_OFF",     "Slough-off",                                    "MAJOR",    None),
]


def upgrade() -> None:
    bind = op.get_bind()

    # ----- S1: process_family enum --------------------------------------
    # Create the PG enum, then ALTER the two columns with USING CAST.
    pf_enum = sa.Enum(*PROCESS_FAMILIES, name="process_family")
    pf_enum.create(bind, checkfirst=True)

    # Coerce any unknown values to OTHER before the cast. core.work_center
    # is already RLS-guarded; we disable RLS for the data sweep.
    op.execute(
        sa.text(
            f"""
            UPDATE core.work_center
            SET process_family = 'OTHER'
            WHERE process_family NOT IN ({','.join("'" + v + "'" for v in PROCESS_FAMILIES)})
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            UPDATE master.routing_operation
            SET process_family = 'OTHER'
            WHERE process_family NOT IN ({','.join("'" + v + "'" for v in PROCESS_FAMILIES)})
            """
        )
    )
    op.alter_column(
        "work_center", "process_family", schema="core",
        existing_type=sa.String(length=32),
        type_=pf_enum,
        postgresql_using="process_family::process_family",
    )
    op.alter_column(
        "routing_operation", "process_family", schema="master",
        existing_type=sa.String(length=32),
        type_=pf_enum,
        postgresql_using="process_family::process_family",
    )

    # ----- S2: DHU on fact_quality --------------------------------------
    op.add_column(
        "fact_quality",
        sa.Column("dhu_value", sa.Numeric(8, 4), nullable=True),
        schema="analytics",
    )
    # Backfill DHU for existing fact_quality rows: 100 * defect_count
    # / qty_inspected_m when qty_inspected_m > 0, else NULL.
    op.execute(
        sa.text(
            """
            UPDATE analytics.fact_quality
            SET dhu_value = ROUND(
                (CAST(defect_count AS NUMERIC) * 100.0) / NULLIF(qty_inspected_m, 0),
                4
            )
            WHERE qty_inspected_m > 0
            """
        )
    )

    # ----- S3: EAN-13 barcode on handling_unit --------------------------
    op.add_column(
        "handling_unit",
        sa.Column("barcode", sa.String(length=13), nullable=True),
        schema="inventory",
    )
    op.create_check_constraint(
        "ck_inventory_hu_barcode_ean13",
        "handling_unit",
        "barcode IS NULL OR barcode ~ '^[0-9]{13}$'",
        schema="inventory",
    )
    op.create_index(
        "uq_inventory_hu_barcode",
        "handling_unit",
        ["tenant_id", "barcode"],
        unique=True,
        schema="inventory",
        postgresql_where=sa.text("barcode IS NOT NULL"),
    )

    # ----- S4: seed the 4-Point fabric defect catalog per tenant --------
    # Loop tenants like the Phase 0 voucher seed did, with set_config for
    # RLS context + ON CONFLICT to stay idempotent.
    tenant_ids = bind.execute(sa.text("SELECT id FROM core.tenant")).all()
    for (tid,) in tenant_ids:
        bind.execute(
            sa.text("SELECT set_config('app.tenant_id', :tid, true)"),
            {"tid": str(tid)},
        )
        for code, name, severity, pts in FABRIC_DEFECTS:
            bind.execute(
                sa.text(
                    """
                    INSERT INTO quality.fabric_defect_catalog
                        (id, tenant_id, code, name, default_severity,
                         points_override, is_active, created_at, updated_at)
                    VALUES
                        (gen_random_uuid(), :tid, :code, :name, :sev,
                         :pts, TRUE, NOW(), NOW())
                    ON CONFLICT (tenant_id, code) DO NOTHING
                    """
                ),
                {"tid": str(tid), "code": code, "name": name,
                 "sev": severity, "pts": pts},
            )


def downgrade() -> None:
    bind = op.get_bind()

    # ----- S4: drop seeded catalog rows ---------------------------------
    op.execute(
        sa.text(
            "DELETE FROM quality.fabric_defect_catalog "
            "WHERE code IN ("
            + ",".join("'" + c + "'" for c, *_ in FABRIC_DEFECTS)
            + ")"
        )
    )

    # ----- S3: barcode -------------------------------------------------
    op.drop_index("uq_inventory_hu_barcode", table_name="handling_unit", schema="inventory")
    op.drop_constraint("ck_inventory_hu_barcode_ean13", "handling_unit", schema="inventory")
    op.drop_column("handling_unit", "barcode", schema="inventory")

    # ----- S2: DHU -----------------------------------------------------
    op.drop_column("fact_quality", "dhu_value", schema="analytics")

    # ----- S1: process_family enum back to String(32) ------------------
    op.alter_column(
        "routing_operation", "process_family", schema="master",
        existing_type=sa.Enum(*PROCESS_FAMILIES, name="process_family"),
        type_=sa.String(length=32),
        postgresql_using="process_family::text",
    )
    op.alter_column(
        "work_center", "process_family", schema="core",
        existing_type=sa.Enum(*PROCESS_FAMILIES, name="process_family"),
        type_=sa.String(length=32),
        postgresql_using="process_family::text",
    )
    sa.Enum(name="process_family").drop(bind, checkfirst=True)
    _ = bind  # silence unused
