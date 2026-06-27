"""Phase MMI-BIZTYPE — business/enterprise-type verticalization.

A tenant is created for one or more *business types*: a textile
mill, a fishnet/twine plant, a kitchen (restaurant / hostel /
canteen), or a mix. The selection is stored on
``tenant.settings["business_types"]`` (mirroring the
``licensed_suites`` precedent — no tenant-table migration).

This module is the single source of truth for:

  * the canonical **domain vocabulary**
    (``textile`` / ``fishnet`` / ``kitchen`` / ``common``) — the
    same lowercase values ``inventory.item_category.industry_domain``
    already uses;
  * which **item categories** a fresh tenant of a given business
    type gets seeded with;
  * resolving a tenant's effective domain set for the ``?domain=``
    list filters and the picker defaults.

Enforcement model (per product decision): **seed + tag only**.
Every category carries a domain; a tenant of a given business
type is *seeded* only the relevant categories (+ always
``common``), and lists expose a ``?domain=`` filter. Nothing is
hard-blocked at create time — an operator can still add an
off-domain row by hand if they really need to.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.inventory.models import ItemCategory


# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------

# ``common`` is implicit — every tenant gets it and it can't be
# deselected. The three below are what a tenant actually picks.
SELECTABLE_BUSINESS_TYPES: tuple[str, ...] = (
    "textile", "fishnet", "kitchen", "chemical",
)

# Full domain set including the always-on ``common`` bucket.
BUSINESS_DOMAINS: tuple[str, ...] = (
    "textile", "fishnet", "kitchen", "chemical", "common",
)

# Human labels for the web/mobile pickers + the catalog endpoint.
BUSINESS_TYPE_LABELS: dict[str, str] = {
    "textile": "Textile Manufacturing",
    "fishnet": "Fishnet / Twine Manufacturing",
    "kitchen": "Kitchen (Restaurant / Hostel / Canteen)",
    "chemical": "Specialty Chemicals Manufacturing",
    "common": "Common (always enabled)",
}


# ---------------------------------------------------------------------------
# Canonical per-domain item-category seed.
#
# Each row: (code, name, default_issue_mode, default_rotation_policy).
# Kitchen perishables default to FEFO (first-expiry-first-out);
# textile / fishnet stock is FIFO; reservation-driven issue is left
# at MANUAL so the existing MMI-B workflow stays the default.
# ---------------------------------------------------------------------------

_CATEGORY_SEED: dict[str, list[tuple[str, str, str, str]]] = {
    "textile": [
        ("YARN",          "Yarn",                    "MANUAL", "FIFO"),
        ("GREIGE_FABRIC", "Greige Fabric",           "MANUAL", "FIFO"),
        ("DYED_FABRIC",   "Dyed / Finished Fabric",  "MANUAL", "FIFO"),
        ("GARMENT",       "Garment",                 "MANUAL", "FIFO"),
        ("TRIMS",         "Trims & Accessories",     "MANUAL", "FIFO"),
        ("DYE_CHEM",      "Dyes & Chemicals",        "MANUAL", "FEFO"),
        ("TEX_PACKING",   "Packing Material",        "MANUAL", "FIFO"),
    ],
    "fishnet": [
        ("TWINE",         "Twine & Yarn",            "MANUAL", "FIFO"),
        ("NETTING",       "Netting",                 "MANUAL", "FIFO"),
        ("ROPE",          "Rope & Cordage",          "MANUAL", "FIFO"),
        ("RESIN",         "HDPE / Nylon Resin",      "MANUAL", "FIFO"),
        ("FINISHED_NET",  "Finished Net",            "MANUAL", "FIFO"),
        ("NET_PACKING",   "Packing Material",        "MANUAL", "FIFO"),
    ],
    "kitchen": [
        ("INGREDIENT",    "Raw Ingredients",         "BACKFLUSH", "FEFO"),
        ("PRODUCE",       "Fresh Produce",           "BACKFLUSH", "FEFO"),
        ("DAIRY",         "Dairy & Eggs",            "BACKFLUSH", "FEFO"),
        ("MEAT_SEAFOOD",  "Meat & Seafood",          "BACKFLUSH", "FEFO"),
        ("DRY_GOODS",     "Dry Goods & Staples",     "MANUAL",    "FEFO"),
        ("BEVERAGE",      "Beverages",               "MANUAL",    "FEFO"),
        ("DISH",          "Prepared Dish / Menu",    "BACKFLUSH", "MANUAL"),
        ("KIT_CONSUM",    "Kitchen Consumables",     "MANUAL",    "FIFO"),
        # Phase MMI-SRM — the institutional-kitchen stock sheet keys its
        # "Type of Items" on these: Grocery (pantry staples bought by
        # the sack), generic Consumables (cleaning / shrine / serving),
        # and LPG (cooking-gas cylinders).
        ("GROCERY",       "Grocery / Provisions",    "MANUAL",    "FEFO"),
        ("CONSUMABLE",    "Consumables",             "MANUAL",    "FIFO"),
        ("LPG",           "LPG / Cooking Gas",       "MANUAL",    "FIFO"),
    ],
    # V2D-CHM — Goulston specialty-chemical vertical. Raw chemicals,
    # in-process intermediates, and formulated finished goods all default
    # to FEFO (expiry/retest-driven) per the chemical-inventory rewiring;
    # lab reagents and packaging are FIFO.
    "chemical": [
        ("RAW_CHEM",      "Raw Chemicals",           "MANUAL", "FEFO"),
        ("INTERMEDIATE",  "In-Process Intermediate", "MANUAL", "FEFO"),
        ("FORMULATED_FG", "Formulated Finished Good","MANUAL", "FEFO"),
        ("CHEM_PACKAGING","Chemical Packaging",      "MANUAL", "FIFO"),
        ("LAB_REAGENT",   "Laboratory Reagent",      "MANUAL", "FIFO"),
    ],
    "common": [
        ("GEN_CONSUM",    "General Consumables",     "MANUAL", "FIFO"),
        ("SPARE_PART",    "Spare Parts",             "MANUAL", "FIFO"),
        ("OFFICE",        "Office Supplies",         "MANUAL", "FIFO"),
    ],
}


# ---------------------------------------------------------------------------
# Tenant-domain resolution
# ---------------------------------------------------------------------------


def normalize_business_types(raw: object) -> list[str]:
    """Coerce caller input into a clean, ordered list of valid
    selectable business types (drops unknowns, de-dupes, lowercases).
    ``common`` is never stored explicitly — it's always implied."""
    if not raw:
        return []
    if isinstance(raw, str):
        raw = [raw]
    out: list[str] = []
    for item in raw:  # type: ignore[union-attr]
        v = str(item).strip().lower()
        if v in SELECTABLE_BUSINESS_TYPES and v not in out:
            out.append(v)
    return out


