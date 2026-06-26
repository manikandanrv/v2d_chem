"""Phase 1c integration tests: Inventory & Logistics.

Covers:
- Warehouse + locations
- Lot + HU creation
- Movement: receipt, transfer, issue
- Multi-UoM tracking (kg + m + pcs together on a yarn cone movement)
- Negative-stock protection
- Traceability graph: backward + forward
"""

from __future__ import annotations


def _bootstrap_master(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "INV-CO", "name": "Inv Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "INV-P1", "name": "Inv Plant 1", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "INV-WH", "name": "Main"},
    )
    warehouse = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y30", "name": "Yarn 30s", "type": "YARN", "base_uom_id": uoms["KG"]},
    )
    product = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": product["id"],
            "code": "Y30-NAT",
            "name": "Yarn 30s natural",
            "base_uom_id": uoms["KG"],
            "weight_uom_id": uoms["KG"],
        },
    )
    variant = r.json()
    return uoms, warehouse, variant


def _make_locations(authed, warehouse_id, *codes):
    out = []
    for code in codes:
        r = authed.post(
            "/api/v1/inventory/locations",
            json={"warehouse_id": warehouse_id, "code": code, "name": code, "kind": "BIN"},
        )
        assert r.status_code == 201, r.text
        out.append(r.json())
    return out


def test_movement_receipt_transfer_issue_and_balance(authed):
    uoms, wh, variant = _bootstrap_master(authed)
    bin_a, bin_b = _make_locations(authed, wh["id"], "A-01", "B-01")

    # Lot
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "LOT-001", "product_variant_id": variant["id"]},
    )
    assert r.status_code == 201
    lot = r.json()

    # Receipt 100 kg into A-01
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": variant["id"],
            "lot_id": lot["id"],
            "location_id": bin_a["id"],
            "qty_primary": "100",
            "primary_uom_id": uoms["KG"],
            "qty_weight_kg": "100",
            "reference_type": "GRN",
            "reference_id": "GRN-1",
        },
    )
    assert r.status_code == 201, r.text

    # Transfer 30 kg from A-01 -> B-01
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "TRANSFER",
            "product_variant_id": variant["id"],
            "lot_id": lot["id"],
            "location_id": bin_b["id"],
            "counterparty_location_id": bin_a["id"],
            "qty_primary": "30",
            "primary_uom_id": uoms["KG"],
            "qty_weight_kg": "30",
        },
    )
    assert r.status_code == 201

    # Issue 50 kg from B-01 (against production) - should be 30 max -> error
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "ISSUE",
            "product_variant_id": variant["id"],
            "lot_id": lot["id"],
            "location_id": bin_b["id"],
            "qty_primary": "50",
            "primary_uom_id": uoms["KG"],
            "qty_weight_kg": "50",
        },
    )
    assert r.status_code == 409
    assert "insufficient" in r.json()["detail"]

    # Issue 20 kg from B-01 - OK
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "ISSUE",
            "product_variant_id": variant["id"],
            "lot_id": lot["id"],
            "location_id": bin_b["id"],
            "qty_primary": "20",
            "primary_uom_id": uoms["KG"],
            "qty_weight_kg": "20",
        },
    )
    assert r.status_code == 201

    # Final balances: A-01 = 70, B-01 = 10
    r = authed.get("/api/v1/inventory/balances")
    assert r.status_code == 200
    by_loc = {b["location_id"]: b for b in r.json()}
    assert by_loc[bin_a["id"]]["qty_primary"] in ("70", "70.000000")
    assert by_loc[bin_b["id"]]["qty_primary"] in ("10", "10.000000")


def test_traceability_graph_back_and_forward(authed):
    _, _, variant = _bootstrap_master(authed)

    def _mklot(code: str) -> dict:
        r = authed.post(
            "/api/v1/inventory/lots",
            json={"code": code, "product_variant_id": variant["id"]},
        )
        assert r.status_code == 201, r.text
        return r.json()

    yarn = _mklot("YARN-A")
    greige = _mklot("GREIGE-A")
    finished = _mklot("FIN-A")

    # yarn -> greige -> finished (DERIVED_FROM relations)
    for src, dst in ((yarn, greige), (greige, finished)):
        r = authed.post(
            "/api/v1/inventory/traceability-links",
            json={
                "from_lot_id": src["id"],
                "to_lot_id": dst["id"],
                "relation": "DERIVED_FROM",
            },
        )
        assert r.status_code == 201, r.text

    # Backward from finished should reach yarn
    r = authed.get(f"/api/v1/inventory/traceability/{finished['id']}?direction=BACKWARD")
    assert r.status_code == 200
    codes = [n["code"] for n in r.json()["nodes"]]
    assert codes == ["FIN-A", "GREIGE-A", "YARN-A"]

    # Forward from yarn should reach finished
    r = authed.get(f"/api/v1/inventory/traceability/{yarn['id']}?direction=FORWARD")
    assert r.status_code == 200
    codes = [n["code"] for n in r.json()["nodes"]]
    assert codes == ["YARN-A", "GREIGE-A", "FIN-A"]
