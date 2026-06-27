"""V2D-CHM Phase C3 — embedded AI: SDS extraction + change-detection, the
recommendation inbox (HITL), predictive yield, and flush-minimisation
scheduling. All paths use the deterministic offline fallbacks (no Gemini key /
no xgboost required)."""

from __future__ import annotations

import uuid
from decimal import Decimal


def _kg(authed) -> str:
    r = authed.get("/api/v1/base/uoms")
    return next(u["id"] for u in r.json() if u["code"] == "KG")


def _variant(authed, kg, pc, vc) -> str:
    prod = authed.post("/api/v1/master/products", json={
        "code": pc, "name": pc, "type": "CHEMICAL", "base_uom_id": kg}).json()
    return authed.post("/api/v1/master/product-variants", json={
        "product_id": prod["id"], "code": vc, "name": vc, "base_uom_id": kg, "weight_uom_id": kg}).json()["id"]


def test_sds_extraction_and_change_detection(authed):
    kg = _kg(authed)
    fg = _variant(authed, kg, "SDS-FG", "SDS-FG-STD")

    # First SDS — extract CAS + GHS from raw text (offline stub).
    doc1 = authed.post("/api/v1/chem-ai/sds-documents", json={
        "number": "SDS-1", "product_variant_id": fg}).json()
    r = authed.post(f"/api/v1/chem-ai/sds-documents/{doc1['id']}/extract", json={
        "raw_text": "Contains 64-17-5 ethanol. Hazard H225 H319. Wear gloves and goggles."})
    assert r.status_code == 201, r.text
    ext = r.json()
    assert "H225" in ext["extraction"]["ghs_codes"]
    assert any(c["cas_number"] == "64-17-5" for c in ext["components"])
    assert "gloves" in ext["extraction"]["ppe"]

    # Second SDS for the SAME product with a DIFFERENT hazard profile →
    # change-detection raises an SDS recommendation.
    doc2 = authed.post("/api/v1/chem-ai/sds-documents", json={
        "number": "SDS-2", "product_variant_id": fg}).json()
    r = authed.post(f"/api/v1/chem-ai/sds-documents/{doc2['id']}/extract", json={
        "raw_text": "Reformulated. Hazard H315 only. CAS 67-63-0."})
    assert r.status_code == 201, r.text

    r = authed.get("/api/v1/chem-ai/recommendations", params={"source_kind": "SDS"})
    assert r.status_code == 200, r.text
    recs = r.json()
    assert len(recs) >= 1
    rec = recs[0]
    assert rec["status"] == "PENDING"

    # HITL: acknowledge the recommendation.
    r = authed.post(f"/api/v1/chem-ai/recommendations/{rec['id']}/decide", json={
        "decision": "ACKNOWLEDGED", "note": "regulatory reviewing labels"})
    assert r.status_code == 200 and r.json()["status"] == "ACKNOWLEDGED"


def test_yield_prediction_emits_recommendation(authed):
    kg = _kg(authed)
    fg = _variant(authed, kg, "YLD-FG", "YLD-FG-STD")
    rawA = _variant(authed, kg, "YLD-A", "YLD-A-STD")

    master = authed.post("/api/v1/formulation/formula-masters", json={
        "code": "FML-YLD", "name": "Yield base", "product_variant_id": fg}).json()
    rev = authed.post(f"/api/v1/formulation/formula-masters/{master['id']}/revisions", json={
        "base_qty": "1000", "base_uom_id": kg, "target_ph": "6.5"}).json()
    authed.post("/api/v1/formulation/components", json={
        "formula_revision_id": rev["id"], "sequence": 1, "component_variant_id": rawA, "percent": "100"})
    authed.post(f"/api/v1/formulation/revisions/{rev['id']}/submit")
    for role in ("RND", "QA", "MANUFACTURING", "REGULATORY"):
        authed.post(f"/api/v1/formulation/revisions/{rev['id']}/approvals", json={"role": role, "decision": "APPROVED"})

    order = authed.post("/api/v1/batch/orders/from-formula", json={
        "number": "B-YLD", "formula_revision_id": rev["id"], "target_qty": "1000"}).json()
    ticket = authed.post(f"/api/v1/batch/orders/{order['id']}/start-ticket", json={
        "batch_order_id": order["id"]}).json()
    # pH drifting 0.5 above the 6.5 target → HIGH risk.
    authed.post("/api/v1/batch/observations", json={
        "batch_ticket_id": ticket["id"], "parameter_code": "pH", "value": "7.0", "unit": "pH"})

    r = authed.post("/api/v1/chem-ai/yield/predict", params={"batch_order_id": order["id"]})
    assert r.status_code == 201, r.text
    pred = r.json()
    assert pred["predicted"]["ph_drift_risk"] == "HIGH"

    r = authed.get("/api/v1/chem-ai/recommendations", params={"source_kind": "YIELD"})
    assert r.status_code == 200 and len(r.json()) >= 1


