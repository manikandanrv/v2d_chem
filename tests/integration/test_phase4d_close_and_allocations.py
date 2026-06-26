"""Phase 4d — continuous close + tag-based allocations + tag-filtered TB."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    """Bootstrap a customer + a posted invoice (which lands a real
    journal we can run trial-balance / allocations against)."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    cust = authed.post(
        "/api/v1/partners/customers",
        json={"code": f"C-{uuid.uuid4().hex[:5]}", "name": "C", "payment_terms_days": 30},
    ).json()
    return {"uoms": uoms, "customer": cust}


def _post_invoice(authed, ctx, *, total_qty="100", unit_price="100", days_ago=0, tag=None):
    """Create + post an invoice; optional ``tag`` not yet wired into
    invoice line creation, but the trial-balance test below patches
    journal_line.tags directly to exercise the filter."""
    inv = authed.post(
        "/api/v1/finance/invoices",
        json={
            "number": f"INV-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "invoice_date": (date.today() - timedelta(days=days_ago)).isoformat(),
            "lines": [{"qty": total_qty, "unit_price": unit_price, "uom_id": ctx["uoms"]["M"]}],
        },
    ).json()
    authed.post(f"/api/v1/finance/invoices/{inv['id']}/post")
    return inv


# ---------------------------------------------------------------------------
# Period close
# ---------------------------------------------------------------------------


def test_soft_close_stamps_late_post_on_subsequent_lines(authed, db_engine):
    """After soft-closing this month, the next posted invoice has
    ``late_post=True`` on every journal_line."""
    from sqlalchemy import text

    ctx = _seed(authed)
    ym = date.today().strftime("%Y-%m")

    # Soft-close the current month
    r = authed.post("/api/v1/finance/posting-periods/soft-close", json={"year_month": ym})
    assert r.status_code == 200
    assert r.json()["status"] == "SOFT_CLOSED"

    # Post an invoice → its journal_lines should all carry late_post=True
    inv = _post_invoice(authed, ctx, total_qty="10", unit_price="100")

    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": authed.tenant_id})
        rows = conn.execute(
            text(
                "SELECT late_post FROM finance.journal_line jl "
                "JOIN finance.customer_invoice ci ON ci.posted_journal_id = jl.journal_entry_id "
                "WHERE ci.id = :iid"
            ),
            {"iid": inv["id"]},
        ).all()
    assert rows and all(r[0] is True for r in rows)


def test_hard_close_blocks_posting(authed):
    ctx = _seed(authed)
    ym = date.today().strftime("%Y-%m")

    authed.post("/api/v1/finance/posting-periods/hard-close", json={"year_month": ym})

    inv = authed.post(
        "/api/v1/finance/invoices",
        json={
            "number": f"INV-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "invoice_date": date.today().isoformat(),
            "lines": [{"qty": "1", "unit_price": "100", "uom_id": ctx["uoms"]["M"]}],
        },
    ).json()
    r = authed.post(f"/api/v1/finance/invoices/{inv['id']}/post")
    assert r.status_code == 409
    assert "HARD_CLOSED" in r.json()["detail"]


def test_reopen_allows_posting_again(authed):
    ctx = _seed(authed)
    ym = date.today().strftime("%Y-%m")
    authed.post("/api/v1/finance/posting-periods/hard-close", json={"year_month": ym})
    authed.post("/api/v1/finance/posting-periods/reopen", json={"year_month": ym})
    # Post must succeed
    _post_invoice(authed, ctx)


# ---------------------------------------------------------------------------
# Trial balance
# ---------------------------------------------------------------------------


