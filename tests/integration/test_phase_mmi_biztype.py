"""Phase MMI-BIZTYPE — business/enterprise-type verticalization.

Covers:

  * ``bootstrap(business_types=…)`` seeds only the chosen verticals'
    item categories (+ always ``common``); open mode seeds nothing
    (legacy behaviour preserved).
  * Platform ``POST /platform/tenants`` accepts ``business_types``,
    normalizes + persists them on ``tenant.settings``, and seeds the
    matching categories. ``PATCH`` re-sets them additively.
  * ``POST /auth/token`` echoes the tenant's ``business_types``.
  * ``GET /master/business-types`` catalog + the tenant's selection.
  * The new vertical enum values (DISH product, COOKING recipe) are
    usable.
  * ``GET /master/products?domain=`` filters by the linked category's
    ``industry_domain`` (untagged products count as ``common``).
"""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text

from app.config import get_settings
from scripts.bootstrap import bootstrap


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _attach_platform_super_admin(authed) -> None:
    s = get_settings()
    eng = create_engine(s.database_url_test, future=True)
    with eng.begin() as c:
        c.execute(text(f"SELECT set_config('app.tenant_id', '{authed.tenant_id}', true)"))
        c.execute(text("""
            DELETE FROM core.user_role
            WHERE user_id = :uid AND role_id IN (
                SELECT id FROM core.role WHERE tenant_id = :tid
                  AND code IN ('TENANT_ADMIN','ADMIN','TENANT_SECURITY_ADMIN')
            )
        """), {"uid": authed.user_id, "tid": authed.tenant_id})
        c.execute(text("""
            INSERT INTO core.user_role (id, tenant_id, user_id, role_id)
            SELECT gen_random_uuid(), :tid, :uid, r.id FROM core.role r
            WHERE r.tenant_id = :tid AND r.code = 'PLATFORM_SUPER_ADMIN'
            ON CONFLICT (user_id, role_id) DO NOTHING
        """), {"tid": authed.tenant_id, "uid": authed.user_id})


def _cats(authed) -> dict[str, str]:
    """code -> industry_domain for the tenant's item categories."""
    rows = authed.get("/api/v1/inventory/item-categories").json()
    return {r["code"]: r["industry_domain"] for r in rows}


# ---------------------------------------------------------------------------
# bootstrap() seeding
# ---------------------------------------------------------------------------


def test_bootstrap_textile_seeds_textile_and_common_only(client, reset_db):
    code = f"BT{uuid.uuid4().hex[:6].upper()}"
    email = f"a{uuid.uuid4().hex[:6]}@bt.local"
    bootstrap(code=code, name="Textile Co", admin_email=email,
              admin_password="pw-12345", business_types=["textile"])
    tok = client.post("/api/v1/auth/token", json={
        "tenant_code": code, "email": email, "password": "pw-12345",
    }).json()
    assert sorted(tok["business_types"]) == ["textile"]

    rows = client.get(
        "/api/v1/inventory/item-categories",
        headers={"Authorization": f"Bearer {tok['access_token']}"},
    ).json()
    by_dom: dict[str, int] = {}
    for r in rows:
        by_dom[r["industry_domain"]] = by_dom.get(r["industry_domain"], 0) + 1
    assert by_dom.get("textile", 0) >= 5
    assert by_dom.get("common", 0) >= 3
    assert "kitchen" not in by_dom
    assert "fishnet" not in by_dom


def test_bootstrap_open_mode_seeds_nothing(client, reset_db):
    code = f"BT{uuid.uuid4().hex[:6].upper()}"
    email = f"a{uuid.uuid4().hex[:6]}@bt.local"
    bootstrap(code=code, name="Open Co", admin_email=email,
              admin_password="pw-12345")  # no business_types
    tok = client.post("/api/v1/auth/token", json={
        "tenant_code": code, "email": email, "password": "pw-12345",
    }).json()
    assert tok["business_types"] == []
    rows = client.get(
        "/api/v1/inventory/item-categories",
        headers={"Authorization": f"Bearer {tok['access_token']}"},
    ).json()
    # Open-mode: no categories pre-seeded (legacy behaviour intact).
    assert rows == []


