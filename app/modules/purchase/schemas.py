from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class RequisitionIn(_Base):
    number: str
    plant_id: UUID | None = None
    requested_by_user_id: UUID | None = None
    needed_by: date | None = None
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|SUBMITTED|APPROVED|CONVERTED|CANCELLED)$")
    notes: str | None = None


class RequisitionOut(RequisitionIn):
    id: UUID


class RequisitionLineIn(_Base):
    requisition_id: UUID
    sequence: int
    product_variant_id: UUID
    qty: Decimal
    uom_id: UUID
    notes: str | None = None


class RequisitionLineOut(RequisitionLineIn):
    id: UUID


class RfqIn(_Base):
    number: str
    requisition_id: UUID | None = None
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|OPEN|CLOSED|AWARDED|CANCELLED)$")
    response_deadline: date | None = None
    awarded_supplier_id: UUID | None = None
    quotes: dict = {}


class RfqOut(RfqIn):
    id: UUID


class RfqLineIn(_Base):
    rfq_id: UUID
    sequence: int
    product_variant_id: UUID
    qty: Decimal
    uom_id: UUID


class RfqLineOut(RfqLineIn):
    id: UUID


class PurchaseOrderIn(_Base):
    number: str
    supplier_id: UUID
    rfq_id: UUID | None = None
    plant_id: UUID | None = None
    currency: str = "INR"
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|CONFIRMED|RECEIVING|CLOSED|CANCELLED)$")
    expected_delivery: date | None = None
    total_amount: Decimal = Decimal("0")
    notes: str | None = None


class PurchaseOrderOut(PurchaseOrderIn):
    id: UUID


class PoLineIn(_Base):
    purchase_order_id: UUID
    sequence: int
    requisition_line_id: UUID | None = None
    product_variant_id: UUID
    qty_ordered: Decimal
    qty_received: Decimal = Decimal("0")
    uom_id: UUID
    unit_price: Decimal = Decimal("0")
    line_total: Decimal = Decimal("0")
    incoming_qc_required: bool = False


class PoLineOut(PoLineIn):
    id: UUID


class GrnIn(_Base):
    number: str
    # Phase MMI-GRN — PO is optional now; direct GRNs (courier
    # samples, walk-in returns) are representable.
    purchase_order_id: UUID | None = None
    supplier_id: UUID
    received_at_location_id: UUID
    received_date: date | None = None
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|POSTED|CANCELLED)$")
    notes: str | None = None
    # Phase MMI-GRN — gate-entry linkage + supplier-printed fields.
    gate_entry_id: UUID | None = None
    supplier_reference: str | None = None
    dc_invoice_no: str | None = None
    invoice_date: date | None = None
    order_reference_no: str | None = None


class GrnOut(GrnIn):
    id: UUID


class GrnLineIn(_Base):
    grn_id: UUID
    sequence: int
    po_line_id: UUID | None = None
    product_variant_id: UUID
    qty_primary: Decimal
    primary_uom_id: UUID
    qty_weight_kg: Decimal | None = None
    qty_length_m: Decimal | None = None
    qty_pieces: Decimal | None = None
    supplier_batch: str | None = None
    shade: str | None = None
    needs_incoming_qc: bool = False
    # Phase MMI-GRN — per-line workflow + supplier-printed description.
    description: str | None = None
    excess_qty: Decimal | None = None
    item_status: str = Field(
        default="PENDING", pattern=r"^(PENDING|ACCEPTED|REJECTED)$",
    )


class GrnLineOut(GrnLineIn):
    id: UUID
    lot_id: UUID | None = None
    inventory_txn_id: UUID | None = None


# ---------------------------------------------------------------------------
# Phase MMI-GRN — Gate Entry + per-line QA approve.
# ---------------------------------------------------------------------------


_GATE_RECEIPT_TYPE = r"^(COURIER|PERSON|GOODS)$"
_GATE_STATUS = r"^(NEW|ACKNOWLEDGED|GRN_CREATED|CLOSED|CANCELLED)$"


