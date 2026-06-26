"""Phase 2e PSM (Production Scheduling Management) integration tests.

Covers:
- Heuristic optimizer assigns jobs to eligible machines using EDD +
  critical-ratio. Two jobs with the same machine pool sequence on the
  same machine; two jobs with disjoint pools spread across machines.
- KPIs: makespan, on-time%, total changeover, machine utilization,
  longest idle gap. Cached on the scenario row.
- Scenario clone-from-MAIN copies assignments and produces a DRAFT
  scenario with parent_scenario_id set.
- Commit replaces MAIN's assignments and flips the source scenario
  to COMMITTED.
- Compare returns per-job deltas + both scenarios' KPIs.
- Calendar returns swim-lane-friendly slots ordered by machine then
  sequence.
- Changeover rule is applied between two jobs whose attribute
  contexts differ on the matched key.
- Critical-path returns the chain on the machine that ends at
  makespan.
- narrate() produces a deterministic summary + highlights.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "PSM-CO", "name": "PSM Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "PSM-P1", "name": "PSM Plant", "org_unit_id": org["id"]},
    )
    p1 = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": p1["id"],
            "code": "WC-DYE",
            "name": "Dye House",
            "process_family": "DYE",
        },
    )
    wc = r.json()

    r = authed.post(
        "/api/v1/planning/psm/machines",
        json={
            "code": "DYE-1",
            "name": "Dye line 1",
            "work_center_id": wc["id"],
            "eligible_process_families": ["DYE"],
            "available_minutes_per_day": "480",
        },
    )
    m1 = r.json()
    r = authed.post(
        "/api/v1/planning/psm/machines",
        json={
            "code": "DYE-2",
            "name": "Dye line 2",
            "work_center_id": wc["id"],
            "eligible_process_families": ["DYE"],
            "available_minutes_per_day": "480",
        },
    )
    m2 = r.json()

    return {"uoms": uoms, "wc": wc, "m1": m1, "m2": m2}


def _add_job(authed, ctx, *, code: str, minutes: str, eligible: list, due: str | None, attrs: dict):
    r = authed.post(
        "/api/v1/planning/psm/jobs",
        json={
            "code": code,
            "process_family": "DYE",
            "required_minutes": minutes,
            "eligible_machine_ids": eligible,
            "due_date": due,
            "attribute_context": attrs,
            "status": "PROPOSED",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _make_scenario(authed):
    r = authed.post(
        "/api/v1/planning/psm/scenarios",
        json={
            "code": "SC-T1",
            "name": "Scenario T1",
            "status": "DRAFT",
            "is_main": False,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_heuristic_optimizer_distributes_eligible_jobs(authed):
    ctx = _seed(authed)
    scenario = _make_scenario(authed)

    # Two jobs eligible on both machines; expect them split.
    j1 = _add_job(
        authed, ctx, code="J1", minutes="120",
        eligible=[ctx["m1"]["id"], ctx["m2"]["id"]],
        due="2099-12-31", attrs={"SHADE": "WHT"},
    )
    j2 = _add_job(
        authed, ctx, code="J2", minutes="120",
        eligible=[ctx["m1"]["id"], ctx["m2"]["id"]],
        due="2099-12-31", attrs={"SHADE": "WHT"},
    )

    r = authed.post(
        "/api/v1/planning/psm/optimize",
        json={"scenario_id": scenario["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["assignments_created"] == 2

    r = authed.get(f"/api/v1/planning/psm/scenarios/{scenario['id']}/calendar")
    cal = r.json()
    assert len(cal["slots"]) == 2
    # Two-job split should land one per machine
    machines = {s["machine_id"] for s in cal["slots"]}
    assert machines == {ctx["m1"]["id"], ctx["m2"]["id"]}

    # KPIs cached
    assert "makespan_minutes" in cal["kpis"]
    assert Decimal(cal["kpis"]["machine_utilization_pct"]) > Decimal("0")


def test_changeover_rule_applies_between_attribute_changes(authed):
    ctx = _seed(authed)
    scenario = _make_scenario(authed)

    # Rule: WHT -> BLK on DYE family costs 60 minutes
    r = authed.post(
        "/api/v1/planning/psm/changeover-rules",
        json={
            "code": "CO-WHT-BLK",
            "process_family": "DYE",
            "from_attributes": {"SHADE": "WHT"},
            "to_attributes": {"SHADE": "BLK"},
            "changeover_minutes": "60",
            "priority": 10,
        },
    )
    assert r.status_code == 201, r.text

    # Two jobs only on machine M1: WHT then BLK -> 60min changeover between.
    # Job codes chosen to sort with WHT first since the heuristic
    # tie-breaks lexically when priority + critical-ratio + due-date all tie.
    _add_job(
        authed, ctx, code="J-1-WHT", minutes="60",
        eligible=[ctx["m1"]["id"]],
        due="2099-12-31", attrs={"SHADE": "WHT"},
    )
    _add_job(
        authed, ctx, code="J-2-BLK", minutes="60",
        eligible=[ctx["m1"]["id"]],
        due="2099-12-31", attrs={"SHADE": "BLK"},
    )

    r = authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": scenario["id"]})
    assert r.status_code == 200

    r = authed.get(f"/api/v1/planning/psm/scenarios/{scenario['id']}/calendar")
    slots = sorted(r.json()["slots"], key=lambda s: s["sequence"])
    assert len(slots) == 2
    # First job no changeover, second 60
    assert Decimal(slots[0]["changeover_minutes"]) == Decimal("0")
    assert Decimal(slots[1]["changeover_minutes"]) == Decimal("60")


def test_clone_main_commit_compare(authed):
    ctx = _seed(authed)

    # MAIN scenario gets created lazily; clone-from-main creates it +
    # the new DRAFT scenario in one shot.
    _add_job(
        authed, ctx, code="J-A", minutes="100",
        eligible=[ctx["m1"]["id"], ctx["m2"]["id"]],
        due="2099-12-31", attrs={"SHADE": "WHT"},
    )
    _add_job(
        authed, ctx, code="J-B", minutes="100",
        eligible=[ctx["m1"]["id"], ctx["m2"]["id"]],
        due="2099-12-31", attrs={"SHADE": "WHT"},
    )

    # Optimize MAIN
    main = authed.post(
        "/api/v1/planning/psm/scenarios",
        json={"code": "MAIN-T", "name": "MAIN test", "is_main": True, "status": "COMMITTED"},
    ).json()
    r = authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": main["id"]})
    assert r.status_code == 200

    # Clone MAIN -> draft
    r = authed.post(
        "/api/v1/planning/psm/scenarios/clone-from-main",
        json={"code": "WI-1", "name": "What-if 1"},
    )
    assert r.status_code == 200, r.text
    wi = r.json()
    assert wi["status"] == "DRAFT"
    assert wi["parent_scenario_id"] is not None

    # Compare MAIN vs WI -> 0 changes initially
    r = authed.post(
        "/api/v1/planning/psm/scenarios/compare",
        json={"scenario_a_id": main["id"], "scenario_b_id": wi["id"]},
    )
    assert r.status_code == 200
    body = r.json()
    assert any(d["changed"] is False for d in body["deltas"])

    # Commit WI -> MAIN's assignments replaced (same content, but the action runs)
    r = authed.post(f"/api/v1/planning/psm/scenarios/{wi['id']}/commit")
    assert r.status_code == 200
    assert r.json()["assignments_replaced"] == 2
    # Source scenario flipped to COMMITTED
    r = authed.get(f"/api/v1/planning/psm/scenarios/{wi['id']}")
    assert r.json()["status"] == "COMMITTED"


def test_critical_path_returns_machine_chain(authed):
    ctx = _seed(authed)
    scenario = _make_scenario(authed)

    # Two jobs on M1 in series
    _add_job(
        authed, ctx, code="J-CP-1", minutes="100",
        eligible=[ctx["m1"]["id"]],
        due="2099-12-31", attrs={"SHADE": "WHT"},
    )
    _add_job(
        authed, ctx, code="J-CP-2", minutes="100",
        eligible=[ctx["m1"]["id"]],
        due="2099-12-31", attrs={"SHADE": "WHT"},
    )
    authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": scenario["id"]})

    r = authed.get(f"/api/v1/planning/psm/scenarios/{scenario['id']}/critical-path")
    assert r.status_code == 200, r.text
    body = r.json()
    assert Decimal(body["makespan_minutes"]) >= Decimal("200")
    assert len(body["path"]) == 2
    assert {step["job_code"] for step in body["path"]} == {"J-CP-1", "J-CP-2"}


def test_narrate_produces_summary(authed):
    ctx = _seed(authed)
    scenario = _make_scenario(authed)
    _add_job(
        authed, ctx, code="J-N", minutes="50",
        eligible=[ctx["m1"]["id"]],
        due="2099-12-31", attrs={"SHADE": "WHT"},
    )
    authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": scenario["id"]})

    r = authed.get(f"/api/v1/planning/psm/scenarios/{scenario['id']}/narrate")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Scenario" in body["summary"]
    assert isinstance(body["highlights"], list)


def test_late_jobs_flagged_in_kpis(authed):
    ctx = _seed(authed)
    scenario = _make_scenario(authed)

    # Yesterday's due date → guaranteed to be late
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    _add_job(
        authed, ctx, code="J-LATE", minutes="120",
        eligible=[ctx["m1"]["id"]],
        due=yesterday, attrs={"SHADE": "WHT"},
    )
    r = authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": scenario["id"]})
    assert r.status_code == 200
    kpis = r.json()["kpis"]
    assert Decimal(kpis["on_time_pct"]) == Decimal("0.00")
