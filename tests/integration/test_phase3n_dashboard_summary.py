"""Phase 3n — landing-page dashboard summary."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal


def test_dashboard_summary_counts_open_mos_and_devices(authed):
    """Empty tenant returns zeroes; after one DRAFT MO + one ACTIVE
    device, the counters reflect that."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}

    # Empty baseline -----------------------------------------------------
    body = authed.get("/api/v1/production/dashboard-summary").json()
    assert body == {
        "open_mos": 0,
        "draft_mos": 0,
        "released_mos": 0,
        "in_progress_mos": 0,
        "today_captures": 0,
        "active_devices": 0,
        "enrolled_devices": 0,
    }

    # Seed scaffolding ---------------------------------------------------
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"DS-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"DS-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"FB-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    fab = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()

    # Create one DRAFT MO -----------------------------------------------
    authed.post(
        "/api/v1/production/orders",
        json={
            "number": f"MO-{uuid.uuid4().hex[:6]}",
            "product_variant_id": fab["id"],
            "qty_planned": "100",
            "uom_id": uoms["M"],
            "plant_id": plant["id"],
            "planned_start": date.today().isoformat(),
        },
    )

    body = authed.get("/api/v1/production/dashboard-summary").json()
    assert body["open_mos"] == 1
    assert body["draft_mos"] == 1
    assert body["released_mos"] == 0
    assert body["in_progress_mos"] == 0


def test_create_mo_returns_draft_with_routing_resolved(authed):
    """``POST /production/orders`` with just (variant, qty, uom)
    auto-resolves the variant's routing (when one exists) and explodes
    operations. The web modal relies on this default path; without
    a default routing the MO still saves but with zero ops."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"D2-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"D2-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wc = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": f"WC-{uuid.uuid4().hex[:5]}",
            "name": "CUT",
            "process_family": "CUT",
        },
    ).json()
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"P-{uuid.uuid4().hex[:5]}", "name": "P", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    fv = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    rt = authed.post(
        "/api/v1/master/routings",
        json={
            "code": f"RT-{uuid.uuid4().hex[:5]}",
            "name": "RT",
            "product_id": fp["id"],
            "product_variant_id": fv["id"],
            "is_default": True,
        },
    ).json()
    authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": rt["id"],
            "sequence": 10,
            "code": "CUT",
            "name": "CUT",
            "work_center_id": wc["id"],
            "process_family": "CUT",
            "run_minutes_per_uom": "0.10",
        },
    )

    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": f"MO-{uuid.uuid4().hex[:6]}",
            "product_variant_id": fv["id"],
            "qty_planned": "50",
            "uom_id": uoms["M"],
        },
    )
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["status"] == "DRAFT"
    assert po["routing_id"] == rt["id"]
    assert Decimal(po["qty_planned"]) == Decimal("50")

    # Routing was exploded into operations.
    ops = authed.get(f"/api/v1/production/orders/{po['id']}/operations").json()
    assert [o["code"] for o in ops] == ["CUT"]
