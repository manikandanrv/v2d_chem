"""Phase 2a integration tests: Workflow & approvals.

Covers:
- Define a 2-step approval (manager + finance) on PO submission;
  starting the workflow creates only the first PENDING task.
- Approving step 1 advances to step 2; approving step 2 marks the
  instance APPROVED.
- Rejecting any step terminates the instance REJECTED.
- Step ``condition`` skips a step when the predicate fails (auto-skipped
  task is recorded as SKIPPED, not PENDING).
- Shipment ship is gated when an active workflow_def with the matching
  trigger exists: ship without approval -> 409; ship after approval ->
  200.
"""

from __future__ import annotations

from datetime import date, timedelta


def _seed_masters(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "WF-CO", "name": "WF Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "WF-P1", "name": "WF Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "WF-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "WF-FG", "name": "FG", "kind": "BIN"},
    )
    fg = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "WF-DISP", "name": "Disp", "kind": "DISPATCH"},
    )
    disp = r.json()
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "WF-CUST", "name": "WF Customer"},
    )
    customer = r.json()
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "FAB-WF", "name": "Fabric WF", "type": "FABRIC", "base_uom_id": uoms["M"]},
    )
    fp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fp["id"],
            "code": "FAB-WF-NAT",
            "name": "Fabric WF NAT",
            "base_uom_id": uoms["M"],
        },
    )
    fabric = r.json()
    return {"uoms": uoms, "fg": fg, "disp": disp, "customer": customer, "fabric": fabric}


def test_two_step_approval_advances_then_completes(authed):
    r = authed.post(
        "/api/v1/workflow/defs",
        json={
            "code": "PO-APPR",
            "name": "PO Approval",
            "target_entity": "purchase.purchase_order",
            "trigger_event": "purchase.po.submit",
            "status": "ACTIVE",
        },
    )
    assert r.status_code == 201, r.text
    wf_def = r.json()
    for seq, code, name in [(1, "MGR", "Manager"), (2, "FIN", "Finance")]:
        r = authed.post(
            "/api/v1/workflow/steps",
            json={
                "workflow_def_id": wf_def["id"],
                "sequence": seq,
                "code": code,
                "name": name,
                "kind": "APPROVAL",
                "assignee_role": code,
            },
        )
        assert r.status_code == 201, r.text

    r = authed.post(
        "/api/v1/workflow/start",
        json={
            "trigger_event": "purchase.po.submit",
            "target_entity": "purchase.purchase_order",
            "target_entity_id": "test-po-1",
            "context": {"total_amount": "10000"},
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "RUNNING"
    assert len(body["pending_task_ids"]) == 1
    task1_id = body["pending_task_ids"][0]

    # Approve step 1 -> next pending appears
    r = authed.post(
        f"/api/v1/workflow/tasks/{task1_id}/decide",
        json={"decision": "APPROVED", "comments": "ok"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["instance_status"] == "RUNNING"
    assert len(body["next_pending_task_ids"]) == 1
    task2_id = body["next_pending_task_ids"][0]

    # Approve step 2 -> instance APPROVED
    r = authed.post(
        f"/api/v1/workflow/tasks/{task2_id}/decide",
        json={"decision": "APPROVED"},
    )
    body = r.json()
    assert body["instance_status"] == "APPROVED"
    assert body["next_pending_task_ids"] == []


def test_rejection_terminates_instance(authed):
    r = authed.post(
        "/api/v1/workflow/defs",
        json={
            "code": "QUOTE-APPR",
            "name": "Quote Approval",
            "target_entity": "sales.quote",
            "trigger_event": "sales.quote.submit",
            "status": "ACTIVE",
        },
    )
    wf_def = r.json()
    authed.post(
        "/api/v1/workflow/steps",
        json={
            "workflow_def_id": wf_def["id"],
            "sequence": 1,
            "code": "MGR",
            "name": "Manager",
            "kind": "APPROVAL",
            "assignee_role": "MGR",
        },
    )

    r = authed.post(
        "/api/v1/workflow/start",
        json={
            "trigger_event": "sales.quote.submit",
            "target_entity": "sales.quote",
            "target_entity_id": "q-1",
            "context": {"total_amount": "5000"},
        },
    )
    task_id = r.json()["pending_task_ids"][0]

    r = authed.post(
        f"/api/v1/workflow/tasks/{task_id}/decide",
        json={"decision": "REJECTED", "comments": "discount too high"},
    )
    body = r.json()
    assert body["instance_status"] == "REJECTED"

    # Re-decide -> 409
    r = authed.post(
        f"/api/v1/workflow/tasks/{task_id}/decide",
        json={"decision": "APPROVED"},
    )
    assert r.status_code == 409


def test_step_condition_auto_skip(authed):
    r = authed.post(
        "/api/v1/workflow/defs",
        json={
            "code": "PO-COND",
            "name": "PO conditional approval",
            "target_entity": "purchase.purchase_order",
            "trigger_event": "purchase.po.submit2",
            "status": "ACTIVE",
        },
    )
    wf_def = r.json()
    # Step 1: skipped unless total_amount >= 100000
    authed.post(
        "/api/v1/workflow/steps",
        json={
            "workflow_def_id": wf_def["id"],
            "sequence": 1,
            "code": "EXEC",
            "name": "Executive",
            "kind": "APPROVAL",
            "assignee_role": "EXEC",
            "condition": {"total_amount": {"gte": 100000}},
        },
    )
    # Step 2: always required
    authed.post(
        "/api/v1/workflow/steps",
        json={
            "workflow_def_id": wf_def["id"],
            "sequence": 2,
            "code": "MGR",
            "name": "Manager",
            "kind": "APPROVAL",
            "assignee_role": "MGR",
        },
    )

    # Small PO -> step 1 auto-skips, step 2 pending
    r = authed.post(
        "/api/v1/workflow/start",
        json={
            "trigger_event": "purchase.po.submit2",
            "target_entity": "purchase.purchase_order",
            "target_entity_id": "po-small",
            "context": {"total_amount": 500},
        },
    )
    body = r.json()
    assert len(body["pending_task_ids"]) == 1
    pending = authed.get("/api/v1/workflow/tasks").json()
    statuses = sorted(t["status"] for t in pending if t["workflow_instance_id"] == body["instance_id"])
    assert "SKIPPED" in statuses
    assert "PENDING" in statuses


def _seed_fg_stock(authed, ctx, qty="100"):
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "FG-WF-1", "product_variant_id": ctx["fabric"]["id"]},
    )
    lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "PRODUCE",
            "product_variant_id": ctx["fabric"]["id"],
            "lot_id": lot["id"],
            "location_id": ctx["disp"]["id"],
            "qty_primary": qty,
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": qty,
        },
    )
    assert r.status_code == 201
    return lot


