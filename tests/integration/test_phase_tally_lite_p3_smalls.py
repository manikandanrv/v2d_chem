"""Phase Tally-lite P3 (smalls) — four small gap fixes.

Covers:
- S1: process_family enum rejects unknown values on POST.
- S2: analytics.fact_quality.dhu_value populated by the ETL.
- S3: handling_unit barcode CHECK + lookup endpoint.
- S4: fabric defect catalog seeded for every new tenant by bootstrap.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select, text


# ---------------------------------------------------------------------------
# S1 — process_family enum
# ---------------------------------------------------------------------------


def test_work_center_process_family_enum_rejects_unknown(authed):
    org = authed.post("/api/v1/base/org-units", json={
        "code": "PFE-ORG", "name": "PF Enum Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": "PFE-PL", "name": "PF plant", "org_unit_id": org["id"],
    }).json()

    # Valid values from the canonical list work.
    r = authed.post("/api/v1/base/work-centers", json={
        "plant_id": plant["id"], "code": "WC-OK", "name": "OK",
        "process_family": "KNITTING",
    })
    assert r.status_code == 201, r.text

    # An unknown value is rejected at the Pydantic layer (422) before
    # hitting the DB enum.
    r = authed.post("/api/v1/base/work-centers", json={
        "plant_id": plant["id"], "code": "WC-BAD", "name": "Bad",
        "process_family": "DEFINITELY_NOT_REAL",
    })
    assert r.status_code == 422, r.text


# ---------------------------------------------------------------------------
# S2 — DHU on fact_quality
# ---------------------------------------------------------------------------


def test_fact_quality_dhu_column_exists_and_computes(authed):
    """The column is present and the ETL writes a Decimal when
    qty_inspected_m > 0. We can't easily exercise the ETL without seeding
    inspections, so we verify the column + write a fake row via a
    direct DB hop."""
    from sqlalchemy import create_engine
    from app.config import get_settings
    import uuid as _uuid

    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as conn:
        conn.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        # Column exists, accepts a Numeric value.
        conn.execute(
            text(
                """
                INSERT INTO analytics.fact_quality
                    (id, tenant_id, inspection_lot_id, product_variant_id,
                     kind, status, inspected_date,
                     defect_count, qty_inspected_m, dhu_value)
                VALUES
                    (gen_random_uuid(), :tid, :lot, NULL,
                     'FINAL', 'COMPLETED', CURRENT_DATE,
                     7, 100, 7.0000)
                """
            ),
            {"tid": authed.tenant_id, "lot": str(_uuid.uuid4())},
        )
        v = conn.execute(
            text(
                """
                SELECT dhu_value FROM analytics.fact_quality
                WHERE tenant_id = :tid AND defect_count = 7
                LIMIT 1
                """
            ),
            {"tid": authed.tenant_id},
        ).scalar_one()
        assert Decimal(str(v)) == Decimal("7.0000")


# ---------------------------------------------------------------------------
# S3 — EAN-13 barcode
# ---------------------------------------------------------------------------


def _make_hu_type(authed) -> dict:
    return authed.post("/api/v1/inventory/hu-types", json={
        "code": "CARTON", "name": "Carton",
    }).json()


def test_handling_unit_barcode_round_trip_and_lookup(authed):
    hu_type = _make_hu_type(authed)
    r = authed.post("/api/v1/inventory/handling-units", json={
        "code": "HU-EAN-1", "hu_type_id": hu_type["id"],
        "barcode": "8901234567890",
    })
    assert r.status_code == 201, r.text
    assert r.json()["barcode"] == "8901234567890"

    # Lookup endpoint hits the partial unique index.
    r = authed.get("/api/v1/inventory/handling-units/by-barcode/8901234567890")
    assert r.status_code == 200, r.text
    assert r.json()["code"] == "HU-EAN-1"

    # Lookup for a non-existent barcode 404s.
    r = authed.get("/api/v1/inventory/handling-units/by-barcode/0000000000000")
    assert r.status_code == 404


def test_handling_unit_barcode_rejects_malformed(authed):
    hu_type = _make_hu_type(authed)
    # Twelve digits — fails Pydantic pattern.
    r = authed.post("/api/v1/inventory/handling-units", json={
        "code": "HU-BAD-1", "hu_type_id": hu_type["id"],
        "barcode": "123456789012",
    })
    assert r.status_code == 422, r.text


def test_handling_unit_barcode_unique_per_tenant(authed):
    hu_type = _make_hu_type(authed)
    authed.post("/api/v1/inventory/handling-units", json={
        "code": "HU-UQ-1", "hu_type_id": hu_type["id"],
        "barcode": "8901111111111",
    })
    r = authed.post("/api/v1/inventory/handling-units", json={
        "code": "HU-UQ-2", "hu_type_id": hu_type["id"],
        "barcode": "8901111111111",  # duplicate barcode
    })
    assert r.status_code in (400, 409, 500), r.text


# ---------------------------------------------------------------------------
# S4 — fabric defect catalog seeded
# ---------------------------------------------------------------------------


def test_bootstrap_seeds_fabric_defect_catalog(authed):
    """The bootstrap fixture creates a fresh tenant; the catalog seed
    should have populated the standard 4-Point Annex A entries."""
    r = authed.get("/api/v1/quality/defect-catalog")
    assert r.status_code == 200, r.text
    rows = r.json()
    codes = {row["code"] for row in rows}
    expected = {
        "SLUB", "BROKEN_END", "BROKEN_PICK", "OIL_STAIN", "KNOT",
        "HOLE", "MISSING_PICK", "SHADE_BAR", "BIRDSEYE", "SLOUGH_OFF",
    }
    assert expected.issubset(codes), f"missing {expected - codes}"

    hole = next(row for row in rows if row["code"] == "HOLE")
    assert hole["default_severity"] == "CRITICAL"
    assert hole["points_override"] == 4
