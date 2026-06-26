# V2D-MMI · Materials & Inventory expansion — design + phased plan

**Status:** living plan · last edit 2026-05-15.
**Suite:** V2D-MMI primarily, with hooks into V2D-PPQ (production) and
V2D-SNM (procurement / GRN).

---

## 1. Why

The current V2D-ERP treats "materials" implicitly: a *material* is
just a ``master.product`` row whose ``type`` enum is in
``{RAW, YARN, CHEMICAL, ACCESSORY}``. BoM lines, PO lines, GRN
lines, and ProdMaterialIssue all reference ``product_variant_id``
directly. That works structurally but:

- The Materials concept has no operator-facing home in the UI.
- There's no formal **supplier ↔ material** binding. ``inventory.lot``
  records who supplied a given batch, but nothing tells the buyer
  "which suppliers can give me 30s yarn?" at PO-creation time.
- There's no proper **Machine** master. The only "machine" today is
  ``planning.psm_machine``, which is a planning/scheduling artifact
  tied to a work center, not a physical-asset record.
- Materials Issue jumps straight from BoM/operator-action to
  ``inventory_txn(ISSUE)``. There's no **Material Request** step that
  the floor crew submits + a supervisor approves + the stores clerk
  fulfils. The user wants that workflow.
- **Material Return** from the production floor isn't a first-class
  concept either (today it would land as a manual ``ADJUST`` txn).
- PO entry is fully manual — no **vision scan** of a paper / PDF PO.

## 2. What's already here (don't rebuild)

| Concept | Where it lives today | Status |
|---|---|---|
| Product master | ``master.product`` (type enum) + ``master.product_variant`` | ✅ |
| BOM | ``master.bom`` + ``master.bom_line`` (FK → product_variant) | ✅ |
| Purchase Order | ``purchase.purchase_order`` + ``po_line`` (states DRAFT/CONFIRMED/RECEIVING/CLOSED/CANCELLED) | ✅ |
| GRN | ``purchase.grn`` + ``grn_line`` (posts a RECEIPT inventory_txn) | ✅ |
| Production Order | ``production.production_order`` + ``production_operation`` | ✅ |
| Prod material issue | ``production.prod_material_issue`` (posts ISSUE inventory_txn) | ✅ |
| Inventory txn kinds | ``inventory.inventory_txn`` (RECEIPT/ISSUE/TRANSFER/ADJUST/PRODUCE/CONSUME/PACK/UNPACK) | ✅ |
| OCR adapter pattern | ``app/modules/finance/service.py`` (InvoiceOcrAdapter + Heuristic) | ✅ — reuse for PO |

## 3. Gaps the user asked us to fill

| Missing | What it does | Phase |
|---|---|---|
| ``master.material_supplier`` | M:N supplier ↔ material with price/lead-time/preferred flag | **MI-1** |
| ``core.machine`` | First-class machine master under plant + work_center | **MI-1** |
| Materials page in UI | Filtered-product view + per-material supplier panel | **MI-1** |
| Machines page in UI | CRUD under MMI sidebar | **MI-1** |
| IAM vocabulary | inventory:material.*, inventory:material-supplier.*, core:machine.*, production:material-request.*, production:material-return.*, purchase:po.ocr-scan | **MI-1** |
| ``production.material_request`` + ``material_request_line`` | Request → approve → issue workflow tied to a machine | **MI-2** |
| ``production.material_return`` | Returns from floor; writes RECEIPT txn back to RM bin | **MI-2** |
| ``prod_material_issue.material_request_id`` + ``.machine_id`` | Wire the issue to the request + the machine | **MI-2** |
| ``purchase.po_ocr.GeminiPoOcrAdapter`` + endpoint | Vision-scan a PO into a draft | **MI-3** |
| BoM-driven Material Request | "Request all BoM components for Production Order" | **MI-4** |

## 4. MI-1 — Foundation (this commit)

### 4.1 Schema

