"""Phase 1f integration tests: Production MES.

Covers:
- Production order auto-resolves BOM/routing from master and explodes
  routing operations into ProductionOperation rows.
- Outbox event ``production.order.created`` is written.
- Material issue posts a CONSUME inventory movement.
- Declare output creates a new lot, posts a PRODUCE movement, and writes
  DERIVED_FROM traceability_link rows.
- Operation completion writes a ProdOpLog entry, emits
  ``production.operation.completed``, and flips the parent PO to COMPLETED
  when no operations remain.
"""

from __future__ import annotations

from sqlalchemy import select, text


def _bootstrap_master(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "PRD-CO", "name": "Prod Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "PRD-P1", "name": "Prod Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "WC-KNIT",
            "name": "Knit",
            "process_family": "KNIT",
        },
    )
    assert r.status_code == 201, r.text
    wc = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "PRD-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "RM-01", "name": "RM 01", "kind": "BIN"},
    )
    rm_loc = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "FG-01", "name": "FG 01", "kind": "BIN"},
    )
    fg_loc = r.json()

    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y30", "name": "Yarn 30s", "type": "YARN", "base_uom_id": uoms["KG"]},
    )
    yarn_product = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": yarn_product["id"],
            "code": "Y30-NAT",
            "name": "Yarn 30s natural",
            "base_uom_id": uoms["KG"],
            "weight_uom_id": uoms["KG"],
        },
    )
    yarn_variant = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "FB-180", "name": "Fabric 180gsm", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    fabric_product = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fabric_product["id"],
            "code": "FB-180-NAT",
            "name": "Fabric 180gsm natural",
            "base_uom_id": uoms["M"],
            "weight_uom_id": uoms["KG"],
            "length_uom_id": uoms["M"],
            "gsm": "180",
            "width_cm": "152",
        },
    )
    fabric_variant = r.json()

    # BOM: 1 m fabric needs 0.18 kg yarn (gsm * width_cm/100 / 1000 ~ 0.275 kg
    # for 152cm; we use 0.18 here for arithmetic clarity).
    r = authed.post(
        "/api/v1/master/boms",
        json={
            "code": "BOM-FB-180-NAT",
            "name": "BOM Fabric 180 NAT",
            "product_id": fabric_product["id"],
            "product_variant_id": fabric_variant["id"],
            "is_default": True,
        },
    )
    assert r.status_code == 201, r.text
    bom = r.json()
    r = authed.post(
        "/api/v1/master/bom-lines",
        json={
            "bom_id": bom["id"],
            "sequence": 1,
            "component_variant_id": yarn_variant["id"],
            "qty": "0.18",
            "uom_id": uoms["KG"],
        },
    )
    assert r.status_code == 201, r.text

    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-FB-180-NAT",
            "name": "Routing Fabric 180 NAT",
            "product_id": fabric_product["id"],
            "product_variant_id": fabric_variant["id"],
            "is_default": True,
        },
    )
    assert r.status_code == 201, r.text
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
            "qc_required": False,
        },
    )
    assert r.status_code == 201, r.text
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
        "rm_loc": rm_loc,
        "fg_loc": fg_loc,
        "yarn_variant": yarn_variant,
        "fabric_variant": fabric_variant,
        "bom": bom,
        "routing": routing,
    }


def _seed_yarn_lot(authed, ctx, qty: str = "200"):
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "YARN-LOT-1", "product_variant_id": ctx["yarn_variant"]["id"]},
    )
    yarn_lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": ctx["yarn_variant"]["id"],
            "lot_id": yarn_lot["id"],
            "location_id": ctx["rm_loc"]["id"],
            "qty_primary": qty,
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": qty,
        },
    )
    assert r.status_code == 201, r.text
    return yarn_lot


