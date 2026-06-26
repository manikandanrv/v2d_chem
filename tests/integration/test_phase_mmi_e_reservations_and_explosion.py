"""Phase MMI-E — Reservation engine + BoM explosion.

Two capabilities in one phase:

  · ``inventory.reservation`` rows now reduce ``available_qty``
    distinct from on-hand. MMI-B's ``reserve`` transition creates
    them; ``issue`` consumes them; ``cancel`` / ``close``
    releases them. ``/inventory/balances`` exposes the derived
    ``available_qty`` field.

  · ``inventory.bom_explosion_run`` + ``_line`` capture a
    multi-level walk of ``master.bom`` rooted at a top-level
    variant × qty, with gross / net / available / shortage per
    component node.
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed) -> dict:
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"ME-{uuid.uuid4().hex[:5]}", "name": "ME Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"ME-P-{uuid.uuid4().hex[:5]}", "name": "ME plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"ME-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    supply = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"ME-S-{uuid.uuid4().hex[:5]}",
        "name": "Supply", "kind": "BIN",
    }).json()
    consume = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"ME-C-{uuid.uuid4().hex[:5]}",
        "name": "Floor", "kind": "STAGING",
    }).json()
    # Two products + variants: one top-level "garment" + one component "yarn".
    yarn_p = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    yarn_v = authed.post("/api/v1/master/product-variants", json={
        "product_id": yarn_p["id"], "code": yarn_p["code"] + "-V1",
        "name": "Yarn v1", "base_uom_id": uoms["KG"],
    }).json()
    fg_p = authed.post("/api/v1/master/products", json={
        "code": f"FG-{uuid.uuid4().hex[:5]}", "name": "Garment",
        "type": "GARMENT", "base_uom_id": uoms["PCS"],
    }).json()
    fg_v = authed.post("/api/v1/master/product-variants", json={
        "product_id": fg_p["id"], "code": fg_p["code"] + "-V1",
        "name": "Garment v1", "base_uom_id": uoms["PCS"],
    }).json()
    # Seed 100 KG yarn at the supply location.
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": yarn_v["id"],
        "location_id": supply["id"],
        "qty_primary": "100",
        "primary_uom_id": uoms["KG"],
    })
    return {
        "uoms": uoms, "supply": supply, "consume": consume,
        "yarn_p": yarn_p, "yarn_v": yarn_v, "fg_p": fg_p, "fg_v": fg_v,
        "kg": uoms["KG"], "pcs": uoms["PCS"],
    }


def _create_request(authed, c, *, qty: str = "30") -> dict:
    r = authed.post("/api/v1/inventory/material-requests", json={
        "number": f"MR-ME-{uuid.uuid4().hex[:6]}",
        "request_type": "PRODUCTION",
        "request_from_location_id": c["consume"]["id"],
        "supply_from_location_id": c["supply"]["id"],
        "lines": [{
            "product_variant_id": c["yarn_v"]["id"],
            "required_qty": qty,
            "primary_uom_id": c["kg"],
        }],
    })
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Reservation engine
# ---------------------------------------------------------------------------


def test_reserve_creates_reservation_row(authed):
    c = _seed(authed)
    mr = _create_request(authed, c, qty="30")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/reserve")

    rows = authed.get("/api/v1/inventory/reservations").json()
    matching = [r for r in rows if r["source_doc_id"] == mr["id"]]
    assert len(matching) == 1
    res = matching[0]
    assert res["status"] == "ACTIVE"
    assert Decimal(res["reserved_qty"]) == Decimal("30")
    assert res["product_variant_id"] == c["yarn_v"]["id"]
    assert res["location_id"] == c["supply"]["id"]


def test_balances_expose_available_qty(authed):
    c = _seed(authed)  # 100 KG
    bals0 = authed.get("/api/v1/inventory/balances").json()
    row0 = next(b for b in bals0 if b["location_id"] == c["supply"]["id"])
    assert Decimal(row0["qty_primary"]) == Decimal("100")
    assert Decimal(row0["available_qty"]) == Decimal("100")
    assert Decimal(row0["reserved_qty"]) == Decimal("0")

    mr = _create_request(authed, c, qty="40")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/reserve")

    bals1 = authed.get("/api/v1/inventory/balances").json()
    row1 = next(b for b in bals1 if b["location_id"] == c["supply"]["id"])
    assert Decimal(row1["qty_primary"]) == Decimal("100")
    assert Decimal(row1["reserved_qty"]) == Decimal("40")
    assert Decimal(row1["available_qty"]) == Decimal("60")


def test_issue_consumes_reservation(authed):
    c = _seed(authed)
    mr = _create_request(authed, c, qty="30")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/reserve")
    line_id = mr["lines"][0]["id"]

    # Issue 12 → reservation should land at PARTIALLY_ISSUED with
    # issued_qty=12 and ``available_qty`` should reflect the remaining hold.
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/issue", json={
        "issues": [{"line_id": line_id, "qty": "12"}],
    })
    res = next(r for r in authed.get("/api/v1/inventory/reservations").json()
               if r["source_doc_id"] == mr["id"])
    assert res["status"] == "PARTIALLY_ISSUED"
    assert Decimal(res["issued_qty"]) == Decimal("12")
    # Balance at supply went from 100 → 88, reservation hold is 30-12=18,
    # available = 88 - 18 = 70.
    bal = next(b for b in authed.get("/api/v1/inventory/balances").json()
               if b["location_id"] == c["supply"]["id"])
    assert Decimal(bal["qty_primary"]) == Decimal("88")
    assert Decimal(bal["reserved_qty"]) == Decimal("18")
    assert Decimal(bal["available_qty"]) == Decimal("70")

    # Finish the issue.
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/issue", json={
        "issues": [{"line_id": line_id, "qty": "18"}],
    })
    res2 = next(r for r in authed.get("/api/v1/inventory/reservations").json()
                if r["source_doc_id"] == mr["id"])
    assert res2["status"] == "CLOSED"


def test_cancel_releases_reservation(authed):
    c = _seed(authed)
    mr = _create_request(authed, c, qty="25")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/reserve")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/cancel")
    res = next(r for r in authed.get("/api/v1/inventory/reservations").json()
               if r["source_doc_id"] == mr["id"])
    assert res["status"] == "RELEASED"
    bal = next(b for b in authed.get("/api/v1/inventory/balances").json()
               if b["location_id"] == c["supply"]["id"])
    assert Decimal(bal["available_qty"]) == Decimal("100")


def test_manual_release(authed):
    c = _seed(authed)
    # Create a standalone reservation (no MR backing).
    r = authed.post("/api/v1/inventory/reservations", json={
        "product_variant_id": c["yarn_v"]["id"],
        "location_id": c["supply"]["id"],
        "reserved_qty": "10",
        "primary_uom_id": c["kg"],
        "source_doc_type": "manual",
        "source_doc_id": str(uuid.uuid4()),
    })
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    released = authed.post(f"/api/v1/inventory/reservations/{rid}/release").json()
    assert released["status"] == "RELEASED"


def test_double_release_rejected(authed):
    c = _seed(authed)
    r = authed.post("/api/v1/inventory/reservations", json={
        "product_variant_id": c["yarn_v"]["id"],
        "location_id": c["supply"]["id"],
        "reserved_qty": "5",
        "primary_uom_id": c["kg"],
        "source_doc_type": "manual",
        "source_doc_id": str(uuid.uuid4()),
    }).json()
    authed.post(f"/api/v1/inventory/reservations/{r['id']}/release")
    fail = authed.post(f"/api/v1/inventory/reservations/{r['id']}/release")
    assert fail.status_code == 409, fail.text


# ---------------------------------------------------------------------------
# BoM explosion
# ---------------------------------------------------------------------------


def _create_bom(authed, c, *, qty_per_garment: str = "0.5") -> dict:
    bom = authed.post("/api/v1/master/boms", json={
        "code": f"BOM-{uuid.uuid4().hex[:6]}",
        "name": "Garment BoM",
        "product_id": c["fg_p"]["id"],
        "product_variant_id": c["fg_v"]["id"],
        "is_default": True,
    }).json()
    authed.post("/api/v1/master/bom-lines", json={
        "bom_id": bom["id"],
        "sequence": 1,
        "component_variant_id": c["yarn_v"]["id"],
        "qty": qty_per_garment,
        "uom_id": c["kg"],
    })
    return bom


def test_explosion_shortage_for_simple_bom(authed):
    c = _seed(authed)  # 100 KG yarn at supply
    _create_bom(authed, c, qty_per_garment="0.5")  # 0.5 KG yarn per garment

    # Request 300 garments → needs 150 KG yarn → 50 KG short.
    run = authed.post("/api/v1/inventory/bom-explosions", json={
        "number": f"EXP-{uuid.uuid4().hex[:6]}",
        "top_variant_id": c["fg_v"]["id"],
        "top_qty": "300",
        "top_uom_id": c["pcs"],
        "location_id": c["supply"]["id"],
    })
    assert run.status_code == 201, run.text
    run = run.json()
    assert run["status"] == "DRAFT"

    completed = authed.post(f"/api/v1/inventory/bom-explosions/{run['id']}/execute").json()
    assert completed["status"] == "COMPLETED"
    # Two lines: depth=0 root garment + depth=1 yarn component.
    yarn_line = next(ln for ln in completed["lines"]
                     if ln["component_variant_id"] == c["yarn_v"]["id"])
    assert Decimal(yarn_line["gross_required_qty"]) == Decimal("150")
    assert Decimal(yarn_line["available_qty"]) == Decimal("100")
    assert Decimal(yarn_line["shortage_qty"]) == Decimal("50")
    assert yarn_line["depth"] == 1
    assert yarn_line["has_own_bom"] is False
    # Root garment line has its own BoM, no on-hand at this location.
    root = next(ln for ln in completed["lines"] if ln["depth"] == 0)
    assert root["component_variant_id"] == c["fg_v"]["id"]
    assert root["has_own_bom"] is True


def test_explosion_no_shortage_when_stock_sufficient(authed):
    c = _seed(authed)  # 100 KG yarn
    _create_bom(authed, c, qty_per_garment="0.5")
    # 100 garments → 50 KG yarn → 100 on hand, 0 shortage.
    run = authed.post("/api/v1/inventory/bom-explosions", json={
        "number": f"EXP-{uuid.uuid4().hex[:6]}",
        "top_variant_id": c["fg_v"]["id"],
        "top_qty": "100",
        "top_uom_id": c["pcs"],
        "location_id": c["supply"]["id"],
    }).json()
    completed = authed.post(f"/api/v1/inventory/bom-explosions/{run['id']}/execute").json()
    yarn_line = next(ln for ln in completed["lines"]
                     if ln["component_variant_id"] == c["yarn_v"]["id"])
    assert Decimal(yarn_line["shortage_qty"]) == Decimal("0")


def test_explosion_re_run_replaces_lines(authed):
    c = _seed(authed)
    _create_bom(authed, c, qty_per_garment="0.5")
    run = authed.post("/api/v1/inventory/bom-explosions", json={
        "number": f"EXP-{uuid.uuid4().hex[:6]}",
        "top_variant_id": c["fg_v"]["id"],
        "top_qty": "100",
        "top_uom_id": c["pcs"],
        "location_id": c["supply"]["id"],
    }).json()
    first = authed.post(f"/api/v1/inventory/bom-explosions/{run['id']}/execute").json()
    first_count = len(first["lines"])
    second = authed.post(f"/api/v1/inventory/bom-explosions/{run['id']}/execute").json()
    # Re-run replaces; line count unchanged.
    assert len(second["lines"]) == first_count


def test_explosion_unknown_run_404(authed):
    r = authed.post(f"/api/v1/inventory/bom-explosions/{uuid.uuid4()}/execute")
    assert r.status_code == 404, r.text


def test_explosion_bom_with_scrap_pct(authed):
    c = _seed(authed)
    bom = authed.post("/api/v1/master/boms", json={
        "code": f"BOM-{uuid.uuid4().hex[:6]}",
        "name": "Garment BoM with scrap",
        "product_id": c["fg_p"]["id"],
        "product_variant_id": c["fg_v"]["id"],
        "is_default": True,
    }).json()
    # 0.5 KG per garment + 10% scrap → 0.55 KG effective per garment.
    authed.post("/api/v1/master/bom-lines", json={
        "bom_id": bom["id"],
        "sequence": 1,
        "component_variant_id": c["yarn_v"]["id"],
        "qty": "0.5",
        "uom_id": c["kg"],
        "scrap_pct": "10",
    })
    run = authed.post("/api/v1/inventory/bom-explosions", json={
        "number": f"EXP-{uuid.uuid4().hex[:6]}",
        "top_variant_id": c["fg_v"]["id"],
        "top_qty": "100",
        "top_uom_id": c["pcs"],
        "location_id": c["supply"]["id"],
    }).json()
    completed = authed.post(f"/api/v1/inventory/bom-explosions/{run['id']}/execute").json()
    yarn_line = next(ln for ln in completed["lines"]
                     if ln["component_variant_id"] == c["yarn_v"]["id"])
    # 100 garments * 0.5 KG * 1.10 = 55 KG required.
    assert Decimal(yarn_line["gross_required_qty"]) == Decimal("55")
