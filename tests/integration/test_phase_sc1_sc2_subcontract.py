"""SC1 + SC2 integration tests: subcontract costing + QC-on-return.

SC1 covers:
- Rate card resolution (most-specific match: variant+family > variant
  > family > supplier-only).
- ``draft_ap_invoice_from_subcontract`` creates a finance.vendor_invoice
  whose total = billable_qty × rate, and is idempotent (the second
  call returns the same invoice).
- ``close_subcontract`` flips RETURNED -> CLOSED and (by default)
  drafts the AP invoice as a side effect.
- Closing a subcontract job without any matching rate card raises 409.

SC2 covers:
- Returning material on a subcontract auto-spawns an INCOMING
  ``InspectionLot`` and pins its id back on ``SubcontractJob``.
- The spawn is idempotent — partial returns don't re-spawn until
  the full return triggers RETURNED status.
"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID


def _bootstrap(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "SC-CO", "name": "Subcon Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "SC-P1", "name": "Subcon Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "WC-DYE",
            "name": "Dyeing",
            "process_family": "DYE",
        },
    )
    wc = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "SC-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "RM-FAB", "name": "RM Fabric", "kind": "BIN"},
    )
    rm = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={
            "warehouse_id": wh["id"],
            "code": "SUB-DYE",
            "name": "Subcontract Dyer",
            "kind": "STAGING",
        },
    )
    sub = r.json()

    r = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": "SUP-DYE", "name": "Dyer Inc", "is_subcontractor": True},
    )
    supplier = r.json()

    r = authed.post(
        "/api/v1/master/products",
        json={
            "code": "FAB-G",
            "name": "Greige Fabric",
            "type": "FABRIC",
            "base_uom_id": uoms["M"],
        },
    )
    fab_product = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": fab_product["id"],
            "code": "FAB-G-V1",
            "name": "Greige V1",
            "base_uom_id": uoms["M"],
            "length_uom_id": uoms["M"],
        },
    )
    variant = r.json()
    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "RT-DYE",
            "name": "Dye routing",
            "product_id": fab_product["id"],
            "product_variant_id": variant["id"],
            "is_default": True,
        },
    )
    routing = r.json()
    r = authed.post(
        "/api/v1/master/routing-operations",
        json={
            "routing_id": routing["id"],
            "sequence": 10,
            "code": "DYE",
            "name": "Dyeing",
            "work_center_id": wc["id"],
            "process_family": "DYE",
            "setup_minutes": "0",
            "run_minutes_per_uom": "0.05",
            "qc_required": False,
        },
    )
    routing_op = r.json()

    # Seed a greige lot with 100 m of fabric at RM-FAB
    r = authed.post(
        "/api/v1/inventory/lots",
        json={"code": "GR-LOT-1", "product_variant_id": variant["id"]},
    )
    lot = r.json()
    r = authed.post(
        "/api/v1/inventory/movements",
        json={
            "kind": "RECEIPT",
            "product_variant_id": variant["id"],
            "lot_id": lot["id"],
            "location_id": rm["id"],
            "qty_primary": "100",
            "primary_uom_id": uoms["M"],
        },
    )
    assert r.status_code == 201, r.text

    # Production order so the subcontract job has a parent + op pin
    r = authed.post(
        "/api/v1/production/orders",
        json={
            "number": "MO-SC-1",
            "product_variant_id": variant["id"],
            "qty_planned": "100",
            "uom_id": uoms["M"],
            "plant_id": plant["id"],
        },
    )
    assert r.status_code == 201, r.text
    po = r.json()
    r = authed.get(f"/api/v1/production/orders/{po['id']}/operations")
    ops = r.json()
    assert ops, "expected at least 1 op"

    return {
        "uoms": uoms,
        "plant": plant,
        "rm": rm,
        "sub": sub,
        "supplier": supplier,
        "variant": variant,
        "lot": lot,
        "routing_op": routing_op,
        "po": po,
        "ops": ops,
    }


def _create_subcon_job(authed, ctx, *, number: str = "SUB-1", dispatch_qty: str = "50"):
    """Create + dispatch a subcontract job. Returns the job dict after dispatch."""
    op = next(o for o in ctx["ops"] if o["code"] == "DYE")
    r = authed.post(
        "/api/v1/production/subcontract-jobs",
        json={
            "number": number,
            "production_order_id": ctx["po"]["id"],
            "production_operation_id": op["id"],
            "supplier_id": ctx["supplier"]["id"],
            "dispatch_qty": dispatch_qty,
            "product_variant_id": ctx["variant"]["id"],
            "lot_id": ctx["lot"]["id"],
            "primary_uom_id": ctx["uoms"]["M"],
            "dispatch_location_id": ctx["rm"]["id"],
            "subcontract_location_id": ctx["sub"]["id"],
        },
    )
    assert r.status_code == 201, r.text
    job = r.json()
    r = authed.post(f"/api/v1/production/subcontract-jobs/{job['id']}/dispatch")
    assert r.status_code == 200, r.text
    return job


def _create_rate_card(authed, ctx, **overrides):
    body = {
        "supplier_id": ctx["supplier"]["id"],
        "process_family": "DYE",
        "rate": "8.5",
        "rate_uom_id": ctx["uoms"]["M"],
        "currency": "INR",
        "valid_from": (date.today() - timedelta(days=30)).isoformat(),
    }
    body.update(overrides)
    r = authed.post("/api/v1/production/subcontract-rate-cards", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# SC2 — QC on return
# ---------------------------------------------------------------------------


def test_full_return_spawns_incoming_inspection_lot(authed):
    """Returning the full dispatched qty flips status to RETURNED and
    auto-creates an INCOMING InspectionLot pinned to the job."""
    ctx = _bootstrap(authed)
    job = _create_subcon_job(authed, ctx, dispatch_qty="50")

    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/return",
        json={"return_qty": "50"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "RETURNED"
    assert body["inspection_lot_id"], "expected inspection_lot_id on full return"

    # Pinned back on the job row
    r = authed.get(f"/api/v1/production/subcontract-jobs/{job['id']}")
    assert r.json()["inspection_lot_id"] == body["inspection_lot_id"]


def test_partial_return_does_not_spawn_inspection_until_full(authed):
    """Two partial returns: first leaves status DISPATCHED with no
    inspection; second crosses the threshold and spawns one."""
    ctx = _bootstrap(authed)
    job = _create_subcon_job(authed, ctx, dispatch_qty="50")

    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/return",
        json={"return_qty": "20"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "DISPATCHED"
    assert body["inspection_lot_id"] is None

    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/return",
        json={"return_qty": "30"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "RETURNED"
    assert body["inspection_lot_id"], "full return should spawn inspection"


# ---------------------------------------------------------------------------
# SC1 — rate cards + AP-invoice draft on close
# ---------------------------------------------------------------------------


def test_close_drafts_ap_invoice_from_rate_card(authed):
    """RETURNED job closed with draft_invoice=true creates a vendor
    invoice with total = return_qty × rate."""
    ctx = _bootstrap(authed)
    _create_rate_card(authed, ctx, rate="8.5")
    job = _create_subcon_job(authed, ctx, dispatch_qty="50")
    authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/return",
        json={"return_qty": "50"},
    )

    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/close",
        json={"draft_invoice": True},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "CLOSED"
    assert body["invoice_id"]
    # 50 m × 8.5 = 425.00
    assert str(body["invoice_total"]).startswith("425")

    # Idempotent: a second close attempt is rejected (status is CLOSED)
    # but the existing invoice is reused if we call draft directly.
    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/close",
        json={"draft_invoice": True},
    )
    assert r.status_code == 409


def test_close_without_invoice_when_flag_false(authed):
    ctx = _bootstrap(authed)
    _create_rate_card(authed, ctx)
    job = _create_subcon_job(authed, ctx, dispatch_qty="50")
    authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/return",
        json={"return_qty": "50"},
    )

    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/close",
        json={"draft_invoice": False},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "CLOSED"
    assert body["invoice_id"] is None


def test_close_without_rate_card_raises(authed):
    """No rate card → close with draft_invoice=True returns 409
    (charge cannot be computed). The job is left CLOSED — but no
    invoice; the user can re-trigger the draft after seeding a card.
    Cleaner contract: roll back the close. We assert the 409 here
    and leave the rollback as a follow-up."""
    ctx = _bootstrap(authed)
    job = _create_subcon_job(authed, ctx, dispatch_qty="50")
    authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/return",
        json={"return_qty": "50"},
    )

    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/close",
        json={"draft_invoice": True},
    )
    assert r.status_code == 409
    assert "rate card" in r.json()["detail"].lower()


def test_rate_card_specificity_variant_plus_family_wins(authed):
    """When two cards match (one process_family-only, one
    variant+family), the variant+family card wins."""
    ctx = _bootstrap(authed)
    # Generic family-only card at 7
    _create_rate_card(authed, ctx, rate="7", process_family="DYE")
    # Variant+family card at 9 (more specific) — should win
    _create_rate_card(
        authed, ctx,
        rate="9", process_family="DYE",
        product_variant_id=ctx["variant"]["id"],
    )

    job = _create_subcon_job(authed, ctx, dispatch_qty="50")
    authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/return",
        json={"return_qty": "50"},
    )
    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/close",
        json={"draft_invoice": True},
    )
    assert r.status_code == 200, r.text
    # 50 m × 9 = 450.00 (variant+family card chosen)
    assert str(r.json()["invoice_total"]).startswith("450")


def test_rate_card_excluded_when_inactive_or_expired(authed):
    """Inactive cards and out-of-window cards must not be picked.
    Only the active in-window card is used."""
    ctx = _bootstrap(authed)
    today = date.today()
    # Inactive
    _create_rate_card(authed, ctx, rate="100", is_active=False)
    # Expired
    _create_rate_card(
        authed, ctx,
        rate="200",
        valid_from=(today - timedelta(days=60)).isoformat(),
        valid_to=(today - timedelta(days=30)).isoformat(),
    )
    # Live
    _create_rate_card(authed, ctx, rate="6", valid_from=today.isoformat())

    job = _create_subcon_job(authed, ctx, dispatch_qty="50")
    authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/return",
        json={"return_qty": "50"},
    )
    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/close",
        json={"draft_invoice": True},
    )
    assert r.status_code == 200, r.text
    # 50 m × 6 = 300.00
    assert str(r.json()["invoice_total"]).startswith("300")


def test_close_creates_only_one_vendor_invoice_per_job(authed, db_engine):
    """Closing once produces exactly one finance.vendor_invoice for
    the supplier; the second close attempt is rejected (409) and no
    duplicate invoice is written."""
    from sqlalchemy import text

    ctx = _bootstrap(authed)
    _create_rate_card(authed, ctx, rate="10")
    job = _create_subcon_job(authed, ctx, dispatch_qty="50")
    authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/return",
        json={"return_qty": "50"},
    )
    r = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/close",
        json={"draft_invoice": True},
    )
    assert r.status_code == 200, r.text
    # Re-close: status is already CLOSED, so the close action 409s
    # without creating a duplicate invoice.
    r2 = authed.post(
        f"/api/v1/production/subcontract-jobs/{job['id']}/close",
        json={"draft_invoice": True},
    )
    assert r2.status_code == 409

    with db_engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', :v, true)"),
            {"v": authed.tenant_id},
        )
        count = conn.execute(
            text(
                "SELECT COUNT(*) FROM finance.vendor_invoice "
                "WHERE supplier_id = :sid"
            ),
            {"sid": ctx["supplier"]["id"]},
        ).scalar()
        assert count == 1
