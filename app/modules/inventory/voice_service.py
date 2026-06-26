"""Phase MMI-H + MMI-VOICE2 — voice-transcript parser (rule-based, EN + TA).

Maps a natural-language phrase the operator speaks (Tamil or
English) to a proposed ``scan_service`` action + parameters. Pure
rule grammar — no LLM call this phase — but with three additions
over the original implementation:

  1. **Token normalization.** A pre-pass collapses verb / noun
     synonyms (Tamil verbs map to canonical English verbs; item /
     material / ingredient / recipe / பொருள் / உணவு all collapse
     to a single noun position) so the grammar only has to match
     one shape.

  2. **Defaults injection.** Callers can pass a ``defaults`` dict
     (``location_code`` / ``lot_code`` / ``warehouse_code``). If
     the transcript omits any of these the parser fills them in,
     so an operator who set up a single-plant single-warehouse
     single-lot kitchen never has to say them out loud.

  3. **``issue_to_kitchen``** — a new action that fires when the
     transcript says "issue N <dish>" (with or without "to
     kitchen"). The executor side explodes the dish's default
     BoM and issues each component from the default source
     location.

The parser never raises. Bad input → ``action=None`` + ``error``.
``needs`` lists any required field that ended up empty even after
defaults injection so the UI knows what to prompt for.
"""

from __future__ import annotations

import re


# ---------------------------------------------------------------------------
# Synonym tables — verbs + nouns + UoM aliases. Tamil entries are
# the most common spoken forms; the STT layer can romanise these
# (e.g. "vanga" instead of "வாங்க") so we accept both transliterated
# and Tamil-script variants.
# ---------------------------------------------------------------------------

_VERB_SYNONYMS: dict[str, str] = {
    # ── receive ──
    "receive": "receive", "received": "receive",
    "inward": "receive", "got": "receive", "take": "receive",
    # Tamil (script + common transliterations)
    "வாங்கு": "receive", "வாங்க": "receive", "வாங்கினேன்": "receive",
    "பெறு": "receive", "பெற்றேன்": "receive",
    "vaangu": "receive", "vanga": "receive", "vangu": "receive",
    "peru": "receive",

    # ── issue ──
    "issue": "issue", "issued": "issue", "give": "issue",
    "dispatch": "issue", "send": "issue",
    # Tamil
    "கொடு": "issue", "கொடுக்க": "issue", "கொடுத்தேன்": "issue",
    "அனுப்பு": "issue", "அனுப்பினேன்": "issue",
    "kodu": "issue", "kodukka": "issue", "anuppu": "issue",

    # ── count ──
    "count": "count", "counted": "count", "physical": "count",
    "எண்ணு": "count", "ennu": "count",
}

# Noun synonyms that sit between qty + variant — collapsed to ``of``.
# "100 kg of rice" / "100 kg rice item" / "100 kg ingredient rice" /
# "100 kg பொருள் rice" all → "100 kg of rice" before regex match.
_NOUN_SYNONYMS: set[str] = {
    "of", "item", "items", "material", "materials",
    "ingredient", "ingredients", "recipe", "product", "stock",
    # Tamil
    "பொருள்", "பொருட்கள்",
    "பண்டம்", "பண்டங்கள்",
    "poruļ", "porul", "porulgal",
}

# Dish / meal nouns — these are functionally an implicit ``PCS`` UoM
# *and* a BoM-explode hint. "issue 100 meals DISH_IDLI" becomes
# "issue 100 PCS of DISH_IDLI" + ``to_kitchen=True``.
_DISH_NOUNS: set[str] = {
    "meal", "meals", "dish", "dishes",
    "உணவு", "உணவுகள்", "உணவுப்பொருள்",
    "unavu", "unavugal",
}

# Filler words that may dangle at the end of the transcript after
# kitchen-marker removal (e.g. "issue 5 kg of rice to kitchen" →
# "issue 5 KG of rice to" after the marker drops). Trim them
# rather than relax the ``$`` end anchor.
_TRAILING_FILLERS: set[str] = {
    "to", "at", "into", "for", "from", "in", "and", "the",
}

