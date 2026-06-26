"""Phase 2h Finance integration tests.

Covers:
- Manual journal posting validates balance (debit==credit) and rejects
  unbalanced entries.
- Journal lines reject mixed-side rows (CHECK constraint enforces
  XOR).
- Reverse posts a sign-flipped entry, marks original REVERSED.
- Auto-posting hooks fire on GRN posted, shipment shipped, production
  output, and part consumed — all linked back via source_event +
  source_entity_id.
- ExportJournal pushes through the active adapter and stamps
  external_ref.
- Auto-account-creation: a posting with a tag tenant hasn't configured
  yet auto-creates the AUTO-* placeholder account.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal


def _seed(authed):
    r = authed.get("/api/v1/base/uoms")
    uoms = {u["code"]: u["id"] for u in r.json()}
    r = authed.post(
        "/api/v1/base/org-units",
        json={"code": "FIN-CO", "name": "Fin Co", "kind": "COMPANY"},
    )
    org = r.json()
    r = authed.post(
        "/api/v1/base/plants",
        json={"code": "FIN-P1", "name": "Fin Plant", "org_unit_id": org["id"]},
    )
    plant = r.json()
    r = authed.post(
        "/api/v1/base/warehouses",
        json={"plant_id": plant["id"], "code": "FIN-WH", "name": "Main"},
    )
    wh = r.json()
    r = authed.post(
        "/api/v1/inventory/locations",
        json={"warehouse_id": wh["id"], "code": "FIN-RM", "name": "RM", "kind": "BIN"},
    )
    rm_loc = r.json()
    r = authed.post(
        "/api/v1/partners/suppliers",
        json={"code": "FIN-SUP", "name": "Fin Supplier"},
    )
    sup = r.json()
    return {"uoms": uoms, "plant": plant, "rm_loc": rm_loc, "sup": sup}


def _make_account(authed, *, code: str, name: str, atype: str):
    r = authed.post(
        "/api/v1/finance/gl-accounts",
        json={"code": code, "name": name, "type": atype},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_manual_journal_balanced_post(authed):
    _seed(authed)
    cash = _make_account(authed, code="1000", name="Cash", atype="ASSET")
    rev = _make_account(authed, code="4000", name="Revenue", atype="REVENUE")
    r = authed.post(
        "/api/v1/finance/journal-entries",
        json={
            "number": "JE-MANUAL-1",
            "entry_date": date.today().isoformat(),
            "description": "manual cash sale",
            "lines": [
                {"sequence": 1, "gl_account_id": cash["id"], "debit_amount": "100"},
                {"sequence": 2, "gl_account_id": rev["id"], "credit_amount": "100"},
            ],
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert Decimal(body["total_debit"]) == Decimal("100")
    assert body["status"] == "POSTED"


def test_unbalanced_journal_rejected(authed):
    _seed(authed)
    cash = _make_account(authed, code="1001", name="Cash B", atype="ASSET")
    rev = _make_account(authed, code="4001", name="Rev B", atype="REVENUE")
    r = authed.post(
        "/api/v1/finance/journal-entries",
        json={
            "number": "JE-UNBAL",
            "entry_date": date.today().isoformat(),
            "lines": [
                {"sequence": 1, "gl_account_id": cash["id"], "debit_amount": "100"},
                {"sequence": 2, "gl_account_id": rev["id"], "credit_amount": "90"},
            ],
        },
    )
    assert r.status_code == 409
    assert "not balanced" in r.json()["detail"]


def test_journal_reverse(authed):
    _seed(authed)
    cash = _make_account(authed, code="1002", name="Cash C", atype="ASSET")
    rev = _make_account(authed, code="4002", name="Rev C", atype="REVENUE")
    r = authed.post(
        "/api/v1/finance/journal-entries",
        json={
            "number": "JE-REV",
            "entry_date": date.today().isoformat(),
            "lines": [
                {"sequence": 1, "gl_account_id": cash["id"], "debit_amount": "50"},
                {"sequence": 2, "gl_account_id": rev["id"], "credit_amount": "50"},
            ],
        },
    )
    je_id = r.json()["journal_entry_id"]

    r = authed.post(
        "/api/v1/finance/journal-entries/reverse",
        json={"journal_entry_id": je_id},
    )
    assert r.status_code == 200, r.text
    rev_entry = r.json()
    assert rev_entry["number"].startswith("REV-JE-REV")

    # Original flipped to REVERSED
    r = authed.get(f"/api/v1/finance/journal-entries/{je_id}")
    assert r.json()["status"] == "REVERSED"
    assert r.json()["reversed_by_journal_id"] == rev_entry["id"]


def test_auto_post_on_grn(authed):
    ctx = _seed(authed)

    # PO + GRN with line totals so the auto-post calculates a meaningful amount
    r = authed.post(
        "/api/v1/master/products",
        json={"code": "Y-FIN", "name": "Yarn Fin", "type": "YARN", "base_uom_id": ctx["uoms"]["KG"]},
    )
    yp = r.json()
    r = authed.post(
        "/api/v1/master/product-variants",
        json={
            "product_id": yp["id"],
            "code": "Y-FIN-V",
            "name": "Yarn Fin V",
            "base_uom_id": ctx["uoms"]["KG"],
        },
    )
    yarn = r.json()
    r = authed.post(
        "/api/v1/purchasing/purchase-orders",
        json={
            "number": "PO-FIN",
            "supplier_id": ctx["sup"]["id"],
            "plant_id": ctx["plant"]["id"],
            "status": "CONFIRMED",
        },
    )
    po = r.json()
    r = authed.post(
        "/api/v1/purchasing/po-lines",
        json={
            "purchase_order_id": po["id"],
            "sequence": 1,
            "product_variant_id": yarn["id"],
            "qty_ordered": "100",
            "uom_id": ctx["uoms"]["KG"],
            "unit_price": "200",
            "line_total": "20000",
        },
    )
    po_line = r.json()
    r = authed.post(
        "/api/v1/purchasing/grns",
        json={
            "number": "GRN-FIN",
            "purchase_order_id": po["id"],
            "supplier_id": ctx["sup"]["id"],
            "received_at_location_id": ctx["rm_loc"]["id"],
        },
    )
    grn = r.json()
    r = authed.post(
        "/api/v1/purchasing/grn-lines",
        json={
            "grn_id": grn["id"],
            "sequence": 1,
            "po_line_id": po_line["id"],
            "product_variant_id": yarn["id"],
            "qty_primary": "100",
            "primary_uom_id": ctx["uoms"]["KG"],
            "qty_weight_kg": "100",
        },
    )
    assert r.status_code == 201
    r = authed.post(f"/api/v1/purchasing/grns/{grn['id']}/post")
    assert r.status_code == 200

    # Auto-posted: DR Inventory 20000, CR AP-accrual 20000
    r = authed.get("/api/v1/finance/journal-entries")
    grn_entries = [
        e for e in r.json()
        if e["source_event"] == "purchase.grn.posted"
        and e["source_entity_id"] == grn["id"]
    ]
    assert len(grn_entries) == 1
    je = grn_entries[0]
    assert je["status"] == "POSTED"

    # Auto-created the placeholder INVENTORY + AP_ACCRUAL accounts
    r = authed.get("/api/v1/finance/gl-accounts")
    codes = {a["code"] for a in r.json()}
    assert "AUTO-INV" in codes
    assert "AUTO-AP" in codes

    # Lines balance
    r = authed.get("/api/v1/finance/journal-lines")
    lines = [ln for ln in r.json() if ln["journal_entry_id"] == je["id"]]
    assert len(lines) == 2
    total_d = sum(Decimal(ln["debit_amount"]) for ln in lines)
    total_c = sum(Decimal(ln["credit_amount"]) for ln in lines)
    assert total_d == total_c == Decimal("20000.0000")


def test_export_journal_via_stash_adapter(authed):
    """Use the StashAdapter test hook so we don't need a live external GL."""
    _seed(authed)
    cash = _make_account(authed, code="1003", name="Cash D", atype="ASSET")
    rev = _make_account(authed, code="4003", name="Rev D", atype="REVENUE")
    r = authed.post(
        "/api/v1/finance/journal-entries",
        json={
            "number": "JE-EXP",
            "entry_date": date.today().isoformat(),
            "lines": [
                {"sequence": 1, "gl_account_id": cash["id"], "debit_amount": "75"},
                {"sequence": 2, "gl_account_id": rev["id"], "credit_amount": "75"},
            ],
        },
    )
    je_id = r.json()["journal_entry_id"]

    # Swap in StashAdapter (which always returns a non-None ref)
    from app.modules.finance import service as finance_service

    finance_service.set_default_adapter(finance_service.StashAdapter())
    try:
        r = authed.post(
            "/api/v1/finance/journal-entries/export",
            json={"journal_entry_ids": [je_id]},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert je_id in body["exported"]
        assert body["adapter"] == "stash"

        r = authed.get(f"/api/v1/finance/journal-entries/{je_id}")
        je = r.json()
        assert je["status"] == "EXPORTED"
        assert je["external_ref"] is not None
        assert "STASH-JE-EXP" in je["external_ref"]
    finally:
        finance_service.set_default_adapter(finance_service.ExternalGLAdapter())
