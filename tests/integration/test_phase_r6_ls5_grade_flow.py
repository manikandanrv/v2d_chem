"""R6 LS5 — loom-state grade flows downstream into picks + dispatch.

LS5 covers:
- ``LotOut`` exposes ``loom_state_grade`` as a top-level field
  (auto-derived from ``attributes['loom_state_grade']``).
- ``GET /inventory/lots-by-grade?grade=A`` filters by grade.
- ``GET /inventory/lots-by-grade?only_unrejected=true`` excludes
  REJECT lots while keeping untagged lots (loom-state QA is opt-in).
- ``POST /sales/shipments/{id}/ship`` on a REJECT-graded lot is
  blocked with a structured 409 envelope; the override query param
  ``?allow_reject_lots=true`` lets the operator dispatch anyway
  (for vendor returns / scrap shipments).
"""

from __future__ import annotations

from datetime import date, timedelta


def _bootstrap(authed):
    """Seed minimal master + a fabric variant + 3 lots (A, REJECT, untagged)."""
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post("/api/v1/master/products", json={
        "code": "FAB-LS5", "name": "LS5 fabric",
        "type": "FABRIC", "base_uom_id": uoms["M"],
    })
    product = r.json()
    r = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": "FAB-LS5-V1",
        "name": "LS5 fabric V1",
        "base_uom_id": uoms["M"], "length_uom_id": uoms["M"],
    })
    variant = r.json()

    lots = {}
    for code, attrs in [
        ("A-LOT", {"loom_state_grade": "A"}),
        ("REJ-LOT", {"loom_state_grade": "REJECT"}),
        ("UNTAGGED", {}),
    ]:
        r = authed.post("/api/v1/inventory/lots", json={
            "code": code,
            "product_variant_id": variant["id"],
            "attributes": attrs,
        })
        lots[code] = r.json()

    return {"uoms": uoms, "variant": variant, "lots": lots}


# ---------------------------------------------------------------------------
# Lot list — derived field + grade filter
# ---------------------------------------------------------------------------


def test_lot_list_exposes_loom_state_grade_top_level(authed):
    """LotOut.loom_state_grade is auto-derived from attributes."""
    ctx = _bootstrap(authed)
    r = authed.get("/api/v1/inventory/lots")
    assert r.status_code == 200, r.text
    by_code = {l["code"]: l for l in r.json()}
    assert by_code["A-LOT"]["loom_state_grade"] == "A"
    assert by_code["REJ-LOT"]["loom_state_grade"] == "REJECT"
    assert by_code["UNTAGGED"]["loom_state_grade"] is None


def test_filter_lots_by_grade_a(authed):
    _bootstrap(authed)
    r = authed.get("/api/v1/inventory/lots-by-grade?grade=A")
    assert r.status_code == 200, r.text
    codes = {l["code"] for l in r.json()}
    assert codes == {"A-LOT"}


def test_filter_lots_by_grade_reject(authed):
    _bootstrap(authed)
    r = authed.get("/api/v1/inventory/lots-by-grade?grade=REJECT")
    assert r.status_code == 200, r.text
    codes = {l["code"] for l in r.json()}
    assert codes == {"REJ-LOT"}


def test_only_unrejected_keeps_untagged(authed):
    """only_unrejected=true: drop REJECT, keep A and untagged."""
    _bootstrap(authed)
    r = authed.get("/api/v1/inventory/lots-by-grade?only_unrejected=true")
    assert r.status_code == 200, r.text
    codes = {l["code"] for l in r.json()}
    assert "REJ-LOT" not in codes
    assert "A-LOT" in codes
    assert "UNTAGGED" in codes


# ---------------------------------------------------------------------------
# Ship-time guard — blocks REJECT lots, override works
# ---------------------------------------------------------------------------