def test_shipment_ship_gated_by_workflow(authed):
    ctx = _seed_masters(authed)
    lot = _seed_fg_stock(authed, ctx, qty="100")

    # Configure shipment-approval workflow def + 1 approval step
    r = authed.post(
        "/api/v1/workflow/defs",
        json={
            "code": "SH-APPR",
            "name": "Shipment approval",
            "target_entity": "sales.shipment",
            "trigger_event": "sales.shipment.ship_request",
            "status": "ACTIVE",
        },
    )
    wf_def = r.json()
    authed.post(
        "/api/v1/workflow/steps",
        json={
            "workflow_def_id": wf_def["id"],
            "sequence": 1,
            "code": "DISP",
            "name": "Dispatch Manager",
            "kind": "APPROVAL",
            "assignee_role": "DISP",
        },
    )

    # SO + line + shipment + line
    r = authed.post(
        "/api/v1/sales/orders",
        json={
            "number": "SO-WF",
            "customer_id": ctx["customer"]["id"],
            "status": "CONFIRMED",
            "requested_delivery": (date.today() + timedelta(days=14)).isoformat(),
        },
    )
    so = r.json()
    r = authed.post(
        "/api/v1/sales/order-lines",
        json={
            "sales_order_id": so["id"],
            "sequence": 1,
            "product_variant_id": ctx["fabric"]["id"],
            "qty_ordered": "50",
            "uom_id": ctx["uoms"]["M"],
        },
    )
    so_line = r.json()
    r = authed.post(
        "/api/v1/sales/shipments",
        json={
            "number": "SH-WF",
            "sales_order_id": so["id"],
            "customer_id": ctx["customer"]["id"],
            "dispatch_location_id": ctx["disp"]["id"],
            "status": "DRAFT",
        },
    )
    shipment = r.json()
    authed.post(
        "/api/v1/sales/shipment-lines",
        json={
            "shipment_id": shipment["id"],
            "sequence": 1,
            "sales_order_line_id": so_line["id"],
            "product_variant_id": ctx["fabric"]["id"],
            "lot_id": lot["id"],
            "qty_primary": "50",
            "primary_uom_id": ctx["uoms"]["M"],
            "qty_length_m": "50",
        },
    )

    # Without an APPROVED instance -> ship is 409
    r = authed.post(f"/api/v1/sales/shipments/{shipment['id']}/ship")
    assert r.status_code == 409
    assert "approval" in r.json()["detail"]

    # Start + approve the workflow
    r = authed.post(
        "/api/v1/workflow/start",
        json={
            "trigger_event": "sales.shipment.ship_request",
            "target_entity": "sales.shipment",
            "target_entity_id": shipment["id"],
            "context": {},
        },
    )
    task_id = r.json()["pending_task_ids"][0]
    r = authed.post(
        f"/api/v1/workflow/tasks/{task_id}/decide",
        json={"decision": "APPROVED"},
    )
    assert r.json()["instance_status"] == "APPROVED"

    # Now ship works
    r = authed.post(f"/api/v1/sales/shipments/{shipment['id']}/ship")
    assert r.status_code == 200, r.text
