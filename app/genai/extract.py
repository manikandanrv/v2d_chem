"""Structured-extraction helpers.

The headline use case is parsing free-form sales-order text (an email
body, a PDF spec sheet, an inquiry chat) into the structured
SO-line-list shape the rest of the system expects. Same pattern can
be used for spec sheets / supplier confirmations / claim forms.

Without Gemini available, ``parse_so_text`` returns ``None`` and the
caller falls back to a manual entry path.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.genai import client as genai_client


@dataclass
class ParsedSoLine:
    customer_article: str | None
    variant_code: str | None
    qty: float | None
    uom_code: str | None
    requested_delivery: str | None  # ISO date string
    notes: str | None


@dataclass
class ParsedSo:
    customer_code: str | None
    po_reference: str | None
    requested_delivery: str | None
    lines: list[ParsedSoLine]
    notes: str | None
    raw_response: dict | None


_SO_SCHEMA = {
    "type": "object",
    "properties": {
        "customer_code": {"type": "string"},
        "po_reference": {"type": "string"},
        "requested_delivery": {"type": "string"},
        "notes": {"type": "string"},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "customer_article": {"type": "string"},
                    "variant_code": {"type": "string"},
                    "qty": {"type": "number"},
                    "uom_code": {"type": "string"},
                    "requested_delivery": {"type": "string"},
                    "notes": {"type": "string"},
                },
            },
        },
    },
    "required": ["lines"],
}


def parse_so_text(text: str) -> ParsedSo | None:
    """Parse free-form order text into a structured ``ParsedSo``.
    Returns ``None`` if Gemini isn't available; caller should branch
    to a manual-entry UI in that case."""
    client = genai_client.get_client()
    if client is None:
        return None

    prompt = f"""You parse textile / apparel sales orders from free-form
