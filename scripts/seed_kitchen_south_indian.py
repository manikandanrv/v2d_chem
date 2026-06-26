"""Phase MMI-BIZTYPE — South-Indian kitchen seed (vegetarian, no eggs).

Idempotently pre-populates a KITCHEN-vertical tenant with the full
South-Indian *vegetarian* household pantry plus the breakfast /
lunch menu. **No eggs, no meat, no seafood** — the catalogue is
strictly veg. (If a non-veg variant is ever needed, register a
separate ``south_indian_nonveg`` catalogue rather than mutate this
one — vegetarian households expect the catalog to stay clean.)

  * The UoMs the kitchen catalogue needs that ``seed_textile_uoms``
    didn't ship (``L`` litre, ``ML`` millilitre, ``BUNCH``).
  * The item categories for the ``kitchen`` business type
    (delegated to ``biztype.seed_item_categories`` so it stays in
    sync with the canonical taxonomy + ``common``).
  * **Ingredients** in two layers: ``_INGREDIENTS`` (the 37 items
    referenced by the breakfast + lunch BoMs) and ``_PANTRY`` (the
    broader vegetarian South-Indian household pantry — millets,
    pulses, vegetables, fruits, dairy [no eggs], oils, whole +
    ground spices [no meat masalas], South-Indian podis, salts,
    nuts, sweeteners, sauces, pickles, baking staples, drink
    powders, soya-chunks + mushroom for veg-protein, and kitchen
    consumables). Every item is a ``Product`` (``type=INGREDIENT``
    for edibles, ``RAW`` for cleaning supplies / serving
    consumables) plus a default ``ProductVariant``; all flagged
    ``usable_as_raw_material = True`` and tagged with the right
    ItemCategory so the ``?domain=kitchen`` filter picks them up.
  * **Dishes** (Idli, Medu Vada, Ghee Masala Dosa, Ghee Pongal,
    Rava Kichadi, Tiffin Sambar, Coconut Chutney, Kara Chutney,
    Potato Masala, South Indian Lunch Meals) — also ``Product`` +
    ``ProductVariant``, ``type=DISH``, ``usable_as_sales=True``.
  * One **BoM** per breakfast dish + the lunch meals — ``output_qty
    = 100`` so the existing production-explosion math
    (``consumed = (PO_qty / output_qty) × line.qty × (1 + scrap%)``)
    delivers the JSON's 100-pax quantities verbatim. ``scrap_pct =
    10`` on every line bakes in the JSON's 10–12 % wastage buffer.
  * One **Recipe** (``kind=COOKING``) per dish as a placeholder so
    the cook can layer in steps + temperatures later.

Designed to be re-runnable. Every check is on ``(tenant_id, code)``
so partial runs (broken DB, killed mid-flight) recover by simply
re-running the script.

CLI::

    python -m scripts.seed_kitchen_south_indian \\
        --tenant-code KITCHEN1
"""

from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.modules.base.models import Uom
from app.modules.core_.models import Tenant
from app.modules.inventory.models import ItemCategory
from app.modules.master import models as MM
from app.modules.master.biztype import (
    normalize_business_types,
    seed_item_categories,
)


# ---------------------------------------------------------------------------
# Reference data — single source of truth for what we seed.
# ---------------------------------------------------------------------------


# (code, name, dimension, is_base) — only the ones not already shipped
# by ``seed_textile_uoms``.
_EXTRA_UOMS: list[tuple[str, str, str, bool]] = [
    ("L",     "Litre",      "VOLUME", True),
    ("ML",    "Millilitre", "VOLUME", False),
    ("BUNCH", "Bunch",      "COUNT",  False),
]


