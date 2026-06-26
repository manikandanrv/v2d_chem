"""Phase 5a.2 — pricing engine.

Covers the resolver specificity rules + the auto-price hook on
SO line creation:

1. Default list + variant-specific entry → that entry wins for
   any customer.
2. Customer-specific list beats default list when the entry
   exists in both.
3. Quantity tiers — largest min_qty ≤ requested qty wins.
4. Discount % is applied to ``effective_unit_price``.
5. No matching list → ``source = "no_match"``.
6. SO line creation auto-stamps ``unit_price`` when the caller
   omits it (or sends 0).
7. SO line creation respects an explicit ``unit_price`` override.
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    cust = authed.post(
        "/api/v1/partners/customers",
        json={"code": f"PRC-{uuid.uuid4().hex[:5]}", "name": "C", "payment_terms_days": 30},
    ).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"FB-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    var = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    plant = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"PRC-O-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    p2 = authed.post(
        "/api/v1/base/plants",
        json={"code": f"PRC-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": plant["id"]},
    ).json()
    return {"uoms": uoms, "customer": cust, "var": var, "plant": p2}


def _create_list(authed, *, code, customer_id=None, is_default=False, status="ACTIVE", currency="INR"):
    body = {
        "code": code,
        "name": code,
        "currency": currency,
        "status": status,
        "is_default": is_default,
    }
    if customer_id:
        body["customer_id"] = customer_id
    return authed.post("/api/v1/sales/price-lists", json=body).json()


def _create_entry(
    authed,
    *,
    list_id,
    variant_id=None,
    min_qty="0",
    unit_price,
    discount_pct="0",
):
    body = {
        "price_list_id": list_id,
        "min_qty": min_qty,
        "unit_price": unit_price,
        "discount_pct": discount_pct,
    }
    if variant_id:
        body["product_variant_id"] = variant_id
    return authed.post("/api/v1/sales/price-list-entries", json=body).json()


# ---------------------------------------------------------------------------
# Resolver
# ---------------------------------------------------------------------------


def test_default_list_variant_entry_wins(authed):
    ctx = _seed(authed)
    pl = _create_list(authed, code=f"DEF-{uuid.uuid4().hex[:5]}", is_default=True)
    _create_entry(authed, list_id=pl["id"], variant_id=ctx["var"]["id"], unit_price="120")

    r = authed.post(
        "/api/v1/sales/resolve-price",
        json={
            "customer_id": ctx["customer"]["id"],
            "product_variant_id": ctx["var"]["id"],
            "qty": "10",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "default_list"
    assert Decimal(body["effective_unit_price"]) == Decimal("120.0000")


def test_customer_list_beats_default(authed):
    """Customer-specific list with a higher price still wins on
    specificity even though default has a lower one."""
    ctx = _seed(authed)
    default = _create_list(authed, code=f"DEF-{uuid.uuid4().hex[:5]}", is_default=True)
    _create_entry(authed, list_id=default["id"], variant_id=ctx["var"]["id"], unit_price="100")

    cust_list = _create_list(
        authed, code=f"CUST-{uuid.uuid4().hex[:5]}", customer_id=ctx["customer"]["id"]
    )
    _create_entry(authed, list_id=cust_list["id"], variant_id=ctx["var"]["id"], unit_price="150")

    body = authed.post(
        "/api/v1/sales/resolve-price",
        json={
            "customer_id": ctx["customer"]["id"],
            "product_variant_id": ctx["var"]["id"],
            "qty": "1",
        },
    ).json()
    assert body["source"] == "customer_list"
    assert Decimal(body["effective_unit_price"]) == Decimal("150.0000")


def test_qty_tier_picks_largest_min_qty_le_requested(authed):
    ctx = _seed(authed)
    pl = _create_list(authed, code=f"DEF-{uuid.uuid4().hex[:5]}", is_default=True)
    _create_entry(authed, list_id=pl["id"], variant_id=ctx["var"]["id"], unit_price="120", min_qty="0")
    _create_entry(authed, list_id=pl["id"], variant_id=ctx["var"]["id"], unit_price="100", min_qty="50")
    _create_entry(authed, list_id=pl["id"], variant_id=ctx["var"]["id"], unit_price="80", min_qty="200")

    # qty=10 → tier 0
    r = authed.post(
        "/api/v1/sales/resolve-price",
        json={"customer_id": ctx["customer"]["id"], "product_variant_id": ctx["var"]["id"], "qty": "10"},
    ).json()
    assert Decimal(r["effective_unit_price"]) == Decimal("120.0000")
    # qty=100 → tier 50
    r = authed.post(
        "/api/v1/sales/resolve-price",
        json={"customer_id": ctx["customer"]["id"], "product_variant_id": ctx["var"]["id"], "qty": "100"},
    ).json()
    assert Decimal(r["effective_unit_price"]) == Decimal("100.0000")
    # qty=500 → tier 200
    r = authed.post(
        "/api/v1/sales/resolve-price",
        json={"customer_id": ctx["customer"]["id"], "product_variant_id": ctx["var"]["id"], "qty": "500"},
    ).json()
    assert Decimal(r["effective_unit_price"]) == Decimal("80.0000")
    assert Decimal(r["min_qty_tier"]) == Decimal("200")


def test_discount_pct_applied(authed):
    ctx = _seed(authed)
    pl = _create_list(authed, code=f"DEF-{uuid.uuid4().hex[:5]}", is_default=True)
    _create_entry(
        authed,
        list_id=pl["id"],
        variant_id=ctx["var"]["id"],
        unit_price="100",
        discount_pct="20",
    )
    body = authed.post(
        "/api/v1/sales/resolve-price",
        json={"customer_id": ctx["customer"]["id"], "product_variant_id": ctx["var"]["id"], "qty": "1"},
    ).json()
    assert Decimal(body["unit_price"]) == Decimal("100")
    assert Decimal(body["discount_pct"]) == Decimal("20.000")
    assert Decimal(body["effective_unit_price"]) == Decimal("80.0000")


def test_no_match_returns_no_match_source(authed):
    ctx = _seed(authed)
    body = authed.post(
        "/api/v1/sales/resolve-price",
        json={"customer_id": ctx["customer"]["id"], "product_variant_id": ctx["var"]["id"], "qty": "1"},
    ).json()
    assert body["source"] == "no_match"
    assert body["unit_price"] is None


# ---------------------------------------------------------------------------
# Auto-price hook on SO line creation
# ---------------------------------------------------------------------------


def test_so_line_auto_prices_when_unit_price_zero(authed):
    """Posting a line with ``unit_price=0`` triggers the resolver to
    fill in the default list's price, and ``line_total`` is
    re-computed from qty × resolved price."""
    ctx = _seed(authed)
    pl = _create_list(authed, code=f"DEF-{uuid.uuid4().hex[:5]}", is_default=True)
    _create_entry(authed, list_id=pl["id"], variant_id=ctx["var"]["id"], unit_price="120")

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
    line = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["var"]["id"],
            "qty_ordered": "10",
            "uom_id": ctx["uoms"]["M"],
            "unit_price": "0",
            "line_total": "0",
        },
    ).json()
    assert Decimal(line["unit_price"]) == Decimal("120.0000")
    assert Decimal(line["line_total"]) == Decimal("1200.0000")


def test_so_line_explicit_price_wins_over_resolver(authed):
    """When the caller supplies a non-zero ``unit_price``, the
    resolver is skipped — the explicit price stamps the line."""
    ctx = _seed(authed)
    pl = _create_list(authed, code=f"DEF-{uuid.uuid4().hex[:5]}", is_default=True)
    _create_entry(authed, list_id=pl["id"], variant_id=ctx["var"]["id"], unit_price="120")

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
    line = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["var"]["id"],
            "qty_ordered": "10",
            "uom_id": ctx["uoms"]["M"],
            "unit_price": "200",
            "line_total": "2000",
        },
    ).json()
    assert Decimal(line["unit_price"]) == Decimal("200")
    assert Decimal(line["line_total"]) == Decimal("2000")
