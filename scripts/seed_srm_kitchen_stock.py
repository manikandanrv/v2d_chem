"""Phase MMI-SRM — Sri Ramanasramam kitchen stock load (as of 2026-05-23).

Loads the institutional-kitchen stock review sheet
(``docs/srm_kitchen_stock_jun18.xlsx``) into the
``SRI-RAMANASRAMAM`` tenant's **default store**:

  * **UoMs** — the canonical kitchen set (KG / L / PCS) plus the
    units the sheet actually keys on (BAG, PKT, TIN, BTL, BOX) and a
    ``BAG26`` unit for the "bags (26 Kgs)" rice rows, with a 1 BAG26 =
    26 KG conversion so reports can roll up to kilograms.
  * **Categories** — the kitchen + common ``item_category`` set
    (delegated to ``biztype.seed_item_categories``), which now
    includes GROCERY / CONSUMABLE / LPG to receive the sheet's
    "Type of Items".
  * **Default store** — a plant → warehouse → location chain
    (``SRM-PLANT`` → ``SRM-STORE`` → ``SRM-MAIN``). Being the only
    warehouse + location for the tenant, this is the *default* store
    the voice/QR flows pick automatically.
  * **Items** — one ``Product`` + default ``-V1`` ``ProductVariant``
    per sheet row, carrying the new MMI-SRM fields: ``is_tracked``
    (from "Track Yes/No"), ``usage_area`` (from "Primary used at"),
    the linked category (from "Type of Items"), and base UoM.
  * **Reorder policies** — one per item that has a Reorder / Expected
    / Estimate figure: ``min_qty`` = "Reorder stock", ``max_qty`` =
    "Expected stock", ``estimate_qty`` = "Estimate".
  * **Opening on-hand** — the sheet's "Closing Balance" is posted as a
    RECEIPT into the default store so the balance reflects reality on
    the as-of date.

Idempotent: every entity is keyed on ``(tenant_id, code)`` and opening
balances are skipped when a balance row already exists, so a partial /
repeated run recovers cleanly.

CLI::

    python -m scripts.seed_srm_kitchen_stock --tenant-code SRI-RAMANASRAMAM
"""

from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.modules.base.models import Plant, Uom, UomConversion, Warehouse
from app.modules.core_.models import Tenant
from app.modules.inventory import models as MM_inv
from app.modules.inventory import service as inv_service
from app.modules.inventory.models import (
    InventoryBalance,
    ItemCategory,
    Location,
    ReorderPolicy,
)
from app.modules.finance import models as FM
from app.modules.master import models as MM
from app.modules.master.biztype import normalize_business_types, seed_item_categories


AS_OF = "2026-05-23"
# Item codes are namespaced so this stock-sheet load is a clean,
# self-contained set that never silently merges into a pre-existing
# catalogue (e.g. a demo seed) by a colliding slug — a collision would
# attach SRM balances/UoMs to an unrelated item. Every SRM item is
# ``SRM-<slug>``.
CODE_PREFIX = "SRM-"
DEFAULT_XLSX = (
    Path(__file__).resolve().parents[1] / "docs" / "inventory" / "srm_kitchen_stock_jun18.xlsx"
)

# Default-store hierarchy codes (only warehouse/location for the tenant,
# so they become the auto-selected default for voice / QR flows).
_PLANT_CODE, _PLANT_NAME = "SRM-PLANT", "Sri Ramanasramam"
_STORE_CODE, _STORE_NAME = "SRM-STORE", "Main Store"
_LOC_CODE, _LOC_NAME = "SRM-MAIN", "Main Location"

# Phase MMI-COSTCENTRE — store issues are charged to a cost centre; a
# kitchen issue → the Kitchen centre. We seed one centre per "Primary
# used at" department on the stock sheet (see master.USAGE_AREAS) under
# a single "Department" cost category.
_COST_CATEGORY = ("DEPARTMENT", "Department")
_COST_CENTRES: list[tuple[str, str]] = [
    ("KITCHEN", "Kitchen"),
    ("CLEANING", "Cleaning"),
    ("SHRINE", "Shrine"),
    ("DISTRIBUTION", "Distribution"),
    ("POOJA", "Pooja"),
    ("GENERAL", "General"),
]


