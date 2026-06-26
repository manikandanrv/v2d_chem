"""Phase 2j Gemini integration tests.

Each test injects a ``FakeGenaiClient`` via ``set_client_override``
and asserts the wired call shape — no real Gemini API key needed.

Coverage:
- Without override: ``has_real_client`` is False (no env var) → all
  call sites fall back deterministically.
- ``psm.narrate`` calls Gemini with a flash model + JSON schema
  containing summary + highlights, returns Gemini's text.
- ``ai.extract-so`` calls Gemini with a pro model + the SO schema
  and returns structured lines.
- Embedding fallback chain: Gemini override → real → stub. With the
  fake injected, ingest_chunk persists Gemini-shaped vectors.
"""

from __future__ import annotations

import pytest

from app.genai import client as genai_client


@pytest.fixture(autouse=True)
def _reset_genai_override():
    yield
    genai_client.set_client_override(None)


def test_has_real_client_false_without_env(monkeypatch):
    monkeypatch.delenv("V2DTEX_GEMINI_API_KEY", raising=False)
    genai_client.set_client_override(None)
    assert genai_client.has_real_client() is False


def test_psm_narrate_uses_gemini_when_override_set(authed):
    fake = genai_client.FakeGenaiClient(
        json_responses=[
            {
                "summary": "[GEMINI] Scenario looking healthy with one late job.",
                "highlights": ["1 job past due: J-LATE"],
            }
        ]
    )
    genai_client.set_client_override(fake)

    # Build the smallest scenario the narrator can summarise.
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "GEM-CO", "name": "Gem Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "GEM-P1", "name": "P", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={"plant_id": plant["id"], "code": "WC-N", "name": "WC", "process_family": "DYE"},
    )
    wc = r.json()
    r = authed.post(
        "/api/v1/planning/psm/machines",
        json={
            "code": "M-N",
            "name": "M",
            "work_center_id": wc["id"],
            "eligible_process_families": ["DYE"],
        },
    )
    machine = r.json()
    r = authed.post(
        "/api/v1/planning/psm/scenarios",
        json={"code": "SC-NARR", "name": "Narr", "status": "DRAFT"},
    )
    scenario = r.json()
    r = authed.post(
        "/api/v1/planning/psm/jobs",
        json={
            "code": "J-1",
            "process_family": "DYE",
            "required_minutes": "60",
            "eligible_machine_ids": [machine["id"]],
            "status": "PROPOSED",
        },
    )
    assert r.status_code == 201
    r = authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": scenario["id"]})
    assert r.status_code == 200

    r = authed.get(f"/api/v1/planning/psm/scenarios/{scenario['id']}/narrate")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"].startswith("[GEMINI]")

    # Verify the call shape: model + schema + key facts in prompt
    call = next(c for c in fake.calls if c["kind"] == "json")
    assert call["model"] == "gemini-2.5-flash"
    assert "summary" in call["schema"]["properties"]
    assert "SC-NARR" in call["prompt"]


def test_psm_narrate_falls_back_when_gemini_raises(authed):
    class Boom:
        def generate_text(self, **kw):
            raise RuntimeError("gemini down")

        def generate_json(self, **kw):
            raise RuntimeError("gemini down")

        def embed(self, **kw):
            raise RuntimeError("gemini down")

    genai_client.set_client_override(Boom())

    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "GEM-FB", "name": "Gem FB", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "GEM-FB-P1", "name": "P", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={"plant_id": plant["id"], "code": "WC-FB", "name": "WC", "process_family": "DYE"},
    )
    wc = r.json()
    r = authed.post(
        "/api/v1/planning/psm/machines",
        json={
            "code": "M-FB",
            "name": "M",
            "work_center_id": wc["id"],
            "eligible_process_families": ["DYE"],
        },
    )
    machine = r.json()
    r = authed.post(
        "/api/v1/planning/psm/scenarios",
        json={"code": "SC-FB", "name": "FB", "status": "DRAFT"},
    )
    scenario = r.json()
    authed.post(
        "/api/v1/planning/psm/jobs",
        json={
            "code": "J-FB",
            "process_family": "DYE",
            "required_minutes": "30",
            "eligible_machine_ids": [machine["id"]],
        },
    )
    authed.post("/api/v1/planning/psm/optimize", json={"scenario_id": scenario["id"]})

    r = authed.get(f"/api/v1/planning/psm/scenarios/{scenario['id']}/narrate")
    body = r.json()
    # Fallback uses the deterministic template — starts with "Scenario "
    assert body["summary"].startswith("Scenario SC-FB:")


def test_extract_so_returns_structured_lines(authed):
    fake = genai_client.FakeGenaiClient(
        json_responses=[
            {
                "customer_code": "BB",
                "po_reference": "PO-7777",
                "requested_delivery": "2026-06-15",
                "lines": [
                    {
                        "customer_article": "BB-FB-180",
                        "qty": 1000,
                        "uom_code": "M",
                        "requested_delivery": "2026-06-15",
                    }
                ],
            }
        ]
    )
    genai_client.set_client_override(fake)

    r = authed.post(
        "/api/v1/ai/extract-so",
        json={
            "text": "Hi please ship 1000m of BB-FB-180 by Jun 15. PO #PO-7777",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True
    assert body["customer_code"] == "BB"
    assert body["po_reference"] == "PO-7777"
    assert len(body["lines"]) == 1
    assert body["lines"][0]["customer_article"] == "BB-FB-180"
    assert body["lines"][0]["qty"] == 1000

    call = next(c for c in fake.calls if c["kind"] == "json")
    assert call["model"] == "gemini-2.5-pro"


def test_extract_so_returns_unavailable_without_gemini():
    """No override + no API key = ``available=False``. Test calls the
    helper directly so we don't need an authed client."""
    genai_client.set_client_override(None)
    from app.genai import extract as genai_extract

    parsed = genai_extract.parse_so_text("ship 100m fabric next monday")
    assert parsed is None


def test_embed_uses_gemini_when_override_set(authed):
    fake = genai_client.FakeGenaiClient(embedding_dim=768)
    genai_client.set_client_override(fake)

    r = authed.post(
        "/api/v1/ai/document-sources",
        json={"code": "GEM-DOC", "title": "Gemini doc", "kind": "MANUAL"},
    )
    src = r.json()
    r = authed.post(
        "/api/v1/ai/document-chunks",
        json={"document_source_id": src["id"], "sequence": 1, "text": "hello world"},
    )
    assert r.status_code == 201

    embed_calls = [c for c in fake.calls if c["kind"] == "embed"]
    # One call for ingest, possibly more if the system embeds elsewhere.
    assert len(embed_calls) >= 1
    assert embed_calls[0]["model"] == "text-embedding-004"


def test_embed_falls_back_when_no_gemini(authed):
    """Without override and without API key, ai.search uses the
    deterministic stub — same vector space the existing chunks were
    ingested in. Verifying via the search endpoint."""
    genai_client.set_client_override(None)

    r = authed.post(
        "/api/v1/ai/document-sources",
        json={"code": "STUB-DOC", "title": "Stub", "kind": "MANUAL"},
    )
    src = r.json()
    r = authed.post(
        "/api/v1/ai/document-chunks",
        json={"document_source_id": src["id"], "sequence": 1, "text": "stub fallback"},
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/ai/search",
        json={"query": "stub fallback", "top_k": 1},
    )
    body = r.json()
    assert body["hits"]
    # Same exact text → score very close to 1
    assert body["hits"][0]["score"] > 0.99
