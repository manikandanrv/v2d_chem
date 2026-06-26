"""Phase 1e integration tests: Sales.

Covers:
- Customer + customer_article_link mapping resolves to internal variant on
  SO line creation.
- Shipment shipping issues stock from the dispatch location and bumps
  ``sales_order_line.qty_shipped``.
- Insufficient stock at dispatch -> 409.
- Claim record links back to lot/SO/shipment.
"""

from __future__ import annotations


def _bootstrap_master(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "SAL-CO", "name": "Sales Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "SAL-P1", "name": "Sales Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "SAL-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "DISPATCH-1", "name": "Dispatch", "kind": "DISPATCH"},
    )
    loc = r.json()
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "CUST-1", "name": "Big Buyer Co"},
    )
    customer = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "FB-180", "name": "Fabric 180gsm", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    product = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": product["id"],
            "code": "FB-180-NAT-60",
            "name": "Fabric 180gsm NAT 60in",
            "base_uom_id": uoms["M"],
            "weight_uom_id": uoms["KG"],
            "length_uom_id": uoms["M"],
            "gsm": "180",
            "width_cm": "152",
        },
    )
    variant = r.json()
    r = authed.post(
        "/api/v1/master/customer-articles",
        json={
            "customer_id": customer["id"],
            "product_variant_id": variant["id"],
            "customer_article": "BBC-FB-180",
        },
    )
    assert r.status_code == 201, r.text

    return {
        "uoms": uoms,
        "plant": plant,
        "wh": wh,
        "location": loc,
        "customer": customer,
        "variant": variant,
    }


def _seed_stock(authed, *, ctx, qty: str = "500"):
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "FG-LOT-1", "product_variant_id": ctx["variant"]["id"]},
    )
    assert r.status_code == 201
    lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "PRODUCE",
            "product_variant_id": ctx["variant"]["id"],
            "lot_id": lot["id"],
            "location_id": ctx["location"]["id"],
            "qty_primary": qty,
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": qty,
        },
    )
    assert r.status_code == 201, r.text
    return lot


def test_so_line_resolves_customer_article_and_shipment_ships(authed):
    ctx = _bootstrap_master(authed)
    lot = _seed_stock(authed, ctx=ctx, qty="500")

    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-1",
            "customer_id": ctx["customer"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
            "currency": "INR",
            "total_amount": "100000",
        },
    )
    assert r.status_code == 201, r.text
    so = r.json()

    # Customer article resolves to the linked internal variant (no
    # product_variant_id supplied)
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "customer_article": "BBC-FB-180",
            "qty_ordered": "300",
            "uom_id": ctx["uoms"]["M"],
            "unit_price": "100",
            "line_total": "30000",
        },
    )
    assert r.status_code == 201, r.text
    so_line = r.json()
    assert so_line["product_variant_id"] == ctx["variant"]["id"]

    # Unknown customer article -> 404
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 2,
            "customer_article": "DOES-NOT-EXIST",
            "qty_ordered": "1",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    assert r.status_code == 404

    # Release for the line
    r = authed.post(
        "/api/v1/sales/releases",
        json={
            "number": "REL-1",
            "sales_order_line_id": so_line["id"],
            "qty": "300",
            "status": "RELEASED",
        },
    )
    assert r.status_code == 201

    # Shipment + line
    r = authed.post(
        "/api/v1/sales/shipments",
        json={
            "number": "SH-1",
            "sales_order_id": so["id"],
            "customer_id": ctx["customer"]["id"],
            "dispatch_location_id": ctx["location"]["id"],
            "status": "DRAFT",
        },
    )
    assert r.status_code == 201
    shipment = r.json()
    r = authed.post(
        "/api/v1/sales/shipment-lines",
        json={
            "shipment_id": shipment["id"],
            "sequence": 1,
            "sales_order_line_id": so_line["id"],
            "product_variant_id": ctx["variant"]["id"],
            "lot_id": lot["id"],
            "qty_primary": "300",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "300",
        },
    )
    assert r.status_code == 201

    r = authed.post(f"/api/v1/sales/shipments/{shipment['id']}/ship")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["posted_lines"] == 1
    assert len(body["inventory_txn_ids"]) == 1

    r = authed.get(f"/api/v1/sales/shipments/{shipment['id']}")
    assert r.json()["status"] == "SHIPPED"
    r = authed.get(f"/api/v1/sales/order-lines/{so_line['id']}")
    assert r.json()["qty_shipped"] in ("300", "300.000000")
    r = authed.get(f"/api/v1/sales/orders/{so['id']}")
    assert r.json()["status"] == "IN_PROGRESS"

    # 200 m left at dispatch
    r = authed.get("/api/v1/inventory/balances")
    bals = [b for b in r.json() if b["lot_id"] == lot["id"]]
    assert bals[0]["qty_primary"] in ("200", "200.000000")

    # Re-ship -> 409
    r = authed.post(f"/api/v1/sales/shipments/{shipment['id']}/ship")
    assert r.status_code == 409


def test_insufficient_stock_blocks_ship_and_claim_link(authed):
    ctx = _bootstrap_master(authed)
    lot = _seed_stock(authed, ctx=ctx, qty="50")

    r = authed.post(
        "/api/v1/sales/orders",
        json={"number": "SO-2", "customer_id": ctx["customer"]["id"], "status": "CONFIRMED"},
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["variant"]["id"],
            "qty_ordered": "100",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    so_line = r.json()
    r = authed.post(
        "/api/v1/sales/shipments",
        json={
            "number": "SH-2",
            "sales_order_id": so["id"],
            "customer_id": ctx["customer"]["id"],
            "dispatch_location_id": ctx["location"]["id"],
            "status": "DRAFT",
        },
    )
    shipment = r.json()
    r = authed.post(
        "/api/v1/sales/shipment-lines",
        json={
            "shipment_id": shipment["id"],
            "sequence": 1,
            "sales_order_line_id": so_line["id"],
            "product_variant_id": ctx["variant"]["id"],
            "lot_id": lot["id"],
            "qty_primary": "100",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "100",
        },
    )
    assert r.status_code == 201

    r = authed.post(f"/api/v1/sales/shipments/{shipment['id']}/ship")
    assert r.status_code == 409
    assert "insufficient" in r.json()["detail"]

    # Claim wires back to the lot + SO
    r = authed.post(
        "/api/v1/sales/claims",
        json={
            "number": "CL-1",
            "customer_id": ctx["customer"]["id"],
            "sales_order_id": so["id"],
            "lot_id": lot["id"],
            "reason": "shade off",
            "is_quality_related": True,
            "status": "OPEN",
        },
    )
    assert r.status_code == 201
    claim = r.json()
    assert claim["lot_id"] == lot["id"]
    assert claim["sales_order_id"] == so["id"]
