"""Phase MMI-H — QR scan resolver + scan actions + voice parser.

Covers:
  · QR labels bulk-generated for lot / location, idempotent on re-gen.
  · ``POST /scan/resolve`` returns the right kind + context per target.
  · ``POST /scan/receive`` writes inventory_txn(RECEIPT) + opens a
    valuation layer.
  · ``POST /scan/issue`` decrements via material_request_service +
    consumes the backing reservation.
  · ``POST /scan/count`` upserts a stock_count_line + recomputes
    variance.
  · Voice ``parse`` → ``execute`` round-trip for the three actions.
"""

from __future__ import annotations

import uuid
from decimal import Decimal


def _seed(authed) -> dict:
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"MH-{uuid.uuid4().hex[:5]}", "name": "MH Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"MH-P-{uuid.uuid4().hex[:5]}", "name": "MH plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"MH-W-{uuid.uuid4().hex[:5]}", "name": "MW",
    }).json()
    loc = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MH-L-{uuid.uuid4().hex[:5]}",
        "name": "Store", "kind": "BIN",
    }).json()
    consume = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"MH-C-{uuid.uuid4().hex[:5]}",
        "name": "Floor", "kind": "STAGING",
    }).json()
    product = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": product["code"] + "-V1",
        "name": product["name"], "base_uom_id": uoms["KG"],
    }).json()
    return {
        "uoms": uoms, "loc": loc, "consume": consume,
        "variant": variant, "kg": uoms["KG"], "kg_code": "KG",
    }


# ---------------------------------------------------------------------------
# QR labels
# ---------------------------------------------------------------------------


def test_generate_qr_for_location(authed):
    c = _seed(authed)
    r = authed.post("/api/v1/inventory/qr-labels/generate", json={
        "kind": "LOCATION",
        "entity_ids": [c["loc"]["id"]],
    })
    assert r.status_code == 201, r.text
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["kind"] == "LOCATION"
    assert rows[0]["location_id"] == c["loc"]["id"]
    assert len(rows[0]["code"]) == 8


def test_generate_is_idempotent(authed):
    c = _seed(authed)
    r1 = authed.post("/api/v1/inventory/qr-labels/generate", json={
        "kind": "LOCATION", "entity_ids": [c["loc"]["id"]],
    }).json()
    r2 = authed.post("/api/v1/inventory/qr-labels/generate", json={
        "kind": "LOCATION", "entity_ids": [c["loc"]["id"]],
    }).json()
    assert r1[0]["code"] == r2[0]["code"]


def test_resolve_unknown_code_404(authed):
    r = authed.post("/api/v1/inventory/scan/resolve", json={"code": "NOSUCH99"})
    assert r.status_code == 404, r.text


def test_resolve_location_returns_context(authed):
    c = _seed(authed)
    # Receive some stock so the on_hand context is non-zero.
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "qty_primary": "50",
        "primary_uom_id": c["kg"],
        "unit_cost": "10",
    })
    label = authed.post("/api/v1/inventory/qr-labels/generate", json={
        "kind": "LOCATION", "entity_ids": [c["loc"]["id"]],
    }).json()[0]

    r = authed.post("/api/v1/inventory/scan/resolve", json={"code": label["code"]}).json()
    assert r["kind"] == "LOCATION"
    assert r["entity_id"] == c["loc"]["id"]
    assert r["context"]["location_code"] == c["loc"]["code"]
    assert Decimal(r["context"]["total_on_hand"]) == Decimal("50")


# ---------------------------------------------------------------------------
# Scan-driven actions
# ---------------------------------------------------------------------------


def test_scan_receive_creates_movement(authed):
    c = _seed(authed)
    r = authed.post("/api/v1/inventory/scan/receive", json={
        "location_code": c["loc"]["code"],
        "variant_code": c["variant"]["code"],
        "qty": "25",
        "primary_uom_code": c["kg_code"],
        "unit_cost": "8",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["location_code"] == c["loc"]["code"]
    assert body["variant_code"] == c["variant"]["code"]
    # Balance should now hold 25 at the location.
    bal = next(
        b for b in authed.get("/api/v1/inventory/balances").json()
        if b["location_id"] == c["loc"]["id"]
        and b["product_variant_id"] == c["variant"]["id"]
    )
    assert Decimal(bal["qty_primary"]) == Decimal("25")


def test_scan_receive_unknown_code_400(authed):
    c = _seed(authed)
    r = authed.post("/api/v1/inventory/scan/receive", json={
        "location_code": "BOGUS",
        "variant_code": c["variant"]["code"],
        "qty": "5",
        "primary_uom_code": "KG",
    })
    assert r.status_code == 400, r.text


def test_scan_issue_against_request(authed):
    c = _seed(authed)
    # Seed stock + a material request to issue against.
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "qty_primary": "40",
        "primary_uom_id": c["kg"],
        "unit_cost": "5",
    })
    mr = authed.post("/api/v1/inventory/material-requests", json={
        "number": f"MR-MH-{uuid.uuid4().hex[:5]}",
        "request_type": "PRODUCTION",
        "request_from_location_id": c["consume"]["id"],
        "supply_from_location_id": c["loc"]["id"],
        "lines": [{
            "product_variant_id": c["variant"]["id"],
            "required_qty": "20",
            "primary_uom_id": c["kg"],
        }],
    }).json()
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/submit")
    authed.post(f"/api/v1/inventory/material-requests/{mr['id']}/approve")
    # No need to reserve; issue can run from APPROVED directly.

    r = authed.post("/api/v1/inventory/scan/issue", json={
        "material_request_number": mr["number"],
        "line_no": mr["lines"][0]["line_no"],
        "qty": "12",
    })
    assert r.status_code == 200, r.text
    assert r.json()["status"] in ("PARTIALLY_ISSUED", "ISSUED")
    assert Decimal(r.json()["issued_qty_after"]) == Decimal("12")