def _build_shipment(authed, ctx, lot_code: str, qty: str = "10"):
    """Create a customer + SO + line + shipment + line wired to the
    given lot. Returns shipment id."""
    r = authed.post("/api/v1/partners/customers", json={
        "code": f"CUST-LS5-{lot_code}", "name": "LS5 buyer",
    })
    cust = r.json()
    r = authed.post("/api/v1/base/org-units", json={
        "code": f"ORG-LS5-{lot_code}", "name": "LS5 Co", "kind": "COMPANY",
    })
    org = r.json()
    r = authed.post("/api/v1/base/plants", json={
        "code": f"PL-LS5-{lot_code}", "name": "LS5 Plant", "org_unit_id": org["id"],
    })
    plant = r.json()
    r = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"WH-LS5-{lot_code}", "name": "Main",
    })
    wh = r.json()
    r = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"],
        "code": f"DISP-LS5-{lot_code}", "name": "Dispatch",
        "kind": "DISPATCH",
    })
    disp = r.json()
    # Stock the lot at the dispatch location so the ISSUE balance check passes.
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": ctx["variant"]["id"],
        "lot_id": ctx["lots"][lot_code]["id"],
        "location_id": disp["id"],
        "qty_primary": qty,
        "primary_uom_id": ctx["uoms"]["M"],
    })
    assert r.status_code == 201, r.text

    r = authed.post("/api/v1/sales/orders", json={
        "number": f"SO-LS5-{lot_code}",
        "customer_id": cust["id"],
        "plant_id": plant["id"],
        "status": "CONFIRMED",
        "requested_delivery": (date.today() + timedelta(days=1)).isoformat(),
    })
    so = r.json()
    r = authed.post("/api/v1/sales/order-lines", json={
        "sales_order_id": so["id"],
        "sequence": 1,
        "product_variant_id": ctx["variant"]["id"],
        "qty_ordered": qty,
        "uom_id": ctx["uoms"]["M"],
        "unit_price": "100",
        "line_total": "1000",
    })
    so_line = r.json()
    r = authed.post("/api/v1/sales/shipments", json={
        "number": f"SH-LS5-{lot_code}",
        "sales_order_id": so["id"],
        "customer_id": cust["id"],
        "dispatch_location_id": disp["id"],
        "status": "DRAFT",
        "shipped_date": date.today().isoformat(),
    })
    shipment = r.json()
    r = authed.post("/api/v1/sales/shipment-lines", json={
        "shipment_id": shipment["id"],
        "sales_order_line_id": so_line["id"],
        "sequence": 1,
        "product_variant_id": ctx["variant"]["id"],
        "lot_id": ctx["lots"][lot_code]["id"],
        "qty_primary": qty,
        "primary_uom_id": ctx["uoms"]["M"],
    })
    assert r.status_code == 201, r.text
    return shipment["id"]


def test_ship_blocks_reject_lot_by_default(authed):
    ctx = _bootstrap(authed)
    sh_id = _build_shipment(authed, ctx, "REJ-LOT")
    r = authed.post(f"/api/v1/sales/shipments/{sh_id}/ship")
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["error_code"] == "shipment.rejected_lot"
    assert any(rej["lot_code"] == "REJ-LOT" for rej in detail["rejected_lots"])


def test_ship_allows_reject_lot_with_override(authed):
    """Vendor return / scrap shipments — operator can override."""
    ctx = _bootstrap(authed)
    sh_id = _build_shipment(authed, ctx, "REJ-LOT")
    r = authed.post(f"/api/v1/sales/shipments/{sh_id}/ship?allow_reject_lots=true")
    assert r.status_code == 200, r.text


def test_ship_allows_a_grade_lot(authed):
    ctx = _bootstrap(authed)
    sh_id = _build_shipment(authed, ctx, "A-LOT")
    r = authed.post(f"/api/v1/sales/shipments/{sh_id}/ship")
    assert r.status_code == 200, r.text


def test_ship_allows_untagged_lot(authed):
    """Lots with no grade tag are not affected by LS5 (opt-in)."""
    ctx = _bootstrap(authed)
    sh_id = _build_shipment(authed, ctx, "UNTAGGED")
    r = authed.post(f"/api/v1/sales/shipments/{sh_id}/ship")
    assert r.status_code == 200, r.text
