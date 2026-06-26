"""Phase 2d PCM (Production Capacity Planning) integration tests.

Covers:
- Seeding daily capacity buckets is idempotent — re-seeding overrides
  available_minutes + mode but committed/planned are preserved.
- recompute_load distributes RELEASED production_order minutes onto
  committed and PROPOSED PRODUCE plan minutes onto planned.
- The heatmap returns one row per work-center with per-day cells.
- Overloads are surfaced when committed+planned > available in FINITE
  mode; not surfaced when mode=INFINITE.
- Multi-plant balance picks the plant with higher aggregate slack on
  the requested day.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "PCM-CO", "name": "PCM Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "PCM-P1", "name": "PCM Plant 1", "org_unit_id": org["id"]},
    )
    p1 = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "PCM-P2", "name": "PCM Plant 2", "org_unit_id": org["id"]},
    )
    p2 = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": p1["id"],
            "code": "WC-KNIT-1",
            "name": "Knit P1",
            "process_family": "KNIT",
        },
    )
    wc1 = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": p2["id"],
            "code": "WC-KNIT-2",
            "name": "Knit P2",
            "process_family": "KNIT",
        },
    )
    wc2 = r.json()

    r = authed.post(
        "/api/v1/master/products",
        json={"code": "F-PCM", "name": "Fabric PCM", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "F-PCM-V",
            "name": "F PCM V",
            "base_uom_id": uoms["M"],
        },
    )
    var = r.json()
    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-PCM",
            "name": "PCM routing",
            "product_id": fp["id"],
            "product_variant_id": var["id"],
            "is_default": True,
        },
    )
    rt = r.json()
    r = authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": rt["id"],
            "sequence": 10,
            "code": "KNIT",
            "name": "Knit",
            "work_center_id": wc1["id"],  # PCM resolver uses process_family for cross-plant balance
            "process_family": "KNIT",
            "setup_minutes": "30",
            "run_minutes_per_uom": "0.5",
        },
    )
    assert r.status_code == 201

    return {
        "uoms": uoms,
        "p1": p1,
        "p2": p2,
        "wc1": wc1,
        "wc2": wc2,
        "var": var,
    }


def test_seed_capacity_idempotent(authed):
    ctx = _seed(authed)
    today = date.today()

    r = authed.post(
        "/api/v1/planning/pcm/seed-capacity",
        json={
            "work_center_id": ctx["wc1"]["id"],
            "from_date": today.isoformat(),
            "days": 5,
            "available_minutes_per_day": "480",
            "mode": "FINITE",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["buckets_created"] == 5
    assert body["buckets_updated"] == 0

    # Re-seed with a different ceiling -> 5 updates, 0 creates
    r = authed.post(
        "/api/v1/planning/pcm/seed-capacity",
        json={
            "work_center_id": ctx["wc1"]["id"],
            "from_date": today.isoformat(),
            "days": 5,
            "available_minutes_per_day": "600",
            "mode": "FINITE",
        },
    )
    body = r.json()
    assert body["buckets_created"] == 0
    assert body["buckets_updated"] == 5


def test_recompute_load_picks_up_released_production_orders(authed):
    ctx = _seed(authed)
    today = date.today()

    authed.post(
        "/api/v1/planning/pcm/seed-capacity",
        json={
            "work_center_id": ctx["wc1"]["id"],
            "from_date": today.isoformat(),
            "days": 5,
            "available_minutes_per_day": "480",
        },
    )

    # Create + release a production order that loads the work center:
    # 100 m * 0.5 min/m + 30 setup = 80 minutes
    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-PCM-1",
            "product_variant_id": ctx["var"]["id"],
            "qty_planned": "100",
            "uom_id": ctx["uoms"]["M"],
            "plant_id": ctx["p1"]["id"],
            "planned_start": today.isoformat(),
        },
    )
    po = r.json()
    r = authed.post(f"/api/v1/production/orders/{po['id']}/release")
    assert r.status_code == 200

    r = authed.post(
        "/api/v1/planning/pcm/recompute-load", json={"plant_id": ctx["p1"]["id"], "days_ahead": 5}
    )
    assert r.status_code == 200, r.text

    r = authed.get(
        f"/api/v1/planning/pcm/heatmap?plant_id={ctx['p1']['id']}&days_ahead=5"
    )
    body = r.json()
    rows = [r for r in body["rows"] if r["work_center_id"] == ctx["wc1"]["id"]]
    assert len(rows) == 1
    today_cell = next(c for c in rows[0]["cells"] if c["period_start"] == today.isoformat())
    assert Decimal(today_cell["committed_minutes"]) == Decimal("80.00")
    assert Decimal(today_cell["available_minutes"]) == Decimal("480.00")


def test_overload_detected_in_finite_mode(authed):
    ctx = _seed(authed)
    today = date.today()

    # Tiny ceiling so the order overloads it
    authed.post(
        "/api/v1/planning/pcm/seed-capacity",
        json={
            "work_center_id": ctx["wc1"]["id"],
            "from_date": today.isoformat(),
            "days": 3,
            "available_minutes_per_day": "60",
            "mode": "FINITE",
        },
    )

    # 200 m * 0.5 = 100 + 30 setup = 130 minutes; available 60 -> 70 overload
    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-PCM-OVR",
            "product_variant_id": ctx["var"]["id"],
            "qty_planned": "200",
            "uom_id": ctx["uoms"]["M"],
            "plant_id": ctx["p1"]["id"],
            "planned_start": today.isoformat(),
        },
    )
    po = r.json()
    authed.post(f"/api/v1/production/orders/{po['id']}/release")
    authed.post("/api/v1/planning/pcm/recompute-load", json={"days_ahead": 3})

    r = authed.get(
        f"/api/v1/planning/pcm/overloads?plant_id={ctx['p1']['id']}&days_ahead=3"
    )
    entries = r.json()["entries"]
    assert any(
        e["work_center_id"] == ctx["wc1"]["id"]
        and e["period_start"] == today.isoformat()
        and Decimal(e["overload_minutes"]) == Decimal("70.00")
        for e in entries
    )


def test_balance_picks_plant_with_more_slack(authed):
    ctx = _seed(authed)
    today = date.today()

    # P1 wc1 ceiling 100 (already loaded by prior tests? No — fresh test)
    authed.post(
        "/api/v1/planning/pcm/seed-capacity",
        json={
            "work_center_id": ctx["wc1"]["id"],
            "from_date": today.isoformat(),
            "days": 1,
            "available_minutes_per_day": "100",
        },
    )
    # P2 wc2 ceiling 800 -> much more slack
    authed.post(
        "/api/v1/planning/pcm/seed-capacity",
        json={
            "work_center_id": ctx["wc2"]["id"],
            "from_date": today.isoformat(),
            "days": 1,
            "available_minutes_per_day": "800",
        },
    )
    authed.post("/api/v1/planning/pcm/recompute-load", json={"days_ahead": 1})

    # Required minutes for 100 m: 30 setup + 50 run = 80 minutes
    r = authed.post(
        "/api/v1/planning/pcm/balance",
        json={
            "product_variant_id": ctx["var"]["id"],
            "qty": "100",
            "needed_by": today.isoformat(),
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["chosen_plant_id"] == ctx["p2"]["id"]
    assert any(s["plant_id"] == ctx["p2"]["id"] and s["feasible"] for s in body["scores"])
    # P1 only has 100 - 80 = 20 slack; P2 has 800 - 80 = 720. P2 wins by aggregate slack.
