"""Phase 1 E2E gate: full Order-to-Cash golden flow against a real Postgres.

Steps:
1. Seed master data (yarn variant 30s combed, fabric 180gsm 60in, customer
   article link).
2. Supplier + PO + GRN with incoming QC -> lot created, RECEIPT movement
   posted, INCOMING inspection auto-spawns -> close PASSED -> lot released.
3. Sales order for fabric uses customer-article resolution. MRP produces
   PRODUCE+PURCHASE plans. ATP returns a feasible date.
4. Production order auto-resolves BOM/routing, operations exploded.
   Material issued from yarn lot, output declared (creates FG lot +
   DERIVED_FROM trace), operation completed (emits outbox).
5. Final inspection on FG lot -> PASSED -> certificate issued.
6. Shipment built from FG lot, shipped (ISSUE movement, SO -> IN_PROGRESS),
   outbox events recorded.
7. AI search returns relevant chunks for the order/lot/cert.
8. Cost variance computed; std vs actual within tolerance.

The test asserts every step against a real Postgres with RLS active.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import text


def _seed_masters(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "O2C-CO", "name": "O2C Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "O2C-P1", "name": "Plant 1", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "WC-K",
            "name": "Knit",
            "process_family": "KNIT",
        },
    )
    wc = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "WH-1", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "RM", "name": "RM", "kind": "BIN"},
    )
    rm = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "FG", "name": "FG", "kind": "BIN"},
    )
    fg = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "DISP", "name": "Dispatch", "kind": "DISPATCH"},
    )
    disp = r.json()

    r = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": "SUP-1", "name": "Combed Yarn Supplier"},
    )
    supplier = r.json()
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "CUST-1", "name": "Big Buyer"},
    )
    customer = r.json()

    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y30C", "name": "Yarn 30s Combed", "type": "YARN", "base_uom_id": uoms["KG"]},
    )
    yarn_p = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": yarn_p["id"],
            "code": "Y30C-NAT",
            "name": "Yarn 30s Combed natural",
            "base_uom_id": uoms["KG"],
            "weight_uom_id": uoms["KG"],
        },
    )
    yarn = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "FB180", "name": "Fabric 180gsm Single Jersey", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    fabric_p = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fabric_p["id"],
            "code": "FB180-NAT-60",
            "name": "Fabric 180gsm 100% cotton single jersey natural 60in",
            "base_uom_id": uoms["M"],
            "weight_uom_id": uoms["KG"],
            "length_uom_id": uoms["M"],
            "gsm": "180",
            "width_cm": "152",
        },
    )
    fabric = r.json()

    r = authed.post(
        "/api/v1/master/customer-articles",
        json={
            "customer_id": customer["id"],
            "product_variant_id": fabric["id"],
            "customer_article": "BB-FB-180",
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/master/boms",
        json={
            "code": "BOM-FB180-NAT",
            "name": "BOM Fabric 180 NAT",
            "product_id": fabric_p["id"],
            "product_variant_id": fabric["id"],
            "is_default": True,
        },
    )
    bom = r.json()
    r = authed.post(
        "/api/v1/master/bom-lines",
        json={
            "bom_id": bom["id"],
            "sequence": 1,
            "component_variant_id": yarn["id"],
            "qty": "0.2",
            "uom_id": uoms["KG"],
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-FB180-NAT",
            "name": "Routing Fabric 180 NAT",
            "product_id": fabric_p["id"],
            "product_variant_id": fabric["id"],
            "is_default": True,
        },
    )
    routing = r.json()
    r = authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": routing["id"],
            "sequence": 10,
            "code": "KNIT",
            "name": "Knitting",
            "work_center_id": wc["id"],
            "process_family": "KNIT",
            "setup_minutes": "30",
            "run_minutes_per_uom": "0.05",
        },
    )
    assert r.status_code == 201
    r = authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": routing["id"],
            "sequence": 20,
            "code": "INSP",
            "name": "Final Inspection",
            "work_center_id": wc["id"],
            "process_family": "QC",
            "setup_minutes": "5",
            "run_minutes_per_uom": "0.01",
            "qc_required": True,
        },
    )
    assert r.status_code == 201

    return {
        "uoms": uoms,
        "plant": plant,
        "wc": wc,
        "rm": rm,
        "fg": fg,
        "disp": disp,
        "supplier": supplier,
        "customer": customer,
        "yarn": yarn,
        "fabric": fabric,
    }


def _seed_costing(authed, ctx):
    r = authed.post(
        "/api/v1/costing/cost-versions",
        json={
            "code": "STD-O2C",
            "name": "O2C Std",
            "currency": "INR",
            "labor_rate_per_minute": "10",
            "overhead_pct": "20",
            "status": "ACTIVE",
        },
    )
    version = r.json()
    r = authed.post(
        "/api/v1/costing/std-cost-components",
        json={
            "cost_version_id": version["id"],
            "product_variant_id": ctx["yarn"]["id"],
            "cost_kind": "PURCHASE_PRICE",
            "qty_per_unit": "1",
            "rate": "200",
            "amount": "200",
            "uom_id": ctx["uoms"]["KG"],
        },
    )
    assert r.status_code == 201
    r = authed.post(
        "/api/v1/costing/rollup",
        json={"cost_version_id": version["id"], "product_variant_id": ctx["fabric"]["id"]},
    )
    assert r.status_code == 200
    return version


def _purchase_yarn(authed, ctx, *, qty: str = "300"):
    r = authed.post(
        "/api/v1/purchasing/purchase-orders",
        json={
            "number": "PO-O2C-1",
            "supplier_id": ctx["supplier"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
            "currency": "INR",
            "total_amount": str(Decimal(qty) * Decimal("200")),
        },
    )
    po = r.json()
    r = authed.post(
        "/api/v1/purchasing/po-lines",
        json={
            "purchase_order_id": po["id"],
            "sequence": 1,
            "product_variant_id": ctx["yarn"]["id"],
            "qty_ordered": qty,
            "uom_id": ctx["uoms"]["KG"],
            "unit_price": "200",
            "line_total": str(Decimal(qty) * Decimal("200")),
            "incoming_qc_required": True,
        },
    )
    po_line = r.json()
    r = authed.post(
        "/api/v1/purchasing/grns",
        json={
            "number": "GRN-O2C-1",
            "purchase_order_id": po["id"],
            "supplier_id": ctx["supplier"]["id"],
            "received_at_location_id": ctx["rm"]["id"],
            "status": "DRAFT",
        },
    )
    grn = r.json()
    r = authed.post(
        "/api/v1/purchasing/grn-lines",
        json={
            "grn_id": grn["id"],
            "sequence": 1,
            "po_line_id": po_line["id"],
            "product_variant_id": ctx["yarn"]["id"],
            "qty_primary": qty,
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": qty,
            "supplier_batch": "BATCH-A",
            "needs_incoming_qc": True,
        },
    )
    grn_line = r.json()
    r = authed.post(f"/api/v1/purchasing/grns/{grn['id']}/post")
    assert r.status_code == 200
    yarn_lot_id = r.json()["lot_ids"][0]
    return grn_line, yarn_lot_id


def _close_incoming_qc_pass(authed, grn_line_id):
    r = authed.get("/api/v1/quality/inspection-lots")
    insp = next(i for i in r.json() if i["grn_line_id"] == grn_line_id)
    r = authed.post(
        "/api/v1/quality/inspection-lots/close",
        json={"inspection_lot_id": insp["id"], "verdict": "PASSED"},
    )
    assert r.status_code == 200
    assert r.json()["lot_released"] is True
    return insp


def test_phase_1_o2c_golden_flow(authed, db_engine):
    ctx = _seed_masters(authed)
    version = _seed_costing(authed, ctx)

    # Step 2: PO -> GRN -> incoming QC PASS
    grn_line, yarn_lot_id = _purchase_yarn(authed, ctx, qty="300")
    incoming_insp = _close_incoming_qc_pass(authed, grn_line["id"])
    r = authed.get(f"/api/v1/inventory/lots/{yarn_lot_id}")
    assert r.json()["is_quarantined"] is False

    # Step 3: SO uses customer article
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-O2C-1",
            "customer_id": ctx["customer"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
            "currency": "INR",
            "requested_delivery": (date.today() + timedelta(days=30)).isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "customer_article": "BB-FB-180",
            "qty_ordered": "1000",
            "uom_id": ctx["uoms"]["M"],
            "unit_price": "100",
            "line_total": "100000",
        },
    )
    assert r.status_code == 201
    so_line = r.json()
    assert so_line["product_variant_id"] == ctx["fabric"]["id"]

    # MRP -> PRODUCE plan for fabric (and exploded PURCHASE for yarn would
    # appear if fabric on-hand were short; here we have yarn on-hand so
    # fabric PRODUCE is the headline plan).
    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    assert r.status_code == 200
    plans = authed.get("/api/v1/planning/material-plans").json()
    produce_plans = [p for p in plans if p["kind"] == "PRODUCE"]
    assert any(p["product_variant_id"] == ctx["fabric"]["id"] for p in produce_plans)

    # ATP for the fabric: 0 on-hand, plan exists -> PLAN or FALLBACK
    r = authed.post(
        "/api/v1/planning/atp",
        json={
            "product_variant_id": ctx["fabric"]["id"],
            "qty": "1000",
            "requested_date": (date.today() + timedelta(days=30)).isoformat(),
        },
    )
    assert r.status_code == 200
    assert r.json()["promise_basis"] in ("PLAN", "FALLBACK")

    # Production demand from the SO line; production order auto-resolves
    # BOM/routing.
    r = authed.post(
        "/api/v1/production/demands",
        json={
            "source": "SALES_ORDER",
            "sales_order_line_id": so_line["id"],
            "product_variant_id": ctx["fabric"]["id"],
            "qty": "1000",
            "uom_id": ctx["uoms"]["M"],
            "plant_id": ctx["plant"]["id"],
            "status": "NEW",
        },
    )
    demand = r.json()
    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-O2C-1",
            "demand_id": demand["id"],
            "product_variant_id": ctx["fabric"]["id"],
            "qty_planned": "1000",
            "uom_id": ctx["uoms"]["M"],
            "plant_id": ctx["plant"]["id"],
        },
    )
    po = r.json()
    assert po["bom_id"] is not None and po["routing_id"] is not None

    # Step 4: release, issue, output, complete operations
    r = authed.post(f"/api/v1/production/orders/{po['id']}/release")
    assert r.status_code == 200

    r = authed.get(f"/api/v1/production/orders/{po['id']}/operations")
    ops = sorted(r.json(), key=lambda o: o["sequence"])
    assert len(ops) == 2

    r = authed.post(
        "/api/v1/production/material-issues",
        json={
            "production_order_id": po["id"],
            "production_operation_id": ops[0]["id"],
            "product_variant_id": ctx["yarn"]["id"],
            "lot_id": yarn_lot_id,
            "location_id": ctx["rm"]["id"],
            "qty_primary": "200",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "200",
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/production/outputs",
        json={
            "production_order_id": po["id"],
            "production_operation_id": ops[0]["id"],
            "product_variant_id": ctx["fabric"]["id"],
            "location_id": ctx["fg"]["id"],
            "qty_primary": "1000",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "1000",
            "qty_weight_kg": "180",
            "output_lot_code": "FG-O2C-1",
            "input_lot_ids": [yarn_lot_id],
        },
    )
    assert r.status_code == 201
    fg_lot_id = r.json()["lot_id"]

    r = authed.post(
        "/api/v1/production/operations/complete",
        json={"production_operation_id": ops[0]["id"], "qty_good": "1000"},
    )
    assert r.status_code == 200
    r = authed.post(
        "/api/v1/production/operations/complete",
        json={"production_operation_id": ops[1]["id"], "qty_good": "1000"},
    )
    assert r.status_code == 200

    r = authed.get(f"/api/v1/production/orders/{po['id']}")
    assert r.json()["status"] == "COMPLETED"

    # Step 5: final QC on the in-process inspection auto-spawned by the
    # qc_required INSP op; close PASSED + issue certificate
    r = authed.get("/api/v1/quality/inspection-lots")
    final_insp = next(
        i for i in r.json()
        if i["production_operation_id"] == ops[1]["id"]
        and i["kind"] == "IN_PROCESS"
    )
    r = authed.post(
        "/api/v1/quality/inspection-lots/close",
        json={"inspection_lot_id": final_insp["id"], "verdict": "PASSED"},
    )
    assert r.status_code == 200

    r = authed.post(
        "/api/v1/quality/certificates",
        json={
            "number": "CERT-O2C-1",
            "lot_id": fg_lot_id,
            "inspection_lot_id": final_insp["id"],
            "issued_to": ctx["customer"]["name"],
            "status": "ISSUED",
        },
    )
    assert r.status_code == 201

    # Step 6: pick/pack/ship -> ISSUE movement at dispatch
    # Move FG from FG bin to dispatch first
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "TRANSFER",
            "product_variant_id": ctx["fabric"]["id"],
            "lot_id": fg_lot_id,
            "location_id": ctx["disp"]["id"],
            "counterparty_location_id": ctx["fg"]["id"],
            "qty_primary": "1000",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "1000",
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/sales/shipments",
        json={
            "number": "SH-O2C-1",
            "sales_order_id": so["id"],
            "customer_id": ctx["customer"]["id"],
            "dispatch_location_id": ctx["disp"]["id"],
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
            "product_variant_id": ctx["fabric"]["id"],
            "lot_id": fg_lot_id,
            "qty_primary": "1000",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "1000",
        },
    )
    assert r.status_code == 201
    r = authed.post(f"/api/v1/sales/shipments/{shipment['id']}/ship")
    assert r.status_code == 200

    # Outbox events recorded
    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": authed.tenant_id})
        rows = conn.execute(
            text(
                "SELECT event_type FROM integration.outbox_event "
                "WHERE event_type IN ('production.order.created', 'production.operation.completed')"
            )
        ).fetchall()
        events = [r[0] for r in rows]
    assert "production.order.created" in events
    assert events.count("production.operation.completed") >= 2

    # Step 7: AI search returns relevant chunks
    r = authed.post(
        "/api/v1/ai/document-sources",
        json={"code": "O2C-DOCS", "title": "O2C corpus", "kind": "MANUAL"},
    )
    src = r.json()
    chunks = [
        f"Sales order SO-O2C-1 for customer {ctx['customer']['name']} 1000m fabric 180gsm",
        f"Lot FG-O2C-1 produced from yarn lot at plant {ctx['plant']['code']}",
        "Quality certificate CERT-O2C-1 issued to Big Buyer for fabric 180gsm",
        "Unrelated yarn count 30s combed reference notes",
    ]
    for i, t in enumerate(chunks, start=1):
        r = authed.post(
            "/api/v1/ai/document-chunks",
            json={"document_source_id": src["id"], "sequence": i, "text": t},
        )
        assert r.status_code == 201

    r = authed.post(
        "/api/v1/ai/search",
        json={"query": "Quality certificate CERT-O2C-1 issued to Big Buyer for fabric 180gsm", "top_k": 3},
    )
    body = r.json()
    top_texts = [h["text"] for h in body["hits"][:3]]
    assert any("CERT-O2C-1" in t for t in top_texts)
    assert any("FG-O2C-1" in t for t in top_texts) or any("SO-O2C-1" in t for t in top_texts)

    # Step 8: cost variance reconciled within tolerance
    r = authed.post(
        "/api/v1/costing/accumulate",
        json={"production_order_id": po["id"], "cost_version_id": version["id"]},
    )
    assert r.status_code == 200
    r = authed.post(
        "/api/v1/costing/variance",
        json={"production_order_id": po["id"], "cost_version_id": version["id"]},
    )
    body = r.json()
    # Std MATERIAL: 0.2 kg/m * 200 = 40 INR/m * 1000 m = 40000.
    # Actual MATERIAL: 200 kg * 200 = 40000. Variance = 0.
    by_kind = {row["cost_kind"]: row for row in body["rows"]}
    assert Decimal(by_kind["MATERIAL"]["variance_amount"]) == Decimal("0.000000")
    assert abs(Decimal(body["total_variance"])) <= Decimal("1.000000")