def test_bootstrap_multi_type_union(client, reset_db):
    code = f"BT{uuid.uuid4().hex[:6].upper()}"
    email = f"a{uuid.uuid4().hex[:6]}@bt.local"
    bootstrap(code=code, name="Combo Co", admin_email=email,
              admin_password="pw-12345",
              business_types=["textile", "kitchen", "bogus"])
    tok = client.post("/api/v1/auth/token", json={
        "tenant_code": code, "email": email, "password": "pw-12345",
    }).json()
    # 'bogus' is dropped by normalization.
    assert sorted(tok["business_types"]) == ["kitchen", "textile"]
    rows = client.get(
        "/api/v1/inventory/item-categories",
        headers={"Authorization": f"Bearer {tok['access_token']}"},
    ).json()
    doms = {r["industry_domain"] for r in rows}
    assert doms == {"textile", "kitchen", "common"}


# ---------------------------------------------------------------------------
# Platform API
# ---------------------------------------------------------------------------


def test_platform_create_tenant_with_business_types(authed):
    _attach_platform_super_admin(authed)
    code = f"PLT{uuid.uuid4().hex[:6].upper()}"
    r = authed.post("/api/v1/platform/tenants", json={
        "code": code, "name": "Fishnet Plant",
        "business_types": ["fishnet", "FISHNET", "nope"],
    })
    assert r.status_code == 201, r.text
    body = r.json()
    # De-duped + normalized + unknown dropped.
    assert body["settings"]["business_types"] == ["fishnet"]


def test_platform_patch_resets_business_types(authed):
    _attach_platform_super_admin(authed)
    code = f"PLT{uuid.uuid4().hex[:6].upper()}"
    new = authed.post("/api/v1/platform/tenants", json={
        "code": code, "name": "Grows Co", "business_types": ["textile"],
    }).json()
    r = authed.patch(f"/api/v1/platform/tenants/{new['id']}", json={
        "business_types": ["textile", "kitchen"],
    })
    assert r.status_code == 200, r.text
    assert sorted(r.json()["settings"]["business_types"]) == ["kitchen", "textile"]


# ---------------------------------------------------------------------------
# Catalog endpoint
# ---------------------------------------------------------------------------


def test_business_types_catalog(authed):
    r = authed.get("/api/v1/master/business-types")
    assert r.status_code == 200, r.text
    body = r.json()
    codes = {o["code"] for o in body["selectable"]}
    # V2D-CHM adds the "chemical" vertical alongside the original three.
    assert codes == {"textile", "fishnet", "kitchen", "chemical"}
    assert "common" in body["domains"]
    # The conftest tenant is open-mode.
    assert body["open_mode"] is True
    assert body["tenant_business_types"] == []


# ---------------------------------------------------------------------------
# New vertical enum values
# ---------------------------------------------------------------------------


