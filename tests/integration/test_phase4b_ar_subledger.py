"""Phase 4b — AR sub-ledger.

Covers the happy path:
  1. Create + post an invoice → balanced AR/Revenue/Tax journal lands
  2. Receive payment with applications → invoice flips to PARTIALLY_PAID
  3. Receive remaining payment → invoice flips to PAID
  4. AR aging buckets on a 45-day-old invoice ⇒ D31_60
  5. Late-payment risk cold-starts at 0 with no history
  6. Late-payment risk grows with days-late history
  7. Voice intent "Bill <customer> for shipment SH-..." drafts an invoice
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"FIN-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"FIN-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wh = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": f"WH-{uuid.uuid4().hex[:5]}", "name": "WH"},
    ).json()
    disp = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": f"DISP-{uuid.uuid4().hex[:5]}", "name": "D", "kind": "DISPATCH"},
    ).json()
    customer = authed.post(
        "/api/v1/partners/customers",
        json={"code": f"CUST-{uuid.uuid4().hex[:5]}", "name": "C", "payment_terms_days": 30},
    ).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"FB-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    var = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    return {"uoms": uoms, "plant": plant, "disp": disp, "customer": customer, "var": var}


# ---------------------------------------------------------------------------
# Invoice create + post
# ---------------------------------------------------------------------------


def test_create_and_post_invoice_emits_balanced_journal(authed):
    ctx = _seed(authed)
    body = {
        "number": f"INV-{uuid.uuid4().hex[:6]}",
        "customer_id": ctx["customer"]["id"],
        "plant_id": ctx["plant"]["id"],
        "invoice_date": date.today().isoformat(),
        "lines": [
            {
                "product_variant_id": ctx["var"]["id"],
                "qty": "100",
                "uom_id": ctx["uoms"]["M"],
                "unit_price": "120",
                "tax_rate": "5",  # 5% GST
            },
            {
                "product_variant_id": ctx["var"]["id"],
                "qty": "50",
                "uom_id": ctx["uoms"]["M"],
                "unit_price": "100",
                "tax_rate": "5",
            },
        ],
    }
    r = authed.post("/api/v1/finance/invoices", json=body)
    assert r.status_code == 201, r.text
    inv = r.json()
    # subtotal: 12000 + 5000 = 17000; tax: 600 + 250 = 850; total: 17850
    assert Decimal(inv["subtotal"]) == Decimal("17000.0000")
    assert Decimal(inv["tax_total"]) == Decimal("850.0000")
    assert Decimal(inv["total"]) == Decimal("17850.0000")
    assert inv["status"] == "DRAFT"
    assert Decimal(inv["balance"]) == Decimal("17850.0000")

    # Post → emits balanced journal
    r = authed.post(f"/api/v1/finance/invoices/{inv['id']}/post")
    assert r.status_code == 200, r.text
    posted = r.json()
    assert posted["status"] == "POSTED"
    assert posted["posted_journal_id"] is not None

    # Journal lines must balance: AR debit 17850 vs Revenue 17000 + Tax 850
    je = authed.get(f"/api/v1/finance/journal-entries/{posted['posted_journal_id']}").json()
    assert je["status"] == "POSTED"
    lines = authed.get("/api/v1/finance/journal-lines").json()
    je_lines = [ln for ln in lines if ln["journal_entry_id"] == posted["posted_journal_id"]]
    debit_sum = sum(Decimal(ln["debit_amount"]) for ln in je_lines)
    credit_sum = sum(Decimal(ln["credit_amount"]) for ln in je_lines)
    assert debit_sum == Decimal("17850.0000")
    assert credit_sum == Decimal("17850.0000")


def test_post_invoice_twice_409s(authed):
    ctx = _seed(authed)
    inv = authed.post(
        "/api/v1/finance/invoices",
        json={
            "number": f"INV-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "invoice_date": date.today().isoformat(),
            "lines": [
                {"qty": "10", "unit_price": "100", "uom_id": ctx["uoms"]["M"]},
            ],
        },
    ).json()
    assert authed.post(f"/api/v1/finance/invoices/{inv['id']}/post").status_code == 200
    r = authed.post(f"/api/v1/finance/invoices/{inv['id']}/post")
    assert r.status_code == 409, r.text


# ---------------------------------------------------------------------------
# Payment apply + post
# ---------------------------------------------------------------------------


def _create_posted_invoice(authed, ctx, total_qty="100", unit_price="100", days_ago=0):
    inv = authed.post(
        "/api/v1/finance/invoices",
        json={
            "number": f"INV-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "invoice_date": (date.today() - timedelta(days=days_ago)).isoformat(),
            "lines": [
                {"qty": total_qty, "unit_price": unit_price, "uom_id": ctx["uoms"]["M"]},
            ],
        },
    ).json()
    authed.post(f"/api/v1/finance/invoices/{inv['id']}/post")
    return inv


def test_partial_then_full_payment_flips_invoice_status(authed):
    ctx = _seed(authed)
    inv = _create_posted_invoice(authed, ctx, total_qty="100", unit_price="100")
    # Total 10,000; partial 4,000 first.
    r = authed.post(
        "/api/v1/finance/payments",
        json={
            "number": f"RCT-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "amount": "4000",
            "method": "NEFT",
            "applications": [{"invoice_id": inv["id"], "applied_amount": "4000"}],
        },
    )
    assert r.status_code == 201, r.text
    pay = r.json()
    assert Decimal(pay["applied_total"]) == Decimal("4000.0000")
    authed.post(f"/api/v1/finance/payments/{pay['id']}/post")

    inv_after = authed.get(f"/api/v1/finance/invoices/{inv['id']}").json()
    assert inv_after["status"] == "PARTIALLY_PAID"
    assert Decimal(inv_after["paid_total"]) == Decimal("4000.0000")
    assert Decimal(inv_after["balance"]) == Decimal("6000.0000")

    # Pay the remaining 6,000.
    r2 = authed.post(
        "/api/v1/finance/payments",
        json={
            "number": f"RCT-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "amount": "6000",
            "method": "NEFT",
            "applications": [{"invoice_id": inv["id"], "applied_amount": "6000"}],
        },
    ).json()
    authed.post(f"/api/v1/finance/payments/{r2['id']}/post")

    inv_done = authed.get(f"/api/v1/finance/invoices/{inv['id']}").json()
    assert inv_done["status"] == "PAID"
    assert Decimal(inv_done["balance"]) == Decimal("0")


def test_apply_exceeding_invoice_balance_409s(authed):
    ctx = _seed(authed)
    inv = _create_posted_invoice(authed, ctx, total_qty="10", unit_price="100")
    pay = authed.post(
        "/api/v1/finance/payments",
        json={
            "number": f"RCT-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "amount": "5000",
            "method": "NEFT",
        },
    ).json()
    r = authed.post(
        f"/api/v1/finance/payments/{pay['id']}/apply",
        json={
            "applications": [{"invoice_id": inv["id"], "applied_amount": "5000"}],
        },
    )
    assert r.status_code == 409, r.text  # invoice balance is only 1000
    assert "exceeds" in r.json()["detail"].lower()


# ---------------------------------------------------------------------------
# AR aging
# ---------------------------------------------------------------------------


def test_ar_aging_45_day_old_invoice_lands_in_d31_60(authed):
    ctx = _seed(authed)
    # Invoice dated 50 days ago, payment_terms 30 days → 20 days late = D1_30.
    # We'll force days_ago = 50 so it lands D1_30. To hit D31_60 we'd need days_late
    # between 31 and 60; 30-day terms + 65 days back = 35 days late → D31_60.
    _create_posted_invoice(authed, ctx, total_qty="10", unit_price="100", days_ago=65)
    r = authed.get("/api/v1/finance/ar-aging")
    assert r.status_code == 200
    body = r.json()
    assert Decimal(body["buckets"]["D31_60"]) == Decimal("1000.0000")
    assert Decimal(body["buckets"]["CURRENT"]) == Decimal("0")
    assert Decimal(body["total_outstanding"]) == Decimal("1000.0000")
    assert any(
        row["customer_id"] == ctx["customer"]["id"] and Decimal(row["d31_60"]) == Decimal("1000.0000")
        for row in body["rows"]
    )


# ---------------------------------------------------------------------------
# Late-payment risk
# ---------------------------------------------------------------------------


def test_late_payment_risk_cold_starts_at_zero(authed):
    ctx = _seed(authed)
    r = authed.get(f"/api/v1/finance/ar/late-payment-risk/{ctx['customer']['id']}").json()
    assert Decimal(r["score"]) == Decimal("0")
    assert r["paid_invoice_count"] == 0
    assert "cold start" in r["explanation"].lower()


def test_late_payment_risk_grows_with_history(authed):
    """Same customer, two paid invoices with 25-day late on average.
    Risk should be > 0.05 (sigmoid of -2 + 0.06*25 = -0.5 → 0.378)."""
    ctx = _seed(authed)
    inv = _create_posted_invoice(authed, ctx, total_qty="10", unit_price="100", days_ago=55)
    pay = authed.post(
        "/api/v1/finance/payments",
        json={
            "number": f"RCT-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "amount": "1000",
            "payment_date": date.today().isoformat(),
            "applications": [{"invoice_id": inv["id"], "applied_amount": "1000"}],
        },
    ).json()
    authed.post(f"/api/v1/finance/payments/{pay['id']}/post")

    r = authed.get(f"/api/v1/finance/ar/late-payment-risk/{ctx['customer']['id']}").json()
    # 55 - 30 = 25 days late
    assert r["paid_invoice_count"] == 1
    assert Decimal(r["mean_days_late"]) == Decimal("25.00")
    assert Decimal(r["score"]) > Decimal("0.1")


# ---------------------------------------------------------------------------
# Voice intent (Phase 4b → DRAFT_INVOICE)
# ---------------------------------------------------------------------------


def test_voice_intent_routes_bill_for_shipment(authed):
    """The interpret heuristic should classify "Bill ... for shipment SH-..."
    as DRAFT_INVOICE with the shipment_ref captured."""
    r = authed.post(
        "/api/v1/ai/interpret",
        json={"text": "Bill Reliance for shipment SH-1042"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "DRAFT_INVOICE"
    assert body["parameters"]["shipment_ref"] == "SH-1042"
