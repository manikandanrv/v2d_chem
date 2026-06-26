"""Phase 3g: bulk patch + heatmap contributors.

Covers:
- PATCH /planning/psm/assignments-bulk applies a uniform delta
  across multiple selected rows in one transaction.
- A single ineligible-machine target aborts the whole batch
  (atomicity invariant — the planner's drag selection survives
  intact when one bar is rejected).
- GET /planning/psm/scenarios/{id}/heatmap-contributors returns
  the assignment ids contributing to a (work_center, day) cell.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone


def _seed(authed):
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"BPSM-{uuid.uuid4().hex[:5]}", "name": "BPSM", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"BPSM-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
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
    m1 = authed.post(
        "/api/v1/planning/psm/machines",
        json={
            "code": f"M1-{uuid.uuid4().hex[:5]}",
            "name": "M1",
            "work_center_id": wc["id"],
            "eligible_process_families": ["DYE"],
        },
    ).json()
    m2 = authed.post(
        "/api/v1/planning/psm/machines",
        json={
            "code": f"M2-{uuid.uuid4().hex[:5]}",
            "name": "M2",
            "work_center_id": wc["id"],
            "eligible_process_families": ["DYE"],
        },
    ).json()
    sc = authed.post(
        "/api/v1/planning/psm/scenarios",
        json={"code": f"SC-{uuid.uuid4().hex[:5]}", "name": "Bulk", "status": "DRAFT"},
    ).json()
    jobs = []
    for i in range(3):
        j = authed.post(
            "/api/v1/planning/psm/jobs",
            json={
                "code": f"J-{i}-{uuid.uuid4().hex[:4]}",
                "process_family": "DYE",
                "required_minutes": "60",
                "eligible_machine_ids": [m1["id"], m2["id"]],
            },
        ).json()
        jobs.append(j)

    authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": sc["id"]})
    return {"scenario": sc, "machines": [m1, m2], "wc": wc, "jobs": jobs}


def _list_assignments(authed, sid):
    return authed.get(f"/api/v1/planning/psm/scenarios/{sid}/assignments").json()


def test_bulk_patch_applies_uniform_delta(authed):
    ctx = _seed(authed)
    sid = ctx["scenario"]["id"]
    rows = _list_assignments(authed, sid)
    assert len(rows) == 3

    new_start = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0)
    payload = {
        "items": [
            {"id": rows[0]["id"], "planned_start": new_start.isoformat()},
            {"id": rows[1]["id"], "planned_start": (new_start + timedelta(hours=2)).isoformat()},
        ]
    }
    r = authed.client.patch(
        "/api/v1/planning/psm/assignments-bulk",
        headers=authed.headers(),
        json=payload,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["updated"]) == 2
    for u in body["updated"]:
        assert u["is_locked"] is True


def test_bulk_patch_atomic_on_ineligible_target(authed):
    """One bar dropped on a machine the job isn't eligible for must
    fail the whole batch — no row in the selection should mutate."""
    ctx = _seed(authed)
    sid = ctx["scenario"]["id"]
    rows = _list_assignments(authed, sid)
    assert len(rows) == 3

    plant = authed.get("/api/v1/base/plants").json()[0]
    wc = authed.get("/api/v1/base/work-centers").json()[0]
    m_other = authed.post(
        "/api/v1/planning/psm/machines",
        json={
            "code": f"MX-{uuid.uuid4().hex[:5]}",
            "name": "MX",
            "work_center_id": wc["id"],
            "eligible_process_families": ["WEAVE"],
        },
    ).json()

    new_start = (datetime.now(timezone.utc) + timedelta(days=4)).replace(microsecond=0)
    payload = {
        "items": [
            {"id": rows[0]["id"], "planned_start": new_start.isoformat()},
            {"id": rows[1]["id"], "psm_machine_id": m_other["id"]},  # ineligible
        ]
    }
    r = authed.client.patch(
        "/api/v1/planning/psm/assignments-bulk",
        headers=authed.headers(),
        json=payload,
    )
    assert r.status_code == 409, r.text

    # Neither row mutated.
    after = {a["id"]: a for a in _list_assignments(authed, sid)}
    assert after[rows[0]["id"]]["planned_start"] == rows[0]["planned_start"]
    assert after[rows[0]["id"]]["is_locked"] is False
    assert after[rows[1]["id"]]["psm_machine_id"] == rows[1]["psm_machine_id"]


def test_heatmap_contributors_returns_overlapping_assignments(authed):
    ctx = _seed(authed)
    sid = ctx["scenario"]["id"]
    rows = _list_assignments(authed, sid)
    target = rows[0]
    # Use the date the bar starts on as the cell day.
    day = target["planned_start"][:10]
    r = authed.get(
        f"/api/v1/planning/psm/scenarios/{sid}/heatmap-contributors"
        f"?work_center_id={ctx['wc']['id']}&period_start={day}"
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert target["id"] in body["assignment_ids"]