```sql
-- master.material_supplier — M:N supplier of a material
CREATE TABLE master.material_supplier (
  id                   UUID PRIMARY KEY,
  tenant_id            UUID NOT NULL REFERENCES core.tenant(id) ON DELETE CASCADE,
  product_variant_id   UUID NOT NULL REFERENCES master.product_variant(id) ON DELETE CASCADE,
  supplier_id          UUID NOT NULL REFERENCES partner.supplier(id) ON DELETE CASCADE,
  supplier_part_number VARCHAR(120),
  last_unit_price      NUMERIC(20,6),
  currency             VARCHAR(8) DEFAULT 'INR',
  lead_time_days       INTEGER,
  is_preferred         BOOLEAN NOT NULL DEFAULT FALSE,
  notes                VARCHAR(1000),
  created_at, updated_at,
  UNIQUE (tenant_id, product_variant_id, supplier_id)
);

-- core.machine — first-class machine asset
CREATE TABLE core.machine (
  id                 UUID PRIMARY KEY,
  tenant_id          UUID NOT NULL REFERENCES core.tenant(id) ON DELETE CASCADE,
  plant_id           UUID NOT NULL REFERENCES core.plant(id) ON DELETE RESTRICT,
  work_center_id     UUID NOT NULL REFERENCES core.work_center(id) ON DELETE RESTRICT,
  code               VARCHAR(32) NOT NULL,
  name               VARCHAR(200) NOT NULL,
  machine_type       VARCHAR(64),   -- 'LOOM', 'CIRCULAR_KNIT', 'STENTER', etc.
  status             machine_status NOT NULL DEFAULT 'ACTIVE',  -- ACTIVE/MAINTENANCE/DECOMMISSIONED
  capacity_per_hour  NUMERIC(14,4),
  capacity_uom       VARCHAR(16),
  asset_id           UUID REFERENCES maintenance.asset(id) ON DELETE SET NULL,
  notes              VARCHAR(1000),
  created_at, updated_at,
  UNIQUE (tenant_id, code)
);
```

Both tables get RLS scoped to ``current_setting('app.tenant_id')``.

### 4.2 Backend

- ``app/modules/master/models.py`` — ``MaterialSupplier`` model.
- ``app/modules/master/schemas.py`` — ``MaterialSupplierIn/Out``.
- ``app/modules/master/router.py`` — CRUD via ``_crud_router`` +
  helper endpoint ``GET /master/materials/{variant_id}/suppliers``
  and the inverse ``GET /partners/suppliers/{supplier_id}/materials``.
- ``app/modules/core_/models.py`` — ``Machine`` model.
- ``app/modules/base/router.py`` — Machine CRUD.
- ``app/modules/iam/action_catalog.py`` — add the new vocabulary.
- Migration revision.

### 4.3 Frontend

- ``web/src/pages/inventory/MachinesPage.tsx`` (under MMI sidebar).
- ``web/src/pages/inventory/MaterialsPage.tsx`` (under MMI sidebar) —
  filtered Product view (type IN RAW/YARN/CHEMICAL/ACCESSORY) with a
  drawer that shows the supplier mapping table + add/remove.
- TanStack hooks for ``/master/material-suppliers`` + ``/base/machines``.
- Sidebar entries: Materials + Machines under MMI section.
- i18n labels in en/ta/hi locales.

### 4.4 IAM action catalog additions

| Action | Notes |
|---|---|
| ``inventory:material.read / .list / .create / .update / .delete / .export`` | Aliases over the filtered product surface — policies can write "manage materials only" without granting access to other product types. |
| ``inventory:material-supplier.read / .list / .create / .delete`` | M:N link CRUD. |
| ``core:machine.read / .list / .create / .update / .delete / .disable`` | Machine master. |
| ``production:material-request.read / .list / .create / .submit / .approve / .reject / .cancel / .close`` | Defined now so policies for MI-2 work day one. |
| ``production:material-return.read / .list / .create`` | Same. |
| ``purchase:po.ocr-scan`` | Defined now for MI-3. |

System policy ``tenant.admin`` already grants ``inventory:*``, ``master:*``, ``production:*``, ``purchase:*``, so the new verbs flow into existing admin permissions automatically. No system-policy edit needed.

### 4.5 Tests

- Material-supplier round-trip (create + list-by-material + list-by-supplier + unique constraint).
- Machine CRUD round-trip + unique-code per tenant.
- IAM action catalog enumerates the new verbs.

