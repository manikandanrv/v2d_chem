"""Phase 1h integration tests: Quality.

Covers:
- Posting a GRN with needs_incoming_qc=True auto-spawns an INCOMING
  inspection_lot tied back to the lot the GRN line just created.
- Closing the inspection PASSED un-quarantines the source lot.
- Production op completion with qc_required=True spawns an IN_PROCESS
  inspection lot.
- Failed inspection -> NC + CAPA flow records linkage.
- Certificate issued for a passed lot.
"""

from __future__ import annotations


def _bootstrap(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "QC-CO", "name": "QC Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "QC-P1", "name": "QC Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "WC-QC",
            "name": "WC QC",
            "process_family": "QC",
        },
    )
    wc = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "QC-WH", "name": "QC Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "RM-IN", "name": "RM In", "kind": "BIN"},
    )
    rm_loc = r.json()
    r = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": "QC-SUP", "name": "QC Supplier"},
    )
    supplier = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y", "name": "Yarn", "type": "YARN", "base_uom_id": uoms["KG"]},
    )
    yarn_p = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": yarn_p["id"],
            "code": "Y-NAT",
            "name": "Yarn natural",
            "base_uom_id": uoms["KG"],
        },
    )
    yarn = r.json()
    return {
        "uoms": uoms,
        "plant": plant,
        "wc": wc,
        "rm_loc": rm_loc,
        "supplier": supplier,
        "yarn": yarn,
    }


def _post_grn_with_qc(authed, ctx, *, qty: str = "100", qc_required: bool = True):
    r = authed.post(
        "/api/v1/purchasing/purchase-orders",
        json={
            "number": f"PO-QC-{qty}",
            "supplier_id": ctx["supplier"]["id"],
            "status": "CONFIRMED",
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
            "incoming_qc_required": qc_required,
        },
    )
    po_line = r.json()
    r = authed.post(
        "/api/v1/purchasing/grns",
        json={
            "number": f"GRN-QC-{qty}",
            "purchase_order_id": po["id"],
            "supplier_id": ctx["supplier"]["id"],
            "received_at_location_id": ctx["rm_loc"]["id"],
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
            "needs_incoming_qc": qc_required,
        },
    )
    grn_line = r.json()
    r = authed.post(f"/api/v1/purchasing/grns/{grn['id']}/post")
    assert r.status_code == 200, r.text
    return grn, grn_line, r.json()["lot_ids"][0]


def test_grn_post_spawns_incoming_inspection_and_close_releases_lot(authed):
    ctx = _bootstrap(authed)
    grn, grn_line, lot_id = _post_grn_with_qc(authed, ctx, qty="100", qc_required=True)

    # Lot is quarantined post-GRN
    r = authed.get(f"/api/v1/inventory/lots/{lot_id}")
    assert r.json()["is_quarantined"] is True

    # Inspection lot was auto-spawned
    r = authed.get("/api/v1/quality/inspection-lots")
    insp_lots = [i for i in r.json() if i["grn_line_id"] == grn_line["id"]]
    assert len(insp_lots) == 1
    insp = insp_lots[0]
    assert insp["kind"] == "INCOMING"
    assert insp["status"] == "PLANNED"
    assert insp["lot_id"] == lot_id

    # Close PASSED -> lot should be released
    r = authed.post(
        "/api/v1/quality/inspection-lots/close",
        json={"inspection_lot_id": insp["id"], "verdict": "PASSED"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "PASSED"
    assert body["lot_released"] is True

    r = authed.get(f"/api/v1/inventory/lots/{lot_id}")
    assert r.json()["is_quarantined"] is False

    # Re-closing -> 409
    r = authed.post(
        "/api/v1/quality/inspection-lots/close",
        json={"inspection_lot_id": insp["id"], "verdict": "PASSED"},
    )
    assert r.status_code == 409

    # Issue a certificate for the passed lot
    r = authed.post(
        "/api/v1/quality/certificates",
        json={
            "number": "CERT-1",
            "lot_id": lot_id,
            "inspection_lot_id": insp["id"],
            "issued_to": "Customer ACME",
            "status": "ISSUED",
        },
    )
    assert r.status_code == 201
    cert = r.json()
    assert cert["lot_id"] == lot_id


def test_failed_inspection_keeps_quarantine_and_supports_nc_capa(authed):
    ctx = _bootstrap(authed)
    _, grn_line, lot_id = _post_grn_with_qc(authed, ctx, qty="50", qc_required=True)
    r = authed.get("/api/v1/quality/inspection-lots")
    insp = [i for i in r.json() if i["grn_line_id"] == grn_line["id"]][0]

    r = authed.post(
        "/api/v1/quality/inspection-lots/close",
        json={"inspection_lot_id": insp["id"], "verdict": "FAILED"},
    )
    assert r.status_code == 200
    assert r.json()["lot_released"] is False

    # Lot stays quarantined
    r = authed.get(f"/api/v1/inventory/lots/{lot_id}")
    assert r.json()["is_quarantined"] is True

    r = authed.post(
        "/api/v1/quality/non-conformances",
        json={
            "number": "NC-1",
            "inspection_lot_id": insp["id"],
            "lot_id": lot_id,
            "severity": "MAJOR",
            "description": "tensile below spec",
            "status": "OPEN",
        },
    )
    assert r.status_code == 201
    nc = r.json()
    r = authed.post(
        "/api/v1/quality/capas",
        json={
            "number": "CAPA-1",
            "non_conformance_id": nc["id"],
            "description": "audit supplier process",
            "status": "OPEN",
        },
    )
    assert r.status_code == 201
    capa = r.json()
    assert capa["non_conformance_id"] == nc["id"]


def test_op_complete_with_qc_required_spawns_in_process_inspection(authed):
    ctx = _bootstrap(authed)

    # Make a fabric variant with a routing op that has qc_required=True so we
    # can complete it and observe the spawn.
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "F", "name": "Fabric", "type": "FABRIC", "base_uom_id": ctx["uoms"]["M"]},
    )
    fabric_p = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fabric_p["id"],
            "code": "F-NAT",
            "name": "Fabric natural",
            "base_uom_id": ctx["uoms"]["M"],
            "weight_uom_id": ctx["uoms"]["KG"],
        },
    )
    fabric = r.json()
    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-F",
            "name": "Routing F",
            "product_id": fabric_p["id"],
            "product_variant_id": fabric["id"],
            "is_default": True,
        },
    )
    rt = r.json()
    r = authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": rt["id"],
            "sequence": 10,
            "code": "INSP",
            "name": "Inspection",
            "work_center_id": ctx["wc"]["id"],
            "process_family": "QC",
            "qc_required": True,
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-QC-1",
            "product_variant_id": fabric["id"],
            "qty_planned": "100",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    po = r.json()
    r = authed.post(f"/api/v1/production/orders/{po['id']}/release")
    assert r.status_code == 200

    r = authed.get(f"/api/v1/production/orders/{po['id']}/operations")
    op = r.json()[0]
    assert op["qc_required"] is True

    r = authed.post(
        "/api/v1/production/operations/complete",
        json={"production_operation_id": op["id"], "qty_good": "100"},
    )
    assert r.status_code == 200

    r = authed.get("/api/v1/quality/inspection-lots")
    in_proc = [i for i in r.json() if i["production_operation_id"] == op["id"]]
    assert len(in_proc) == 1
    assert in_proc[0]["kind"] == "IN_PROCESS"