# UoM aliases — STT often delivers "kgs" / "kilo" / "kilos" /
# Tamil "கிலோ" — normalize to the canonical code expected by the
# downstream UoM lookup.
_UOM_ALIASES: dict[str, str] = {
    "kg": "KG", "kgs": "KG", "kilo": "KG", "kilos": "KG",
    "kilogram": "KG", "kilograms": "KG", "கிலோ": "KG",
    "g": "G", "gram": "G", "grams": "G", "கிராம்": "G",
    "l": "L", "ltr": "L", "liter": "L", "litre": "L",
    "liters": "L", "litres": "L", "லிட்டர்": "L",
    "ml": "ML", "millilitre": "ML",
    "pc": "PCS", "pcs": "PCS", "piece": "PCS", "pieces": "PCS",
    "nos": "PCS", "no": "PCS",
    "bunch": "BUNCH", "bunches": "BUNCH",
    "m": "M", "meter": "M", "metre": "M", "meters": "M",
}

# Kitchen-destination markers — when present after an "issue" verb,
# we flag the action as ``issue_to_kitchen`` (BoM-explode path).
_KITCHEN_MARKERS: set[str] = {
    "kitchen", "cook", "cooking", "prepare", "preparation",
    # Tamil
    "சமையல்", "சமையலுக்கு", "சமைக்க", "அடுப்பு",
    "samayal", "samaikka",
}


# ---------------------------------------------------------------------------
# Token normalization
# ---------------------------------------------------------------------------


def _tokenize(text: str) -> list[str]:
    # Keep Tamil + Latin word chars; split on whitespace + comma /
    # semicolon / exclamation / question mark. Crucially we do NOT
    # split on ``.`` — that would shred decimal qtys ("120.50") and
    # dotted variant codes ("FG.SHIRT.v1").
    return [t for t in re.split(r"[\s,;!?]+", text.strip()) if t]


def _normalize(transcript: str) -> tuple[str, dict[str, bool]]:
    """Normalize the transcript into the canonical English grammar
    the regex layer expects. Returns ``(rewritten, flags)``.

    Three transformations matter:

      1. **Verb extraction.** Find any verb token (English or
         Tamil) and prepend the canonical English verb to the
         output. Tamil is verb-final ("100 கிலோ rice வாங்கு")
         while the grammar is verb-first, so we splice it.
      2. **Synonym collapse.** Item / material / ingredient /
         பொருள் etc → ``of``. Meal / dish / உணவு → ``PCS of`` +
         set ``to_kitchen`` (the BoM-explode hint). UoM aliases
         (kg / kgs / கிலோ / …) → canonical code.
      3. **Trailing-filler trim.** Drop stray ``to / at / into /
         for / from`` left at the end after a kitchen marker
         (e.g. "rice to kitchen" → marker drops "kitchen", then
         we drop the trailing "to" so ``$`` still anchors).
    """
    flags = {"to_kitchen": False}
    tokens = _tokenize(transcript)

    # Pre-pass: strip kitchen markers anywhere (record the flag) and
    # standalone trailing fillers ("...to kitchen" → tokens end at
    # the noun). This has to run BEFORE verb-position detection or
    # the Tamil verb-final probe will miss "kodu to kitchen" — it
    # sees ``kitchen`` as the tail, not ``kodu``.
    pre: list[str] = []
    for tok in tokens:
        if tok.lower() in _KITCHEN_MARKERS:
            flags["to_kitchen"] = True
            continue
        pre.append(tok)
    while pre and pre[-1].lower() in _TRAILING_FILLERS:
        pre.pop()
    tokens = pre

    # Verb detection is *position-sensitive*: only the first or the
    # last token is checked. Without this, words like "DISPATCH" (a
    # plausible location code) get eaten whenever they appear in
    # the middle of the sentence because "dispatch" happens to be a
    # synonym for "issue". The verb sits at one end of the sentence
    # in both English (first) and Tamil (last) — anywhere else, the
    # operator means a different thing.
    verb: str | None = None
    if tokens:
        head, tail = tokens[0].lower(), tokens[-1].lower()
        if head in _VERB_SYNONYMS:
            verb = _VERB_SYNONYMS[head]
            tokens = tokens[1:]
        elif tail in _VERB_SYNONYMS:
            verb = _VERB_SYNONYMS[tail]
            tokens = tokens[:-1]

    out: list[str] = []
    for tok in tokens:
        low = tok.lower()
        if low in _DISH_NOUNS:
            # Dish noun ⇒ implicit PCS UoM + kitchen hint.
            flags["to_kitchen"] = True
            out.append("PCS")
            out.append("of")
            continue
        if low in _NOUN_SYNONYMS:
            if out and out[-1].lower() != "of":
                out.append("of")
            continue
        if low in _UOM_ALIASES:
            out.append(_UOM_ALIASES[low])
            continue
        out.append(tok)

    if verb is not None:
        out.insert(0, verb)
    return " ".join(out), flags


