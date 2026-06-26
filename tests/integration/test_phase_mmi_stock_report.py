"""Daily stock report — movement list + opening/closing balances + xlsx."""

from __future__ import annotations

import uuid
from decimal import Decimal


def _setup(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    if "KG" not in uoms:
        uoms["KG"] = authed.post("/api/v1/base/uoms", json={
            "code": "KG", "name": "Kilogram", "dimension": "MASS", "is_base": True}).json()["id"]
    org = authed.post("/api/v1/base/org-units", json={
        "code": f"O-{uuid.uuid4().hex[:5]}", "name": "K", "kind": "COMPANY"}).json()
    plant = authed.post("/api/v1/base/plants", json={
        "code": f"P-{uuid.uuid4().hex[:5]}", "name": "K", "org_unit_id": org["id"]}).json()
    wh = authed.post("/api/v1/base/warehouses", json={
        "plant_id": plant["id"], "code": f"W-{uuid.uuid4().hex[:5]}", "name": "W"}).json()
    store = authed.post("/api/v1/inventory/locations", json={
        "warehouse_id": wh["id"], "code": "RPT-STORE", "name": "Store", "kind": "BIN"}).json()
    prod = authed.post("/api/v1/master/products", json={
        "code": f"RICE-{uuid.uuid4().hex[:5]}", "name": "Report Rice",
        "type": "RAW", "base_uom_id": uoms["KG"]}).json()
    variant = authed.post("/api/v1/master/product-variants", json={
        "product_id": prod["id"], "code": "RPT-RICE-V1", "name": "Report Rice",
        "base_uom_id": uoms["KG"]}).json()
    return uoms, store, variant


def test_daily_stock_report_balances_and_movements(authed):
    uoms, store, variant = _setup(authed)
    # Receive 100 KG, then issue 30 KG (same day).
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT", "product_variant_id": variant["id"], "location_id": store["id"],
        "qty_primary": "100", "primary_uom_id": uoms["KG"], "unit_cost": "1"})
    authed.post("/api/v1/inventory/movements", json={
        "kind": "ISSUE", "product_variant_id": variant["id"], "location_id": store["id"],
        "qty_primary": "30", "primary_uom_id": uoms["KG"]})

    r = authed.get("/api/v1/inventory/reports/daily-stock")
    assert r.status_code == 200, r.text
    body = r.json()
    bal = next(b for b in body["balances"] if b["variant_code"] == "RPT-RICE-V1")
    assert Decimal(bal["opening"]) == Decimal("0")
    assert Decimal(bal["receipts"]) == Decimal("100")
    assert Decimal(bal["issues"]) == Decimal("30")
    assert Decimal(bal["closing"]) == Decimal("70")
    assert bal["uom_code"] == "KG"

    ours = [m for m in body["movements"] if m["variant_code"] == "RPT-RICE-V1"]
    kinds = [m["kind"] for m in ours]
    assert "RECEIPT" in kinds and "ISSUE" in kinds
    # Movement times are emitted in IST (GMT+05:30), not UTC.
    assert ours[0]["time"].endswith("+05:30")
    # Each movement records who performed it (the logged-in user).
    assert all(m["by"] for m in ours), ours


def test_daily_stock_report_xlsx_download(authed):
    uoms, store, variant = _setup(authed)
    authed.post("/api/v1/inventory/movements", json={
        "kind": "RECEIPT", "product_variant_id": variant["id"], "location_id": store["id"],
        "qty_primary": "50", "primary_uom_id": uoms["KG"], "unit_cost": "1"})

    r = authed.get("/api/v1/inventory/reports/daily-stock.xlsx")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert "attachment" in r.headers.get("content-disposition", "")
    body = r.content
    assert body[:2] == b"PK"  # xlsx is a zip archive

    # Sheets are present + readable.
    import io, openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(body))
    assert wb.sheetnames == ["Daily Stock Movement", "Daily Stock Balance"]


def test_daily_stock_report_bad_date(authed):
    r = authed.get("/api/v1/inventory/reports/daily-stock", params={"date": "19-06-2026"})
    assert r.status_code == 400
