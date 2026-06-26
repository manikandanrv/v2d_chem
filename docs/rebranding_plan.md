# V2D rebranding plan — modular suites under the V2D-ERP umbrella

**Status:** rebranding strategy · awaiting approval before scheduling.
**Author:** Claude (assist) · 2026-05-08.
**Related:**
[product_valuations.md](product_valuations.md) ·
[roadmap_2026q2.md](design/roadmap_2026q2.md) ·
[textile_modules.md](design/textile_modules.md) ·
[finance_ai_first.md](design/finance_ai_first.md).

This document maps the existing 20-module FastAPI codebase onto the
new V2D modular product line, lists every brand-touched surface in
the repo, and sequences the rebrand into low-risk phases that can
ship without disrupting customers.

---

## 1. Product line — the V2D suites

| Code | Name | Position |
|---|---|---|
| **V2D-ERP** | Integrated ERP — umbrella suite covering all modules | Flagship |
| **V2D-PPQ** | Production Planning & Quality control | Manufacturing core |
| **V2D-MMI** | Materials Management & Inventory | Supply-chain backbone |
| **V2D-ANC** | Accounting & Controls | Finance back-office |
| **V2D-HRM** | Human Resource Management | Workforce |
| **V2D-SNM** | Sales & Merchandising / Marketing | Customer-facing front |
| **V2D-AAI** | Analytics & AI | Insights + automation |
| **V2D-AID** | AI Defect Management | Premium / vertical add-on (forward-looking) |

**Pricing implication:** each suite is sold standalone or bundled.
**V2D-ERP** is the all-inclusive bundle; the others are à-la-carte
with cross-suite integration via shared platform services.

---

## 2. Module → suite mapping

The current backend has **20 FastAPI modules** in `app/modules/`.
Each maps to exactly one suite (some have shared submodules that
both PPQ and SNM consume — these stay as a shared "platform"
layer).

| Suite | Owning modules | UI pages today | Key endpoints |
|---|---|---|---|
| **V2D-PPQ** | `production` · `planning` · `quality` · `mes` · `costing` · `maintenance` · `workflow` · *plus the BoM/routing/recipe halves of `master`* | ProductionPage · PlanningPage · QualityPage · BomsPage · RoutingsPage · WorkCentersPage · PlantsPage | `/api/v1/production/*` · `/api/v1/planning/*` · `/api/v1/quality/*` · `/api/v1/mes/*` · `/api/v1/costing/*` · `/api/v1/maintenance/*` · `/api/v1/master/boms` · `/api/v1/master/routings` · `/api/v1/master/recipes` |
| **V2D-MMI** | `inventory` · `purchase` | InventoryPage · PartnersPage (suppliers) | `/api/v1/inventory/*` · `/api/v1/purchase/*` |
| **V2D-ANC** | `finance` | FinancePage | `/api/v1/finance/*` (AR · AP · GL · payments · close · allocations) |
| **V2D-HRM** | `hr` | (no UI yet) | `/api/v1/hr/*` (employee · skill · qualification · labor booking) |
| **V2D-SNM** | `sales` · *plus the style/spec/consumption-rule halves of `master`* | SalesPage · StylesPage · PriceListsPage · PartnersPage (customers) | `/api/v1/sales/*` · `/api/v1/master/styles` · `/api/v1/master/spec-sheets` · `/api/v1/master/consumption-rules` |
| **V2D-AAI** | `analytics` · `ai` | AnalyticsPage | `/api/v1/analytics/*` · `/api/v1/ai/*` (voice · intent · pgvector search) |
| **V2D-AID** | (greenfield — see §6) | (none today) | (TBD — loom-state QA, vision defect, anomaly detection) |
| **Shared platform** | `core_` · `base` · `auth` · `i18n` | LoginPage · DashboardPage · DevicesPage | `/api/v1/auth/*` · `/api/v1/base/*` |

### 2.1 The `master` module is split across two suites

`app/modules/master/` carries both manufacturing master data
(BoM · routing · recipe) and merchandising master data (style ·
spec sheet · consumption rule). The cleanest disposition:

