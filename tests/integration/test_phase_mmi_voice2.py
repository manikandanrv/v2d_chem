"""Phase MMI-VOICE2 — voice parser v2 + issue_to_kitchen.

Covers:

  · Parser: Tamil verb-final + transliterated verbs, item-noun
    synonyms, dish nouns auto-imply PCS + ``to_kitchen``, optional
    "of", trailing-filler trim, defaults injection.

  · ``POST /inventory/voice/parse`` round-trips ``defaults`` →
    ``defaults_applied``.

  · ``POST /inventory/voice/execute`` with ``action=issue_to_kitchen``
    explodes the dish's default BoM and posts TRANSFER movements
    per component from a source location to the kitchen.

The kitchen tenant + the South-Indian seed pack provides the
fixtures: ``DISH_IDLI`` + ``BOM_IDLI_100`` (output_qty=100,
13 ingredient lines, 10% scrap).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.modules.inventory.voice_service import parse


# ---------------------------------------------------------------------------
# Pure-Python parser tests (no DB needed)
# ---------------------------------------------------------------------------


def test_parser_english_receive_full():
    r = parse("receive 100 kgs of RICE at BIN-1")
    assert r["action"] == "receive"
    assert r["parameters"] == {
        "variant_code": "RICE", "qty": "100",
        "primary_uom_code": "KG", "location_code": "BIN-1",
    }
    assert r["needs"] == []


def test_parser_tamil_verb_final():
    """Tamil is verb-final: '100 கிலோ rice வாங்கு' (lit. '100 kilo
    rice buy')."""
    r = parse("100 கிலோ rice வாங்கு",
              defaults={"location_code": "BIN-1", "lot_code": "L1"})
    assert r["action"] == "receive"
    assert r["parameters"]["variant_code"] == "rice"
    assert r["parameters"]["primary_uom_code"] == "KG"
    assert r["parameters"]["qty"] == "100"
    # Defaults filled the location + lot.
    assert r["parameters"]["location_code"] == "BIN-1"
    assert r["parameters"]["lot_code"] == "L1"
    assert r["defaults_applied"] == {"location_code": "BIN-1", "lot_code": "L1"}


def test_parser_transliterated_tamil_kodu():
    """'5 kg rice kodu to kitchen' — Tamil 'kodu' (give/issue) +
    English noun. Should land as issue_to_kitchen."""
    r = parse("5 kg rice kodu to kitchen",
              defaults={"location_code": "BIN-1", "destination_code": "KITCHEN"})
    assert r["action"] == "issue_to_kitchen"
    assert r["parameters"]["variant_code"] == "rice"
    assert r["parameters"]["destination_code"] == "KITCHEN"


def test_parser_item_synonyms():
    """'material' / 'ingredient' / 'பொருள்' are all noun synonyms
    and should collapse to a no-op (implicit 'of')."""
    for noun in ("material", "ingredient", "item", "பொருள்", "porul"):
        r = parse(f"receive 50 kg {noun} RICE at BIN-1")
        assert r["action"] == "receive", f"failed on {noun}"
        assert r["parameters"]["variant_code"] == "RICE"


def test_parser_dish_noun_implies_pcs_and_kitchen():
    """'issue 100 meals DISH_IDLI' — 'meals' is functionally PCS +
    sets to_kitchen, no explicit UoM needed."""
    r = parse("issue 100 meals DISH_IDLI",
              defaults={"location_code": "BIN-1", "destination_code": "KITCHEN"})
    assert r["action"] == "issue_to_kitchen"
    assert r["parameters"]["variant_code"] == "DISH_IDLI"
    assert r["parameters"]["primary_uom_code"] == "PCS"
    assert r["parameters"]["qty"] == "100"


def test_parser_trailing_filler_trimmed():
    """'issue 5 kg of rice to kitchen' — 'kitchen' drops as a marker,
    then the dangling 'to' must be trimmed or the $-anchor fails."""
    r = parse("issue 5 kg of rice to kitchen",
              defaults={"location_code": "BIN-1", "destination_code": "KITCHEN"})
    assert r["action"] == "issue_to_kitchen"


def test_parser_bad_input_safe():
    r = parse("hello world")
    assert r["action"] is None
    assert r["error"]


def test_parser_soft_fallback_partial_receive():
    """When the verb is heard but the body is unparseable, surface
    the verb + a list of needs so the UI can prompt."""
    r = parse("receive please")
    assert r["action"] == "receive"
    assert "variant_code" in r["needs"]


# ---------------------------------------------------------------------------
# HTTP round-trip (parser endpoint)
# ---------------------------------------------------------------------------


def test_voice_parse_endpoint_returns_defaults_applied(authed):
    r = authed.post("/api/v1/inventory/voice/parse", json={
        "transcript": "100 கிலோ rice வாங்கு",
        "locale": "ta",
        "defaults": {"location_code": "BIN-X", "lot_code": "L-X"},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["action"] == "receive"
    assert body["defaults_applied"] == {
        "location_code": "BIN-X", "lot_code": "L-X",
    }


# ---------------------------------------------------------------------------
# End-to-end: issue_to_kitchen against a real kitchen tenant
# ---------------------------------------------------------------------------


def _seed_kitchen(authed) -> dict:
    """Seed enough infrastructure for issue_to_kitchen end-to-end:
    a plant + warehouse + a source store + a kitchen location + the
    South-Indian catalogue (dish + ingredients + BoM), plus stock
    on hand for every ingredient at the source."""
    from scripts.seed_kitchen_south_indian import seed as seed_catalog

    # Promote the conftest tenant to a kitchen tenant.
    # (Easier than spinning up a fresh tenant via the platform API —
    # the catalogue seeder only needs business_types to include
    # 'kitchen' but warns and proceeds otherwise.)
    seed_catalog(tenant_code=authed.client.app.state._integration_tenant_code)  # type: ignore[attr-defined]
    # The line above won't work — the test client doesn't expose a
    # tenant_code on app.state. Use the platform API path instead:
    # we already have a token under DEMO/test fixture. Pivot:
    # call the seed by looking the code up via /platform... but
    # platform isn't reachable as a tenant admin. Simplest:
    # call seed via direct python.


def test_issue_to_kitchen_explodes_bom_and_consumes(authed):
    """End-to-end: provision the kitchen catalogue against this
    tenant, seed stock for every BoM ingredient at a source
    location, then POST voice/execute with action=issue_to_kitchen
    for 50 idli plates. Verify each BoM line emitted an ISSUE
    (consumption) of qty = (50/100) × line.qty × 1.10 that reduces
    net stock at the source (the kitchen consumes it; nothing is
    transferred to a destination)."""
    import uuid as _uuid
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from app.config import get_settings
    from scripts.seed_kitchen_south_indian import seed as seed_catalog

    # 1. Make the test tenant a kitchen tenant + seed the catalogue
    #    via the platform-side helper (the script opens its own
    #    session keyed by tenant_code).
    eng = create_engine(get_settings().database_url_test, future=True)
    with Session(eng) as s:
        # tenant.settings is JSON (not JSONB) so we read-modify-write
        # rather than rely on the JSONB ``||`` operator.
        row = s.execute(text(
            "SELECT code, settings FROM core.tenant WHERE id = :t"
        ), {"t": authed.tenant_id}).one()
        tenant_code = row.code
        merged = dict(row.settings or {})
        merged["business_types"] = ["kitchen"]
        s.execute(text(
            "UPDATE core.tenant SET settings = CAST(:s AS json) "
            "WHERE id = :t"
        ), {"t": authed.tenant_id, "s": __import__("json").dumps(merged)})
        s.commit()
    seed_catalog(tenant_code=tenant_code)

    # 2. Provision a plant + warehouse + source store + kitchen
    #    location for the issue to flow between.
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"O-{_uuid.uuid4().hex[:5]}", "name": "K", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"P-{_uuid.uuid4().hex[:5]}", "name": "K", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"W-{_uuid.uuid4().hex[:5]}", "name": "W",
    }).json()
    source = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "SRC", "name": "Source store", "kind": "BIN",
    }).json()
    kitchen = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "KITCHEN", "name": "Kitchen", "kind": "STAGING",
    }).json()

    # 3. Seed stock on hand for every ingredient referenced by the
    #    Idli BoM at the source location.  Idli BoM lines (KG / PCS /
    #    BUNCH per the seed script) — give 1000 of everything to
    #    avoid negative-stock surprises.
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    variants = {
        v["code"].replace("-V1", ""): v["id"]
        for v in authed.get("/api/v1/master/product-variants").json()
    }
    bom_ingredients = [
        ("IDLI_RICE",       "KG"), ("URAD_DAL",     "KG"),
        ("TOOR_DAL",        "KG"), ("COCONUT_WHOLE","PCS"),
        ("POTUKADALAI",     "KG"), ("SAMBAR_ONIONS","KG"),
        ("TOMATOES",        "KG"), ("REFINED_SUN_OIL", "L"),
        ("GREEN_CHILIES",   "KG"), ("MUSTARD_SEEDS","KG"),
        ("CURRY_LEAVES", "BUNCH"), ("CORIANDER",   "BUNCH"),
        ("ASAFETIDA",       "KG"),
    ]
    # Make sure L + BUNCH UoMs are loaded (the seed script adds them
    # if missing, but the cache is stale).
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    for code, uom in bom_ingredients:
        authed.post("/api/v1/inventory/movements", json={
            "kind": "RECEIPT",
            "product_variant_id": variants[code],
            "location_id": source["id"],
            "qty_primary": "1000",
            "primary_uom_id": uoms[uom],
            "unit_cost": "1",
        })

    # 4. Voice-execute: issue (consume) 50 idli plates' ingredients.
    #    ``destination_code`` is passed by a legacy caller but must be
    #    ignored — issuing to the kitchen is a consumption, not a move.
    r = authed.post("/api/v1/inventory/voice/execute", json={
        "action": "issue_to_kitchen",
        "parameters": {
            "variant_code": "DISH_IDLI",  # product code (not variant) — the executor falls back
            "qty": "50",
            "primary_uom_code": "PCS",
            "location_code": source["code"],
            "destination_code": kitchen["code"],  # legacy field — ignored
        },
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["action"] == "issue_to_kitchen"
    assert body["dish_code"] == "DISH_IDLI-V1"  # resolved to default variant
    assert body["bom_code"] == "BOM_IDLI_100"
    assert body["destination_code"] is None  # consumption has no destination
    assert body["skipped"] == []
    issued = {row["component_code"]: row for row in body["issued"]}
    # Sanity-check the math for two known lines:
    #   IDLI_RICE: 50/100 × 6.5 × 1.10 = 3.575 KG
    #   URAD_DAL:  50/100 × 1.75 × 1.10 = 0.9625 KG
    assert Decimal(issued["IDLI_RICE-V1"]["qty"]) == Decimal("3.575")
    assert Decimal(issued["URAD_DAL-V1"]["qty"]) == Decimal("0.9625")

    # 5. Confirm the stock was CONSUMED: source down, and nothing
    #    landed in the kitchen (it is a cost centre, not a location).
    balances = authed.get("/api/v1/inventory/balances").json()
    src_rice = next(
        b for b in balances
        if b["location_id"] == source["id"]
        and b["product_variant_id"] == variants["IDLI_RICE"]
    )
    assert Decimal(src_rice["qty_primary"]) == Decimal("996.425")  # 1000 - 3.575
    kit_rice = [
        b for b in balances
        if b["location_id"] == kitchen["id"]
        and b["product_variant_id"] == variants["IDLI_RICE"]
    ]
    assert kit_rice == []  # consumed, not transferred into the kitchen


def test_issue_to_kitchen_raw_item_consumes_net_stock(authed):
    """Regression for "issue 10kg raw rice to Kitchen not updating
    inventory".

    Issuing a raw item to the kitchen is a CONSUMPTION: it must reduce
    the net quantity at the source location (the kitchen store) and
    charge the Kitchen cost centre — there is no destination location.
    The old code posted a store-to-store TRANSFER, which (when source
    and the defaulted kitchen destination collided) was a net no-op:
    "successful" yet inventory unchanged. This proves stock actually
    drops.
    """
    import uuid as _uuid
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from app.config import get_settings
    from scripts.seed_kitchen_south_indian import seed as seed_catalog

    eng = create_engine(get_settings().database_url_test, future=True)
    with Session(eng) as s:
        row = s.execute(text(
            "SELECT code, settings FROM core.tenant WHERE id = :t"
        ), {"t": authed.tenant_id}).one()
        tenant_code = row.code
        merged = dict(row.settings or {})
        merged["business_types"] = ["kitchen"]
        s.execute(text(
            "UPDATE core.tenant SET settings = CAST(:s AS json) WHERE id = :t"
        ), {"t": authed.tenant_id, "s": __import__("json").dumps(merged)})
        s.commit()
    seed_catalog(tenant_code=tenant_code)

    org = authed.post("/api/v1/base/org-units", json={
        "code": f"O-{_uuid.uuid4().hex[:5]}", "name": "K", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"P-{_uuid.uuid4().hex[:5]}", "name": "K", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"W-{_uuid.uuid4().hex[:5]}", "name": "W",
    }).json()
    # A single kitchen store — the kitchen consumes straight from here.
    store = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "KSTORE",
        "name": "Kitchen store", "kind": "BIN",
    }).json()

    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    variants = {
        v["code"].replace("-V1", ""): v["id"]
        for v in authed.get("/api/v1/master/product-variants").json()
    }
    # IDLI_RICE is a raw ingredient (no BoM of its own) → consumed directly.
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT", "product_variant_id": variants["IDLI_RICE"],
        "location_id": store["id"], "qty_primary": "100",
        "primary_uom_id": uoms["KG"], "unit_cost": "1",
    })

    def rice_qty() -> Decimal:
        balances = authed.get("/api/v1/inventory/balances").json()
        b = next(
            x for x in balances
            if x["location_id"] == store["id"]
            and x["product_variant_id"] == variants["IDLI_RICE"]
        )
        return Decimal(b["qty_primary"])

    assert rice_qty() == Decimal("100")

    # Voice issue 10 KG to the kitchen — no destination_code at all.
    r = authed.post("/api/v1/inventory/voice/execute", json={
        "action": "issue_to_kitchen",
        "parameters": {
            "variant_code": "IDLI_RICE",
            "qty": "10",
            "primary_uom_code": "KG",
            "location_code": store["code"],
        },
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "direct"
    assert body["destination_code"] is None
    # Net stock dropped by 10 — the symptom is gone.
    assert rice_qty() == Decimal("90")


def test_issue_to_kitchen_consumes_across_lots_fifo(authed):
    """Same item, same store, MULTIPLE lots → issuing to the kitchen
    with no lot named must drain the lots FIFO (oldest first), spanning
    lots as needed, and report the per-lot breakup.

    Receive 4 KG into LOT-A first, then 10 KG into LOT-B. Consume 6 KG:
    LOT-A is exhausted (4) and LOT-B is tapped for the remaining 2.
    """
    import uuid as _uuid
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from app.config import get_settings
    from scripts.seed_kitchen_south_indian import seed as seed_catalog

    eng = create_engine(get_settings().database_url_test, future=True)
    with Session(eng) as s:
        row = s.execute(text(
            "SELECT code, settings FROM core.tenant WHERE id = :t"
        ), {"t": authed.tenant_id}).one()
        tenant_code = row.code
        merged = dict(row.settings or {})
        merged["business_types"] = ["kitchen"]
        s.execute(text(
            "UPDATE core.tenant SET settings = CAST(:s AS json) WHERE id = :t"
        ), {"t": authed.tenant_id, "s": __import__("json").dumps(merged)})
        s.commit()
    seed_catalog(tenant_code=tenant_code)

    org = authed.post("/api/v1/base/org-units", json={
        "code": f"O-{_uuid.uuid4().hex[:5]}", "name": "K", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"P-{_uuid.uuid4().hex[:5]}", "name": "K", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"W-{_uuid.uuid4().hex[:5]}", "name": "W",
    }).json()
    store = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "KSTORE",
        "name": "Kitchen store", "kind": "BIN",
    }).json()

    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    variants = {
        v["code"].replace("-V1", ""): v["id"]
        for v in authed.get("/api/v1/master/product-variants").json()
    }
    rice = variants["IDLI_RICE"]

    # Two lots of the same item at the same store. LOT-A received first.
    lot_a = authed.post("/api/v1/inventory/lots", json={
        "product_variant_id": rice, "code": "LOT-A",
    }).json()
    lot_b = authed.post("/api/v1/inventory/lots", json={
        "product_variant_id": rice, "code": "LOT-B",
    }).json()
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT", "product_variant_id": rice, "lot_id": lot_a["id"],
        "location_id": store["id"], "qty_primary": "4",
        "primary_uom_id": uoms["KG"], "unit_cost": "1",
    })
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT", "product_variant_id": rice, "lot_id": lot_b["id"],
        "location_id": store["id"], "qty_primary": "10",
        "primary_uom_id": uoms["KG"], "unit_cost": "2",
    })

    def lot_qty(lot_id: str) -> Decimal:
        balances = authed.get("/api/v1/inventory/balances").json()
        b = next(
            (x for x in balances
             if x["location_id"] == store["id"]
             and x["product_variant_id"] == rice
             and x["lot_id"] == lot_id),
            None,
        )
        return Decimal(b["qty_primary"]) if b else Decimal("0")

    assert lot_qty(lot_a["id"]) == Decimal("4")
    assert lot_qty(lot_b["id"]) == Decimal("10")

    # Consolidated view: ONE row per (item, store) summing the lots,
    # with a FIFO-ordered per-lot breakup.
    grouped = authed.get("/api/v1/inventory/balances/by-item").json()
    grp = next(
        g for g in grouped
        if g["product_variant_id"] == rice and g["location_id"] == store["id"]
    )
    assert Decimal(grp["qty_primary"]) == Decimal("14")  # 4 + 10
    assert [(l["lot_code"], Decimal(l["qty_primary"])) for l in grp["lots"]] == [
        ("LOT-A", Decimal("4")), ("LOT-B", Decimal("10")),
    ]

    # Consume 6 KG — no lot named.
    r = authed.post("/api/v1/inventory/voice/execute", json={
        "action": "issue_to_kitchen",
        "parameters": {
            "variant_code": "IDLI_RICE",
            "qty": "6",
            "primary_uom_code": "KG",
            "location_code": store["code"],
        },
    })
    assert r.status_code == 200, r.text
    body = r.json()
    # FIFO: LOT-A drained, LOT-B tapped for the rest.
    assert lot_qty(lot_a["id"]) == Decimal("0")
    assert lot_qty(lot_b["id"]) == Decimal("8")
    # Per-lot breakup reported oldest-first.
    lots = body["issued"][0]["lots"]
    assert [(l["lot_code"], Decimal(l["qty"])) for l in lots] == [
        ("LOT-A", Decimal("4")), ("LOT-B", Decimal("2")),
    ]
    # Two ISSUE legs (one per lot).
    assert len(body["issued"][0]["txn_ids"]) == 2