# ---------------------------------------------------------------------------
# Reference maps — single source of truth for normalising the sheet.
# ---------------------------------------------------------------------------

# Canonical UoMs this sheet needs. (code, name, dimension, is_base).
_UOMS: list[tuple[str, str, str, bool]] = [
    ("KG",    "Kilogram",   "MASS",   True),
    ("G",     "Gram",       "MASS",   False),
    ("L",     "Litre",      "VOLUME", True),
    ("ML",    "Millilitre", "VOLUME", False),
    ("PCS",   "Pieces",     "COUNT",  True),
    ("BAG",   "Bag",        "COUNT",  False),
    ("PKT",   "Packet",     "COUNT",  False),
    ("TIN",   "Tin",        "COUNT",  False),
    ("BTL",   "Bottle",     "COUNT",  False),
    ("BOX",   "Box",        "COUNT",  False),
    ("BAG26", "Bag (26 kg)", "MASS",  False),
]

# Conversions that are quantitatively meaningful (the count units —
# BAG / PKT / TIN / etc. — have no fixed factor and are left alone).
_UOM_CONVERSIONS: list[tuple[str, str, Decimal]] = [
    ("KG", "G", Decimal("1000")),
    ("L", "ML", Decimal("1000")),
    ("BAG26", "KG", Decimal("26")),
]

# Sheet "Unit of measure" string → canonical UoM code. Keyed on the
# lower-cased, stripped value.
_UOM_MAP: dict[str, str] = {
    "kgs.": "KG", "kg": "KG", "kgs": "KG",
    "ltrs": "L", "ltr": "L", "l": "L",
    "ml": "ML",
    "qty": "PCS", "pcs.": "PCS", "pcs": "PCS", "pc": "PCS",
    "pic": "PCS", "pis": "PCS", "numbers": "PCS", "units": "PCS", "pcs. sarams": "PCS",
    "bag": "BAG", "bags": "BAG",
    "packets": "PKT",
    "bags (26 kgs)": "BAG26",
    "tin": "TIN", "bottle": "BTL", "box": "BOX",
}

# Sheet "Type of Items" → item_category code.
_CATEGORY_MAP: dict[str, str] = {
    "grocery": "GROCERY",
    "consumables": "CONSUMABLE",
    "lpg": "LPG",
}

