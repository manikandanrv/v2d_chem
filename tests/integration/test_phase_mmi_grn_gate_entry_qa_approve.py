"""Phase MMI-GRN — Gate-entry workflow + per-line GRN QA approve.

Walks the receiving flow end-to-end:

  1. Gate entry created (NEW) → acknowledged (ACKNOWLEDGED).
  2. Direct GRN (no PO) or PO-bound GRN POSTed against the gate
     advances the gate to GRN_CREATED.
  3. Each GRN line is QA-approved individually — operator picks
     a destination ``store_location_id``, opens / reuses a Lot,
     books one ``HandlingUnit`` per package (CONE / ROLL / BAG /
     …), optional QR codes register in MMI-H's qr_label table.
  4. ``inv_service.post_movement`` writes the RECEIPT txn + opens
     the FIFO valuation layer at the supplied unit_cost.
  5. When every line is terminal (ACCEPTED or REJECTED) the GRN
     flips to POSTED, the PO (if linked) advances to RECEIVING,
     and the gate entry closes.

The full receiving spec lives in
``docs/mmi/grn/01.gate_entry_goods_receipt_api_docs.md``.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal


# ---------------------------------------------------------------------------
# Seeding helpers
# ---------------------------------------------------------------------------


def _seed(authed) -> dict:
    """Tenant + plant + warehouse + receiving store + supplier + a
    yarn raw variant + the CONE / ROLL handling-unit types."""
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"GR-{uuid.uuid4().hex[:5]}", "name": "GR Co", "kind": "COMPANY",
    }).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"GR-P-{uuid.uuid4().hex[:5]}", "name": "GR plant", "org_unit_id": org["id"],
    }).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"GR-W-{uuid.uuid4().hex[:5]}", "name": "GW",
    }).json()
    store = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": f"GR-S-{uuid.uuid4().hex[:5]}",
        "name": "Receiving store", "kind": "BIN",
    }).json()
    yarn_p = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
    }).json()
    yarn_v = authed.post("/api/v1/master/product-variants", json={
        "product_id": yarn_p["id"], "code": yarn_p["code"] + "-V1",
        "name": "Yarn v1", "base_uom_id": uoms["KG"],
    }).json()
    supplier = authed.post("/api/v1/partners/suppliers", json={
        "code": f"SUP-{uuid.uuid4().hex[:5]}", "name": "Acme Yarns",
    }).json()
    cone = authed.post("/api/v1/inventory/hu-types", json={
        "code": "CONE", "name": "Cone",
    }).json()
    return {
        "uoms": uoms, "plant": plant, "store": store,
        "yarn_v": yarn_v, "supplier": supplier, "cone": cone,
        "kg": uoms["KG"],
    }


def _gate(authed, c, **overrides) -> dict:
    body = {
        "number": f"GE-{uuid.uuid4().hex[:6]}",
        "receipt_type": "GOODS",
        "plant_id": c["plant"]["id"],
        "supplier_id": c["supplier"]["id"],
        "bill_dc_da_no": "DC-001",
        "bill_date": str(date.today()),
        "vehicle_no": "TN-01-AB-1234",
        "no_of_items": 1,
    }
    body.update(overrides)
    r = authed.post("/api/v1/purchasing/gate-entries", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _grn(authed, c, *, gate_entry_id: str | None = None, po_id: str | None = None) -> dict:
    body = {
        "number": f"GRN-{uuid.uuid4().hex[:6]}",
        "supplier_id": c["supplier"]["id"],
        "received_at_location_id": c["store"]["id"],
        "purchase_order_id": po_id,
        "gate_entry_id": gate_entry_id,
        "dc_invoice_no": "DC-001",
        "invoice_date": str(date.today()),
    }
    r = authed.post("/api/v1/purchasing/grns", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _line(authed, c, grn, **overrides) -> dict:
    body = {
        "grn_id": grn["id"],
        "sequence": 1,
        "product_variant_id": c["yarn_v"]["id"],
        "qty_primary": "100",
        "primary_uom_id": c["kg"],
        "description": "Acme yarn 40s",
    }
    body.update(overrides)
    r = authed.post("/api/v1/purchasing/grn-lines", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Gate-entry transitions
# ---------------------------------------------------------------------------


def test_gate_entry_create_and_acknowledge(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    assert ge["status"] == "NEW"
    assert ge["acknowledged_at"] is None

    ack = authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/acknowledge").json()
    assert ack["status"] == "ACKNOWLEDGED"
    assert ack["acknowledged_at"] is not None
    assert ack["acknowledged_by_user_id"] is not None


def test_gate_cannot_be_acknowledged_twice(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/acknowledge")
    r = authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/acknowledge")
    assert r.status_code == 409, r.text


def test_gate_cancel_from_new(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    r = authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/cancel").json()
    assert r["status"] == "CANCELLED"
    assert r["closed_at"] is not None


def test_gate_cancel_blocked_after_grn(authed):
    """Once a GRN has been created against the gate, the gate is
    no longer cancellable — it can only be closed."""
    c = _seed(authed)
    ge = _gate(authed, c)
    authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/acknowledge")
    grn = _grn(authed, c, gate_entry_id=ge["id"])
    # POSTing the GRN advanced the gate to GRN_CREATED automatically.
    assert grn["gate_entry_id"] == ge["id"]
    ge_after = authed.get(f"/api/v1/purchasing/gate-entries/{ge['id']}").json()
    assert ge_after["status"] == "GRN_CREATED"
    r = authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/cancel")
    assert r.status_code == 409, r.text


def test_unknown_gate_404(authed):
    r = authed.post(f"/api/v1/purchasing/gate-entries/{uuid.uuid4()}/acknowledge")
    assert r.status_code == 404, r.text


# ---------------------------------------------------------------------------
# Per-line QA approve — happy path (direct GRN, no PO)
# ---------------------------------------------------------------------------


def test_qa_approve_line_materialises_inventory(authed):
    c = _seed(authed)
    ge = _gate(authed, c)
    authed.post(f"/api/v1/purchasing/gate-entries/{ge['id']}/acknowledge")
    grn = _grn(authed, c, gate_entry_id=ge["id"])
    line = _line(authed, c, grn, qty_primary="100")

    r = authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{line['id']}/qa-approve",
        json={
            "store_location_id": c["store"]["id"],
            "batch_code": "BATCH-A",
            "shade": "indigo",
            "unit_cost": "120",
            "currency_code": "INR",
            "units": [
                {
                    "package_type": "CONE",
                    "quantity": "60",
                    "uom_code": "KG",
                    "qr_code": "QR-CONE-001",
                },
                {
                    "package_type": "CONE",
                    "quantity": "40",
                    "uom_code": "KG",
                },
            ],
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["item_status"] == "ACCEPTED"
    assert out["lot_id"] is not None
    assert out["inventory_txn_id"] is not None
    assert len(out["handling_unit_ids"]) == 2
    assert out["qr_label_codes"] == ["QR-CONE-001"]

    # The GRN had only one line — when it flipped to ACCEPTED the
    # GRN flipped POSTED and the gate closed.
    assert out["grn_status_after"] == "POSTED"
    ge_after = authed.get(f"/api/v1/purchasing/gate-entries/{ge['id']}").json()
    assert ge_after["status"] == "CLOSED"

    # Inventory balance at the receiving store = 60 + 40 = 100 KG.
    bal = next(b for b in authed.get("/api/v1/inventory/balances").json()
               if b["location_id"] == c["store"]["id"]
               and b["product_variant_id"] == c["yarn_v"]["id"])
    assert Decimal(bal["qty_primary"]) == Decimal("100")

    # FIFO layer opened at the operator-supplied cost.
    layers = authed.get("/api/v1/inventory/valuation/layers").json()
    matching = [
        l for l in layers
        if l["product_variant_id"] == c["yarn_v"]["id"]
        and l["location_id"] == c["store"]["id"]
    ]
    assert matching, layers
    assert Decimal(matching[0]["unit_cost"]) == Decimal("120")


# ---------------------------------------------------------------------------
# Per-line approve — multi-line GRN flips POSTED only when last terminal
# ---------------------------------------------------------------------------


def test_multi_line_grn_finalises_only_after_all_terminal(authed):
    c = _seed(authed)
    grn = _grn(authed, c)
    line_a = _line(authed, c, grn, sequence=1, qty_primary="50")
    line_b = _line(authed, c, grn, sequence=2, qty_primary="30")

    # Approve line A first — GRN must stay DRAFT.
    r = authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{line_a['id']}/qa-approve",
        json={
            "store_location_id": c["store"]["id"],
            "batch_code": "BATCH-A",
            "units": [{"package_type": "CONE", "quantity": "50", "uom_code": "KG"}],
        },
    ).json()
    assert r["item_status"] == "ACCEPTED"
    assert r["grn_status_after"] == "DRAFT"

    # Reject line B → both lines terminal → GRN POSTED.
    r2 = authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{line_b['id']}/qa-approve",
        json={
            "store_location_id": c["store"]["id"],
            "reject_reason": "wrong shade",
        },
    ).json()
    assert r2["item_status"] == "REJECTED"
    assert r2["lot_id"] is None
    assert r2["inventory_txn_id"] is None
    assert r2["grn_status_after"] == "POSTED"


# ---------------------------------------------------------------------------
# PO-bound GRN — qty_received bumps + PO transitions to RECEIVING
# ---------------------------------------------------------------------------


def test_po_bound_grn_advances_po(authed):
    c = _seed(authed)
    po = authed.post("/api/v1/purchasing/purchase-orders", json={
        "number": f"PO-{uuid.uuid4().hex[:6]}",
        "supplier_id": c["supplier"]["id"],
        "plant_id": c["plant"]["id"],
        "status": "CONFIRMED",
    }).json()
    pol = authed.post("/api/v1/purchasing/po-lines", json={
        "purchase_order_id": po["id"],
        "sequence": 1,
        "product_variant_id": c["yarn_v"]["id"],
        "qty_ordered": "100",
        "uom_id": c["kg"],
        "unit_price": "120",
    }).json()
    grn = _grn(authed, c, po_id=po["id"])
    line = _line(authed, c, grn, qty_primary="100", po_line_id=pol["id"])

    out = authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{line['id']}/qa-approve",
        json={
            "store_location_id": c["store"]["id"],
            "batch_code": "B-PO-1",
            "units": [{"package_type": "CONE", "quantity": "100", "uom_code": "KG"}],
        },
    ).json()
    assert out["grn_status_after"] == "POSTED"

    po_after = authed.get(f"/api/v1/purchasing/purchase-orders/{po['id']}").json()
    assert po_after["status"] == "RECEIVING"

    pol_after = authed.get(f"/api/v1/purchasing/po-lines/{pol['id']}").json()
    assert Decimal(pol_after["qty_received"]) == Decimal("100")


# ---------------------------------------------------------------------------
# Validation / error paths
# ---------------------------------------------------------------------------


def test_qa_approve_requires_units_or_reject(authed):
    c = _seed(authed)
    grn = _grn(authed, c)
    line = _line(authed, c, grn)
    r = authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{line['id']}/qa-approve",
        json={
            "store_location_id": c["store"]["id"],
            "batch_code": "X",
            "units": [],  # empty + no reject_reason
        },
    )
    assert r.status_code == 409, r.text
    assert "handling-unit" in r.json()["detail"] or "reject" in r.json()["detail"]


def test_qa_approve_rejects_unknown_package_type(authed):
    c = _seed(authed)
    grn = _grn(authed, c)
    line = _line(authed, c, grn)
    r = authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{line['id']}/qa-approve",
        json={
            "store_location_id": c["store"]["id"],
            "batch_code": "X",
            "units": [{"package_type": "ROLL", "quantity": "10", "uom_code": "KG"}],
        },
    )
    # ROLL master row wasn't created in this test — service raises 409.
    assert r.status_code == 409, r.text
    assert "ROLL" in r.json()["detail"]


def test_qa_approve_rejects_mixed_uoms(authed):
    c = _seed(authed)
    grn = _grn(authed, c)
    line = _line(authed, c, grn)
    r = authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{line['id']}/qa-approve",
        json={
            "store_location_id": c["store"]["id"],
            "batch_code": "X",
            "units": [
                {"package_type": "CONE", "quantity": "5", "uom_code": "KG"},
                {"package_type": "CONE", "quantity": "5", "uom_code": "PCS"},
            ],
        },
    )
    assert r.status_code == 409, r.text
    assert "uom" in r.json()["detail"].lower()


def test_qa_approve_rejects_duplicate_qr(authed):
    c = _seed(authed)
    grn1 = _grn(authed, c)
    l1 = _line(authed, c, grn1)
    authed.post(
        f"/api/v1/purchasing/grns/{grn1['id']}/lines/{l1['id']}/qa-approve",
        json={
            "store_location_id": c["store"]["id"],
            "batch_code": "B1",
            "units": [{
                "package_type": "CONE", "quantity": "10", "uom_code": "KG",
                "qr_code": "QR-DUP-1",
            }],
        },
    )
    # Same QR on a second line/GRN must fail.
    grn2 = _grn(authed, c)
    l2 = _line(authed, c, grn2)
    r = authed.post(
        f"/api/v1/purchasing/grns/{grn2['id']}/lines/{l2['id']}/qa-approve",
        json={
            "store_location_id": c["store"]["id"],
            "batch_code": "B2",
            "units": [{
                "package_type": "CONE", "quantity": "5", "uom_code": "KG",
                "qr_code": "QR-DUP-1",
            }],
        },
    )
    assert r.status_code == 409, r.text
    assert "QR" in r.json()["detail"] or "already in use" in r.json()["detail"]


def test_qa_approve_blocked_when_already_terminal(authed):
    c = _seed(authed)
    grn = _grn(authed, c)
    line = _line(authed, c, grn)
    authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{line['id']}/qa-approve",
        json={"store_location_id": c["store"]["id"], "reject_reason": "no"},
    )
    r = authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{line['id']}/qa-approve",
        json={"store_location_id": c["store"]["id"], "reject_reason": "no"},
    )
    assert r.status_code == 409, r.text


def test_qa_approve_unknown_line_404(authed):
    c = _seed(authed)
    grn = _grn(authed, c)
    r = authed.post(
        f"/api/v1/purchasing/grns/{grn['id']}/lines/{uuid.uuid4()}/qa-approve",
        json={"store_location_id": c["store"]["id"], "reject_reason": "n/a"},
    )
    assert r.status_code == 404, r.text


# ---------------------------------------------------------------------------
# IAM verbs registered
# ---------------------------------------------------------------------------


def test_iam_catalog_includes_mmi_grn_verbs(authed):
    ids = {a["action"] for a in authed.get("/api/v1/iam/actions").json()["actions"]}
    assert "purchasing:gate-entry.acknowledge" in ids
    assert "purchasing:gate-entry.close" in ids
    assert "purchasing:gate-entry.cancel" in ids
    assert "purchasing:grn.qa-approve" in ids
