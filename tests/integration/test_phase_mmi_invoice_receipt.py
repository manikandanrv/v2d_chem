"""Phase MMI-INVOICE — scan-invoice → receive stock → Accounts Payable.

The Gemini-Vision extraction is exercised elsewhere; here we feed the
commit endpoint a hand-built *proposed* body (the shape the OCR scan
returns) and assert the end-to-end side effects: supplier + item
auto-create, stock RECEIPT into the chosen store, and a vendor invoice
landing in AP.
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _store(authed):
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"O-{uuid.uuid4().hex[:5]}", "name": "K", "kind": "COMPANY"}).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"P-{uuid.uuid4().hex[:5]}", "name": "K", "org_unit_id": org["id"]}).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"W-{uuid.uuid4().hex[:5]}", "name": "W"}).json()
    return authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "MAIN-STORE", "name": "Main store", "kind": "BIN"}).json()


def _uoms(authed):
    have = {u["code"] for u in authed.get("/api/v1/base/uoms").json()}
    for code, name, dim, base in [("KG", "Kilogram", "MASS", True), ("PCS", "Pieces", "COUNT", True)]:
        if code not in have:
            authed.post("/api/v1/base/uoms", json={
                "code": code, "name": name, "dimension": dim, "is_base": base})


def test_scan_invoice_receives_stock_and_creates_payable(authed):
    store = _store(authed)
    _uoms(authed)

    # Proposed body as the OCR scan would return it — supplier + an item
    # that don't exist yet (handwritten banana-leaf bill).
    proposed = {
        "number": "GRN-OCR-TEST",
        "supplier_id": None,
        "supplier_code": None,
        "supplier_name": "V. Sangeetha Velu",
        "dc_invoice_no": "44",
        "invoice_date": "2026-05-26",
        "lines": [
            {
                "sequence": 1,
                "product_variant_id": None,
                "variant_code": None,
                "description": "Banana Leaf",
                "qty": "3",
                "uom_id": None,
                "uom_code": "PCS",
                "unit_price": "3500",
                "line_total": "10500",
            },
        ],
    }
    r = authed.post("/api/v1/purchasing/invoice-receipt/commit", json={
        "proposed": proposed, "location_code": "MAIN-STORE", "auto_create": True,
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["supplier_created"] is True
    assert len(body["created_items"]) == 1
    assert len(body["received"]) == 1
    assert Decimal(body["total"]) == Decimal("10500")
    new_variant = body["created_items"][0]["variant_code"]

    # Stock was received into the store.
    balances = authed.get("/api/v1/inventory/balances").json()
    variants = {v["id"]: v for v in authed.get("/api/v1/master/product-variants").json()}
    got = [
        b for b in balances
        if b["location_id"] == store["id"]
        and variants.get(b["product_variant_id"], {}).get("code") == new_variant
    ]
    assert got and Decimal(got[0]["qty_primary"]) == Decimal("3")

    # The bill is in Accounts Payable (finance) and the enriched list.
    fin = authed.get("/api/v1/finance/vendor-invoices").json()
    assert any(v["id"] == body["vendor_invoice_id"] for v in fin)

    enriched = authed.get("/api/v1/purchasing/vendor-invoices").json()
    inv = next(v for v in enriched if v["id"] == body["vendor_invoice_id"])
    assert inv["supplier_name"] == "V. Sangeetha Velu"
    assert Decimal(inv["total"]) == Decimal("10500")
    assert len(inv["lines"]) == 1
    assert len(inv["received"]) == 1
    assert Decimal(inv["received"][0]["qty"]) == Decimal("3")


def test_scan_invoice_matches_existing_supplier_and_item(authed):
    store = _store(authed)
    _uoms(authed)
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}

    # Pre-existing supplier + item.
    sup = authed.post("/api/v1/partners/suppliers", json={
        "code": "ARUNA", "name": "S. Aruna & Co"})
    assert sup.status_code in (200, 201), sup.text
    prod = authed.post("/api/v1/master/products", json={
        "code": f"GN-{uuid.uuid4().hex[:5]}", "name": "Groundnut",
        "type": "RAW", "base_uom_id": uoms["KG"]}).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": prod["id"], "code": "GROUNDNUT-V1",
        "name": "Groundnut (manila)", "base_uom_id": uoms["KG"]}).json()

    proposed = {
        "supplier_name": "S. Aruna",  # fuzzy → matches "S. Aruna & Co"
        "dc_invoice_no": "1578",
        "invoice_date": "2026-05-25",
        "lines": [{
            "sequence": 1,
            "description": "Groundnut (manila)",  # fuzzy → matches the variant
            "qty": "30", "uom_code": "KG",
            "unit_price": "150", "line_total": "4500",
        }],
    }
    r = authed.post("/api/v1/purchasing/invoice-receipt/commit", json={
        "proposed": proposed, "location_code": "MAIN-STORE", "auto_create": True,
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["supplier_created"] is False        # matched existing
    assert body["created_items"] == []              # matched existing
    assert body["received"][0]["variant_code"] == "GROUNDNUT-V1"

    balances = authed.get("/api/v1/inventory/balances").json()
    got = next(
        b for b in balances
        if b["location_id"] == store["id"] and b["product_variant_id"] == variant["id"]
    )
    assert Decimal(got["qty_primary"]) == Decimal("30")
