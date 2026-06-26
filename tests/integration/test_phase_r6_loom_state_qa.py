"""R6 / V2D-AID — loom-state QA integration tests.

LS1: 4-point penalty rule + catalog override.
LS2: per-roll grading on InspectionLot.
LS3: /quality/loom-state/* HTTP surface.
"""

from __future__ import annotations

from decimal import Decimal


def _bootstrap(authed):
    """Seed minimal master + a fabric lot for the inspection target."""
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post("/api/v1/master/products", json={
        "code": "FAB-LS", "name": "LS test fabric",
        "type": "FABRIC", "base_uom_id": uoms["M"],
    })
    product = r.json()
    r = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": "FAB-LS-V1",
        "name": "LS test fabric V1",
        "base_uom_id": uoms["M"], "length_uom_id": uoms["M"],
    })
    variant = r.json()
    r = authed.post("/api/v1/inventory/lots", json={
        "code": "LS-LOT-1", "product_variant_id": variant["id"],
    })
    lot = r.json()
    return {"uoms": uoms, "variant": variant, "lot": lot}


def _start_inspection(authed, ctx, *, length_m="60", width_cm="152.4", roll="R-1"):
    r = authed.post("/api/v1/quality/loom-state/start", json={
        "lot_id": ctx["lot"]["id"],
        "roll_number": roll,
        "length_m": length_m,
        "width_cm": width_cm,
        "product_variant_id": ctx["variant"]["id"],
    })
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# LS1 — pure 4-point rule
# ---------------------------------------------------------------------------


def test_compute_defect_points_rule():
    from app.modules.quality.service import compute_defect_points
    cases = [
        # (length_in, is_hole, expected_points)
        (Decimal("0.5"), False, 1),
        (Decimal("3"),   False, 1),
        (Decimal("3.1"), False, 2),
        (Decimal("6"),   False, 2),
        (Decimal("6.5"), False, 3),
        (Decimal("9"),   False, 3),
        (Decimal("9.1"), False, 4),
        (Decimal("100"), False, 4),
        (Decimal("0.5"), True,  4),  # hole always 4
        (None,           True,  4),  # hole with no length still 4
        (None,           False, 4),  # missing length conservative cap
    ]
    for length_in, is_hole, expected in cases:
        got = compute_defect_points(length_in, is_hole)
        assert got == expected, f"{length_in!r}/{is_hole} -> {got}, expected {expected}"


# ---------------------------------------------------------------------------
# LS3 — end-to-end via HTTP
# ---------------------------------------------------------------------------


def test_grade_a_clean_roll(authed):
    """A 60yd × 60in (= 100 sq.yd) roll with 5 small defects (5 pts) →
    5 / 100 = 5 pts/100 sq.yd → grade A."""
    ctx = _bootstrap(authed)
    insp = _start_inspection(authed, ctx)

    r = authed.post(
        f"/api/v1/quality/loom-state/{insp['inspection_lot_id']}/defects",
        json={"defects": [
            {"defect_type": "SLUB", "length_in": "0.5"},
            {"defect_type": "SLUB", "length_in": "1"},
            {"defect_type": "KNOT", "length_in": "0.3"},
            {"defect_type": "OIL_STAIN", "length_in": "2"},
            {"defect_type": "BIRDSEYE", "length_in": "1.5"},
        ]},
    )
    assert r.status_code == 201, r.text
    assert all(d["points"] == 1 for d in r.json())

    r = authed.post(f"/api/v1/quality/loom-state/{insp['inspection_lot_id']}/finalize")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_points"] == 5
    # 60m × 152.4cm × 0.011960 ≈ 109.36 sq.yd; 5 × 100 / 109.36 ≈ 4.57 pts/100sqyd → A
    assert body["final_grade"] == "A"
    assert body["status"] == "PASSED"

    # Lot should now carry a loom_state_grade attribute
    r = authed.get("/api/v1/inventory/lots")
    lot_row = next(l for l in r.json() if l["id"] == ctx["lot"]["id"])
    assert lot_row["attributes"].get("loom_state_grade") == "A"


