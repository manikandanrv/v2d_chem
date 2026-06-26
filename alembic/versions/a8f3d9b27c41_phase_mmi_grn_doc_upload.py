"""Phase MMI-GRN-OCR: GRN document upload + OCR extraction

Adds:

1. NEW ``purchase.grn_document`` — attachments uploaded by store
   personnel (invoice / packing list / DC etc.). Bytes live in
   object storage (MinIO when configured, else local-fs); only
   the URL + key are recorded.

2. ALTER ``purchase.grn`` — ``ocr_source_doc_id`` FK so the GRN
   knows which uploaded doc seeded its lines (audit trail for
   per-line Gemini extraction).

Revision ID: a8f3d9b27c41
Revises: 13c07f6ae7e4
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "a8f3d9b27c41"
down_revision: Union[str, Sequence[str], None] = "13c07f6ae7e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'grn_document_kind') THEN
                CREATE TYPE grn_document_kind AS ENUM (
                    'INVOICE','PACKING_LIST','DELIVERY_CHALLAN',
                    'TEST_CERTIFICATE','OTHER'
                );
            END IF;
        END $$;
        """
    ))

    doc_kind = pg.ENUM(name="grn_document_kind", create_type=False)

    op.create_table(
        "grn_document",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("grn_id", sa.UUID(), nullable=True),
        sa.Column("gate_entry_id", sa.UUID(), nullable=True),
        sa.Column("kind", doc_kind, nullable=False, server_default="INVOICE"),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("bucket", sa.String(length=120), nullable=False),
        sa.Column("object_key", sa.String(length=400), nullable=False),
        sa.Column("url", sa.String(length=1200), nullable=False),
        sa.Column("uploaded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("ocr_status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("ocr_confidence", sa.Numeric(5, 2), nullable=True),
        sa.Column("ocr_raw", pg.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["grn_id"], ["purchase.grn.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["gate_entry_id"], ["purchase.gate_entry.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["core.user.id"], ondelete="SET NULL"),
        schema="purchase",
    )
    op.create_index(
        "ix_purchase_grn_document_grn", "grn_document",
        ["tenant_id", "grn_id"], schema="purchase",
    )
    op.create_index(
        "ix_purchase_grn_document_gate", "grn_document",
        ["tenant_id", "gate_entry_id"], schema="purchase",
    )

    op.execute(sa.text(
        """
        ALTER TABLE purchase.grn_document ENABLE ROW LEVEL SECURITY;
        CREATE POLICY grn_document_rls ON purchase.grn_document
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
        """
    ))

    op.add_column(
        "grn",
        sa.Column("ocr_source_doc_id", sa.UUID(), nullable=True),
        schema="purchase",
    )
    op.create_foreign_key(
        "fk_purchase_grn_ocr_source_doc",
        "grn", "grn_document",
        ["ocr_source_doc_id"], ["id"],
        ondelete="SET NULL",
        source_schema="purchase", referent_schema="purchase",
    )


def downgrade() -> None:
    bind = op.get_bind()

    op.drop_constraint("fk_purchase_grn_ocr_source_doc", "grn", schema="purchase")
    op.drop_column("grn", "ocr_source_doc_id", schema="purchase")

    op.execute(sa.text("DROP POLICY IF EXISTS grn_document_rls ON purchase.grn_document"))
    op.drop_table("grn_document", schema="purchase")
    sa.Enum(name="grn_document_kind").drop(bind, checkfirst=True)
