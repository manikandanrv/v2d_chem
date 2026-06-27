"""V2D-CHM Phase C1 integration — the formulation → batch → QA-release → COA
end-to-end flow, the QA shipment gate, and RLS isolation.

Covers FML (formula master + revisions + 4-function approval), BMF (batch
order from approved formula, ticket sign-off, material charge, in-process
capture, close → output lot + retained sample + genealogy), and QAR
(auto-opened release in QUARANTINE, state machine to APPROVED, COA build,
and the lot-shippable gate).
"""

from __future__ import annotations

import uuid


def _kg(authed) -> str:
    r = authed.get("/api/v1/base/uoms")
    assert r.status_code == 200, r.text
    return next(u["id"] for u in r.json() if u["code"] == "KG")


def _variant(authed, kg, prod_code, prod_name, var_code) -> str:
    r = authed.post("/api/v1/master/products", json={
        "code": prod_code, "name": prod_name, "type": "CHEMICAL", "base_uom_id": kg,
    })
    assert r.status_code == 201, r.text
    prod = r.json()
    r = authed.post("/api/v1/master/product-variants", json={
        "product_id": prod["id"], "code": var_code, "name": prod_name,
        "base_uom_id": kg, "weight_uom_id": kg,
    })
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _approve_all(authed, rev_id):
    for role in ("RND", "QA", "MANUFACTURING", "REGULATORY"):
        r = authed.post(f"/api/v1/formulation/revisions/{rev_id}/approvals",
                        json={"role": role, "decision": "APPROVED"})
        assert r.status_code == 200, r.text
    return r.json()


