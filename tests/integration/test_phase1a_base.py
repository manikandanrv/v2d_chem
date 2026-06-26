from decimal import Decimal


def test_textile_uoms_seeded_for_new_tenant(authed):
    r = authed.get("/api/v1/base/uoms")
    assert r.status_code == 200
    codes = {u["code"] for u in r.json()}
    for must in ("KG", "G", "M", "YD", "PCS", "ROLL", "CONE", "PALLET", "HR"):
        assert must in codes


def test_create_org_unit_plant_warehouse_workcenter(authed):
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "ACME", "name": "ACME Group", "kind": "COMPANY"},
    )
    assert r.status_code == 201, r.text
    org = r.json()

    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "P1", "name": "Plant 1", "org_unit_id": org["id"], "timezone": "Asia/Kolkata"},
    )
    assert r.status_code == 201
    plant = r.json()

    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "WH-RM", "name": "Raw materials"},
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/base/work-centers",
        json={
            "plant_id": plant["id"],
            "code": "DYE-01",
            "name": "Dye House 1",
            "process_family": "DYEING",
            "capacity_per_hour": "200",
            "capacity_uom": "KG",
        },
    )
    assert r.status_code == 201


def test_duplicate_code_returns_409(authed):
    body = {"code": "DUP", "name": "X", "kind": "COMPANY"}
    r1 = authed.post("/api/v1/base/org-units", json=body)
    assert r1.status_code == 201
    r2 = authed.post("/api/v1/base/org-units", json=body)
    assert r2.status_code == 409


def test_partners_crud(authed):
    r = authed.post(
        "/api/v1/partners/customers",
        json={
            "code": "CUS-001",
            "name": "Buyer A",
            "credit_limit": "1000000.00",
            "payment_terms_days": 60,
            "incoterm": "FOB",
        },
    )
    assert r.status_code == 201
    cid = r.json()["id"]

    r = authed.get(f"/api/v1/partners/customers/{cid}")
    assert r.status_code == 200
    assert Decimal(r.json()["credit_limit"]) == Decimal("1000000.00")

    r = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": "SUP-001", "name": "Yarn Mills", "is_subcontractor": False},
    )
    assert r.status_code == 201


def test_unauthenticated_is_401(client):
    r = client.get("/api/v1/base/plants")
    assert r.status_code == 401
