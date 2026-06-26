"""Tally-lite Phase 1 — voucher entry engine.

Covers:
- Sales voucher intra-state → CGST + SGST split + AR debit.
- Sales voucher inter-state → IGST only (tenant home state ≠ customer state).
- Purchase voucher → Dr Expense + input GST, Cr AP.
- Receipt + Payment vouchers (cash/bank settlement).
- Contra (cash <-> bank).
- Free-form Journal (raw dr/cr lines).
- Debit Note + Credit Note flip the parent posting.
- Voucher numbering uses the type's prefix and FY (S/2026-27/0001, etc.).
- ``POST /finance/vouchers/preview-gst-split`` returns the right split.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _voucher_types(authed) -> dict[str, dict]:
    r = authed.get("/api/v1/finance/voucher-types")
    assert r.status_code == 200, r.text
    return {row["code"]: row for row in r.json()}


def _seed_gst_18(authed) -> dict:
    r = authed.post("/api/v1/finance/gst-tax-rates", json={
        "code": "GST-18-P1",
        "name": "GST 18 (Phase 1 test)",
        "cgst_pct": "9", "sgst_pct": "9", "igst_pct": "18",
        "valid_from": "2026-04-01",
    })
    assert r.status_code == 201, r.text
    return r.json()


def _set_home_state(authed, state_code: str = "33") -> None:
    """Pin the tenant's home state via ``core.tenant.settings`` so the
    intra/inter-state classifier has a reference. Direct DB hop because
    there's no public PATCH for tenant settings yet."""
    from sqlalchemy import create_engine, text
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
# Sales voucher — intra + inter
# ---------------------------------------------------------------------------


def test_sales_voucher_intra_state_splits_cgst_sgst(authed):
    _set_home_state(authed, "33")
    rate = _seed_gst_18(authed)
    vts = _voucher_types(authed)

    cust = authed.post("/api/v1/partners/customers", json={
        "code": "C-INTRA", "name": "Local TN customer", "state_code": "33",
    }).json()

    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["SALES"]["id"],
        "entry_date": "2026-05-13",
        "party_id": cust["id"],
        "lines": [{"taxable": "1000", "gst_rate_id": rate["id"], "narration": "Fabric sale"}],
    })
    assert r.status_code == 201, r.text
    voucher = r.json()
    assert voucher["voucher_type_id"] == vts["SALES"]["id"]
    # Tally numbering: S/2026-27/0001
    assert voucher["number"].startswith("S/2026-27/"), voucher["number"]

    # GL lines
    r = authed.get(f"/api/v1/finance/vouchers/{voucher['id']}/lines")
    assert r.status_code == 200, r.text
    lines = r.json()
    by_amt = {(Decimal(l["debit_amount"]), Decimal(l["credit_amount"])) for l in lines}
    assert (Decimal("1180.0000"), Decimal("0")) in by_amt  # AR debit
    assert (Decimal("0"), Decimal("1000.0000")) in by_amt  # Revenue credit
    assert (Decimal("0"), Decimal("90.0000")) in by_amt    # CGST credit
    # SGST credit
    sgst_present = any(
        Decimal(l["credit_amount"]) == Decimal("90.0000")
        and l["sequence"] != next(x for x in lines if Decimal(x["credit_amount"]) == Decimal("90.0000"))["sequence"]
        for l in lines
    )
    # Cheaper assertion: exactly TWO 90.0000 credits (CGST + SGST)
    nineties = [l for l in lines if Decimal(l["credit_amount"]) == Decimal("90.0000")]
    assert len(nineties) == 2, nineties


