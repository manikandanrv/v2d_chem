"""Tally-lite Phase 2 — GST returns + bank statement parse.

Covers:
- GSTR-1 aggregates posted Sales / Credit Note vouchers in a window.
- GSTR-3B aggregates outward + ITC and computes net payable.
- Credit notes reduce outward in both returns.
- Bank statement CSV parse handles the common shape.
- Bank propose suggests RECEIPT (credit row) / PAYMENT (debit row).
"""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO

from sqlalchemy import text


def _voucher_types(authed) -> dict[str, dict]:
    r = authed.get("/api/v1/finance/voucher-types")
    return {row["code"]: row for row in r.json()}


def _seed_gst_18(authed) -> dict:
    r = authed.post("/api/v1/finance/gst-tax-rates", json={
        "code": "GST-18-P2",
        "name": "GST 18 (Phase 2 test)",
        "cgst_pct": "9", "sgst_pct": "9", "igst_pct": "18",
        "valid_from": "2026-04-01",
    })
    return r.json()


def _set_home_state(authed, state_code: str = "33") -> None:
    from sqlalchemy import create_engine
    from app.config import get_settings

    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        conn.execute(
            text(
                """
                UPDATE core.tenant
                SET settings = jsonb_set(coalesce(settings, '{}')::jsonb,
                                         '{home_state_code}', to_jsonb(CAST(:s AS text)), true)
                WHERE id = :tid
                """
            ),
            {"s": state_code, "tid": authed.tenant_id},
        )


# ---------------------------------------------------------------------------
# GSTR-1
# ---------------------------------------------------------------------------


def test_gstr1_aggregates_sales_and_credit_notes(authed):
    _set_home_state(authed, "33")
    rate = _seed_gst_18(authed)
    vts = _voucher_types(authed)

    cust = authed.post("/api/v1/partners/customers", json={
        "code": "C-G1", "name": "GSTR1 customer", "state_code": "33",
    }).json()

    # Two May sales: 1,000 and 2,000 taxable, intra-state GST 18.
    for taxable in ("1000", "2000"):
        r = authed.post("/api/v1/finance/vouchers", json={
            "voucher_type_id": vts["SALES"]["id"],
            "entry_date": "2026-05-10",
            "party_id": cust["id"],
            "lines": [{"taxable": taxable, "gst_rate_id": rate["id"]}],
        })
        assert r.status_code == 201, r.text

    # A May credit note for 200 (returned goods).
    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["CREDIT_NOTE"]["id"],
        "entry_date": "2026-05-12",
        "party_id": cust["id"],
        "lines": [{"taxable": "200", "gst_rate_id": rate["id"]}],
    })
    assert r.status_code == 201, r.text

    r = authed.get("/api/v1/finance/gstr-1?year_month=2026-05")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["period"] == "2026-05"
    # B2B taxable = 1000 + 2000 = 3000
    assert Decimal(body["b2b"]["taxable"]) == Decimal("3000.0000"), body["b2b"]
    # Intra-state → CGST 9% + SGST 9% on 3000 = 270 each
    assert Decimal(body["b2b"]["cgst"]) == Decimal("270.0000")
    assert Decimal(body["b2b"]["sgst"]) == Decimal("270.0000")
    assert Decimal(body["b2b"]["igst"]) == Decimal("0.0000")
    # Credit note net taxable = -200
    assert Decimal(body["cdnr"]["net_taxable"]) == Decimal("-200.0000")
    assert body["invoice_count"] == 2


def test_gstr1_filters_by_period(authed):
    """A sales voucher in April should not appear in the May GSTR-1."""
    _set_home_state(authed, "33")
    rate = _seed_gst_18(authed)
    vts = _voucher_types(authed)
    cust = authed.post("/api/v1/partners/customers", json={
        "code": "C-P", "name": "Period filter cust", "state_code": "33",
    }).json()

    authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["SALES"]["id"],
        "entry_date": "2026-04-15",
        "party_id": cust["id"],
        "lines": [{"taxable": "500", "gst_rate_id": rate["id"]}],
    })
    r = authed.get("/api/v1/finance/gstr-1?year_month=2026-05").json()
    assert Decimal(r["b2b"]["taxable"]) == Decimal("0.0000")
    r = authed.get("/api/v1/finance/gstr-1?year_month=2026-04").json()
    assert Decimal(r["b2b"]["taxable"]) == Decimal("500.0000")


