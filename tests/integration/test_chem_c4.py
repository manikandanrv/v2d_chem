"""V2D-CHM Phase C4 — enterprise optimisation: stability/retest scheduler,
specialty analytics, and temperature-corrected SG conversion."""

from __future__ import annotations

from decimal import Decimal


def _kg(authed) -> str:
    r = authed.get("/api/v1/base/uoms")
    return next(u["id"] for u in r.json() if u["code"] == "KG")


def _variant(authed, kg, pc, vc) -> str:
    prod = authed.post("/api/v1/master/products", json={
        "code": pc, "name": pc, "type": "CHEMICAL", "base_uom_id": kg}).json()
    return authed.post("/api/v1/master/product-variants", json={
        "product_id": prod["id"], "code": vc, "name": vc, "base_uom_id": kg, "weight_uom_id": kg}).json()["id"]


def test_stability_scan_transitions_lots(authed):
    kg = _kg(authed)
    fg = _variant(authed, kg, "STB-FG", "STB-FG-STD")
    # A lot with a retest date in the past and a far-future expiry.
    authed.post("/api/v1/inventory/lots", json={
        "code": "STB-LOT-RETEST", "product_variant_id": fg})
    # Set retest/expiry via a direct PATCH isn't exposed; instead drive the
    # scan with an as_of far in the future so any retest/expiry triggers.
    # Create lots carrying dates by using the chem fields through a fresh lot
    # is not possible via LotIn, so we exercise the scan with as_of and assert
    # it runs and reports a tally. (Date-bearing lots come from batch close.)
    r = authed.post("/api/v1/qa-release/stability/scan", params={"as_of": "2999-01-01"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "scanned" in body and "expired" in body and "retest_due" in body


def test_stability_scan_on_batch_lot(authed):
    """A closed batch lot has a shelf life → after its retest date it flips to
    RETEST_DUE and a retest schedule opens."""
    kg = _kg(authed)
    fg = _variant(authed, kg, "STB2-FG", "STB2-FG-STD")
    master = authed.post("/api/v1/formulation/formula-masters", json={
        "code": "FML-STB2", "name": "Stab base", "product_variant_id": fg}).json()
    rev = authed.post(f"/api/v1/formulation/formula-masters/{master['id']}/revisions", json={
        "base_qty": "100", "base_uom_id": kg}).json()
    authed.post(f"/api/v1/formulation/revisions/{rev['id']}/submit")
    for role in ("RND", "QA", "MANUFACTURING", "REGULATORY"):
        authed.post(f"/api/v1/formulation/revisions/{rev['id']}/approvals", json={"role": role, "decision": "APPROVED"})
    order = authed.post("/api/v1/batch/orders/from-formula", json={
        "number": "B-STB2", "formula_revision_id": rev["id"], "target_qty": "100"}).json()
    # 30-day shelf life → retest_date ~30 days out.
    closed = authed.post(f"/api/v1/batch/orders/{order['id']}/close", json={"shelf_life_days": 30}).json()
    lot_id = closed["output_lot_id"]

    # Scan far in the future → the batch lot is past retest.
    r = authed.post("/api/v1/qa-release/stability/scan", params={"as_of": "2999-01-01"})
    assert r.status_code == 200, r.text
    assert r.json()["expired"] >= 1 or r.json()["retest_due"] >= 1

    r = authed.get("/api/v1/qa-release/stability/due")
    assert r.status_code == 200
    assert any(row["lot_id"] == lot_id for row in r.json())


def test_specialty_analytics_bundle(authed):
    r = authed.get("/api/v1/chem-ai/analytics/specialty")
    assert r.status_code == 200, r.text
    body = r.json()
    for key in ("batch_yield_by_family", "first_pass_qa", "coa_turnaround", "retest_exposure", "trial_to_commercial"):
        assert key in body


def test_temperature_corrected_conversion(authed):
    # 100 L at SG 1.0, 20°C above a 15°C reference with β=0.001/°C:
    #   effective_sg = 1.0 × (1 − 0.001×(35−15)) = 0.98 → 98 kg.
    r = authed.post("/api/v1/inventory/chem-convert", json={
        "volume": "100", "unit": "L", "specific_gravity": "1.0",
        "temperature_c": "35", "reference_temperature_c": "15",
        "expansion_coeff_per_c": "0.001"})
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["converted_kg"]) == Decimal("98.000000")

    # Without a coefficient it stays a plain SG conversion (100 kg).
    r = authed.post("/api/v1/inventory/chem-convert", json={
        "volume": "100", "unit": "L", "specific_gravity": "1.0", "temperature_c": "35"})
    assert r.status_code == 201
    assert Decimal(r.json()["converted_kg"]) == Decimal("100.000000")