def test_schedule_optimization_minimises_flush(authed):
    kg = _kg(authed)

    def approved_order(name, family):
        fg = _variant(authed, kg, f"{name}-FG", f"{name}-FG-STD")
        master = authed.post("/api/v1/formulation/formula-masters", json={
            "code": f"FML-{name}", "name": name, "product_family": family, "product_variant_id": fg}).json()
        rev = authed.post(f"/api/v1/formulation/formula-masters/{master['id']}/revisions", json={
            "base_qty": "100", "base_uom_id": kg}).json()
        authed.post(f"/api/v1/formulation/revisions/{rev['id']}/submit")
        for role in ("RND", "QA", "MANUFACTURING", "REGULATORY"):
            authed.post(f"/api/v1/formulation/revisions/{rev['id']}/approvals", json={"role": role, "decision": "APPROVED"})
        return authed.post("/api/v1/batch/orders/from-formula", json={
            "number": f"B-{name}", "formula_revision_id": rev["id"], "target_qty": "100"}).json()

    # Two LUBE batches and one FINISH batch, submitted interleaved (worst case).
    o1 = approved_order("L1", "LUBE")
    o2 = approved_order("F1", "FINISH")
    o3 = approved_order("L2", "LUBE")

    # Compatibility: LUBE→LUBE cheap, LUBE↔FINISH expensive.
    authed.post("/api/v1/chem-ai/compatibility-matrix", json={
        "from_family": "LUBE", "to_family": "FINISH", "cleanout_cost": "50", "requires_flush": True})
    authed.post("/api/v1/chem-ai/compatibility-matrix", json={
        "from_family": "FINISH", "to_family": "LUBE", "cleanout_cost": "50", "requires_flush": True})
    authed.post("/api/v1/chem-ai/compatibility-matrix", json={
        "from_family": "LUBE", "to_family": "LUBE", "cleanout_cost": "5", "requires_flush": False})

    r = authed.post("/api/v1/chem-ai/schedule/optimize", json={
        "batch_order_ids": [o1["id"], o2["id"], o3["id"]]})
    assert r.status_code == 200, r.text
    sched = r.json()
    # Optimised order groups the two LUBE batches → cheaper than interleaved.
    assert Decimal(sched["total_flush_cost"]) <= Decimal(sched["naive_flush_cost"])
    assert Decimal(sched["savings_vs_naive"]) >= 0

    r = authed.get("/api/v1/chem-ai/recommendations", params={"source_kind": "SCHEDULE"})
    assert r.status_code == 200 and len(r.json()) >= 1


def test_recommendation_rls_isolation(authed, client):
    # Seed a recommendation by running an SDS change-detection in tenant 1.
    kg = _kg(authed)
    fg = _variant(authed, kg, "RLS-FG", "RLS-FG-STD")
    d1 = authed.post("/api/v1/chem-ai/sds-documents", json={"number": "S1", "product_variant_id": fg}).json()
    authed.post(f"/api/v1/chem-ai/sds-documents/{d1['id']}/extract", json={"raw_text": "H225"})
    d2 = authed.post("/api/v1/chem-ai/sds-documents", json={"number": "S2", "product_variant_id": fg}).json()
    authed.post(f"/api/v1/chem-ai/sds-documents/{d2['id']}/extract", json={"raw_text": "H315"})

    from scripts.bootstrap import bootstrap
    code = f"INT4_{uuid.uuid4().hex[:6].upper()}"
    email = f"admin+{uuid.uuid4().hex[:6]}@v2d.local"
    bootstrap(code=code, name="Other", admin_email=email, admin_password="v2d-passw0rd")
    tok = client.post("/api/v1/auth/token", json={
        "tenant_code": code, "email": email, "password": "v2d-passw0rd"}).json()["access_token"]
    r = client.get("/api/v1/chem-ai/recommendations", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200 and r.json() == []