# ---------------------------------------------------------------------------
# GSTR-3B
# ---------------------------------------------------------------------------


def test_gstr3b_outward_minus_itc_equals_net_payable(authed):
    _set_home_state(authed, "33")
    rate = _seed_gst_18(authed)
    vts = _voucher_types(authed)

    cust = authed.post("/api/v1/partners/customers", json={
        "code": "C-3B", "name": "3B cust", "state_code": "33",
    }).json()
    sup = authed.post("/api/v1/partners/suppliers", json={
        "code": "S-3B", "name": "3B sup", "state_code": "33",
    }).json()

    # Outward: 10,000 sales intra-state → 900+900 CGST/SGST
    authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["SALES"]["id"],
        "entry_date": "2026-05-15",
        "party_id": cust["id"],
        "lines": [{"taxable": "10000", "gst_rate_id": rate["id"]}],
    })
    # Inward: 4,000 purchase intra-state → 360+360 input GST
    authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["PURCHASE"]["id"],
        "entry_date": "2026-05-16",
        "party_id": sup["id"],
        "lines": [{"taxable": "4000", "gst_rate_id": rate["id"]}],
    })

    r = authed.get("/api/v1/finance/gstr-3b?year_month=2026-05").json()
    assert Decimal(r["outward_3_1_a"]["taxable"]) == Decimal("10000.0000")
    assert Decimal(r["outward_3_1_a"]["cgst"]) == Decimal("900.0000")
    assert Decimal(r["outward_3_1_a"]["sgst"]) == Decimal("900.0000")
    assert Decimal(r["itc_4_a_5"]["cgst"]) == Decimal("360.0000")
    assert Decimal(r["itc_4_a_5"]["sgst"]) == Decimal("360.0000")
    # Output tax (1800) − ITC (720) = 1080 payable
    assert Decimal(r["summary"]["output_tax"]) == Decimal("1800.0000")
    assert Decimal(r["summary"]["input_credit"]) == Decimal("720.0000")
    assert Decimal(r["summary"]["net_payable"]) == Decimal("1080.0000")


def test_gstr3b_negative_net_payable_when_itc_exceeds_output(authed):
    _set_home_state(authed, "33")
    rate = _seed_gst_18(authed)
    vts = _voucher_types(authed)
    sup = authed.post("/api/v1/partners/suppliers", json={
        "code": "S-CF", "name": "Carry-forward sup", "state_code": "33",
    }).json()
    # Just one purchase, no sales → input credit carries forward.
    authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["PURCHASE"]["id"],
        "entry_date": "2026-05-20",
        "party_id": sup["id"],
        "lines": [{"taxable": "5000", "gst_rate_id": rate["id"]}],
    })
    r = authed.get("/api/v1/finance/gstr-3b?year_month=2026-05").json()
    assert Decimal(r["summary"]["net_payable"]) == Decimal("-900.0000")  # 5000 × 18% input


# ---------------------------------------------------------------------------
# Bank statement parse + propose
# ---------------------------------------------------------------------------


_SAMPLE_CSV = b"""Date,Description,Debit,Credit,Balance,Reference
2026-05-10,Customer payment ABC,0,5000,15000,NEFT-123
2026-05-11,Office rent,12000,0,3000,IMPS-456
"""


def test_bank_statement_parse(authed):
    files = {"file": ("statement.csv", BytesIO(_SAMPLE_CSV), "text/csv")}
    r = authed.client.post(
        "/api/v1/finance/bank-statements/parse",
        files=files,
        headers=authed.headers(),
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 2
    assert rows[0]["credit_amount"] == "5000"
    assert rows[1]["debit_amount"] == "12000"


def test_bank_propose_picks_receipt_for_credit(authed):
    r = authed.post("/api/v1/finance/bank-statements/propose", json={
        "debit_amount": "0",
        "credit_amount": "2500",
        "description": "NEFT from customer X",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["voucher_code"] == "RECEIPT"
    assert body["amount"] == "2500"
    assert body["via_bank"] is True


def test_bank_propose_picks_payment_for_debit(authed):
    r = authed.post("/api/v1/finance/bank-statements/propose", json={
        "debit_amount": "9999",
        "credit_amount": "0",
        "description": "RTGS to vendor",
    })
    assert r.status_code == 200, r.text
    assert r.json()["voucher_code"] == "PAYMENT"