def test_kitchen_enum_values_usable(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    # DISH product (new product_type label).
    p = authed.post("/api/v1/master/products", json={
        "code": f"DISH-{uuid.uuid4().hex[:5]}", "name": "Chicken Biryani",
        "type": "DISH", "base_uom_id": uoms["PCS"],
    })
    assert p.status_code == 201, p.text
    assert p.json()["type"] == "DISH"
    # COOKING recipe (new recipe_kind label).
    rc = authed.post("/api/v1/master/recipes", json={
        "code": f"CK-{uuid.uuid4().hex[:5]}", "name": "Biryani SOP",
        "kind": "COOKING",
    })
    assert rc.status_code == 201, rc.text
    assert rc.json()["kind"] == "COOKING"


def test_fishnet_enum_values_usable(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    for t in ("TWINE", "NETTING", "ROPE"):
        r = authed.post("/api/v1/master/products", json={
            "code": f"{t}-{uuid.uuid4().hex[:5]}", "name": t.title(),
            "type": t, "base_uom_id": uoms["KG"],
        })
        assert r.status_code == 201, r.text
        assert r.json()["type"] == t


# ---------------------------------------------------------------------------
# Product ?domain= filter (derive domain from linked category)
# ---------------------------------------------------------------------------


def test_product_domain_filter(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}

    tex_cat = authed.post("/api/v1/inventory/item-categories", json={
        "code": f"TX{uuid.uuid4().hex[:5]}", "name": "Yarn",
        "industry_domain": "textile",
    }).json()
    kit_cat = authed.post("/api/v1/inventory/item-categories", json={
        "code": f"KT{uuid.uuid4().hex[:5]}", "name": "Produce",
        "industry_domain": "kitchen",
    }).json()

    tex_p = authed.post("/api/v1/master/products", json={
        "code": f"YRN-{uuid.uuid4().hex[:5]}", "name": "Cotton Yarn",
        "type": "YARN", "base_uom_id": uoms["KG"],
        "category_id": tex_cat["id"],
    }).json()
    kit_p = authed.post("/api/v1/master/products", json={
        "code": f"VEG-{uuid.uuid4().hex[:5]}", "name": "Tomato",
        "type": "INGREDIENT", "base_uom_id": uoms["KG"],
        "category_id": kit_cat["id"],
    }).json()
    # Untagged (no category) — counts as 'common'.
    com_p = authed.post("/api/v1/master/products", json={
        "code": f"GEN-{uuid.uuid4().hex[:5]}", "name": "Cleaning Rag",
        "type": "RAW", "base_uom_id": uoms["KG"],
    }).json()

    def ids(domain: str) -> set[str]:
        rows = authed.get(f"/api/v1/master/products?domain={domain}").json()
        return {p["id"] for p in rows}

    tex_ids = ids("textile")
    assert tex_p["id"] in tex_ids
    assert kit_p["id"] not in tex_ids
    assert com_p["id"] not in tex_ids

    kit_ids = ids("kitchen")
    assert kit_p["id"] in kit_ids
    assert tex_p["id"] not in kit_ids

    # 'common' includes untagged products.
    com_ids = ids("common")
    assert com_p["id"] in com_ids
    assert tex_p["id"] not in com_ids

    # Multi-domain union.
    multi = ids("textile,kitchen")
    assert {tex_p["id"], kit_p["id"]}.issubset(multi)
    assert com_p["id"] not in multi

    # No filter → everything.
    allrows = {p["id"] for p in authed.get("/api/v1/master/products").json()}
    assert {tex_p["id"], kit_p["id"], com_p["id"]}.issubset(allrows)


def test_bootstrap_with_demo_catalog_seeds_kitchen(client, reset_db):
    """Bootstrap with business_types=['kitchen'] + demo_catalogs=
    ['south_indian'] should land items + BoMs + COOKING recipes."""
    code = f"BT{uuid.uuid4().hex[:6].upper()}"
    email = f"a{uuid.uuid4().hex[:6]}@bt.local"
    bootstrap(
        code=code, name="Kitchen Demo", admin_email=email,
        admin_password="pw-12345",
        business_types=["kitchen"],
        demo_catalogs=["south_indian"],
    )
    tok = client.post("/api/v1/auth/token", json={
        "tenant_code": code, "email": email, "password": "pw-12345",
    }).json()
    H = {"Authorization": f"Bearer {tok['access_token']}"}

    # Items: at least the headline dishes + the staple ingredients.
    prods = client.get("/api/v1/master/products", headers=H).json()
    codes = {p["code"] for p in prods}
    for must in ("DISH_IDLI", "DISH_DOSA_GHEE", "DISH_LUNCH_MEALS",
                 "IDLI_RICE", "URAD_DAL", "TOOR_DAL", "COCONUT_WHOLE"):
        assert must in codes, f"missing {must}"

    # BoMs + recipes
    boms = client.get("/api/v1/master/boms", headers=H).json()
    assert any(b["code"] == "BOM_IDLI_100" for b in boms)
    recipes = client.get("/api/v1/master/recipes", headers=H).json()
    assert any(r["code"] == "RCP_IDLI" and r["kind"] == "COOKING" for r in recipes)


def test_platform_create_tenant_with_demo_catalogs(authed):
    """The platform API path mirrors bootstrap()."""
    _attach_platform_super_admin(authed)
    code = f"PLT{uuid.uuid4().hex[:6].upper()}"
    r = authed.post("/api/v1/platform/tenants", json={
        "code": code, "name": "Kitchen Co",
        "business_types": ["kitchen"],
        "demo_catalogs": ["south_indian"],
    })
    assert r.status_code == 201, r.text

    # We don't have credentials for the new tenant, but we can verify
    # the catalogue ran by querying the DB directly through the same
    # auth principal's platform scope: the seeder is idempotent, so
    # re-running via the seed endpoint reports 0 created.
    new_tid = r.json()["id"]
    r2 = authed.post(
        f"/api/v1/platform/tenants/{new_tid}/seed-demo-catalog",
        json={"catalog": "south_indian"},
    )
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["catalog"] == "south_indian"
    assert body["result"]["boms_created_this_run"] == 0


def test_platform_create_rejects_unknown_demo_catalog(authed):
    _attach_platform_super_admin(authed)
    r = authed.post("/api/v1/platform/tenants", json={
        "code": f"PLT{uuid.uuid4().hex[:6].upper()}", "name": "X",
        "business_types": ["kitchen"],
        "demo_catalogs": ["north_indian"],  # not registered
    })
    assert r.status_code == 400, r.text
    assert "demo_catalogs" in r.json()["detail"]


def test_seed_demo_catalog_endpoint_is_idempotent(authed):
    _attach_platform_super_admin(authed)
    # Provision an existing tenant without the demo data first.
    code = f"PLT{uuid.uuid4().hex[:6].upper()}"
    new = authed.post("/api/v1/platform/tenants", json={
        "code": code, "name": "Later Kitchen",
        "business_types": ["kitchen"],
    }).json()

    # First run lands the catalogue.
    r1 = authed.post(
        f"/api/v1/platform/tenants/{new['id']}/seed-demo-catalog",
        json={"catalog": "south_indian"},
    ).json()
    assert r1["result"]["boms_created_this_run"] == 6

    # Second run is a no-op.
    r2 = authed.post(
        f"/api/v1/platform/tenants/{new['id']}/seed-demo-catalog",
        json={"catalog": "south_indian"},
    ).json()
    assert r2["result"]["boms_created_this_run"] == 0
    assert r2["result"]["recipes_created_this_run"] == 0


def test_seed_demo_catalog_unknown_400(authed):
    _attach_platform_super_admin(authed)
    new = authed.post("/api/v1/platform/tenants", json={
        "code": f"PLT{uuid.uuid4().hex[:6].upper()}", "name": "Foo",
    }).json()
    r = authed.post(
        f"/api/v1/platform/tenants/{new['id']}/seed-demo-catalog",
        json={"catalog": "swahili"},
    )
    assert r.status_code == 400, r.text


def test_list_demo_catalogs(authed):
    _attach_platform_super_admin(authed)
    r = authed.get("/api/v1/platform/demo-catalogs")
    assert r.status_code == 200, r.text
    body = r.json()
    names = {c["name"] for c in body["catalogs"]}
    assert "south_indian" in names


def test_product_category_id_round_trips(authed):
    uoms = {u["code"]: u["id"] for u in authed.get("/api/v1/base/uoms").json()}
    cat = authed.post("/api/v1/inventory/item-categories", json={
        "code": f"FN{uuid.uuid4().hex[:5]}", "name": "Netting",
        "industry_domain": "fishnet",
    }).json()
    p = authed.post("/api/v1/master/products", json={
        "code": f"NET-{uuid.uuid4().hex[:5]}", "name": "HDPE Net",
        "type": "NETTING", "base_uom_id": uoms["KG"],
        "category_id": cat["id"],
    })
    assert p.status_code == 201, p.text
    assert p.json()["category_id"] == cat["id"]
    got = authed.get(f"/api/v1/master/products/{p.json()['id']}").json()
    assert got["category_id"] == cat["id"]
