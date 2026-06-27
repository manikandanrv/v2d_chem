"""V2D-CHM Phase C0b — chemical physical-property master + the volumetric↔
weight (specific-gravity) conversion engine."""

from __future__ import annotations

from decimal import Decimal


def _kg(authed) -> str:
    r = authed.get("/api/v1/base/uoms")
    return next(u["id"] for u in r.json() if u["code"] == "KG")


def test_litre_conversion_uses_specific_gravity(authed):
    # 100 L at SG 0.95 → 95 kg exactly.
    r = authed.post("/api/v1/inventory/chem-convert", json={
        "volume": "100", "unit": "L", "specific_gravity": "0.95",
    })
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["converted_kg"]) == Decimal("95.000000")
    assert r.json()["has_variance"] is False


def test_gallon_conversion_and_master_sg_fallback(authed):
    kg = _kg(authed)
    # A chemical item carrying its specific gravity on the master.
    r = authed.post("/api/v1/master/products", json={
        "code": "SG-OIL", "name": "Base Oil", "type": "CHEMICAL", "base_uom_id": kg,
        "specific_gravity": "0.92", "chemical_class": "mineral oil",
        "viscosity_target_cps": 120, "ph_target_min": "6.0", "ph_target_max": "7.5",
    })
    assert r.status_code == 201, r.text
    prod = r.json()
    r = authed.post("/api/v1/master/product-variants", json={
        "product_id": prod["id"], "code": "SG-OIL-STD", "name": "Base Oil",
        "base_uom_id": kg, "weight_uom_id": kg,
    })
    var = r.json()

    # No SG supplied → falls back to the master's 0.92.
    r = authed.post("/api/v1/inventory/chem-convert", json={
        "volume": "100", "unit": "GAL", "product_variant_id": var["id"], "context": "tank-dip",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    # 100 gal × 8.3454 lb/gal × 0.92 SG × 0.45359237 kg/lb ≈ 348.27 kg
    expected = Decimal("100") * Decimal("8.3454") * Decimal("0.92") * Decimal("0.45359237")
    assert abs(Decimal(body["converted_kg"]) - expected) < Decimal("0.01")
    assert Decimal(body["specific_gravity"]) == Decimal("0.9200")


def test_variance_flagged_against_expectation(authed):
    # Convert 100 L @ SG 1.0 = 100 kg, but expected 90 kg → ~11% variance flagged.
    r = authed.post("/api/v1/inventory/chem-convert", json={
        "volume": "100", "unit": "L", "specific_gravity": "1.0", "expected_kg": "90",
    })
    assert r.status_code == 201, r.text
    assert r.json()["has_variance"] is True

    # The log is queryable.
    r = authed.get("/api/v1/inventory/chem-conversion-logs")
    assert r.status_code == 200
    assert len(r.json()) >= 1


def test_missing_sg_is_rejected(authed):
    r = authed.post("/api/v1/inventory/chem-convert", json={"volume": "10", "unit": "L"})
    assert r.status_code == 404