# Ingredients: (code, name, type_enum, base_uom_code, category_code).
# ``type_enum`` is the legacy ``product.type`` hint (``INGREDIENT`` for
# anything cooked in, ``BEVERAGE`` for drinks, ``RAW`` left for very
# generic). The authoritative business domain comes from the linked
# category's ``industry_domain``.
_INGREDIENTS: list[tuple[str, str, str, str, str]] = [
    # Grains & rices
    ("IDLI_RICE",       "Idli Rice",                          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("RAW_RICE_SONA",   "Raw Rice (Sona Masuri)",             "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BOILED_RICE",     "Boiled Rice (Ponni / Sona Masuri)",  "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BOMBAY_RAVA",     "Bombay Rava (Sooji / Semolina)",     "INGREDIENT", "KG",    "DRY_GOODS"),
    # Dals
    ("URAD_DAL",        "Urad Dal (Whole Gota)",              "INGREDIENT", "KG",    "DRY_GOODS"),
    ("TOOR_DAL",        "Toor Dal",                           "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CHANA_DAL",       "Chana Dal",                          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("MOONG_DAL",       "Moong Dal (Split yellow)",           "INGREDIENT", "KG",    "DRY_GOODS"),
    # Fresh produce
    ("SAMBAR_ONIONS",   "Sambar Onions (Shallots)",           "INGREDIENT", "KG",    "PRODUCE"),
    ("ONIONS",          "Onions",                             "INGREDIENT", "KG",    "PRODUCE"),
    ("TOMATOES",        "Tomatoes",                           "INGREDIENT", "KG",    "PRODUCE"),
    ("POTATOES",        "Potatoes",                           "INGREDIENT", "KG",    "PRODUCE"),
    ("GINGER",          "Ginger",                             "INGREDIENT", "KG",    "PRODUCE"),
    ("GREEN_CHILIES",   "Green Chilies",                      "INGREDIENT", "KG",    "PRODUCE"),
    ("MIXED_VEG_KICH",  "Mixed Vegetables (Carrot/Beans/Peas)","INGREDIENT","KG",    "PRODUCE"),
    ("PORIYAL_VEG",     "Poriyal Vegetable (Gourd/Beans/Cabbage)","INGREDIENT","KG", "PRODUCE"),
    ("KOOTU_VEG",       "Kootu Vegetable (Chow-Chow/Ash Gourd)","INGREDIENT","KG",   "PRODUCE"),
    ("SAMBAR_VEG",      "Sambar Vegetables (Drumstick/Pumpkin/Carrot/Radish)","INGREDIENT","KG","PRODUCE"),
    ("COCONUT_WHOLE",   "Coconut (whole)",                    "INGREDIENT", "PCS",   "PRODUCE"),
    ("CURRY_LEAVES",    "Curry Leaves",                       "INGREDIENT", "BUNCH", "PRODUCE"),
    ("CORIANDER",       "Coriander Leaves",                   "INGREDIENT", "BUNCH", "PRODUCE"),
    # Dairy & eggs
    ("MILK_FULL",       "Milk (Full Cream)",                  "INGREDIENT", "L",     "DAIRY"),
    ("CURD_THICK",      "Thick Curd / Yogurt",                "INGREDIENT", "L",     "DAIRY"),
    # Fats
    ("REFINED_SUN_OIL", "Refined Sunflower Oil",              "INGREDIENT", "L",     "DRY_GOODS"),
    ("GHEE",            "Premium Ghee",                       "INGREDIENT", "L",     "DRY_GOODS"),
    # Dry / spices
    ("FENUGREEK",       "Fenugreek Seeds (Methi)",            "INGREDIENT", "KG",    "DRY_GOODS"),
    ("MUSTARD_SEEDS",   "Mustard Seeds",                      "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CUMIN_SEEDS",     "Cumin Seeds (Jeera)",                "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BLACK_PEPPER",    "Black Peppercorns",                  "INGREDIENT", "KG",    "DRY_GOODS"),
    ("ASAFETIDA",       "Asafetida",                          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("DRY_RED_CHILI",   "Dry Red Chilies (Guntur + Byadagi)", "INGREDIENT", "KG",    "DRY_GOODS"),
    ("POTUKADALAI",     "Potukadalai (Fried Gram)",           "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CASHEW",          "Cashew Nuts (Whole/Split)",          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("TAMARIND",        "Tamarind (aged)",                    "INGREDIENT", "KG",    "DRY_GOODS"),
    ("JAGGERY_SUGAR",   "Jaggery / Sugar",                    "INGREDIENT", "KG",    "DRY_GOODS"),
    ("VERMICELLI",      "Vermicelli / Semiya",                "INGREDIENT", "KG",    "DRY_GOODS"),
    ("APPALAM",         "Appalam (Papadums)",                 "INGREDIENT", "PCS",   "DRY_GOODS"),
]


# The general South-Indian household pantry — broader than the
# ingredients referenced by ``_BOMS``, so a fresh kitchen tenant
# is fully stocked the moment seeding completes. Same shape /
# semantics as ``_INGREDIENTS``; the seeder iterates both lists
# and inserts ``usable_as_raw_material=True`` for every entry.
#
# Tamil names are kept in the human-readable label so a stores
# operator working in Tamil-first locales doesn't have to guess.
_PANTRY: list[tuple[str, str, str, str, str]] = [
    # ── Grains, flours & rice variants ─────────────────────────
    ("BASMATI_RICE",        "Basmati Rice",                          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("RED_RICE",            "Red Rice (Matta / Sigappu Arisi)",      "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BROWN_RICE",          "Brown Rice",                            "INGREDIENT", "KG",    "DRY_GOODS"),
    ("PARBOILED_RICE",      "Parboiled Rice",                        "INGREDIENT", "KG",    "DRY_GOODS"),
    ("HAND_RICE",           "Hand-pounded Rice (Kai Kuttal)",        "INGREDIENT", "KG",    "DRY_GOODS"),
    ("WHEAT_WHOLE",         "Whole Wheat Grain (Godhumai)",          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("ATTA",                "Atta (Whole Wheat Flour)",              "INGREDIENT", "KG",    "DRY_GOODS"),
    ("MAIDA",               "Maida (All-Purpose Flour)",             "INGREDIENT", "KG",    "DRY_GOODS"),
    ("RICE_FLOUR",          "Rice Flour (Arisi Mavu)",               "INGREDIENT", "KG",    "DRY_GOODS"),
    ("RAGI_FLOUR",          "Ragi Flour (Kelvaragu Mavu)",           "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BESAN",               "Besan / Gram Flour (Kadalai Mavu)",     "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CORN_FLOUR",          "Corn Flour / Cornstarch",               "INGREDIENT", "KG",    "DRY_GOODS"),
    ("DALIA",               "Broken Wheat (Dalia / Godhumai Rava)",  "INGREDIENT", "KG",    "DRY_GOODS"),
    ("AVAL_POHA",           "Aval (Poha / Beaten Rice)",             "INGREDIENT", "KG",    "DRY_GOODS"),
    ("PORI_PUFFED",         "Puffed Rice (Pori / Murmura)",          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("SABUDANA",            "Sabudana (Sago / Javvarisi)",           "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Millets ────────────────────────────────────────────────
    ("THINAI",              "Thinai (Foxtail Millet)",               "INGREDIENT", "KG",    "DRY_GOODS"),
    ("KAMBU",                "Kambu (Pearl Millet / Bajra)",         "INGREDIENT", "KG",    "DRY_GOODS"),
    ("RAGI_WHOLE",          "Ragi (Finger Millet — whole)",          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CHOLAM",              "Cholam (Sorghum / Jowar)",              "INGREDIENT", "KG",    "DRY_GOODS"),
    ("VARAGU",              "Varagu (Kodo Millet)",                  "INGREDIENT", "KG",    "DRY_GOODS"),
    ("SAMAI",               "Samai (Little Millet)",                 "INGREDIENT", "KG",    "DRY_GOODS"),
    ("KUTHIRAIVALI",        "Kuthiraivali (Barnyard Millet)",        "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Pulses & lentils (beyond the four BoM dals) ───────────
    ("MASOOR_DAL",          "Masoor Dal (Red Lentils)",              "INGREDIENT", "KG",    "DRY_GOODS"),
    ("RAJMA",               "Rajma (Red Kidney Beans)",              "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BLACK_CHANA",         "Kala Chana (Black Chickpeas)",          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("WHITE_CHANA",         "Kabuli Chana (White Chickpeas)",        "INGREDIENT", "KG",    "DRY_GOODS"),
    ("KARAMANI",            "Karamani (Cowpea / Black-Eyed Peas)",   "INGREDIENT", "KG",    "DRY_GOODS"),
    ("MOCHAI",              "Mochai Payaru (Field Beans)",           "INGREDIENT", "KG",    "DRY_GOODS"),
    ("MOONG_WHOLE_GREEN",   "Whole Green Moong (Pacha Payaru)",      "INGREDIENT", "KG",    "DRY_GOODS"),
    ("URAD_WHOLE_BLACK",    "Whole Black Urad",                      "INGREDIENT", "KG",    "DRY_GOODS"),
    ("KOLLU",               "Kollu (Horse Gram)",                    "INGREDIENT", "KG",    "DRY_GOODS"),
    ("YELLOW_PEAS_WHOLE",   "Whole Yellow Peas",                     "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Fresh vegetables (PRODUCE) ─────────────────────────────
    ("GARLIC",              "Garlic (Poondu)",                       "INGREDIENT", "KG",    "PRODUCE"),
    ("BRINJAL",             "Brinjal (Kathirikai / Eggplant)",       "INGREDIENT", "KG",    "PRODUCE"),
    ("DRUMSTICK",           "Drumstick (Murungaikai)",               "INGREDIENT", "KG",    "PRODUCE"),
    ("OKRA",                "Lady's Finger / Okra (Vendakai)",       "INGREDIENT", "KG",    "PRODUCE"),
    ("CLUSTER_BEANS",       "Cluster Beans (Kothavarangai)",         "INGREDIENT", "KG",    "PRODUCE"),
    ("FRENCH_BEANS",        "French Beans",                          "INGREDIENT", "KG",    "PRODUCE"),
    ("CARROT",              "Carrot",                                "INGREDIENT", "KG",    "PRODUCE"),
    ("RADISH",              "Radish (Mullangi)",                     "INGREDIENT", "KG",    "PRODUCE"),
    ("PUMPKIN",             "Pumpkin (Parangikai)",                  "INGREDIENT", "KG",    "PRODUCE"),
    ("ASH_GOURD",           "Ash Gourd (Poosanikai / Petha)",        "INGREDIENT", "KG",    "PRODUCE"),
    ("SNAKE_GOURD",         "Snake Gourd (Pudalangai)",              "INGREDIENT", "KG",    "PRODUCE"),
    ("RIDGE_GOURD",         "Ridge Gourd (Peerkangai)",              "INGREDIENT", "KG",    "PRODUCE"),
    ("BITTER_GOURD",        "Bitter Gourd (Pavakai)",                "INGREDIENT", "KG",    "PRODUCE"),
    ("BOTTLE_GOURD",        "Bottle Gourd (Sorakai)",                "INGREDIENT", "KG",    "PRODUCE"),
    ("CABBAGE",             "Cabbage (Muttaikose)",                  "INGREDIENT", "KG",    "PRODUCE"),
    ("CAULIFLOWER",         "Cauliflower (Poo Kose)",                "INGREDIENT", "KG",    "PRODUCE"),
    ("CAPSICUM",            "Capsicum (Kudai Milagai)",              "INGREDIENT", "KG",    "PRODUCE"),
    ("MUSHROOM",            "Mushroom (Button)",                     "INGREDIENT", "KG",    "PRODUCE"),
    ("CUCUMBER",            "Cucumber (Vellarikai)",                 "INGREDIENT", "KG",    "PRODUCE"),
    ("SPINACH_PASALAI",     "Spinach (Pasalai Keerai)",              "INGREDIENT", "BUNCH", "PRODUCE"),
    ("MULAI_KEERAI",        "Amaranth (Mulai Keerai)",               "INGREDIENT", "BUNCH", "PRODUCE"),
    ("MURUNGAI_KEERAI",     "Drumstick Leaves (Murungai Keerai)",    "INGREDIENT", "BUNCH", "PRODUCE"),
    ("MINT",                "Mint (Pudina)",                         "INGREDIENT", "BUNCH", "PRODUCE"),
    ("RAW_BANANA",          "Raw Banana (Vazhaikai)",                "INGREDIENT", "KG",    "PRODUCE"),
    ("RAW_MANGO",           "Raw Mango (Mangai)",                    "INGREDIENT", "KG",    "PRODUCE"),
    ("LEMON",               "Lemon (Elumichai)",                     "INGREDIENT", "KG",    "PRODUCE"),
    ("GREEN_PEAS",          "Green Peas (Pacha Pattani)",            "INGREDIENT", "KG",    "PRODUCE"),
    ("BEETROOT",            "Beetroot",                              "INGREDIENT", "KG",    "PRODUCE"),
    ("SWEET_POTATO",        "Sweet Potato (Sakkaravalli Kizhangu)",  "INGREDIENT", "KG",    "PRODUCE"),
    ("TAPIOCA_CASSAVA",     "Tapioca / Cassava (Maravalli Kizhangu)","INGREDIENT", "KG",    "PRODUCE"),
    ("YAM_SENAI",           "Yam (Senai Kizhangu)",                  "INGREDIENT", "KG",    "PRODUCE"),
    ("PLANTAIN_STEM",       "Plantain Stem (Vazhaithandu)",          "INGREDIENT", "KG",    "PRODUCE"),
    ("PLANTAIN_FLOWER",     "Plantain Flower (Vazhaipoo)",           "INGREDIENT", "KG",    "PRODUCE"),
    # ── Fruits (PRODUCE) ──────────────────────────────────────
    ("BANANA_RIPE",         "Banana — ripe (Vazhaipazham)",          "INGREDIENT", "KG",    "PRODUCE"),
    ("MANGO_RIPE",          "Mango — ripe (Mangai pazham)",          "INGREDIENT", "KG",    "PRODUCE"),
    ("ORANGE",              "Orange",                                "INGREDIENT", "KG",    "PRODUCE"),
    ("APPLE",               "Apple",                                 "INGREDIENT", "KG",    "PRODUCE"),
    ("PAPAYA",              "Papaya (Pappali)",                      "INGREDIENT", "KG",    "PRODUCE"),
    ("PINEAPPLE",           "Pineapple (Annasi)",                    "INGREDIENT", "KG",    "PRODUCE"),
    ("GUAVA",               "Guava (Koyya)",                         "INGREDIENT", "KG",    "PRODUCE"),
    ("POMEGRANATE",         "Pomegranate (Mathulai)",                "INGREDIENT", "KG",    "PRODUCE"),
    ("WATERMELON",          "Watermelon (Tarbooja)",                 "INGREDIENT", "KG",    "PRODUCE"),
    ("TENDER_COCONUT",      "Tender Coconut (Elaneer)",              "INGREDIENT", "PCS",   "PRODUCE"),
    # ── Dairy (vegetarian; no eggs) ───────────────────────────
    ("TONED_MILK",          "Toned Milk",                            "INGREDIENT", "L",     "DAIRY"),
    ("BUTTER",              "Butter (Vennai)",                       "INGREDIENT", "KG",    "DAIRY"),
    ("PANEER",              "Paneer (Cottage Cheese)",               "INGREDIENT", "KG",    "DAIRY"),
    ("BUTTERMILK_MORU",     "Buttermilk (Moru)",                     "INGREDIENT", "L",     "DAIRY"),
    ("CREAM_FRESH",         "Fresh Cream",                           "INGREDIENT", "L",     "DAIRY"),
    ("CHEESE_PROCESSED",    "Processed Cheese",                      "INGREDIENT", "KG",    "DAIRY"),
    # ── Cooking oils & fats (beyond Sunflower Oil + Premium Ghee)
    ("COCONUT_OIL",         "Coconut Oil (Thengai Ennai)",           "INGREDIENT", "L",     "DRY_GOODS"),
    ("SESAME_OIL",          "Gingelly / Sesame Oil (Nallennai)",     "INGREDIENT", "L",     "DRY_GOODS"),
    ("GROUNDNUT_OIL",       "Groundnut Oil (Kadalai Ennai)",         "INGREDIENT", "L",     "DRY_GOODS"),
    ("MUSTARD_OIL",         "Mustard Oil",                           "INGREDIENT", "L",     "DRY_GOODS"),
    ("RICE_BRAN_OIL",       "Rice Bran Oil",                         "INGREDIENT", "L",     "DRY_GOODS"),
    ("OLIVE_OIL",           "Olive Oil",                             "INGREDIENT", "L",     "DRY_GOODS"),
    ("VANASPATI",           "Vanaspati / Dalda",                     "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Whole spices & seeds (beyond mustard / cumin / pepper /
    #    asafetida / dry-red-chili / fenugreek) ────────────────
    ("CARDAMOM_GREEN",      "Green Cardamom (Elaichi)",              "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CINNAMON_STICK",      "Cinnamon Sticks (Pattai)",              "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CLOVES",              "Cloves (Lavangam)",                     "INGREDIENT", "KG",    "DRY_GOODS"),
    ("STAR_ANISE",          "Star Anise (Anasi Poo)",                "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BAY_LEAVES",          "Bay Leaves (Brinji Ilai)",              "INGREDIENT", "KG",    "DRY_GOODS"),
    ("NUTMEG",              "Nutmeg (Jathikai)",                     "INGREDIENT", "KG",    "DRY_GOODS"),
    ("MACE",                "Mace (Jathipathri)",                    "INGREDIENT", "KG",    "DRY_GOODS"),
    ("SAFFRON",             "Saffron (Kungumapoo)",                  "INGREDIENT", "G",     "DRY_GOODS"),
    ("FENNEL_SEEDS",        "Fennel Seeds (Sombu / Saunf)",          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CAROM_SEEDS",         "Carom Seeds (Omam / Ajwain)",           "INGREDIENT", "KG",    "DRY_GOODS"),
    ("NIGELLA_SEEDS",       "Nigella Seeds (Karunjeeragam)",         "INGREDIENT", "KG",    "DRY_GOODS"),
    ("KASURI_METHI",        "Kasuri Methi (Dry Fenugreek Leaves)",   "INGREDIENT", "KG",    "DRY_GOODS"),
    ("STONE_FLOWER",        "Stone Flower (Kalpasi)",                "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Ground spices & masala blends ──────────────────────────
    ("TURMERIC_POWDER",     "Turmeric Powder (Manjal Podi)",         "INGREDIENT", "KG",    "DRY_GOODS"),
    ("RED_CHILI_POWDER",    "Red Chili Powder (Milagai Podi)",       "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CORIANDER_POWDER",    "Coriander Powder (Dhania Podi)",        "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CUMIN_POWDER",        "Cumin Powder (Jeera Podi)",             "INGREDIENT", "KG",    "DRY_GOODS"),
    ("PEPPER_POWDER",       "Black Pepper Powder",                   "INGREDIENT", "KG",    "DRY_GOODS"),
    ("GINGER_POWDER",       "Ginger Powder (Sukku Podi)",            "INGREDIENT", "KG",    "DRY_GOODS"),
    ("GARAM_MASALA",        "Garam Masala",                          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("SAMBAR_POWDER",       "Sambar Powder",                         "INGREDIENT", "KG",    "DRY_GOODS"),
    ("RASAM_POWDER",        "Rasam Powder",                          "INGREDIENT", "KG",    "DRY_GOODS"),
    # Biryani masala is kept because veg biryani (paneer / mushroom /
    # vegetable / kushka) is a staple of South-Indian veg kitchens;
    # Chettinad masala is kept for Chettinad-style veg dishes
    # (mushroom kuzhambu, vegetable curry). Meat-specific masalas
    # (chicken / mutton / kari) are dropped — this is a vegetarian
    # household.
    ("BIRYANI_MASALA",      "Biryani Masala",                        "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CHETTINAD_MASALA",    "Chettinad Masala",                      "INGREDIENT", "KG",    "DRY_GOODS"),
    ("VATHA_KULAMBU_PODI",  "Vatha Kulambu Powder",                  "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── South-Indian house podis ───────────────────────────────
    ("IDLI_PODI",           "Idli / Milagai Podi",                   "INGREDIENT", "KG",    "DRY_GOODS"),
    ("PARUPPU_PODI",        "Paruppu Podi",                          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("KARUVEPPILAI_PODI",   "Karuveppilai (Curry Leaves) Podi",      "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Salts ──────────────────────────────────────────────────
    ("SALT_IODIZED",        "Iodized Salt (Crystal Uppu)",           "INGREDIENT", "KG",    "DRY_GOODS"),
    ("SALT_ROCK",           "Rock Salt (Indu Uppu / Sendha Namak)",  "INGREDIENT", "KG",    "DRY_GOODS"),
    ("SALT_BLACK",          "Black Salt (Kala Namak)",               "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Nuts & dry fruits (beyond cashew) ──────────────────────
    ("PEANUTS",             "Peanuts / Groundnut (Verkadalai)",      "INGREDIENT", "KG",    "DRY_GOODS"),
    ("ALMONDS",             "Almonds (Badam)",                       "INGREDIENT", "KG",    "DRY_GOODS"),
    ("PISTACHIOS",          "Pistachios (Pista)",                    "INGREDIENT", "KG",    "DRY_GOODS"),
    ("WALNUTS",             "Walnuts (Akrod)",                       "INGREDIENT", "KG",    "DRY_GOODS"),
    ("RAISINS",             "Raisins (Kismis)",                      "INGREDIENT", "KG",    "DRY_GOODS"),
    ("DATES",               "Dates (Karjura)",                       "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Sweeteners (beyond the BoM's Jaggery/Sugar bundle) ────
    ("SUGAR_WHITE",         "Sugar (White / Refined)",               "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BROWN_SUGAR",         "Brown Sugar",                           "INGREDIENT", "KG",    "DRY_GOODS"),
    ("PALM_SUGAR",          "Palm Sugar (Panai Vellam)",             "INGREDIENT", "KG",    "DRY_GOODS"),
    ("HONEY",               "Honey",                                 "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Sauces, pastes & condiments ────────────────────────────
    ("TAMARIND_PASTE",      "Tamarind Paste",                        "INGREDIENT", "KG",    "DRY_GOODS"),
    ("TOMATO_PASTE",        "Tomato Paste / Puree",                  "INGREDIENT", "KG",    "DRY_GOODS"),
    ("COCONUT_MILK_TINNED", "Coconut Milk (canned)",                 "INGREDIENT", "L",     "DRY_GOODS"),
    ("GINGER_GARLIC_PASTE", "Ginger-Garlic Paste",                   "INGREDIENT", "KG",    "DRY_GOODS"),
    ("VINEGAR",             "Vinegar (White)",                       "INGREDIENT", "L",     "DRY_GOODS"),
    ("SOY_SAUCE",           "Soy Sauce",                             "INGREDIENT", "L",     "DRY_GOODS"),
    ("TOMATO_KETCHUP",      "Tomato Ketchup",                        "INGREDIENT", "L",     "DRY_GOODS"),
    ("CHILI_SAUCE",         "Chili Sauce",                           "INGREDIENT", "L",     "DRY_GOODS"),
    # ── Sun-dried + savory snacks (often house-made + stored) ─
    ("VATHAL_SUNDRIED",     "Vathal (sun-dried vegetables)",         "INGREDIENT", "KG",    "DRY_GOODS"),
    ("VADAGAM",             "Vadagam (tempering mix)",               "INGREDIENT", "KG",    "DRY_GOODS"),
    ("MURUKKU",             "Murukku",                               "INGREDIENT", "KG",    "DRY_GOODS"),
    ("MIXTURE",             "Mixture (savory snack)",                "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BOONDI",              "Boondi",                                "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Pickles (oorugai) ──────────────────────────────────────
    ("MANGO_PICKLE",        "Mango Pickle (Mangai Oorugai)",         "INGREDIENT", "KG",    "DRY_GOODS"),
    ("LEMON_PICKLE",        "Lemon Pickle (Elumichai Oorugai)",      "INGREDIENT", "KG",    "DRY_GOODS"),
    ("MIXED_PICKLE",        "Mixed Pickle",                          "INGREDIENT", "KG",    "DRY_GOODS"),
    ("TOMATO_THOKKU",       "Tomato Thokku",                         "INGREDIENT", "KG",    "DRY_GOODS"),
    ("GARLIC_PICKLE",       "Garlic Pickle (Poondu Oorugai)",        "INGREDIENT", "KG",    "DRY_GOODS"),
    ("INJI_THOKKU",         "Ginger Thokku (Inji Thokku)",           "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Baking & convenience ───────────────────────────────────
    ("BAKING_SODA",         "Baking Soda",                           "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BAKING_POWDER",       "Baking Powder",                         "INGREDIENT", "KG",    "DRY_GOODS"),
    ("YEAST_INSTANT",       "Instant Yeast",                         "INGREDIENT", "KG",    "DRY_GOODS"),
    ("CUSTARD_POWDER",      "Custard Powder",                        "INGREDIENT", "KG",    "DRY_GOODS"),
    ("BREAD",               "Bread (loaf)",                          "INGREDIENT", "PCS",   "DRY_GOODS"),
    ("BUN_PAV",             "Bun / Pav",                             "INGREDIENT", "PCS",   "DRY_GOODS"),
    # ── Beverages & drink mixes (used as ingredients) ──────────
    ("COFFEE_FILTER_POWDER","Coffee Powder (Filter)",                "INGREDIENT", "KG",    "BEVERAGE"),
    ("COFFEE_INSTANT",      "Instant Coffee",                        "INGREDIENT", "KG",    "BEVERAGE"),
    ("TEA_LEAVES",          "Tea Leaves",                            "INGREDIENT", "KG",    "BEVERAGE"),
    ("TEA_BAGS",            "Tea Bags",                              "INGREDIENT", "PCS",   "BEVERAGE"),
    ("COCOA_POWDER",        "Cocoa Powder",                          "INGREDIENT", "KG",    "BEVERAGE"),
    ("HEALTH_DRINK_POWDER", "Health Drink Powder (Boost / Horlicks)","INGREDIENT", "KG",    "BEVERAGE"),
    # ── Vegetarian protein substitutes (the kitchen is veg & egg-
    #    free; soya chunks + mushroom are the staple stand-ins) ──
    ("SOYA_CHUNKS",         "Soya Chunks / Meal Maker",              "INGREDIENT", "KG",    "DRY_GOODS"),
    # ── Kitchen consumables (operating supplies — type=RAW) ───
    ("BANANA_LEAF",         "Banana Leaves (whole, for serving)",    "RAW",        "PCS",   "KIT_CONSUM"),
    ("DISPOSABLE_PLATES",   "Disposable Plates",                     "RAW",        "PCS",   "KIT_CONSUM"),
    ("DISPOSABLE_CUPS",     "Disposable Cups",                       "RAW",        "PCS",   "KIT_CONSUM"),
    ("ALUMINUM_FOIL",       "Aluminum Foil (roll)",                  "RAW",        "PCS",   "KIT_CONSUM"),
    ("CLING_FILM",          "Cling Film (roll)",                     "RAW",        "PCS",   "KIT_CONSUM"),
    ("TISSUE_KITCHEN",      "Kitchen Tissue Roll",                   "RAW",        "PCS",   "KIT_CONSUM"),
    ("DISHWASH_LIQUID",     "Dishwash Liquid",                       "RAW",        "L",     "KIT_CONSUM"),
    ("HAND_WASH",           "Hand Wash",                             "RAW",        "L",     "KIT_CONSUM"),
    ("FLOOR_CLEANER",       "Floor Cleaner",                         "RAW",        "L",     "KIT_CONSUM"),
    ("DETERGENT_POWDER",    "Detergent Powder",                      "RAW",        "KG",    "KIT_CONSUM"),
    ("GARBAGE_BAGS",        "Garbage Bags",                          "RAW",        "PCS",   "KIT_CONSUM"),
]


# Dishes (sales-side menu items). Tagged ``DISH`` category.
# (code, name, base_uom_code).
_DISHES: list[tuple[str, str, str]] = [
    # Breakfast tiffin (per-plate / per-piece)
    ("DISH_IDLI",            "Idli (plate)",                  "PCS"),
    ("DISH_MEDU_VADA",       "Medu Vada (plate)",             "PCS"),
    ("DISH_DOSA_GHEE",       "Ghee Masala Dosa",              "PCS"),
    ("DISH_PONGAL",          "Ghee Pongal",                   "PCS"),
    ("DISH_RAVA_KICHADI",    "Rava Kichadi",                  "PCS"),
    # Accompaniments (sold standalone too)
    ("DISH_TIFFIN_SAMBAR",   "Tiffin Sambar",                 "PCS"),
    ("DISH_COCONUT_CHUTNEY", "Coconut Chutney",               "PCS"),
    ("DISH_KARA_CHUTNEY",    "Kara Chutney (Red Chutney)",    "PCS"),
    ("DISH_POTATO_MASALA",   "Potato Masala (Aloo Sabzi)",    "PCS"),
    # Lunch
    ("DISH_LUNCH_MEALS",     "South Indian Lunch Meals",      "PCS"),
]


# BoMs — one entry per dish that has quantified inputs in the JSON.
# Each line: (ingredient_code, qty, uom_code, purpose_note).
# Per-line ``scrap_pct = 10`` bakes in the 10-12 % wastage buffer
# from the JSON's ``execution_parameters``. BoM ``output_qty = 100``
# matches the JSON scaling (qty fields are "for 100 pax").
_BOMS: list[tuple[str, str, str, list[tuple[str, str, str, str]]]] = [
    # (bom_code, bom_name, dish_code, lines)
    (
        "BOM_IDLI_100",
        "Idli — 100 plates",
        "DISH_IDLI",
        [
            ("IDLI_RICE",       "6.5",  "KG",    "Idli batter base"),
            ("URAD_DAL",        "1.75", "KG",    "Idli batter binding and fluffiness"),
            ("TOOR_DAL",        "2.5",  "KG",    "Tiffin Sambar base"),
            ("COCONUT_WHOLE",   "20",   "PCS",   "Coconut Chutney base (~3 kg grated)"),
            ("POTUKADALAI",     "0.75", "KG",    "Chutney binding"),
            ("SAMBAR_ONIONS",   "1.5",  "KG",    "Sambar flavor profiling"),
            ("TOMATOES",        "2.0",  "KG",    "Sambar acidity and body"),
            ("REFINED_SUN_OIL", "1.5",  "L",     "Tempering + greasing idli plates"),
            ("GREEN_CHILIES",   "0.75", "KG",    "Chutney and Sambar heat"),
            ("MUSTARD_SEEDS",   "0.15", "KG",    "Tempering — as required for bulk"),
            ("CURRY_LEAVES",    "3",    "BUNCH", "Tempering — as required for bulk"),
            ("CORIANDER",       "3",    "BUNCH", "Garnish — as required for bulk"),
            ("ASAFETIDA",       "0.05", "KG",    "Tempering — as required for bulk"),
        ],
    ),
    (
        "BOM_MEDU_VADA_100",
        "Medu Vada — 100 plates (2 pieces / person)",
        "DISH_MEDU_VADA",
        [
            ("URAD_DAL",        "6.0",  "KG",    "Vada batter (high-density grind)"),
            ("REFINED_SUN_OIL", "7.0",  "L",     "Deep frying — pool consumption + turnover wastage"),
            ("ONIONS",          "1.5",  "KG",    "Finely chopped for batter mix"),
            ("GREEN_CHILIES",   "0.5",  "KG",    "Finely chopped for batter mix"),
            ("GINGER",          "0.4",  "KG",    "Finely chopped for batter mix"),
            ("BLACK_PEPPER",    "0.15", "KG",    "Whole spices crushed into batter"),
            ("CUMIN_SEEDS",     "0.15", "KG",    "Whole spices crushed into batter"),
            ("CURRY_LEAVES",    "5",    "BUNCH", "Batter aromatics"),
            ("CORIANDER",       "5",    "BUNCH", "Batter aromatics"),
            ("TOOR_DAL",        "2.5",  "KG",    "Tiffin Sambar base"),
            ("COCONUT_WHOLE",   "20",   "PCS",   "Coconut Chutney base"),
        ],
    ),
    (
        "BOM_DOSA_GHEE_100",
        "Ghee Masala Dosa — 100 dosas",
        "DISH_DOSA_GHEE",
        [
            ("IDLI_RICE",       "5.5",  "KG",    "Dosa batter body"),
            ("RAW_RICE_SONA",   "1.5",  "KG",    "Crispness component"),
            ("URAD_DAL",        "1.75", "KG",    "Batter fermentation + structure"),
            ("CHANA_DAL",       "0.5",  "KG",    "Hotel-golden colour profile"),
            ("FENUGREEK",       "0.25", "KG",    "Aroma + crisp texture"),
            ("POTATOES",        "8.0",  "KG",    "Aloo Masala stuffing"),
            ("ONIONS",          "6.0",  "KG",    "Potato Masala (4kg) + Kara Chutney base (2kg)"),
            ("TOMATOES",        "2.0",  "KG",    "Kara Chutney base"),
            ("GHEE",            "3.5",  "L",     "Tawa roasting (~30-35 ml / dosa)"),
            ("DRY_RED_CHILI",   "0.5",  "KG",    "Kara Chutney deep-red profile"),
            ("TOOR_DAL",        "2.5",  "KG",    "Tiffin Sambar base"),
            ("COCONUT_WHOLE",   "20",   "PCS",   "Coconut Chutney base"),
        ],
    ),
    (
        "BOM_PONGAL_100",
        "Ghee Pongal — 100 bowls",
        "DISH_PONGAL",
        [
            ("RAW_RICE_SONA",   "6.0",  "KG",    "Pongal grain structure"),
            ("MOONG_DAL",       "4.0",  "KG",    "Lentil creaminess"),
            ("GHEE",            "2.5",  "L",     "Cooking fat + rendering cashew/spices"),
            ("CASHEW",          "0.75", "KG",    "Rich garnish texture"),
            ("BLACK_PEPPER",    "0.25", "KG",    "Whole seasoning cracked"),
            ("CUMIN_SEEDS",     "0.3",  "KG",    "Tempering aroma base"),
            ("GINGER",          "0.6",  "KG",    "Finely crushed internal seasoning"),
            ("CURRY_LEAVES",    "8",    "BUNCH", "Tempering component"),
            ("TOOR_DAL",        "2.5",  "KG",    "Tiffin Sambar base"),
            ("COCONUT_WHOLE",   "20",   "PCS",   "Coconut Chutney base"),
        ],
    ),
    (
        "BOM_RAVA_KICHADI_100",
        "Rava Kichadi — 100 servings",
        "DISH_RAVA_KICHADI",
        [
            ("BOMBAY_RAVA",     "7.0",  "KG",    "Kichadi roasted grain base"),
            ("MIXED_VEG_KICH",  "5.0",  "KG",    "Diced vegetable inclusions"),
            ("ONIONS",          "3.5",  "KG",    "Sautéing base matrix"),
            ("TOMATOES",        "1.5",  "KG",    "Soft moisture + acidity"),
            ("REFINED_SUN_OIL", "3.0",  "L",     "Primary roasting medium"),
            ("GHEE",            "1.0",  "L",     "Finishing glossy polish"),
            ("GREEN_CHILIES",   "0.6",  "KG",    "Sautéed heat dynamic"),
            ("GINGER",          "0.5",  "KG",    "Finely minced digestive spice"),
            ("CASHEW",          "0.4",  "KG",    "Hotel-style golden crunch garnish"),
            ("TOOR_DAL",        "2.5",  "KG",    "Tiffin Sambar base"),
            ("COCONUT_WHOLE",   "20",   "PCS",   "Coconut Chutney base"),
        ],
    ),
    (
        "BOM_LUNCH_MEALS_100",
        "South Indian Lunch Meals — 100 thalis",
        "DISH_LUNCH_MEALS",
        [
            ("BOILED_RICE",     "15.0", "KG",    "Main serving (~150g raw / person)"),
            ("TOOR_DAL",        "6.0",  "KG",    "Sambar (4.5) + Rasam (0.5) + Paruppu (1.0)"),
            ("CHANA_DAL",       "2.0",  "KG",    "Kootu varieties + tempering"),
            ("SAMBAR_ONIONS",   "4.0",  "KG",    "Thick restaurant-style Sambar"),
            ("TOMATOES",        "5.0",  "KG",    "Sambar / Rasam / Kara Kuzhambu"),
            ("SAMBAR_VEG",      "8.0",  "KG",    "Drumstick / Pumpkin / Carrot / Radish"),
            ("PORIYAL_VEG",     "10.0", "KG",    "Single variety or split 5+5"),
            ("KOOTU_VEG",       "6.0",  "KG",    "Thick coconut-lentil side"),
            ("COCONUT_WHOLE",   "30",   "PCS",   "Poriyal topping + Kootu paste"),
            ("TAMARIND",        "2.5",  "KG",    "Sambar / Rasam / Vatha Kuzhambu intensity"),
            ("REFINED_SUN_OIL", "5.0",  "L",     "Appalam fry + Poriyal tempering + Kuzhambu"),
            ("GHEE",            "1.0",  "L",     "With hot rice + Payasam"),
            ("CURD_THICK",      "15.0", "L",     "Curd rice / final course"),
            ("APPALAM",         "120",  "PCS",   "100 + 20 breakage buffer"),
            ("JAGGERY_SUGAR",   "3.5",  "KG",    "Payasam sweet course"),
            ("VERMICELLI",      "2.0",  "KG",    "Semiya Payasam"),
            ("MILK_FULL",       "8.0",  "L",     "Payasam base"),
            ("MUSTARD_SEEDS",   "0.5",  "KG",    "Pantry — tempering"),
            ("CUMIN_SEEDS",     "0.5",  "KG",    "Pantry — Rasam / tempering"),
            ("BLACK_PEPPER",    "0.5",  "KG",    "Pantry — Rasam / Pongal"),
            ("ASAFETIDA",       "0.5",  "KG",    "Pantry — sambar / kuzhambu"),
        ],
    ),
]


# Recipe placeholders — one per dish so a cook can layer in steps
# later. ``selector`` carries the menu accompaniments as metadata.
_RECIPES: list[tuple[str, str, str, list[str]]] = [
    # (recipe_code, recipe_name, dish_code, accompaniments)
    ("RCP_IDLI",            "Idli — South Indian Tiffin",       "DISH_IDLI",
     ["Tiffin Sambar", "Coconut Chutney"]),
    ("RCP_MEDU_VADA",       "Medu Vada — Crispy Lentil Vada",   "DISH_MEDU_VADA",
     ["Tiffin Sambar", "Coconut Chutney"]),
    ("RCP_DOSA_GHEE",       "Ghee Masala Dosa",                 "DISH_DOSA_GHEE",
     ["Potato Masala", "Tiffin Sambar", "Coconut Chutney", "Kara Chutney"]),
    ("RCP_PONGAL",          "Ghee Pongal — Hotel Style",        "DISH_PONGAL",
     ["Tiffin Sambar", "Coconut Chutney"]),
    ("RCP_RAVA_KICHADI",    "Rava Kichadi — Vegetable",         "DISH_RAVA_KICHADI",
     ["Tiffin Sambar", "Coconut Chutney"]),
    ("RCP_LUNCH_MEALS",     "South Indian Lunch Meals (Thali)", "DISH_LUNCH_MEALS",
     ["Rice", "Sambar", "Rasam", "Vatthal Kuzhambu", "Kootu", "Poriyal",
      "Curd", "Appalam", "Payasam"]),
]


# ---------------------------------------------------------------------------
# Engine + tenant resolution
# ---------------------------------------------------------------------------


def _engine():
    s = get_settings()
    url = s.database_url_test if os.environ.get("V2DTEX_USE_TEST_DB") == "1" else s.database_url
    return create_engine(url, future=True)


def _get_tenant(session: Session, code: str) -> Tenant:
    tenant = session.execute(
        select(Tenant).where(Tenant.code == code)
    ).scalar_one_or_none()
    if tenant is None:
        raise SystemExit(f"tenant {code!r} not found")
    return tenant


# ---------------------------------------------------------------------------
# Seeders (each idempotent)
# ---------------------------------------------------------------------------


def _ensure_uoms(session: Session, *, tenant_id: UUID) -> dict[str, UUID]:
    """Return a code → uom_id map, creating any missing UoMs first."""
    existing = {
        u.code: u.id for u in session.execute(
            select(Uom).where(Uom.tenant_id == tenant_id)
        ).scalars().all()
    }
    for code, name, dim, is_base in _EXTRA_UOMS:
        if code in existing:
            continue
        u = Uom(tenant_id=tenant_id, code=code, name=name, dimension=dim, is_base=is_base)
        session.add(u)
        session.flush()
        existing[code] = u.id
    return existing


def _ensure_categories(
    session: Session, *, tenant_id: UUID, tenant: Tenant,
) -> dict[str, UUID]:
    """Make sure the kitchen + common categories exist (safe to call
    against any tenant; ``seed_item_categories`` skips duplicates)."""
    biz = normalize_business_types((tenant.settings or {}).get("business_types"))
    if "kitchen" not in biz:
        # The script still seeds the kitchen categories so the
        # ingredients have somewhere to land — but warn loudly so the
        # operator knows the tenant.settings is out of sync.
        print(
            f"NOTE: tenant.business_types = {biz!r} — "
            "does not include 'kitchen'. Seeding kitchen categories "
            "anyway; consider adding 'kitchen' via PATCH "
            "/platform/tenants/{id}.",
            file=sys.stderr,
        )
    seed_item_categories(
        session, tenant_id=tenant_id,
        business_types=list(set(biz) | {"kitchen"}),
    )
    return {
        c.code: c.id for c in session.execute(
            select(ItemCategory).where(ItemCategory.tenant_id == tenant_id)
        ).scalars().all()
    }


def _ensure_product(
    session: Session,
    *,
    tenant_id: UUID,
    code: str,
    name: str,
    type_enum: str,
    base_uom_id: UUID,
    category_id: UUID | None,
    usable_as_sales: bool = False,
    usable_as_raw_material: bool = False,
) -> tuple[MM.Product, MM.ProductVariant]:
    """Create the product + a default ``-V1`` variant if absent.
    Returns ``(product, variant)``. Idempotent on ``(tenant_id, code)``."""
    existing = session.execute(
        select(MM.Product).where(
            MM.Product.tenant_id == tenant_id, MM.Product.code == code,
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = MM.Product(
            tenant_id=tenant_id, code=code, name=name,
            type=type_enum, base_uom_id=base_uom_id,
            category_id=category_id,
            lifecycle="ACTIVE", is_active=True,
            usable_as_sales=usable_as_sales,
            usable_as_raw_material=usable_as_raw_material,
        )
        session.add(existing)
        session.flush()
    else:
        # Backfill category linkage on re-runs (e.g. catalog upgrade).
        if existing.category_id is None and category_id is not None:
            existing.category_id = category_id

    variant_code = f"{code}-V1"
    variant = session.execute(
        select(MM.ProductVariant).where(
            MM.ProductVariant.tenant_id == tenant_id,
            MM.ProductVariant.code == variant_code,
        )
    ).scalar_one_or_none()
    if variant is None:
        variant = MM.ProductVariant(
            tenant_id=tenant_id, product_id=existing.id,
            code=variant_code, name=name, base_uom_id=base_uom_id,
            lifecycle="ACTIVE", is_active=True,
        )
        session.add(variant)
        session.flush()
    return existing, variant


def _seed_ingredients_and_dishes(
    session: Session,
    *,
    tenant_id: UUID,
    uoms: dict[str, UUID],
    cats: dict[str, UUID],
) -> dict[str, UUID]:
    """Returns a code → variant_id map for every product the BoMs need."""
    variant_by_code: dict[str, UUID] = {}
    # The BoM-linked ingredients first (these are the codes the BoM
    # lines reference), then the broader South-Indian household
    # pantry on top. Same shape, same call — the pantry just isn't
    # referenced by any current BoM. The variant map carries both so
    # future BoMs can attach to either set without re-seeding.
    for source in (_INGREDIENTS, _PANTRY):
        for code, name, type_enum, uom_code, cat_code in source:
            _, v = _ensure_product(
                session, tenant_id=tenant_id,
                code=code, name=name, type_enum=type_enum,
                base_uom_id=uoms[uom_code],
                category_id=cats.get(cat_code) or cats.get("INGREDIENT"),
                usable_as_raw_material=True,
            )
            variant_by_code[code] = v.id

    dish_cat_id = cats.get("DISH")
    for code, name, uom_code in _DISHES:
        _, v = _ensure_product(
            session, tenant_id=tenant_id,
            code=code, name=name, type_enum="DISH",
            base_uom_id=uoms[uom_code],
            category_id=dish_cat_id,
            usable_as_sales=True,
        )
        variant_by_code[code] = v.id
    return variant_by_code


def _seed_boms(
    session: Session,
    *,
    tenant_id: UUID,
    uoms: dict[str, UUID],
    variants: dict[str, UUID],
) -> int:
    """Idempotently insert one BoM + lines per dish. Returns the
    number of BoMs created in this run (not lines)."""
    created = 0
    for bom_code, bom_name, dish_code, lines in _BOMS:
        existing = session.execute(
            select(MM.Bom).where(
                MM.Bom.tenant_id == tenant_id, MM.Bom.code == bom_code,
            )
        ).scalar_one_or_none()
        if existing is not None:
            continue

        dish_variant_id = variants.get(dish_code)
        if dish_variant_id is None:
            print(f"WARN: dish {dish_code!r} not found, skipping BoM {bom_code}", file=sys.stderr)
            continue
        # Fetch the variant to find its product_id (Bom requires both).
        dish_variant = session.get(MM.ProductVariant, dish_variant_id)
        if dish_variant is None:
            continue

        bom = MM.Bom(
            tenant_id=tenant_id,
            code=bom_code, name=bom_name,
            product_id=dish_variant.product_id,
            product_variant_id=dish_variant.id,
            # output_qty=100 keeps the JSON's "for 100 pax" math
            # working verbatim through the existing MMI-X explosion.
            output_qty=Decimal("100"),
            is_default=True, is_active=True,
        )
        session.add(bom)
        session.flush()

        for seq, (ing_code, qty, uom_code, note) in enumerate(lines, start=1):
            comp_id = variants.get(ing_code)
            if comp_id is None:
                print(f"WARN: ingredient {ing_code!r} not found for {bom_code}", file=sys.stderr)
                continue
            line = MM.BomLine(
                tenant_id=tenant_id,
                bom_id=bom.id, sequence=seq,
                component_variant_id=comp_id,
                qty=Decimal(qty),
                uom_id=uoms[uom_code],
                # 10 % scrap covers the JSON's 10-12 % wastage buffer
                # across every line — adjust per-line later if needed.
                scrap_pct=Decimal("10"),
            )
            session.add(line)
            # Note: BomLine in this codebase has no ``notes`` column;
            # the purpose / allocation hint from the JSON is captured
            # implicitly by ``sequence`` order + the ingredient name.
            _ = note
        created += 1
    session.flush()
    return created


def _seed_recipes(
    session: Session,
    *,
    tenant_id: UUID,
    variants: dict[str, UUID],
) -> int:
    """One placeholder COOKING recipe per dish so the cook can layer
    in steps + temperatures later. Returns count created."""
    created = 0
    for rcp_code, rcp_name, dish_code, accompaniments in _RECIPES:
        existing = session.execute(
            select(MM.Recipe).where(
                MM.Recipe.tenant_id == tenant_id, MM.Recipe.code == rcp_code,
            )
        ).scalar_one_or_none()
        if existing is not None:
            continue
        dish_variant_id = variants.get(dish_code)
        if dish_variant_id is None:
            continue
        dish_variant = session.get(MM.ProductVariant, dish_variant_id)
        if dish_variant is None:
            continue
        session.add(MM.Recipe(
            tenant_id=tenant_id,
            code=rcp_code, name=rcp_name, kind="COOKING",
            product_id=dish_variant.product_id,
            product_variant_id=dish_variant.id,
            # Selector carries the accompaniments + standard portion
            # (100 pax) so a downstream service can render a menu
            # card without re-querying.
            selector={"accompaniments": accompaniments, "portion_pax": 100},
            status="ACTIVE",
            is_default=True,
        ))
        created += 1
    session.flush()
    return created


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def seed(*, tenant_code: str) -> dict:
    engine = _engine()
    with Session(engine, expire_on_commit=False) as session:
        tenant = _get_tenant(session, tenant_code)
        session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant.id)},
        )

        uoms = _ensure_uoms(session, tenant_id=tenant.id)
        cats = _ensure_categories(session, tenant_id=tenant.id, tenant=tenant)
        variants = _seed_ingredients_and_dishes(
            session, tenant_id=tenant.id, uoms=uoms, cats=cats,
        )
        boms = _seed_boms(
            session, tenant_id=tenant.id, uoms=uoms, variants=variants,
        )
        recipes = _seed_recipes(
            session, tenant_id=tenant.id, variants=variants,
        )
        session.commit()
        return {
            "tenant_id": str(tenant.id),
            "ingredients": len(_INGREDIENTS),
            "pantry": len(_PANTRY),
            "dishes": len(_DISHES),
            "boms_created_this_run": boms,
            "recipes_created_this_run": recipes,
        }


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        description="Seed a KITCHEN-vertical tenant with the canonical "
        "South-Indian breakfast + lunch catalogue (items, BoMs, recipes).",
    )
    p.add_argument("--tenant-code", required=True,
                   help="Existing tenant.code (e.g. DEMO).")
    args = p.parse_args(argv)
    print(seed(tenant_code=args.tenant_code))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
