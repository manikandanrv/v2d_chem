"""Tally-lite Phase 1b — stock vouchers (V2D-MMI bridge).

Stock vouchers don't post to the GL; they emit ``inventory.inventory_txn``
rows plus a stub ``finance.journal_entry`` envelope so the voucher list /
numbering / detail screen is uniform across all 12 voucher types.

Covers:
- Stock Journal (TRANSFER between two locations).
- Physical Stock (count-based ADJUST; delta = counted - on_hand).
- Material Out (ISSUE — typically to a subcontractor).
- Material In (RECEIPT — typically from a subcontractor).
- V2D-MMI license gate (raised when licensed_suites=[V2D-ANC] only).
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import text


def _voucher_types(authed) -> dict[str, dict]:
    r = authed.get("/api/v1/finance/voucher-types")
    assert r.status_code == 200, r.text
    return {row["code"]: row for row in r.json()}


def _bootstrap_stock(authed) -> dict:
    """Seed two locations + a variant + an opening RECEIPT so transfer /
    physical-stock tests have something to operate on."""
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post("/api/v1/base/org-units", json={
        "code": "STK-ORG", "name": "Stock Co", "kind": "COMPANY",
    })
    org = r.json()
    r = authed.post("/api/v1/base/plants", json={
        "code": "STK-P1", "name": "Stock Plant", "org_unit_id": org["id"],
    })
    plant = r.json()
    r = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": "STK-WH", "name": "Main",
    })
    wh = r.json()
    r = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "BIN-A", "name": "Bin A", "kind": "BIN",
    })
    loc_a = r.json()
    r = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "BIN-B", "name": "Bin B", "kind": "BIN",
    })
    loc_b = r.json()

    r = authed.post("/api/v1/master/products", json={
        "code": "YRN-STK", "name": "Test yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    })
    product = r.json()
    r = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": "YRN-STK-V1",
        "name": "Test yarn V1",
        "base_uom_id": uoms["KG"], "weight_uom_id": uoms["KG"],
    })
    variant = r.json()

    # 100 kg opening at BIN-A so STOCK_JOURNAL has something to move.
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": variant["id"],
        "location_id": loc_a["id"],
        "qty_primary": "100",
        "primary_uom_id": uoms["KG"],
    })
    assert r.status_code == 201, r.text

    return {
        "uoms": uoms, "variant": variant,
        "loc_a": loc_a, "loc_b": loc_b,
    }


def _balance_at(authed, *, variant_id: str, location_id: str) -> Decimal:
    """Look up qty_primary from /balances. Returns 0 if the row is missing
    (the variant has never landed at the location)."""
    r = authed.get("/api/v1/inventory/balances")
    assert r.status_code == 200, r.text
    for row in r.json():
        if row["product_variant_id"] == variant_id and row["location_id"] == location_id:
            return Decimal(str(row["qty_primary"]))
    return Decimal("0")


# ---------------------------------------------------------------------------
# Stock Journal — transfer between locations
# ---------------------------------------------------------------------------


def test_stock_journal_transfers_qty_between_locations(authed):
    ctx = _bootstrap_stock(authed)
    vts = _voucher_types(authed)

    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["STOCK_JOURNAL"]["id"],
        "entry_date": "2026-05-13",
        "narration": "Move 25 kg A → B",
        "lines": [{
            "product_variant_id": ctx["variant"]["id"],
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_primary": "25",
            "from_location_id": ctx["loc_a"]["id"],
            "to_location_id": ctx["loc_b"]["id"],
        }],
    })
    assert r.status_code == 201, r.text
    voucher = r.json()
    assert voucher["number"].startswith("SJ/2026-27/"), voucher["number"]

    a = _balance_at(authed, variant_id=ctx["variant"]["id"], location_id=ctx["loc_a"]["id"])
    b = _balance_at(authed, variant_id=ctx["variant"]["id"], location_id=ctx["loc_b"]["id"])
    assert a == Decimal("75.000000")
    assert b == Decimal("25.000000")

    # Stub journal_entry has no GL lines.
    lines = authed.get(f"/api/v1/finance/vouchers/{voucher['id']}/lines").json()
    assert lines == []


# ---------------------------------------------------------------------------
# Physical Stock — count-based adjust
# ---------------------------------------------------------------------------


def test_physical_stock_adjusts_to_counted_qty(authed):
    ctx = _bootstrap_stock(authed)
    vts = _voucher_types(authed)

    # Book reads 100 at BIN-A; operator counts 92 (shrinkage of 8).
    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["PHYSICAL_STOCK"]["id"],
        "entry_date": "2026-05-13",
        "lines": [{
            "product_variant_id": ctx["variant"]["id"],
            "primary_uom_id": ctx["uoms"]["KG"],
            "location_id": ctx["loc_a"]["id"],
            "counted_qty": "92",
        }],
    })
    assert r.status_code == 201, r.text
    assert r.json()["number"].startswith("PS/2026-27/")
    a = _balance_at(authed, variant_id=ctx["variant"]["id"], location_id=ctx["loc_a"]["id"])
    assert a == Decimal("92.000000")

    # Counting more than book also works (positive adjust).
    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["PHYSICAL_STOCK"]["id"],
        "entry_date": "2026-05-13",
        "lines": [{
            "product_variant_id": ctx["variant"]["id"],
            "primary_uom_id": ctx["uoms"]["KG"],
            "location_id": ctx["loc_a"]["id"],
            "counted_qty": "100",
        }],
    })
    assert r.status_code == 201, r.text
    a = _balance_at(authed, variant_id=ctx["variant"]["id"], location_id=ctx["loc_a"]["id"])
    assert a == Decimal("100.000000")


def test_physical_stock_skips_when_book_matches_count(authed):
    """When the counted qty equals on-hand, the voucher posts but no
    inventory_txn row is emitted — the entry is still in the list as
    an audit breadcrumb."""
    ctx = _bootstrap_stock(authed)
    vts = _voucher_types(authed)

    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["PHYSICAL_STOCK"]["id"],
        "entry_date": "2026-05-13",
        "lines": [{
            "product_variant_id": ctx["variant"]["id"],
            "primary_uom_id": ctx["uoms"]["KG"],
            "location_id": ctx["loc_a"]["id"],
            "counted_qty": "100",  # same as book
        }],
    })
    assert r.status_code == 201, r.text
    a = _balance_at(authed, variant_id=ctx["variant"]["id"], location_id=ctx["loc_a"]["id"])
    assert a == Decimal("100.000000")  # unchanged


# ---------------------------------------------------------------------------
# Material Out / Material In
# ---------------------------------------------------------------------------


def test_material_out_issues_from_location(authed):
    ctx = _bootstrap_stock(authed)
    vts = _voucher_types(authed)

    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["MATERIAL_OUT"]["id"],
        "entry_date": "2026-05-13",
        "narration": "Issue 10 kg to subcontractor",
        "lines": [{
            "product_variant_id": ctx["variant"]["id"],
            "primary_uom_id": ctx["uoms"]["KG"],
            "from_location_id": ctx["loc_a"]["id"],
            "qty_primary": "10",
        }],
    })
    assert r.status_code == 201, r.text
    assert r.json()["number"].startswith("MO/2026-27/")
    a = _balance_at(authed, variant_id=ctx["variant"]["id"], location_id=ctx["loc_a"]["id"])
    assert a == Decimal("90.000000")


def test_material_in_receives_at_location(authed):
    ctx = _bootstrap_stock(authed)
    vts = _voucher_types(authed)

    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["MATERIAL_IN"]["id"],
        "entry_date": "2026-05-13",
        "narration": "Receive 30 kg from subcontractor",
        "lines": [{
            "product_variant_id": ctx["variant"]["id"],
            "primary_uom_id": ctx["uoms"]["KG"],
            "to_location_id": ctx["loc_b"]["id"],
            "qty_primary": "30",
        }],
    })
    assert r.status_code == 201, r.text
    assert r.json()["number"].startswith("MI/2026-27/")
    b = _balance_at(authed, variant_id=ctx["variant"]["id"], location_id=ctx["loc_b"]["id"])
    assert b == Decimal("30.000000")


# ---------------------------------------------------------------------------
# License gate — stock vouchers require V2D-MMI alongside V2D-ANC
# ---------------------------------------------------------------------------


def test_stock_voucher_blocked_when_mmi_not_licensed(authed):
    """Pin licensed_suites to V2D-ANC only — stock vouchers must 400."""
    # Bootstrap MUST happen before pinning the license (otherwise /master/*
    # writes get blocked by the gate itself and we can't get a variant id).
    ctx = _bootstrap_stock(authed)
    vts = _voucher_types(authed)

    from sqlalchemy import create_engine
    from app.config import get_settings

    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        conn.execute(
            text(
                """
                UPDATE core.tenant
                SET settings = jsonb_set(coalesce(settings, '{}')::jsonb,
                                         '{licensed_suites}',
                                         '["V2D-ANC"]'::jsonb, true)
                WHERE id = :tid
                """
            ),
            {"tid": authed.tenant_id},
        )

    # Bust the in-process license cache so the next request re-reads.
    from app.middleware.license_gate import _invalidate_cache
    import uuid as _uuid

    _invalidate_cache(_uuid.UUID(authed.tenant_id))

    r = authed.post("/api/v1/finance/vouchers", json={
        "voucher_type_id": vts["STOCK_JOURNAL"]["id"],
        "entry_date": "2026-05-13",
        "lines": [{
            "product_variant_id": ctx["variant"]["id"],
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_primary": "5",
            "from_location_id": ctx["loc_a"]["id"],
            "to_location_id": ctx["loc_b"]["id"],
        }],
    })
    assert r.status_code == 400, r.text
    assert "V2D-MMI" in r.text
