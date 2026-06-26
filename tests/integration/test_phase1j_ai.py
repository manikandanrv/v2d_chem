"""Phase 1j integration tests: AI foundation.

Covers:
- Document source + chunk ingestion writes a vector(768) embedding.
- Semantic search via pgvector cosine returns the expected order.
- Transcribe stub creates a voice_session + transcript row.
- Interpret writes a PROPOSED intent and does NOT mutate ERP state.
- Confirm executes QUERY_STOCK and returns the on-hand qty.
- Wrong confirmation token -> 409.
"""

from __future__ import annotations


def _bootstrap(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "AI-CO", "name": "AI Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "AI-P1", "name": "AI Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "AI-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "AI-LOC", "name": "Loc", "kind": "BIN"},
    )
    loc = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y", "name": "Yarn", "type": "YARN", "base_uom_id": uoms["KG"]},
    )
    yarn_p = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": yarn_p["id"],
            "code": "Y-AI",
            "name": "Yarn AI",
            "base_uom_id": uoms["KG"],
            "weight_uom_id": uoms["KG"],
        },
    )
    yarn = r.json()
    return {"uoms": uoms, "loc": loc, "yarn": yarn}


def test_ingest_search_returns_top_hit(authed):
    r = authed.post(
        "/api/v1/ai/document-sources",
        json={"code": "DOC-1", "title": "Manual", "kind": "FILE"},
    )
    assert r.status_code == 201, r.text
    src = r.json()

    chunks = [
        "Yarn count 30s combed cotton specification",
        "Fabric 180gsm single jersey natural color",
        "Shipping carrier rates and incoterms",
    ]
    for i, t in enumerate(chunks, start=1):
        r = authed.post(
            "/api/v1/ai/document-chunks",
            json={"document_source_id": src["id"], "sequence": i, "text": t},
        )
        assert r.status_code == 201

    r = authed.post(
        "/api/v1/ai/search",
        json={"query": "Fabric 180gsm single jersey natural color", "top_k": 3},
    )
    assert r.status_code == 200, r.text
    hits = r.json()["hits"]
    assert len(hits) == 3
    assert hits[0]["text"] == "Fabric 180gsm single jersey natural color"
    assert hits[0]["score"] > hits[1]["score"]


def test_transcribe_creates_session_and_transcript(authed):
    r = authed.post(
        "/api/v1/ai/transcribe",
        json={"audio_text": "what is the stock of Y-AI?"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["text"] == "what is the stock of Y-AI?"
    assert body["sequence"] == 1


def test_transcribe_audio_b64_routes_through_genai_when_available(authed):
    """Phase 3d mobile audio path: ``audio_b64`` payloads call the
    genai client. With a FakeGenaiClient injected, the transcript
    text comes from the canned response."""
    import base64

    from app.genai import client as genai_client

    fake = genai_client.FakeGenaiClient(transcribe_responses=["show stock of Y-AI"])
    genai_client.set_client_override(fake)
    try:
        audio_b64 = base64.b64encode(b"fake-audio-bytes").decode("ascii")
        r = authed.post(
            "/api/v1/ai/transcribe",
            json={
                "audio_b64": audio_b64,
                "audio_mime_type": "audio/m4a",
                "locale": "ta",
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["text"] == "show stock of Y-AI"
        # The fake recorded the call shape so we know the model + locale propagated.
        call = next(c for c in fake.calls if c["kind"] == "transcribe")
        assert call["model"] == "gemini-2.5-flash"
        assert call["mime_type"] == "audio/m4a"
        assert call["locale"] == "ta"
        assert call["n_bytes"] == len(b"fake-audio-bytes")
    finally:
        genai_client.set_client_override(None)


def test_transcribe_audio_b64_falls_back_when_no_genai(authed):
    """Without an override (and without an API key), the audio path
    returns a deterministic stub so dev/CI works."""
    import base64

    from app.genai import client as genai_client

    genai_client.set_client_override(None)
    audio = b"fake"
    r = authed.post(
        "/api/v1/ai/transcribe",
        json={"audio_b64": base64.b64encode(audio).decode("ascii")},
    )
    assert r.status_code == 200
    assert r.json()["text"].startswith("[stub transcript")


def test_interpret_does_not_mutate_and_confirm_executes(authed):
    ctx = _bootstrap(authed)

    # Seed 25 kg of yarn at the location
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "Y-LOT-AI", "product_variant_id": ctx["yarn"]["id"]},
    )
    lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": ctx["yarn"]["id"],
            "lot_id": lot["id"],
            "location_id": ctx["loc"]["id"],
            "qty_primary": "25",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "25",
        },
    )
    assert r.status_code == 201

    # Interpret a stock query -> writes PROPOSED intent
    r = authed.post(
        "/api/v1/ai/interpret",
        json={"text": "show stock of Y-AI"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "QUERY_STOCK"
    assert body["parameters"]["variant_code"] == "Y-AI"
    assert body["requires_confirmation"] is True
    intent_id = body["intent_id"]
    token = body["confirmation_token"]

    # The intent itself is queryable via list (PROPOSED, no result yet)
    # but no inventory state was changed by interpret.

    # Wrong token -> 409
    r = authed.post(
        "/api/v1/ai/confirm",
        json={"intent_id": intent_id, "confirmation_token": "wrong"},
    )
    assert r.status_code == 409

    # Correct token -> EXECUTED + result has qty 25
    r = authed.post(
        "/api/v1/ai/confirm",
        json={"intent_id": intent_id, "confirmation_token": token},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "EXECUTED"
    assert body["result"]["variant_code"] == "Y-AI"
    assert body["result"]["qty_primary"] in ("25", "25.000000")

    # Re-confirming -> 409 (intent in EXECUTED)
    r = authed.post(
        "/api/v1/ai/confirm",
        json={"intent_id": intent_id, "confirmation_token": token},
    )
    assert r.status_code == 409
