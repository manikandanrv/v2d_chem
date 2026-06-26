"""Phase 3l.3 — load aggregated by process_family."""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed):
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"LF-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    plant = authed.post(
        "/api/v1/base/plants",
        json={"code": f"LF-P-{uuid.uuid4().hex[:5]}", "name": "P", "org_unit_id": org["id"]},
    ).json()
    wcs = {}
    for fam in ("DYE", "SEW"):
        wcs[fam] = authed.post(
            "/api/v1/base/work-centers",
            json={
                "plant_id": plant["id"],
                "code": f"WC-{fam}-{uuid.uuid4().hex[:4]}",
                "name": fam,
                "process_family": fam,
            },
        ).json()
    machines = {}
    for fam in ("DYE", "SEW"):
        machines[fam] = authed.post(
            "/api/v1/planning/psm/machines",
            json={
                "code": f"M-{fam}-{uuid.uuid4().hex[:4]}",
                "name": fam,
                "work_center_id": wcs[fam]["id"],
                "eligible_process_families": [fam],
            },
        ).json()
    sc = authed.post(
        "/api/v1/planning/psm/scenarios",
        json={"code": f"SC-{uuid.uuid4().hex[:5]}", "name": "LF", "status": "DRAFT"},
    ).json()
    # 2 DYE jobs (60+90 = 150 min) and 1 SEW job (45 min)
    for code, fam, mins in [
        ("J-DYE-A", "DYE", "60"),
        ("J-DYE-B", "DYE", "90"),
        ("J-SEW-A", "SEW", "45"),
    ]:
        authed.post(
            "/api/v1/planning/psm/jobs",
            json={
                "code": f"{code}-{uuid.uuid4().hex[:4]}",
                "process_family": fam,
                "required_minutes": mins,
                "eligible_machine_ids": [machines[fam]["id"]],
            },
        )
    authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": sc["id"]})
    return {"sc": sc}


def test_load_by_family_sums_minutes_per_family(authed):
    ctx = _seed(authed)
    r = authed.get(
        f"/api/v1/planning/psm/scenarios/{ctx['sc']['id']}/load-by-family?bucket_minutes=60"
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert sorted(body["families"]) == ["DYE", "SEW"]
    by_family: dict[str, Decimal] = {}
    for b in body["buckets"]:
        by_family[b["process_family"]] = by_family.get(b["process_family"], Decimal("0")) + Decimal(b["minutes"])
    assert by_family["DYE"] == Decimal("150")
    assert by_family["SEW"] == Decimal("45")


def test_load_by_family_rejects_bad_bucket_size(authed):
    ctx = _seed(authed)
    r = authed.get(
        f"/api/v1/planning/psm/scenarios/{ctx['sc']['id']}/load-by-family?bucket_minutes=2"
    )
    assert r.status_code == 400
