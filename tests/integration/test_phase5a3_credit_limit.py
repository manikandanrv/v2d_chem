"""Phase 5a.3 — customer credit-limit enforcement at SO confirm."""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed, *, credit_limit=None):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    body = {"code": f"C-{uuid.uuid4().hex[:5]}", "name": "C", "payment_terms_days": 30}
    if credit_limit is not None:
        body["credit_limit"] = credit_limit
    cust = authed.post("/api/v1/partners/customers", json=body).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"FB-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    var = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"CR-O-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"CR-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    return {"uoms": uoms, "customer": cust, "var": var, "plant": plant}


def _create_so_with_line(authed, ctx, *, line_total: str):
    """Build a DRAFT SO with one line whose line_total is exactly
    ``line_total`` (qty=1 × that as unit_price)."""
    so = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": f"SO-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "plant_id": ctx["plant"]["id"],
            "currency": "INR",
            "status": "DRAFT",
        },
    ).json()
    authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["var"]["id"],
            "qty_ordered": "1",
            "uom_id": ctx["uoms"]["M"],
            "unit_price": line_total,
            "line_total": line_total,
        },
    )
    return so


def test_credit_exposure_zero_for_new_customer(authed):
    ctx = _seed(authed, credit_limit="100000")
    body = authed.get(
        f"/api/v1/sales/customers/{ctx['customer']['id']}/credit-exposure"
    ).json()
    assert Decimal(body["credit_limit"]) == Decimal("100000.00")
    assert Decimal(body["open_ar"]) == Decimal("0")
    assert Decimal(body["open_so"]) == Decimal("0")
    assert Decimal(body["available"]) == Decimal("100000.00")


def test_confirm_so_within_limit_succeeds(authed):
    ctx = _seed(authed, credit_limit="100000")
    so = _create_so_with_line(authed, ctx, line_total="50000")
    r = authed.post(
        f"/api/v1/sales/orders/{so['id']}/confirm",
        json={"override_credit": False},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "CONFIRMED"
    assert Decimal(body["so_total"]) == Decimal("50000.0000")
    assert body["credit_override_used"] is False


def test_confirm_so_blocked_when_over_limit(authed):
    ctx = _seed(authed, credit_limit="10000")
    so = _create_so_with_line(authed, ctx, line_total="50000")
    r = authed.post(
        f"/api/v1/sales/orders/{so['id']}/confirm",
        json={"override_credit": False},
    )
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["error_code"] == "sales.credit_limit_exceeded"
    assert "Credit limit exceeded" in detail["message"]


def test_override_credit_lets_confirm_proceed(authed):
    ctx = _seed(authed, credit_limit="10000")
    so = _create_so_with_line(authed, ctx, line_total="50000")
    r = authed.post(
        f"/api/v1/sales/orders/{so['id']}/confirm",
        json={"override_credit": True},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "CONFIRMED"
    assert body["credit_override_used"] is True


def test_no_credit_limit_skips_gate(authed):
    """Customer with credit_limit=NULL is unrestricted."""
    ctx = _seed(authed)  # no credit_limit
    so = _create_so_with_line(authed, ctx, line_total="999999")
    r = authed.post(
        f"/api/v1/sales/orders/{so['id']}/confirm",
        json={"override_credit": False},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "CONFIRMED"


def test_existing_open_ar_consumes_credit(authed):
    """A POSTED invoice eats into the available credit."""
    ctx = _seed(authed, credit_limit="100000")
    # Post a 60k invoice → uses 60k of credit
    inv = authed.post(
        "/api/v1/finance/invoices",
        json={
            "number": f"INV-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "lines": [
                {"qty": "1", "unit_price": "60000", "uom_id": ctx["uoms"]["M"]}
            ],
        },
    ).json()
    authed.post(f"/api/v1/finance/invoices/{inv['id']}/post")
    body = authed.get(
        f"/api/v1/sales/customers/{ctx['customer']['id']}/credit-exposure"
    ).json()
    assert Decimal(body["open_ar"]) == Decimal("60000.0000")
    assert Decimal(body["available"]) == Decimal("40000.0000")
    # 50k SO would push us to 110k → over limit
    so = _create_so_with_line(authed, ctx, line_total="50000")
    r = authed.post(
        f"/api/v1/sales/orders/{so['id']}/confirm",
        json={"override_credit": False},
    )
    assert r.status_code == 409


def test_confirmed_so_counts_in_open_so(authed):
    """A CONFIRMED SO eats into available credit for the next confirm."""
    ctx = _seed(authed, credit_limit="100000")
    so1 = _create_so_with_line(authed, ctx, line_total="60000")
    authed.post(
        f"/api/v1/sales/orders/{so1['id']}/confirm",
        json={"override_credit": False},
    )
    body = authed.get(
        f"/api/v1/sales/customers/{ctx['customer']['id']}/credit-exposure"
    ).json()
    assert Decimal(body["open_so"]) == Decimal("60000.0000")
    assert Decimal(body["available"]) == Decimal("40000.0000")


def test_cannot_confirm_so_without_lines(authed):
    ctx = _seed(authed, credit_limit="100000")
    so = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": f"SO-{uuid.uuid4().hex[:6]}",
            "customer_id": ctx["customer"]["id"],
            "plant_id": ctx["plant"]["id"],
            "currency": "INR",
            "status": "DRAFT",
        },
    ).json()
    r = authed.post(
        f"/api/v1/sales/orders/{so['id']}/confirm",
        json={"override_credit": False},
    )
    assert r.status_code == 409
    assert "no lines" in r.json()["detail"].lower()


def test_cannot_confirm_already_confirmed_so(authed):
    ctx = _seed(authed, credit_limit="100000")
    so = _create_so_with_line(authed, ctx, line_total="1000")
    authed.post(
        f"/api/v1/sales/orders/{so['id']}/confirm",
        json={"override_credit": False},
    )
    r = authed.post(
        f"/api/v1/sales/orders/{so['id']}/confirm",
        json={"override_credit": False},
    )
    assert r.status_code == 409
    assert "DRAFT" in r.json()["detail"] or "status" in r.json()["detail"].lower()
