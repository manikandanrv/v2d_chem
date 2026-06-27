"""V2D-CHM Phase C2 — LAB experimentation (the centerpiece), REG document
packs, and CTS complaint root-cause.

The LAB test walks the full experimentation loop: project → trial → experiment
run varying a base formula → observations → comparison → scale-up handoff →
transfer, which clones the base revision into a new DRAFT formula revision with
the variable delta applied (the LAB→FML bridge).
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _kg(authed) -> str:
    r = authed.get("/api/v1/base/uoms")
    return next(u["id"] for u in r.json() if u["code"] == "KG")


def _variant(authed, kg, pc, vc) -> str:
    r = authed.post("/api/v1/master/products", json={
        "code": pc, "name": pc, "type": "CHEMICAL", "base_uom_id": kg})
    prod = r.json()
    r = authed.post("/api/v1/master/product-variants", json={
        "product_id": prod["id"], "code": vc, "name": vc, "base_uom_id": kg, "weight_uom_id": kg})
    return r.json()["id"]


def _base_formula(authed, kg, fg, rawA, rawB):
    r = authed.post("/api/v1/formulation/formula-masters", json={
        "code": "FML-EXP", "name": "Exp base", "product_variant_id": fg})
    master = r.json()
    r = authed.post(f"/api/v1/formulation/formula-masters/{master['id']}/revisions",
                    json={"base_qty": "1000", "base_uom_id": kg})
    rev = r.json()
    for seq, vid, pct in ((1, rawA, "30"), (2, rawB, "70")):
        authed.post("/api/v1/formulation/components", json={
            "formula_revision_id": rev["id"], "sequence": seq,
            "component_variant_id": vid, "percent": pct})
    return master, rev


def test_lab_experiment_to_formula_bridge(authed):
    kg = _kg(authed)
    fg = _variant(authed, kg, "EXP-FG", "EXP-FG-STD")
    rawA = _variant(authed, kg, "EXP-A", "EXP-A-STD")
    rawB = _variant(authed, kg, "EXP-B", "EXP-B-STD")
    _master, base_rev = _base_formula(authed, kg, fg, rawA, rawB)

    # Development project + trial request.
    r = authed.post("/api/v1/lab/projects", json={"code": "PRJ-1", "name": "Nonwoven lube"})
    assert r.status_code == 201, r.text
    project = r.json()
    r = authed.post("/api/v1/lab/trial-requests", json={
        "number": "TR-1", "project_id": project["id"], "application": "spunbond finish"})
    assert r.status_code == 201, r.text
    trial = r.json()

    # Two experiment runs varying the base formula.
    runs = []
    for i, delta in enumerate(("5", "-5"), start=1):
        r = authed.post("/api/v1/lab/experiment-runs", json={
            "number": f"EXP-{i}", "project_id": project["id"], "trial_request_id": trial["id"],
            "hypothesis": "more surfactant lifts wetting",
            "base_formula_revision_id": base_rev["id"],
            "variables": [{"component": rawA, "action": "adjust", "delta_pct": delta}],
        })
        assert r.status_code == 201, r.text
        run = r.json()
        authed.post(f"/api/v1/lab/experiment-runs/{run['id']}/start")
        authed.post("/api/v1/lab/observations", json={
            "experiment_run_id": run["id"], "parameter_code": "wetting_s",
            "target": "10", "measured_number": str(8 + i), "unit": "s", "verdict": "OK"})
        authed.post(f"/api/v1/lab/experiment-runs/{run['id']}/complete")
        runs.append(run)

    # Comparison matrix across both runs.
    r = authed.get("/api/v1/lab/experiment-run-compare", params={"ids": f"{runs[0]['id']},{runs[1]['id']}"})
    assert r.status_code == 200, r.text
    comp = r.json()
    wetting = next(row for row in comp["rows"] if row["parameter_code"] == "wetting_s")
    assert len(wetting["cells"]) == 2

    # Scale up the winning run → transfer clones the base revision with the delta.
    r = authed.post("/api/v1/lab/scale-ups", json={
        "number": "SU-1", "experiment_run_id": runs[0]["id"], "level": "PILOT"})
    assert r.status_code == 201, r.text
    handoff = r.json()
    r = authed.post(f"/api/v1/lab/scale-ups/{handoff['id']}/transfer")
    assert r.status_code == 200, r.text
    transferred = r.json()
    assert transferred["status"] == "TRANSFERRED"
    new_rev_id = transferred["formula_revision_id"]
    assert new_rev_id is not None

    # The new revision is a DRAFT rev #2 with rawA bumped 30 → 35.
    r = authed.get(f"/api/v1/formulation/revisions/{new_rev_id}")
    assert r.status_code == 200, r.text
    detail = r.json()
    assert detail["revision"]["rev_no"] == 2
    assert detail["revision"]["status"] == "DRAFT"
    a_comp = next(c for c in detail["components"] if c["component_variant_id"] == rawA)
    assert Decimal(a_comp["percent"]) == Decimal("35.0000")


def test_lab_trial_from_cts(authed):
    kg = _kg(authed)
    r = authed.post("/api/v1/partners/customers", json={"code": "CUST-1", "name": "Acme Mills"})
    cust = r.json()
    r = authed.post("/api/v1/cts/sample-requests", json={
        "number": "SR-1", "customer_id": cust["id"], "application": "carpet finish"})
    assert r.status_code == 201, r.text
    sr = r.json()
    r = authed.post(f"/api/v1/lab/trial-requests/from-cts/{sr['id']}", json={
        "number": "TR-CTS-1", "application": "carpet finish", "customer_id": cust["id"]})
    assert r.status_code == 201, r.text
    assert r.json()["source"] == "TECH_SERVICE"
    # the CTS sample request is now linked + EVALUATING
    r = authed.get(f"/api/v1/cts/sample-requests/{sr['id']}")
    assert r.json()["trial_request_id"] is not None
    assert r.json()["status"] == "EVALUATING"


def test_reg_document_pack_assembly(authed):
    kg = _kg(authed)
    fg = _variant(authed, kg, "REG-FG", "REG-FG-STD")
    r = authed.post("/api/v1/regulatory/documents", json={
        "code": "SDS-001", "title": "SDS for REG-FG", "doc_type": "SDS",
        "product_variant_id": fg, "status": "ACTIVE"})
    assert r.status_code == 201, r.text
    doc = r.json()
    r = authed.post(f"/api/v1/regulatory/documents/{doc['id']}/revisions", json={"status": "ACTIVE"})
    assert r.status_code == 201 and r.json()["rev_no"] == 1

    r = authed.post("/api/v1/regulatory/shipment-packs/assemble", json={
        "number": "PACK-1", "product_variant_ids": [fg]})
    assert r.status_code == 201, r.text
    pack = r.json()
    assert any(i["document_id"] == doc["id"] for i in pack["items"])

    r = authed.post(f"/api/v1/regulatory/shipment-packs/{pack['pack']['id']}/issue", params={"issued_to": "Acme"})
    assert r.status_code == 200 and r.json()["status"] == "ISSUED"


def test_cts_complaint_root_cause(authed):
    kg = _kg(authed)
    fg = _variant(authed, kg, "CMP-FG", "CMP-FG-STD")
    raw = _variant(authed, kg, "CMP-RAW", "CMP-RAW-STD")
    r = authed.post("/api/v1/partners/customers", json={"code": "CUST-CMP", "name": "Beta Textiles"})
    cust = r.json()

    # Two lots + a genealogy edge (raw → finished).
    r = authed.post("/api/v1/inventory/lots", json={"code": "FG-LOT-1", "product_variant_id": fg})
    fg_lot = r.json()
    r = authed.post("/api/v1/inventory/lots", json={"code": "RAW-LOT-1", "product_variant_id": raw})
    raw_lot = r.json()
    r = authed.post("/api/v1/inventory/traceability-links", json={
        "from_lot_id": raw_lot["id"], "to_lot_id": fg_lot["id"], "relation": "DERIVED_FROM"})
    assert r.status_code == 201, r.text

    r = authed.post("/api/v1/cts/complaints", json={
        "number": "CMP-1", "customer_id": cust["id"], "lot_id": fg_lot["id"],
        "issue_type": "viscosity_high", "severity": "MAJOR",
        "description": "viscosity out of range on the line"})
    assert r.status_code == 201, r.text
    complaint = r.json()

    r = authed.get(f"/api/v1/cts/complaints/{complaint['id']}/root-cause")
    assert r.status_code == 200, r.text
    rc = r.json()
    assert rc["lot_code"] == "FG-LOT-1"
    assert any(n["lot_id"] == raw_lot["id"] for n in rc["genealogy"])

    r = authed.get("/api/v1/cts/analytics/complaint-summary")
    assert r.status_code == 200 and r.json()["total"] >= 1


def test_lab_rls_isolation(authed, client):
    r = authed.post("/api/v1/lab/projects", json={"code": "PRJ-SECRET", "name": "Secret R&D"})
    secret = r.json()["id"]
    from scripts.bootstrap import bootstrap
    code = f"INT3_{uuid.uuid4().hex[:6].upper()}"
    email = f"admin+{uuid.uuid4().hex[:6]}@v2d.local"
    bootstrap(code=code, name="Other", admin_email=email, admin_password="v2d-passw0rd")
    tok = client.post("/api/v1/auth/token", json={
        "tenant_code": code, "email": email, "password": "v2d-passw0rd"}).json()["access_token"]
    r = client.get(f"/api/v1/lab/projects/{secret}", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 404