def test_grade_reject_too_many_holes(authed):
    """Same 100-sq.yd roll, but stuffed with 20 holes (4 pts each = 80 pts)
    → 80 pts/100 sq.yd → REJECT."""
    ctx = _bootstrap(authed)
    insp = _start_inspection(authed, ctx)

    r = authed.post(
        f"/api/v1/quality/loom-state/{insp['inspection_lot_id']}/defects",
        json={"defects": [{"defect_type": "HOLE", "is_hole": True} for _ in range(20)]},
    )
    assert r.status_code == 201, r.text
    assert all(d["points"] == 4 for d in r.json())

    r = authed.post(f"/api/v1/quality/loom-state/{insp['inspection_lot_id']}/finalize")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_points"] == 80
    assert body["final_grade"] == "REJECT"
    assert body["status"] == "FAILED"


def test_catalog_points_override_wins(authed):
    """If the catalog has points_override=2 for OIL_STAIN_T, a 12in oil
    stain (which would normally be 4 pts) should score 2 pts instead.
    Uses a test-only code so the bootstrap-seeded OIL_STAIN row stays
    untouched."""
    ctx = _bootstrap(authed)
    r = authed.post("/api/v1/quality/defect-catalog", json={
        "code": "OIL_STAIN_T",
        "name": "Oil stain (override)",
        "default_severity": "MAJOR",
        "points_override": 2,
        "is_active": True,
    })
    assert r.status_code == 201, r.text

    insp = _start_inspection(authed, ctx)
    r = authed.post(
        f"/api/v1/quality/loom-state/{insp['inspection_lot_id']}/defects",
        json={"defects": [{"defect_type": "OIL_STAIN_T", "length_in": "12"}]},
    )
    assert r.status_code == 201, r.text
    assert r.json()[0]["points"] == 2  # overridden, not 4


def test_finalize_requires_dimensions(authed):
    """A loom-state inspection started without length/width can't be graded."""
    ctx = _bootstrap(authed)
    # Start with required fields, then null them via raw service call.
    insp = _start_inspection(authed, ctx)

    # Forcibly clear dims via SQL (simulates a corrupt seed)
    from sqlalchemy import text
    from app.config import get_settings
    from sqlalchemy import create_engine
    eng = create_engine(get_settings().database_url_test, future=True)
    with eng.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": authed.tenant_id},
        )
        conn.execute(
            text(
                "UPDATE quality.inspection_lot "
                "SET length_m = NULL WHERE id = :iid"
            ),
            {"iid": insp["inspection_lot_id"]},
        )

    r = authed.post(f"/api/v1/quality/loom-state/{insp['inspection_lot_id']}/finalize")
    assert r.status_code == 409
    assert "length_m" in r.json()["detail"]


def test_list_filter_by_grade(authed):
    """LIST endpoint filters loom-state inspections by grade."""
    ctx = _bootstrap(authed)
    # Insp #1 → grade A
    insp_a = _start_inspection(authed, ctx, roll="R-A")
    authed.post(f"/api/v1/quality/loom-state/{insp_a['inspection_lot_id']}/defects",
                json={"defects": [{"defect_type": "SLUB", "length_in": "1"}]})
    authed.post(f"/api/v1/quality/loom-state/{insp_a['inspection_lot_id']}/finalize")

    # Insp #2 → grade REJECT
    insp_r = _start_inspection(authed, ctx, roll="R-R")
    authed.post(f"/api/v1/quality/loom-state/{insp_r['inspection_lot_id']}/defects",
                json={"defects": [{"defect_type": "HOLE", "is_hole": True} for _ in range(25)]})
    authed.post(f"/api/v1/quality/loom-state/{insp_r['inspection_lot_id']}/finalize")

    r = authed.get("/api/v1/quality/loom-state?grade=A")
    assert r.status_code == 200
    rolls = {row["roll_number"] for row in r.json()}
    assert "R-A" in rolls and "R-R" not in rolls

    r = authed.get("/api/v1/quality/loom-state?grade=REJECT")
    assert r.status_code == 200
    rolls = {row["roll_number"] for row in r.json()}
    assert "R-R" in rolls and "R-A" not in rolls
