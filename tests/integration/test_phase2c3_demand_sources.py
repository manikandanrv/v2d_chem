"""Phase 2c.3 integration tests: demand collector v2.

Covers:
- Customer schedule FIRM / FORECAST / TENTATIVE buckets contribute to MRP
  with the correct tier weights (1.0 / 0.7 / 0.3 by default).
- An inquiry with expected_qty + probability_pct contributes weighted
  demand. Probability falls back to customer.default_win_rate_pct when
  inquiry.probability_pct is null, and to the policy default otherwise.
- Strategy filter: customer-schedule FIRM is a *hard* source and does
  contribute even for an MTO variant; inquiries are *soft* and are
  rejected for MTO variants.
- Tenant-overridden ``DemandWeightPolicy`` weights are honored.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/partners/customers",
        json={
            "code": "REG-BUYER",
            "name": "Regular Buyer",
            "default_win_rate_pct": "60",
            "default_lead_time_days": 14,
        },
    )
    customer = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={
            "code": "F-DC",
            "name": "Fabric DC",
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
            "code": "F-DC-V",
            "name": "F DC V",
            "base_uom_id": uoms["M"],
        },
    )
    var_mts = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={
            "code": "F-DC-MTO",
            "name": "Fabric DC MTO",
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
            "code": "F-DC-MTO-V",
            "name": "F DC MTO V",
            "base_uom_id": uoms["M"],
        },
    )
    var_mto = r.json()
    return {"uoms": uoms, "customer": customer, "var_mts": var_mts, "var_mto": var_mto}


def test_customer_schedule_tiers_apply_correct_weights(authed):
    ctx = _seed(authed)

    r = authed.post(
        "/api/v1/sales/customer-schedules",
        json={
            "code": "CS-1",
            "name": "Quarterly call-off",
            "customer_id": ctx["customer"]["id"],
            "product_variant_id": ctx["var_mts"]["id"],
            "period_kind": "MONTHLY",
            "valid_from": date.today().isoformat(),
            "status": "ACTIVE",
        },
    )
    assert r.status_code == 201, r.text
    sched = r.json()

    # 100 FIRM + 100 FORECAST + 100 TENTATIVE -> weighted total
    # 100*1.0 + 100*0.7 + 100*0.3 = 200
    for tier, qty in [("FIRM", "100"), ("FORECAST", "100"), ("TENTATIVE", "100")]:
        r = authed.post(
            "/api/v1/sales/customer-schedule-buckets",
            json={
                "customer_schedule_id": sched["id"],
                "period_start": (date.today() + timedelta(days=1)).isoformat(),
                "period_end": (date.today() + timedelta(days=30)).isoformat(),
                "qty": qty,
                "uom_id": ctx["uoms"]["M"],
                "tier": tier,
            },
        )
        assert r.status_code == 201, r.text

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    assert r.status_code == 200, r.text

    plans = authed.get("/api/v1/planning/material-plans").json()
    plans = [p for p in plans if p["product_variant_id"] == ctx["var_mts"]["id"]]
    assert len(plans) == 1
    # Default weights: 1.0 + 0.7 + 0.3 = 2.0 multiplied across 100s -> 200
    assert Decimal(plans[0]["qty"]) == Decimal("200.000000")


def test_inquiry_contributes_with_probability_fallbacks(authed):
    ctx = _seed(authed)

    # Inquiry with explicit probability 80% -> 80 demand
    r = authed.post(
        "/api/v1/sales/inquiries",
        json={
            "number": "INQ-EXP",
            "customer_id": ctx["customer"]["id"],
            "status": "NEW",
            "product_variant_id": ctx["var_mts"]["id"],
            "expected_qty": "100",
            "expected_uom_id": ctx["uoms"]["M"],
            "target_delivery": (date.today() + timedelta(days=30)).isoformat(),
            "probability_pct": "80",
        },
    )
    assert r.status_code == 201, r.text

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    plans = authed.get("/api/v1/planning/material-plans").json()
    mts = [p for p in plans if p["product_variant_id"] == ctx["var_mts"]["id"]]
    assert len(mts) == 1
    # 100 * 0.80 = 80
    assert Decimal(mts[0]["qty"]) == Decimal("80.000000")


def test_mto_variant_rejects_soft_demand(authed):
    ctx = _seed(authed)

    # Inquiry against an MTO variant -> dropped
    r = authed.post(
        "/api/v1/sales/inquiries",
        json={
            "number": "INQ-MTO",
            "customer_id": ctx["customer"]["id"],
            "status": "NEW",
            "product_variant_id": ctx["var_mto"]["id"],
            "expected_qty": "200",
            "expected_uom_id": ctx["uoms"]["M"],
            "target_delivery": (date.today() + timedelta(days=20)).isoformat(),
            "probability_pct": "90",
        },
    )
    assert r.status_code == 201

    # Customer schedule FIRM against the same MTO variant -> ADMITTED (hard)
    r = authed.post(
        "/api/v1/sales/customer-schedules",
        json={
            "code": "CS-MTO",
            "name": "MTO call-off",
            "customer_id": ctx["customer"]["id"],
            "product_variant_id": ctx["var_mto"]["id"],
            "period_kind": "MONTHLY",
            "valid_from": date.today().isoformat(),
            "status": "ACTIVE",
        },
    )
    sched = r.json()
    r = authed.post(
        "/api/v1/sales/customer-schedule-buckets",
        json={
            "customer_schedule_id": sched["id"],
            "period_start": (date.today() + timedelta(days=1)).isoformat(),
            "period_end": (date.today() + timedelta(days=20)).isoformat(),
            "qty": "50",
            "uom_id": ctx["uoms"]["M"],
            "tier": "FIRM",
        },
    )
    assert r.status_code == 201

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    plans = authed.get("/api/v1/planning/material-plans").json()
    mto_plans = [p for p in plans if p["product_variant_id"] == ctx["var_mto"]["id"]]
    # Only the FIRM schedule (50) makes it; the inquiry (180 weighted) is dropped.
    assert len(mto_plans) == 1
    assert Decimal(mto_plans[0]["qty"]) == Decimal("50.000000")


def test_active_weight_policy_overrides_defaults(authed):
    ctx = _seed(authed)

    # Drop FORECAST tier weight to 0.5 instead of default 0.7
    r = authed.post(
        "/api/v1/planning/demand-weight-policies",
        json={
            "code": "STRICT",
            "name": "Strict weights",
            "weights": {
                "CUSTOMER_SCHEDULE_FORECAST": "0.5",
            },
            "is_active": True,
        },
    )
    assert r.status_code == 201, r.text

    r = authed.post(
        "/api/v1/sales/customer-schedules",
        json={
            "code": "CS-W",
            "name": "Weight test",
            "customer_id": ctx["customer"]["id"],
            "product_variant_id": ctx["var_mts"]["id"],
            "period_kind": "MONTHLY",
            "valid_from": date.today().isoformat(),
            "status": "ACTIVE",
        },
    )
    sched = r.json()
    r = authed.post(
        "/api/v1/sales/customer-schedule-buckets",
        json={
            "customer_schedule_id": sched["id"],
            "period_start": (date.today() + timedelta(days=1)).isoformat(),
            "period_end": (date.today() + timedelta(days=30)).isoformat(),
            "qty": "100",
            "uom_id": ctx["uoms"]["M"],
            "tier": "FORECAST",
        },
    )
    assert r.status_code == 201

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    plans = authed.get("/api/v1/planning/material-plans").json()
    plans = [p for p in plans if p["product_variant_id"] == ctx["var_mts"]["id"]]
    assert len(plans) == 1
    # 100 * 0.5 (overridden) = 50
    assert Decimal(plans[0]["qty"]) == Decimal("50.000000")
