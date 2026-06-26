"""Gemini client + injection seam.

Tests swap ``_client_override`` to inject a ``FakeGenaiClient`` that
captures prompts and returns canned responses. Production reads
``V2DTEX_GEMINI_API_KEY`` and instantiates the real ``google-genai``
client lazily on first call so module import never blocks.

Models used across the project:
- ``gemini-2.5-flash`` — narration, intent classification, voice→
  command (cheap + fast, 1M token context).
- ``gemini-2.5-pro`` — spec/order extraction, complex parsing,
  defect-image analysis (smarter, vision-capable).
- ``text-embedding-004`` — ``ai.document_chunk.embedding``.
"""

from __future__ import annotations

import os
from threading import Lock
from typing import Any, Protocol


class GenaiClientLike(Protocol):
    """Subset of the ``google.genai.Client`` interface we depend on."""

    def generate_text(self, *, model: str, prompt: str, **kwargs: Any) -> str: ...

    def generate_json(self, *, model: str, prompt: str, schema: dict, **kwargs: Any) -> dict: ...

    def generate_json_from_image(
        self,
        *,
        model: str,
        prompt: str,
        schema: dict,
        image_bytes: bytes,
        mime_type: str,
        **kwargs: Any,
    ) -> dict: ...

    def embed(self, *, model: str, texts: list[str]) -> list[list[float]]: ...

    def transcribe(
        self,
        *,
        model: str,
        audio_bytes: bytes,
        mime_type: str,
        locale: str | None = None,
    ) -> str: ...


_client_override: GenaiClientLike | None = None
_real_client: GenaiClientLike | None = None
_lock = Lock()


def _api_key() -> str:
    """Resolve the Gemini API key the same way the rest of the app does.

    An exported ``V2DTEX_GEMINI_API_KEY`` wins; otherwise fall back to
    ``Settings`` which also loads ``.env`` (pydantic). Without this the
    server-side vision calls (GRN/invoice OCR) would see no key when the
    key lives only in ``.env`` — even though the voice key-vend endpoint,
    which reads ``Settings``, works fine."""
    key = os.environ.get("V2DTEX_GEMINI_API_KEY")
    if key:
        return key
    try:
        from app.config import Settings

        return (Settings().gemini_api_key or "").strip()
    except Exception:
        return ""


def set_client_override(client: GenaiClientLike | None) -> None:
    """Test hook: swap the active client. Pass ``None`` to clear and
    fall back to the real client."""
    global _client_override
    _client_override = client


def has_real_client() -> bool:
    """Production guard. ``False`` when the real Gemini client can't
    be instantiated (no API key, no SDK installed). Callers branch on
    this to decide between a real call and the deterministic stub."""
    if _client_override is not None:
        return True
    if not _api_key():
        return False
    try:
        import google.genai  # noqa: F401
    except ImportError:
        return False
    return True


class _RealGeminiClient:
    """Thin shim over ``google-genai``. Each call accepts a model id,
    a prompt, and optional kwargs. Returns the raw response text /
    structured JSON / embedding vectors per method.

    A real-world wrapper this thin keeps the substitution surface
    small; complex prompt chaining lives in the call sites
    (``narrate.compose``, ``extract.parse_so_text``, etc.) so it stays
    testable with fakes.
    """

    def __init__(self) -> None:
        from google import genai  # type: ignore

        self._sdk = genai.Client(api_key=_api_key())

    def generate_text(self, *, model: str, prompt: str, **_: Any) -> str:
        resp = self._sdk.models.generate_content(model=model, contents=prompt)
        return getattr(resp, "text", "") or ""

    def generate_json(self, *, model: str, prompt: str, schema: dict, **_: Any) -> dict:
        # Gemini structured-output: the SDK supports response_schema
        # via the `config` parameter. We build a dict response by
        # asking the model to return JSON and parsing.
        import json

        full_prompt = (
            prompt
            + "\n\nReturn JSON only matching this schema:\n"
            + json.dumps(schema, indent=2)
        )
        resp = self._sdk.models.generate_content(model=model, contents=full_prompt)
        text = getattr(resp, "text", "") or "{}"
        try:
            # Strip ```json fences if the model added them
            stripped = text.strip()
            if stripped.startswith("```"):
                stripped = stripped.split("```", 2)[1]
                if stripped.startswith("json"):
                    stripped = stripped[4:]
                stripped = stripped.rsplit("```", 1)[0]
            return json.loads(stripped or "{}")
        except json.JSONDecodeError:
            return {}

    def generate_json_from_image(
        self,
        *,
        model: str,
        prompt: str,
        schema: dict,
        image_bytes: bytes,
        mime_type: str,
        **_: Any,
    ) -> dict:
        """Vision variant of ``generate_json`` — pairs the prompt
        with an inline image part. Used by PO OCR (MMI-I) and
        defect-image analysis."""
        import json
        from google.genai import types  # type: ignore

        full_prompt = (
            prompt
            + "\n\nReturn JSON only matching this schema:\n"
            + json.dumps(schema, indent=2)
        )
        resp = self._sdk.models.generate_content(
            model=model,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                full_prompt,
            ],
        )
        text = getattr(resp, "text", "") or "{}"
        try:
            stripped = text.strip()
            if stripped.startswith("```"):
                stripped = stripped.split("```", 2)[1]
                if stripped.startswith("json"):
                    stripped = stripped[4:]
                stripped = stripped.rsplit("```", 1)[0]
            return json.loads(stripped or "{}")
        except json.JSONDecodeError:
            return {}

    def embed(self, *, model: str, texts: list[str]) -> list[list[float]]:
        # Gemini embeddings come back as a list of float arrays.
        out: list[list[float]] = []
        for t in texts:
            resp = self._sdk.models.embed_content(model=model, contents=t)
            vec = getattr(resp, "embeddings", None) or []
            if vec and hasattr(vec[0], "values"):
                out.append(list(vec[0].values))
            elif isinstance(vec, list) and vec and isinstance(vec[0], list):
                out.append(list(vec[0]))
            else:
                out.append([])
        return out

    def transcribe(
        self,
        *,
        model: str,
        audio_bytes: bytes,
        mime_type: str,
        locale: str | None = None,
    ) -> str:
        """Send raw audio bytes to Gemini and return the transcript.

        Implementation detail: ``google-genai`` accepts inline binary
        ``Part`` instances on the ``contents`` argument. We pair the
        audio with a short instruction so the model returns just the
        spoken text (no preamble).
        """
        from google.genai import types  # type: ignore

        instruction = (
            f"Transcribe the spoken text exactly. Respond with the words only, "
            f"no preamble or punctuation guesses. Locale hint: {locale or 'unknown'}."
        )
        resp = self._sdk.models.generate_content(
            model=model,
            contents=[
                types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                instruction,
            ],
        )
        return (getattr(resp, "text", "") or "").strip()