def test_formulation_batch_qa_coa_end_to_end(authed):
    kg = _kg(authed)
    fg = _variant(authed, kg, "FIN-LUBE", "Fiber Lubricant FG", "FIN-LUBE-STD")
    rawA = _variant(authed, kg, "SURF-A", "Surfactant A", "SURF-A-STD")
    rawB = _variant(authed, kg, "BASE-OIL", "Base Oil", "BASE-OIL-STD")

    # --- FML: master + revision + components ---
    r = authed.post("/api/v1/formulation/formula-masters", json={
        "code": "FML-LUBE", "name": "Fiber Lubricant", "market_segment": "nonwoven",
        "product_family": "lubricants", "product_variant_id": fg,
    })
    assert r.status_code == 201, r.text
    master = r.json()

    r = authed.post(f"/api/v1/formulation/formula-masters/{master['id']}/revisions", json={
        "confidentiality": "RESTRICTED", "target_actives_pct": "30", "target_ph": "6.5",
        "base_qty": "1000", "base_uom_id": kg,
    })
    assert r.status_code == 201, r.text
    rev = r.json()
    assert rev["rev_no"] == 1 and rev["status"] == "DRAFT"

    for seq, vid, pct, active in ((1, rawA, "30", True), (2, rawB, "70", False)):
        r = authed.post("/api/v1/formulation/components", json={
            "formula_revision_id": rev["id"], "sequence": seq,
            "component_variant_id": vid, "percent": pct,
            "is_active_ingredient": active,
        })
        assert r.status_code == 201, r.text

    # detail shows 2 components + 4 PENDING approvals
    r = authed.get(f"/api/v1/formulation/revisions/{rev['id']}")
    assert r.status_code == 200, r.text
    detail = r.json()
    assert len(detail["components"]) == 2
    assert len(detail["approvals"]) == 4
    assert all(a["decision"] == "PENDING" for a in detail["approvals"])

    # --- FML approval workflow ---
    r = authed.post(f"/api/v1/formulation/revisions/{rev['id']}/submit")
    assert r.status_code == 200 and r.json()["status"] == "UNDER_REVIEW"
    promoted = _approve_all(authed, rev["id"])
    assert promoted["status"] == "APPROVED"
    assert promoted["effective_from"] is not None

    # scale-up: 2x → target 2000, component A = 30% * 2000 = 600
    r = authed.get(f"/api/v1/formulation/revisions/{rev['id']}/scale", params={"factor": "2"})
    assert r.status_code == 200, r.text
    scaled = r.json()
    assert scaled["target_qty"] == "2000.000000"
    a_line = next(c for c in scaled["components"] if c["component_variant_id"] == rawA)
    assert a_line["qty"] == "600.000000"

    # --- BMF: batch order from the approved revision ---
    r = authed.post("/api/v1/batch/orders/from-formula", json={
        "number": "B-0001", "formula_revision_id": rev["id"],
        "target_qty": "1000", "target_uom_id": kg,
    })
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["product_variant_id"] == fg
    assert order["status"] == "PLANNED"

    # a raw-material lot to charge
    r = authed.post("/api/v1/inventory/lots", json={"code": "LOT-SURF-A-1", "product_variant_id": rawA})
    assert r.status_code == 201, r.text
    raw_lot = r.json()

    r = authed.post(f"/api/v1/batch/orders/{order['id']}/start-ticket", json={
        "batch_order_id": order["id"], "notes": "first run"})
    assert r.status_code == 201, r.text
    ticket = r.json()
    assert ticket["status"] == "IN_PROGRESS"

    # a signed step
    r = authed.post("/api/v1/batch/steps", json={
        "batch_ticket_id": ticket["id"], "sequence": 1,
        "step_name": "Charge surfactant", "instruction": "Add SURF-A slowly"})
    assert r.status_code == 201, r.text
    step = r.json()
    r = authed.post(f"/api/v1/batch/steps/{step['id']}/sign", json={"result": "done"})
    assert r.status_code == 200 and r.json()["signed_at"] is not None

    # charge raw lot + capture an in-process observation
    r = authed.post("/api/v1/batch/charges", json={
        "batch_ticket_id": ticket["id"], "component_variant_id": rawA,
        "lot_id": raw_lot["id"], "qty": "300", "uom_id": kg})
    assert r.status_code == 201, r.text
    r = authed.post("/api/v1/batch/observations", json={
        "batch_ticket_id": ticket["id"], "parameter_code": "pH", "value": "6.4", "unit": "pH"})
    assert r.status_code == 201, r.text

    # close the batch → output lot, retained sample, genealogy, QA release
    r = authed.post(f"/api/v1/batch/orders/{order['id']}/close", json={
        "actual_yield_qty": "980", "shelf_life_days": 365})
    assert r.status_code == 200, r.text
    closed = r.json()
    assert closed["status"] == "COMPLETED"
    out_lot = closed["output_lot_id"]
    assert out_lot is not None

    r = authed.get(f"/api/v1/batch/orders/{order['id']}/genealogy")
    assert r.status_code == 200, r.text
    geneal = r.json()
    assert geneal["output_lot_id"] == out_lot
    assert any(n["lot_id"] == raw_lot["id"] for n in geneal["inputs"])

    r = authed.get(f"/api/v1/batch/orders/{order['id']}/retained-samples")
    assert r.status_code == 200 and len(r.json()) == 1
    assert r.json()[0]["code"] == "RS-B-0001"

    # --- QAR: auto-opened release is QUARANTINE; lot NOT shippable yet ---
    r = authed.get("/api/v1/qa-release/releases")
    assert r.status_code == 200, r.text
    rel = next(x for x in r.json() if x["lot_id"] == out_lot)
    assert rel["status"] == "QUARANTINE"

    r = authed.get(f"/api/v1/qa-release/lots/{out_lot}/shippable")
    assert r.status_code == 200 and r.json()["shippable"] is False

    # spec + parameter + sample + result for the COA
    r = authed.post("/api/v1/qa-release/specifications", json={
        "code": "SPEC-LUBE", "name": "Lube spec", "product_variant_id": fg})
    assert r.status_code == 201, r.text
    spec = r.json()
    r = authed.post("/api/v1/qa-release/spec-parameters", json={
        "specification_id": spec["id"], "code": "pH",
        "lower_limit": "6.0", "upper_limit": "7.0", "unit": "pH", "severity": "MAJOR"})
    assert r.status_code == 201, r.text
    r = authed.post("/api/v1/qa-release/samples", json={
        "number": "S-0001", "kind": "FINISHED", "batch_order_id": order["id"], "lot_id": out_lot})
    assert r.status_code == 201, r.text
    sample = r.json()
    r = authed.post("/api/v1/qa-release/results", json={
        "qa_sample_id": sample["id"], "parameter_code": "pH", "value": "6.5", "verdict": "OK"})
    assert r.status_code == 201, r.text

    # release state machine → APPROVED
    r = authed.post(f"/api/v1/qa-release/releases/{rel['id']}/start-testing")
    assert r.status_code == 200 and r.json()["status"] == "UNDER_TEST"
    r = authed.post(f"/api/v1/qa-release/releases/{rel['id']}/decide",
                    json={"decision": "APPROVED", "notes": "all within spec"})
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"

    # lot now shippable
    r = authed.get(f"/api/v1/qa-release/lots/{out_lot}/shippable")
    assert r.status_code == 200 and r.json()["shippable"] is True

    # COA generated from the approved release, with a pH line
    r = authed.post(f"/api/v1/qa-release/releases/{rel['id']}/coa", json={"issued_to": "ACME Mills"})
    assert r.status_code == 201, r.text
    coa = r.json()
    r = authed.get(f"/api/v1/qa-release/coa/{coa['id']}")
    assert r.status_code == 200, r.text
    coa_detail = r.json()
    ph_line = next(l for l in coa_detail["lines"] if l["parameter_code"] == "pH")
    assert ph_line["measured"] == "6.500000"
    assert ph_line["verdict"] == "OK"