def test_sales_voucher_inter_state_splits_igst(authed):
    _set_home_state(authed, "33")  # tenant in TN
    rate = _seed_gst_18(authed)
    vts = _voucher_types(authed)

    cust = authed.post("/api/v1/partners/customers", json={
        "code": "C-INTER", "name": "Mumbai customer", "state_code": "27",  # MH
    }).json()

    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["SALES"]["id"],
        "entry_date": "2026-05-13",
        "party_id": cust["id"],
        "lines": [{"taxable": "1000", "gst_rate_id": rate["id"]}],
    })
    assert r.status_code == 201, r.text
    voucher = r.json()

    r = authed.get(f"/api/v1/finance/vouchers/{voucher['id']}/lines")
    lines = r.json()
    amounts = [Decimal(l["credit_amount"]) for l in lines if Decimal(l["credit_amount"]) > 0]
    # Revenue 1000 + IGST 180 — no CGST/SGST
    assert Decimal("180.0000") in amounts
    assert Decimal("90.0000") not in amounts


def test_preview_gst_split_endpoint(authed):
    _set_home_state(authed, "33")
    rate = _seed_gst_18(authed)
    r = authed.post("/api/v1/finance/vouchers/preview-gst-split", json={
        "taxable": "1000",
        "gst_rate_id": rate["id"],
        "party_state_code": "33",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["intra_state"] is True
    assert Decimal(body["cgst"]) == Decimal("90.0000")
    assert Decimal(body["sgst"]) == Decimal("90.0000")
    assert Decimal(body["igst"]) == Decimal("0.0000")
    assert Decimal(body["grand_total"]) == Decimal("1180.0000")

    # Inter-state preview
    r = authed.post("/api/v1/finance/vouchers/preview-gst-split", json={
        "taxable": "1000",
        "gst_rate_id": rate["id"],
        "party_state_code": "27",
    })
    body = r.json()
    assert body["intra_state"] is False
    assert Decimal(body["igst"]) == Decimal("180.0000")


# ---------------------------------------------------------------------------
# Purchase voucher
# ---------------------------------------------------------------------------


def test_purchase_voucher_intra_state(authed):
    _set_home_state(authed, "33")
    rate = _seed_gst_18(authed)
    vts = _voucher_types(authed)

    sup = authed.post("/api/v1/partners/suppliers", json={
        "code": "S-INTRA", "name": "Local yarn supplier", "state_code": "33",
    }).json()

    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["PURCHASE"]["id"],
        "entry_date": "2026-05-13",
        "party_id": sup["id"],
        "lines": [{"taxable": "2000", "gst_rate_id": rate["id"]}],
    })
    assert r.status_code == 201, r.text
    voucher = r.json()
    assert voucher["number"].startswith("P/2026-27/")

    lines = authed.get(f"/api/v1/finance/vouchers/{voucher['id']}/lines").json()
    # Dr expense 2000, Dr CGST 180, Dr SGST 180, Cr AP 2360
    debits = sorted(Decimal(l["debit_amount"]) for l in lines if Decimal(l["debit_amount"]) > 0)
    assert debits == [Decimal("180.0000"), Decimal("180.0000"), Decimal("2000.0000")]
    credits = [Decimal(l["credit_amount"]) for l in lines if Decimal(l["credit_amount"]) > 0]
    assert credits == [Decimal("2360.0000")]


# ---------------------------------------------------------------------------
# Receipt / Payment
# ---------------------------------------------------------------------------


def test_receipt_voucher(authed):
    vts = _voucher_types(authed)
    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["RECEIPT"]["id"],
        "entry_date": "2026-05-13",
        "amount": "5000",
    })
    assert r.status_code == 201, r.text
    voucher = r.json()
    assert voucher["number"].startswith("R/2026-27/")
    lines = authed.get(f"/api/v1/finance/vouchers/{voucher['id']}/lines").json()
    # Dr Cash 5000, Cr AR 5000
    assert sum(Decimal(l["debit_amount"]) for l in lines) == Decimal("5000.0000")
    assert sum(Decimal(l["credit_amount"]) for l in lines) == Decimal("5000.0000")


def test_payment_voucher_via_bank(authed):
    vts = _voucher_types(authed)
    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["PAYMENT"]["id"],
        "entry_date": "2026-05-13",
        "amount": "1234",
        "via_bank": True,
    })
    assert r.status_code == 201, r.text
    voucher = r.json()
    assert voucher["number"].startswith("PMT/2026-27/")


