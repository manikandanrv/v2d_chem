"""Phase 1b integration tests: Product & PDM (minimal).

Builds a small textile product family:
  Product family: KNIT-FAB
  Variant       : KNIT-FAB-180-WHT (180 GSM, white)
  Attribute     : SHADE (ENUM: WHT/BLU/RED) and GSM (NUMBER)
  Routing(s)    : default ROUTE-DEF, shade-specific ROUTE-WHT
  BOM(s)        : default BOM-DEF, shade-specific BOM-WHT

Tests resolver picks the right one based on attribute values and selectors.
"""

from __future__ import annotations


def _kg_uom_id(authed) -> str:
    r = authed.get("/api/v1/base/uoms")
    assert r.status_code == 200
    return next(u["id"] for u in r.json() if u["code"] == "KG")


def _m_uom_id(authed) -> str:
    r = authed.get("/api/v1/base/uoms")
    return next(u["id"] for u in r.json() if u["code"] == "M")


def test_create_product_with_variants_and_resolve_routing_bom(authed):
    kg = _kg_uom_id(authed)
    m = _m_uom_id(authed)

    # Product family
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "KNIT-FAB", "name": "Knitted Fabric", "type": "FABRIC", "base_uom_id": m},
    )
    assert r.status_code == 201, r.text
    product = r.json()

    # Yarn product (component)
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "YARN-30S", "name": "30s Combed Yarn", "type": "YARN", "base_uom_id": kg},
    )
    assert r.status_code == 201
    yarn = r.json()

    # Yarn variant
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": yarn["id"],
            "code": "YARN-30S-NAT",
            "name": "30s natural",
            "base_uom_id": kg,
            "weight_uom_id": kg,
        },
    )
    assert r.status_code == 201
    yarn_v = r.json()

    # Attributes for the fabric family
    r = authed.post(
        "/api/v1/master/product-attributes",
        json={
            "product_id": product["id"],
            "code": "SHADE",
            "name": "Shade",
            "data_type": "ENUM",
            "enum_values": ["WHT", "BLU", "RED"],
        },
    )
    assert r.status_code == 201
    attr_shade = r.json()

    r = authed.post(
        "/api/v1/master/product-attributes",
        json={
            "product_id": product["id"],
            "code": "GSM",
            "name": "GSM",
            "data_type": "NUMBER",
        },
    )
    assert r.status_code == 201
    attr_gsm = r.json()

    # White variant
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": product["id"],
            "code": "KNIT-FAB-180-WHT",
            "name": "Knit fabric 180 GSM White",
            "base_uom_id": m,
            "weight_uom_id": kg,
            "length_uom_id": m,
            "gsm": "180.00",
            "width_cm": "180.00",
        },
    )
    assert r.status_code == 201
    var_w = r.json()

    # Blue variant
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": product["id"],
            "code": "KNIT-FAB-180-BLU",
            "name": "Knit fabric 180 GSM Blue",
            "base_uom_id": m,
            "weight_uom_id": kg,
            "length_uom_id": m,
            "gsm": "180.00",
            "width_cm": "180.00",
        },
    )
    assert r.status_code == 201
    var_b = r.json()

    # Attribute values
    for vid, shade in ((var_w["id"], "WHT"), (var_b["id"], "BLU")):
        r = authed.post(
            "/api/v1/master/product-attribute-values",
            json={
                "product_variant_id": vid,
                "attribute_id": attr_shade["id"],
                "value_text": shade,
            },
        )
        assert r.status_code == 201
        r = authed.post(
            "/api/v1/master/product-attribute-values",
            json={
                "product_variant_id": vid,
                "attribute_id": attr_gsm["id"],
                "value_number": "180",
            },
        )
        assert r.status_code == 201

    # Default routing for the family + a SHADE=WHT-specific routing
    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "ROUTE-DEF",
            "name": "Default fabric route",
            "product_id": product["id"],
            "is_default": True,
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/master/routings",
        json={
            "code": "ROUTE-WHT",
            "name": "White-specific route",
            "product_id": product["id"],
            "selector": {"SHADE": "WHT"},
        },
    )
    assert r.status_code == 201

    # Default BOM uses 1.05 kg yarn per meter; white uses 1.10 kg
    r = authed.post(
        "/api/v1/master/boms",
        json={
            "code": "BOM-DEF",
            "name": "Default BOM",
            "product_id": product["id"],
            "is_default": True,
            "output_qty": "1",
        },
    )
    assert r.status_code == 201
    bom_def = r.json()

    r = authed.post(
        "/api/v1/master/bom-lines",
        json={
            "bom_id": bom_def["id"],
            "sequence": 10,
            "component_variant_id": yarn_v["id"],
            "qty": "1.05",
            "uom_id": kg,
        },
    )
    assert r.status_code == 201

    r = authed.post(
        "/api/v1/master/boms",
        json={
            "code": "BOM-WHT",
            "name": "White-specific BOM",
            "product_id": product["id"],
            "selector": {"SHADE": "WHT"},
        },
    )
    assert r.status_code == 201
    bom_wht = r.json()
    r = authed.post(
        "/api/v1/master/bom-lines",
        json={
            "bom_id": bom_wht["id"],
            "sequence": 10,
            "component_variant_id": yarn_v["id"],
            "qty": "1.10",
            "uom_id": kg,
        },
    )
    assert r.status_code == 201

    # Resolver: WHT variant should pick ROUTE-WHT and BOM-WHT.
    r = authed.post(
        "/api/v1/master/resolve/routing",
        json={"product_variant_id": var_w["id"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["code"] == "ROUTE-WHT"

    r = authed.post(
        "/api/v1/master/resolve/bom",
        json={"product_variant_id": var_w["id"]},
    )
    assert r.status_code == 200
    assert r.json()["code"] == "BOM-WHT"

    # Blue variant has no specific selector match → falls back to defaults.
    r = authed.post(
        "/api/v1/master/resolve/routing",
        json={"product_variant_id": var_b["id"]},
    )
    assert r.status_code == 200
    assert r.json()["code"] == "ROUTE-DEF"

    r = authed.post(
        "/api/v1/master/resolve/bom",
        json={"product_variant_id": var_b["id"]},
    )
    assert r.status_code == 200
    assert r.json()["code"] == "BOM-DEF"


def test_customer_article_link(authed):
    # Customer
    r = authed.post(
        "/api/v1/partners/customers",
        json={"code": "BUYER-01", "name": "Buyer One"},
    )
    assert r.status_code == 201
    customer = r.json()

    kg = _kg_uom_id(authed)
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "FAB-X", "name": "Fabric X", "type": "FABRIC", "base_uom_id": kg},
    )
    assert r.status_code == 201
    product = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": product["id"],
            "code": "FAB-X-A",
            "name": "Fab X A",
            "base_uom_id": kg,
        },
    )
    assert r.status_code == 201
    variant = r.json()

    r = authed.post(
        "/api/v1/master/customer-articles",
        json={
            "customer_id": customer["id"],
            "product_variant_id": variant["id"],
            "customer_article": "BUYER-A-001",
            "customer_color": "Off-white",
        },
    )
    assert r.status_code == 201

    # Duplicate same customer_article should 409
    r2 = authed.post(
        "/api/v1/master/customer-articles",
        json={
            "customer_id": customer["id"],
            "product_variant_id": variant["id"],
            "customer_article": "BUYER-A-001",
        },
    )
    assert r2.status_code == 409
