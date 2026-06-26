"""Phase 3i+ demo seed.

Idempotently seeds the ``DEMO`` tenant with enough rows to drive every
web surface in the v1 ERP without manual data entry: 10× core master
records of each kind, a garment style + size axis + variants, a
default routing + BOM, a handful of MOs across statuses, and a PSM
scenario with machines + jobs that the planner can immediately
optimize.

Usage:
    python -m scripts.seed_demo                # against the dev DB
    V2DTEX_USE_TEST_DB=1 python -m scripts.seed_demo

The script uses HTTP against the running API (rather than going
straight to the DB) so it exercises the same RLS + service-layer
invariants the web/mobile clients use. Start the API first:

    uvicorn app.main:app --port 8000

Defaults assume the bootstrap defaults (``DEMO`` / ``admin@demo.local``
/ ``demo-admin-pass``); pass ``--code/--email/--password`` to override.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import httpx


def _get_or_create(client: httpx.Client, list_path: str, *, code_field: str, code: str, body: dict) -> dict:
    """Look up an entity by ``code_field == code``; create it when not
    found. Returns the row. Idempotent so re-running the seed doesn't
    duplicate."""
    r = client.get(f"/api/v1{list_path}")
    r.raise_for_status()
    for row in r.json():
        if row.get(code_field) == code:
            return row
    r = client.post(f"/api/v1{list_path}", json=body)
    if r.status_code >= 400:
        # Surface the envelope so the operator can read what failed.
        try:
            print(f"FAIL {list_path}: {json.dumps(r.json())}", file=sys.stderr)
        except Exception:
            print(f"FAIL {list_path}: {r.text}", file=sys.stderr)
        r.raise_for_status()
    return r.json()


def _login(base_url: str, code: str, email: str, password: str) -> httpx.Client:
    client = httpx.Client(base_url=base_url, timeout=30)
    r = client.post(
        "/api/v1/auth/token",
        json={"tenant_code": code, "email": email, "password": password},
    )
    if r.status_code != 200:
        print(
            "Auth failed. Did you run `python -m scripts.bootstrap`? "
            f"Backend response: {r.status_code} {r.text}",
            file=sys.stderr,
        )
        sys.exit(2)
    body = r.json()
    client.headers["Authorization"] = f"Bearer {body['access_token']}"
    return client


# ---------------------------------------------------------------------------
# Seeders
# ---------------------------------------------------------------------------


def seed_org(client: httpx.Client) -> dict[str, Any]:
    """Org unit + 1 plant + 1 warehouse + 1 location + 10 work centres."""
    org = _get_or_create(
        client,
        "/base/org-units",
        code_field="code",
        code="DEMO-CO",
        body={"code": "DEMO-CO", "name": "Demo Apparel Co", "kind": "COMPANY"},
    )
    plant = _get_or_create(
        client,
        "/base/plants",
        code_field="code",
        code="DEMO-P1",
        body={"code": "DEMO-P1", "name": "Demo Plant 1", "org_unit_id": org["id"]},
    )
    wh = _get_or_create(
        client,
        "/base/warehouses",
        code_field="code",
        code="DEMO-WH",
        body={"plant_id": plant["id"], "code": "DEMO-WH", "name": "Main"},
    )
    loc = _get_or_create(
        client,
        "/inventory/locations",
        code_field="code",
        code="DEMO-LOC",
        body={"warehouse_id": wh["id"], "code": "DEMO-LOC", "name": "Bin A1", "kind": "BIN"},
    )
    fams = [
        "SPIN", "KNIT", "WEAVE", "DYE", "PRINT", "EMBROID",
        "WASH", "FINISH", "CUT", "SEW", "PRESS", "QC", "PACK", "SHIP",
    ]
    work_centres: list[dict] = []
    for i, fam in enumerate(fams, start=1):
        wc = _get_or_create(
            client,
            "/base/work-centers",
            code_field="code",
            code=f"WC-{fam}",
            body={
                "plant_id": plant["id"],
                "code": f"WC-{fam}",
                "name": f"{fam.title()} centre",
                "process_family": fam,
            },
        )
        work_centres.append(wc)
    return {"org": org, "plant": plant, "wh": wh, "loc": loc, "work_centres": work_centres}


def seed_partners(client: httpx.Client) -> dict[str, list[dict]]:
    """10 customers + 10 suppliers."""
    customers = []
    for i in range(1, 11):
        customers.append(
            _get_or_create(
                client,
                "/partners/customers",
                code_field="code",
                code=f"CUST-{i:02d}",
                body={
                    "code": f"CUST-{i:02d}",
                    "name": f"Customer {i:02d} Pvt Ltd",
                    "tax_id": f"GST{2000 + i}",
                },
            )
        )
    suppliers = []
    for i in range(1, 11):
        suppliers.append(
            _get_or_create(
                client,
                "/partners/suppliers",
                code_field="code",
                code=f"SUPP-{i:02d}",
                body={
                    "code": f"SUPP-{i:02d}",
                    "name": f"Supplier {i:02d} Mills",
                    "tax_id": f"GST{3000 + i}",
                },
            )
        )
    return {"customers": customers, "suppliers": suppliers}


def seed_uoms(client: httpx.Client) -> dict[str, dict]:
    """Seed the textile UoMs when missing. Older bootstrap runs (pre-
    Phase 1k) didn't seed them on existing tenants — this keeps the
    seeder idempotent against any DEMO database state."""
    existing = {u["code"]: u for u in client.get("/api/v1/base/uoms").json()}
    needed = [
        ("KG", "Kilogram", "MASS", True),
        ("G", "Gram", "MASS", False),
        ("LB", "Pound", "MASS", False),
        ("M", "Meter", "LENGTH", True),
        ("YD", "Yard", "LENGTH", False),
        ("CM", "Centimeter", "LENGTH", False),
        ("PCS", "Pieces", "COUNT", True),
        ("ROLL", "Roll", "COUNT", False),
        ("CONE", "Cone", "COUNT", False),
        ("PALLET", "Pallet", "COUNT", False),
        ("CARTON", "Carton", "COUNT", False),
        ("HR", "Hour", "TIME", True),
        ("MIN", "Minute", "TIME", False),
    ]
    for code, name, dim, is_base in needed:
        if code in existing:
            continue
        r = client.post(
            "/api/v1/base/uoms",
            json={"code": code, "name": name, "dimension": dim, "is_base": is_base},
        )
        r.raise_for_status()
    return {u["code"]: u for u in client.get("/api/v1/base/uoms").json()}


def seed_products(client: httpx.Client) -> dict[str, Any]:
    """10 garment products + 10 fabric products + 10 yarn products,
    each with one default variant. Returns code-keyed maps."""
    uoms = seed_uoms(client)
    if "M" not in uoms or "KG" not in uoms or "PCS" not in uoms:
        raise RuntimeError("UoM seeding failed unexpectedly.")

    garments: dict[str, dict] = {}
    fabrics: dict[str, dict] = {}
    yarns: dict[str, dict] = {}

    for i in range(1, 11):
        # Yarn (KG)
        yp = _get_or_create(
            client,
            "/master/products",
            code_field="code",
            code=f"Y-{i:02d}",
            body={"code": f"Y-{i:02d}", "name": f"Yarn {i:02d} 30s combed", "type": "YARN", "base_uom_id": uoms["KG"]["id"]},
        )
        yv = _get_or_create(
            client,
            "/master/product-variants",
            code_field="code",
            code=f"Y-{i:02d}",
            body={"product_id": yp["id"], "code": f"Y-{i:02d}", "name": yp["name"], "base_uom_id": uoms["KG"]["id"]},
        )
        yarns[yp["code"]] = {"product": yp, "variant": yv}

        # Fabric (M)
        fp = _get_or_create(
            client,
            "/master/products",
            code_field="code",
            code=f"F-{i:02d}",
            body={"code": f"F-{i:02d}", "name": f"Fabric {i:02d} 180gsm", "type": "FABRIC", "base_uom_id": uoms["M"]["id"]},
        )
        fv = _get_or_create(
            client,
            "/master/product-variants",
            code_field="code",
            code=f"F-{i:02d}",
            body={"product_id": fp["id"], "code": f"F-{i:02d}", "name": fp["name"], "base_uom_id": uoms["M"]["id"]},
        )
        fabrics[fp["code"]] = {"product": fp, "variant": fv}

        # Garment (PCS)
        gp = _get_or_create(
            client,
            "/master/products",
            code_field="code",
            code=f"G-{i:02d}",
            body={"code": f"G-{i:02d}", "name": f"Garment {i:02d}", "type": "GARMENT", "base_uom_id": uoms["PCS"]["id"]},
        )
        gv = _get_or_create(
            client,
            "/master/product-variants",
            code_field="code",
            code=f"G-{i:02d}",
            body={"product_id": gp["id"], "code": f"G-{i:02d}", "name": gp["name"], "base_uom_id": uoms["PCS"]["id"]},
        )
        garments[gp["code"]] = {"product": gp, "variant": gv}

    return {"uoms": uoms, "yarns": yarns, "fabrics": fabrics, "garments": garments}


def seed_style(client: httpx.Client, partners: dict, products: dict) -> dict[str, Any]:
    """One garment style with COLOR + SIZE axes; explode into SKUs.

    The ``/styles`` POST auto-creates the underlying Product when
    ``product_id`` is omitted (Phase 1k service behaviour). We bind
    the style to the first customer for variety."""
    style_number = "STY-DEMO-01"
    existing = next(
        (s for s in client.get("/api/v1/master/styles").json() if s["style_number"] == style_number),
        None,
    )
    if existing:
        style = existing
    else:
        r = client.post(
            "/api/v1/master/styles",
            json={
                "style_number": style_number,
                "name": "Crew tee · demo",
                "season": "SS25",
                "brand": "Voice2Data",
                "garment_type": "TEE",
                "fabric_type": "JERSEY",
                "gender": "UNISEX",
                "fit": "REGULAR",
                "customer_id": partners["customers"][0]["id"],
                "lifecycle": "ACTIVE",
                "base_uom_code": "PCS",
            },
        )
        r.raise_for_status()
        style = r.json()

    # Axes — colour + size.
    existing_axes = client.get("/api/v1/master/style-axes").json()

    def _ensure_axis(kind: str, code: str, name: str, sequence: int) -> dict:
        for a in existing_axes:
            if a["style_id"] == style["id"] and a["code"] == code:
                return a
        r = client.post(
            "/api/v1/master/style-axes",
            json={"style_id": style["id"], "kind": kind, "code": code, "name": name, "sequence": sequence},
        )
        r.raise_for_status()
        return r.json()

    color_axis = _ensure_axis("COLOR", "COLOR", "Colour", 1)
    size_axis = _ensure_axis("SIZE", "SIZE", "Size", 2)

    # Values.
    existing_vals = client.get("/api/v1/master/style-axis-values").json()

    def _ensure_value(axis: dict, code: str, name: str, sequence: int) -> dict:
        for v in existing_vals:
            if v["style_axis_id"] == axis["id"] and v["code"] == code:
                return v
        r = client.post(
            "/api/v1/master/style-axis-values",
            json={"style_axis_id": axis["id"], "code": code, "name": name, "sequence": sequence},
        )
        r.raise_for_status()
        return r.json()

    for i, (code, name) in enumerate([("BLK", "Black"), ("WHT", "White"), ("NVY", "Navy")], start=1):
        _ensure_value(color_axis, code, name, i)
    for i, (code, name) in enumerate(
        [("XS", "XS"), ("S", "S"), ("M", "M"), ("L", "L"), ("XL", "XL")],
        start=1,
    ):
        _ensure_value(size_axis, code, name, i)

    # Explode the matrix into variants + SKUs.
    r = client.post(f"/api/v1/master/styles/{style['id']}/explode")
    r.raise_for_status()
    return {"style": style, "explode": r.json()}


def seed_routing_and_bom(client: httpx.Client, products: dict, work_centres: list[dict]) -> dict[str, Any]:
    """Default routing + BOM on garment G-01 → (yarn Y-01 → fabric F-01).
    Wired so MOs against G-01 can release without `bom_id` /
    `routing_id` body args."""
    g1 = products["garments"]["G-01"]
    f1 = products["fabrics"]["F-01"]
    y1 = products["yarns"]["Y-01"]
    pcs = products["uoms"]["PCS"]
    m_uom = products["uoms"]["M"]
    kg_uom = products["uoms"]["KG"]

    wc_by_fam = {wc["process_family"]: wc for wc in work_centres}

    rt_existing = client.get("/api/v1/master/routings").json()
    routing = next((r for r in rt_existing if r["code"] == "RT-G-01"), None)
    if routing is None:
        r = client.post(
            "/api/v1/master/routings",
            json={
                "code": "RT-G-01",
                "name": "Garment 01 default",
                "product_id": g1["product"]["id"],
                "product_variant_id": g1["variant"]["id"],
                "is_default": True,
            },
        )
        r.raise_for_status()
        routing = r.json()

    op_existing = client.get("/api/v1/master/routing-operations").json()
    op_codes = {op["code"]: op for op in op_existing if op["routing_id"] == routing["id"]}
    operations = [
        ("CUT", "Cut", "CUT", 5, "0.05"),
        ("SEW", "Sew", "SEW", 10, "0.20"),
        ("PRESS", "Press", "PRESS", 15, "0.05"),
        ("PACK", "Pack", "PACK", 20, "0.02"),
    ]
    for code, name, family, sequence, run_min_per_uom in operations:
        if code in op_codes:
            continue
        wc = wc_by_fam.get(family)
        if not wc:
            continue
        client.post(
            "/api/v1/master/routing-operations",
            json={
                "routing_id": routing["id"],
                "sequence": sequence,
                "code": code,
                "name": name,
                "work_center_id": wc["id"],
                "process_family": family,
                "run_minutes_per_uom": run_min_per_uom,
            },
        ).raise_for_status()

    bom_existing = client.get("/api/v1/master/boms").json()
    bom = next((b for b in bom_existing if b["code"] == "BOM-G-01"), None)
    if bom is None:
        r = client.post(
            "/api/v1/master/boms",
            json={
                "code": "BOM-G-01",
                "name": "Garment 01 default",
                "product_id": g1["product"]["id"],
                "product_variant_id": g1["variant"]["id"],
                "output_qty": "1",
                "is_default": True,
            },
        )
        r.raise_for_status()
        bom = r.json()

    bl_existing = client.get("/api/v1/master/bom-lines").json()
    bl_for_bom = [b for b in bl_existing if b["bom_id"] == bom["id"]]
    if not bl_for_bom:
        # 1 garment = 1.4 m of fabric
        client.post(
            "/api/v1/master/bom-lines",
            json={
                "bom_id": bom["id"],
                "sequence": 10,
                "component_variant_id": f1["variant"]["id"],
                "qty": "1.4",
                "uom_id": m_uom["id"],
            },
        ).raise_for_status()
    return {"routing": routing, "bom": bom}


def seed_multi_level_bom(client: httpx.Client, products: dict) -> dict:
    """Sub-BOM for fabric F-01 → yarn Y-01 so the Phase B2 multi-level
    explode drawer surfaces a 3-level chain (garment → fabric → yarn)
    rather than a flat list. Idempotent."""
    f1 = products["fabrics"]["F-01"]
    y1 = products["yarns"]["Y-01"]
    kg = products["uoms"]["KG"]

    bom_existing = client.get("/api/v1/master/boms").json()
    sub = next((b for b in bom_existing if b["code"] == "BOM-F-01"), None)
    if sub is None:
        r = client.post(
            "/api/v1/master/boms",
            json={
                "code": "BOM-F-01",
                "name": "Fabric 01 default (yarn → fabric)",
                "product_id": f1["product"]["id"],
                "product_variant_id": f1["variant"]["id"],
                "output_qty": "1",
                "is_default": True,
            },
        )
        r.raise_for_status()
        sub = r.json()

    bl_existing = client.get("/api/v1/master/bom-lines").json()
    if not [b for b in bl_existing if b["bom_id"] == sub["id"]]:
        # 1 m fabric ≈ 0.18 kg yarn
        client.post(
            "/api/v1/master/bom-lines",
            json={
                "bom_id": sub["id"],
                "sequence": 10,
                "component_variant_id": y1["variant"]["id"],
                "qty": "0.18",
                "uom_id": kg["id"],
            },
        ).raise_for_status()
    return {"sub_bom": sub}


def seed_credit_limits(client: httpx.Client, partners: dict) -> None:
    """Patch the first three customers with credit limits + payment
    terms so the Phase 5a.3 confirm-with-credit-exposure flow has
    something to enforce. Idempotent (re-patching is a no-op when
    the values already match)."""
    targets = [
        (0, "500000", 30),    # CUST-01 — small
        (1, "2500000", 45),   # CUST-02 — mid
        (2, "10000000", 60),  # CUST-03 — large
    ]
    for idx, limit, terms in targets:
        cust = partners["customers"][idx]
        if (
            cust.get("credit_limit") is not None
            and Decimal_str(cust["credit_limit"]) == limit
            and cust.get("payment_terms_days") == terms
        ):
            continue
        client.patch(
            f"/api/v1/partners/customers/{cust['id']}",
            json={"credit_limit": limit, "payment_terms_days": terms},
        ).raise_for_status()


def seed_pricing(client: httpx.Client, products: dict, partners: dict) -> dict:
    """One ACTIVE default price list with entries for G-01/F-01/Y-01,
    plus one customer-specific price list with a 5%-discount override
    on G-01 for CUST-01. The Phase 5a.2 ``resolve-price`` engine then
    has both default + customer-specific pricing to demonstrate.
    Idempotent."""
    g1 = products["garments"]["G-01"]
    f1 = products["fabrics"]["F-01"]
    y1 = products["yarns"]["Y-01"]
    cust1 = partners["customers"][0]

    pls_existing = {pl["code"]: pl for pl in client.get("/api/v1/sales/price-lists").json()}

    # Default list — applies to everyone.
    default_pl = pls_existing.get("PL-DEFAULT-2026")
    if default_pl is None:
        r = client.post(
            "/api/v1/sales/price-lists",
            json={
                "code": "PL-DEFAULT-2026",
                "name": "Default price list (FY2026)",
                "currency": "INR",
                "is_default": True,
                "status": "ACTIVE",
                "valid_from": "2026-04-01",
                "notes": "Tenant-wide fallback. Customer-specific lists override.",
            },
        )
        r.raise_for_status()
        default_pl = r.json()

    # Customer-specific list for CUST-01 — overrides default with
    # tier discounts on garment G-01.
    cust_pl = pls_existing.get("PL-CUST-01")
    if cust_pl is None:
        r = client.post(
            "/api/v1/sales/price-lists",
            json={
                "code": "PL-CUST-01",
                "name": "CUST-01 negotiated pricing",
                "customer_id": cust1["id"],
                "currency": "INR",
                "is_default": False,
                "status": "ACTIVE",
                "valid_from": "2026-04-01",
                "notes": "Negotiated with customer 01 — overrides default.",
            },
        )
        r.raise_for_status()
        cust_pl = r.json()

    # Entries — fetch once, dedupe by (price_list, variant, min_qty).
    entries_existing = client.get("/api/v1/sales/price-list-entries").json()

    def _key(e):
        return (e["price_list_id"], e.get("product_variant_id"), str(e.get("min_qty") or "0"))

    have = {_key(e) for e in entries_existing}

    def _add(payload: dict):
        k = (payload["price_list_id"], payload.get("product_variant_id"), str(payload.get("min_qty") or "0"))
        if k in have:
            return
        client.post("/api/v1/sales/price-list-entries", json=payload).raise_for_status()
        have.add(k)

    # Default-list entries: garment / fabric / yarn at list price.
    _add({
        "price_list_id": default_pl["id"],
        "product_variant_id": g1["variant"]["id"],
        "min_qty": "1",
        "unit_price": "650",
    })
    _add({
        "price_list_id": default_pl["id"],
        "product_variant_id": g1["variant"]["id"],
        "min_qty": "500",
        "unit_price": "620",
        "notes": "Bulk tier ≥500 PCS",
    })
    _add({
        "price_list_id": default_pl["id"],
        "product_variant_id": f1["variant"]["id"],
        "min_qty": "1",
        "unit_price": "180",
    })
    _add({
        "price_list_id": default_pl["id"],
        "product_variant_id": y1["variant"]["id"],
        "min_qty": "1",
        "unit_price": "420",
    })

    # CUST-01 override on G-01 — 5% off the default price + a
    # bigger volume discount.
    _add({
        "price_list_id": cust_pl["id"],
        "product_variant_id": g1["variant"]["id"],
        "min_qty": "1",
        "unit_price": "618",
        "discount_pct": "5",
        "notes": "Negotiated unit price for CUST-01.",
    })

    return {"default_pl": default_pl, "cust_pl": cust_pl}


def seed_sales_orders(
    client: httpx.Client,
    products: dict,
    partners: dict,
) -> dict:
    """Two demo sales orders so the /sales page is not empty.

    * SO-DEMO-01 — DRAFT for CUST-01 with two lines. ``unit_price`` is
      omitted on creation so the Phase 5a.2 auto-pricing hook stamps
      the resolved CUST-01-specific price (618) on G-01.
    * SO-DEMO-02 — CUST-02 confirmed via the Phase 5a.3 endpoint.
      Demonstrates credit-limit enforcement (CUST-02 has a 25 lakh
      limit so a small SO confirms cleanly).

    Idempotent on the SO ``number`` field.
    """
    g1 = products["garments"]["G-01"]
    f1 = products["fabrics"]["F-01"]
    pcs = products["uoms"]["PCS"]
    m_uom = products["uoms"]["M"]
    cust1 = partners["customers"][0]
    cust2 = partners["customers"][1]

    existing = {o["number"]: o for o in client.get("/api/v1/sales/orders").json()}

    # ---- SO-DEMO-01 (DRAFT, auto-priced lines) ------------------
    so1 = existing.get("SO-DEMO-01")
    if so1 is None:
        r = client.post(
            "/api/v1/sales/orders",
            json={
                "number": "SO-DEMO-01",
                "customer_id": cust1["id"],
                "currency": "INR",
                "status": "DRAFT",
                "requested_delivery": "2026-06-15",
                "notes": "Draft — pricing engine demo.",
            },
        )
        r.raise_for_status()
        so1 = r.json()
        # Two lines — omit unit_price so the auto-pricing hook fires.
        client.post(
            "/api/v1/sales/order-lines",
            json={
                "sales_order_id": so1["id"],
                "sequence": 10,
                "product_variant_id": g1["variant"]["id"],
                "qty_ordered": "200",
                "uom_id": pcs["id"],
            },
        ).raise_for_status()
        client.post(
            "/api/v1/sales/order-lines",
            json={
                "sales_order_id": so1["id"],
                "sequence": 20,
                "product_variant_id": f1["variant"]["id"],
                "qty_ordered": "500",
                "uom_id": m_uom["id"],
            },
        ).raise_for_status()

    # ---- SO-DEMO-02 (CONFIRMED via Phase 5a.3) ------------------
    so2 = existing.get("SO-DEMO-02")
    if so2 is None:
        r = client.post(
            "/api/v1/sales/orders",
            json={
                "number": "SO-DEMO-02",
                "customer_id": cust2["id"],
                "currency": "INR",
                "status": "DRAFT",
                "requested_delivery": "2026-06-30",
                "notes": "Confirmed — credit-exposure demo.",
            },
        )
        r.raise_for_status()
        so2 = r.json()
        client.post(
            "/api/v1/sales/order-lines",
            json={
                "sales_order_id": so2["id"],
                "sequence": 10,
                "product_variant_id": g1["variant"]["id"],
                "qty_ordered": "100",
                "unit_price": "650",
                "uom_id": pcs["id"],
            },
        ).raise_for_status()
        # Confirm via the Phase 5a.3 endpoint so the credit-exposure
        # check runs. CUST-02's 25 lakh limit easily covers a 65k SO.
        client.post(
            f"/api/v1/sales/orders/{so2['id']}/confirm",
            json={"override_credit": False},
        ).raise_for_status()

    return {"so_draft": so1, "so_confirmed": so2}


def Decimal_str(v) -> str:
    """Helper: normalise a server-returned numeric (str | float | int)
    to a decimal-string for equality comparison."""
    return str(v).rstrip("0").rstrip(".") if "." in str(v) else str(v)


def seed_inventory(
    client: httpx.Client,
    org: dict[str, Any],
    products: dict[str, Any],
    partners: dict[str, list[dict]],
) -> dict[str, Any]:
    """Phase 7 — populate /inventory page demo data.

    * Adds 5 named locations under DEMO-WH (RM-IN, WIP-1, FG-OUT,
      QC-HOLD, DISPATCH) so the location list has substance.
    * Creates 6 lots (3 fabric × supplier batches, 3 yarn × shades);
      one fabric lot is flagged ``is_quarantined`` so the page's
      quarantine tile and badge have something to show.
    * Posts RECEIPT movements for each lot at RM-IN, populating
      ``inventory_balance`` rows so the Balances tab renders qty.

    Idempotent: re-running adds nothing.
    """
    wh = org["wh"]
    f1 = products["fabrics"]["F-01"]
    y1 = products["yarns"]["Y-01"]
    m_uom = products["uoms"]["M"]
    kg_uom = products["uoms"]["KG"]
    supplier1 = partners["suppliers"][0]
    supplier2 = partners["suppliers"][1]

    # ---- Locations -------------------------------------------------
    location_specs = [
        ("RM-IN", "Raw materials inbound", "STAGING"),
        ("WIP-1", "Work in progress · floor 1", "BIN"),
        ("FG-OUT", "Finished goods outbound", "STAGING"),
        ("QC-HOLD", "QC quarantine hold", "QC_HOLD"),
        ("DISPATCH", "Dispatch dock", "DISPATCH"),
    ]
    locations: dict[str, dict] = {}
    for code, name, kind in location_specs:
        loc = _get_or_create(
            client,
            "/inventory/locations",
            code_field="code",
            code=code,
            body={
                "warehouse_id": wh["id"],
                "code": code,
                "name": name,
                "kind": kind,
            },
        )
        locations[code] = loc

    rm_loc = locations["RM-IN"]

    # ---- Lots ------------------------------------------------------
    existing_lots = {l["code"]: l for l in client.get("/api/v1/inventory/lots").json()}

    def _ensure_lot(code: str, body: dict) -> dict:
        if code in existing_lots:
            return existing_lots[code]
        r = client.post("/api/v1/inventory/lots", json=body)
        r.raise_for_status()
        existing_lots[code] = r.json()
        return existing_lots[code]

    lot_specs: list[tuple[str, dict, dict]] = [
        # (lot_code, body, receipt_payload)
        (
            "LOT-F01-A",
            {
                "code": "LOT-F01-A",
                "product_variant_id": f1["variant"]["id"],
                "supplier_id": supplier1["id"],
                "supplier_batch": "S1-2026-0142",
                "shade": "Off-white",
            },
            {"qty_primary": "200", "primary_uom_id": m_uom["id"], "qty_length_m": "200"},
        ),
        (
            "LOT-F01-B",
            {
                "code": "LOT-F01-B",
                "product_variant_id": f1["variant"]["id"],
                "supplier_id": supplier2["id"],
                "supplier_batch": "S2-2026-0078",
                "shade": "Navy",
            },
            {"qty_primary": "150", "primary_uom_id": m_uom["id"], "qty_length_m": "150"},
        ),
        (
            "LOT-F01-Q",
            {
                "code": "LOT-F01-Q",
                "product_variant_id": f1["variant"]["id"],
                "supplier_id": supplier1["id"],
                "supplier_batch": "S1-2026-0143",
                "shade": "Off-white",
                "is_quarantined": True,
            },
            {"qty_primary": "80", "primary_uom_id": m_uom["id"], "qty_length_m": "80"},
        ),
        (
            "LOT-Y01-A",
            {
                "code": "LOT-Y01-A",
                "product_variant_id": y1["variant"]["id"],
                "supplier_id": supplier1["id"],
                "supplier_batch": "Y1-A-2026-001",
                "shade": "Natural",
            },
            {"qty_primary": "60", "primary_uom_id": kg_uom["id"], "qty_weight_kg": "60"},
        ),
        (
            "LOT-Y01-B",
            {
                "code": "LOT-Y01-B",
                "product_variant_id": y1["variant"]["id"],
                "supplier_id": supplier1["id"],
                "supplier_batch": "Y1-B-2026-002",
                "shade": "Natural",
            },
            {"qty_primary": "45", "primary_uom_id": kg_uom["id"], "qty_weight_kg": "45"},
        ),
        (
            "LOT-Y01-DYED",
            {
                "code": "LOT-Y01-DYED",
                "product_variant_id": y1["variant"]["id"],
                "supplier_id": supplier2["id"],
                "supplier_batch": "Y1-DYE-2026-001",
                "shade": "Indigo",
            },
            {"qty_primary": "30", "primary_uom_id": kg_uom["id"], "qty_weight_kg": "30"},
        ),
    ]

    # ---- Lots + RECEIPT movements ---------------------------------
    # Use the existing balances list as our "already-seeded" marker —
    # any (variant, lot, location) tuple that appears means we've
    # already posted the RECEIPT for this lot.
    existing_balances = client.get("/api/v1/inventory/balances").json()
    have_receipt = {
        (b["product_variant_id"], b.get("lot_id"), b["location_id"])
        for b in existing_balances
    }

    posted = 0
    for code, body, receipt in lot_specs:
        lot = _ensure_lot(code, body)
        key = (body["product_variant_id"], lot["id"], rm_loc["id"])
        if key in have_receipt:
            continue
        movement = {
            "kind": "RECEIPT",
            "product_variant_id": body["product_variant_id"],
            "lot_id": lot["id"],
            "location_id": rm_loc["id"],
            **receipt,
            "reference_type": "SEED",
            "reference_id": code,
            "note": f"Demo seed receipt · {code}",
        }
        client.post("/api/v1/inventory/movements", json=movement).raise_for_status()
        posted += 1

    return {
        "locations": locations,
        "lots_total": len(existing_lots),
        "receipts_posted": posted,
    }


def seed_production_orders(client: httpx.Client, products: dict) -> list[dict]:
    """Three demo MOs: one DRAFT, two RELEASED. The release call
    explodes operations from the routing seeded above."""
    g1 = products["garments"]["G-01"]
    pcs = products["uoms"]["PCS"]

    existing = {o["number"]: o for o in client.get("/api/v1/production/orders").json()}
    orders = []
    for i, qty in enumerate([100, 250, 500], start=1):
        number = f"MO-DEMO-{i:02d}"
        if number in existing:
            orders.append(existing[number])
            continue
        r = client.post(
            "/api/v1/production/orders",
            json={
                "number": number,
                "product_variant_id": g1["variant"]["id"],
                "qty_planned": str(qty),
                "uom_id": pcs["id"],
            },
        )
        r.raise_for_status()
        orders.append(r.json())

    # Release the 2nd + 3rd; leave the 1st as DRAFT for the supervisor.
    for o in orders[1:]:
        if o["status"] == "DRAFT":
            client.post(f"/api/v1/production/orders/{o['id']}/release").raise_for_status()
    # Refetch so callers see post-release statuses (the local list
    # captured pre-release state).
    fresh = {o["number"]: o for o in client.get("/api/v1/production/orders").json()}
    return [fresh.get(o["number"], o) for o in orders]


def seed_psm_scenario(
    client: httpx.Client, work_centres: list[dict], orders: list[dict]
) -> dict[str, Any]:
    """A PSM scenario with one machine per CUT/SEW/PRESS/PACK family
    and PROPOSED jobs derived from the released MOs' operations.
    Fires ``/psm/optimize`` so the Planning page lights up on first
    visit."""
    wc_by_fam = {wc["process_family"]: wc for wc in work_centres}

    machines: list[dict] = []
    for fam in ["CUT", "SEW", "PRESS", "PACK"]:
        wc = wc_by_fam.get(fam)
        if not wc:
            continue
        m = _get_or_create(
            client,
            "/planning/psm/machines",
            code_field="code",
            code=f"M-{fam}-1",
            body={
                "code": f"M-{fam}-1",
                "name": f"{fam} machine 1",
                "work_center_id": wc["id"],
                "eligible_process_families": [fam],
                "available_minutes_per_day": "480",
            },
        )
        machines.append(m)
    machine_by_fam = {m["code"].split("-")[1]: m for m in machines}

    scenario = _get_or_create(
        client,
        "/planning/psm/scenarios",
        code_field="code",
        code="SC-DEMO",
        body={"code": "SC-DEMO", "name": "Demo schedule", "status": "DRAFT", "is_main": True},
    )

    # Jobs per released-MO operation. For each op, find the matching
    # machine by process family and stamp it onto eligible_machine_ids.
    existing_jobs = {j["code"]: j for j in client.get("/api/v1/planning/psm/jobs").json()}
    for o in orders:
        if o["status"] == "DRAFT":
            continue
        ops = client.get(f"/api/v1/production/orders/{o['id']}/operations").json()
        for op in ops:
            job_code = f"{o['number']}-{op['sequence']}"
            if job_code in existing_jobs:
                continue
            # ProductionOperation doesn't carry process_family directly
            # (it's on the parent routing_operation); the seed names the
            # routing ops by their family (CUT / SEW / PRESS / PACK), so
            # the op's ``code`` doubles as the family lookup key.
            family = op.get("code") or ""
            machine = machine_by_fam.get(family)
            required_minutes = float(op.get("qty_planned", 0)) * {
                "CUT": 0.05,
                "SEW": 0.20,
                "PRESS": 0.05,
                "PACK": 0.02,
            }.get(family, 0.05)
            client.post(
                "/api/v1/planning/psm/jobs",
                json={
                    "production_order_id": o["id"],
                    "production_operation_id": op["id"],
                    "code": job_code,
                    "process_family": family,
                    "required_minutes": str(round(required_minutes, 2)),
                    "eligible_machine_ids": [machine["id"]] if machine else [],
                    "priority": 100,
                },
            ).raise_for_status()

    # Optimize so the timeline has bars on first paint.
    r = client.post("/api/v1/planning/psm/optimize", json={"scenario_id": scenario["id"]})
    r.raise_for_status()
    optimize_result = r.json()
    return {"scenario": scenario, "machines": machines, "optimize": optimize_result}


def seed_routing_templates(client: httpx.Client) -> dict:
    """Phase 3l.1 — install seven preset routing chains so the visual
    routing editor's "Clone from template" picker has something
    useful on first visit. Templates cover the typical garment +
    fabric chains a textile mill runs.

    Steps are deliberately rich (full SPIN→SHIP for KNITTED-TEE,
    minimal SEW→PACK for SAREE) so users see meaningful variation
    in the picker."""
    TEMPLATES: list[tuple[dict, list[tuple[int, str, str, str, str, bool]]]] = [
        (
            {
                "code": "TPL-KNITTED-TEE",
                "name": "Knitted T-shirt — full chain",
                "garment_type": "TEE",
                "notes": "Yarn → fabric → tee. Covers the canonical SPIN→SHIP run.",
            },
            # (sequence, code, name, process_family, run_min_per_uom, qc_required)
            [
                (10, "SPIN", "Spinning", "SPIN", "0.30", False),
                (20, "KNIT", "Knitting", "KNIT", "0.18", False),
                (30, "DYE", "Dyeing", "DYE", "0.10", False),
                (40, "FINISH", "Finishing", "FINISH", "0.06", False),
                (50, "CUT", "Cutting", "CUT", "0.05", False),
                (60, "SEW", "Sewing", "SEW", "0.20", False),
                (70, "PRESS", "Pressing", "PRESS", "0.05", False),
                (80, "QA", "Quality check", "QC", "0.04", True),
                (90, "PACK", "Packing", "PACK", "0.02", False),
                (100, "SHIP", "Shipping", "SHIP", "0.01", False),
            ],
        ),
        (
            {
                "code": "TPL-WOVEN-SHIRT",
                "name": "Woven shirt",
                "garment_type": "SHIRT",
                "notes": "Woven base; embroidery before press for branded styles.",
            },
            [
                (10, "WEAVE", "Weaving", "WEAVE", "0.20", False),
                (20, "DYE", "Dyeing", "DYE", "0.10", False),
                (30, "PRINT", "Printing", "PRINT", "0.05", False),
                (40, "EMBROID", "Embroidery", "EMBROID", "0.08", False),
                (50, "CUT", "Cutting", "CUT", "0.05", False),
                (60, "SEW", "Sewing", "SEW", "0.25", False),
                (70, "PRESS", "Pressing", "PRESS", "0.05", False),
                (80, "QA", "Quality check", "QC", "0.04", True),
                (90, "PACK", "Packing", "PACK", "0.02", False),
                (100, "SHIP", "Shipping", "SHIP", "0.01", False),
            ],
        ),
        (
            {
                "code": "TPL-DENIM",
                "name": "Denim trouser (with wash)",
                "garment_type": "TROUSER",
                "notes": "Denim chain with a WASH step before press.",
            },
            [
                (10, "WEAVE", "Weaving", "WEAVE", "0.20", False),
                (20, "DYE", "Dyeing (indigo)", "DYE", "0.15", False),
                (30, "CUT", "Cutting", "CUT", "0.05", False),
                (40, "SEW", "Sewing", "SEW", "0.30", False),
                (50, "WASH", "Wash + finish", "WASH", "0.10", False),
                (60, "PRESS", "Pressing", "PRESS", "0.05", False),
                (70, "QA", "Quality check", "QC", "0.04", True),
                (80, "PACK", "Packing", "PACK", "0.02", False),
                (90, "SHIP", "Shipping", "SHIP", "0.01", False),
            ],
        ),
        (
            {
                "code": "TPL-TROUSER-FORMAL",
                "name": "Formal trouser",
                "garment_type": "TROUSER",
                "notes": "Formal trouser, no wash.",
            },
            [
                (10, "WEAVE", "Weaving", "WEAVE", "0.20", False),
                (20, "DYE", "Dyeing", "DYE", "0.10", False),
                (30, "CUT", "Cutting", "CUT", "0.05", False),
                (40, "SEW", "Sewing", "SEW", "0.28", False),
                (50, "PRESS", "Pressing", "PRESS", "0.05", False),
                (60, "QA", "Quality check", "QC", "0.04", True),
                (70, "PACK", "Packing", "PACK", "0.02", False),
                (80, "SHIP", "Shipping", "SHIP", "0.01", False),
            ],
        ),
        (
            {
                "code": "TPL-SAREE",
                "name": "Saree (woven, embroidered)",
                "garment_type": "SAREE",
                "notes": "Woven saree; embroidery + zari often dominate run-time.",
            },
            [
                (10, "WEAVE", "Weaving", "WEAVE", "0.40", False),
                (20, "DYE", "Dyeing", "DYE", "0.15", False),
                (30, "PRINT", "Printing", "PRINT", "0.10", False),
                (40, "EMBROID", "Embroidery", "EMBROID", "0.50", False),
                (50, "PRESS", "Pressing", "PRESS", "0.05", False),
                (60, "QA", "Quality check", "QC", "0.04", True),
                (70, "PACK", "Packing", "PACK", "0.03", False),
                (80, "SHIP", "Shipping", "SHIP", "0.01", False),
            ],
        ),
        (
            {
                "code": "TPL-WOVEN-FABRIC",
                "name": "Woven fabric (intermediate)",
                "garment_type": "FABRIC",
                "notes": "Pure fabric chain — output is fabric, not garment.",
            },
            [
                (10, "SPIN", "Spinning", "SPIN", "0.30", False),
                (20, "WEAVE", "Weaving", "WEAVE", "0.20", False),
                (30, "DYE", "Dyeing", "DYE", "0.10", False),
                (40, "FINISH", "Finishing", "FINISH", "0.06", False),
                (50, "QA", "Quality check", "QC", "0.04", True),
                (60, "PACK", "Packing", "PACK", "0.02", False),
            ],
        ),
        (
            {
                "code": "TPL-KNITTED-FABRIC",
                "name": "Knitted fabric (intermediate)",
                "garment_type": "FABRIC",
                "notes": "Knit base only — used by downstream tee / polo lines.",
            },
            [
                (10, "SPIN", "Spinning", "SPIN", "0.30", False),
                (20, "KNIT", "Knitting", "KNIT", "0.18", False),
                (30, "DYE", "Dyeing", "DYE", "0.10", False),
                (40, "FINISH", "Finishing", "FINISH", "0.06", False),
                (50, "QA", "Quality check", "QC", "0.04", True),
                (60, "PACK", "Packing", "PACK", "0.02", False),
            ],
        ),
    ]

    existing = {t["code"]: t for t in client.get("/api/v1/master/routing-templates").json()}
    created_templates = 0
    created_steps = 0
    for header, steps in TEMPLATES:
        tpl = existing.get(header["code"])
        if tpl is None:
            r = client.post("/api/v1/master/routing-templates", json=header)
            r.raise_for_status()
            tpl = r.json()
            created_templates += 1

        # Check existing steps for the template; only insert missing seqs.
        existing_steps = {
            s["sequence"]: s
            for s in client.get("/api/v1/master/routing-template-steps").json()
            if s["routing_template_id"] == tpl["id"]
        }
        for seq, code, name, family, run_min, qc in steps:
            if seq in existing_steps:
                continue
            client.post(
                "/api/v1/master/routing-template-steps",
                json={
                    "routing_template_id": tpl["id"],
                    "sequence": seq,
                    "code": code,
                    "name": name,
                    "process_family": family,
                    "default_run_minutes_per_uom": run_min,
                    "qc_required": qc,
                },
            ).raise_for_status()
            created_steps += 1
    return {
        "templates_created": created_templates,
        "steps_created": created_steps,
        "templates_total": len(TEMPLATES),
    }


def seed_pcm(client: httpx.Client, work_centres: list[dict]) -> dict:
    """Seed 30 days of capacity buckets for every work-centre, then
    recompute load so the Planning page's heatmap paints on first
    visit. Without this the heatmap renders the empty-state copy
    "No capacity data — seed PCM via /planning/pcm/seed-capacity."
    even though the rest of the Planning surface works.
    """
    from datetime import date

    today = date.today().isoformat()
    seeded = 0
    for wc in work_centres:
        r = client.post(
            "/api/v1/planning/pcm/seed-capacity",
            json={
                "work_center_id": wc["id"],
                "from_date": today,
                "days": 30,
                "available_minutes_per_day": "480",
                "mode": "FINITE",
            },
        )
        r.raise_for_status()
        seeded += r.json()["buckets_created"]

    r = client.post("/api/v1/planning/pcm/recompute-load", json={"days_ahead": 30})
    r.raise_for_status()
    return {"buckets_seeded": seeded, "recompute": r.json()}


def seed_finance(
    client: httpx.Client,
    partners: dict[str, list[dict]],
    org: dict[str, Any],
) -> dict:
    """Phase 4b/4c/4d demo data so the /finance page lights up:

    * **AR**: 3 customer invoices (1 PAID, 1 PARTIALLY_PAID with payment,
      1 POSTED 35-day-late so it lands in D31_60 aging bucket).
    * **AP**: 3 vendor invoices (1 MATCHED+POSTED, 1 ON_HOLD via qty
      over-tolerance against an existing GRN, 1 free-text expense).
    * **GL**: previous month soft-closed; 1 ACTIVE allocation rule
      that re-tags ADMIN cost-center across MKT / EXPORT.

    Idempotent: skips create when the target row exists by number.
    """
    from datetime import date, timedelta

    # First customer / supplier from the partner pool
    cust = partners["customers"][0]
    customer_id = cust["id"]
    supplier_id = partners["suppliers"][0]["id"]
    plant_id = org["plant"]["id"]

    # First product variant for invoice lines (any will do)
    variants = client.get("/api/v1/master/product-variants").json()
    if not variants:
        return {"skipped": "no product variants"}
    variant_id = variants[0]["id"]
    uoms = {u["code"]: u["id"] for u in client.get("/api/v1/base/uoms").json()}
    uom_m = uoms.get("M") or uoms.get("KG") or list(uoms.values())[0]

    today = date.today()
    existing_inv = {
        inv["number"]: inv for inv in client.get("/api/v1/finance/invoices").json()
    }

    # AR INV 1 — PAID (older invoice, fully applied)
    if "INV-DEMO-01" not in existing_inv:
        r = client.post(
            "/api/v1/finance/invoices",
            json={
                "number": "INV-DEMO-01",
                "customer_id": customer_id,
                "plant_id": plant_id,
                "invoice_date": (today - timedelta(days=20)).isoformat(),
                "lines": [
                    {
                        "product_variant_id": variant_id,
                        "qty": "100",
                        "uom_id": uom_m,
                        "unit_price": "120",
                        "tax_rate": "5",
                    }
                ],
            },
        )
        r.raise_for_status()
        inv1 = r.json()
        client.post(f"/api/v1/finance/invoices/{inv1['id']}/post").raise_for_status()
        # Payment fully applied
        r = client.post(
            "/api/v1/finance/payments",
            json={
                "number": "RCT-DEMO-01",
                "customer_id": customer_id,
                "amount": str(inv1["total"]),
                "method": "NEFT",
                "reference": "UTR-RCT-DEMO-01",
                "applications": [
                    {"invoice_id": inv1["id"], "applied_amount": str(inv1["total"])}
                ],
            },
        )
        r.raise_for_status()
        pay1 = r.json()
        client.post(f"/api/v1/finance/payments/{pay1['id']}/post").raise_for_status()

    # AR INV 2 — PARTIALLY_PAID
    if "INV-DEMO-02" not in existing_inv:
        r = client.post(
            "/api/v1/finance/invoices",
            json={
                "number": "INV-DEMO-02",
                "customer_id": customer_id,
                "plant_id": plant_id,
                "invoice_date": (today - timedelta(days=10)).isoformat(),
                "lines": [
                    {
                        "product_variant_id": variant_id,
                        "qty": "50",
                        "uom_id": uom_m,
                        "unit_price": "200",
                        "tax_rate": "5",
                    }
                ],
            },
        )
        r.raise_for_status()
        inv2 = r.json()
        client.post(f"/api/v1/finance/invoices/{inv2['id']}/post").raise_for_status()
        # Half-payment
        r = client.post(
            "/api/v1/finance/payments",
            json={
                "number": "RCT-DEMO-02",
                "customer_id": customer_id,
                "amount": "5000",
                "method": "UPI",
                "reference": "UPI-DEMO-02",
                "applications": [{"invoice_id": inv2["id"], "applied_amount": "5000"}],
            },
        )
        r.raise_for_status()
        pay2 = r.json()
        client.post(f"/api/v1/finance/payments/{pay2['id']}/post").raise_for_status()

    # AR INV 3 — POSTED (overdue) — 35 days old, ages into D31_60
    if "INV-DEMO-03" not in existing_inv:
        r = client.post(
            "/api/v1/finance/invoices",
            json={
                "number": "INV-DEMO-03",
                "customer_id": partners["customers"][1]["id"],
                "plant_id": plant_id,
                "invoice_date": (today - timedelta(days=65)).isoformat(),
                "lines": [
                    {
                        "product_variant_id": variant_id,
                        "qty": "30",
                        "uom_id": uom_m,
                        "unit_price": "300",
                        "tax_rate": "5",
                    }
                ],
            },
        )
        r.raise_for_status()
        inv3 = r.json()
        client.post(f"/api/v1/finance/invoices/{inv3['id']}/post").raise_for_status()

    # ---- AP -----------------------------------------------------------
    existing_vinv = {
        v["number"]: v for v in client.get("/api/v1/finance/vendor-invoices").json()
    }

    # Find an existing PO + GRN line so the 3-way match can run.
    # If none exist (typical for a fresh demo seed), spin up a small
    # PO + line + GRN against the demo supplier so the AP samples
    # have something to match against.
    po_lines = client.get("/api/v1/purchasing/po-lines").json()
    matched_po_line = po_lines[0] if po_lines else None
    if matched_po_line is None:
        po_body = {
            "number": "PO-DEMO-AP",
            "supplier_id": supplier_id,
            "plant_id": plant_id,
            "status": "CONFIRMED",
            "currency": "INR",
            "total_amount": "30000",
        }
        existing_po = next(
            (p for p in client.get("/api/v1/purchasing/purchase-orders").json()
             if p["number"] == po_body["number"]),
            None,
        )
        po = existing_po or client.post(
            "/api/v1/purchasing/purchase-orders", json=po_body
        ).json()
        # Locate first inventory location for GRN
        locations = client.get("/api/v1/inventory/locations").json()
        loc = locations[0] if locations else None
        po_line_resp = client.post(
            "/api/v1/purchasing/po-lines",
            json={
                "purchase_order_id": po["id"],
                "sequence": 1,
                "product_variant_id": variant_id,
                "qty_ordered": "100",
                "uom_id": uom_m,
                "unit_price": "300",
                "line_total": "30000",
            },
        )
        if po_line_resp.status_code < 400:
            matched_po_line = po_line_resp.json()
        else:
            # Already exists from a prior seed run; refetch.
            existing_lines = client.get("/api/v1/purchasing/po-lines").json()
            matched_po_line = next(
                (pl for pl in existing_lines if pl["purchase_order_id"] == po["id"]),
                None,
            )
        # Add a GRN that receives the qty (so 3-way match has a
        # ``received`` baseline).
        if matched_po_line and loc:
            grn_body = {
                "number": "GRN-DEMO-AP",
                "purchase_order_id": po["id"],
                "supplier_id": supplier_id,
                "received_at_location_id": loc["id"],
                "status": "DRAFT",
            }
            existing_grn = next(
                (g for g in client.get("/api/v1/purchasing/grns").json()
                 if g["number"] == grn_body["number"]),
                None,
            )
            grn = existing_grn or client.post(
                "/api/v1/purchasing/grns", json=grn_body
            ).json()
            existing_grn_lines = client.get("/api/v1/purchasing/grn-lines").json()
            if not any(gl["grn_id"] == grn["id"] for gl in existing_grn_lines):
                client.post(
                    "/api/v1/purchasing/grn-lines",
                    json={
                        "grn_id": grn["id"],
                        "sequence": 1,
                        "po_line_id": matched_po_line["id"],
                        "product_variant_id": variant_id,
                        "qty_primary": "100",
                        "primary_uom_id": uom_m,
                    },
                )
            if grn["status"] == "DRAFT":
                client.post(f"/api/v1/purchasing/grns/{grn['id']}/post")
            # Refresh the po_line so qty_received shows
            matched_po_line = next(
                (pl for pl in client.get("/api/v1/purchasing/po-lines").json()
                 if pl["id"] == matched_po_line["id"]),
                matched_po_line,
            )

    # AP VINV 1 — MATCHED + POSTED (against the demo PO line if any)
    if "VINV-DEMO-01" not in existing_vinv and matched_po_line:
        body = {
            "number": "VINV-DEMO-01",
            "supplier_id": supplier_id,
            "purchase_order_id": matched_po_line.get("purchase_order_id"),
            "invoice_date": (today - timedelta(days=5)).isoformat(),
            "lines": [
                {
                    "po_line_id": matched_po_line["id"],
                    "product_variant_id": matched_po_line["product_variant_id"],
                    "qty": str(matched_po_line["qty_received"] or matched_po_line["qty_ordered"]),
                    "uom_id": matched_po_line["uom_id"],
                    "unit_price": str(matched_po_line["unit_price"]),
                    "tax_rate": "5",
                }
            ],
        }
        r = client.post("/api/v1/finance/vendor-invoices", json=body)
        r.raise_for_status()
        vinv1 = r.json()
        if vinv1["status"] == "MATCHED":
            client.post(f"/api/v1/finance/vendor-invoices/{vinv1['id']}/post").raise_for_status()

    # AP VINV 2 — ON_HOLD: qty 200% of received against same PO line
    if "VINV-DEMO-02" not in existing_vinv and matched_po_line:
        rec = float(matched_po_line["qty_received"] or matched_po_line["qty_ordered"] or 1)
        if rec > 0:
            r = client.post(
                "/api/v1/finance/vendor-invoices",
                json={
                    "number": "VINV-DEMO-02",
                    "supplier_id": supplier_id,
                    "purchase_order_id": matched_po_line.get("purchase_order_id"),
                    "invoice_date": (today - timedelta(days=2)).isoformat(),
                    "lines": [
                        {
                            "po_line_id": matched_po_line["id"],
                            "product_variant_id": matched_po_line["product_variant_id"],
                            "qty": str(rec * 2),  # 100% over → ON_HOLD
                            "uom_id": matched_po_line["uom_id"],
                            "unit_price": str(matched_po_line["unit_price"]),
                            "tax_rate": "5",
                        }
                    ],
                },
            )
            # 201 expected; status will be ON_HOLD
            if r.status_code < 400:
                pass

    # AP VINV 3 — Free-text expense (DRAFT)
    if "VINV-DEMO-03" not in existing_vinv:
        client.post(
            "/api/v1/finance/vendor-invoices",
            json={
                "number": "VINV-DEMO-03",
                "supplier_id": partners["suppliers"][1]["id"],
                "invoice_date": today.isoformat(),
                "lines": [
                    {
                        "description": "Electricity bill — March",
                        "qty": "1",
                        "unit_price": "12500",
                        "tax_rate": "0",
                    }
                ],
            },
        )

    # ---- GL: soft-close last month + active allocation rule ----------
    last_month = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    client.post(
        "/api/v1/finance/posting-periods/soft-close",
        json={"year_month": last_month, "notes": "Soft close for management close"},
    )
    existing_rules = {r["code"]: r for r in client.get("/api/v1/finance/allocation-rules").json()}
    if "ALC-DEMO-RENT" not in existing_rules:
        client.post(
            "/api/v1/finance/allocation-rules",
            json={
                "code": "ALC-DEMO-RENT",
                "name": "Re-tag ADMIN rent across MKT/EXPORT",
                "description": "Demo allocation: 60% to MKT, 40% to EXPORT.",
                "source_account_tag": "AR",
                "source_filter_tags": {"cost_center": "ADMIN"},
                "target_account_tag": "AR",
                "targets": [
                    {"weight": "60", "tags": {"cost_center": "MKT"}},
                    {"weight": "40", "tags": {"cost_center": "EXPORT"}},
                ],
                "priority": 100,
                "status": "ACTIVE",
            },
        )

    return {"ok": True}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--code", default="DEMO")
    parser.add_argument("--email", default="admin@demo.local")
    parser.add_argument("--password", default="demo-admin-pass")
    args = parser.parse_args(argv)

    client = _login(args.base_url, args.code, args.email, args.password)

    print("=> org / plants / work-centres")
    org = seed_org(client)
    print(f"   plant {org['plant']['code']} · {len(org['work_centres'])} work centres")

    print("=> partners")
    partners = seed_partners(client)
    print(f"   customers {len(partners['customers'])} · suppliers {len(partners['suppliers'])}")

    print("=> products + variants")
    products = seed_products(client)
    print(
        f"   yarns {len(products['yarns'])} · fabrics {len(products['fabrics'])} "
        f"· garments {len(products['garments'])}"
    )

    print("=> style + axes + variants (matrix explode)")
    style = seed_style(client, partners, products)
    explode = style["explode"]
    print(
        f"   STY-DEMO-01 → {explode.get('created_variants', 0)} new variants, "
        f"{explode.get('created_skus', 0)} new SKUs"
    )

    print("=> routing templates (preset chains: TEE / SHIRT / DENIM / SAREE / fabrics)")
    tpls = seed_routing_templates(client)
    print(
        f"   {tpls['templates_total']} templates · "
        f"{tpls['templates_created']} new · "
        f"{tpls['steps_created']} new steps"
    )

    print("=> routing + BOM on G-01")
    rt = seed_routing_and_bom(client, products, org["work_centres"])
    print(f"   routing {rt['routing']['code']} · BOM {rt['bom']['code']}")

    print("=> sub-BOM on F-01 (multi-level explode demo)")
    sub = seed_multi_level_bom(client, products)
    print(f"   sub-BOM {sub['sub_bom']['code']} · 1 m fabric ≈ 0.18 kg yarn")

    print("=> credit limits (Phase 5a.3)")
    seed_credit_limits(client, partners)
    print("   CUST-01 ₹5L · CUST-02 ₹25L · CUST-03 ₹1Cr")

    print("=> price lists (Phase 5a.2)")
    pricing = seed_pricing(client, products, partners)
    print(
        f"   default {pricing['default_pl']['code']} · "
        f"customer-specific {pricing['cust_pl']['code']}"
    )

    print("=> sales orders (Phase 5a.1 + auto-pricing + confirm)")
    sales = seed_sales_orders(client, products, partners)
    print(
        f"   {sales['so_draft']['number']} (DRAFT) · "
        f"{sales['so_confirmed']['number']} (CONFIRMED)"
    )

    print("=> inventory (Phase 7 — locations + lots + RECEIPT balances)")
    inv = seed_inventory(client, org, products, partners)
    print(
        f"   locations {len(inv['locations']) + 1} · lots {inv['lots_total']} · "
        f"receipts posted {inv['receipts_posted']}"
    )

    print("=> production orders")
    orders = seed_production_orders(client, products)
    print(f"   {len(orders)} MOs (1 DRAFT, {sum(1 for o in orders if o['status'] == 'RELEASED')} RELEASED)")

    print("=> PSM scenario + machines + jobs + optimize")
    psm = seed_psm_scenario(client, org["work_centres"], orders)
    print(
        f"   scenario {psm['scenario']['code']} · "
        f"{len(psm['machines'])} machines · "
        f"{psm['optimize'].get('assignments_created', 0)} assignments"
    )

    print("=> PCM capacity buckets + recompute load")
    pcm = seed_pcm(client, org["work_centres"])
    print(
        f"   {pcm['buckets_seeded']} buckets seeded · "
        f"recompute touched {pcm['recompute']['work_centers_touched']} WCs, "
        f"updated {pcm['recompute']['buckets_updated']} buckets"
    )

    print("=> finance: AR invoices + payments, AP w/ ON_HOLD, periods, allocation rule")
    seed_finance(client, partners, org)
    print("   3 customer invoices · 3 vendor invoices · 1 soft-closed period · 1 allocation rule")

    print("\n✅ Demo seed complete. Open http://localhost:5173 and sign in as admin@demo.local.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