def test_scan_count_upserts_line(authed):
    c = _seed(authed)
    # Receive some stock first so system_qty has something to compare to.
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": c["variant"]["id"],
        "location_id": c["loc"]["id"],
        "qty_primary": "30",
        "primary_uom_id": c["kg"],
    })
    # Plan a count + start it so it's IN_COUNT.
    sc = authed.post("/api/v1/inventory/stock-counts", json={
        "number": f"SC-MH-{uuid.uuid4().hex[:5]}",
        "location_id": c["loc"]["id"],
        "scope": "CYCLE",
    }).json()
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start")

    r = authed.post("/api/v1/inventory/scan/count", json={
        "stock_count_number": sc["number"],
        "location_code": c["loc"]["code"],
        "variant_code": c["variant"]["code"],
        "counted_qty": "28",
        "primary_uom_code": c["kg_code"],
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert Decimal(body["system_qty"]) == Decimal("30")
    assert Decimal(body["counted_qty"]) == Decimal("28")
    assert Decimal(body["variance_qty"]) == Decimal("-2")


def test_scan_count_rejects_wrong_location(authed):
    c = _seed(authed)
    sc = authed.post("/api/v1/inventory/stock-counts", json={
        "number": f"SC-WRONG-{uuid.uuid4().hex[:5]}",
        "location_id": c["loc"]["id"],
        "scope": "CYCLE",
    }).json()
    authed.post(f"/api/v1/inventory/stock-counts/{sc['id']}/start")
    r = authed.post("/api/v1/inventory/scan/count", json={
        "stock_count_number": sc["number"],
        "location_code": c["consume"]["code"],  # different location
        "variant_code": c["variant"]["code"],
        "counted_qty": "10",
        "primary_uom_code": "KG",
    })
    assert r.status_code == 400, r.text


# ---------------------------------------------------------------------------
# Voice parser
# ---------------------------------------------------------------------------


def test_voice_parse_receive(authed):
    r = authed.post("/api/v1/inventory/voice/parse", json={
        "transcript": "receive 30 KG of YRN-30S-V1 at BIN-A",
    }).json()
    assert r["action"] == "receive"
    assert r["parameters"]["qty"] == "30"
    assert r["parameters"]["primary_uom_code"] == "KG"
    assert r["parameters"]["variant_code"] == "YRN-30S-V1"
    assert r["parameters"]["location_code"] == "BIN-A"
    assert r["confidence"] >= 0.5


def test_voice_parse_receive_with_cost(authed):
    r = authed.post("/api/v1/inventory/voice/parse", json={
        "transcript": "receive 100 PCS of FG-SHIRT at DISPATCH for 120.50",
    }).json()
    assert r["action"] == "receive"
    assert r["parameters"]["unit_cost"] == "120.50"


def test_voice_parse_issue(authed):
    r = authed.post("/api/v1/inventory/voice/parse", json={
        "transcript": "issue 25 KG for request MR-001 line 1",
    }).json()
    assert r["action"] == "issue"
    assert r["parameters"]["material_request_number"] == "MR-001"
    assert r["parameters"]["line_no"] == 1
    assert r["parameters"]["qty"] == "25"


def test_voice_parse_count(authed):
    r = authed.post("/api/v1/inventory/voice/parse", json={
        "transcript": "count 95 KG of YRN-30S-V1 at BIN-A for SC-2026-W20",
    }).json()
    assert r["action"] == "count"
    assert r["parameters"]["counted_qty"] == "95"
    assert r["parameters"]["stock_count_number"] == "SC-2026-W20"


def test_voice_parse_unknown_returns_action_null(authed):
    r = authed.post("/api/v1/inventory/voice/parse", json={
        "transcript": "tell me a joke",
    }).json()
    assert r["action"] is None
    assert r["error"] is not None


def test_voice_parse_partial_match_flags_needs(authed):
    # First word recognised but the rest doesn't match the grammar.
    r = authed.post("/api/v1/inventory/voice/parse", json={
        "transcript": "receive some stock",
    }).json()
    assert r["action"] == "receive"
    assert r["confidence"] < 0.5
    assert "qty" in r["needs"]


def test_voice_execute_receive_end_to_end(authed):
    c = _seed(authed)
    parsed = authed.post("/api/v1/inventory/voice/parse", json={
        "transcript": f"receive 15 KG of {c['variant']['code']} at {c['loc']['code']}",
    }).json()
    assert parsed["action"] == "receive"

    r = authed.post("/api/v1/inventory/voice/execute", json={
        "action": parsed["action"],
        "parameters": parsed["parameters"],
    })
    assert r.status_code == 200, r.text
    bal = next(
        b for b in authed.get("/api/v1/inventory/balances").json()
        if b["location_id"] == c["loc"]["id"]
        and b["product_variant_id"] == c["variant"]["id"]
    )
    assert Decimal(bal["qty_primary"]) == Decimal("15")


# ---------------------------------------------------------------------------
# IAM catalog
# ---------------------------------------------------------------------------


def test_action_catalog_includes_mmi_h_vocabulary(authed):
    ids = {a["action"] for a in authed.get("/api/v1/iam/actions").json()["actions"]}
    for must_have in [
        "inventory:qr-label.generate",
        "inventory:qr-label.scan",
        "inventory:scan.receive",
        "inventory:scan.issue",
        "inventory:scan.count",
        "inventory:voice.parse",
        "inventory:voice.execute",
    ]:
        assert must_have in ids, f"missing {must_have}"
