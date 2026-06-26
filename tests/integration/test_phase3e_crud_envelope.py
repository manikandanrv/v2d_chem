"""Phase 3e CRUD + error envelope coverage.

Verifies the user-facing behaviour the web/mobile error pipeline
depends on:

- Every error response carries ``{detail: {error_code, message}}``.
- Generic CRUD codes (``common.not_found``, ``common.duplicate``,
  ``common.fk_constraint``, ``common.validation_failed``) appear when
  the matching condition is hit.
- PATCH (partial update) and DELETE land on every base + master
  CRUD route via the shared factory.
"""

from __future__ import annotations

import uuid


def test_patch_plant_partial_update(authed):
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"O-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    p = authed.post(
        "/api/v1/base/plants",
        json={"code": f"P-{uuid.uuid4().hex[:5]}", "name": "P1", "org_unit_id": org["id"]},
    ).json()

    r = authed.client.patch(
        f"/api/v1/base/plants/{p['id']}",
        json={"name": "P1 Updated"},
        headers=authed.headers(),
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "P1 Updated"
    assert r.json()["code"] == p["code"]  # unchanged


def test_delete_unreferenced_plant_succeeds(authed):
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"O-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    p = authed.post(
        "/api/v1/base/plants",
        json={"code": f"P-{uuid.uuid4().hex[:5]}", "name": "P1", "org_unit_id": org["id"]},
    ).json()

    r = authed.client.delete(f"/api/v1/base/plants/{p['id']}", headers=authed.headers())
    assert r.status_code == 204

    # Subsequent GET 404s with the standard envelope.
    r = authed.client.get(f"/api/v1/base/plants/{p['id']}", headers=authed.headers())
    assert r.status_code == 404
    assert r.json()["detail"]["error_code"] == "common.not_found"


def test_delete_referenced_uom_returns_fk_envelope(authed):
    """Deleting a UoM that's referenced by a product should fail with
    ``common.fk_constraint`` so the UI can suggest "remove dependents
    first" instead of a generic conflict. Product.base_uom_id is
    ``ondelete=RESTRICT`` (vs. plant→work-center which is CASCADE),
    so this is the cleanest reproduction of an FK violation in v1."""
    code = f"U-{uuid.uuid4().hex[:5]}"
    uom = authed.post(
        "/api/v1/base/uoms",
        json={"code": code, "name": "Test", "dimension": "MASS"},
    ).json()
    authed.post(
        "/api/v1/master/products",
        json={
            "code": f"P-{uuid.uuid4().hex[:5]}",
            "name": "Yarn",
            "type": "YARN",
            "base_uom_id": uom["id"],
        },
    )

    r = authed.client.delete(f"/api/v1/base/uoms/{uom['id']}", headers=authed.headers())
    assert r.status_code == 409
    assert r.json()["detail"]["error_code"] == "common.fk_constraint"


def test_duplicate_plant_code_returns_duplicate_envelope(authed):
    org = authed.post(
        "/api/v1/base/org-units",
        json={"code": f"O-{uuid.uuid4().hex[:5]}", "name": "Org", "kind": "COMPANY"},
    ).json()
    code = f"P-{uuid.uuid4().hex[:5]}"
    authed.post("/api/v1/base/plants", json={"code": code, "name": "P1", "org_unit_id": org["id"]})
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": code, "name": "P1 dup", "org_unit_id": org["id"]},
    )
    assert r.status_code == 409
    assert r.json()["detail"]["error_code"] == "common.duplicate"


def test_validation_error_returns_envelope(authed):
    """FastAPI 422 is wrapped so every error on the wire follows the
    envelope shape — frontend translates ``error_code`` directly."""
    r = authed.post(
        "/api/v1/base/plants",
        json={"name": "missing code"},  # ``code`` required
    )
    assert r.status_code == 422
    body = r.json()
    assert body["detail"]["error_code"] == "common.validation_failed"
    assert body["detail"]["message"]


def test_patch_master_product(authed):
    uoms = authed.get("/api/v1/base/uoms").json()
    kg = next(u for u in uoms if u["code"] == "KG")
    p = authed.post(
        "/api/v1/master/products",
        json={"code": f"P-{uuid.uuid4().hex[:5]}", "name": "Yarn", "type": "YARN", "base_uom_id": kg["id"]},
    ).json()

    r = authed.client.patch(
        f"/api/v1/master/products/{p['id']}",
        json={"name": "Yarn Updated"},
        headers=authed.headers(),
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Yarn Updated"
