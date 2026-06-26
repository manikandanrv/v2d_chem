"""Phase 4c — AP sub-ledger.

Covers:
  1. Vendor invoice with PO line + matching qty → MATCHED status
  2. Vendor invoice with qty 50% over PO → ON_HOLD
  3. Vendor invoice with no PO link → DRAFT (no hold; allowed)
  4. Post a MATCHED invoice → balanced journal lands
  5. Vendor payment → invoice flips PARTIALLY_PAID → PAID
  6. AP aging buckets a 45-day-late invoice into D31_60
  7. AP payment-due forecast surfaces an overdue invoice in week 0
  8. OCR extract returns a draft body (heuristic adapter)
  9. Voice intent classifies LOG_VENDOR_INVOICE / PAY_VENDOR
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"AP-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"AP-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wh = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": f"WH-{uuid.uuid4().hex[:5]}", "name": "WH"},
    ).json()
    loc = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": f"LOC-{uuid.uuid4().hex[:5]}", "name": "L", "kind": "BIN"},
    ).json()
    sup = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": f"SUP-{uuid.uuid4().hex[:5]}", "name": "S"},
    ).json()
    yp = authed.post(
        "/api/v1/master/products",
        json={"code": f"Y-{uuid.uuid4().hex[:5]}", "name": "Yarn", "type": "YARN", "base_uom_id": uoms["KG"]},
    ).json()
    var = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": yp["id"], "code": yp["code"], "name": "Y", "base_uom_id": uoms["KG"]},
    ).json()
    return {"uoms": uoms, "plant": plant, "loc": loc, "supplier": sup, "var": var}


def _po_with_grn(authed, ctx, *, ordered="200", unit_price="300", received="200"):
    """Create a PO + 1 line + a GRN that receives the requested qty."""
    po = authed.post(
        "/api/v1/purchasing/purchase-orders",
        json={
            "number": f"PO-{uuid.uuid4().hex[:6]}",
            "supplier_id": ctx["supplier"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
            "currency": "INR",
            "total_amount": str(Decimal(ordered) * Decimal(unit_price)),
        },
    ).json()
    pol = authed.post(
        "/api/v1/purchasing/po-lines",
        json={
            "purchase_order_id": po["id"],
            "sequence": 1,
            "product_variant_id": ctx["var"]["id"],
            "qty_ordered": ordered,
            "uom_id": ctx["uoms"]["KG"],
            "unit_price": unit_price,
            "line_total": str(Decimal(ordered) * Decimal(unit_price)),
        },
    ).json()
    grn = authed.post(
        "/api/v1/purchasing/grns",
        json={
            "number": f"GRN-{uuid.uuid4().hex[:6]}",
            "purchase_order_id": po["id"],
            "supplier_id": ctx["supplier"]["id"],
            "received_at_location_id": ctx["loc"]["id"],
            "status": "DRAFT",
        },
    ).json()
    authed.post(
        "/api/v1/purchasing/grn-lines",
        json={
            "grn_id": grn["id"],
            "sequence": 1,
            "po_line_id": pol["id"],
            "product_variant_id": ctx["var"]["id"],
            "qty_primary": received,
            "primary_uom_id": ctx["uoms"]["KG"],
        },
    )
    authed.post(f"/api/v1/purchasing/grns/{grn['id']}/post")
    return po, pol, grn


# ---------------------------------------------------------------------------
# 3-way match
# ---------------------------------------------------------------------------


def test_invoice_matching_po_line_lands_matched(authed):
    ctx = _seed(authed)
    po, pol, grn = _po_with_grn(authed, ctx, ordered="200", unit_price="300", received="200")

    body = {
        "number": f"VINV-{uuid.uuid4().hex[:6]}",
        "supplier_id": ctx["supplier"]["id"],
        "purchase_order_id": po["id"],
        "grn_id": grn["id"],
        "invoice_date": date.today().isoformat(),
        "lines": [
            {
                "po_line_id": pol["id"],
                "product_variant_id": ctx["var"]["id"],
                "qty": "200",
                "uom_id": ctx["uoms"]["KG"],
                "unit_price": "300",
                "tax_rate": "5",
            }
        ],
    }
    r = authed.post("/api/v1/finance/vendor-invoices", json=body)
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["status"] == "MATCHED"
    # subtotal 60000, tax 3000 → total 63000
    assert Decimal(inv["total"]) == Decimal("63000.0000")
    # match_summary records every line as MATCHED
    line_match = inv["match_summary"]["lines"][0]
    assert line_match["match_status"] == "MATCHED"


def test_invoice_with_qty_over_tolerance_lands_on_hold(authed):
    """Invoice qty 300 vs received 200 (50% over) → ON_HOLD with
    OVER_QTY discrepancy."""
    ctx = _seed(authed)
    po, pol, _grn = _po_with_grn(authed, ctx, ordered="200", unit_price="300", received="200")

    body = {
        "number": f"VINV-{uuid.uuid4().hex[:6]}",
        "supplier_id": ctx["supplier"]["id"],
        "purchase_order_id": po["id"],
        "invoice_date": date.today().isoformat(),
        "lines": [
            {
                "po_line_id": pol["id"],
                "qty": "300",
                "uom_id": ctx["uoms"]["KG"],
                "unit_price": "300",
            }
        ],
    }
    r = authed.post("/api/v1/finance/vendor-invoices", json=body)
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["status"] == "ON_HOLD"
    line_match = inv["match_summary"]["lines"][0]
    assert line_match["match_status"] == "OVER_QTY"
    assert "received_qty" in line_match["discrepancy"]


def test_invoice_with_no_po_link_stays_draft(authed):
    ctx = _seed(authed)
    body = {
        "number": f"VINV-{uuid.uuid4().hex[:6]}",
        "supplier_id": ctx["supplier"]["id"],
        "invoice_date": date.today().isoformat(),
        "lines": [
            {
                "description": "Electricity bill — March",
                "qty": "1",
                "unit_price": "12500",
                "tax_rate": "0",
            }
        ],
    }
    r = authed.post("/api/v1/finance/vendor-invoices", json=body)
    assert r.status_code == 201, r.text
    inv = r.json()
    # No PO link → no hold, but also not auto-MATCHED. Stays DRAFT.
    assert inv["status"] == "DRAFT"


# ---------------------------------------------------------------------------
# Post + balanced journal
# ---------------------------------------------------------------------------


def test_post_matched_vendor_invoice_emits_balanced_journal(authed):
    ctx = _seed(authed)
    po, pol, _grn = _po_with_grn(authed, ctx, ordered="100", unit_price="500", received="100")
    body = {
        "number": f"VINV-{uuid.uuid4().hex[:6]}",
        "supplier_id": ctx["supplier"]["id"],
        "purchase_order_id": po["id"],
        "invoice_date": date.today().isoformat(),
        "lines": [
            {
                "po_line_id": pol["id"],
                "qty": "100",
                "uom_id": ctx["uoms"]["KG"],
                "unit_price": "500",
                "tax_rate": "5",
            }
        ],
    }
    inv = authed.post("/api/v1/finance/vendor-invoices", json=body).json()
    assert inv["status"] == "MATCHED"

    posted = authed.post(f"/api/v1/finance/vendor-invoices/{inv['id']}/post").json()
    assert posted["status"] == "POSTED"
    je_id = posted["posted_journal_id"]
    lines = authed.get("/api/v1/finance/journal-lines").json()
    je_lines = [ln for ln in lines if ln["journal_entry_id"] == je_id]
    debits = sum(Decimal(ln["debit_amount"]) for ln in je_lines)
    credits = sum(Decimal(ln["credit_amount"]) for ln in je_lines)
    assert debits == Decimal("52500.0000")
    assert credits == Decimal("52500.0000")


def test_vendor_payment_flips_invoice_to_paid(authed):
    ctx = _seed(authed)
    po, pol, _ = _po_with_grn(authed, ctx, ordered="50", unit_price="200", received="50")
    inv = authed.post(
        "/api/v1/finance/vendor-invoices",
        json={
            "number": f"VINV-{uuid.uuid4().hex[:6]}",
            "supplier_id": ctx["supplier"]["id"],
            "purchase_order_id": po["id"],
            "invoice_date": date.today().isoformat(),
            "lines": [
                {"po_line_id": pol["id"], "qty": "50", "uom_id": ctx["uoms"]["KG"], "unit_price": "200"},
            ],
        },
    ).json()
    authed.post(f"/api/v1/finance/vendor-invoices/{inv['id']}/post")

    pay = authed.post(
        "/api/v1/finance/vendor-payments",
        json={
            "number": f"VP-{uuid.uuid4().hex[:6]}",
            "supplier_id": ctx["supplier"]["id"],
            "amount": "10000",
            "method": "NEFT",
            "applications": [{"invoice_id": inv["id"], "applied_amount": "10000"}],
        },
    ).json()
    authed.post(f"/api/v1/finance/vendor-payments/{pay['id']}/post")
    inv_after = authed.get(f"/api/v1/finance/vendor-invoices/{inv['id']}").json()
    assert inv_after["status"] == "PAID"
    assert Decimal(inv_after["balance"]) == Decimal("0")


# ---------------------------------------------------------------------------
# AP aging + due forecast
# ---------------------------------------------------------------------------


def test_ap_aging_buckets_a_45_day_late_invoice_into_d31_60(authed):
    ctx = _seed(authed)
    po, pol, _ = _po_with_grn(authed, ctx, ordered="10", unit_price="100", received="10")
    inv = authed.post(
        "/api/v1/finance/vendor-invoices",
        json={
            "number": f"VINV-{uuid.uuid4().hex[:6]}",
            "supplier_id": ctx["supplier"]["id"],
            "purchase_order_id": po["id"],
            "invoice_date": (date.today() - timedelta(days=65)).isoformat(),
            "lines": [
                {"po_line_id": pol["id"], "qty": "10", "uom_id": ctx["uoms"]["KG"], "unit_price": "100"},
            ],
        },
    ).json()
    authed.post(f"/api/v1/finance/vendor-invoices/{inv['id']}/post")

    aging = authed.get("/api/v1/finance/ap-aging").json()
    assert Decimal(aging["buckets"]["D31_60"]) == Decimal("1000.0000")
    assert Decimal(aging["total_outstanding"]) == Decimal("1000.0000")


def test_ap_payment_due_forecast_includes_overdue_in_week_0(authed):
    ctx = _seed(authed)
    po, pol, _ = _po_with_grn(authed, ctx, ordered="10", unit_price="50", received="10")
    inv = authed.post(
        "/api/v1/finance/vendor-invoices",
        json={
            "number": f"VINV-{uuid.uuid4().hex[:6]}",
            "supplier_id": ctx["supplier"]["id"],
            "purchase_order_id": po["id"],
            "invoice_date": (date.today() - timedelta(days=45)).isoformat(),
            "lines": [
                {"po_line_id": pol["id"], "qty": "10", "uom_id": ctx["uoms"]["KG"], "unit_price": "50"},
            ],
        },
    ).json()
    authed.post(f"/api/v1/finance/vendor-invoices/{inv['id']}/post")

    f = authed.get("/api/v1/finance/ap/payment-due-forecast?horizon_days=30").json()
    assert Decimal(f["total_due"]) == Decimal("500.0000")
    week0 = f["buckets"][0]
    # Overdue invoice goes into the first week
    assert Decimal(week0["due_amount"]) == Decimal("500.0000")
    assert week0["invoice_count"] == 1


# ---------------------------------------------------------------------------
# OCR adapter + voice
# ---------------------------------------------------------------------------


def test_ocr_extract_returns_draft_body(authed):
    """The Phase 4c heuristic adapter parses raw_text into a draft;
    confidence is 0.5 (intentional stub)."""
    raw = (
        "Bill: PINV-9912\n"
        "100 m fabric @ 120\n"
        "50 kg yarn @ 200\n"
        "Total Rs 22000"
    )
    r = authed.post("/api/v1/finance/vendor-invoices/extract", json={"raw_text": raw})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["number"].upper().startswith("PINV-")
    assert Decimal(str(out["confidence"])) == Decimal("0.5")
    # Two lines parsed (qty + price detected on each)
    assert len(out["lines"]) == 2
    qtys = sorted(Decimal(str(ln["qty"])) for ln in out["lines"])
    assert qtys == [Decimal("50"), Decimal("100")]


def test_voice_intent_classifies_log_vendor_invoice(authed):
    r = authed.post(
        "/api/v1/ai/interpret",
        json={"text": "Log vendor invoice PINV-1234 against PO-5678"},
    ).json()
    assert r["kind"] == "LOG_VENDOR_INVOICE"
    assert r["parameters"]["po_ref"] == "PO-5678"
    assert r["parameters"]["vendor_invoice_ref"] == "PINV-1234"


def test_voice_intent_classifies_pay_vendor(authed):
    r = authed.post(
        "/api/v1/ai/interpret",
        json={"text": "Pay vendor 50000 for VINV-100 and VINV-101"},
    ).json()
    assert r["kind"] == "PAY_VENDOR"
    assert r["parameters"]["vendor_invoice_refs"] == ["VINV-100", "VINV-101"]
    assert Decimal(str(r["parameters"]["amount"])) == Decimal("50000")
