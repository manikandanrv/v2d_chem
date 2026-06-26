"""Phase "Items" — classification flags on master.product.

Schema-side rebrand (the table stays ``master.product``; only the
UI labels say "Items"). Each row now carries three booleans:

  · ``usable_as_sales``         — appears in Sales Order picker.
  · ``usable_as_raw_material``  — appears in BoM / Material-Request.
  · ``usable_as_wastage``       — surfaces in scrap-sale (MMI-J).

Tests cover:

  · POST without flags backfills from the legacy ``type`` (FG/GARMENT
    → sales, RAW/YARN → raw, FABRIC → both, etc.).
  · POST with explicit flags is honoured even when ``type`` would
    suggest otherwise (Twine: ACCESSORY but also sellable).
  · GET supports ?usable_as_sales / ?usable_as_raw_material /
    ?usable_as_wastage filters and they compose.
  · PATCH can flip flags without re-sending the rest of the payload.
"""

from __future__ import annotations

import uuid


def _kg_uom_id(authed) -> str:
    return next(u["id"] for u in authed.get("/api/v1/base/uoms").json() if u["code"] == "KG")


def _post(authed, *, code: str, type_: str, **extra) -> dict:
    uom = _kg_uom_id(authed)
    body = {"code": code, "name": code, "type": type_, "base_uom_id": uom, **extra}
    r = authed.post("/api/v1/master/products", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_flags_default_from_type_for_garment(authed):
    p = _post(authed, code=f"GMT-{uuid.uuid4().hex[:5]}", type_="GARMENT")
    assert p["usable_as_sales"] is True
    assert p["usable_as_raw_material"] is False
    assert p["usable_as_wastage"] is False


def test_flags_default_from_type_for_yarn(authed):
    p = _post(authed, code=f"YRN-{uuid.uuid4().hex[:5]}", type_="YARN")
    assert p["usable_as_sales"] is False
    assert p["usable_as_raw_material"] is True


def test_flags_default_from_type_for_fabric_is_dual(authed):
    # FABRIC items can be sold as bolts AND consumed inside garment BoMs;
    # the backfill picks both flags so the operator doesn't have to.
    p = _post(authed, code=f"FAB-{uuid.uuid4().hex[:5]}", type_="FABRIC")
    assert p["usable_as_sales"] is True
    assert p["usable_as_raw_material"] is True


def test_twine_can_be_both_sales_and_raw(authed):
    # Operator overrides the backfill: an ACCESSORY item that's also
    # sold (e.g. twine sold to another mill).
    p = _post(
        authed,
        code=f"TWINE-{uuid.uuid4().hex[:5]}",
        type_="ACCESSORY",
        usable_as_sales=True,
        usable_as_raw_material=True,
    )
    assert p["usable_as_sales"] is True
    assert p["usable_as_raw_material"] is True
    assert p["usable_as_wastage"] is False


def test_filter_only_sales_items(authed):
    suffix = uuid.uuid4().hex[:5]
    _post(authed, code=f"S1-{suffix}", type_="GARMENT")  # sales only
    _post(authed, code=f"S2-{suffix}", type_="YARN")     # raw only
    rows = authed.get("/api/v1/master/products?usable_as_sales=true").json()
    codes = {p["code"] for p in rows}
    assert f"S1-{suffix}" in codes
    assert f"S2-{suffix}" not in codes


def test_filter_combines_sales_and_raw(authed):
    suffix = uuid.uuid4().hex[:5]
    _post(authed, code=f"C1-{suffix}", type_="GARMENT")  # sales only
    _post(authed, code=f"C2-{suffix}", type_="FABRIC")   # sales + raw
    _post(authed, code=f"C3-{suffix}", type_="YARN")     # raw only
    rows = authed.get(
        "/api/v1/master/products?usable_as_sales=true&usable_as_raw_material=true"
    ).json()
    codes = {p["code"] for p in rows}
    assert f"C2-{suffix}" in codes
    assert f"C1-{suffix}" not in codes
    assert f"C3-{suffix}" not in codes


def test_patch_flips_wastage_flag(authed):
    p = _post(authed, code=f"W-{uuid.uuid4().hex[:5]}", type_="RAW")
    assert p["usable_as_wastage"] is False
    r = authed.patch(
        f"/api/v1/master/products/{p['id']}",
        json={"usable_as_wastage": True},
    )
    assert r.status_code == 200, r.text
    assert r.json()["usable_as_wastage"] is True
