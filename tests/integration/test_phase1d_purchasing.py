"""Phase 1d integration tests: Purchasing.

Covers:
- Master setup (org/plant/warehouse/location, supplier, yarn variant).
- PR -> RFQ -> PO -> GRN flow with line creation.
- GRN posting auto-creates an ``inventory.lot`` and a RECEIPT inventory
  movement; ``po_line.qty_received`` is bumped.
- Re-posting a GRN raises 409.
- AP invoice stub linked back to the PO + GRN.
"""

from __future__ import annotations


def _bootstrap_supply_chain(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "PUR-CO", "name": "Pur Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "PUR-P1", "name": "Pur Plant 1", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "PUR-WH", "name": "Main"},
    )
    warehouse = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": warehouse["id"], "code": "BIN-IN-01", "name": "Inbound 01", "kind": "BIN"},
    )
    inbound_loc = r.json()

    r = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": "SUP-1", "name": "Yarn Supplier 1"},
    )
    supplier = r.json()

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
    return {
        "uoms": uoms,
        "plant": plant,
        "warehouse": warehouse,
        "location": inbound_loc,
        "supplier": supplier,
        "variant": variant,
    }


def test_pr_rfq_po_grn_post_flow_creates_lot_and_receipt(authed):
    ctx = _bootstrap_supply_chain(authed)

    # 1. Requisition + line
    r = authed.post(
        "/api/v1/purchasing/requisitions",
        json={"number": "PR-1001", "plant_id": ctx["plant"]["id"], "status": "DRAFT"},
    )
    assert r.status_code == 201, r.text
    pr = r.json()

    r = authed.post(
        "/api/v1/purchasing/requisition-lines",
        json={
            "requisition_id": pr["id"],
            "sequence": 1,
            "product_variant_id": ctx["variant"]["id"],
            "qty": "200",
            "uom_id": ctx["uoms"]["KG"],
        },
    )
    assert r.status_code == 201
    pr_line = r.json()

    # 2. RFQ + line
    r = authed.post(
        "/api/v1/purchasing/rfqs",
        json={"number": "RFQ-1001", "requisition_id": pr["id"], "status": "OPEN"},
    )
    assert r.status_code == 201
    rfq = r.json()
    r = authed.post(
        "/api/v1/purchasing/rfq-lines",
        json={
            "rfq_id": rfq["id"],
            "sequence": 1,
            "product_variant_id": ctx["variant"]["id"],
            "qty": "200",
            "uom_id": ctx["uoms"]["KG"],
        },
    )
    assert r.status_code == 201

    # 3. PO + line
    r = authed.post(
        "/api/v1/purchasing/purchase-orders",
        json={
            "number": "PO-1001",
            "supplier_id": ctx["supplier"]["id"],
            "rfq_id": rfq["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
            "currency": "INR",
            "total_amount": "60000",
        },
    )
    assert r.status_code == 201
    po = r.json()

    r = authed.post(
        "/api/v1/purchasing/po-lines",
        json={
            "purchase_order_id": po["id"],
            "sequence": 1,
            "requisition_line_id": pr_line["id"],
            "product_variant_id": ctx["variant"]["id"],
            "qty_ordered": "200",
            "uom_id": ctx["uoms"]["KG"],
            "unit_price": "300",
            "line_total": "60000",
            "incoming_qc_required": True,
        },
    )
    assert r.status_code == 201
    po_line = r.json()

    # 4. GRN draft + line
    r = authed.post(
        "/api/v1/purchasing/grns",
        json={
            "number": "GRN-1001",
            "purchase_order_id": po["id"],
            "supplier_id": ctx["supplier"]["id"],
            "received_at_location_id": ctx["location"]["id"],
            "status": "DRAFT",
        },
    )
    assert r.status_code == 201
    grn = r.json()

    r = authed.post(
        "/api/v1/purchasing/grn-lines",
        json={
            "grn_id": grn["id"],
            "sequence": 1,
            "po_line_id": po_line["id"],
            "product_variant_id": ctx["variant"]["id"],
            "qty_primary": "200",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "200",
            "supplier_batch": "BATCH-A",
            "shade": "NAT",
            "needs_incoming_qc": True,
        },
    )
    assert r.status_code == 201
    grn_line = r.json()
    assert grn_line["lot_id"] is None  # not posted yet

    # 5. Post GRN -> lot created, RECEIPT movement, qty_received bumped
    r = authed.post(f"/api/v1/purchasing/grns/{grn['id']}/post")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["posted_lines"] == 1
    assert len(body["lot_ids"]) == 1
    assert len(body["inventory_txn_ids"]) == 1

    # GRN status flipped + lot stamped on line
    r = authed.get(f"/api/v1/purchasing/grns/{grn['id']}")
    assert r.json()["status"] == "POSTED"
    r = authed.get(f"/api/v1/purchasing/grn-lines/{grn_line['id']}")
    assert r.json()["lot_id"] == body["lot_ids"][0]

    # PO line qty_received bumped, PO header to RECEIVING
    r = authed.get(f"/api/v1/purchasing/po-lines/{po_line['id']}")
    assert r.json()["qty_received"] in ("200", "200.000000")
    r = authed.get(f"/api/v1/purchasing/purchase-orders/{po['id']}")
    assert r.json()["status"] == "RECEIVING"

    # 6. Inventory balance reflects 200 kg at the inbound location
    r = authed.get("/api/v1/inventory/balances")
    bals = [
        b for b in r.json()
        if b["location_id"] == ctx["location"]["id"]
        and b["lot_id"] == body["lot_ids"][0]
    ]
    assert len(bals) == 1
    assert bals[0]["qty_primary"] in ("200", "200.000000")
    assert bals[0]["qty_weight_kg"] in ("200", "200.000000")

    # Lot was flagged quarantined because needs_incoming_qc=True
    r = authed.get(f"/api/v1/inventory/lots/{body['lot_ids'][0]}")
    assert r.json()["is_quarantined"] is True
    assert r.json()["supplier_batch"] == "BATCH-A"

    # 7. Posting again is a 409
    r = authed.post(f"/api/v1/purchasing/grns/{grn['id']}/post")
    assert r.status_code == 409
    assert "already posted" in r.json()["detail"]

    # 8. AP invoice stub linked back
    r = authed.post(
        "/api/v1/purchasing/ap-invoice-stubs",
        json={
            "number": "AP-1001",
            "supplier_id": ctx["supplier"]["id"],
            "purchase_order_id": po["id"],
            "grn_id": grn["id"],
            "currency": "INR",
            "total_amount": "60000",
            "status": "RECEIVED",
        },
    )
    assert r.status_code == 201
    ap = r.json()
    assert ap["purchase_order_id"] == po["id"]
    assert ap["grn_id"] == grn["id"]


def test_post_grn_with_no_lines_409(authed):
    ctx = _bootstrap_supply_chain(authed)
    r = authed.post(
        "/api/v1/purchasing/purchase-orders",
        json={"number": "PO-EMPTY", "supplier_id": ctx["supplier"]["id"], "status": "CONFIRMED"},
    )
    po = r.json()
    r = authed.post(
        "/api/v1/purchasing/grns",
        json={
            "number": "GRN-EMPTY",
            "purchase_order_id": po["id"],
            "supplier_id": ctx["supplier"]["id"],
            "received_at_location_id": ctx["location"]["id"],
            "status": "DRAFT",
        },
    )
    grn = r.json()
    r = authed.post(f"/api/v1/purchasing/grns/{grn['id']}/post")
    assert r.status_code == 409
    assert "no lines" in r.json()["detail"]