# Sheet "Primary used at" → product.usage_area.
_USAGE_MAP: dict[str, str] = {
    "kitchen": "KITCHEN",
    "cleaning": "CLEANING",
    "shrine": "SHRINE",
    "pooja": "POOJA",
    "distribution": "DISTRIBUTION",
    "all": "GENERAL",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _engine():
    s = get_settings()
    url = s.database_url_test if os.environ.get("V2DTEX_USE_TEST_DB") == "1" else s.database_url
    return create_engine(url, future=True)


def _get_tenant(session: Session, code: str) -> Tenant:
    tenant = session.execute(select(Tenant).where(Tenant.code == code)).scalar_one_or_none()
    if tenant is None:
        raise SystemExit(f"tenant {code!r} not found")
    return tenant


def _dec(value) -> Decimal | None:
    """Coerce a spreadsheet cell to a clean Decimal, taming float noise
    (e.g. 6.299999999999983 → 6.3). Returns None for blank cells."""
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    except (ValueError, ArithmeticError):
        return None


def _slug(desc: str, used: set[str]) -> str:
    """Stable uppercase item code from a description, de-duped within
    the run. e.g. "10'' INCH PLATES" → "INCH_PLATES_10" is overkill;
    we keep it literal: strip → upper → non-alnum to '_'."""
    raw = "".join(ch if ch.isalnum() else "_" for ch in desc.strip().upper())
    code = "_".join(p for p in raw.split("_") if p)[:55] or "ITEM"
    candidate, n = code, 1
    while candidate in used:
        n += 1
        candidate = f"{code[:52]}_{n}"
    used.add(candidate)
    return candidate


def _read_rows(xlsx: Path) -> list[dict]:
    """Parse the stock-review sheet into normalised dict rows.

    Column mapping is HEADER-DRIVEN (matched by name on row 1), so the
    seeder tolerates layout changes between sheet versions — e.g. the
    May-23 sheet (Track / Estimate / Closing Balance / Expected /
    Reorder columns) and the leaner Jun-18 sheet (just Description /
    Primary used at / Type / Unit of measure / Opening stock).

    The opening RECEIPT quantity is taken from "Closing Balance" when
    present (the current on-hand after received/consumed), otherwise from
    "Opening stock". Missing columns degrade gracefully: no Track column
    → items are tracked; no Estimate/Expected/Reorder → no reorder
    policy seeded.
    """
    import openpyxl  # local import: only the seeder needs it.

    wb = openpyxl.load_workbook(xlsx, data_only=True)
    ws = wb["Stock review"]
    raw = list(ws.iter_rows(values_only=True))
    if len(raw) < 3:
        return []

    header = [str(h).strip().lower() if h is not None else "" for h in raw[1]]

    def col(*subs: str) -> int | None:
        for i, h in enumerate(header):
            if any(s in h for s in subs):
                return i
        return None

    i_desc = col("description")
    i_usage = col("primary used", "used at", "primary")
    i_type = col("type of item", "type")
    i_uom = col("unit of measure", "uom")
    i_track = col("track")
    i_estimate = col("estimate")
    i_expected = col("expected")
    i_reorder = col("reorder")
    # Opening RECEIPT qty: prefer "Closing Balance" (older sheet), else
    # "Opening stock" (newer sheet).
    i_open = col("closing")
    if i_open is None:
        i_open = col("opening")
    if i_desc is None or i_open is None:
        raise ValueError(
            "could not find required columns — need a 'Description' and a "
            "'Closing Balance' or 'Opening stock' column. "
            f"Got header: {raw[1]!r}"
        )

    def g(r: tuple, i: int | None):
        return r[i] if (i is not None and i < len(r)) else None

    out: list[dict] = []
    used_codes: set[str] = set()
    for r in raw[2:]:
        desc = g(r, i_desc)
        if desc in (None, ""):
            continue
        uom_key = str(g(r, i_uom) or "").strip().lower()
        type_key = str(g(r, i_type) or "").strip().lower()
        usage_key = str(g(r, i_usage) or "").strip().lower()
        # No Track column (newer sheet) → treat the item as tracked.
        is_tracked = True if i_track is None else (str(g(r, i_track) or "").strip().lower() == "y")
        out.append(
            {
                "code": CODE_PREFIX + _slug(str(desc), used_codes),
                "name": str(desc).strip(),
                "usage_area": _USAGE_MAP.get(usage_key, "GENERAL"),
                "category": _CATEGORY_MAP.get(type_key, "CONSUMABLE"),
                "uom": _UOM_MAP.get(uom_key, "PCS"),
                "is_tracked": is_tracked,
                "estimate": _dec(g(r, i_estimate)),
                "closing": _dec(g(r, i_open)),
                "expected": _dec(g(r, i_expected)),
                "reorder": _dec(g(r, i_reorder)),
            }
        )
    return out


# ---------------------------------------------------------------------------
# Seeders (each idempotent)
# ---------------------------------------------------------------------------


def _ensure_uoms(session: Session, *, tenant_id: UUID) -> dict[str, UUID]:
    existing = {
        u.code: u for u in session.execute(
            select(Uom).where(Uom.tenant_id == tenant_id)
        ).scalars().all()
    }
    for code, name, dim, is_base in _UOMS:
        if code not in existing:
            u = Uom(tenant_id=tenant_id, code=code, name=name, dimension=dim, is_base=is_base)
            session.add(u)
            session.flush()
            existing[code] = u
    # Conversions (idempotent on the from/to pair).
    have = {
        (c.from_uom_id, c.to_uom_id) for c in session.execute(
            select(UomConversion).where(UomConversion.tenant_id == tenant_id)
        ).scalars().all()
    }
    for f, t, factor in _UOM_CONVERSIONS:
        key = (existing[f].id, existing[t].id)
        if key not in have:
            session.add(UomConversion(
                tenant_id=tenant_id, from_uom_id=key[0], to_uom_id=key[1], factor=factor,
            ))
            have.add(key)
    session.flush()
    return {code: u.id for code, u in existing.items()}


def _ensure_categories(session: Session, *, tenant_id: UUID, tenant: Tenant) -> dict[str, UUID]:
    biz = normalize_business_types((tenant.settings or {}).get("business_types"))
    seed_item_categories(
        session, tenant_id=tenant_id, business_types=list(set(biz) | {"kitchen"}),
    )
    return {
        c.code: c.id for c in session.execute(
            select(ItemCategory).where(ItemCategory.tenant_id == tenant_id)
        ).scalars().all()
    }


def _ensure_default_store(session: Session, *, tenant_id: UUID) -> Location:
    """Create the plant → warehouse → location chain if absent and
    return the default storage location."""
    plant = session.execute(
        select(Plant).where(Plant.tenant_id == tenant_id, Plant.code == _PLANT_CODE)
    ).scalar_one_or_none()
    if plant is None:
        plant = Plant(tenant_id=tenant_id, code=_PLANT_CODE, name=_PLANT_NAME, timezone="Asia/Kolkata")
        session.add(plant)
        session.flush()

    wh = session.execute(
        select(Warehouse).where(Warehouse.tenant_id == tenant_id, Warehouse.code == _STORE_CODE)
    ).scalar_one_or_none()
    if wh is None:
        wh = Warehouse(tenant_id=tenant_id, plant_id=plant.id, code=_STORE_CODE, name=_STORE_NAME)
        session.add(wh)
        session.flush()

    loc = session.execute(
        select(Location).where(Location.tenant_id == tenant_id, Location.code == _LOC_CODE)
    ).scalar_one_or_none()
    if loc is None:
        loc = Location(
            tenant_id=tenant_id, warehouse_id=wh.id,
            code=_LOC_CODE, name=_LOC_NAME, kind="BIN", is_active=True,
        )
        session.add(loc)
        session.flush()
    return loc


def _ensure_cost_centres(session: Session, *, tenant_id: UUID) -> int:
    """Idempotently seed the Department cost category + one cost centre
    per department. Returns the number of centres created this run."""
    cat = session.execute(
        select(FM.CostCategory).where(
            FM.CostCategory.tenant_id == tenant_id,
            FM.CostCategory.code == _COST_CATEGORY[0],
        )
    ).scalar_one_or_none()
    if cat is None:
        cat = FM.CostCategory(
            tenant_id=tenant_id, code=_COST_CATEGORY[0], name=_COST_CATEGORY[1],
            is_active=True,
        )
        session.add(cat)
        session.flush()
    existing = {
        cc.code for cc in session.execute(
            select(FM.CostCentre).where(FM.CostCentre.tenant_id == tenant_id)
        ).scalars().all()
    }
    created = 0
    for code, name in _COST_CENTRES:
        if code in existing:
            continue
        session.add(FM.CostCentre(
            tenant_id=tenant_id, code=code, name=name,
            cost_category_id=cat.id, is_active=True,
        ))
        created += 1
    session.flush()
    return created


def _ensure_item(
    session: Session, *, tenant_id: UUID, row: dict, uoms: dict[str, UUID], cats: dict[str, UUID],
) -> MM.ProductVariant:
    """Create the Product + default variant if absent. Idempotent on code."""
    code = row["code"]
    # GROCERY + edible consumables get the INGREDIENT type hint; cleaning /
    # shrine / serving / LPG stay RAW. The linked category is authoritative.
    if row["category"] == "GROCERY" or (
        row["category"] == "CONSUMABLE" and row["usage_area"] == "KITCHEN"
    ):
        type_hint = "INGREDIENT"
    else:
        type_hint = "RAW"

    product = session.execute(
        select(MM.Product).where(MM.Product.tenant_id == tenant_id, MM.Product.code == code)
    ).scalar_one_or_none()
    if product is None:
        product = MM.Product(
            tenant_id=tenant_id, code=code, name=row["name"],
            type=type_hint, base_uom_id=uoms[row["uom"]],
            category_id=cats.get(row["category"]),
            usage_area=row["usage_area"], is_tracked=row["is_tracked"],
            usable_as_raw_material=True,
            lifecycle="ACTIVE", is_active=True,
        )
        session.add(product)
        session.flush()
    else:
        # Backfill the MMI-SRM fields on re-runs.
        product.usage_area = row["usage_area"]
        product.is_tracked = row["is_tracked"]
        if product.category_id is None:
            product.category_id = cats.get(row["category"])

    variant_code = f"{code}-V1"
    variant = session.execute(
        select(MM.ProductVariant).where(
            MM.ProductVariant.tenant_id == tenant_id,
            MM.ProductVariant.code == variant_code,
        )
    ).scalar_one_or_none()
    if variant is None:
        variant = MM.ProductVariant(
            tenant_id=tenant_id, product_id=product.id,
            code=variant_code, name=row["name"], base_uom_id=uoms[row["uom"]],
            lifecycle="ACTIVE", is_active=True,
        )
        session.add(variant)
        session.flush()
    return variant


def _ensure_reorder_policy(
    session: Session, *, tenant_id: UUID, variant_id: UUID, location_id: UUID,
    row: dict, uom_id: UUID,
) -> bool:
    """One policy per item carrying any of Reorder / Expected / Estimate.
    Idempotent on (tenant, variant, location)."""
    if row["reorder"] is None and row["expected"] is None and row["estimate"] is None:
        return False
    existing = session.execute(
        select(ReorderPolicy).where(
            ReorderPolicy.tenant_id == tenant_id,
            ReorderPolicy.product_variant_id == variant_id,
            ReorderPolicy.location_id == location_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.min_qty = row["reorder"] or Decimal("0")
        existing.max_qty = row["expected"]
        existing.estimate_qty = row["estimate"]
        return False
    session.add(ReorderPolicy(
        tenant_id=tenant_id, product_variant_id=variant_id, location_id=location_id,
        min_qty=row["reorder"] or Decimal("0"),
        max_qty=row["expected"],
        estimate_qty=row["estimate"],
        reorder_uom_id=uom_id,
        replenishment_type="PURCHASE", is_active=True,
    ))
    return True


def _post_opening(
    session: Session, *, tenant_id: UUID, variant_id: UUID, location_id: UUID,
    qty: Decimal, uom_id: UUID,
) -> bool:
    """Post the sheet's closing balance as an opening RECEIPT, unless a
    balance row already exists for (variant, location)."""
    if qty is None or qty <= 0:
        return False
    bal = session.execute(
        select(InventoryBalance).where(
            InventoryBalance.tenant_id == tenant_id,
            InventoryBalance.product_variant_id == variant_id,
            InventoryBalance.location_id == location_id,
            InventoryBalance.lot_id.is_(None),
        )
    ).scalar_one_or_none()
    if bal is not None:
        return False
    txn = inv_service.M.InventoryTxn(
        tenant_id=tenant_id, kind="RECEIPT",
        product_variant_id=variant_id, location_id=location_id,
        qty_primary=qty, primary_uom_id=uom_id,
        reference_type="SRM_OPENING", reference_id=AS_OF,
        note=f"Opening stock as of {AS_OF}",
    )
    session.add(txn)
    session.flush()  # need txn.id for the valuation layer below
    inv_service._apply_balance(
        session, tenant_id=tenant_id, variant_id=variant_id, lot_id=None,
        location_id=location_id, primary_uom_id=uom_id,
        delta_primary=qty, delta_weight=Decimal("0"),
        delta_length=Decimal("0"), delta_pieces=Decimal("0"),
    )
    # A zero-cost FIFO valuation layer so the stock is actually
    # issuable: ``post_movement`` (used by issues / kitchen transfers)
    # drains layers, and a balance with no layer fails "insufficient
    # open layers". Opening stock has no known cost, so unit_cost=0.
    session.add(MM_inv.ValuationLayer(
        tenant_id=tenant_id, product_variant_id=variant_id,
        location_id=location_id, lot_id=None, source_txn_id=txn.id,
        receipt_qty=qty, remaining_qty=qty, unit_cost=Decimal("0"),
        currency_code="INR", valuation_method="FIFO", primary_uom_id=uom_id,
    ))
    return True


def _backfill_opening_layers(session: Session, *, tenant_id: UUID) -> int:
    """One-off: give every already-seeded opening RECEIPT a zero-cost
    valuation layer if it lacks one. Fixes opening stock posted before
    layers were created (otherwise issues fail "insufficient open
    layers"). Idempotent. Returns layers created."""
    txns = session.execute(
        select(MM_inv.InventoryTxn).where(
            MM_inv.InventoryTxn.tenant_id == tenant_id,
            MM_inv.InventoryTxn.reference_type == "SRM_OPENING",
            MM_inv.InventoryTxn.kind == "RECEIPT",
        )
    ).scalars().all()
    created = 0
    for txn in txns:
        has_layer = session.execute(
            select(MM_inv.ValuationLayer.id).where(
                MM_inv.ValuationLayer.tenant_id == tenant_id,
                MM_inv.ValuationLayer.source_txn_id == txn.id,
            )
        ).first()
        if has_layer:
            continue
        session.add(MM_inv.ValuationLayer(
            tenant_id=tenant_id, product_variant_id=txn.product_variant_id,
            location_id=txn.location_id, lot_id=None, source_txn_id=txn.id,
            receipt_qty=txn.qty_primary, remaining_qty=txn.qty_primary,
            unit_cost=Decimal("0"), currency_code="INR",
            valuation_method="FIFO", primary_uom_id=txn.primary_uom_id,
        ))
        created += 1
    session.flush()
    return created


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def seed(*, tenant_code: str, xlsx: Path) -> dict:
    rows = _read_rows(xlsx)
    engine = _engine()
    with Session(engine, expire_on_commit=False) as session:
        tenant = _get_tenant(session, tenant_code)
        session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant.id)},
        )

        uoms = _ensure_uoms(session, tenant_id=tenant.id)
        cats = _ensure_categories(session, tenant_id=tenant.id, tenant=tenant)
        loc = _ensure_default_store(session, tenant_id=tenant.id)
        cost_centres = _ensure_cost_centres(session, tenant_id=tenant.id)
        layers_backfilled = _backfill_opening_layers(session, tenant_id=tenant.id)

        items = policies = openings = 0
        for row in rows:
            variant = _ensure_item(
                session, tenant_id=tenant.id, row=row, uoms=uoms, cats=cats,
            )
            items += 1
            uom_id = uoms[row["uom"]]
            if _ensure_reorder_policy(
                session, tenant_id=tenant.id, variant_id=variant.id,
                location_id=loc.id, row=row, uom_id=uom_id,
            ):
                policies += 1
            if _post_opening(
                session, tenant_id=tenant.id, variant_id=variant.id,
                location_id=loc.id, qty=row["closing"], uom_id=uom_id,
            ):
                openings += 1

        session.commit()
        return {
            "tenant_id": str(tenant.id),
            "store": f"{_STORE_CODE}/{_LOC_CODE}",
            "rows": len(rows),
            "items_ensured": items,
            "reorder_policies_created": policies,
            "opening_balances_posted": openings,
            "cost_centres_created": cost_centres,
            "opening_layers_backfilled": layers_backfilled,
        }


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        description="Load the SRM kitchen stock sheet into the tenant's default store.",
    )
    p.add_argument("--tenant-code", default="SRI-RAMANASRAMAM", help="Existing tenant.code.")
    p.add_argument("--xlsx", default=str(DEFAULT_XLSX), help="Path to the stock-review .xlsx.")
    args = p.parse_args(argv)
    print(seed(tenant_code=args.tenant_code, xlsx=Path(args.xlsx)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