def test_composite_uom_receive_issue_and_decompose(authed):
    """Composite (pack) UoM end-to-end. BAG = 25 KG.

      · Receive 10 BAG → stored canonically as 250 KG.
      · /balances shows 250 KG (base); /balances/by-item decomposes
        into 10 BAG + 0 KG loose.
      · Issue 30 KG to kitchen → 220 KG = 8 BAG + 20 KG loose.
      · Issue 1 BAG (composite) → 195 KG = 7 BAG + 20 KG loose.
    """
    import uuid as _uuid
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from app.config import get_settings
    from scripts.seed_kitchen_south_indian import seed as seed_catalog

    eng = create_engine(get_settings().database_url_test, future=True)
    with Session(eng) as s:
        row = s.execute(text(
            "SELECT code, settings FROM core.tenant WHERE id = :t"
        ), {"t": authed.tenant_id}).one()
        tenant_code = row.code
        merged = dict(row.settings or {})
        merged["business_types"] = ["kitchen"]
        s.execute(text(
            "UPDATE core.tenant SET settings = CAST(:s AS json) WHERE id = :t"
        ), {"t": authed.tenant_id, "s": __import__("json").dumps(merged)})
        s.commit()
    seed_catalog(tenant_code=tenant_code)

    org = authed.post("/api/v1/base/org-units", json={
        "code": f"O-{_uuid.uuid4().hex[:5]}", "name": "K", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"P-{_uuid.uuid4().hex[:5]}", "name": "K", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"W-{_uuid.uuid4().hex[:5]}", "name": "W",
    }).json()
    store = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "KSTORE", "name": "Kitchen store", "kind": "BIN",
    }).json()

    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    # Composite unit BAG = 25 KG.
    bag = authed.post("/api/v1/base/uoms", json={
        "code": "BAG", "name": "Bag (25 kg)", "dimension": "MASS",
    })
    assert bag.status_code == 201, bag.text
    bag_id = bag.json()["id"]
    conv = authed.post("/api/v1/base/uom-conversions", json={
        "from_uom_id": bag_id, "to_uom_id": uoms["KG"], "factor": "25",
    })
    assert conv.status_code == 201, conv.text

    variants = {
        v["code"].replace("-V1", ""): v["id"]
        for v in authed.get("/api/v1/master/product-variants").json()
    }
    rice = variants["IDLI_RICE"]
    # Designate BAG as the pack UoM for this item.
    patched = authed.patch(f"/api/v1/master/product-variants/{rice}", json={
        "pack_uom_id": bag_id,
    })
    assert patched.status_code == 200, patched.text

    def base_qty() -> Decimal:
        for b in authed.get("/api/v1/inventory/balances").json():
            if b["location_id"] == store["id"] and b["product_variant_id"] == rice:
                return Decimal(b["qty_primary"])
        return Decimal("0")

    def grouped():
        for g in authed.get("/api/v1/inventory/balances/by-item").json():
            if g["location_id"] == store["id"] and g["product_variant_id"] == rice:
                return g
        return None

    # Receive 10 BAG — must be stored as 250 KG (base).
    rcv = authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT", "product_variant_id": rice,
        "location_id": store["id"], "qty_primary": "10",
        "primary_uom_id": bag_id, "unit_cost": "1",
    })
    assert rcv.status_code in (200, 201), rcv.text
    assert base_qty() == Decimal("250")
    g = grouped()
    assert Decimal(g["qty_primary"]) == Decimal("250")
    assert g["pack_uom_code"] == "BAG"
    assert g["pack_count"] == 10
    assert Decimal(g["loose_qty"]) == Decimal("0")
    assert Decimal(g["simple_qty"]) == Decimal("250")  # 10 BAG (250 KG)

    # Issue 30 KG (simple unit) to the kitchen → 220 KG = 8 BAG + 20 loose.
    r = authed.post("/api/v1/inventory/voice/execute", json={
        "action": "issue_to_kitchen",
        "parameters": {
            "variant_code": "IDLI_RICE", "qty": "30",
            "primary_uom_code": "KG", "location_code": store["code"],
        },
    })
    assert r.status_code == 200, r.text
    assert base_qty() == Decimal("220")
    g = grouped()
    assert g["pack_count"] == 8
    assert Decimal(g["loose_qty"]) == Decimal("20")

    # Issue 1 BAG (composite unit) → 25 KG more consumed → 195 KG.
    r = authed.post("/api/v1/inventory/voice/execute", json={
        "action": "issue_to_kitchen",
        "parameters": {
            "variant_code": "IDLI_RICE", "qty": "1",
            "primary_uom_code": "BAG", "location_code": store["code"],
        },
    })
    assert r.status_code == 200, r.text
    assert base_qty() == Decimal("195")
    g = grouped()
    assert g["pack_count"] == 7
    assert Decimal(g["loose_qty"]) == Decimal("20")
    assert g["loose_uom_code"] == "KG"


