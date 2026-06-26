"""phase_tally_lite_p0_masters

Revision ID: 9f0fc44fa494
Revises: ecbd34f2edb2
Create Date: 2026-05-13 12:00:00.000000

Tally-lite Phase 0 — V2D-ANC + V2D-MMI foundation masters.

Adds:
  · finance.voucher_type            — Tally-style voucher classifier
  · finance.cost_category           — cost-centre parents
  · finance.cost_centre             — formal cost-centre master
  · finance.bank_account            — Bank ledger → real bank metadata
  · finance.gst_tax_rate            — CGST/SGST/IGST/Cess catalogue
  · master.stock_group              — hierarchical stock groups
  · master.hsn_sac_code             — HSN/SAC catalogue with default GST rate

Column extensions (all nullable for back-compat):
  · partner.customer.gstin / state_code
  · partner.supplier.gstin / state_code
  · master.product.stock_group_id / hsn_sac_code_id
  · finance.journal_entry.voucher_type_id
  · finance.journal_line.cost_centre_id

System seed: 12 VoucherType rows per existing tenant
(SALES / PURCHASE / RECEIPT / PAYMENT / CONTRA / JOURNAL /
DEBIT_NOTE / CREDIT_NOTE / STOCK_JOURNAL / PHYSICAL_STOCK /
MATERIAL_IN / MATERIAL_OUT), all with ``is_system=True``.

See docs/design/tally_lite_integration.md for the full mapping.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9f0fc44fa494'
down_revision: Union[str, Sequence[str], None] = 'ecbd34f2edb2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SYSTEM_VOUCHER_TYPES = [
    # (code, name, nature, prefix)
    ("SALES",          "Sales",          "BOTH",       "S/{FY}/{seq:04d}"),
    ("PURCHASE",       "Purchase",       "BOTH",       "P/{FY}/{seq:04d}"),
    ("RECEIPT",        "Receipt",        "ACCOUNTING", "R/{FY}/{seq:04d}"),
    ("PAYMENT",        "Payment",        "ACCOUNTING", "PMT/{FY}/{seq:04d}"),
    ("CONTRA",         "Contra",         "ACCOUNTING", "C/{FY}/{seq:04d}"),
    ("JOURNAL",        "Journal",        "ACCOUNTING", "J/{FY}/{seq:04d}"),
    ("DEBIT_NOTE",     "Debit Note",     "BOTH",       "DN/{FY}/{seq:04d}"),
    ("CREDIT_NOTE",    "Credit Note",    "BOTH",       "CN/{FY}/{seq:04d}"),
    ("STOCK_JOURNAL",  "Stock Journal",  "INVENTORY",  "SJ/{FY}/{seq:04d}"),
    ("PHYSICAL_STOCK", "Physical Stock", "INVENTORY",  "PS/{FY}/{seq:04d}"),
    ("MATERIAL_IN",    "Material In",    "INVENTORY",  "MI/{FY}/{seq:04d}"),
    ("MATERIAL_OUT",   "Material Out",   "INVENTORY",  "MO/{FY}/{seq:04d}"),
]


def upgrade() -> None:
    bind = op.get_bind()

    # Enums are created on first column-reference below (each enum
    # is used by exactly one table, so no pre-creation needed; this
    # avoids the duplicate-type error on partial rollbacks).

    # ---------- finance.voucher_type ---------------------------------
    op.create_table(
        "voucher_type",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "nature",
            sa.Enum("ACCOUNTING", "INVENTORY", "BOTH",
                    name="voucher_type_nature"),
            nullable=False,
        ),
        sa.Column("numbering_prefix", sa.String(length=64), nullable=True),
        sa.Column("base_account_id", sa.UUID(), nullable=True),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "tenant_id", sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["base_account_id"], ["finance.gl_account.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_finance_voucher_type_code"),
        schema="finance",
    )
    op.create_index(
        op.f("ix_finance_voucher_type_tenant_id"),
        "voucher_type", ["tenant_id"], unique=False, schema="finance",
    )

    # ---------- finance.cost_category --------------------------------
    op.create_table(
        "cost_category",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "tenant_id", sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_finance_cost_category_code"),
        schema="finance",
    )
    op.create_index(
        op.f("ix_finance_cost_category_tenant_id"),
        "cost_category", ["tenant_id"], unique=False, schema="finance",
    )

    # ---------- finance.cost_centre ----------------------------------
    op.create_table(
        "cost_centre",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("cost_category_id", sa.UUID(), nullable=True),
        sa.Column("parent_cost_centre_id", sa.UUID(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "tenant_id", sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["cost_category_id"], ["finance.cost_category.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["parent_cost_centre_id"], ["finance.cost_centre.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_finance_cost_centre_code"),
        schema="finance",
    )
    op.create_index(
        "ix_finance_cost_centre_category", "cost_centre",
        ["tenant_id", "cost_category_id"], unique=False, schema="finance",
    )
    op.create_index(
        op.f("ix_finance_cost_centre_tenant_id"),
        "cost_centre", ["tenant_id"], unique=False, schema="finance",
    )

    # ---------- finance.bank_account ---------------------------------
    op.create_table(
        "bank_account",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("gl_account_id", sa.UUID(), nullable=False),
        sa.Column("bank_name", sa.String(length=120), nullable=False),
        sa.Column("account_number", sa.String(length=40), nullable=False),
        sa.Column("ifsc", sa.String(length=20), nullable=True),
        sa.Column("branch", sa.String(length=120), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"),
        sa.Column("opening_balance", sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "tenant_id", sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["gl_account_id"], ["finance.gl_account.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_finance_bank_account_code"),
        schema="finance",
    )
    op.create_index(
        "ix_finance_bank_account_gl", "bank_account",
        ["tenant_id", "gl_account_id"], unique=False, schema="finance",
    )
    op.create_index(
        op.f("ix_finance_bank_account_tenant_id"),
        "bank_account", ["tenant_id"], unique=False, schema="finance",
    )

    # ---------- finance.gst_tax_rate ---------------------------------
    op.create_table(
        "gst_tax_rate",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("cgst_pct", sa.Numeric(precision=5, scale=2), nullable=False, server_default="0"),
        sa.Column("sgst_pct", sa.Numeric(precision=5, scale=2), nullable=False, server_default="0"),
        sa.Column("igst_pct", sa.Numeric(precision=5, scale=2), nullable=False, server_default="0"),
        sa.Column("cess_pct", sa.Numeric(precision=5, scale=2), nullable=False, server_default="0"),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "tenant_id", sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_finance_gst_tax_rate_code"),
        schema="finance",
    )
    op.create_index(
        op.f("ix_finance_gst_tax_rate_tenant_id"),
        "gst_tax_rate", ["tenant_id"], unique=False, schema="finance",
    )

    # ---------- master.stock_group -----------------------------------
    op.create_table(
        "stock_group",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("parent_stock_group_id", sa.UUID(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "tenant_id", sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["parent_stock_group_id"], ["master.stock_group.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_master_stock_group_code"),
        schema="master",
    )
    op.create_index(
        op.f("ix_master_stock_group_tenant_id"),
        "stock_group", ["tenant_id"], unique=False, schema="master",
    )

    # ---------- master.hsn_sac_code ----------------------------------
    op.create_table(
        "hsn_sac_code",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("HSN", "SAC", name="hsn_sac_kind"),
            nullable=False,
        ),
        sa.Column("default_gst_rate_id", sa.UUID(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "tenant_id", sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["default_gst_rate_id"], ["finance.gst_tax_rate.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_master_hsn_sac_code_code"),
        schema="master",
    )
    op.create_index(
        op.f("ix_master_hsn_sac_code_tenant_id"),
        "hsn_sac_code", ["tenant_id"], unique=False, schema="master",
    )

    # ---------- column extensions ------------------------------------
    op.add_column("customer", sa.Column("gstin", sa.String(length=15), nullable=True), schema="partner")
    op.add_column("customer", sa.Column("state_code", sa.String(length=2), nullable=True), schema="partner")
    op.add_column("supplier", sa.Column("gstin", sa.String(length=15), nullable=True), schema="partner")
    op.add_column("supplier", sa.Column("state_code", sa.String(length=2), nullable=True), schema="partner")

    op.add_column(
        "product",
        sa.Column("stock_group_id", sa.UUID(), nullable=True),
        schema="master",
    )
    op.add_column(
        "product",
        sa.Column("hsn_sac_code_id", sa.UUID(), nullable=True),
        schema="master",
    )
    op.create_foreign_key(
        "fk_master_product_stock_group",
        "product", "stock_group",
        ["stock_group_id"], ["id"],
        source_schema="master", referent_schema="master",
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_master_product_hsn_sac_code",
        "product", "hsn_sac_code",
        ["hsn_sac_code_id"], ["id"],
        source_schema="master", referent_schema="master",
        ondelete="SET NULL",
    )

    op.add_column(
        "journal_entry",
        sa.Column("voucher_type_id", sa.UUID(), nullable=True),
        schema="finance",
    )
    op.create_foreign_key(
        "fk_finance_journal_entry_voucher_type",
        "journal_entry", "voucher_type",
        ["voucher_type_id"], ["id"],
        source_schema="finance", referent_schema="finance",
        ondelete="SET NULL",
    )

    op.add_column(
        "journal_line",
        sa.Column("cost_centre_id", sa.UUID(), nullable=True),
        schema="finance",
    )
    op.create_foreign_key(
        "fk_finance_journal_line_cost_centre",
        "journal_line", "cost_centre",
        ["cost_centre_id"], ["id"],
        source_schema="finance", referent_schema="finance",
        ondelete="SET NULL",
    )

    # ---------- RLS on the 7 new tables -------------------------------
    for schema, tbl in [
        ("finance", "voucher_type"),
        ("finance", "cost_category"),
        ("finance", "cost_centre"),
        ("finance", "bank_account"),
        ("finance", "gst_tax_rate"),
        ("master",  "stock_group"),
        ("master",  "hsn_sac_code"),
    ]:
        op.execute(f'ALTER TABLE "{schema}"."{tbl}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{schema}"."{tbl}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON "{schema}"."{tbl}"
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true))
            """
        )

    # ---------- seed system voucher types per tenant ------------------
    # For every existing tenant in core.tenant, insert the 12 system
    # voucher types. Wrapped in DO BLOCK so it's idempotent and
    # tolerant of RLS (we elevate via the tenant loop).
    tenants = bind.execute(sa.text("SELECT id FROM core.tenant")).fetchall()
    for (tenant_id,) in tenants:
        bind.execute(
            sa.text("SELECT set_config('app.tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
        for (code, name, nature, prefix) in SYSTEM_VOUCHER_TYPES:
            bind.execute(
                sa.text(
                    """
                    INSERT INTO finance.voucher_type
                        (id, tenant_id, code, name, nature,
                         numbering_prefix, is_system, is_active,
                         created_at, updated_at)
                    VALUES
                        (gen_random_uuid(), :tid, :code, :name, :nature,
                         :prefix, true, true, now(), now())
                    ON CONFLICT (tenant_id, code) DO NOTHING
                    """
                ),
                {"tid": str(tenant_id), "code": code, "name": name,
                 "nature": nature, "prefix": prefix},
            )


def downgrade() -> None:
    # FK cleanups
    op.drop_constraint(
        "fk_finance_journal_line_cost_centre",
        "journal_line", schema="finance", type_="foreignkey",
    )
    op.drop_constraint(
        "fk_finance_journal_entry_voucher_type",
        "journal_entry", schema="finance", type_="foreignkey",
    )
    op.drop_constraint(
        "fk_master_product_hsn_sac_code",
        "product", schema="master", type_="foreignkey",
    )
    op.drop_constraint(
        "fk_master_product_stock_group",
        "product", schema="master", type_="foreignkey",
    )

    op.drop_column("journal_line", "cost_centre_id", schema="finance")
    op.drop_column("journal_entry", "voucher_type_id", schema="finance")
    op.drop_column("product", "hsn_sac_code_id", schema="master")
    op.drop_column("product", "stock_group_id", schema="master")
    op.drop_column("supplier", "state_code", schema="partner")
    op.drop_column("supplier", "gstin", schema="partner")
    op.drop_column("customer", "state_code", schema="partner")
    op.drop_column("customer", "gstin", schema="partner")

    for schema, tbl in [
        ("master",  "hsn_sac_code"),
        ("master",  "stock_group"),
        ("finance", "gst_tax_rate"),
        ("finance", "bank_account"),
        ("finance", "cost_centre"),
        ("finance", "cost_category"),
        ("finance", "voucher_type"),
    ]:
        op.execute(f'DROP POLICY IF EXISTS tenant_isolation ON "{schema}"."{tbl}"')
        op.drop_table(tbl, schema=schema)

    sa.Enum(name="hsn_sac_kind").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="voucher_type_nature").drop(op.get_bind(), checkfirst=True)