def test_trial_balance_balances_after_one_invoice(authed):
    ctx = _seed(authed)
    _post_invoice(authed, ctx, total_qty="100", unit_price="50")
    r = authed.post("/api/v1/finance/trial-balance", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_balanced"] is True
    # AR (debit normal) and Revenue (credit normal) should both appear
    codes = [row["code"] for row in body["rows"]]
    assert any(c.startswith("AUTO-AR") for c in codes)
    assert any(c.startswith("AUTO-REV") for c in codes)


def test_trial_balance_tag_filter_drops_lines(authed, db_engine):
    """Patch one journal_line's tags to {'cost_center': 'MKT'}; query
    with a non-matching filter — that line is dropped from the TB."""
    from sqlalchemy import text

    ctx = _seed(authed)
    inv = _post_invoice(authed, ctx, total_qty="100", unit_price="50")

    # Tag the AR line on the invoice journal
    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": authed.tenant_id})
        conn.execute(
            text(
                "UPDATE finance.journal_line SET tags = cast(:t AS json) "
                "FROM finance.gl_account a "
                "WHERE finance.journal_line.gl_account_id = a.id "
                "  AND a.code LIKE 'AUTO-AR%' "
                "  AND finance.journal_line.journal_entry_id = "
                "      (SELECT posted_journal_id FROM finance.customer_invoice WHERE id = :iid)"
            ),
            {"t": '{"cost_center":"MKT"}', "iid": inv["id"]},
        )

    # Filter to a non-matching cost_center → AR row not in result
    body = authed.post(
        "/api/v1/finance/trial-balance",
        json={"tag_filters": {"cost_center": "EXPORT"}},
    ).json()
    codes = [row["code"] for row in body["rows"]]
    assert not any(c.startswith("AUTO-AR") for c in codes)


# ---------------------------------------------------------------------------
# Allocations
# ---------------------------------------------------------------------------


def test_allocation_preview_distributes_by_weight(authed, db_engine):
    """Preview a 60/40 allocation against a 1000 source-line bucket
    → emits two debit lines (600 + 400) and one credit (1000)."""
    from sqlalchemy import text

    ctx = _seed(authed)
    # Post a fresh invoice (lands AR debit + Revenue credit). Then
    # patch the AR debit's tags to source-filter scope so the
    # allocation rule picks it up.
    inv = _post_invoice(authed, ctx, total_qty="100", unit_price="10")  # 1000 total
    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": authed.tenant_id})
        conn.execute(
            text(
                "UPDATE finance.journal_line SET tags = cast(:t AS json) "
                "FROM finance.gl_account a "
                "WHERE finance.journal_line.gl_account_id = a.id "
                "  AND a.code LIKE 'AUTO-AR%' "
                "  AND finance.journal_line.journal_entry_id = "
                "      (SELECT posted_journal_id FROM finance.customer_invoice WHERE id = :iid)"
            ),
            {"t": '{"cost_center":"ADMIN"}', "iid": inv["id"]},
        )

    # Active rule: re-tag AR balance from ADMIN → 60% MKT + 40% EXPORT.
    rule = authed.post(
        "/api/v1/finance/allocation-rules",
        json={
            "code": f"ALC-{uuid.uuid4().hex[:5]}",
            "name": "AR re-tag ADMIN→MKT/EXPORT",
            "source_account_tag": "AR",
            "source_filter_tags": {"cost_center": "ADMIN"},
            "target_account_tag": "AR",
            "targets": [
                {"weight": "60", "tags": {"cost_center": "MKT"}},
                {"weight": "40", "tags": {"cost_center": "EXPORT"}},
            ],
            "status": "ACTIVE",
        },
    ).json()

    ym = date.today().strftime("%Y-%m")
    r = authed.post(
        f"/api/v1/finance/allocation-rules/{rule['id']}/preview",
        json={"year_month": ym},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["balanced"] is True
    assert Decimal(body["source_total"]) == Decimal("1000.0000")
    debits = [
        Decimal(ln["debit_amount"])
        for ln in body["lines"]
        if Decimal(ln.get("debit_amount") or "0") > 0
    ]
    assert sorted(debits) == [Decimal("400.0000"), Decimal("600.0000")]
    credits = sum(
        Decimal(ln["credit_amount"])
        for ln in body["lines"]
        if Decimal(ln.get("credit_amount") or "0") > 0
    )
    assert credits == Decimal("1000.0000")


def test_allocation_run_posts_balanced_journal(authed, db_engine):
    from sqlalchemy import text

    ctx = _seed(authed)
    inv = _post_invoice(authed, ctx, total_qty="100", unit_price="10")
    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": authed.tenant_id})
        conn.execute(
            text(
                "UPDATE finance.journal_line SET tags = cast(:t AS json) "
                "FROM finance.gl_account a "
                "WHERE finance.journal_line.gl_account_id = a.id "
                "  AND a.code LIKE 'AUTO-AR%' "
                "  AND finance.journal_line.journal_entry_id = "
                "      (SELECT posted_journal_id FROM finance.customer_invoice WHERE id = :iid)"
            ),
            {"t": '{"cost_center":"ADMIN"}', "iid": inv["id"]},
        )

    rule = authed.post(
        "/api/v1/finance/allocation-rules",
        json={
            "code": f"ALC-{uuid.uuid4().hex[:5]}",
            "name": "Run test",
            "source_account_tag": "AR",
            "source_filter_tags": {"cost_center": "ADMIN"},
            "target_account_tag": "AR",
            "targets": [{"weight": "100", "tags": {"cost_center": "MKT"}}],
            "status": "ACTIVE",
        },
    ).json()
    ym = date.today().strftime("%Y-%m")
    r = authed.post(
        f"/api/v1/finance/allocation-rules/{rule['id']}/run",
        json={"year_month": ym},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["executed"] is True
    assert body["journal_entry_id"] is not None

    # Trial balance with tag filter ADMIN should now net to zero on AR.
    tb = authed.post(
        "/api/v1/finance/trial-balance",
        json={"tag_filters": {"cost_center": "ADMIN"}},
    ).json()
    ar_rows = [r for r in tb["rows"] if r["code"].startswith("AUTO-AR")]
    if ar_rows:
        assert Decimal(ar_rows[0]["net"]) == Decimal("0")


def test_allocation_with_zero_source_emits_no_lines(authed):
    ctx = _seed(authed)
    _post_invoice(authed, ctx, total_qty="10", unit_price="10")
    rule = authed.post(
        "/api/v1/finance/allocation-rules",
        json={
            "code": f"ALC-{uuid.uuid4().hex[:5]}",
            "name": "No-op",
            "source_account_tag": "AR",
            "source_filter_tags": {"cost_center": "DOES_NOT_EXIST"},
            "targets": [{"weight": "100", "tags": {"cost_center": "MKT"}}],
            "status": "ACTIVE",
        },
    ).json()
    body = authed.post(
        f"/api/v1/finance/allocation-rules/{rule['id']}/preview",
        json={"year_month": date.today().strftime("%Y-%m")},
    ).json()
    assert body["lines"] == []
    assert body["balanced"] is True