def test_balance_decomposes_when_base_unit_is_composite(authed):
    """Case B: the item's BASE unit is itself a composite (BAG26), with a
    conversion 1 BAG26 = 26 KG. Stock is stored as (decimal) bags; the
    balance view must show whole bags + the remainder in KG — never a
    fractional bag.

    Receive 10 BAG26 (= 260 KG); issue 5 KG → 255 KG = 9 BAG26 + 21 KG.
    """
    import uuid as _uuid
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from app.config import get_settings

    eng = create_engine(get_settings().database_url_test, future=True)
    with Session(eng) as s:
        tenant_code = s.execute(text(
            "SELECT code FROM core.tenant WHERE id = :t"
        ), {"t": authed.tenant_id}).scalar_one()

    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    # BAG26 is a non-base (composite) mass unit; 1 BAG26 = 26 KG.
    bag = authed.post("/api/v1/base/uoms", json={
        "code": "BAG26", "name": "Bag (26 kg)", "dimension": "MASS", "is_base": False,
    })
    assert bag.status_code == 201, bag.text
    bag_id = bag.json()["id"]
    authed.post("/api/v1/base/uom-conversions", json={
        "from_uom_id": bag_id, "to_uom_id": uoms["KG"], "factor": "26",
    })

    # An item whose BASE unit is BAG26.
    prod = authed.post("/api/v1/master/products", json={
        "code": f"BR-{_uuid.uuid4().hex[:5]}", "name": "Boiled Rice",
        "type": "INGREDIENT", "base_uom_id": bag_id,
    })
    assert prod.status_code == 201, prod.text
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": prod.json()["id"], "code": f"BRV-{_uuid.uuid4().hex[:5]}",
        "name": "Boiled Rice", "base_uom_id": bag_id,
    }).json()

    org = authed.post("/api/v1/base/org-units", json={
        "code": f"O-{_uuid.uuid4().hex[:5]}", "name": "K", "kind": "COMPANY"}).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"P-{_uuid.uuid4().hex[:5]}", "name": "K", "org_unit_id": org["id"]}).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"W-{_uuid.uuid4().hex[:5]}", "name": "W"}).json()
    store = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "KSTORE2", "name": "Store", "kind": "BIN"}).json()

    def grouped():
        for gg in authed.get("/api/v1/inventory/balances/by-item").json():
            if gg["location_id"] == store["id"] and gg["product_variant_id"] == variant["id"]:
                return gg
        return None

    # Receive 10 BAG26.
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT", "product_variant_id": variant["id"],
        "location_id": store["id"], "qty_primary": "10",
        "primary_uom_id": bag_id, "unit_cost": "1",
    })
    g = grouped()
    assert g["pack_uom_code"] == "BAG26"
    assert g["pack_count"] == 10
    assert Decimal(g["loose_qty"]) == Decimal("0")
    assert g["loose_uom_code"] == "KG"
    assert Decimal(g["simple_qty"]) == Decimal("260")  # 10 BAG26 (260 KG)

    # Issue 5 KG → 255 KG = 9 BAG26 + 21 KG.
    r = authed.post("/api/v1/inventory/voice/execute", json={
        "action": "issue_to_kitchen",
        "parameters": {
            "variant_code": variant["code"], "qty": "5",
            "primary_uom_code": "KG", "location_code": store["code"],
        },
    })
    assert r.status_code == 200, r.text
    g = grouped()
    assert g["pack_count"] == 9
    assert g["pack_uom_code"] == "BAG26"
    assert Decimal(g["loose_qty"]) == Decimal("21")
    assert g["loose_uom_code"] == "KG"
    assert Decimal(g["simple_qty"]) == Decimal("255")  # 9 BAG26 + 21 KG (255 KG)


