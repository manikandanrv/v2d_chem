"""Phase 1d: Purchasing.

Schema: purchase

Flow: Requisition -> RFQ -> PurchaseOrder -> Goods Receipt -> AP Invoice stub.
Each step references the previous via foreign keys; a GRN line, when posted,
auto-creates an ``inventory.lot`` row and posts a RECEIPT inventory movement
into the destination location bound to the GRN header.
"""

from datetime import datetime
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
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


PR_STATES = ("DRAFT", "SUBMITTED", "APPROVED", "CONVERTED", "CANCELLED")
RFQ_STATES = ("DRAFT", "OPEN", "CLOSED", "AWARDED", "CANCELLED")
PO_STATES = ("DRAFT", "CONFIRMED", "RECEIVING", "CLOSED", "CANCELLED")
GRN_STATES = ("DRAFT", "POSTED", "CANCELLED")
APINV_STATES = ("DRAFT", "RECEIVED", "MATCHED", "POSTED", "CANCELLED")

# Phase MMI-GRN — gate-entry + GRN-line workflows.
GATE_ENTRY_RECEIPT_TYPES = ("COURIER", "PERSON", "GOODS")
GATE_ENTRY_STATES = ("NEW", "ACKNOWLEDGED", "GRN_CREATED", "CLOSED", "CANCELLED")
GRN_LINE_ITEM_STATES = ("PENDING", "ACCEPTED", "REJECTED")
GRN_DOCUMENT_KINDS = (
    "INVOICE", "PACKING_LIST", "DELIVERY_CHALLAN",
    "TEST_CERTIFICATE", "OTHER",
)
# OCR_PENDING (uploaded, queued) → OCR_RUNNING → OCR_DONE / OCR_FAILED.
# The doc may also be uploaded without being OCR'd (kind=OTHER), in
# which case status stays NOT_REQUESTED.
GRN_DOCUMENT_OCR_STATES = (
    "NOT_REQUESTED", "PENDING", "RUNNING", "DONE", "FAILED",
)


class Requisition(Base, TenantMixin, TimestampMixin):
    __tablename__ = "requisition"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_purchase_pr_number"),
        Index("ix_purchase_pr_status", "tenant_id", "status"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    requested_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    needed_by: Mapped[Date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(SAEnum(*PR_STATES, name="pr_status"), default="DRAFT", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


class RequisitionLine(Base, TenantMixin):
    __tablename__ = "requisition_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "requisition_id", "sequence", name="uq_purchase_pr_line_seq"),
        Index("ix_purchase_pr_line_variant", "tenant_id", "product_variant_id"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    requisition_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.requisition.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    notes: Mapped[str | None] = mapped_column(String(400))


class Rfq(Base, TenantMixin, TimestampMixin):
    __tablename__ = "rfq"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_purchase_rfq_number"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    requisition_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.requisition.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(SAEnum(*RFQ_STATES, name="rfq_status"), default="DRAFT", nullable=False)
    response_deadline: Mapped[Date | None] = mapped_column(Date)
    awarded_supplier_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="SET NULL")
    )
    quotes: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class RfqLine(Base, TenantMixin):
    __tablename__ = "rfq_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rfq_id", "sequence", name="uq_purchase_rfq_line_seq"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    rfq_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.rfq.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )


class PurchaseOrder(Base, TenantMixin, TimestampMixin):
    __tablename__ = "purchase_order"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_purchase_po_number"),
        Index("ix_purchase_po_supplier", "tenant_id", "supplier_id"),
        Index("ix_purchase_po_status", "tenant_id", "status"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="RESTRICT"), nullable=False
    )
    rfq_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.rfq.id", ondelete="SET NULL")
    )
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*PO_STATES, name="po_status"), default="DRAFT", nullable=False)
    expected_delivery: Mapped[Date | None] = mapped_column(Date)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


class PoLine(Base, TenantMixin):
    __tablename__ = "po_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "purchase_order_id", "sequence", name="uq_purchase_pol_seq"),
        Index("ix_purchase_pol_variant", "tenant_id", "product_variant_id"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    purchase_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.purchase_order.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    requisition_line_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.requisition_line.id", ondelete="SET NULL")
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty_ordered: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    qty_received: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    incoming_qc_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Grn(Base, TenantMixin, TimestampMixin):
    __tablename__ = "grn"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_purchase_grn_number"),
        Index("ix_purchase_grn_po", "tenant_id", "purchase_order_id"),
        Index("ix_purchase_grn_status", "tenant_id", "status"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    # Phase MMI-GRN: PO is now optional so direct GRNs (courier
    # samples, free issues, internal returns) are representable.
    purchase_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.purchase_order.id", ondelete="RESTRICT"),
    )
    # Phase MMI-GRN: link back to the gate entry that scheduled
    # this receipt. SET NULL on delete so a tidied gate-log
    # doesn't blow away the GRN record.
    gate_entry_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.gate_entry.id", ondelete="SET NULL"),
    )
    supplier_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="RESTRICT"), nullable=False
    )
    received_at_location_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.location.id", ondelete="RESTRICT"),
        nullable=False,
    )
    received_date: Mapped[Date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(SAEnum(*GRN_STATES, name="grn_status"), default="DRAFT", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))
    # Phase MMI-GRN — fields lifted off the supplier's printed
    # delivery challan / invoice. Free-form so they can carry
    # supplier-side data without a master-data tax.
    supplier_reference: Mapped[str | None] = mapped_column(String(100))
    dc_invoice_no: Mapped[str | None] = mapped_column(String(100))
    invoice_date: Mapped[Date | None] = mapped_column(Date)
    order_reference_no: Mapped[str | None] = mapped_column(String(100))
    # Phase MMI-GRN-OCR — when the GRN was seeded by Gemini Vision
    # extraction of an invoice / packing list, this points at the
    # source attachment for audit.
    ocr_source_doc_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.grn_document.id", ondelete="SET NULL"),
    )


