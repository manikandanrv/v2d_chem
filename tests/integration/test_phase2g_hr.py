"""Phase 2g HR/Time integration tests.

Covers:
- Authorization helper resolves user→employee, walks active
  qualifications, and decides per-skill or per-work_center.
- Expired qualifications don't grant authorization.
- TRAINEE level doesn't grant authorization.
- Production op completion with ``enforce_hr_auth=True`` blocks an
  unqualified operator (409) and allows a qualified one.
- Labor booking lifecycle: PROPOSED → APPROVED. Re-approving 409.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "HR-CO", "name": "HR Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "HR-P1", "name": "HR Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "WC-LOOM-HR",
            "name": "Loom HR",
            "process_family": "WEAVE",
        },
    )
    wc = r.json()
    return {"uoms": uoms, "plant": plant, "wc": wc}


def test_is_authorized_per_skill(authed):
    ctx = _seed(authed)
    # Employee bound to the authed user (the bootstrap admin)
    r = authed.post(
        "/api/v1/hr/employees",
        json={
            "code": "EMP-1",
            "user_id": authed.user_id,
            "full_name": "Test Operator",
            "plant_id": ctx["plant"]["id"],
            "status": "ACTIVE",
        },
    )
    emp = r.json()
    r = authed.post(
        "/api/v1/hr/skills",
        json={"code": "WEAVE_OP", "name": "Weave operator", "process_family": "WEAVE"},
    )
    skill = r.json()
    r = authed.post(
        "/api/v1/hr/qualifications",
        json={
            "employee_id": emp["id"],
            "skill_id": skill["id"],
            "level": "QUALIFIED",
            "valid_through": (date.today() + timedelta(days=180)).isoformat(),
        },
    )
    assert r.status_code == 201

    # Authorized for WEAVE_OP
    r = authed.post(
        "/api/v1/hr/authorize",
        json={"user_id": authed.user_id, "skill_code": "WEAVE_OP"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["is_authorized"] is True
    assert "WEAVE_OP" in body["matched_skills"]

    # Not authorized for an unrelated skill
    r = authed.post(
        "/api/v1/hr/authorize",
        json={"user_id": authed.user_id, "skill_code": "DYE_OP"},
    )
    assert r.json()["is_authorized"] is False


def test_is_authorized_per_work_center(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/hr/employees",
        json={
            "code": "EMP-WC",
            "user_id": authed.user_id,
            "full_name": "WC operator",
            "status": "ACTIVE",
        },
    )
    emp = r.json()
    r = authed.post(
        "/api/v1/hr/skills",
        json={"code": "WEAVE_OP-WC", "name": "Weave op", "process_family": "WEAVE"},
    )
    skill = r.json()
    authed.post(
        "/api/v1/hr/qualifications",
        json={
            "employee_id": emp["id"],
            "skill_id": skill["id"],
            "level": "QUALIFIED",
        },
    )

    r = authed.post(
        "/api/v1/hr/authorize",
        json={"user_id": authed.user_id, "work_center_id": ctx["wc"]["id"]},
    )
    body = r.json()
    assert body["is_authorized"] is True


def test_expired_qualification_blocks_auth(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/hr/employees",
        json={
            "code": "EMP-EXP",
            "user_id": authed.user_id,
            "full_name": "Expired emp",
            "status": "ACTIVE",
        },
    )
    emp = r.json()
    r = authed.post(
        "/api/v1/hr/skills",
        json={"code": "EXP-SKILL", "name": "expired", "process_family": "WEAVE"},
    )
    skill = r.json()
    authed.post(
        "/api/v1/hr/qualifications",
        json={
            "employee_id": emp["id"],
            "skill_id": skill["id"],
            "level": "QUALIFIED",
            "valid_through": (date.today() - timedelta(days=1)).isoformat(),
        },
    )

    r = authed.post(
        "/api/v1/hr/authorize",
        json={"user_id": authed.user_id, "skill_code": "EXP-SKILL"},
    )
    assert r.json()["is_authorized"] is False


def test_trainee_level_blocks_auth(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/hr/employees",
        json={
            "code": "EMP-TR",
            "user_id": authed.user_id,
            "full_name": "Trainee",
            "status": "ACTIVE",
        },
    )
    emp = r.json()
    r = authed.post(
        "/api/v1/hr/skills",
        json={"code": "TR-SKILL", "name": "trainee skill", "process_family": "WEAVE"},
    )
    skill = r.json()
    authed.post(
        "/api/v1/hr/qualifications",
        json={
            "employee_id": emp["id"],
            "skill_id": skill["id"],
            "level": "TRAINEE",
        },
    )
    r = authed.post(
        "/api/v1/hr/authorize",
        json={"user_id": authed.user_id, "skill_code": "TR-SKILL"},
    )
    assert r.json()["is_authorized"] is False


def test_op_complete_blocks_unqualified_operator(authed):
    """End-to-end: an op with enforce_hr_auth=True and an unqualified
    operator returns 409 from /production/operations/complete."""
    ctx = _seed(authed)

    # Build a minimal production order on the WEAVE work_center
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "F-HR", "name": "Fabric HR", "type": "FABRIC", "base_uom_id": ctx["uoms"]["M"]},
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "F-HR-V",
            "name": "F HR V",
            "base_uom_id": ctx["uoms"]["M"],
        },
    )
    var = r.json()
    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-HR",
            "name": "RT HR",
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
            "code": "WEAVE",
            "name": "Weave",
            "work_center_id": ctx["wc"]["id"],
            "process_family": "WEAVE",
            "run_minutes_per_uom": "0.1",
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-HR-1",
            "product_variant_id": var["id"],
            "qty_planned": "10",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    po = r.json()
    r = authed.post(f"/api/v1/production/orders/{po['id']}/release")
    assert r.status_code == 200
    r = authed.get(f"/api/v1/production/orders/{po['id']}/operations")
    op = r.json()[0]

    # Try to complete without HR auth -> works (default behavior)
    r = authed.post(
        "/api/v1/production/operations/complete",
        json={
            "production_operation_id": op["id"],
            "qty_good": "5",
            "operator_user_id": authed.user_id,
        },
    )
    assert r.status_code == 200

    # Now build a SECOND op via a fresh PO and try with enforce_hr_auth=True
    # against an unqualified operator
    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-HR-2",
            "product_variant_id": var["id"],
            "qty_planned": "10",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    po2 = r.json()
    authed.post(f"/api/v1/production/orders/{po2['id']}/release")
    r = authed.get(f"/api/v1/production/orders/{po2['id']}/operations")
    op2 = r.json()[0]

    r = authed.post(
        "/api/v1/production/operations/complete",
        json={
            "production_operation_id": op2["id"],
            "qty_good": "10",
            "operator_user_id": authed.user_id,
            "enforce_hr_auth": True,
        },
    )
    # No qualification yet -> 409
    assert r.status_code == 409
    assert "not authorized" in r.json()["detail"]

    # Add a WEAVE qualification, retry -> 200
    r = authed.post(
        "/api/v1/hr/employees",
        json={
            "code": "EMP-OK",
            "user_id": authed.user_id,
            "full_name": "OK operator",
            "status": "ACTIVE",
        },
    )
    emp = r.json()
    r = authed.post(
        "/api/v1/hr/skills",
        json={"code": "OK-WEAVE", "name": "OK Weave", "process_family": "WEAVE"},
    )
    skill = r.json()
    authed.post(
        "/api/v1/hr/qualifications",
        json={
            "employee_id": emp["id"],
            "skill_id": skill["id"],
            "level": "QUALIFIED",
        },
    )

    r = authed.post(
        "/api/v1/production/operations/complete",
        json={
            "production_operation_id": op2["id"],
            "qty_good": "10",
            "operator_user_id": authed.user_id,
            "enforce_hr_auth": True,
        },
    )
    assert r.status_code == 200, r.text


def test_labor_booking_approve_lifecycle(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/hr/employees",
        json={"code": "EMP-LB", "full_name": "LB", "status": "ACTIVE"},
    )
    emp = r.json()
    started = datetime.now(timezone.utc).replace(microsecond=0)
    r = authed.post(
        "/api/v1/hr/labor-bookings",
        json={
            "employee_id": emp["id"],
            "started_at": started.isoformat(),
            "ended_at": (started + timedelta(hours=8)).isoformat(),
            "minutes": "480",
            "status": "PROPOSED",
        },
    )
    booking = r.json()

    r = authed.post(
        "/api/v1/hr/labor-bookings/approve", json={"booking_id": booking["id"]}
    )
    assert r.status_code == 200
    assert r.json()["status"] == "APPROVED"

    # Re-approve -> 409
    r = authed.post(
        "/api/v1/hr/labor-bookings/approve", json={"booking_id": booking["id"]}
    )
    assert r.status_code == 409
