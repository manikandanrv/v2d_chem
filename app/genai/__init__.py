"""Phase 2j: GenAI runtime.

Single seam for every LLM/GenAI call in the project. The rest of the
codebase imports from ``app.genai.{narrate, extract, embed}``; those
modules in turn use ``app.genai.client.get_client()`` so tests can
swap a fake client.

Heavy dep (``google-genai``) is in the optional ``[genai]`` install
group. Without it, every callable falls back to a deterministic stub
(documented per-function) so the rest of the system keeps working —
``narrate`` returns the existing template summary, ``extract`` returns
``None``, ``embed`` returns the shake_128 stub vector.
"""

from app.genai import client, embed, extract, narrate  # noqa: F401
