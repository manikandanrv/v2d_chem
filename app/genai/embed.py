"""Embedding helper. Uses Gemini's ``text-embedding-004`` (768-dim)
when available; falls back to the deterministic shake_128 stub from
``ai.service.embed`` otherwise.

The fallback keeps existing rows queryable even on a tenant that
hasn't configured Gemini — same vector space they were ingested in.
"""

from __future__ import annotations

from app.genai import client as genai_client


GEMINI_EMBED_MODEL = "text-embedding-004"
EMBEDDING_DIM = 768


def embed_one(text: str) -> list[float]:
    """Single-text helper. Returns a 768-dim vector."""
    client = genai_client.get_client()
    if client is None:
        # Fall back to the deterministic stub the rest of the system
        # already understands.
        from app.modules.ai import service as ai_service

        return ai_service.embed(text)
    try:
        vecs = client.embed(model=GEMINI_EMBED_MODEL, texts=[text])
    except Exception:
        from app.modules.ai import service as ai_service

        return ai_service.embed(text)
    if not vecs or not vecs[0]:
        from app.modules.ai import service as ai_service

        return ai_service.embed(text)
    vec = vecs[0]
    if len(vec) != EMBEDDING_DIM:
        # Pad / truncate so DB storage stays stable.
        if len(vec) < EMBEDDING_DIM:
            vec = list(vec) + [0.0] * (EMBEDDING_DIM - len(vec))
        else:
            vec = list(vec[:EMBEDDING_DIM])
    return list(vec)


def embed_batch(texts: list[str]) -> list[list[float]]:
    return [embed_one(t) for t in texts]
