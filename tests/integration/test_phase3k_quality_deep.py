"""Phase 3k: QC parameter / measurement / certificate-PDF surfaces.

Covers:
- ``GET /quality/qc-plans/{id}/parameters`` returns rows ordered by
  sequence.
- ``POST /quality/inspection-lots/{id}/results/upsert`` upserts by
  natural key (inspection_lot, qc_parameter), and auto-verdicts
  against the parameter's limits when the caller leaves verdict
  blank.
- A second upsert call updates the existing row instead of creating
  a duplicate (uniqueness invariant).
- ``GET /quality/certificates/{id}/pdf`` returns either a PDF
  (when reportlab is installed) or a deterministic HTML body
  (when not). Either way the Content-Disposition header carries
  the certificate number.
"""

from __future__ import annotations

import uuid


def _seed(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    fp = authed.post(
        "/api/v1/master/products",
        json={"code": f"QF-{uuid.uuid4().hex[:5]}", "name": "F", "type": "FABRIC", "base_uom_id": uoms["M"]},
    ).json()
    fv = authed.post(
        "/api/v1/master/product-variants",
        json={"product_id": fp["id"], "code": fp["code"], "name": "F", "base_uom_id": uoms["M"]},
    ).json()
    plan = authed.post(
        "/api/v1/quality/qc-plans",
        json={
            "code": f"PLAN-{uuid.uuid4().hex[:5]}",
            "name": "Demo plan",
            "inspection_kind": "INCOMING",
            "product_variant_id": fv["id"],
        },
    ).json()
    p_gsm = authed.post(
        "/api/v1/quality/qc-parameters",
        json={
            "qc_plan_id": plan["id"],
            "sequence": 10,
            "code": "GSM",
            "name": "Grams per square metre",
            "data_type": "NUMBER",
            "lower_limit": "170",
            "upper_limit": "190",
            "severity": "CRITICAL",
        },
    ).json()
    p_color = authed.post(
        "/api/v1/quality/qc-parameters",
        json={
            "qc_plan_id": plan["id"],
            "sequence": 20,
            "code": "COLOR",
            "name": "Colour matches swatch",
            "data_type": "BOOL",
            "target_value": "true",
        },
    ).json()
    insp = authed.post(
        "/api/v1/quality/inspection-lots",
        json={
            "number": f"INS-{uuid.uuid4().hex[:5]}",
            "kind": "INCOMING",
            "qc_plan_id": plan["id"],
            "product_variant_id": fv["id"],
        },
    ).json()
    return {"plan": plan, "p_gsm": p_gsm, "p_color": p_color, "insp": insp, "fv": fv}


def test_list_parameters_for_plan_orders_by_sequence(authed):
    ctx = _seed(authed)
    r = authed.get(f"/api/v1/quality/qc-plans/{ctx['plan']['id']}/parameters")
    assert r.status_code == 200, r.text
    rows = r.json()
    assert [p["code"] for p in rows] == ["GSM", "COLOR"]


def test_upsert_inspection_results_auto_verdicts(authed):
    ctx = _seed(authed)
    insp_id = ctx["insp"]["id"]
    # Submit a measurement that's inside the GSM limits + a colour
    # match that's true → both auto-verdict to OK.
    r = authed.post(
        f"/api/v1/quality/inspection-lots/{insp_id}/results/upsert",
        json={
            "items": [
                {"qc_parameter_id": ctx["p_gsm"]["id"], "measured_number": "180"},
                {"qc_parameter_id": ctx["p_color"]["id"], "measured_bool": True},
            ]
        },
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    by_code = {x["parameter_code"]: x for x in rows}
    assert by_code["GSM"]["verdict"] == "OK"
    assert by_code["COLOR"]["verdict"] == "OK"

    # Re-submit the GSM row at 165 (below lower_limit) → auto-verdict
    # NOT_OK and the row updates in place (no duplicate).
    r = authed.post(
        f"/api/v1/quality/inspection-lots/{insp_id}/results/upsert",
        json={
            "items": [
                {"qc_parameter_id": ctx["p_gsm"]["id"], "measured_number": "165"},
            ]
        },
    )
    assert r.status_code == 200, r.text
    fresh = authed.get(f"/api/v1/quality/inspection-lots/{insp_id}/results").json()
    gsm = next(x for x in fresh if x["parameter_code"] == "GSM")
    assert gsm["verdict"] == "NOT_OK"
    # Total row count stays 2 (GSM + COLOR), confirming upsert.
    assert len(fresh) == 2


def test_upsert_respects_explicit_verdict_override(authed):
    """Inspector can override the auto-verdict — POSTing
    ``verdict='NOT_APPLICABLE'`` keeps the row as-is even though the
    measurement would auto-verdict OK."""
    ctx = _seed(authed)
    r = authed.post(
        f"/api/v1/quality/inspection-lots/{ctx['insp']['id']}/results/upsert",
        json={
            "items": [
                {
                    "qc_parameter_id": ctx["p_gsm"]["id"],
                    "measured_number": "180",
                    "verdict": "NOT_APPLICABLE",
                    "notes": "Sample dropped before measurement.",
                }
            ]
        },
    )
    assert r.status_code == 200
    assert r.json()[0]["verdict"] == "NOT_APPLICABLE"


def test_certificate_pdf_or_html_export(authed):
    ctx = _seed(authed)
    cert = authed.post(
        "/api/v1/quality/certificates",
        json={
            "number": f"CERT-{uuid.uuid4().hex[:5]}",
            "issued_to": "ACME Buyer",
            "issued_date": "2026-05-02",
            "inspection_lot_id": ctx["insp"]["id"],
        },
    ).json()
    r = authed.get(f"/api/v1/quality/certificates/{cert['id']}/pdf")
    assert r.status_code == 200, r.text
    ct = r.headers.get("content-type", "")
    assert ct.startswith("application/pdf") or ct.startswith("text/html")
    # Content-Disposition embeds the certificate number so the
    # browser names the download sensibly.
    assert cert["number"] in r.headers.get("content-disposition", "")