class GateEntryIn(_Base):
    number: str = Field(min_length=1, max_length=64)
    entry_at: datetime | None = None
    receipt_type: str = Field(default="GOODS", pattern=_GATE_RECEIPT_TYPE)
    status: str = Field(default="NEW", pattern=_GATE_STATUS)
    plant_id: UUID | None = None
    supplier_id: UUID | None = None
    supplier_customer: str | None = None
    bill_dc_da_no: str | None = None
    bill_date: date | None = None
    vehicle_no: str | None = None
    no_of_items: int | None = None
    notes: str | None = None


class GateEntryOut(GateEntryIn):
    id: UUID
    acknowledged_at: datetime | None = None
    acknowledged_by_user_id: UUID | None = None
    closed_at: datetime | None = None


class GrnLineQaApproveUnit(_Base):
    """One handling-unit / package being booked on QA approve.

    ``package_type`` is resolved against the tenant's
    ``inventory.hu_type`` master by code (CONE / ROLL / BAG /
    CARTON / etc.). ``qr_code``, when supplied, is registered
    in the MMI-H ``inventory.qr_label`` table so the unit is
    scannable from the floor immediately."""

    package_type: str = Field(min_length=1, max_length=32)
    quantity: Decimal = Field(gt=0)
    uom_code: str = Field(min_length=1, max_length=20)
    supplier_reference_code: str | None = None
    qr_code: str | None = Field(default=None, max_length=32)


class GrnLineQaApproveBody(_Base):
    """POST body for ``/grns/{grn_id}/lines/{line_id}/qa-approve``.

    Materialises the GRN line:
      · creates / reuses an ``inventory.lot``,
      · creates one ``inventory.handling_unit`` per ``units[]``,
      · posts a single ``inventory_txn(RECEIPT)`` via
        ``inv_service.post_movement`` so FIFO valuation layers
        (MMI-F) open automatically,
      · stamps ``grn_line.item_status = 'ACCEPTED'`` and
        ``inventory_txn_id``.

    Set ``reject_reason`` to mark the line REJECTED instead;
    no inventory is created in that case (omit ``units``).
    """

    store_location_id: UUID
    batch_code: str | None = None
    manufacture_date: date | None = None
    expiry_date: date | None = None
    shade: str | None = None
    lot_no: str | None = None
    unit_cost: Decimal | None = Field(default=None, ge=0)
    currency_code: str | None = None
    units: list[GrnLineQaApproveUnit] = Field(default_factory=list)
    reject_reason: str | None = None


class GrnLineQaApproveResult(BaseModel):
    grn_id: UUID
    line_id: UUID
    item_status: str
    lot_id: UUID | None = None
    inventory_txn_id: UUID | None = None
    handling_unit_ids: list[UUID] = Field(default_factory=list)
    qr_label_codes: list[str] = Field(default_factory=list)
    grn_status_after: str


class ApInvoiceStubIn(_Base):
    number: str
    supplier_id: UUID
    purchase_order_id: UUID | None = None
    grn_id: UUID | None = None
    invoice_date: date | None = None
    currency: str = "INR"
    total_amount: Decimal = Decimal("0")
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|RECEIVED|MATCHED|POSTED|CANCELLED)$")
    notes: str | None = None


class ApInvoiceStubOut(ApInvoiceStubIn):
    id: UUID


class GrnPostResult(BaseModel):
    grn_id: UUID
    posted_lines: int
    lot_ids: list[UUID]
    inventory_txn_ids: list[UUID]


# ---------------------------------------------------------------------------
# Phase MMI-GRN-OCR — GRN document upload + Gemini extraction.
# ---------------------------------------------------------------------------


_GRN_DOC_KIND = r"^(INVOICE|PACKING_LIST|DELIVERY_CHALLAN|TEST_CERTIFICATE|OTHER)$"
_GRN_DOC_OCR_STATUS = r"^(NOT_REQUESTED|PENDING|RUNNING|DONE|FAILED)$"