- **V2D-PPQ owns** the BoM/routing/recipe sub-surface.
- **V2D-SNM owns** the style/spec/consumption-rule sub-surface.
- The Python module **does not split**; it remains
  `app.modules.master`. Suite ownership is a **catalog/marketing
  designation**, not a code-org change. We surface this in the
  OpenAPI tags + UI grouping, not in the package layout.

### 2.2 V2D-AID is a new product line, not a rebrand of existing code

Today's `quality` module covers traditional QC (plans · inspection
lots · NCR · CAPA · certificates). **AI-driven defect detection
does not exist yet** — it's a forward-looking add-on:

- **Loom-state fabric QA** (4-point grading) — design in
  [textile_modules.md §2](design/textile_modules.md).
- **Vision defect detection** (camera-based fabric / sewn-garment QC).
- **Anomaly detection** on production telemetry.
- **Voice-reported defect logging** (operator says "broken end at
  12 metres", AID parses + classifies).

V2D-AID is to be **built**, not just renamed. It will live
alongside `quality` (in V2D-PPQ) and consume `quality.InspectionLot`
as its substrate.

---

## 3. Brand surfaces — what gets touched

### 3.1 Surfaces requiring rebrand (low/medium risk)

| Surface | File / location | Risk | Effort |
|---|---|---|---|
| Web `<title>` | `web/index.html` | XS | trivial |
| App name / tagline (i18n) | `web/src/features/i18n/locales/{en,ta,hi}.ts` | XS | per-locale |
| Sidebar / nav grouping | `web/src/components/AppShell.tsx` | S | small refactor — group by suite |
| README | `README.md` | XS | trivial |
| Python package metadata | `pyproject.toml` (`name`, `description`) | XS | trivial — bumps wheel name |
| Mobile app name | `mobile/pubspec.yaml` + `android/app/src/main/AndroidManifest.xml` + `ios/Runner/Info.plist` | S | per-platform |
| User manual title | `docs/user_manual/USER_MANUAL.md` + `.html` | XS | trivial |
| Design doc titles | `docs/design/*.md` (5 files) | XS | one PR |
| OpenAPI metadata | `app/main.py` (`FastAPI(title=…)`) | XS | trivial |
| API tags grouped by suite | All routers — add `tags=[suite]` once | S | one pass |
| Screenshots in user manual | `docs/user_manual/screenshots/*.png` (48 files) | M | re-shoot after UI rebrand |
| Login page brand line | `web/src/pages/LoginPage.tsx` | XS | trivial |
| Logo / favicon | `web/public/` (currently absent) | M | design + assets |
| Brand colour tokens | `tailwind.config.js` `text-brand-700` etc. | S | optional palette refresh |

### 3.2 Surfaces that **must not** be renamed (high risk)

These are internal contracts whose churn would break customers,
test data, or migrations:

| Surface | Why preserve |
|---|---|
| Postgres schemas (`production`, `inventory`, `finance`, …) | RLS policies bound to schema names; downstream BI tools query directly |
| Postgres table names (`subcontract_job`, `vendor_invoice`, …) | All 34 alembic migrations + every test reference |
| ORM class names (`SubcontractJob`, `VendorInvoice`, …) | 152 classes; 700+ import sites in services + routers + tests |
| Python module paths (`app.modules.production`) | 200+ import statements; renaming cascades |
| `/api/v1/<resource>` URL prefixes | OpenAPI clients (web TS, mobile Dart) and any external integrators |
| Pydantic schema class names | `ProductionOrderOut` etc. — feed the TS codegen |
| Outbox event types (`production.order.created`) | Stable contract for downstream consumers |
| Migration revision IDs | Alembic chain integrity |

The rebrand is therefore **packaging-level**, not implementation-level.
Internal table / module names stay; the *facade* the customer sees —
naming, navigation, marketing copy, OpenAPI tags, license SKUs —
gets the V2D suite identity.

---

## 4. Phased rebranding plan

Six phases, each shippable as a single PR. R0 through R3 are
**purely cosmetic** (no breaking changes). R4 is an optional
deeper code reorg. R5 is business / packaging. R6 is the
greenfield V2D-AID build (separate roadmap).

### R0 — Foundations (1 sprint · XS-S)

Establish the brand kit and the suite metadata so every subsequent
phase has a single source of truth.

| Task | File | Effort |
|---|---|---|
| Create `app/branding.py` — central enum of suites + descriptions | new | 0.5 d |
| Create `web/src/features/branding/` — same enum on the front-end | new | 0.5 d |
| Brand kit — primary V2D logotype + 7 suite icons (PPQ/MMI/ANC/HRM/SNM/AAI/AID) | `web/public/brand/` | 2 d (design) |
| Update colour tokens in `tailwind.config.js` to `v2d-blue-*` etc. (alias `brand-*` for back-compat) | `web/tailwind.config.js` | 0.5 d |
| Bump `pyproject.toml` → `name = "v2d-erp"`, `description = "V2D-ERP — modular cloud ERP"` | `pyproject.toml` | XS |
| Bump `README.md` to V2D-ERP framing | `README.md` | XS |
| Bump `web/index.html` `<title>` to "V2D-ERP" | `web/index.html` | XS |
| Bump `app/main.py` FastAPI metadata: `title="V2D-ERP"`, `summary="…"` | `app/main.py` | XS |

**Acceptance:** `pyproject.toml` shows new name, web tab title shows "V2D-ERP", `app/branding.py` enum is referenceable from any module, no functional regressions.

### R1 — Web UI grouping by suite (1-2 sprints · M)

Navigation shifts from a flat menu to a **suite-grouped sidebar**
with the suite name as the section header.

| Task | File | Effort |
|---|---|---|
| Convert `AppShell.tsx` topbar to a left sidebar (or keep top + add second-level by suite) | `web/src/components/AppShell.tsx` | 1.5 d |
| i18n: add suite names + descriptions in `en.ts` / `ta.ts` / `hi.ts` | `web/src/features/i18n/locales/*.ts` | 0.5 d |
| Group existing 19 pages under their suite headers | `AppShell.tsx` `MastersMenu` rework | 0.5 d |
| Add per-suite landing card on `DashboardPage` | `web/src/pages/DashboardPage.tsx` | 1 d |
| Login page hero: "V2D-ERP — by Voice2Data" with suite badges | `web/src/pages/LoginPage.tsx` | 0.5 d |
| Page titles: prefix every `<PageHeader title=` with suite tag (e.g. "PPQ · Production") | per page | 1 d |

**Suggested sidebar structure** (post-R1):

```
V2D-ERP                          ← brand mark
  Dashboard
  Devices

PPQ — Production & Quality
  Production
  Planning
  Quality
  Maintenance
  BOMs
  Routings
  Work centres
  Plants

MMI — Materials & Inventory
  Inventory
  Purchase orders
  Suppliers

ANC — Accounting & Controls
  Finance · AR / AP / GL
  Trial balance
  Allocations

SNM — Sales & Merchandising
  Sales orders
  Styles
  Spec sheets
  Price lists
  Customers

AAI — Analytics & AI
  Analytics
  Voice capture
  Document search

HRM — Human Resources         ← stub today
AID — AI Defect Management    ← stub today, "Coming soon"
```

**Acceptance:** sidebar groups all 19 pages under their suite; page titles carry the suite prefix in en/ta/hi; suite enum used everywhere instead of string literals.

### R2 — Documentation reorganisation (1 sprint · S)

Make every doc readable as belonging to a suite. Doc bodies
stay; titles + index update.

| Task | File | Effort |
|---|---|---|
| Add `docs/README.md` — entry point listing the eight suites and pointing into design docs | new | 0.5 d |
| Retitle each design doc with `[Suite] · ` prefix (e.g. `[V2D-ANC] Finance — AI-first redesign`) | `docs/design/*.md` (5 files) | XS |
| Re-organise `roadmap_2026q2.md` Section 6 to group phases under their owning suite | `docs/design/roadmap_2026q2.md` | 0.5 d |
| User manual: open with the suite-overview, retitle from "Voice2Data ERP User Manual" → "V2D-ERP User Manual" | `docs/user_manual/USER_MANUAL.md` + `.html` | 0.5 d |
| Add a "Suites" page to the user manual with the table from §1 above | `USER_MANUAL.md` | 0.5 d |
| Re-export `docs/user_manual/USER_MANUAL.html` regen via existing toolchain | (regen) | 0.25 d |
| **Defer screenshot re-shoots** — capture once R1 lands so brand chrome shows the new sidebar | (R1 → R2 dep) | 1.5 d after R1 |

**Acceptance:** any new reader can open `docs/README.md` and reach the right design doc by suite name in one click.

### R3 — API gateway aliases (1 sprint · S)

Customers integrate against `/api/v1/<module>/...`. We add
**parallel suite-prefixed routes** as thin pass-throughs without
removing the existing paths.

| Task | File | Effort |
|---|---|---|
| Add suite-prefix routers in `app/main.py` — e.g. `app.include_router(production_router, prefix="/api/v1/ppq")` alongside the existing `/api/v1/production` | `app/main.py` | 1 d |
| OpenAPI tags: every router gets `tags=[Suite.PPQ.value]` etc. so the Swagger UI auto-groups | each router | 0.5 d |
| Codegen scripts: `scripts/gen_ts_client.sh` produces `v2dPpqClient`, `v2dMmiClient`, etc. — *additionally*, not replacing | `scripts/gen_ts_client.sh` | 0.5 d |
| Documentation note: "the canonical API path is `/api/v1/ppq/...`; the legacy `/api/v1/production/...` continues to work indefinitely" | `docs/api_versioning.md` (new) | 0.5 d |

**Critical rule:** the legacy `/api/v1/<module>/` paths are **never** removed in this phase. They alias forever (or until a future v2 API breaks them out).

**Acceptance:** every endpoint is reachable at *both* its legacy path *and* its suite-prefixed path; OpenAPI tags group endpoints by suite.

### R4 — Optional code reorganisation (2-3 sprints · L · MEDIUM RISK)

If R0-R3 land cleanly, this phase **groups** the 20 modules under
suite-named packages without renaming any class or table:

```
app/modules/                   ← stays as the source of truth
├── production/                ← unchanged
├── inventory/                 ← unchanged
├── finance/                   ← unchanged
└── ...

app/suites/                    ← new — re-exports + suite-level facades
├── __init__.py
├── ppq/
│   ├── __init__.py            ← re-exports production, planning, quality, …
│   └── facade.py              ← optional cross-module helpers
├── mmi/__init__.py
├── anc/__init__.py
├── hrm/__init__.py
├── snm/__init__.py
├── aai/__init__.py
└── aid/__init__.py
```

This is **purely additive**. Existing imports keep working. New
suite-level helpers can land here (e.g. `app.suites.ppq.facade.dashboard_kpis()`
that aggregates production + planning + quality counts).

**Tasks:**

| Task | Effort |
|---|---|
| Create `app/suites/` skeleton (8 packages, re-export only) | 1 d |
| Pick 3 high-traffic cross-module helpers and move them under suite facades | 2 d |
| Update web `api/queries.ts` to import suite-grouped types from generated client | 1.5 d |
| **Don't** rename `app.modules.*` packages — the cost outweighs the benefit | — |

**Acceptance:** `from app.suites.ppq import production, planning, quality` works; existing imports still work; tests stay green.

**Risk:** adding a parallel namespace creates two ways to import the same thing. Document the rule: **`app.modules.*` is the canonical implementation; `app.suites.*` is the customer-facing facade**. New code may use either; existing code stays.

### R5 — Pricing / packaging (1 sprint · S · BUSINESS)

This phase has minimal code, mostly infrastructure to support
per-suite licensing.

| Task | File | Effort |
|---|---|---|
| Add `tenant.settings.licensed_suites: list[str]` (e.g. `["PPQ", "MMI", "ANC"]`) | `core_` migration + service | 0.5 d |
| Middleware that 403s endpoints whose owning suite is not licensed | `app/middleware/license_gate.py` | 1 d |
| Per-suite onboarding wizards (skipped when suite is unlicensed) | web | 1.5 d |
| License-key import / generation script | `scripts/license_keygen.py` | 0.5 d |
| Marketing page (one-pager per suite) — out of code scope, link from website | external | — |

**Acceptance:** a tenant licensed only for `["MMI", "ANC"]` gets 403 on `/api/v1/production/*` while `/api/v1/inventory/*` continues to work.

### R6 — V2D-AID greenfield build (separate roadmap)

This is **not a rebrand** — it's a new product. It deserves its
own design doc:

- Loom-state fabric QA (4-point grading) — already drafted in
  [textile_modules.md §2](design/textile_modules.md).
- Vision defect detection (camera + ML model integration).
- Voice-reported defect classification (extend `ai.intent` taxonomy).
- Anomaly detection on production telemetry.

Effort estimate: **2-3 calendar quarters** of focused dev for a
v1 (loom-state + voice defect + one vision integration).

**Action item from R6:** before R5 launches publicly with V2D-AID
in the SKU list, the AID surface must have at minimum the
loom-state QA capability shipped (LS1-LS5 in `textile_modules.md`).
Otherwise V2D-AID is sold but not deliverable.

---

## 5. Suggested sequencing & timeline

| Sprint | Phase | Risk | Notes |
|---|---|---|---|
| Sprint 1 (1 wk) | **R0** Foundations + brand kit | XS-S | One PR; non-breaking |
| Sprint 2-3 (2 wk) | **R1** UI suite grouping | S-M | Visible customer impact |
| Sprint 4 (1 wk) | **R2** Doc reorg + screenshot re-shoots | S | Follows R1 visually |
| Sprint 5 (1 wk) | **R3** API gateway aliases + OpenAPI tags | S | Non-breaking |
| Sprint 6-8 (3 wk) | **R4** Optional code reorg | M | Only if R0-R3 are solid |
| Sprint 9 (1 wk) | **R5** Pricing / packaging | S-M | Business gate |
| Sprint 10+ | **R6** V2D-AID build | L | Separate track — see textile_modules.md |

**Total time-to-rebrand (R0-R3):** ~5 sprints (5-6 weeks elapsed).
**Total time including code reorg + packaging (R0-R5):** ~9 sprints
(9-11 weeks elapsed).

---

## 6. Risks & non-goals

### 6.1 Risks

| Risk | Mitigation |
|---|---|
| **Existing customers / integrations break** when URLs / package names change | All renames are *additive*; legacy paths kept as permanent aliases |
| **Internal tests fail** because of a brand-string change | i18n keys protect against hard-coded strings; CI must regen TS client + run web E2E |
| **AID is sold before built** | R5 packaging gate: AID stays a "Coming soon" tile until LS1-LS5 ships |
| **Sidebar refactor surprises power users** | Ship a feature flag `tenant.settings.legacy_nav=true` for a transition period |
| **Tamil / Hindi localisation drift** behind English | All R0-R2 strings land in en/ta/hi simultaneously; CI fails on missing keys |
| **Marketing site / app store names diverge from app metadata** | A single source-of-truth file `BRANDING.md` lists the canonical names; CI lints metadata files against it |

### 6.2 Non-goals

- **Renaming Postgres tables / schemas / migrations** — not in scope; expensive and customer-visible.
- **Renaming Python module paths or ORM classes** — not in scope; cost > benefit.
- **Removing the `/api/v1/<module>/*` URL contract** — those paths stay forever as aliases.
- **Splitting the codebase into multiple repos per suite** — explicitly rejected. Modular monorepo is cheaper to maintain than seven independent repos for a 20-module asset.
- **Rebranding before V2D-AID has a v1 deliverable** — R6 must precede public R5 launch *for the AID line only*; the other six suites can launch immediately.

---

## 7. Concrete first-PR scope (to start tomorrow)

Single PR, ~1 day of work, zero risk:

1. **Add `app/branding.py`** — `Suite` enum with codes + display names + descriptions.
2. **Add `web/src/features/branding/index.ts`** — same enum on the front-end (kept in sync via codegen later).
3. **Update `pyproject.toml`** → `name = "v2d-erp"`, `description = "V2D-ERP — modular cloud ERP for textile manufacturing"`.
4. **Update `README.md`** — V2D-ERP framing, suite list, link to this doc.
5. **Update `web/index.html`** `<title>` → `V2D-ERP`.
6. **Update `web/src/features/i18n/locales/en.ts`** → `app.name = "V2D-ERP"`, `app.tagline = "Modular cloud ERP — Voice2Data"`.
7. **Mirror in `ta.ts` and `hi.ts`** — translate.
8. **Update `app/main.py`** → `FastAPI(title="V2D-ERP", summary="…", version="0.1.0")`.

**Acceptance:** `pytest` 216/216 still green, web tab shows "V2D-ERP", README + manual cover-page show the new branding, no API contracts changed.

---

*End of rebranding plan · awaits direction to schedule.*
