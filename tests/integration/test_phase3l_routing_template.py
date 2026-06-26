"""Phase 3l.1 routing template clone tests."""

from __future__ import annotations

import uuid


def _seed(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"RT-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"RT-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    # Three work-centres covering CUT / SEW / PACK.
    for fam in ("CUT", "SEW", "PACK"):
        authed.post(
            "/api/v1/base/work-centers",
            json={
                "plant_id": plant["id"],
                "code": f"WC-{fam}-{uuid.uuid4().hex[:4]}",
                "name": fam,
                "process_family": fam,
            },
        )
    g = authed.post(
        "/api/v1/master/products",
        json={"code": f"G-{uuid.uuid4().hex[:5]}", "name": "G", "type": "GARMENT", "base_uom_id": uoms["PCS"]},
    ).json()

    tpl = authed.post(
        "/api/v1/master/routing-templates",
        json={"code": f"TPL-{uuid.uuid4().hex[:5]}", "name": "Mini chain", "garment_type": "TEE"},
    ).json()
    for seq, code, fam in [(10, "CUT", "CUT"), (20, "SEW", "SEW"), (30, "PACK", "PACK")]:
        authed.post(
            "/api/v1/master/routing-template-steps",
            json={
                "routing_template_id": tpl["id"],
                "sequence": seq,
                "code": code,
                "name": code,
                "process_family": fam,
                "default_run_minutes_per_uom": "0.10",
            },
        )
    return {"tpl": tpl, "g": g}


def test_clone_routing_from_template_creates_ops_in_sequence(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/master/routings/from-template",
        json={
            "template_id": ctx["tpl"]["id"],
            "product_id": ctx["g"]["id"],
            "code": f"RT-{uuid.uuid4().hex[:5]}",
            "name": "From template",
            "is_default": True,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["operations_created"] == 3

    # Confirm ops are persisted in sequence order, joined to a real
    # work_center per process_family.
    ops = authed.get(f"/api/v1/master/routings/{body['routing_id']}/operations").json()
    assert [op["sequence"] for op in ops] == [10, 20, 30]
    assert [op["code"] for op in ops] == ["CUT", "SEW", "PACK"]
    for op in ops:
        assert op["work_center_id"] is not None


def test_clone_409s_on_unmatched_process_family(authed):
    """If the tenant has no work-centre for one of the template's
    families, the clone aborts with 409 listing the unmatched
    families. The planner creates the WC and retries."""
    ctx = _seed(authed)
    # Add a step with a family no work-centre exists for.
    authed.post(
        "/api/v1/master/routing-template-steps",
        json={
            "routing_template_id": ctx["tpl"]["id"],
            "sequence": 40,
            "code": "WASH",
            "name": "Wash",
            "process_family": "WASH",
            "default_run_minutes_per_uom": "0.05",
        },
    )
    r = authed.post(
        "/api/v1/master/routings/from-template",
        json={
            "template_id": ctx["tpl"]["id"],
            "product_id": ctx["g"]["id"],
            "code": f"RT-{uuid.uuid4().hex[:5]}",
            "name": "From template (missing WASH)",
        },
    )
    assert r.status_code == 409, r.text
    msg = r.json()["detail"]["message"] if isinstance(r.json()["detail"], dict) else r.json()["detail"]
    assert "WASH" in msg


def test_template_steps_filter_returns_in_sequence_order(authed):
    ctx = _seed(authed)
    r = authed.get(f"/api/v1/master/routing-templates/{ctx['tpl']['id']}/steps")
    assert r.status_code == 200
    rows = r.json()
    assert [s["sequence"] for s in rows] == [10, 20, 30]
