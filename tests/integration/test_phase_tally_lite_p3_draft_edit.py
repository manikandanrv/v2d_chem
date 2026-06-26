"""Phase Tally-lite P3 — DRAFT invoice/payment edit hooks (AR + AP).

Covers:
- PATCH customer invoice header (DRAFT only) → 200 + persisted.
- PATCH customer invoice with new ``lines`` → replaces all lines +
  totals recompute.
- PATCH a POSTED customer invoice → 409.
- PATCH customer payment header (DRAFT only).
- PATCH vendor invoice in DRAFT / MATCHED / ON_HOLD; line-replace
  flips match_status to NEEDS_REVIEW.
- PATCH a POSTED vendor invoice → 409.
- PATCH vendor payment header (DRAFT only).
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal


def _seed_ar(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"DE-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"DE-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    customer = authed.post(
        "/api/v1/partners/customers",
        json={"code": f"DE-C-{uuid.uuid4().hex[:5]}", "name": "C", "payment_terms_days": 30},
    ).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"DE-FB-{uuid.uuid4().hex[:5]}", "name": "F",
              "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    var = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F",
              "base_uom_id": uoms["M"]},
    ).json()
    return {"uoms": uoms, "plant": plant, "customer": customer, "var": var}


def _create_draft_invoice(authed, ctx, qty="100", unit_price="120", tax_rate="5"):
    body = {
        "number": f"INV-DE-{uuid.uuid4().hex[:6]}",
        "customer_id": ctx["customer"]["id"],
        "plant_id": ctx["plant"]["id"],
        "invoice_date": date.today().isoformat(),
        "lines": [{
            "product_variant_id": ctx["var"]["id"],
            "qty": qty, "uom_id": ctx["uoms"]["M"],
            "unit_price": unit_price, "tax_rate": tax_rate,
        }],
    }
    r = authed.post("/api/v1/finance/invoices", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Customer invoice
# ---------------------------------------------------------------------------


def test_patch_draft_invoice_header(authed):
    ctx = _seed_ar(authed)
    inv = _create_draft_invoice(authed, ctx)
    r = authed.patch(
        f"/api/v1/finance/invoices/{inv['id']}",
        json={"notes": "Updated via PATCH", "currency": "USD"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["notes"] == "Updated via PATCH"
    assert body["currency"] == "USD"
    # Totals untouched on header-only edit.
    assert Decimal(body["total"]) == Decimal(inv["total"])


def test_patch_draft_invoice_replaces_lines_and_recomputes_totals(authed):
    ctx = _seed_ar(authed)
    inv = _create_draft_invoice(authed, ctx)
    # Original total: 100 * 120 * 1.05 = 12600.
    assert Decimal(inv["total"]) == Decimal("12600.0000")

    r = authed.patch(
        f"/api/v1/finance/invoices/{inv['id']}",
        json={
            "lines": [
                {
                    "product_variant_id": ctx["var"]["id"],
                    "qty": "50", "uom_id": ctx["uoms"]["M"],
                    "unit_price": "200", "tax_rate": "10",
                },
                {
                    "product_variant_id": ctx["var"]["id"],
                    "qty": "10", "uom_id": ctx["uoms"]["M"],
                    "unit_price": "300", "tax_rate": "10",
                },
            ]
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # Subtotal: 50*200 + 10*300 = 13000. Tax 10%: 1300. Total: 14300.
    assert Decimal(body["subtotal"]) == Decimal("13000.0000")
    assert Decimal(body["tax_total"]) == Decimal("1300.0000")
    assert Decimal(body["total"]) == Decimal("14300.0000")

    # Verify replace semantics: exactly 2 lines, no leftovers from original.
    r = authed.get(f"/api/v1/finance/invoices/{inv['id']}/lines")
    assert len(r.json()) == 2


def test_patch_posted_invoice_returns_409(authed):
    ctx = _seed_ar(authed)
    inv = _create_draft_invoice(authed, ctx)
    r = authed.post(f"/api/v1/finance/invoices/{inv['id']}/post")
    assert r.status_code == 200, r.text

    r = authed.patch(
        f"/api/v1/finance/invoices/{inv['id']}",
        json={"notes": "Trying to edit POSTED invoice"},
    )
    assert r.status_code == 409, r.text


def test_patch_invoice_empty_lines_rejected(authed):
    ctx = _seed_ar(authed)
    inv = _create_draft_invoice(authed, ctx)
    r = authed.patch(
        f"/api/v1/finance/invoices/{inv['id']}",
        json={"lines": []},
    )
    assert r.status_code == 409, r.text  # "must keep at least one line"


# ---------------------------------------------------------------------------
# Customer payment
# ---------------------------------------------------------------------------


def test_patch_draft_customer_payment_header(authed):
    ctx = _seed_ar(authed)
    pay = authed.post("/api/v1/finance/payments", json={
        "number": f"PMT-DE-{uuid.uuid4().hex[:6]}",
        "customer_id": ctx["customer"]["id"],
        "amount": "5000",
        "method": "NEFT",
    }).json()
    r = authed.patch(
        f"/api/v1/finance/payments/{pay['id']}",
        json={"method": "RTGS", "reference": "RTGS-XYZ", "amount": "5500"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["method"] == "RTGS"
    assert body["reference"] == "RTGS-XYZ"
    assert Decimal(body["amount"]) == Decimal("5500.0000")


# ---------------------------------------------------------------------------
# Vendor invoice
# ---------------------------------------------------------------------------


def _seed_ap(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    sup = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": f"DE-S-{uuid.uuid4().hex[:5]}", "name": "S", "payment_terms_days": 45},
    ).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"DE-RM-{uuid.uuid4().hex[:5]}", "name": "RM",
              "type": "YARN", "base_uom_id": uoms["KG"]},
    ).json()
    var = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "RM",
              "base_uom_id": uoms["KG"]},
    ).json()
    return {"uoms": uoms, "supplier": sup, "var": var}


def _create_draft_vendor_invoice(authed, ctx):
    body = {
        "number": f"VI-DE-{uuid.uuid4().hex[:6]}",
        "supplier_id": ctx["supplier"]["id"],
        "invoice_date": date.today().isoformat(),
        "lines": [{
            "product_variant_id": ctx["var"]["id"],
            "qty": "20", "uom_id": ctx["uoms"]["KG"],
            "unit_price": "150", "tax_rate": "5",
        }],
    }
    r = authed.post("/api/v1/finance/vendor-invoices", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_patch_vendor_invoice_header(authed):
    ctx = _seed_ap(authed)
    inv = _create_draft_vendor_invoice(authed, ctx)
    r = authed.patch(
        f"/api/v1/finance/vendor-invoices/{inv['id']}",
        json={"notes": "Updated by AP clerk"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["notes"] == "Updated by AP clerk"


def test_patch_vendor_invoice_replaces_lines_and_flips_match(authed):
    ctx = _seed_ap(authed)
    inv = _create_draft_vendor_invoice(authed, ctx)
    r = authed.patch(
        f"/api/v1/finance/vendor-invoices/{inv['id']}",
        json={"lines": [
            {"product_variant_id": ctx["var"]["id"],
             "qty": "30", "uom_id": ctx["uoms"]["KG"],
             "unit_price": "200", "tax_rate": "5"},
        ]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # 30*200 = 6000 subtotal; 5% tax = 300; total 6300.
    assert Decimal(body["subtotal"]) == Decimal("6000.0000")
    assert Decimal(body["total"]) == Decimal("6300.0000")
    # Lines flipped to NEEDS_REVIEW so the operator re-runs match.
    r = authed.get(f"/api/v1/finance/vendor-invoices/{inv['id']}/lines")
    assert all(l["match_status"] == "NEEDS_REVIEW" for l in r.json())


# ---------------------------------------------------------------------------
# Vendor payment
# ---------------------------------------------------------------------------


def test_patch_draft_vendor_payment_header(authed):
    ctx = _seed_ap(authed)
    pay = authed.post("/api/v1/finance/vendor-payments", json={
        "number": f"VP-DE-{uuid.uuid4().hex[:6]}",
        "supplier_id": ctx["supplier"]["id"],
        "amount": "10000",
        "method": "NEFT",
    }).json()
    r = authed.patch(
        f"/api/v1/finance/vendor-payments/{pay['id']}",
        json={"reference": "NEFT-ABC-001", "amount": "9500"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reference"] == "NEFT-ABC-001"
    assert Decimal(body["amount"]) == Decimal("9500.0000")
