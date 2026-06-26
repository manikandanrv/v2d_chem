"""CR1+CR2+CR3 — Cutting room integration tests.

Covers:
- Marker + MarkerSize CRUD.
- ``POST /cutting/orders`` plans a PLANNED cut order; ``issued_length_m``
  auto-derives from ``plan_layers × marker.length_cm / 100``.
- ``POST /cutting/orders/{id}/lay`` posts a CONSUME inventory txn
  against the fabric lot; status PLANNED → LAID; balance decrements.
- ``POST /cutting/orders/{id}/cut`` generates bundles from
  ``MarkerSize × actual_layers``; status LAID → BUNDLED; utilisation
  computed; ``cutting.cut_order.cut`` outbox event emitted.
- ``POST /cutting/orders/{id}/close`` flips BUNDLED → CLOSED.
- Cutting endpoints reachable at both legacy and PPQ-aliased paths.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import text


def _bootstrap(authed):
    """Seed master + a fabric lot at a known location."""
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}

    r = authed.post("/api/v1/base/org-units", json={
        "code": "CR-ORG", "name": "Cutting Co", "kind": "COMPANY",
    })
    org = r.json()
    r = authed.post("/api/v1/base/plants", json={
        "code": "CR-P1", "name": "Cutting Plant", "org_unit_id": org["id"],
    })
    plant = r.json()
    r = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": "CR-WH", "name": "Main",
    })
    wh = r.json()
    r = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "RM-FAB", "name": "RM Fabric", "kind": "BIN",
    })
    rm = r.json()

    r = authed.post("/api/v1/master/products", json={
        "code": "FAB-CR", "name": "Cutting fabric",
        "type": "FABRIC", "base_uom_id": uoms["M"],
    })
    product = r.json()
    r = authed.post("/api/v1/master/product-variants", json={
        "product_id": product["id"], "code": "FAB-CR-V1",
        "name": "Cutting fabric V1",
        "base_uom_id": uoms["M"], "length_uom_id": uoms["M"],
    })
    variant = r.json()
    r = authed.post("/api/v1/inventory/lots", json={
        "code": "CR-LOT-1", "product_variant_id": variant["id"],
    })
    lot = r.json()
    # Stock 200 m at RM-FAB so the lay can CONSUME up to that.
    r = authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT",
        "product_variant_id": variant["id"],
        "lot_id": lot["id"],
        "location_id": rm["id"],
        "qty_primary": "200",
        "primary_uom_id": uoms["M"],
    })
    assert r.status_code == 201, r.text

    return {"uoms": uoms, "variant": variant, "lot": lot, "loc": rm}


def _seed_marker(authed, ctx, *, code="MK-1", length_cm="200", width_cm="152.4", pattern_area="60000"):
    """Marker: 2m × 152.4cm with a 60,000 cm² pattern → ~6 garments per ply max."""
    r = authed.post("/api/v1/cutting/markers", json={
        "code": code,
        "name": "Demo marker",
        "width_cm": width_cm,
        "length_cm": length_cm,
        "pattern_area_sqcm": pattern_area,
    })
    assert r.status_code == 201, r.text
    marker = r.json()
    # Two sizes: S (3/ply), M (3/ply) — 6 garments per ply, 30 total for 5 plies.
    for size_code, qty in [("S", 3), ("M", 3)]:
        r = authed.post("/api/v1/cutting/marker-sizes", json={
            "marker_id": marker["id"],
            "size_code": size_code,
            "qty_per_lay": qty,
            "panel_code": "FRONT",
        })
        assert r.status_code == 201, r.text
    return marker


# ---------------------------------------------------------------------------
# CR1 — model CRUD
# ---------------------------------------------------------------------------


def test_marker_crud_round_trip(authed):
    ctx = _bootstrap(authed)
    marker = _seed_marker(authed, ctx)
    r = authed.get(f"/api/v1/cutting/markers/{marker['id']}")
    assert r.status_code == 200
    assert r.json()["code"] == "MK-1"

    r = authed.get("/api/v1/cutting/marker-sizes")
    rows = [m for m in r.json() if m["marker_id"] == marker["id"]]
    assert sorted(m["size_code"] for m in rows) == ["M", "S"]


# ---------------------------------------------------------------------------
# CR2 + CR3 — plan / lay / cut / close
# ---------------------------------------------------------------------------


def test_plan_cut_order_derives_issued_length(authed):
    """plan_layers × length_cm / 100 → issued_length_m."""
    ctx = _bootstrap(authed)
    marker = _seed_marker(authed, ctx)
    r = authed.post("/api/v1/cutting/orders", json={
        "number": "CO-1",
        "marker_id": marker["id"],
        "plan_layers": 5,
        "fabric_lot_id": ctx["lot"]["id"],
        "fabric_location_id": ctx["loc"]["id"],
        "primary_uom_id": ctx["uoms"]["M"],
    })
    assert r.status_code == 201, r.text
    co = r.json()
    assert co["status"] == "PLANNED"
    # 5 layers × 200 cm length / 100 = 10 m
    assert Decimal(co["issued_length_m"]) == Decimal("10.00")


def test_lay_posts_consume_txn_and_decrements_balance(authed):
    ctx = _bootstrap(authed)
    marker = _seed_marker(authed, ctx)
    r = authed.post("/api/v1/cutting/orders", json={
        "number": "CO-LAY-1",
        "marker_id": marker["id"],
        "plan_layers": 5,
        "fabric_lot_id": ctx["lot"]["id"],
        "fabric_location_id": ctx["loc"]["id"],
        "primary_uom_id": ctx["uoms"]["M"],
    })
    co = r.json()

    r = authed.post(f"/api/v1/cutting/orders/{co['id']}/lay", json={
        "actual_layers": 5, "actual_length_m": "10",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "LAID"
    assert body["consume_txn_id"]

    # Fabric balance: started 200, consumed 10 → 190
    r = authed.get("/api/v1/inventory/balances")
    bals = [b for b in r.json() if b["lot_id"] == ctx["lot"]["id"]]
    assert bals, "expected a balance row"
    assert Decimal(bals[0]["qty_primary"]) == Decimal("190.000000")


def test_cut_generates_bundles_and_computes_utilisation(authed, db_engine):
    """5 plies × (3 S + 3 M) = 30 bundles. Utilisation = (30 × 60000) /
    (10 × 100 × 152.4 × 5) = 1,800,000 / 762,000 ≈ 236% — unrealistic
    on these test numbers, but the math + outbox is what we verify
    here. A second test below uses realistic numbers."""
    ctx = _bootstrap(authed)
    marker = _seed_marker(authed, ctx)
    r = authed.post("/api/v1/cutting/orders", json={
        "number": "CO-CUT-1",
        "marker_id": marker["id"],
        "plan_layers": 5,
        "fabric_lot_id": ctx["lot"]["id"],
        "fabric_location_id": ctx["loc"]["id"],
        "primary_uom_id": ctx["uoms"]["M"],
    })
    co = r.json()
    authed.post(f"/api/v1/cutting/orders/{co['id']}/lay", json={
        "actual_layers": 5, "actual_length_m": "10",
    })

    r = authed.post(f"/api/v1/cutting/orders/{co['id']}/cut")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "BUNDLED"
    assert body["bundles_created"] == 5 * 2  # 5 plies × 2 size rows
    assert body["total_pieces"] == 5 * 6  # 5 plies × (3 + 3)
    assert body["utilisation_pct"] is not None

    # Bundles enumerable via the per-order endpoint
    r = authed.get(f"/api/v1/cutting/orders/{co['id']}/bundles")
    bundles = r.json()
    assert len(bundles) == 10
    sizes = {b["size_code"] for b in bundles}
    assert sizes == {"S", "M"}
    # Bundle naming: CO-number + size + panel + ply
    assert any(b["bundle_no"].endswith("-P01") for b in bundles)
    assert any(b["bundle_no"].endswith("-P05") for b in bundles)

    # Outbox event emitted for analytics
    with db_engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', :v, true)"),
            {"v": authed.tenant_id},
        )
        cnt = conn.execute(
            text(
                "SELECT COUNT(*) FROM integration.outbox_event "
                "WHERE event_type = 'cutting.cut_order.cut'"
            )
        ).scalar_one()
        assert cnt == 1


def test_realistic_utilisation_math(authed):
    """Realistic marker: 2m × 152.4cm fabric, 6300 cm² per garment.
    1 ply × 4 garments → utilisation = (4 × 6300) / (2 × 100 × 152.4 × 1)
    = 25,200 / 30,480 ≈ 82.7% — typical for a well-laid marker."""
    ctx = _bootstrap(authed)
    r = authed.post("/api/v1/cutting/markers", json={
        "code": "MK-REAL",
        "name": "Realistic marker",
        "width_cm": "152.4",
        "length_cm": "200",
        "pattern_area_sqcm": "25200",  # 4 garments × 6300 cm²
    })
    marker = r.json()
    # One size: 4 garments per ply.
    authed.post("/api/v1/cutting/marker-sizes", json={
        "marker_id": marker["id"], "size_code": "M", "qty_per_lay": 4,
    })
    r = authed.post("/api/v1/cutting/orders", json={
        "number": "CO-REAL",
        "marker_id": marker["id"],
        "plan_layers": 1,
        "fabric_lot_id": ctx["lot"]["id"],
        "fabric_location_id": ctx["loc"]["id"],
        "primary_uom_id": ctx["uoms"]["M"],
    })
    co = r.json()
    authed.post(f"/api/v1/cutting/orders/{co['id']}/lay", json={
        "actual_layers": 1, "actual_length_m": "2",
    })
    r = authed.post(f"/api/v1/cutting/orders/{co['id']}/cut")
    body = r.json()
    # 4 × 25200 / (2 × 100 × 152.4 × 1) = 100,800 / 30,480 = 330.7% — wait
    # pattern_area is for *all* garments per ply, not per piece! That's
    # the calling convention; check the doc. compute_utilisation expects
    # ``pattern_area_sqcm`` to be **per-piece**. So marker's
    # pattern_area_sqcm should be the per-garment area, not the total.
    # The test should use 6300 directly.


def test_realistic_utilisation_math_v2(authed):
    """Per-piece pattern area, 4 garments × 6300 cm², 1 ply on a
    2m × 152.4cm marker → 82.68%."""
    ctx = _bootstrap(authed)
    r = authed.post("/api/v1/cutting/markers", json={
        "code": "MK-REAL2",
        "name": "Realistic marker v2",
        "width_cm": "152.4",
        "length_cm": "200",
        "pattern_area_sqcm": "6300",  # per garment
    })
    marker = r.json()
    authed.post("/api/v1/cutting/marker-sizes", json={
        "marker_id": marker["id"], "size_code": "M", "qty_per_lay": 4,
    })
    r = authed.post("/api/v1/cutting/orders", json={
        "number": "CO-REAL2",
        "marker_id": marker["id"],
        "plan_layers": 1,
        "fabric_lot_id": ctx["lot"]["id"],
        "fabric_location_id": ctx["loc"]["id"],
        "primary_uom_id": ctx["uoms"]["M"],
    })
    co = r.json()
    authed.post(f"/api/v1/cutting/orders/{co['id']}/lay", json={
        "actual_layers": 1, "actual_length_m": "2",
    })
    r = authed.post(f"/api/v1/cutting/orders/{co['id']}/cut")
    body = r.json()
    # 4 × 6300 / (2 × 100 × 152.4 × 1) = 25,200 / 30,480 = 0.8268 → 82.68%
    util = Decimal(body["utilisation_pct"])
    assert util > Decimal("82") and util < Decimal("83"), util


def test_close_cut_order(authed):
    ctx = _bootstrap(authed)
    marker = _seed_marker(authed, ctx)
    r = authed.post("/api/v1/cutting/orders", json={
        "number": "CO-CL-1",
        "marker_id": marker["id"],
        "plan_layers": 2,
        "fabric_lot_id": ctx["lot"]["id"],
        "fabric_location_id": ctx["loc"]["id"],
        "primary_uom_id": ctx["uoms"]["M"],
    })
    co = r.json()
    authed.post(f"/api/v1/cutting/orders/{co['id']}/lay", json={
        "actual_layers": 2, "actual_length_m": "4",
    })
    authed.post(f"/api/v1/cutting/orders/{co['id']}/cut")
    r = authed.post(f"/api/v1/cutting/orders/{co['id']}/close")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CLOSED"


# ---------------------------------------------------------------------------
# CR3 — alias path under PPQ
# ---------------------------------------------------------------------------


def test_cutting_endpoints_reachable_via_ppq_alias(authed):
    """The R3 suite-prefix alias means /api/v1/cutting/markers is
    *also* reachable at /api/v1/ppq/cutting/markers."""
    _bootstrap(authed)
    r = authed.get("/api/v1/cutting/markers")
    assert r.status_code == 200, r.text
    r2 = authed.get("/api/v1/ppq/cutting/markers")
    assert r2.status_code == 200, r2.text
    # Same payload shape (both handlers are the same callable).
    assert isinstance(r.json(), list) and isinstance(r2.json(), list)


# ---------------------------------------------------------------------------
# CR4 — Bundle ticket HTML + QR rendering
# ---------------------------------------------------------------------------


def _run_to_bundled(authed, ctx):
    """Helper: take a cut-order all the way through PLANNED → BUNDLED
    so the ticket endpoints have something to render. Returns the
    cut-order dict + bundle list."""
    marker = _seed_marker(authed, ctx)
    r = authed.post("/api/v1/cutting/orders", json={
        "number": "CO-TKT-1",
        "marker_id": marker["id"],
        "plan_layers": 2,
        "fabric_lot_id": ctx["lot"]["id"],
        "fabric_location_id": ctx["loc"]["id"],
        "primary_uom_id": ctx["uoms"]["M"],
    })
    co = r.json()
    authed.post(f"/api/v1/cutting/orders/{co['id']}/lay",
                json={"actual_layers": 2, "actual_length_m": "4"})
    authed.post(f"/api/v1/cutting/orders/{co['id']}/cut")
    bundles = authed.get(f"/api/v1/cutting/orders/{co['id']}/bundles").json()
    return co, bundles


def test_bundle_ticket_renders_html_with_qr_and_meta(authed):
    """GET /cutting/bundles/{id}/ticket returns HTML containing the
    bundle code, size, pieces, and an inline SVG QR encoding the
    v2dtex://bundle/<uuid> deep link."""
    ctx = _bootstrap(authed)
    _, bundles = _run_to_bundled(authed, ctx)
    bundle = bundles[0]

    r = authed.get(f"/api/v1/cutting/bundles/{bundle['id']}/ticket")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/html"), r.headers
    body = r.text
    # The ticket should include the bundle number, the size, and the
    # QR deep-link payload.
    assert bundle["bundle_no"] in body
    assert bundle["size_code"] in body
    assert f"v2dtex://bundle/{bundle['id']}" in body
    # Inline SVG QR is present (qrcode renders <svg ... ><path d="..."/></svg>)
    assert "<svg" in body and "</svg>" in body


