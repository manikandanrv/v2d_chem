"""Phase MMI-BIZTYPE — opinionated demo-catalogue registry.

A *demo catalogue* is a packaged set of items + BoMs + recipes for a
specific vertical/cuisine (e.g. ``south_indian`` for a tiffin
centre / hostel canteen). Catalogues are **opt-in** — they don't
fire on tenant create unless the operator explicitly asks. The
business-type framework (categories, UoMs, enums) seeds
unconditionally; the catalogue is the *opinionated* layer.

Add a new catalogue by registering a ``(name → seeder)`` here.
Every seeder takes ``tenant_code`` and returns a status dict. The
seeder MUST be idempotent — re-runs are how the platform supports
"upgrade to a newer revision of the catalogue" without manual
diffs.
"""

from __future__ import annotations

from typing import Callable


class DemoCatalogError(ValueError):
    """Unknown catalogue name or seeding failure."""


def _seed_south_indian(*, tenant_code: str) -> dict:
    # Lazy import — pulls in scripts.* which depend on the bootstrap
    # stack; we don't want this on the import-time path of
    # platform_service (request latency).
    from scripts.seed_kitchen_south_indian import seed
    return seed(tenant_code=tenant_code)


# Registry — keep keys lowercase + hyphenless so they round-trip
# cleanly through CSV CLI args and JSON request bodies.
_CATALOGS: dict[str, Callable[..., dict]] = {
    "south_indian": _seed_south_indian,
}


# Human-readable metadata for the web picker. Keep this co-located
# with the registry so adding a catalogue is one edit.
CATALOG_META: dict[str, dict] = {
    "south_indian": {
        "label": "South Indian (tiffin + lunch meals)",
        "description": (
            "Pre-populates 37 ingredients, 10 dishes (Idli, Medu Vada, "
            "Ghee Masala Dosa, Ghee Pongal, Rava Kichadi + 4 "
            "accompaniments + the South Indian Lunch Meals thali), "
            "6 BoMs scaled for 100 pax with a 10 % wastage buffer, "
            "and 6 placeholder COOKING recipes."
        ),
        "required_business_type": "kitchen",
    },
}


def list_catalogs() -> list[dict]:
    """Return the catalog catalogue (sic) for web/mobile pickers."""
    return [
        {"name": k, **CATALOG_META.get(k, {})}
        for k in _CATALOGS
    ]


def is_known(name: str) -> bool:
    return name in _CATALOGS


def seed(name: str, *, tenant_code: str) -> dict:
    """Run a named demo-catalogue seeder against ``tenant_code``.
    Raises ``DemoCatalogError`` for unknown names."""
    fn = _CATALOGS.get(name)
    if fn is None:
        raise DemoCatalogError(
            f"unknown demo catalogue {name!r} — available: "
            f"{sorted(_CATALOGS)}"
        )
    return fn(tenant_code=tenant_code)


def seed_many(names: list[str] | None, *, tenant_code: str) -> dict:
    """Run several catalogues in order; returns ``{name: result}``.
    Empty / None ⇒ no-op (returns ``{}``)."""
    out: dict[str, dict] = {}
    for n in names or []:
        out[n] = seed(n, tenant_code=tenant_code)
    return out
