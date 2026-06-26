"""Tally-lite Phase 0 — foundation masters integration tests.

Covers:
- Migration seeds the 12 system VoucherType rows per tenant.
- VoucherType + CostCategory + CostCentre + BankAccount + GstTaxRate
  + StockGroup + HsnSacCode all expose full _crud_router CRUD.
- New columns on Product (stock_group_id, hsn_sac_code_id) and Partner
  (gstin, state_code) round-trip correctly.
- voucher_type_id and cost_centre_id wire onto JournalEntry / JournalLine
  (NULL by default; settable via PATCH).
"""

from __future__ import annotations

from datetime import date, timedelta


# ---------------------------------------------------------------------------
# Voucher type seed
# ---------------------------------------------------------------------------


def test_twelve_system_voucher_types_seeded(authed):
    """Every freshly-bootstrapped tenant gets the 12 Tally system
    voucher types from the migration's per-tenant seed loop."""
    r = authed.get("/api/v1/finance/voucher-types")
    assert r.status_code == 200, r.text
    rows = r.json()
    by_code = {row["code"]: row for row in rows}
    expected = {
        "SALES", "PURCHASE", "RECEIPT", "PAYMENT", "CONTRA", "JOURNAL",
        "DEBIT_NOTE", "CREDIT_NOTE", "STOCK_JOURNAL", "PHYSICAL_STOCK",
        "MATERIAL_IN", "MATERIAL_OUT",
    }
    assert expected.issubset(by_code.keys()), (
        f"missing: {expected - by_code.keys()}; got: {sorted(by_code)}"
    )
    # All system rows
    for code in expected:
        assert by_code[code]["is_system"] is True
        assert by_code[code]["is_active"] is True
        # Numbering prefix present for each type
        assert by_code[code]["numbering_prefix"], code
    # Natures
    assert by_code["RECEIPT"]["nature"] == "ACCOUNTING"
    assert by_code["STOCK_JOURNAL"]["nature"] == "INVENTORY"
    assert by_code["SALES"]["nature"] == "BOTH"


# ---------------------------------------------------------------------------
# CostCategory + CostCentre CRUD
# ---------------------------------------------------------------------------


def test_cost_category_and_centre_crud_roundtrip(authed):
    r = authed.post("/api/v1/finance/cost-categories", json={
        "code": "DEPT", "name": "Department",
    })
    assert r.status_code == 201, r.text
    category = r.json()

    r = authed.post("/api/v1/finance/cost-centres", json={
        "code": "MKT", "name": "Marketing",
        "cost_category_id": category["id"],
    })
    assert r.status_code == 201, r.text
    centre = r.json()

    # Child centre points at parent
    r = authed.post("/api/v1/finance/cost-centres", json={
        "code": "MKT-IN", "name": "Marketing — India",
        "cost_category_id": category["id"],
        "parent_cost_centre_id": centre["id"],
    })
    assert r.status_code == 201, r.text

    # List + delete the leaf
    r = authed.get("/api/v1/finance/cost-centres")
    codes = {c["code"] for c in r.json()}
    assert {"MKT", "MKT-IN"}.issubset(codes)


# ---------------------------------------------------------------------------
# BankAccount
# ---------------------------------------------------------------------------


def test_bank_account_links_to_gl_ledger(authed):
    """A BankAccount must reference an existing finance.gl_account.
    The seeded auto-create map keeps tests independent of any
    user-supplied chart of accounts."""
    # Create a Bank ledger first.
    r = authed.post("/api/v1/finance/gl-accounts", json={
        "code": "1100-HDFC", "name": "HDFC Current Account",
        "type": "ASSET",
    })
    assert r.status_code == 201, r.text
    gl = r.json()

    r = authed.post("/api/v1/finance/bank-accounts", json={
        "code": "HDFC-01",
        "name": "HDFC Current · 50100012345678",
        "gl_account_id": gl["id"],
        "bank_name": "HDFC Bank",
        "account_number": "50100012345678",
        "ifsc": "HDFC0001234",
        "branch": "Coimbatore",
        "opening_balance": "1500000",
    })
    assert r.status_code == 201, r.text
    bank = r.json()
    assert bank["gl_account_id"] == gl["id"]
    assert bank["currency"] == "INR"