def test_production_order_resolves_bom_routing_and_full_lifecycle(authed, db_engine):
    ctx = _bootstrap_master(authed)
    yarn_lot = _seed_yarn_lot(authed, ctx, qty="200")

    # Demand
    r = authed.post(
        "/api/v1/production/demands",
        json={
            "source": "MANUAL",
            "product_variant_id": ctx["fabric_variant"]["id"],
            "qty": "1000",
            "uom_id": ctx["uoms"]["M"],
            "plant_id": ctx["plant"]["id"],
            "status": "NEW",
        },
    )
    demand = r.json()

    # Order: bom_id and routing_id omitted -> resolver picks defaults
    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-1",
            "demand_id": demand["id"],
            "product_variant_id": ctx["fabric_variant"]["id"],
            "qty_planned": "1000",
            "uom_id": ctx["uoms"]["M"],
            "plant_id": ctx["plant"]["id"],
        },
    )
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["bom_id"] == ctx["bom"]["id"]
    assert po["routing_id"] == ctx["routing"]["id"]
    assert po["status"] == "DRAFT"

    # Demand should now be FIRMED
    r = authed.get(f"/api/v1/production/demands/{demand['id']}")
    assert r.json()["status"] == "FIRMED"

    # Operations exploded from routing (2 ops: KNIT, INSP)
    r = authed.get(f"/api/v1/production/orders/{po['id']}/operations")
    ops = sorted(r.json(), key=lambda o: o["sequence"])
    assert len(ops) == 2
    assert ops[0]["code"] == "KNIT"
    assert ops[1]["code"] == "INSP"
    assert ops[1]["qc_required"] is True

    # Outbox event for order.created
    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": authed.tenant_id})
        rows = conn.execute(
            text(
                "SELECT event_type, aggregate_id FROM integration.outbox_event "
                "WHERE event_type='production.order.created' AND aggregate_id=:aid"
            ),
            {"aid": po["id"]},
        ).fetchall()
        assert len(rows) == 1

    # Release
    r = authed.post(f"/api/v1/production/orders/{po['id']}/release")
    assert r.status_code == 200
    assert r.json()["status"] == "RELEASED"

    # Issue 180 kg of yarn for the run (1000 m * 0.18 kg/m)
    r = authed.post(
        "/api/v1/production/material-issues",
        json={
            "production_order_id": po["id"],
            "production_operation_id": ops[0]["id"],
            "product_variant_id": ctx["yarn_variant"]["id"],
            "lot_id": yarn_lot["id"],
            "location_id": ctx["rm_loc"]["id"],
            "qty_primary": "180",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "180",
        },
    )
    assert r.status_code == 201, r.text

    # PO should have flipped to IN_PROGRESS after first issue
    r = authed.get(f"/api/v1/production/orders/{po['id']}")
    assert r.json()["status"] == "IN_PROGRESS"

    # Yarn balance at RM: 200 - 180 = 20 kg
    r = authed.get("/api/v1/inventory/balances")
    yarn_bals = [b for b in r.json() if b["lot_id"] == yarn_lot["id"]]
    assert yarn_bals[0]["qty_primary"] in ("20", "20.000000")

    # Declare 1000 m output -> creates FG lot, traceability_link from yarn lot
    r = authed.post(
        "/api/v1/production/outputs",
        json={
            "production_order_id": po["id"],
            "production_operation_id": ops[0]["id"],
            "product_variant_id": ctx["fabric_variant"]["id"],
            "location_id": ctx["fg_loc"]["id"],
            "qty_primary": "1000",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "1000",
            "qty_weight_kg": "180",
            "output_lot_code": "FG-LOT-MO-1",
            "input_lot_ids": [yarn_lot["id"]],
        },
    )
    assert r.status_code == 201, r.text
    out = r.json()
    fg_lot_id = out["lot_id"]

    # Forward traceability from the yarn lot reaches the FG lot
    r = authed.get(f"/api/v1/inventory/traceability/{yarn_lot['id']}?direction=FORWARD")
    codes = [n["code"] for n in r.json()["nodes"]]
    assert "FG-LOT-MO-1" in codes
    assert "YARN-LOT-1" in codes

    # FG balance at FG-01: 1000 m
    r = authed.get("/api/v1/inventory/balances")
    fg_bals = [b for b in r.json() if b["lot_id"] == fg_lot_id]
    assert fg_bals[0]["qty_primary"] in ("1000", "1000.000000")
    assert fg_bals[0]["qty_length_m"] in ("1000", "1000.000000")

    # Complete operation 1 (KNIT)
    r = authed.post(
        "/api/v1/production/operations/complete",
        json={
            "production_operation_id": ops[0]["id"],
            "qty_good": "1000",
            "qty_scrap": "0",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "COMPLETED"

    # PO not yet COMPLETED (one op still pending)
    r = authed.get(f"/api/v1/production/orders/{po['id']}")
    assert r.json()["status"] == "IN_PROGRESS"

    # Complete operation 2 (INSP)
    r = authed.post(
        "/api/v1/production/operations/complete",
        json={
            "production_operation_id": ops[1]["id"],
            "qty_good": "1000",
        },
    )
    assert r.status_code == 200

    # PO flips to COMPLETED
    r = authed.get(f"/api/v1/production/orders/{po['id']}")
    assert r.json()["status"] == "COMPLETED"

    # Both operation.completed events landed in outbox
    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": authed.tenant_id})
        cnt = conn.execute(
            text(
                "SELECT COUNT(*) FROM integration.outbox_event "
                "WHERE event_type='production.operation.completed'"
            )
        ).scalar()
        assert cnt == 2

    # Re-completing fails 409
    r = authed.post(
        "/api/v1/production/operations/complete",
        json={"production_operation_id": ops[0]["id"], "qty_good": "1"},
    )
    assert r.status_code == 409


def test_issue_against_draft_order_rejected(authed):
    ctx = _bootstrap_master(authed)
    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-DRAFT",
            "product_variant_id": ctx["fabric_variant"]["id"],
            "qty_planned": "10",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    po = r.json()
    r = authed.post(
        "/api/v1/production/material-issues",
        json={
            "production_order_id": po["id"],
            "product_variant_id": ctx["yarn_variant"]["id"],
            "location_id": ctx["rm_loc"]["id"],
            "qty_primary": "1",
            "primary_uom_id": ctx["uoms"]["KG"],
        },
    )
    assert r.status_code == 409
    assert "PO status DRAFT" in r.json()["detail"]
