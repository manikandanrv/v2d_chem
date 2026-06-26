"""Phase MMI-GRN-OCR — GRN creation from gate entry + Gemini Vision
extraction of supplier delivery docs.

Walks the full flow:

  1. Gate entry created + acknowledged.
  2. ``POST /gate-entries/{id}/create-grn`` derives a DRAFT GRN
     from the gate (supplier + refs pre-filled).
  3. Operator uploads an invoice — ``POST /grns/{id}/documents``
     stores it via the object_storage helper (local-fs in tests;
     MinIO in prod) and stamps a ``grn_document`` row.
  4. ``POST /grn/ocr-scan`` runs Gemini against the bytes (FakeGenaiClient
     in tests) and returns a proposed GRN body with codes resolved.
  5. Operator edits + submits — ``POST /grn/from-ocr`` persists
     the body as a DRAFT GRN + grn_line rows. Unresolved-variant
     / -UoM lines block save (per spec).
  6. Lines remain editable via PATCH while PENDING.

Negative paths: Gemini unavailable → 503; missing variant_id at
submit → 422; PATCH on an ACCEPTED line → 409.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.genai import client as genai_client


@pytest.fixture(autouse=True)
def _reset_genai_override():
    yield
    genai_client.set_client_override(None)


# ---------------------------------------------------------------------------
# Seed
# ---------------------------------------------------------------------------


def _seed(authed) -> dict:
    """Tenant + plant + warehouse + receiving store + supplier +
    yarn variant (also linked via material-supplier on SP-001)."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"OCR-{uuid.uuid4().hex[:5]}", "name": "OCR Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"OCR-P-{uuid.uuid4().hex[:5]}", "name": "Plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"OCR-W-{uuid.uuid4().hex[:5]}", "name": "WH",
    }).json()
    store = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"OCR-S-{uuid.uuid4().hex[:5]}",
        "name": "Receiving", "kind": "BIN",
    }).json()
    supplier = authed.post("/api/v1/partners/suppliers", json={
        "code": f"S-{uuid.uuid4().hex[:5]}", "name": "Acme Mills",
    }).json()
    yarn_p = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    yarn_v = authed.post("/api/v1/master/product-variants", json={
        "product_id": yarn_p["id"], "code": "YRN-30S-OCR",
        "name": "30s yarn", "base_uom_id": uoms["KG"],
    }).json()
    authed.post("/api/v1/master/material-suppliers", json={
        "product_variant_id": yarn_v["id"],
        "supplier_id": supplier["id"],
        "supplier_part_number": "SP-001",
    })
    return {
        "uoms": uoms, "plant": plant, "store": store,
        "supplier": supplier, "yarn_v": yarn_v, "kg": uoms["KG"],
    }