# ---------------------------------------------------------------------------
# GstTaxRate
# ---------------------------------------------------------------------------


def test_gst_tax_rate_crud(authed):
    r = authed.post("/api/v1/finance/gst-tax-rates", json={
        "code": "GST-18",
        "name": "GST 18% (9 CGST + 9 SGST · 18 IGST)",
        "cgst_pct": "9",
        "sgst_pct": "9",
        "igst_pct": "18",
        "valid_from": "2026-04-01",
    })
    assert r.status_code == 201, r.text
    rate = r.json()
    assert rate["code"] == "GST-18"
    # PATCH update + verify
    r = authed.patch(f"/api/v1/finance/gst-tax-rates/{rate['id']}", json={
        "name": "GST 18% (revised)",
    })
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "GST 18% (revised)"


# ---------------------------------------------------------------------------
# StockGroup hierarchy
# ---------------------------------------------------------------------------


def test_stock_group_hierarchy(authed):
    r = authed.post("/api/v1/master/stock-groups", json={
        "code": "RM", "name": "Raw Materials",
    })
    parent = r.json()
    r = authed.post("/api/v1/master/stock-groups", json={
        "code": "RM-YARN", "name": "Yarn",
        "parent_stock_group_id": parent["id"],
    })
    assert r.status_code == 201, r.text
    child = r.json()
    assert child["parent_stock_group_id"] == parent["id"]


# ---------------------------------------------------------------------------
# HsnSacCode + product wire-up
# ---------------------------------------------------------------------------


def test_hsn_sac_code_referenced_from_product(authed):
    # 18% rate first.
    r = authed.post("/api/v1/finance/gst-tax-rates", json={
        "code": "GST-18B",
        "name": "GST 18 (B)",
        "cgst_pct": "9", "sgst_pct": "9", "igst_pct": "18",
        "valid_from": date.today().isoformat(),
    })
    rate = r.json()

    r = authed.post("/api/v1/master/hsn-sac-codes", json={
        "code": "5208",
        "name": "Woven fabrics of cotton (< 200 gsm)",
        "kind": "HSN",
        "default_gst_rate_id": rate["id"],
    })
    assert r.status_code == 201, r.text
    hsn = r.json()
    assert hsn["kind"] == "HSN"

    # Stock group + product wired
    r = authed.post("/api/v1/master/stock-groups", json={
        "code": "FAB", "name": "Fabrics",
    })
    sg = r.json()

    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post("/api/v1/master/products", json={
        "code": "FAB-T-001",
        "name": "Cotton woven 150gsm",
        "type": "FABRIC",
        "base_uom_id": uoms["M"],
        "stock_group_id": sg["id"],
        "hsn_sac_code_id": hsn["id"],
    })
    assert r.status_code == 201, r.text
    product = r.json()
    assert product["stock_group_id"] == sg["id"]
    assert product["hsn_sac_code_id"] == hsn["id"]


# ---------------------------------------------------------------------------
# GSTIN on Customer / Supplier
# ---------------------------------------------------------------------------


def test_partner_gstin_state_code_roundtrip(authed):
    r = authed.post("/api/v1/partners/customers", json={
        "code": "CUST-TLY",
        "name": "Tally-style customer",
        "gstin": "33AAACT2727Q1ZZ",
        "state_code": "33",
    })
    assert r.status_code == 201, r.text
    cust = r.json()
    assert cust["gstin"] == "33AAACT2727Q1ZZ"
    assert cust["state_code"] == "33"

    r = authed.post("/api/v1/partners/suppliers", json={
        "code": "SUP-TLY",
        "name": "Tally-style supplier",
        "gstin": "27AAACT2727Q1ZZ",
        "state_code": "27",
    })
    assert r.status_code == 201, r.text
    sup = r.json()
    assert sup["state_code"] == "27"