def test_item_base_unit_editable_and_cascades_to_variants(authed):
    """The item-master base unit can be corrected, and the fix cascades
    to the item's variants (stock keys on the variant's base UoM)."""
    import uuid as _uuid

    kg = authed.post("/api/v1/base/uoms", json={
        "code": f"KG{_uuid.uuid4().hex[:3]}", "name": "Kilogram",
        "dimension": "MASS", "is_base": True,
    }).json()
    bag = authed.post("/api/v1/base/uoms", json={
        "code": f"BG{_uuid.uuid4().hex[:3]}", "name": "Bag",
        "dimension": "MASS", "is_base": False,
    }).json()

    # Item created with the WRONG base unit (bag), plus a variant.
    prod = authed.post("/api/v1/master/products", json={
        "code": f"IT-{_uuid.uuid4().hex[:5]}", "name": "Rice",
        "type": "INGREDIENT", "base_uom_id": bag["id"],
    }).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": prod["id"], "code": f"V-{_uuid.uuid4().hex[:5]}",
        "name": "Rice", "base_uom_id": bag["id"],
    }).json()
    assert variant["base_uom_id"] == bag["id"]

    # Correct the base unit on the item → must persist and cascade.
    r = authed.patch(f"/api/v1/master/products/{prod['id']}", json={
        "base_uom_id": kg["id"],
    })
    assert r.status_code == 200, r.text
    assert r.json()["base_uom_id"] == kg["id"]
    variants = {v["id"]: v for v in authed.get("/api/v1/master/product-variants").json()}
    assert variants[variant["id"]]["base_uom_id"] == kg["id"]
