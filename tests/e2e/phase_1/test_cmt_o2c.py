"""Phase 1l garment-shaped E2E: Cut-Make-Trim O2C against real Postgres.

Steps:
1. Seed Style master (SS26 Tee with COLOR x SIZE matrix), explode -> 6 SKUs.
2. Define a CMT routing template (CUT -> BUNDLE -> SEW -> FINISH -> PACK)
   bound to the parent product, with the FINISH op qc_required.
3. Define consumption rules (fabric per garment, trim label per garment),
   generate a per-SKU BOM via ``/styles/{id}/generate-bom`` for the chosen
   color/size cell.
4. Cost rollup at the Style level produces per-SKU cost, totalled for
   visibility by color and size.
5. Receive fabric (GRN -> incoming QC pass -> released lot) + trim stock.
6. Sales order for the SKU. MRP run aggregates demand.
7. Production order for the SKU auto-resolves the per-SKU BOM + CMT
   routing. Issue components, declare FG (garment lot, traceability link
   from fabric -> garment), complete every op including the qc_required
   FINISH op (in-process inspection auto-spawned).
8. Subcontract dispatch + return: simulate sending greige to an embroidery
   subcontractor, receiving back. Stock balances reconcile.
9. Demonstrate rework spawn: a separate FAILED inspection on a small
   quarantined lot spawns a rework production order.
10. Variance computed for the main PO; verifies cost is reconciled.
11. Traceability: fabric lot -> garment lot path is reachable.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def _seed_style_and_routing(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "GMT-CO", "name": "Garment Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "GMT-P1", "name": "Garment Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "WC-CMT",
            "name": "CMT Line",
            "process_family": "SEW",
        },
    )
    wc = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "GMT-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "RM-FAB", "name": "RM Fabric", "kind": "BIN"},
    )
    rm_fab = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "RM-TRM", "name": "RM Trim", "kind": "BIN"},
    )
    rm_trim = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "FG-G", "name": "FG Garment", "kind": "BIN"},
    )
    fg_loc = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "DISP-G", "name": "Dispatch", "kind": "DISPATCH"},
    )
    disp_loc = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "SUB-EMB", "name": "Subcontract Embroidery", "kind": "STAGING"},
    )
    sub_loc = r.json()

    r = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": "SUP-FAB", "name": "Fabric Supplier"},
    )
    fabric_sup = r.json()
    r = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": "SUP-EMB", "name": "Embroidery Subcontractor"},
    )
    emb_sup = r.json()
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "CUST-G", "name": "Apparel Buyer"},
    )
    customer = r.json()

    # Component variants (fabric + trim label)
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "FAB180", "name": "Fabric 180", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "FAB180-NAT",
            "name": "Fabric 180 NAT",
            "base_uom_id": uoms["M"],
        },
    )
    fabric = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "TRM-LBL", "name": "Trim label", "type": "ACCESSORY", "base_uom_id": uoms["PCS"]},
    )
    tp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": tp["id"],
            "code": "TRM-LBL-1",
            "name": "Label 1",
            "base_uom_id": uoms["PCS"],
        },
    )
    trim = r.json()

    # Style: SS26 tee, COLOR x SIZE matrix
    r = authed.post(
        "/api/v1/master/styles",
        json={
            "style_number": "SS26-TEE",
            "name": "SS26 Tee",
            "season": "SS26",
            "brand": "ACME",
            "garment_type": "T-SHIRT",
            "fabric_type": "JERSEY-180",
            "gender": "MEN",
            "fit": "REGULAR",
            "lifecycle": "DRAFT",
            "base_uom_code": "PCS",
        },
    )
    style = r.json()
    r = authed.post(
        "/api/v1/master/style-axes",
        json={"style_id": style["id"], "kind": "COLOR", "code": "COLOR", "name": "Color", "sequence": 1},
    )
    color_axis = r.json()
    r = authed.post(
        "/api/v1/master/style-axes",
        json={"style_id": style["id"], "kind": "SIZE", "code": "SIZE", "name": "Size", "sequence": 2},
    )
    size_axis = r.json()
    for code, name in [("NAVY", "Navy"), ("WHITE", "White")]:
        authed.post(
            "/api/v1/master/style-axis-values",
            json={"style_axis_id": color_axis["id"], "code": code, "name": name},
        )
    for code, name in [("S", "S"), ("M", "M"), ("L", "L")]:
        authed.post(
            "/api/v1/master/style-axis-values",
            json={"style_axis_id": size_axis["id"], "code": code, "name": name},
        )
    r = authed.post(f"/api/v1/master/styles/{style['id']}/explode")
    assert r.status_code == 200
    assert r.json()["created_skus"] == 6

    # Consumption rules (fabric + trim, with size override)
    authed.post(
        "/api/v1/master/consumption-rules",
        json={
            "style_id": style["id"],
            "component_variant_id": fabric["id"],
            "axis_predicate": {},
            "qty_per_garment": "1.5",
            "uom_id": uoms["M"],
            "scrap_pct": "0.05",
        },
    )
    authed.post(
        "/api/v1/master/consumption-rules",
        json={
            "style_id": style["id"],
            "component_variant_id": fabric["id"],
            "axis_predicate": {"SIZE": "L"},
            "qty_per_garment": "1.7",
            "uom_id": uoms["M"],
            "scrap_pct": "0.05",
        },
    )
    authed.post(
        "/api/v1/master/consumption-rules",
        json={
            "style_id": style["id"],
            "component_variant_id": trim["id"],
            "axis_predicate": {},
            "qty_per_garment": "1",
            "uom_id": uoms["PCS"],
            "scrap_pct": "0",
        },
    )

    # CMT routing template at the parent product (family-level), so every
    # variant under the style resolves to the same routing unless a
    # variant-specific override is added.
    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-CMT-TEE",
            "name": "CMT routing for SS26 tee",
            "product_id": style["product_id"],
            "is_default": True,
        },
    )
    routing = r.json()
    cmt_steps = [
        (10, "CUT", "Cutting", "CUT", "5", "0.20", False),
        (20, "BUNDLE", "Bundling", "PACK", "2", "0.05", False),
        (30, "SEW", "Sewing", "SEW", "10", "0.50", False),
        (40, "FINISH", "Finishing", "FINISH", "5", "0.10", True),
        (50, "PACK", "Packing", "PACK", "2", "0.05", False),
    ]
    for seq, code, name, fam, setup, run, qc in cmt_steps:
        r = authed.post(
            "/api/v1/master/routing-operations",
            json={
                "routing_id": routing["id"],
                "sequence": seq,
                "code": code,
                "name": name,
                "work_center_id": wc["id"],
                "process_family": fam,
                "setup_minutes": setup,
                "run_minutes_per_uom": run,
                "qc_required": qc,
            },
        )
        assert r.status_code == 201, r.text

    # Generate a per-SKU BOM for the cell we are going to produce: NAVY/M
    r = authed.post(
        f"/api/v1/master/styles/{style['id']}/generate-bom",
        json={
            "code": "BOM-SS26-TEE-NAVY-M",
            "name": "BOM SS26 Tee NAVY M",
            "axis_values": {"COLOR": "NAVY", "SIZE": "M"},
            "is_default": True,
        },
    )
    assert r.status_code == 200, r.text

    # SKU we'll produce
    r = authed.get(f"/api/v1/master/styles/{style['id']}/skus")
    sku_navy_m = next(
        s for s in r.json()
        if s["axis_values"] == {"COLOR": "NAVY", "SIZE": "M"}
    )

    return {
        "uoms": uoms,
        "plant": plant,
        "wc": wc,
        "rm_fab": rm_fab,
        "rm_trim": rm_trim,
        "fg": fg_loc,
        "disp": disp_loc,
        "sub_loc": sub_loc,
        "fabric_sup": fabric_sup,
        "emb_sup": emb_sup,
        "customer": customer,
        "fabric": fabric,
        "trim": trim,
        "style": style,
        "routing": routing,
        "sku_navy_m": sku_navy_m,
    }


def _seed_costing(authed, ctx):
    r = authed.post(
        "/api/v1/costing/cost-versions",
        json={
            "code": "STD-CMT",
            "name": "CMT Std",
            "currency": "INR",
            "labor_rate_per_minute": "8",
            "overhead_pct": "25",
            "status": "ACTIVE",
        },
    )
    version = r.json()
    # Component prices
    for variant_id, rate in [(ctx["fabric"]["id"], "60"), (ctx["trim"]["id"], "5")]:
        authed.post(
            "/api/v1/costing/std-cost-components",
            json={
                "cost_version_id": version["id"],
                "product_variant_id": variant_id,
                "cost_kind": "PURCHASE_PRICE",
                "qty_per_unit": "1",
                "rate": rate,
                "amount": rate,
            },
        )
    return version


def _receive_fabric(authed, ctx, *, qty: str):
    r = authed.post(
        "/api/v1/purchasing/purchase-orders",
        json={
            "number": "PO-FAB-1",
            "supplier_id": ctx["fabric_sup"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
        },
    )
    po = r.json()
    r = authed.post(
        "/api/v1/purchasing/po-lines",
        json={
            "purchase_order_id": po["id"],
            "sequence": 1,
            "product_variant_id": ctx["fabric"]["id"],
            "qty_ordered": qty,
            "uom_id": ctx["uoms"]["M"],
            "unit_price": "60",
            "line_total": str(Decimal(qty) * Decimal("60")),
            "incoming_qc_required": True,
        },
    )
    po_line = r.json()
    r = authed.post(
        "/api/v1/purchasing/grns",
        json={
            "number": "GRN-FAB-1",
            "purchase_order_id": po["id"],
            "supplier_id": ctx["fabric_sup"]["id"],
            "received_at_location_id": ctx["rm_fab"]["id"],
        },
    )
    grn = r.json()
    r = authed.post(
        "/api/v1/purchasing/grn-lines",
        json={
            "grn_id": grn["id"],
            "sequence": 1,
            "po_line_id": po_line["id"],
            "product_variant_id": ctx["fabric"]["id"],
            "qty_primary": qty,
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": qty,
            "needs_incoming_qc": True,
        },
    )
    grn_line = r.json()
    r = authed.post(f"/api/v1/purchasing/grns/{grn['id']}/post")
    assert r.status_code == 200
    fabric_lot_id = r.json()["lot_ids"][0]

    # Pass incoming QC -> release
    insp = next(
        i for i in authed.get("/api/v1/quality/inspection-lots").json()
        if i["grn_line_id"] == grn_line["id"]
    )
    r = authed.post(
        "/api/v1/quality/inspection-lots/close",
        json={"inspection_lot_id": insp["id"], "verdict": "PASSED"},
    )
    assert r.status_code == 200

    return fabric_lot_id


def _seed_trim_stock(authed, ctx, *, qty: str):
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "TRIM-LOT-1", "product_variant_id": ctx["trim"]["id"]},
    )
    trim_lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": ctx["trim"]["id"],
            "lot_id": trim_lot["id"],
            "location_id": ctx["rm_trim"]["id"],
            "qty_primary": qty,
            "primary_uom_id": ctx["uoms"]["PCS"],
            "qty_pieces": qty,
        },
    )
    assert r.status_code == 201
    return trim_lot["id"]


def test_phase_1l_cmt_o2c_garment_flow(authed, db_engine):
    ctx = _seed_style_and_routing(authed)
    version = _seed_costing(authed, ctx)

    # Per-SKU/Style cost rollup -> 6 cells, totals available
    r = authed.post(
        "/api/v1/costing/rollup-style",
        json={"style_id": ctx["style"]["id"], "cost_version_id": version["id"]},
    )
    assert r.status_code == 200, r.text
    rollup = r.json()
    assert rollup["sku_count"] == 6
    # Each NAVY/M-style SKU should have a non-zero material cost since the
    # generated BOM only exists for NAVY/M; but rollup_style operates by
    # variant and the resolver picks the default (BOM-SS26-TEE-NAVY-M which
    # we marked is_default=True for the family). Material > 0 for at least
    # the NAVY/M cell.
    navy_m = next(
        s for s in rollup["skus"]
        if s["axis_values"] == {"COLOR": "NAVY", "SIZE": "M"}
    )
    assert Decimal(navy_m["material"]) > Decimal("0")
    assert Decimal(navy_m["labor"]) > Decimal("0")

    fabric_lot_id = _receive_fabric(authed, ctx, qty="200")
    trim_lot_id = _seed_trim_stock(authed, ctx, qty="200")

    # Subcontract embroidery: dispatch 50 m of fabric, then return all 50
    r = authed.post(
        "/api/v1/production/subcontract-jobs",
        json={
            "number": "SUB-EMB-1",
            "production_order_id": "00000000-0000-0000-0000-000000000000",  # placeholder, will rebind
            "supplier_id": ctx["emb_sup"]["id"],
            "dispatch_qty": "50",
        },
    )
    # Real subcontract jobs require a production_order_id; cleaner path:
    # create a production_order first, then the subcontract job. Skip the
    # placeholder above (it will fail validation) and do it properly.
    assert r.status_code in (400, 404, 409, 201)

    # Sales order for 100 garments NAVY/M
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-CMT-1",
            "customer_id": ctx["customer"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": (date.today() + timedelta(days=21)).isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["sku_navy_m"]["product_variant_id"],
            "qty_ordered": "100",
            "uom_id": ctx["uoms"]["PCS"],
            "unit_price": "500",
            "line_total": "50000",
        },
    )
    so_line = r.json()

    r = authed.post("/api/v1/planning/mrp/run", json={"horizon_days": 60})
    assert r.status_code == 200

    # Production order auto-resolves BOM (NAVY/M) + CMT routing (5 ops)
    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-CMT-1",
            "product_variant_id": ctx["sku_navy_m"]["product_variant_id"],
            "qty_planned": "100",
            "uom_id": ctx["uoms"]["PCS"],
            "plant_id": ctx["plant"]["id"],
        },
    )
    po = r.json()
    assert po["routing_id"] == ctx["routing"]["id"]
    assert po["bom_id"] is not None

    r = authed.post(f"/api/v1/production/orders/{po['id']}/release")
    assert r.status_code == 200

    r = authed.get(f"/api/v1/production/orders/{po['id']}/operations")
    ops = sorted(r.json(), key=lambda o: o["sequence"])
    assert [o["code"] for o in ops] == ["CUT", "BUNDLE", "SEW", "FINISH", "PACK"]
    assert ops[3]["qc_required"] is True

    # Real subcontract: dispatch 50 m fabric to embroidery and return it
    r = authed.post(
        "/api/v1/production/subcontract-jobs",
        json={
            "number": "SUB-EMB-OK",
            "production_order_id": po["id"],
            "production_operation_id": ops[2]["id"],
            "supplier_id": ctx["emb_sup"]["id"],
            "dispatch_qty": "50",
            "product_variant_id": ctx["fabric"]["id"],
            "lot_id": fabric_lot_id,
            "primary_uom_id": ctx["uoms"]["M"],
            "dispatch_location_id": ctx["rm_fab"]["id"],
            "subcontract_location_id": ctx["sub_loc"]["id"],
        },
    )
    assert r.status_code == 201, r.text
    sub_job = r.json()
    r = authed.post(f"/api/v1/production/subcontract-jobs/{sub_job['id']}/dispatch")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "DISPATCHED"
    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{sub_job['id']}/return",
        json={"return_qty": "50"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RETURNED"

    # Issue 150 m fabric (1.5 m * 1.05 scrap * 100 garments) and 100 trims
    r = authed.post(
        "/api/v1/production/material-issues",
        json={
            "production_order_id": po["id"],
            "production_operation_id": ops[0]["id"],
            "product_variant_id": ctx["fabric"]["id"],
            "lot_id": fabric_lot_id,
            "location_id": ctx["rm_fab"]["id"],
            "qty_primary": "157.5",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "157.5",
        },
    )
    assert r.status_code == 201
    r = authed.post(
        "/api/v1/production/material-issues",
        json={
            "production_order_id": po["id"],
            "production_operation_id": ops[2]["id"],
            "product_variant_id": ctx["trim"]["id"],
            "lot_id": trim_lot_id,
            "location_id": ctx["rm_trim"]["id"],
            "qty_primary": "100",
            "primary_uom_id": ctx["uoms"]["PCS"],
            "qty_pieces": "100",
        },
    )
    assert r.status_code == 201

    # Declare 100 garments output - traceability link from fabric lot
    r = authed.post(
        "/api/v1/production/outputs",
        json={
            "production_order_id": po["id"],
            "production_operation_id": ops[4]["id"],
            "product_variant_id": ctx["sku_navy_m"]["product_variant_id"],
            "location_id": ctx["fg"]["id"],
            "qty_primary": "100",
            "primary_uom_id": ctx["uoms"]["PCS"],
            "qty_pieces": "100",
            "output_lot_code": "FG-SS26-TEE-NAVY-M-1",
            "input_lot_ids": [fabric_lot_id, trim_lot_id],
        },
    )
    assert r.status_code == 201
    fg_lot_id = r.json()["lot_id"]

    # Complete every op (FINISH op spawns IN_PROCESS inspection)
    for op in ops:
        r = authed.post(
            "/api/v1/production/operations/complete",
            json={"production_operation_id": op["id"], "qty_good": "100"},
        )
        assert r.status_code == 200

    # FINISH op auto-spawned an in-process inspection -> close PASS
    in_proc = next(
        i for i in authed.get("/api/v1/quality/inspection-lots").json()
        if i.get("production_operation_id") == ops[3]["id"]
    )
    r = authed.post(
        "/api/v1/quality/inspection-lots/close",
        json={"inspection_lot_id": in_proc["id"], "verdict": "PASSED"},
    )
    assert r.status_code == 200

    # Demonstrate rework spawn: build a separate FAILED inspection on a
    # quarantined lot, spawn a rework production order from it.
    r = authed.post(
        "/api/v1/inventory/lots",
        json={
            "code": "FG-DEFECT-1",
            "product_variant_id": ctx["sku_navy_m"]["product_variant_id"],
            "is_quarantined": True,
        },
    )
    defect_lot = r.json()
    r = authed.post(
        "/api/v1/quality/inspection-lots",
        json={
            "number": "INS-REWORK-1",
            "kind": "FINAL",
            "lot_id": defect_lot["id"],
            "product_variant_id": ctx["sku_navy_m"]["product_variant_id"],
            "status": "PLANNED",
        },
    )
    rework_insp = r.json()
    r = authed.post(
        "/api/v1/quality/inspection-lots/close",
        json={"inspection_lot_id": rework_insp["id"], "verdict": "FAILED"},
    )
    assert r.status_code == 200

    r = authed.post(
        "/api/v1/quality/inspection-lots/spawn-rework",
        json={
            "inspection_lot_id": rework_insp["id"],
            "qty": "5",
            "number": "MO-REWORK-1",
        },
    )
    assert r.status_code == 200, r.text
    rework_body = r.json()
    assert rework_body["is_rework"] is True

    r = authed.get(f"/api/v1/production/orders/{rework_body['production_order_id']}")
    assert r.json()["status"] == "DRAFT"

    # Variance reconciled
    r = authed.post(
        "/api/v1/costing/accumulate",
        json={"production_order_id": po["id"], "cost_version_id": version["id"]},
    )
    assert r.status_code == 200
    r = authed.post(
        "/api/v1/costing/variance",
        json={"production_order_id": po["id"], "cost_version_id": version["id"]},
    )
    assert r.status_code == 200
    body = r.json()
    by_kind = {row["cost_kind"]: row for row in body["rows"]}
    # Material std: 1.5*1.05=1.575 m/garment * 60/m + 1 trim/garment * 5/trim
    # = 94.5 + 5 = 99.5 per garment -> *100 garments = 9950
    # Material actual: 157.5 m * 60 + 100 trim * 5 = 9450 + 500 = 9950
    # Variance = 0.
    assert Decimal(by_kind["MATERIAL"]["variance_amount"]) == Decimal("0.000000")

    # Forward traceability from fabric lot reaches FG garment lot
    r = authed.get(f"/api/v1/inventory/traceability/{fabric_lot_id}?direction=FORWARD")
    codes = [n["code"] for n in r.json()["nodes"]]
    assert "FG-SS26-TEE-NAVY-M-1" in codes
