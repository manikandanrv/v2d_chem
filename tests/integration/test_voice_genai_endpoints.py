"""Phase MMI-VOICE4 — voice genai-config + grounding-items endpoints.

The mobile voice screen calls Gemini directly: it pulls the server's
key/model from ``/inventory/voice/genai-config`` and the tenant's item
catalogue from ``/inventory/voice/items`` for grounding.
"""

from __future__ import annotations


def test_genai_config_reports_model_and_key_flag(authed, monkeypatch):
    monkeypatch.setenv("V2DTEX_GEMINI_API_KEY", "test-key-123")
    monkeypatch.setenv("V2DTEX_VOICE_GEMINI_MODEL", "gemini-3.1-flash-lite")
    r = authed.get("/api/v1/inventory/voice/genai-config")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["configured"] is True
    assert body["api_key"] == "test-key-123"
    assert body["model"] == "gemini-3.1-flash-lite"


def test_genai_config_unconfigured_omits_key(authed, monkeypatch):
    # Empty env var overrides any key in .env (pydantic precedence),
    # simulating a server with no key configured.
    monkeypatch.setenv("V2DTEX_GEMINI_API_KEY", "")
    monkeypatch.setenv("V2DTEX_VOICE_GEMINI_MODEL", "")
    r = authed.get("/api/v1/inventory/voice/genai-config")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["configured"] is False
    assert body["api_key"] is None
    # Falls back to the default model id even with no key.
    assert body["model"] == "gemini-3.1-flash-lite"


def test_voice_items_returns_grounding_shape(authed):
    """Endpoint responds with a list; each row carries exactly the
    grounding keys the mobile parser needs."""
    r = authed.get("/api/v1/inventory/voice/items")
    assert r.status_code == 200, r.text
    items = r.json()
    assert isinstance(items, list)
    for row in items:
        assert set(row) == {"variant_id", "code", "name", "uom_code"}


def test_voice_grounding_bundles_items_and_stores(authed):
    """The multi-order parser pulls items + stores in one call."""
    r = authed.get("/api/v1/inventory/voice/grounding")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"items", "stores", "cost_centres"}
    assert isinstance(body["items"], list)
    assert isinstance(body["stores"], list)
    assert isinstance(body["cost_centres"], list)
    for it in body["items"]:
        assert set(it) == {"variant_id", "code", "name", "uom_code"}
    for st in body["stores"]:
        assert set(st) == {"location_id", "code", "name", "kind"}
    for cc in body["cost_centres"]:
        assert set(cc) == {"code", "name"}