def get_client() -> GenaiClientLike | None:
    """Return the active client (override or real); ``None`` if the
    real one isn't usable. Callers branch on ``None`` to fall back to
    deterministic behaviour."""
    if _client_override is not None:
        return _client_override
    if not has_real_client():
        return None
    global _real_client
    with _lock:
        if _real_client is None:
            _real_client = _RealGeminiClient()
    return _real_client


# ---------------------------------------------------------------------------
# Test fake — used by tests to stub Gemini responses without an API key.
# ---------------------------------------------------------------------------


class FakeGenaiClient:
    """In-memory fake that captures prompts and returns canned replies.

    Tests build one with the canned responses they want, call
    ``set_client_override(fake)``, exercise the system, then assert
    against ``fake.calls``."""

    def __init__(
        self,
        *,
        text_responses: list[str] | None = None,
        json_responses: list[dict] | None = None,
        transcribe_responses: list[str] | None = None,
        json_image_responses: list[dict] | None = None,
        embedding_dim: int = 768,
    ) -> None:
        self.text_responses: list[str] = list(text_responses or [])
        self.json_responses: list[dict] = list(json_responses or [])
        self.transcribe_responses: list[str] = list(transcribe_responses or [])
        # MMI-I — separate queue for image-input calls so tests can
        # stage a PO-extraction response without colliding with text
        # JSON responses from other call sites.
        self.json_image_responses: list[dict] = list(json_image_responses or [])
        self.embedding_dim = embedding_dim
        self.calls: list[dict] = []

    def generate_text(self, *, model: str, prompt: str, **kwargs: Any) -> str:
        self.calls.append({"kind": "text", "model": model, "prompt": prompt, **kwargs})
        if not self.text_responses:
            return "(fake-empty)"
        return self.text_responses.pop(0)

    def generate_json(self, *, model: str, prompt: str, schema: dict, **kwargs: Any) -> dict:
        self.calls.append({"kind": "json", "model": model, "prompt": prompt, "schema": schema, **kwargs})
        if not self.json_responses:
            return {}
        return self.json_responses.pop(0)

    def generate_json_from_image(
        self,
        *,
        model: str,
        prompt: str,
        schema: dict,
        image_bytes: bytes,
        mime_type: str,
        **kwargs: Any,
    ) -> dict:
        self.calls.append({
            "kind": "json_image",
            "model": model,
            "prompt": prompt,
            "schema": schema,
            "mime_type": mime_type,
            "n_bytes": len(image_bytes),
            **kwargs,
        })
        if not self.json_image_responses:
            return {}
        return self.json_image_responses.pop(0)

    def embed(self, *, model: str, texts: list[str]) -> list[list[float]]:
        self.calls.append({"kind": "embed", "model": model, "n": len(texts)})
        # Deterministic vectors: zero-vector with first dim = hash%97/100
        # so distinct inputs produce distinct vectors (good enough for
        # an order-of-rank test).
        out: list[list[float]] = []
        for t in texts:
            vec = [0.0] * self.embedding_dim
            vec[0] = (abs(hash(t)) % 97) / 100.0
            out.append(vec)
        return out

    def transcribe(
        self,
        *,
        model: str,
        audio_bytes: bytes,
        mime_type: str,
        locale: str | None = None,
    ) -> str:
        self.calls.append({
            "kind": "transcribe",
            "model": model,
            "mime_type": mime_type,
            "locale": locale,
            "n_bytes": len(audio_bytes),
        })
        if not self.transcribe_responses:
            return "(fake-transcript)"
        return self.transcribe_responses.pop(0)