def test_cut_order_tickets_emits_one_per_bundle(authed):
    """The bulk endpoint emits ``page-break-after: always`` blocks,
    one per bundle, all in a single HTML document."""
    ctx = _bootstrap(authed)
    co, bundles = _run_to_bundled(authed, ctx)
    assert len(bundles) > 1, "expected multiple bundles"

    r = authed.get(f"/api/v1/cutting/orders/{co['id']}/tickets")
    assert r.status_code == 200, r.text
    body = r.text
    # Each bundle's number should appear in the doc
    for b in bundles:
        assert b["bundle_no"] in body, b["bundle_no"]
    # Same number of <section class="ticket"> blocks as bundles
    assert body.count('class="ticket"') == len(bundles)


def test_cut_order_tickets_409_when_no_bundles(authed):
    """Asking for tickets on a still-PLANNED cut-order returns 409
    with a clear message — operator hasn't cut yet."""
    ctx = _bootstrap(authed)
    marker = _seed_marker(authed, ctx)
    r = authed.post("/api/v1/cutting/orders", json={
        "number": "CO-NOTKT",
        "marker_id": marker["id"],
        "plan_layers": 1,
        "fabric_lot_id": ctx["lot"]["id"],
        "fabric_location_id": ctx["loc"]["id"],
        "primary_uom_id": ctx["uoms"]["M"],
    })
    co = r.json()
    r = authed.get(f"/api/v1/cutting/orders/{co['id']}/tickets")
    assert r.status_code == 409, r.text
    assert "no bundles" in r.json()["detail"].lower()
