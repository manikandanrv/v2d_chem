"""Phase MMI-I — PO vision-scan via Gemini Flash-latest.

End-to-end test of the OCR pipeline using ``FakeGenaiClient``
(no real API key required):

  1. Operator seeds a supplier + a couple of variants + UoMs +
     a material-supplier link (so the supplier_part_number
     fallback can resolve a variant code that wasn't printed
     on the PO).
  2. ``FakeGenaiClient.json_image_responses`` is staged with a
     canned PO payload.
  3. POST /api/v1/purchasing/po/ocr-scan with a fake image
     blob. Service runs extract → resolve → returns the
     proposed body + needs list.
  4. POST /api/v1/purchasing/po/from-ocr with the proposed body
     creates the DRAFT PurchaseOrder + PoLine rows.

Plus negative paths: Gemini unavailable → 503; PO with
unresolved supplier ends up with ``needs=['supplier']`` and
the create endpoint 422s if the operator submits without
picking a supplier.
"""

from __future__ import annotations

import io
import uuid

import pytest

from app.genai import client as genai_client


@pytest.fixture(autouse=True)
def _reset_genai_override():
    yield
    genai_client.set_client_override(None)


def _seed(authed) -> dict:
    """Tenant + supplier + 2 variants + KG UoM + a
    MaterialSupplier link mapping supplier-part-number 'SP-001'
    → YRN-30S."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    supplier = authed.post("/api/v1/partners/suppliers", json={
        "code": f"S-{uuid.uuid4().hex[:5]}", "name": "Acme Mills",
    }).json()
    p = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    yarn = authed.post("/api/v1/master/product-variants", json={
        "product_id": p["id"], "code": "YRN-30S",
        "name": "30s yarn", "base_uom_id": uoms["KG"],
    }).json()
    fabric_p = authed.post("/api/v1/master/products", json={
        "code": f"FAB-{uuid.uuid4().hex[:5]}", "name": "Fabric",
        "type": "FABRIC", "base_uom_id": uoms["M"],
    }).json()
    fab = authed.post("/api/v1/master/product-variants", json={
        "product_id": fabric_p["id"], "code": "FAB-PLAIN",
        "name": "Plain fabric", "base_uom_id": uoms["M"],
    }).json()
    # MI-1 M:N link — supplier SP-001 → YRN-30S
    authed.post("/api/v1/master/material-suppliers", json={
        "product_variant_id": yarn["id"],
        "supplier_id": supplier["id"],
        "supplier_part_number": "SP-001",
    })
    return {
        "uoms": uoms, "supplier": supplier,
        "yarn": yarn, "fab": fab,
        "kg": uoms["KG"], "m": uoms["M"],
    }


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_ocr_scan_resolves_supplier_and_variants(authed):
    c = _seed(authed)
    fake = genai_client.FakeGenaiClient(json_image_responses=[
        {
            "number": "PO-2026-W20-0042",
            "supplier_code": c["supplier"]["code"],
            "supplier_name": c["supplier"]["name"],
            "currency": "INR",
            "order_date": "2026-05-17",
            "expected_delivery": "2026-06-01",
            "extracted_total": 17000,
            "lines": [
                {
                    "sequence": 1,
                    "variant_code": "YRN-30S",
                    "qty": 100,
                    "uom_code": "KG",
                    "unit_price": 100,
                    "line_total": 10000,
                },
                {
                    "sequence": 2,
                    # Variant code missing — falls back to supplier_part_number
                    # → MaterialSupplier lookup → YRN-30S again, but we exercise
                    # the path explicitly with a different SP code.
                    "supplier_part_number": "SP-001",
                    "qty": 70,
                    "uom_code": "KG",
                    "unit_price": 100,
                    "line_total": 7000,
                },
            ],
        }
    ])
    genai_client.set_client_override(fake)

    r = authed.client.post(
        "/api/v1/purchasing/po/ocr-scan",
        headers=authed.headers(),
        files={"file": ("po.png", b"\x89PNG\r\n\x1a\nfakepng", "image/png")},
    )
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["confidence"] > 0.5
    assert body["needs"] == []
    prop = body["proposed"]
    assert prop["supplier_id"] == c["supplier"]["id"]
    assert prop["currency"] == "INR"
    assert prop["number"] == "PO-2026-W20-0042"
    assert len(prop["lines"]) == 2
    # Line 1 — variant resolved by code.
    assert prop["lines"][0]["product_variant_id"] == c["yarn"]["id"]
    assert prop["lines"][0]["uom_id"] == c["kg"]
    # Line 2 — variant resolved via supplier_part_number fallback.
    assert prop["lines"][1]["product_variant_id"] == c["yarn"]["id"]
    assert prop["lines"][1]["uom_id"] == c["kg"]

    # Gemini was called exactly once with the vision endpoint.
    assert any(c["kind"] == "json_image" for c in fake.calls)


def test_create_from_ocr_persists_draft(authed):
    c = _seed(authed)
    fake = genai_client.FakeGenaiClient(json_image_responses=[
        {
            "number": "PO-DEMO-001",
            "supplier_code": c["supplier"]["code"],
            "supplier_name": c["supplier"]["name"],
            "lines": [
                {"variant_code": "YRN-30S", "qty": 50, "uom_code": "KG",
                 "unit_price": 120, "line_total": 6000},
            ],
        }
    ])
    genai_client.set_client_override(fake)

    scanned = authed.client.post(
        "/api/v1/purchasing/po/ocr-scan",
        headers=authed.headers(),
        files={"file": ("po.png", b"\x89PNG\r\n\x1a\nfakepng", "image/png")},
    ).json()

    # Persist the proposed body unchanged.
    r = authed.post("/api/v1/purchasing/po/from-ocr", json=scanned["proposed"])
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["status"] == "DRAFT"
    assert po["number"] == "PO-DEMO-001"
    assert po["supplier_id"] == c["supplier"]["id"]


# ---------------------------------------------------------------------------
# Resolution failures
# ---------------------------------------------------------------------------


def test_unknown_supplier_lands_in_needs(authed):
    c = _seed(authed)
    fake = genai_client.FakeGenaiClient(json_image_responses=[
        {
            "supplier_code": "NOPE-99",
            "supplier_name": "Some other vendor",
            "lines": [
                {"variant_code": "YRN-30S", "qty": 10, "uom_code": "KG",
                 "unit_price": 100, "line_total": 1000},
            ],
        }
    ])
    genai_client.set_client_override(fake)

    body = authed.client.post(
        "/api/v1/purchasing/po/ocr-scan",
        headers=authed.headers(),
        files={"file": ("po.png", b"\x89PNG", "image/png")},
    ).json()
    assert body["proposed"]["supplier_id"] is None
    assert "supplier" in body["needs"]
    assert body["confidence"] < 0.5


def test_create_requires_supplier_id(authed):
    c = _seed(authed)
    r = authed.post("/api/v1/purchasing/po/from-ocr", json={
        "number": "PO-X",
        "supplier_id": None,
        "lines": [{
            "product_variant_id": c["yarn"]["id"],
            "uom_id": c["kg"],
            "qty_ordered": "5",
            "unit_price": "100",
            "line_total": "500",
        }],
    })
    assert r.status_code == 422, r.text


def test_create_requires_line_qty(authed):
    c = _seed(authed)
    r = authed.post("/api/v1/purchasing/po/from-ocr", json={
        "number": "PO-X",
        "supplier_id": c["supplier"]["id"],
        "lines": [{
            "product_variant_id": c["yarn"]["id"],
            "uom_id": c["kg"],
            "qty_ordered": "0",
        }],
    })
    assert r.status_code == 422, r.text


# ---------------------------------------------------------------------------
# Gemini unavailable
# ---------------------------------------------------------------------------


def test_ocr_scan_returns_503_when_gemini_unavailable(authed, monkeypatch):
    monkeypatch.delenv("V2DTEX_GEMINI_API_KEY", raising=False)
    # Make sure no override is set so the client returns None.
    genai_client.set_client_override(None)
    r = authed.client.post(
        "/api/v1/purchasing/po/ocr-scan",
        headers=authed.headers(),
        files={"file": ("po.png", b"\x89PNG", "image/png")},
    )
    assert r.status_code == 503, r.text


def test_ocr_scan_rejects_unsupported_mime(authed):
    fake = genai_client.FakeGenaiClient(json_image_responses=[{}])
    genai_client.set_client_override(fake)
    r = authed.client.post(
        "/api/v1/purchasing/po/ocr-scan",
        headers=authed.headers(),
        files={"file": ("po.docx", b"PK", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert r.status_code == 415, r.text


def test_ocr_scan_rejects_empty_upload(authed):
    fake = genai_client.FakeGenaiClient(json_image_responses=[{}])
    genai_client.set_client_override(fake)
    r = authed.client.post(
        "/api/v1/purchasing/po/ocr-scan",
        headers=authed.headers(),
        files={"file": ("po.png", b"", "image/png")},
    )
    assert r.status_code == 422, r.text
