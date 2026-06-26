"""Phase 2c.1 integration tests: planning strategies (MTO/MTS/ETO/ATO).

Covers:
- Default strategy is MTO; MRP only generates plans against confirmed
  SO demand (forecasts ignored).
- Switching the product to MTS makes MRP propose against forecasts even
  with no SO.
- ETO is opaque to MRP (no plans generated for that variant).
- Per-variant override beats the product default.
"""

from __future__ import annotations

from datetime import date, timedelta


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "CUST-2C", "name": "Strategy Buyer"},
    )
    customer = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={
            "code": "F-MTO",
            "name": "Fabric MTO",
            "type": "FABRIC",
            "base_uom_id": uoms["M"],
            "planning_strategy": "MTO",
        },
    )
    fp_mto = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp_mto["id"],
            "code": "F-MTO-V",
            "name": "F MTO V",
            "base_uom_id": uoms["M"],
        },
    )
    var_mto = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={
            "code": "F-MTS",
            "name": "Fabric MTS",
            "type": "FABRIC",
            "base_uom_id": uoms["M"],
            "planning_strategy": "MTS",
        },
    )
    fp_mts = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp_mts["id"],
            "code": "F-MTS-V",
            "name": "F MTS V",
            "base_uom_id": uoms["M"],
        },
    )
    var_mts = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={
            "code": "F-ETO",
            "name": "Fabric ETO",
            "type": "FABRIC",
            "base_uom_id": uoms["M"],
            "planning_strategy": "ETO",
        },
    )
    fp_eto = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp_eto["id"],
            "code": "F-ETO-V",
            "name": "F ETO V",
            "base_uom_id": uoms["M"],
        },
    )
    var_eto = r.json()
    return {
        "uoms": uoms,
        "customer": customer,
        "var_mto": var_mto,
        "var_mts": var_mts,
        "var_eto": var_eto,
    }


def _add_so(authed, ctx, variant, qty: str, suffix: str):
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": f"SO-{suffix}",
            "customer_id": ctx["customer"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": (date.today() + timedelta(days=20)).isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": variant["id"],
            "qty_ordered": qty,
            "uom_id": ctx["uoms"]["M"],
        },
    )
    assert r.status_code == 201, r.text


def _add_forecast(authed, ctx, variant, qty: str, suffix: str):
    r = authed.post(
        "/api/v1/planning/forecasts",
        json={
            "code": f"FC-{suffix}",
            "name": f"Forecast {suffix}",
            "product_variant_id": variant["id"],
            "period_start": date.today().isoformat(),
            "period_end": (date.today() + timedelta(days=30)).isoformat(),
            "qty": qty,
            "uom_id": ctx["uoms"]["M"],
            "status": "ACTIVE",
        },
    )
    assert r.status_code == 201, r.text


def test_mto_ignores_forecast_mts_uses_it_eto_skips_all(authed):
    ctx = _seed(authed)

    # Forecasts for all three variants
    _add_forecast(authed, ctx, ctx["var_mto"], "100", "MTO")
    _add_forecast(authed, ctx, ctx["var_mts"], "100", "MTS")
    _add_forecast(authed, ctx, ctx["var_eto"], "100", "ETO")

    # SO for MTO and ETO variants only (no SO for MTS)
    _add_so(authed, ctx, ctx["var_mto"], "50", "MTO")
    _add_so(authed, ctx, ctx["var_eto"], "50", "ETO")

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    assert r.status_code == 200, r.text

    plans = authed.get("/api/v1/planning/material-plans").json()
    by_variant = {}
    for p in plans:
        by_variant.setdefault(p["product_variant_id"], []).append(p)

    # MTO: SO 50 + ignored forecast 100 -> plan qty 50 (only the SO)
    mto_plans = by_variant.get(ctx["var_mto"]["id"], [])
    assert len(mto_plans) == 1
    assert mto_plans[0]["qty"] in ("50", "50.000000")

    # MTS: no SO, forecast 100 -> plan qty 100 (forecast respected)
    mts_plans = by_variant.get(ctx["var_mts"]["id"], [])
    assert len(mts_plans) == 1
    assert mts_plans[0]["qty"] in ("100", "100.000000")

    # ETO: SO 50 ignored, forecast 100 ignored -> no plan
    assert ctx["var_eto"]["id"] not in by_variant


def test_variant_override_beats_product_default(authed):
    ctx = _seed(authed)

    # Override the MTO variant to MTS
    r = authed.get(f"/api/v1/master/product-variants/{ctx['var_mto']['id']}")
    # Variants don't have an update endpoint in Phase 1b CRUD; use a fresh
    # variant under the MTO product with explicit override instead.
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": ctx["var_mto"]["product_id"],
            "code": "F-MTO-OVR",
            "name": "F MTO override to MTS",
            "base_uom_id": ctx["uoms"]["M"],
            "planning_strategy_override": "MTS",
        },
    )
    assert r.status_code == 201, r.text
    overridden = r.json()

    _add_forecast(authed, ctx, overridden, "75", "OVR")
    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    assert r.status_code == 200

    plans = authed.get("/api/v1/planning/material-plans").json()
    overridden_plans = [p for p in plans if p["product_variant_id"] == overridden["id"]]
    # The variant inherits MTO from product but the override flips to MTS,
    # so the forecast is honored even without an SO.
    assert len(overridden_plans) == 1
    assert overridden_plans[0]["qty"] in ("75", "75.000000")
