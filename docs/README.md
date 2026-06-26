# V2D-ERP documentation

This is the documentation entry point. Documents are organised by
the V2D suite they describe.

| Doc | Suite(s) | Type |
|---|---|---|
| [user_manual/USER_MANUAL.md](user_manual/USER_MANUAL.md) | All | End-user manual (v1.2 · 48 screenshots) |
| [product_valuations.md](product_valuations.md) | All | Sizing + replacement-cost valuation |
| [rebranding_plan.md](rebranding_plan.md) | All | V2D suite mapping & R0-R6 rollout |
| [design/roadmap_2026q2.md](design/roadmap_2026q2.md) | All | Cross-suite roadmap & gap study |
| [design/finance_ai_first.md](design/finance_ai_first.md) | **V2D-ANC** | AI-first finance redesign |
| [design/sales_merch_bom_gaps.md](design/sales_merch_bom_gaps.md) | **V2D-SNM** + **V2D-PPQ** | Sales · Merch · BoM gap study |
| [design/textile_modules.md](design/textile_modules.md) | **V2D-PPQ** + **V2D-AID** | Subcontracting · Loom-state QA · Cutting room |

## Reference docs in this folder

- `01-Update_style_sizematrix.txt` — style/axis/SKU matrix design
- `02-PSM-ProductionScheduling_New_approach.md` — PSM (CP-SAT) approach
- `03-LoomStateInspection_FunctionalRequirements.txt` — V2D-AID seed spec
- `04-MES-requirements.txt` — MES capture requirements
- `05-APS-AdvancedPlanningScheduling.txt` — APS notes
- `06-HowTo-Planning.txt` — planning playbook
- `DEVELOPMENT_PLAN.md` — original development plan
- `SESSION_LOG.md` — chronological execution log
- `Voice2Data ERP – Functional and Technical Design.md` — original FRD/TDD

## Suite overview

| Code | Name | Status |
|---|---|---|
| **V2D-ERP** | Integrated ERP umbrella | ✅ Available |
| **V2D-PPQ** | Production Planning & Quality | ✅ Available |
| **V2D-MMI** | Materials Management & Inventory | ✅ Available |
| **V2D-ANC** | Accounting & Controls | ✅ Available |
| **V2D-HRM** | Human Resource Management | 🟡 Backend only — UI pending |
| **V2D-SNM** | Sales & Merchandising | ✅ Available |
| **V2D-AAI** | Analytics & AI | ✅ Available |
| **V2D-AID** | AI Defect Management | 🚧 In development — see `design/textile_modules.md` |

## Repo entry points

- [README.md](../README.md) — top-level repo README
- [app/branding.py](../app/branding.py) — canonical Suite enum + descriptions (Python)
- [web/src/features/branding/index.ts](../web/src/features/branding/index.ts) — same enum on the front-end (TypeScript)