def tenant_domains(settings: dict | None) -> set[str] | None:
    """Resolve a tenant's effective domain set from its settings.

    Returns ``None`` for **open mode** (no business_types recorded —
    legacy tenants, or one created before this phase): callers treat
    ``None`` as "all domains visible", mirroring the license gate's
    open-mode contract. Otherwise returns the selected domains plus
    the always-on ``common``.
    """
    if not settings:
        return None
    bts = normalize_business_types(settings.get("business_types"))
    if not bts:
        return None
    return set(bts) | {"common"}


def is_visible(domain: str | None, tenant_dom: set[str] | None) -> bool:
    """Whether a row tagged ``domain`` is visible to a tenant whose
    resolved domain set is ``tenant_dom`` (``None`` = open mode)."""
    if tenant_dom is None:
        return True
    if not domain:
        # Untagged rows are treated as common so legacy data stays
        # visible regardless of business type.
        return True
    return domain.lower() in tenant_dom


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def seed_item_categories(
    session: Session, *, tenant_id: UUID, business_types: list[str] | None,
) -> int:
    """Idempotently seed the ``inventory.item_category`` rows for the
    tenant's business types (+ always ``common``). Returns the number
    of categories inserted. Safe to call repeatedly — existing codes
    are skipped.

    When ``business_types`` is empty/None the tenant is **open
    mode** and we seed *nothing* — open-mode tenants keep the exact
    pre-MMI-BIZTYPE behaviour (no categories pre-created), and the
    ``?domain=`` filter shows everything. Categories are only
    pre-seeded once a tenant commits to one or more verticals.
    """
    if not business_types:
        return 0
    domains = list(business_types)
    if "common" not in domains:
        domains.append("common")

    existing = set(
        session.execute(
            select(ItemCategory.code).where(ItemCategory.tenant_id == tenant_id)
        ).scalars().all()
    )

    inserted = 0
    for dom in domains:
        for code, name, issue_mode, rotation in _CATEGORY_SEED.get(dom, []):
            if code in existing:
                continue
            session.add(ItemCategory(
                tenant_id=tenant_id,
                code=code,
                name=name,
                industry_domain=dom,
                default_issue_mode=issue_mode,
                default_rotation_policy=rotation,
                is_active=True,
            ))
            existing.add(code)
            inserted += 1
    session.flush()
    return inserted
