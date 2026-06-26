"""Phase 3h: compare DTO machine codes + Gemini narrative.

Covers:
- /planning/psm/scenarios/compare returns ``a_machine_code`` and
  ``b_machine_code`` per delta (so the front-end can render
  "moved from M1 → M2" without N+1ing through /psm/machines).
- /planning/psm/scenarios/compare-narrate returns a Gemini-flavored
  summary when a FakeGenaiClient is injected.
- /compare-narrate falls back to the deterministic template when no
  client is configured.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.genai import client as genai_client


@pytest.fixture(autouse=True)
def _reset_genai_override():
    yield
    genai_client.set_client_override(None)


def _seed(authed):
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"CMP-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"CMP-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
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

    # Two scenarios: A and B. Same job, different machine pinning.
    sa = authed.post(
        "/api/v1/planning/psm/scenarios",
        json={"code": f"SA-{uuid.uuid4().hex[:5]}", "name": "A", "status": "DRAFT"},
    ).json()
    sb = authed.post(
        "/api/v1/planning/psm/scenarios",
        json={"code": f"SB-{uuid.uuid4().hex[:5]}", "name": "B", "status": "DRAFT"},
    ).json()
    job = authed.post(
        "/api/v1/planning/psm/jobs",
        json={
            "code": f"J-{uuid.uuid4().hex[:5]}",
            "process_family": "DYE",
            "required_minutes": "60",
            "eligible_machine_ids": [m1["id"], m2["id"]],
        },
    ).json()

    # Optimize A → bar lands somewhere; lock onto m1 explicitly via PATCH.
    authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": sa["id"]})
    a_assignments = authed.get(
        f"/api/v1/planning/psm/scenarios/{sa['id']}/assignments"
    ).json()
    target = a_assignments[0]
    pinned = (datetime.now(timezone.utc) + timedelta(days=1)).replace(microsecond=0)
    authed.client.patch(
        f"/api/v1/planning/psm/assignments/{target['id']}",
        headers=authed.headers(),
        json={"planned_start": pinned.isoformat(), "psm_machine_id": m1["id"]},
    )

    # Optimize B → run heuristic + then pin onto m2.
    authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": sb["id"]})
    b_assignments = authed.get(
        f"/api/v1/planning/psm/scenarios/{sb['id']}/assignments"
    ).json()
    b_target = b_assignments[0]
    b_pinned = (datetime.now(timezone.utc) + timedelta(days=2)).replace(microsecond=0)
    authed.client.patch(
        f"/api/v1/planning/psm/assignments/{b_target['id']}",
        headers=authed.headers(),
        json={"planned_start": b_pinned.isoformat(), "psm_machine_id": m2["id"]},
    )
    return {"sa": sa, "sb": sb, "m1": m1, "m2": m2, "job": job}


def test_compare_includes_machine_codes(authed):
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/planning/psm/scenarios/compare",
        json={"scenario_a_id": ctx["sa"]["id"], "scenario_b_id": ctx["sb"]["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["a_code"] == ctx["sa"]["code"]
    assert body["b_code"] == ctx["sb"]["code"]
    delta = body["deltas"][0]
    assert delta["a_machine_code"] == ctx["m1"]["code"]
    assert delta["b_machine_code"] == ctx["m2"]["code"]
    assert delta["changed"] is True


def test_compare_narrate_uses_gemini_when_available(authed):
    fake = genai_client.FakeGenaiClient(
        json_responses=[{"summary": "[GEMINI] B trades latency for utilization.", "highlights": ["1 reassignment"]}]
    )
    genai_client.set_client_override(fake)
    ctx = _seed(authed)

    r = authed.post(
        "/api/v1/planning/psm/scenarios/compare-narrate",
        json={"scenario_a_id": ctx["sa"]["id"], "scenario_b_id": ctx["sb"]["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"].startswith("[GEMINI]")
    call = next(c for c in fake.calls if c["kind"] == "json")
    assert call["model"] == "gemini-2.5-flash"
    # The prompt should mention both scenario codes so the fake's
    # call.shape is verifiable on integration.
    assert ctx["sa"]["code"] in call["prompt"]
    assert ctx["sb"]["code"] in call["prompt"]


def test_compare_narrate_falls_back_without_gemini(authed):
    genai_client.set_client_override(None)
    ctx = _seed(authed)
    r = authed.post(
        "/api/v1/planning/psm/scenarios/compare-narrate",
        json={"scenario_a_id": ctx["sa"]["id"], "scenario_b_id": ctx["sb"]["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # Deterministic template starts with "Comparing <A code> vs <B code>:".
    assert body["summary"].startswith(f"Comparing {ctx['sa']['code']} vs {ctx['sb']['code']}:")
