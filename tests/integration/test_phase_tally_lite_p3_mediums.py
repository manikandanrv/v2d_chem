"""Phase Tally-lite P3 (mediums) — four medium gap fixes.

Covers:
- M1: qc_parameter.severity enum (CRITICAL/MAJOR/MINOR) replaces
  is_critical boolean. Round-trip + invalid value rejected.
- M2: qc_parameter.grade_table JSON; resolve_grade_value returns
  size-specific values when bound to a style_sku axis.
- M4: qc_checkpoint_chain + qc_checkpoint_chain_step CRUD.
"""

from __future__ import annotations

from decimal import Decimal

from app.modules.quality.service import resolve_grade_value


# ---------------------------------------------------------------------------
# M1 — severity tri-state
# ---------------------------------------------------------------------------


def _new_plan(authed) -> dict:
    r = authed.post("/api/v1/quality/qc-plans", json={
        "code": "PLAN-SEV",
        "name": "Severity test plan",
        "inspection_kind": "FINAL",
    })
    assert r.status_code == 201, r.text
    return r.json()


def test_qc_parameter_severity_round_trip(authed):
    plan = _new_plan(authed)
    r = authed.post("/api/v1/quality/qc-parameters", json={
        "qc_plan_id": plan["id"],
        "sequence": 1,
        "code": "TEST",
        "name": "Severity test",
        "data_type": "NUMBER",
        "severity": "CRITICAL",
    })
    assert r.status_code == 201, r.text
    assert r.json()["severity"] == "CRITICAL"


def test_qc_parameter_severity_invalid_rejected(authed):
    plan = _new_plan(authed)
    r = authed.post("/api/v1/quality/qc-parameters", json={
        "qc_plan_id": plan["id"],
        "sequence": 1,
        "code": "BAD",
        "name": "Bad severity",
        "data_type": "NUMBER",
        "severity": "BLOCKING",
    })
    assert r.status_code == 422, r.text


def test_fabric_defect_catalog_severity_enum(authed):
    """Bootstrap seeds the 4-Point catalog with proper tri-state
    severities — HOLE is CRITICAL, BROKEN_END is MAJOR, KNOT is MINOR."""
    r = authed.get("/api/v1/quality/defect-catalog")
    catalog = {row["code"]: row for row in r.json()}
    assert catalog["HOLE"]["default_severity"] == "CRITICAL"
    assert catalog["BROKEN_END"]["default_severity"] == "MAJOR"
    assert catalog["KNOT"]["default_severity"] == "MINOR"

    # Patching to an invalid value is rejected.
    r = authed.patch(
        f"/api/v1/quality/defect-catalog/{catalog['HOLE']['id']}",
        json={"default_severity": "INVALID"},
    )
    assert r.status_code == 422, r.text


# ---------------------------------------------------------------------------
# M2 — size-graded POM tolerance
# ---------------------------------------------------------------------------


class _ParameterStub:
    """Stub mirroring QcParameter shape for the pure resolver test."""

    def __init__(self, *, target_value, lower_limit, upper_limit, grade_table):
        self.target_value = target_value
        self.lower_limit = lower_limit
        self.upper_limit = upper_limit
        self.grade_table = grade_table


def test_resolve_grade_value_picks_size_specific():
    """When grade_table holds size-specific values, the resolver returns
    them in preference to the flat fields."""
    param = _ParameterStub(
        target_value="71.0",
        lower_limit=Decimal("70.0"),
        upper_limit=Decimal("72.0"),
        grade_table={
            "SIZE": {
                "S": {"target": "69.0", "lower": "68.0", "upper": "70.0"},
                "M": {"target": "71.0", "lower": "70.0", "upper": "72.0"},
                "L": {"target": "73.0", "lower": "72.0", "upper": "74.0"},
            }
        },
    )
    # S lookup hits the grade_table.
    res = resolve_grade_value(param, axis_values={"SIZE": "S"})
    assert res["target"] == "69.0"
    assert res["lower"] == "68.0"
    assert res["source"].startswith("grade_table[SIZE][S]")

    # A size not in the table falls back to flat.
    res = resolve_grade_value(param, axis_values={"SIZE": "XL"})
    assert res["source"] == "flat"
    assert res["target"] == "71.0"

    # No axis_values → flat.
    res = resolve_grade_value(param)
    assert res["source"] == "flat"


def test_grade_table_persists_on_qc_parameter(authed):
    plan = _new_plan(authed)
    grade_table = {
        "SIZE": {
            "S": {"target": "69.0", "lower": "68.0", "upper": "70.0"},
            "M": {"target": "71.0", "lower": "70.0", "upper": "72.0"},
        }
    }
    r = authed.post("/api/v1/quality/qc-parameters", json={
        "qc_plan_id": plan["id"],
        "sequence": 1,
        "code": "POM-01",
        "name": "Body length",
        "data_type": "NUMBER",
        "target_value": "71.0",
        "lower_limit": "70.0",
        "upper_limit": "72.0",
        "grade_table": grade_table,
        "severity": "MAJOR",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["grade_table"] == grade_table


# ---------------------------------------------------------------------------
# M4 — QC checkpoint chain
# ---------------------------------------------------------------------------


def test_qc_checkpoint_chain_crud(authed):
    r = authed.post("/api/v1/quality/qc-checkpoint-chains", json={
        "code": "CHAIN-DEMO",
        "name": "Demo chain",
        "notes": "Tenant-wide default",
    })
    assert r.status_code == 201, r.text
    chain = r.json()
    assert chain["is_active"] is True

    # Two QC plans to chain.
    p1 = authed.post("/api/v1/quality/qc-plans", json={
        "code": "CP1", "name": "Gate 1", "inspection_kind": "INCOMING",
    }).json()
    p2 = authed.post("/api/v1/quality/qc-plans", json={
        "code": "CP2", "name": "Gate 2", "inspection_kind": "FINAL",
    }).json()

    for seq, plan_id, name in [(10, p1["id"], "Gate 1"), (20, p2["id"], "Gate 2")]:
        r = authed.post("/api/v1/quality/qc-checkpoint-chain-steps", json={
            "chain_id": chain["id"], "sequence": seq,
            "qc_plan_id": plan_id, "name": name, "is_gating": True,
        })
        assert r.status_code == 201, r.text

    r = authed.get("/api/v1/quality/qc-checkpoint-chain-steps")
    steps = [s for s in r.json() if s["chain_id"] == chain["id"]]
    assert len(steps) == 2
    seqs = sorted(s["sequence"] for s in steps)
    assert seqs == [10, 20]
