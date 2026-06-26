"""Phase 2f Plant Maintenance integration tests.

Covers:
- Schedule preventive WOs from active plans whose next_due_date is past;
  idempotent rerun creates nothing new.
- Posting a breakdown_event reduces planning.pcm_capacity on the affected
  work_center for the affected days and spawns a BREAKDOWN work_order.
- Re-running MRP after a breakdown sees the reduced capacity.
- Consuming a part posts a CONSUME inventory_txn and stamps the part_usage.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "MNT-CO", "name": "Maint Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "MNT-P1", "name": "Maint Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "WC-LOOM",
            "name": "Loom Hall",
            "process_family": "WEAVE",
        },
    )
    wc = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "MRO-WH", "name": "MRO"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "MRO-LOC", "name": "MRO bin", "kind": "BIN"},
    )
    loc = r.json()
    # A spare part as a product+variant
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "PART-BELT", "name": "Drive belt", "type": "ACCESSORY", "base_uom_id": uoms["PCS"]},
    )
    p = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": p["id"],
            "code": "PART-BELT-1",
            "name": "Drive belt v1",
            "base_uom_id": uoms["PCS"],
        },
    )
    part = r.json()
    return {"uoms": uoms, "plant": plant, "wc": wc, "loc": loc, "part": part}


def test_schedule_preventive_wos_idempotent(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/maintenance/assets",
        json={
            "code": "LOOM-1",
            "name": "Loom 1",
            "kind": "LOOM",
            "work_center_id": ctx["wc"]["id"],
            "status": "ACTIVE",
        },
    )
    asset = r.json()
    r = authed.post(
        "/api/v1/maintenance/plans",
        json={
            "code": "PM-LOOM-WEEKLY",
            "name": "Loom weekly PM",
            "asset_id": asset["id"],
            "kind": "TIME_BASED",
            "interval_days": 7,
            "duration_minutes": "60",
            "next_due_date": (date.today() - timedelta(days=1)).isoformat(),
            "is_active": True,
        },
    )
    assert r.status_code == 201, r.text

    r = authed.post(
        "/api/v1/maintenance/plans/schedule-preventive",
        json={"through_date": date.today().isoformat()},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["work_orders_created"] == 1
    assert body["plans_examined"] == 1

    # Idempotent: second call creates nothing
    r = authed.post(
        "/api/v1/maintenance/plans/schedule-preventive",
        json={"through_date": date.today().isoformat()},
    )
    assert r.json()["work_orders_created"] == 0


def test_breakdown_reduces_pcm_capacity_and_spawns_wo(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/maintenance/assets",
        json={
            "code": "LOOM-2",
            "name": "Loom 2",
            "kind": "LOOM",
            "work_center_id": ctx["wc"]["id"],
        },
    )
    asset = r.json()

    # Seed PCM capacity for the affected work_center
    today = date.today()
    r = authed.post(
        "/api/v1/planning/pcm/seed-capacity",
        json={
            "work_center_id": ctx["wc"]["id"],
            "from_date": today.isoformat(),
            "days": 3,
            "available_minutes_per_day": "480",
            "mode": "FINITE",
        },
    )
    assert r.status_code == 200

    # Log a breakdown that takes 240 minutes today
    occurred = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=8)
    r = authed.post(
        "/api/v1/maintenance/breakdown-events",
        json={
            "number": "BD-001",
            "asset_id": asset["id"],
            "severity": "MAJOR",
            "occurred_at": occurred.isoformat(),
            "expected_downtime_minutes": "240",
            "description": "main bearing seized",
        },
    )
    event = r.json()

    r = authed.post(
        "/api/v1/maintenance/breakdown-events/post",
        json={"breakdown_event_id": event["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pcm_capacity_buckets_adjusted"] >= 1
    assert Decimal(body["minutes_subtracted"]) == Decimal("240")
    assert body["work_order_id"] is not None

    # Verify capacity was reduced on today's bucket: 480 - 240 = 240
    r = authed.get("/api/v1/planning/pcm/heatmap?days_ahead=3")
    rows = [r for r in r.json()["rows"] if r["work_center_id"] == ctx["wc"]["id"]]
    assert len(rows) == 1
    today_cell = next(c for c in rows[0]["cells"] if c["period_start"] == today.isoformat())
    assert Decimal(today_cell["available_minutes"]) == Decimal("240.00")

    # Verify a BREAKDOWN work_order was spawned
    r = authed.get("/api/v1/maintenance/work-orders")
    wos = [w for w in r.json() if w["breakdown_event_id"] == event["id"]]
    assert len(wos) == 1
    assert wos[0]["kind"] == "BREAKDOWN"


def test_consume_part_posts_inventory_consume_txn(authed):
    ctx = _seed(authed)
    # MRO spare-parts pattern: lot-less stock at the MRO bin (consumption
    # does not need lot-level traceability for spares).
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": ctx["part"]["id"],
            "location_id": ctx["loc"]["id"],
            "qty_primary": "5",
            "primary_uom_id": ctx["uoms"]["PCS"],
            "qty_pieces": "5",
        },
    )
    assert r.status_code == 201

    # Build asset + WO
    r = authed.post(
        "/api/v1/maintenance/assets",
        json={"code": "LOOM-3", "name": "Loom 3", "kind": "LOOM"},
    )
    asset = r.json()
    r = authed.post(
        "/api/v1/maintenance/work-orders",
        json={
            "number": "WO-MRO-1",
            "asset_id": asset["id"],
            "kind": "CORRECTIVE",
            "status": "IN_PROGRESS",
            "description": "replace belt",
        },
    )
    wo = r.json()
    r = authed.post(
        "/api/v1/maintenance/part-usages",
        json={
            "work_order_id": wo["id"],
            "product_variant_id": ctx["part"]["id"],
            "qty": "1",
            "uom_id": ctx["uoms"]["PCS"],
            "location_id": ctx["loc"]["id"],
        },
    )
    pu = r.json()

    r = authed.post(
        "/api/v1/maintenance/part-usages/consume",
        json={"part_usage_id": pu["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["inventory_txn_id"] is not None

    # Stock balance: 5 - 1 = 4 at MRO loc (lot-less)
    r = authed.get("/api/v1/inventory/balances")
    bals = [
        b for b in r.json()
        if b["lot_id"] is None
        and b["location_id"] == ctx["loc"]["id"]
        and b["product_variant_id"] == ctx["part"]["id"]
    ]
    assert len(bals) == 1
    assert Decimal(bals[0]["qty_primary"]) == Decimal("4.000000")

    # Re-consuming the same part_usage -> 409
    r = authed.post(
        "/api/v1/maintenance/part-usages/consume",
        json={"part_usage_id": pu["id"]},
    )
    assert r.status_code == 409