## 5. MI-2 — Material Request → Issue → Return (next session)

```sql
CREATE TABLE production.material_request (
  id, tenant_id, number,
  production_order_id  -- FK
  work_center_id,
  machine_id           -- new FK to core.machine
  requested_by_user_id,
  requested_at,
  needed_by,
  status mr_status     -- DRAFT/SUBMITTED/APPROVED/REJECTED/ISSUED/CLOSED/CANCELLED
  approved_by_user_id,
  approved_at,
  notes
);
CREATE TABLE production.material_request_line (
  id, tenant_id, material_request_id (FK), sequence,
  product_variant_id, qty, uom_id,
  qty_issued, qty_returned        -- denormalised counters
);

ALTER TABLE production.prod_material_issue
  ADD COLUMN material_request_id UUID NULL REFERENCES production.material_request(id),
  ADD COLUMN machine_id          UUID NULL REFERENCES core.machine(id);

CREATE TABLE production.material_return (
  id, tenant_id, number,
  production_order_id, material_request_id NULL, machine_id NULL,
  product_variant_id, lot_id NULL, qty, uom_id, location_id,
  reason VARCHAR(120), returned_by_user_id, returned_at,
  inventory_txn_id   -- the RECEIPT-back txn
);
```

State machine:

```
DRAFT  ─submit──►  SUBMITTED  ─approve──►  APPROVED  ─issue──►  ISSUED  ─close──►  CLOSED
   │                   │             ─reject──►  REJECTED
   └───────────────cancel────────────► CANCELLED
```

Endpoints (gated by ``production:material-request.*``):

- ``POST /production/material-requests``                 (DRAFT)
- ``POST /production/material-requests/{id}/submit``
- ``POST /production/material-requests/{id}/approve``
- ``POST /production/material-requests/{id}/reject``
- ``POST /production/material-requests/{id}/issue``      (creates one or more ProdMaterialIssue rows + ISSUE txns)
- ``POST /production/material-returns``                  (creates ProdMaterialReturn + RECEIPT txn)
- ``POST /production/material-requests/from-bom?production_order_id=…&factor=1.0`` — auto-generates a request with one line per BoM component scaled to ``qty_planned × factor``.

Web:

- ``/production/material-requests`` — list + create + approval queue.
- ``/production/material-returns`` — list + create.
- ``/production/material-issues`` extends to show ``machine_id`` + the request that drove the issue.

## 6. MI-3 — PO Vision scan via Gemini (next session)

Mirror the InvoiceOcrAdapter pattern.

```python
# app/modules/purchase/po_ocr.py
class PoOcrAdapter:
    def extract(self, *, payload: dict) -> dict: ...

class HeuristicPoOcrAdapter(PoOcrAdapter):
    """Regex fallback when Gemini isn't configured. Useful in dev
    + cheap parses where the upload is plain-text."""

class GeminiPoOcrAdapter(PoOcrAdapter):
    """Calls Google Gemini Flash-latest with a prompt that returns
    structured JSON. Auth via V2DTEX_GEMINI_API_KEY env. Falls back
    to the heuristic on quota error."""

_DEFAULT: PoOcrAdapter = HeuristicPoOcrAdapter()
def set_default_po_ocr_adapter(a): ...
```

New endpoints:

- ``POST /api/v1/purchase/po/ocr-scan`` (multipart file upload) →
  returns the parsed PO draft (supplier guess, lines, total, confidence).
- Operator reviews → ``POST /api/v1/purchase/po`` to actually persist
  as DRAFT.

Web: drag-and-drop zone on Purchase Orders page. Drop a file → call
``/po/ocr-scan`` → show the proposed PO in the existing CreatePOModal
with every field pre-filled and editable.

## 7. MI-4 — Wire everything

- "Request Materials from BoM" button on a Production Order page →
  ``POST /production/material-requests/from-bom`` → auto-creates one
  Material Request with a line per BoM component scaled to
  ``qty_planned``.
- Machine assignment + machine-level material flow report.

---

## 8. Action / decision check-ins

This document evolves per phase. Status table at the top is the
source of truth for what's shipped.