text and emit a clean structured object. Use exact strings the customer
provided; never invent quantities or dates. If a field is absent, omit
it. Customer-article codes (the buyer's SKU) take precedence over our
internal variant codes.

Text:
\"\"\"
{text}
\"\"\"
"""
    try:
        body = client.generate_json(
            model="gemini-2.5-pro",
            prompt=prompt,
            schema=_SO_SCHEMA,
        )
    except Exception:
        return None

    raw_lines = body.get("lines") or []
    lines = [
        ParsedSoLine(
            customer_article=ln.get("customer_article"),
            variant_code=ln.get("variant_code"),
            qty=ln.get("qty"),
            uom_code=ln.get("uom_code"),
            requested_delivery=ln.get("requested_delivery"),
            notes=ln.get("notes"),
        )
        for ln in raw_lines
        if isinstance(ln, dict)
    ]
    return ParsedSo(
        customer_code=body.get("customer_code"),
        po_reference=body.get("po_reference"),
        requested_delivery=body.get("requested_delivery"),
        lines=lines,
        notes=body.get("notes"),
        raw_response=body,
    )


# ---------------------------------------------------------------------------
# Phase MMI-I — PO vision-scan
# ---------------------------------------------------------------------------


@dataclass
class ParsedPoLine:
    """One extracted line from a PO image."""

    sequence: int | None
    variant_code: str | None       # our internal SKU if printed on the PO
    supplier_part_number: str | None
    description: str | None
    qty: float | None
    uom_code: str | None
    unit_price: float | None
    line_total: float | None


@dataclass
class ParsedPo:
    """Top-level extracted purchase order. Codes are extracted
    verbatim; the resolution step (supplier code → supplier_id,
    variant code → variant_id) happens in the orchestrator."""

    number: str | None
    supplier_code: str | None
    supplier_name: str | None
    currency: str | None
    order_date: str | None         # ISO date
    expected_delivery: str | None  # ISO date
    notes: str | None
    lines: list[ParsedPoLine]
    extracted_total: float | None
    raw_response: dict | None


_PO_SCHEMA = {
    "type": "object",
    "properties": {
        "number": {"type": "string"},
        "supplier_code": {"type": "string"},
        "supplier_name": {"type": "string"},
        "currency": {"type": "string"},
        "order_date": {"type": "string"},
        "expected_delivery": {"type": "string"},
        "notes": {"type": "string"},
        "extracted_total": {"type": "number"},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "sequence": {"type": "integer"},
                    "variant_code": {"type": "string"},
                    "supplier_part_number": {"type": "string"},
                    "description": {"type": "string"},
                    "qty": {"type": "number"},
                    "uom_code": {"type": "string"},
                    "unit_price": {"type": "number"},
                    "line_total": {"type": "number"},
                },
            },
        },
    },
    "required": ["lines"],
}


_PO_PROMPT = """You read a purchase-order document (image or PDF
page) and extract the structured fields below. Use exact strings
the buyer typed; never invent quantities, dates, or prices. If a
field is absent, omit it. Conventions:

  - ``number``      — the PO document number printed at the top
                      (e.g. "PO-2026-W20-0042").
  - ``supplier_code`` — internal supplier code if printed
                      (otherwise omit and rely on ``supplier_name``
                      for fuzzy matching downstream).
  - ``supplier_name`` — supplier company name from the header.
  - ``currency``    — 3-letter ISO code (INR / USD / EUR / etc.).
  - ``order_date``  — issuance date as ``YYYY-MM-DD``.
  - ``expected_delivery`` — buyer's delivery deadline, ISO date.
  - ``lines``        — one row per line item. ``variant_code`` is
                      our internal SKU if printed; ``supplier_part_number``
                      is the supplier's part code if printed.
                      ``qty`` + ``uom_code`` come from the qty
                      column; ``unit_price`` from the rate column;
                      ``line_total`` from the amount column.
  - ``extracted_total`` — the grand total printed at the bottom.

Return JSON only."""


def parse_po_image(image_bytes: bytes, mime_type: str) -> ParsedPo | None:
    """Vision-extract a PO from an uploaded file (image or PDF
    page). Returns ``None`` when Gemini isn't available so the
    caller can branch to a manual-entry path."""
    client = genai_client.get_client()
    if client is None:
        return None

    try:
        body = client.generate_json_from_image(
            model="gemini-2.5-pro",
            prompt=_PO_PROMPT,
            schema=_PO_SCHEMA,
            image_bytes=image_bytes,
            mime_type=mime_type,
        )
    except Exception:
        return None

    raw_lines = body.get("lines") or []
    lines = [
        ParsedPoLine(
            sequence=ln.get("sequence"),
            variant_code=ln.get("variant_code"),
            supplier_part_number=ln.get("supplier_part_number"),
            description=ln.get("description"),
            qty=ln.get("qty"),
            uom_code=ln.get("uom_code"),
            unit_price=ln.get("unit_price"),
            line_total=ln.get("line_total"),
        )
        for ln in raw_lines
        if isinstance(ln, dict)
    ]
    return ParsedPo(
        number=body.get("number"),
        supplier_code=body.get("supplier_code"),
        supplier_name=body.get("supplier_name"),
        currency=body.get("currency"),
        order_date=body.get("order_date"),
        expected_delivery=body.get("expected_delivery"),
        notes=body.get("notes"),
        lines=lines,
        extracted_total=body.get("extracted_total"),
        raw_response=body,
    )


# ---------------------------------------------------------------------------
# Phase MMI-GRN-OCR — Goods Receipt / Invoice / Packing-list vision-scan.
# Shape mirrors PO extraction but with GRN semantics: ``dc_invoice_no`` +
# ``invoice_date`` are the supplier-printed references, and ``qty`` is the
# *delivered* quantity (not ordered).
# ---------------------------------------------------------------------------


@dataclass
class ParsedGrnLine:
    sequence: int | None
    variant_code: str | None
    supplier_part_number: str | None
    description: str | None
    qty: float | None
    uom_code: str | None
    unit_price: float | None
    line_total: float | None


@dataclass
class ParsedGrn:
    dc_invoice_no: str | None
    invoice_date: str | None
    supplier_code: str | None
    supplier_name: str | None
    currency: str | None
    notes: str | None
    extracted_total: float | None
    lines: list[ParsedGrnLine]
    raw_response: dict | None


_GRN_SCHEMA = {
    "type": "object",
    "properties": {
        "dc_invoice_no":   {"type": "string"},
        "invoice_date":    {"type": "string"},
        "supplier_code":   {"type": "string"},
        "supplier_name":   {"type": "string"},
        "currency":        {"type": "string"},
        "notes":           {"type": "string"},
        "extracted_total": {"type": "number"},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "sequence":             {"type": "integer"},
                    "variant_code":         {"type": "string"},
                    "supplier_part_number": {"type": "string"},
                    "description":          {"type": "string"},
                    "qty":                  {"type": "number"},
                    "uom_code":             {"type": "string"},
                    "unit_price":           {"type": "number"},
                    "line_total":           {"type": "number"},
                },
            },
        },
    },
    "required": ["lines"],
}


_GRN_PROMPT = """You read a supplier-side delivery document (a tax
invoice, packing list, or delivery challan — image or PDF page) and
extract the structured fields below. Use exact strings the supplier
typed; never invent quantities or prices. If a field is absent,
omit it. Conventions:

  - ``dc_invoice_no`` — the supplier's invoice / DC / DA number
                        printed at the top.
  - ``invoice_date``  — the supplier's invoice date as
                        ``YYYY-MM-DD``.
  - ``supplier_code`` / ``supplier_name`` — from the supplier
                        letterhead.
  - ``currency``       — 3-letter ISO code (INR / USD / EUR / etc.).
  - ``lines``          — one row per line item. ``qty`` is the
                         *delivered* qty (not ordered); ``uom_code``
                         is its unit (KG / M / PCS / …).
                         ``supplier_part_number`` is the supplier's
                         SKU code if printed (this is how V2D's MI-1
                         material-supplier M:N resolves to our
                         variant); ``variant_code`` is our internal
                         code if the supplier helpfully printed it.
                         ``description`` is the free-text label
                         (we'll show it to the operator so they can
                         pick the right variant if auto-match fails).
                         ``unit_price`` from the rate column;
                         ``line_total`` from the amount column.
  - ``extracted_total`` — the printed grand total.

Return JSON only."""


def parse_grn_image(image_bytes: bytes, mime_type: str) -> ParsedGrn | None:
    """Vision-extract a supplier delivery doc. Returns ``None`` when
    Gemini isn't available so the caller can branch to manual entry."""
    client = genai_client.get_client()
    if client is None:
        return None

    try:
        body = client.generate_json_from_image(
            model="gemini-3.1-flash-lite",
            prompt=_GRN_PROMPT,
            schema=_GRN_SCHEMA,
            image_bytes=image_bytes,
            mime_type=mime_type,
        )
    except Exception:
        return None

    raw_lines = body.get("lines") or []
    lines = [
        ParsedGrnLine(
            sequence=ln.get("sequence"),
            variant_code=ln.get("variant_code"),
            supplier_part_number=ln.get("supplier_part_number"),
            description=ln.get("description"),
            qty=ln.get("qty"),
            uom_code=ln.get("uom_code"),
            unit_price=ln.get("unit_price"),
            line_total=ln.get("line_total"),
        )
        for ln in raw_lines
        if isinstance(ln, dict)
    ]
    return ParsedGrn(
        dc_invoice_no=body.get("dc_invoice_no"),
        invoice_date=body.get("invoice_date"),
        supplier_code=body.get("supplier_code"),
        supplier_name=body.get("supplier_name"),
        currency=body.get("currency"),
        notes=body.get("notes"),
        extracted_total=body.get("extracted_total"),
        lines=lines,
        raw_response=body,
    )