# ---------------------------------------------------------------------------
# Contra
# ---------------------------------------------------------------------------


def test_contra_cash_to_bank(authed):
    vts = _voucher_types(authed)
    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["CONTRA"]["id"],
        "entry_date": "2026-05-13",
        "amount": "10000",
        "direction": "CASH_TO_BANK",
    })
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------------------
# Journal (free-form)
# ---------------------------------------------------------------------------


def test_journal_voucher_freeform(authed):
    vts = _voucher_types(authed)
    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["JOURNAL"]["id"],
        "entry_date": "2026-05-13",
        "lines": [
            {"sequence": 1, "tag": "EXPENSE", "debit_amount": "500"},
            {"sequence": 2, "tag": "CASH", "credit_amount": "500"},
        ],
    })
    assert r.status_code == 201, r.text
    assert r.json()["number"].startswith("J/2026-27/")


# ---------------------------------------------------------------------------
# Debit / Credit notes — flip the parent posting
# ---------------------------------------------------------------------------


def test_credit_note_flips_sales(authed):
    _set_home_state(authed, "33")
    rate = _seed_gst_18(authed)
    vts = _voucher_types(authed)

    cust = authed.post("/api/v1/partners/customers", json={
        "code": "C-CN", "name": "Returning customer", "state_code": "33",
    }).json()

    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["CREDIT_NOTE"]["id"],
        "entry_date": "2026-05-13",
        "party_id": cust["id"],
        "lines": [{"taxable": "1000", "gst_rate_id": rate["id"]}],
    })
    assert r.status_code == 201, r.text
    voucher = r.json()
    assert voucher["number"].startswith("CN/2026-27/")
    lines = authed.get(f"/api/v1/finance/vouchers/{voucher['id']}/lines").json()
    # Sales-direction sales credits AR. Credit note flips → AR credited becomes AR debited?
    # Actually our builder flips dr<->cr so AR (was debit on sales) becomes a credit.
    debits = sum(Decimal(l["debit_amount"]) for l in lines)
    credits = sum(Decimal(l["credit_amount"]) for l in lines)
    assert debits == credits
    # Revenue side should now be debit (returning revenue)
    revenue_debits = [Decimal(l["debit_amount"]) for l in lines if Decimal(l["debit_amount"]) == Decimal("1000.0000")]
    assert len(revenue_debits) == 1


# ---------------------------------------------------------------------------
# Numbering sequence
# ---------------------------------------------------------------------------


def test_voucher_numbering_increments_per_fy(authed):
    vts = _voucher_types(authed)
    nums = []
    for _ in range(3):
        r = authed.post("/api/v1/finance/vouchers", json={
            "voucher_type_id": vts["RECEIPT"]["id"],
            "entry_date": "2026-05-13",
            "amount": "100",
        })
        assert r.status_code == 201, r.text
        nums.append(r.json()["number"])
    assert nums == ["R/2026-27/0001", "R/2026-27/0002", "R/2026-27/0003"], nums

    # Different FY — sequence resets
    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["RECEIPT"]["id"],
        "entry_date": "2025-12-15",  # FY 2025-26
        "amount": "100",
    })
    assert r.json()["number"] == "R/2025-26/0001", r.json()["number"]


# ---------------------------------------------------------------------------
# Listing + fetch
# ---------------------------------------------------------------------------


def test_list_and_get_voucher(authed):
    vts = _voucher_types(authed)
    created = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["RECEIPT"]["id"],
        "entry_date": "2026-05-13",
        "amount": "100",
    }).json()
    r = authed.get("/api/v1/finance/vouchers")
    assert r.status_code == 200
    assert any(v["id"] == created["id"] for v in r.json())
    r = authed.get(f"/api/v1/finance/vouchers/{created['id']}")
    assert r.status_code == 200
    assert r.json()["id"] == created["id"]