def test_batch_rejects_unapproved_formula(authed):
    kg = _kg(authed)
    fg = _variant(authed, kg, "FIN-X", "X FG", "FIN-X-STD")
    r = authed.post("/api/v1/formulation/formula-masters", json={
        "code": "FML-X", "name": "X", "product_variant_id": fg})
    master = r.json()
    r = authed.post(f"/api/v1/formulation/formula-masters/{master['id']}/revisions",
                    json={"base_qty": "100", "base_uom_id": kg})
    rev = r.json()
    # revision is DRAFT — a batch must be refused
    r = authed.post("/api/v1/batch/orders/from-formula", json={
        "number": "B-X", "formula_revision_id": rev["id"], "target_qty": "100"})
    assert r.status_code == 400
    assert "APPROVED" in r.json()["detail"]


def test_formula_rls_isolation(authed, client):
    """A second tenant cannot read the first tenant's formula masters."""
    kg = _kg(authed)
    r = authed.post("/api/v1/formulation/formula-masters", json={
        "code": "FML-SECRET", "name": "Secret formula"})
    assert r.status_code == 201, r.text
    secret_id = r.json()["id"]

    # bootstrap a second tenant
    from scripts.bootstrap import bootstrap
    code = f"INT2_{uuid.uuid4().hex[:6].upper()}"
    email = f"admin+{uuid.uuid4().hex[:6]}@v2d.local"
    bootstrap(code=code, name="Other Tenant", admin_email=email, admin_password="v2d-passw0rd")
    r = client.post("/api/v1/auth/token",
                    json={"tenant_code": code, "email": email, "password": "v2d-passw0rd"})
    token2 = r.json()["access_token"]
    h2 = {"Authorization": f"Bearer {token2}"}

    # tenant 2 sees an empty list and cannot fetch tenant 1's master
    r = client.get("/api/v1/formulation/formula-masters", headers=h2)
    assert r.status_code == 200
    assert all(m["id"] != secret_id for m in r.json())
    r = client.get(f"/api/v1/formulation/formula-masters/{secret_id}", headers=h2)
    assert r.status_code == 404
