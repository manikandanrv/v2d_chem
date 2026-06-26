"""Phase 3l.2 — critical path overlays.

Two surfaces:

1. ``GET /production/orders/{id}/route-critical-path`` — walks the
   MO's operations in sequence and reports per-step duration +
   cumulative slack against the MO's planned_end window.
2. The existing ``GET /planning/psm/scenarios/{id}/critical-path``
   now also stamps ``assignment_id`` on each step so the web
   timeline overlay can highlight bars without an extra round-trip.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal


def _seed(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"CP-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"CP-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wcs = {}
    for fam in ("CUT", "SEW", "PACK"):
        wc = authed.post(
            "/api/v1/base/work-centers",
            json={
                "plant_id": plant["id"],
                "code": f"WC-{fam}-{uuid.uuid4().hex[:4]}",
                "name": fam,
                "process_family": fam,
            },
        ).json()
        wcs[fam] = wc

    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"FB-{uuid.uuid4().hex[:5]}", "name": "Fabric", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    fv = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "Fabric", "base_uom_id": uoms["M"]},
    ).json()
    gp = authed.post(
        "/api/v1/master/products",
        json={"code": f"GR-{uuid.uuid4().hex[:5]}", "name": "Garment", "type": "GARMENT", "base_uom_id": uoms["PCS"]},
    ).json()
    gv = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": gp["id"], "code": gp["code"], "name": "Garment", "base_uom_id": uoms["PCS"]},
    ).json()

    rt = authed.post(
        "/api/v1/master/routings",
        json={
            "code": f"RT-{uuid.uuid4().hex[:5]}",
            "name": "RT",
            "product_id": gp["id"],
            "product_variant_id": gv["id"],
            "is_default": True,
        },
    ).json()
    for seq, fam, run in [(10, "CUT", "0.10"), (20, "SEW", "0.30"), (30, "PACK", "0.05")]:
        authed.post(
            "/api/v1/master/routing-operations",
            json={
                "routing_id": rt["id"],
                "sequence": seq,
                "code": fam,
                "name": fam,
                "work_center_id": wcs[fam]["id"],
                "process_family": fam,
                "run_minutes_per_uom": run,
            },
        )

    bom = authed.post(
        "/api/v1/master/boms",
        json={
            "code": f"BOM-{uuid.uuid4().hex[:5]}",
            "name": "BOM",
            "product_id": gp["id"],
            "product_variant_id": gv["id"],
            "output_qty": "1",
            "is_default": True,
        },
    ).json()
    authed.post(
        "/api/v1/master/bom-lines",
        json={
            "bom_id": bom["id"],
            "sequence": 10,
            "component_variant_id": fv["id"],
            "qty": "1.4",
            "uom_id": uoms["M"],
        },
    )

    po = authed.post(
        "/api/v1/production/orders",
        json={
            "number": f"MO-CP-{uuid.uuid4().hex[:5]}",
            "product_variant_id": gv["id"],
            "qty_planned": "100",
            "uom_id": uoms["PCS"],
            "planned_start": date.today().isoformat(),
            "planned_end": (date.today() + timedelta(days=2)).isoformat(),
        },
    ).json()
    authed.post(f"/api/v1/production/orders/{po['id']}/release")
    return {"po": po}


def test_route_critical_path_returns_steps_in_sequence(authed):
    ctx = _seed(authed)
    r = authed.get(f"/api/v1/production/orders/{ctx['po']['id']}/route-critical-path")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["number"] == ctx["po"]["number"]
    assert [s["code"] for s in body["steps"]] == ["CUT", "SEW", "PACK"]
    # 100 PCS × (0.10 CUT + 0.30 SEW + 0.05 PACK) = 45 minutes total
    assert Decimal(body["total_minutes"]) == Decimal("45.00")
    durations = [Decimal(s["duration_minutes"]) for s in body["steps"]]
    assert durations == [Decimal("10.00"), Decimal("30.00"), Decimal("5.00")]
    # Slack non-negative; CUT has the most slack, PACK the least
    slacks = [Decimal(s["slack_minutes"]) for s in body["steps"]]
    assert slacks[0] >= slacks[1] >= slacks[2] >= 0


def test_psm_critical_path_includes_assignment_ids(authed):
    """The Phase 3l.2 overlay needs assignment_id on each CP step
    so the timeline can highlight bars without N+1ing through
    /psm/jobs."""
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"CP2-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"CP2-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wc = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": f"WC-{uuid.uuid4().hex[:5]}",
            "name": "WC",
            "process_family": "DYE",
        },
    ).json()
    m = authed.post(
        "/api/v1/planning/psm/machines",
        json={
            "code": f"M-{uuid.uuid4().hex[:5]}",
            "name": "M",
            "work_center_id": wc["id"],
            "eligible_process_families": ["DYE"],
        },
    ).json()
    sc = authed.post(
        "/api/v1/planning/psm/scenarios",
        json={"code": f"SC-{uuid.uuid4().hex[:5]}", "name": "CP", "status": "DRAFT"},
    ).json()
    for i in range(2):
        authed.post(
            "/api/v1/planning/psm/jobs",
            json={
                "code": f"J-{i}-{uuid.uuid4().hex[:4]}",
                "process_family": "DYE",
                "required_minutes": "60",
                "eligible_machine_ids": [m["id"]],
            },
        )
    authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": sc["id"]})

    r = authed.get(f"/api/v1/planning/psm/scenarios/{sc['id']}/critical-path")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["path"], "expected at least one CP step"
    for step in body["path"]:
        assert step["assignment_id"], "Phase 3l.2 must stamp assignment_id"