class GrnLine(Base, TenantMixin):
    __tablename__ = "grn_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "grn_id", "sequence", name="uq_purchase_grn_line_seq"),
        Index("ix_purchase_grn_line_lot", "tenant_id", "lot_id"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    grn_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.grn.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    # Phase MMI-GRN — optional so direct GRNs (no PO) can still
    # have lines. When linked, ``po_line.qty_received`` is bumped
    # on QA approve.
    po_line_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.po_line.id", ondelete="RESTRICT"),
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("master.product_variant.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty_primary: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    primary_uom_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.uom.id", ondelete="RESTRICT"), nullable=False
    )
    qty_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    qty_length_m: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    qty_pieces: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    supplier_batch: Mapped[str | None] = mapped_column(String(96))
    shade: Mapped[str | None] = mapped_column(String(64))
    lot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.lot.id", ondelete="SET NULL")
    )
    needs_incoming_qc: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Phase MMI-GRN — per-line workflow.
    description: Mapped[str | None] = mapped_column(String(200))
    excess_qty: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    item_status: Mapped[str] = mapped_column(
        SAEnum(*GRN_LINE_ITEM_STATES, name="grn_line_item_status", create_type=False),
        default="PENDING", nullable=False,
    )
    inventory_txn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("inventory.inventory_txn.id", ondelete="SET NULL"),
    )


class ApInvoiceStub(Base, TenantMixin, TimestampMixin):
    """Lightweight AP invoice record. Phase 2 will graduate this into a full
    finance.invoice model with line-level matching and tax computation."""

    __tablename__ = "ap_invoice_stub"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_purchase_apinv_number"),
        Index("ix_purchase_apinv_po", "tenant_id", "purchase_order_id"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="RESTRICT"), nullable=False
    )
    purchase_order_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.purchase_order.id", ondelete="SET NULL")
    )
    grn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.grn.id", ondelete="SET NULL")
    )
    invoice_date: Mapped[Date | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*APINV_STATES, name="apinv_status"), default="DRAFT", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(400))


# ---------------------------------------------------------------------------
# Phase MMI-GRN — Gate Entry: security-gate arrival log.
#
# Captured by the gate guard the moment a truck / courier / person
# arrives at the factory, long before the stores team formally
# receives anything. Status: NEW (just logged) → ACKNOWLEDGED
# (stores supervisor has eyes on it) → GRN_CREATED (a Goods Receipt
# was opened against it) → CLOSED. CANCELLED is the side path.
# ---------------------------------------------------------------------------


class GateEntry(Base, TenantMixin, TimestampMixin):
    __tablename__ = "gate_entry"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_purchase_gate_entry_number"),
        Index("ix_purchase_gate_entry_status", "tenant_id", "status"),
        Index("ix_purchase_gate_entry_entry_at", "tenant_id", "entry_at"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    receipt_type: Mapped[str] = mapped_column(
        SAEnum(*GATE_ENTRY_RECEIPT_TYPES, name="gate_entry_receipt_type", create_type=False),
        default="GOODS", nullable=False,
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*GATE_ENTRY_STATES, name="gate_entry_status", create_type=False),
        default="NEW", nullable=False,
    )
    plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL"),
    )
    supplier_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("partner.supplier.id", ondelete="SET NULL"),
    )
    # Free-form fallback when the supplier isn't in the master
    # (couriers, walk-ins). The supplier_id FK is preferred when
    # known.
    supplier_customer: Mapped[str | None] = mapped_column(String(200))
    bill_dc_da_no: Mapped[str | None] = mapped_column(String(100))
    bill_date: Mapped[Date | None] = mapped_column(Date)
    vehicle_no: Mapped[str | None] = mapped_column(String(50))
    no_of_items: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(String(400))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------------------
# Phase MMI-GRN-OCR — GRN document attachments + Gemini extraction.
#
# Store / inventory personnel upload supplier-printed documents
# (invoice, packing list, delivery challan) against a GRN. The
# bytes live in object storage (MinIO when configured, else
# local-fs). The OCR pipeline runs Gemini Vision against the
# uploaded image / PDF page, parses supplier + items + qty + price,
# resolves codes against the tenant's masters, and returns a
# proposed-GRN body the operator reviews + edits before save.
# ---------------------------------------------------------------------------


class GrnDocument(Base, TenantMixin, TimestampMixin):
    __tablename__ = "grn_document"
    __table_args__ = (
        Index("ix_purchase_grn_document_grn", "tenant_id", "grn_id"),
        Index("ix_purchase_grn_document_gate", "tenant_id", "gate_entry_id"),
        {"schema": "purchase"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    grn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.grn.id", ondelete="CASCADE"),
    )
    gate_entry_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("purchase.gate_entry.id", ondelete="SET NULL"),
    )
    kind: Mapped[str] = mapped_column(
        SAEnum(*GRN_DOCUMENT_KINDS, name="grn_document_kind", create_type=False),
        default="INVOICE", nullable=False,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    bucket: Mapped[str] = mapped_column(String(120), nullable=False)
    object_key: Mapped[str] = mapped_column(String(400), nullable=False)
    url: Mapped[str] = mapped_column(String(1200), nullable=False)
    uploaded_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL"),
    )
    # ``ocr_status`` is a free-form string in the DB (matches the
    # migration default ``'PENDING'``); the workflow uses the
    # ``GRN_DOCUMENT_OCR_STATES`` tuple above for validation.
    ocr_status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)
    ocr_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    ocr_raw: Mapped[dict | None] = mapped_column(JSONB)