# ---------------------------------------------------------------------------
# Grammar
# ---------------------------------------------------------------------------

# After normalization the input has canonical English verbs + UoM
# codes + an "of" noun position. The grammar below is permissive
# about whether the operator says "at/to/into <location>" — if
# missing we fall back to the defaults injection step.

_QTY = r"(?P<qty>\d+(?:\.\d+)?)"
_UOM = r"(?P<uom>[A-Z][A-Z0-9]{0,9})"
_VAR = r"(?P<variant>[A-Za-z0-9][A-Za-z0-9_\-\.]*)"
_LOC = r"(?P<location>[A-Za-z0-9][A-Za-z0-9_\-\.]*)"
_LOT = r"(?P<lot>[A-Za-z0-9][A-Za-z0-9_\-\.]*)"

# ``of`` is optional throughout — operators speak it sometimes and
# skip it other times ("100 KG rice" vs "100 KG of rice"), and
# Tamil verb-final phrases ("100 கிலோ rice வாங்கு") naturally
# don't contain "of" at all.

_RECEIVE = re.compile(
    rf"^receive {_QTY} {_UOM}(?: of)? {_VAR}"
    rf"(?: (?:at|to|into) {_LOC})?"
    rf"(?: lot {_LOT})?"
    rf"(?: (?:for|at|@) (?P<cost>\d+(?:\.\d+)?))?$",
    re.IGNORECASE,
)

_ISSUE_MR = re.compile(
    rf"^issue {_QTY} {_UOM}(?: of {_VAR})? (?:for|from|against) "
    rf"(?:request|mr|req) (?P<mr>[A-Za-z0-9][A-Za-z0-9_\-\.]*) "
    rf"line (?P<line>\d+)(?: from lot {_LOT})?$",
    re.IGNORECASE,
)

# Simple issue — "issue 100 kg rice" (no MR mentioned). Routes to
# ``issue_to_kitchen`` if to_kitchen flag set; otherwise needs a
# material-request number and will land in ``needs``.
_ISSUE_SIMPLE = re.compile(
    rf"^issue {_QTY} {_UOM}(?: of)? {_VAR}"
    rf"(?: from {_LOC})?(?: lot {_LOT})?$",
    re.IGNORECASE,
)