def _gate(authed, c) -> dict:
    body = {
        "number": f"GE-{uuid.uuid4().hex[:6]}",
        "receipt_type": "GOODS",
        "plant_id": c["plant"]["id"],
        "supplier_id": c["supplier"]["id"],
        "bill_dc_da_no": "DC-7782",
        "bill_date": str(date.today()),
        "vehicle_no": "TN-09-AB-1234",
    }
    r = authed.post("/api/v1/purchasing/gate-entries", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Gate-entry → GRN derivation
# ---------------------------------------------------------------------------


def test_create_grn_from_gate_entry_prefills_supplier_and_refs(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/acknowledge")

    r = authed.post(
        f"/api/v1/purchasing/gate-entries/{ge['id']}/create-grn",
        json={"received_at_location_id": c["store"]["id"]},
    )
    assert r.status_code == 201, r.text
    grn = r.json()
    assert grn["supplier_id"] == c["supplier"]["id"]
    assert grn["gate_entry_id"] == ge["id"]
    assert grn["dc_invoice_no"] == ge["bill_dc_da_no"]
    assert grn["status"] == "DRAFT"

    # Gate has flipped to GRN_CREATED.
    after = authed.get(f"/api/v1/purchasing/gate-entries/{ge['id']}").json()
    assert after["status"] == "GRN_CREATED"


def test_create_grn_from_gate_with_no_supplier_409(authed):
    c = _seed(authed)
    # Gate without supplier — walk-in courier.
    body = {
        "number": f"GE-{uuid.uuid4().hex[:6]}",
        "receipt_type": "COURIER",
        "supplier_customer": "Random vendor",
    }
    ge = authed.post("/api/v1/purchasing/gate-entries", json=body).json()
    authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/acknowledge")

    r = authed.post(
        f"/api/v1/purchasing/gate-entries/{ge['id']}/create-grn",
        json={"received_at_location_id": c["store"]["id"]},
    )
    assert r.status_code == 409, r.text
    assert "supplier" in r.json()["detail"]


def test_create_grn_from_closed_gate_409(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/cancel")
    r = authed.post(
        f"/api/v1/purchasing/gate-entries/{ge['id']}/create-grn",
        json={"received_at_location_id": c["store"]["id"]},
    )
    assert r.status_code == 409, r.text


# ---------------------------------------------------------------------------
# Document upload + listing (storage abstraction smoke test)
# ---------------------------------------------------------------------------


def test_upload_grn_document_returns_url_and_lists(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/acknowledge")
    grn = authed.post(
        f"/api/v1/purchasing/gate-entries/{ge['id']}/create-grn",
        json={"received_at_location_id": c["store"]["id"]},
    ).json()

    r = authed.client.post(
        f"/api/v1/purchasing/grns/{grn['id']}/documents",
        headers=authed.headers(),
        files={"file": ("invoice.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
        data={"kind": "INVOICE"},
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["kind"] == "INVOICE"
    assert doc["mime_type"] == "image/png"
    assert doc["size_bytes"] > 0
    assert doc["url"].startswith("/uploads/") or doc["url"].startswith("http")

    listed = authed.get(f"/api/v1/purchasing/grns/{grn['id']}/documents").json()
    assert any(d["id"] == doc["id"] for d in listed)

    # File-fetch fallback works (local-fs backend).
    if doc["url"].startswith("/uploads/"):
        blob = authed.client.get(doc["url"])
        assert blob.status_code == 200
        assert blob.content.startswith(b"\x89PNG")


# ---------------------------------------------------------------------------
# Gemini OCR — happy path
# ---------------------------------------------------------------------------


def test_ocr_scan_resolves_supplier_and_variants(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    fake = genai_client.FakeGenaiClient(json_image_responses=[{
        "dc_invoice_no": "INV-2026-001",
        "invoice_date": "2026-05-15",
        "supplier_code": c["supplier"]["code"],
        "supplier_name": c["supplier"]["name"],
        "currency": "INR",
        "extracted_total": 7200,
        "lines": [
            {
                "sequence": 1,
                "variant_code": "YRN-30S-OCR",
                "qty": 50,
                "uom_code": "KG",
                "unit_price": 120,
                "line_total": 6000,
            },
            {
                "sequence": 2,
                "supplier_part_number": "SP-001",
                "description": "30s yarn (extra)",
                "qty": 10,
                "uom_code": "KG",
                "unit_price": 120,
                "line_total": 1200,
            },
        ],
    }])
    genai_client.set_client_override(fake)

    r = authed.client.post(
        "/api/v1/purchasing/grn/ocr-scan",
        headers=authed.headers(),
        files={"file": ("inv.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
        data={"kind": "INVOICE", "gate_entry_id": ge["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["needs"] == []
    assert body["confidence"] > 0.5
    prop = body["proposed"]
    assert prop["supplier_id"] == c["supplier"]["id"]  # hinted from gate
    assert prop["dc_invoice_no"] == "INV-2026-001"
    assert len(prop["lines"]) == 2
    assert prop["lines"][0]["product_variant_id"] == c["yarn_v"]["id"]
    assert prop["lines"][1]["product_variant_id"] == c["yarn_v"]["id"]  # via SP-001
    # The OCR also persisted a grn_document row.
    assert body["document_id"] is not None


def test_from_ocr_persists_draft_grn(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    fake = genai_client.FakeGenaiClient(json_image_responses=[{
        "dc_invoice_no": "INV-OCR-2",
        "supplier_code": c["supplier"]["code"],
        "lines": [{
            "variant_code": "YRN-30S-OCR", "qty": 25, "uom_code": "KG",
            "unit_price": 120, "line_total": 3000,
        }],
    }])
    genai_client.set_client_override(fake)

    scanned = authed.client.post(
        "/api/v1/purchasing/grn/ocr-scan",
        headers=authed.headers(),
        files={"file": ("inv.png", b"\x89PNG", "image/png")},
        data={"kind": "INVOICE", "gate_entry_id": ge["id"]},
    ).json()

    proposal = scanned["proposed"]
    proposal["received_at_location_id"] = c["store"]["id"]

    r = authed.post("/api/v1/purchasing/grn/from-ocr", json={
        "proposed": proposal,
        "gate_entry_id": ge["id"],
        "source_document_id": scanned["document_id"],
    })
    assert r.status_code == 201, r.text
    grn = r.json()
    assert grn["status"] == "DRAFT"
    assert grn["supplier_id"] == c["supplier"]["id"]
    assert grn["gate_entry_id"] == ge["id"]

    # Lines were written.
    lines = [l for l in authed.get("/api/v1/purchasing/grn-lines").json()
             if l["grn_id"] == grn["id"]]
    assert len(lines) == 1
    assert lines[0]["product_variant_id"] == c["yarn_v"]["id"]
    assert lines[0]["item_status"] == "PENDING"


# ---------------------------------------------------------------------------
# Resolution failures + block-save guard
# ---------------------------------------------------------------------------


def test_from_ocr_blocks_save_when_variant_unresolved(authed):
    c = _seed(authed)
    r = authed.post("/api/v1/purchasing/grn/from-ocr", json={
        "proposed": {
            "number": "GRN-X",
            "supplier_id": c["supplier"]["id"],
            "received_at_location_id": c["store"]["id"],
            "lines": [{
                "sequence": 1,
                "product_variant_id": None,
                "uom_id": c["kg"],
                "qty": "5",
                "description": "Some item Gemini couldn't match",
            }],
        },
    })
    assert r.status_code == 422, r.text
    assert "variant" in r.json()["detail"].lower()


def test_from_ocr_blocks_save_when_uom_unresolved(authed):
    c = _seed(authed)
    r = authed.post("/api/v1/purchasing/grn/from-ocr", json={
        "proposed": {
            "number": "GRN-Y",
            "supplier_id": c["supplier"]["id"],
            "received_at_location_id": c["store"]["id"],
            "lines": [{
                "sequence": 1,
                "product_variant_id": c["yarn_v"]["id"],
                "uom_id": None,
                "qty": "5",
            }],
        },
    })
    assert r.status_code == 422, r.text


def test_ocr_scan_returns_503_when_gemini_unavailable(authed, monkeypatch):
    monkeypatch.delenv("V2DTEX_GEMINI_API_KEY", raising=False)
    genai_client.set_client_override(None)
    r = authed.client.post(
        "/api/v1/purchasing/grn/ocr-scan",
        headers=authed.headers(),
        files={"file": ("inv.png", b"\x89PNG", "image/png")},
        data={"kind": "INVOICE"},
    )
    assert r.status_code == 503, r.text


# ---------------------------------------------------------------------------
# PATCH endpoints — edit before QA approve
# ---------------------------------------------------------------------------


def test_patch_grn_header(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/acknowledge")
    grn = authed.post(
        f"/api/v1/purchasing/gate-entries/{ge['id']}/create-grn",
        json={"received_at_location_id": c["store"]["id"]},
    ).json()

    r = authed.patch(
        f"/api/v1/purchasing/grns/{grn['id']}",
        json={"notes": "edited", "supplier_reference": "ref-99"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["notes"] == "edited"
    assert body["supplier_reference"] == "ref-99"


def test_patch_grn_line_editable_while_pending(authed):
    c = _seed(authed)
    grn = authed.post("/api/v1/purchasing/grns", json={
        "number": f"GRN-{uuid.uuid4().hex[:5]}",
        "supplier_id": c["supplier"]["id"],
        "received_at_location_id": c["store"]["id"],
    }).json()
    ln = authed.post("/api/v1/purchasing/grn-lines", json={
        "grn_id": grn["id"], "sequence": 1,
        "product_variant_id": c["yarn_v"]["id"],
        "qty_primary": "100", "primary_uom_id": c["kg"],
        "description": "Wrong desc",
    }).json()
    r = authed.patch(f"/api/v1/purchasing/grn-lines/{ln['id']}", json={
        "qty_primary": "120",
        "description": "Corrected desc after OCR review",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    from decimal import Decimal
    assert Decimal(body["qty_primary"]) == Decimal("120")
    assert body["description"] == "Corrected desc after OCR review"


def test_patch_grn_line_blocked_after_qa(authed):
    """Once QA-approve has flipped the line to ACCEPTED or REJECTED,
    edits are blocked (the inventory_txn has opened)."""
    c = _seed(authed)
    grn = authed.post("/api/v1/purchasing/grns", json={
        "number": f"GRN-{uuid.uuid4().hex[:5]}",
        "supplier_id": c["supplier"]["id"],
        "received_at_location_id": c["store"]["id"],
    }).json()
    ln = authed.post("/api/v1/purchasing/grn-lines", json={
        "grn_id": grn["id"], "sequence": 1,
        "product_variant_id": c["yarn_v"]["id"],
        "qty_primary": "5", "primary_uom_id": c["kg"],
    }).json()
    authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{ln['id']}/qa-approve",
        json={"store_location_id": c["store"]["id"], "reject_reason": "n/a"},
    )

    r = authed.patch(f"/api/v1/purchasing/grn-lines/{ln['id']}", json={"qty_primary": "9"})
    assert r.status_code == 409, r.text


def test_delete_grn_line_when_pending(authed):
    c = _seed(authed)
    grn = authed.post("/api/v1/purchasing/grns", json={
        "number": f"GRN-{uuid.uuid4().hex[:5]}",
        "supplier_id": c["supplier"]["id"],
        "received_at_location_id": c["store"]["id"],
    }).json()
    ln = authed.post("/api/v1/purchasing/grn-lines", json={
        "grn_id": grn["id"], "sequence": 1,
        "product_variant_id": c["yarn_v"]["id"],
        "qty_primary": "5", "primary_uom_id": c["kg"],
    }).json()
    r = authed.delete(f"/api/v1/purchasing/grn-lines/{ln['id']}")
    assert r.status_code == 204, r.text


def test_iam_catalog_includes_new_verbs(authed):
    ids = {a["action"] for a in authed.get("/api/v1/iam/actions").json()["actions"]}
    assert "purchasing:gate-entry.create-grn" in ids
    assert "purchasing:grn.ocr-scan" in ids
    assert "purchasing:grn.from-ocr" in ids
    assert "purchasing:grn-document.create" in ids
