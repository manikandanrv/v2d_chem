"""DRAFT-gated DELETE on finance.invoices + payments + vendor-* (May 2026 CRUD round-out).

Backend semantics:
  · ``DELETE /finance/invoices/{id}``         — DRAFT only.
  · ``DELETE /finance/vendor-invoices/{id}``  — DRAFT / MATCHED / ON_HOLD.
  · ``DELETE /finance/payments/{id}``         — DRAFT only.
  · ``DELETE /finance/vendor-payments/{id}``  — DRAFT only.

POSTED records cannot be deleted (journal entries reference them); the
operator must reverse the journal instead. Each endpoint returns a
structured 409 on status violation.
"""

from __future__ import annotations

from datetime import date


def _bootstrap_ar(authed):
    """Customer + 1 DRAFT invoice we can delete."""
    r = authed.post("/api/v1/partners/customers", json={"code": "AR-DEL", "name": "AR del"})
    cust = r.json()
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post("/api/v1/master/products", json={
        "code": "PRD-AR", "name": "AR test", "type": "ACCESSORY", "base_uom_id": uoms["PCS"],
    })
    product = r.json()
    r = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": "PRD-AR-V1", "name": "AR test V1",
        "base_uom_id": uoms["PCS"],
    })
    variant = r.json()

    r = authed.post("/api/v1/finance/invoices", json={
        "number": "AR-INV-DEL-1",
        "customer_id": cust["id"],
        "invoice_date": date.today().isoformat(),
        "lines": [{
            "sequence": 1,
            "product_variant_id": variant["id"],
            "description": "Widget",
            "qty": "10",
            "uom_id": uoms["PCS"],
            "unit_price": "100",
            "tax_rate": "0",
        }],
    })
    assert r.status_code == 201, r.text
    return {"cust": cust, "uoms": uoms, "variant": variant, "inv": r.json()}


def test_delete_draft_customer_invoice_removes_it(authed):
    ctx = _bootstrap_ar(authed)
    inv_id = ctx["inv"]["id"]

    r = authed.delete(f"/api/v1/finance/invoices/{inv_id}")
    assert r.status_code == 204, r.text

    # Disappears from the list.
    r = authed.get("/api/v1/finance/invoices")
    codes = [x["id"] for x in r.json()]
    assert inv_id not in codes


def test_delete_posted_customer_invoice_blocked_with_409(authed):
    ctx = _bootstrap_ar(authed)
    inv_id = ctx["inv"]["id"]

    # Post the invoice so it has a journal.
    r = authed.post(f"/api/v1/finance/invoices/{inv_id}/post")
    assert r.status_code == 200, r.text

    r = authed.delete(f"/api/v1/finance/invoices/{inv_id}")
    assert r.status_code == 409, r.text
    assert "POSTED" in r.json()["detail"] or "status POSTED" in r.json()["detail"]


def test_delete_draft_customer_payment(authed):
    ctx = _bootstrap_ar(authed)
    # Need a posted invoice to apply payment, but we're just deleting
    # a DRAFT payment so no application needed.
    r = authed.post("/api/v1/finance/payments", json={
        "number": "AR-PAY-DEL-1",
        "customer_id": ctx["cust"]["id"],
        "payment_date": date.today().isoformat(),
        "amount": "500",
        "method": "BANK",
    })
    assert r.status_code == 201, r.text
    pay_id = r.json()["id"]

    r = authed.delete(f"/api/v1/finance/payments/{pay_id}")
    assert r.status_code == 204, r.text


def _bootstrap_ap(authed):
    """Supplier + 1 DRAFT vendor invoice that's NO_PO_LINE so status
    stays DRAFT (MATCHED would need PO setup)."""
    r = authed.post("/api/v1/partners/suppliers", json={"code": "AP-DEL", "name": "AP supplier"})
    sup = r.json()
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post("/api/v1/finance/vendor-invoices", json={
        "number": "AP-INV-DEL-1",
        "supplier_id": sup["id"],
        "invoice_date": date.today().isoformat(),
        "lines": [{
            "sequence": 1,
            "description": "Free-text expense line (no PO)",
            "qty": "5",
            "uom_id": uoms["PCS"],
            "unit_price": "100",
            "tax_rate": "0",
        }],
    })
    assert r.status_code == 201, r.text
    return {"sup": sup, "uoms": uoms, "vinv": r.json()}


def test_delete_draft_vendor_invoice(authed):
    ctx = _bootstrap_ap(authed)
    vinv_id = ctx["vinv"]["id"]

    r = authed.delete(f"/api/v1/finance/vendor-invoices/{vinv_id}")
    assert r.status_code == 204, r.text


def test_delete_posted_vendor_invoice_blocked(authed):
    ctx = _bootstrap_ap(authed)
    vinv_id = ctx["vinv"]["id"]
    r = authed.post(f"/api/v1/finance/vendor-invoices/{vinv_id}/post")
    assert r.status_code == 200, r.text
    r = authed.delete(f"/api/v1/finance/vendor-invoices/{vinv_id}")
    assert r.status_code == 409, r.text


def test_delete_draft_vendor_payment(authed):
    ctx = _bootstrap_ap(authed)
    r = authed.post("/api/v1/finance/vendor-payments", json={
        "number": "AP-PAY-DEL-1",
        "supplier_id": ctx["sup"]["id"],
        "payment_date": date.today().isoformat(),
        "amount": "200",
        "method": "NEFT",
    })
    assert r.status_code == 201, r.text
    vpay_id = r.json()["id"]

    r = authed.delete(f"/api/v1/finance/vendor-payments/{vpay_id}")
    assert r.status_code == 204, r.text