_COUNT = re.compile(
    rf"^count {_QTY} {_UOM}(?: of)? {_VAR} (?:at|in) {_LOC} "
    rf"(?:for|against) (?:count |sc )?(?P<sc>[A-Za-z0-9][A-Za-z0-9_\-\.]*)$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def parse(
    transcript: str,
    *,
    locale: str | None = None,
    defaults: dict | None = None,
) -> dict:
    """Returns the dict shape of ``VoiceProposedAction``. ``defaults``
    is a dict of ``{"location_code": "...", "lot_code": "...",
    "warehouse_code": "..."}`` that fills in fields the transcript
    omitted. ``locale`` is advisory — Tamil tokens are recognised
    unconditionally.

    Always safe to call — bad input → ``action=None`` with an error
    message in ``error``. Never raises."""
    raw = transcript
    defaults = defaults or {}
    norm, flags = _normalize(transcript)

    # ── RECEIVE ──────────────────────────────────────────────────
    m = _RECEIVE.match(norm)
    if m:
        params: dict = {
            "variant_code": m.group("variant"),
            "qty": m.group("qty"),
            "primary_uom_code": m.group("uom"),
        }
        params["location_code"] = (
            m.group("location") or defaults.get("location_code")
        )
        if m.group("lot"):
            params["lot_code"] = m.group("lot")
        elif defaults.get("lot_code"):
            params["lot_code"] = defaults["lot_code"]
        if m.group("cost"):
            params["unit_cost"] = m.group("cost")
        needs = [
            k for k in ("location_code", "variant_code", "qty", "primary_uom_code")
            if not params.get(k)
        ]
        return _ok(raw, "receive", params, needs, defaults)

    # ── ISSUE against a material request ─────────────────────────
    m = _ISSUE_MR.match(norm)
    if m:
        params = {
            "material_request_number": m.group("mr"),
            "line_no": int(m.group("line")),
            "qty": m.group("qty"),
        }
        if m.group("lot"):
            params["lot_code"] = m.group("lot")
        elif defaults.get("lot_code"):
            params["lot_code"] = defaults["lot_code"]
        return _ok(raw, "issue", params, [], defaults)

    # ── ISSUE simple → routes to issue_to_kitchen if marker fired
    #    (e.g. "issue 5 kg of rice to kitchen") or stays as a soft
    #    issue suggestion the UI can complete with an MR. ─────────
    m = _ISSUE_SIMPLE.match(norm)
    if m:
        params = {
            "variant_code": m.group("variant"),
            "qty": m.group("qty"),
            "primary_uom_code": m.group("uom"),
        }
        params["location_code"] = (
            m.group("location") or defaults.get("location_code")
        )
        if m.group("lot"):
            params["lot_code"] = m.group("lot")
        elif defaults.get("lot_code"):
            params["lot_code"] = defaults["lot_code"]
        if flags["to_kitchen"]:
            params["destination_code"] = defaults.get("destination_code", "KITCHEN")
            return _ok(raw, "issue_to_kitchen", params, [], defaults)
        # No kitchen marker — surface that the operator forgot to
        # say "to kitchen" or didn't supply an MR.
        return _partial(
            raw, "issue", ["material_request_number", "line_no"],
            "Heard ISSUE but no material request — say 'for request MR-001 line 1', "
            "or add 'to kitchen' for a kitchen issue.",
        )

    # ── COUNT ────────────────────────────────────────────────────
    m = _COUNT.match(norm)
    if m:
        params = {
            "stock_count_number": m.group("sc"),
            "location_code": m.group("location"),
            "variant_code": m.group("variant"),
            "counted_qty": m.group("qty"),
            "primary_uom_code": m.group("uom"),
        }
        return _ok(raw, "count", params, [], defaults)

    # ── Soft fallbacks — verb recognised, body not ───────────────
    first = (norm.split(" ", 1)[0] if norm else "").lower()
    if first == "receive":
        return _partial(
            raw, "receive",
            ["variant_code", "qty", "primary_uom_code"],
            "Heard RECEIVE but couldn't read the qty / UoM / item.",
        )
    if first == "issue":
        return _partial(
            raw, "issue",
            ["variant_code", "qty", "primary_uom_code"],
            "Heard ISSUE but couldn't read the qty / UoM / item.",
        )
    if first == "count":
        return _partial(
            raw, "count",
            ["variant_code", "counted_qty", "primary_uom_code", "stock_count_number"],
            "Heard COUNT but couldn't read the rest.",
        )

    return {
        "transcript": raw, "action": None,
        "confidence": 0.0, "parameters": {}, "needs": [],
        "error": (
            "Couldn't recognise the phrase. Try: "
            "'receive 30 kg of YRN-30s at BIN-A' or "
            "'issue 5 kg of rice to kitchen' (Tamil works too: "
            "'5 கிலோ rice வாங்கு'). Locale hint: "
            f"{locale!r}." if locale else
            "Couldn't recognise the phrase. Try: "
            "'receive 30 kg of YRN-30s at BIN-A' or "
            "'issue 5 kg of rice to kitchen' (Tamil works too: "
            "'5 கிலோ rice வாங்கு')."
        ),
        "defaults_applied": _used(defaults, []),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ok(raw: str, action: str, params: dict, needs: list[str],
        defaults: dict) -> dict:
    return {
        "transcript": raw, "action": action,
        "confidence": 0.85 if not needs else 0.6,
        "parameters": params, "needs": needs, "error": None,
        "defaults_applied": _used(defaults, list(params.keys())),
    }


def _partial(raw: str, action: str, needs: list[str], msg: str) -> dict:
    return {
        "transcript": raw, "action": action,
        "confidence": 0.3, "parameters": {},
        "needs": needs, "error": msg,
        "defaults_applied": {},
    }


def _used(defaults: dict, applied_keys: list[str]) -> dict:
    """Return only the defaults that ended up in the parameter set
    so the UI can show 'location: BIN-A (default)'."""
    return {k: v for k, v in defaults.items() if k in applied_keys}