class GrnDocumentOut(_Base):
    """A document attached to a GRN. ``url`` is the externally-resolvable
    URL the web / mobile clients fetch the bytes from. When the storage
    backend is MinIO this is a presigned S3-style URL; when the local-fs
    fallback is in use it's ``/uploads/{key}`` on the API host."""

    id: UUID
    grn_id: UUID | None = None
    gate_entry_id: UUID | None = None
    kind: str = Field(pattern=_GRN_DOC_KIND)
    file_name: str
    mime_type: str
    size_bytes: int
    bucket: str
    object_key: str
    url: str
    uploaded_by_user_id: UUID | None = None
    ocr_status: str = Field(pattern=_GRN_DOC_OCR_STATUS)
    ocr_confidence: Decimal | None = None


class CreateGrnFromGateBody(_Base):
    """Body for ``POST /gate-entries/{id}/create-grn`` — supplies the
    receiving location (gate entries don't know which BIN the goods
    are headed for) plus optional supplier-printed refs the gate
    didn't capture."""

    number: str | None = None
    received_at_location_id: UUID
    received_date: date | None = None
    supplier_reference: str | None = None
    dc_invoice_no: str | None = None
    invoice_date: date | None = None
    order_reference_no: str | None = None
    notes: str | None = None


class GrnPatchBody(_Base):
    """Patch-style update for ``PATCH /grns/{id}``. Only keys the
    caller supplies are touched; status transitions go through the
    dedicated workflow endpoints (qa-approve / post / cancel)."""

    received_at_location_id: UUID | None = None
    received_date: date | None = None
    notes: str | None = None
    supplier_reference: str | None = None
    dc_invoice_no: str | None = None
    invoice_date: date | None = None
    order_reference_no: str | None = None


class GrnLinePatchBody(_Base):
    """Patch-style update for ``PATCH /grn-lines/{id}``. Only PENDING
    lines may be edited; ACCEPTED / REJECTED lines are immutable
    (their inventory_txn has already opened)."""

    sequence: int | None = None
    product_variant_id: UUID | None = None
    qty_primary: Decimal | None = None
    primary_uom_id: UUID | None = None
    description: str | None = None
    supplier_batch: str | None = None
    shade: str | None = None
    needs_incoming_qc: bool | None = None
    po_line_id: UUID | None = None


class GrnOcrProposedLine(_Base):
    """One Gemini-extracted GRN line, with code resolution against
    the tenant's masters already applied. Mirrors ``PoOcrProposedLine``
    but with GRN semantics — ``qty`` is *delivered* qty, not ordered."""

    sequence: int
    product_variant_id: UUID | None = None
    variant_code: str | None = None
    supplier_part_number: str | None = None
    description: str | None = None
    qty: str | None = None
    uom_id: UUID | None = None
    uom_code: str | None = None
    unit_price: str | None = None
    line_total: str | None = None


class GrnOcrProposed(_Base):
    """The full proposed-GRN body the operator reviews. ``needs`` is
    a list of human-readable fields that failed auto-resolution and
    must be picked in the review UI before save."""

    number: str
    supplier_id: UUID | None = None
    supplier_code: str | None = None
    supplier_name: str | None = None
    dc_invoice_no: str | None = None
    invoice_date: date | None = None
    received_at_location_id: UUID | None = None
    notes: str | None = None
    extracted_total: str | None = None
    lines: list[GrnOcrProposedLine] = Field(default_factory=list)


class GrnOcrScanResult(_Base):
    proposed: GrnOcrProposed
    needs: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    raw: dict | None = None
    document_id: UUID | None = None


class GrnFromOcrBody(_Base):
    """Persist the operator-edited OCR result as a DRAFT GRN. Every
    line must have ``product_variant_id`` + ``uom_id`` resolved
    (per the user's spec — block save until resolved)."""

    proposed: GrnOcrProposed
    gate_entry_id: UUID | None = None
    source_document_id: UUID | None = None
