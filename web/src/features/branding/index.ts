/**
 * Single source of truth for the V2D-ERP brand on the web.
 *
 * Mirror of `app/branding.py` — keep keys aligned. A future codegen
 * step will sync these from a JSON manifest; for now they're hand-
 * maintained.
 *
 * See `docs/rebranding_plan.md` §2 for the full module → suite map.
 */

export const PRODUCT_NAME = "V2D-ERP";
export const PRODUCT_TAGLINE = "Modular cloud ERP — Voice2Data";
export const PRODUCT_VERSION = "0.1.0";
export const VENDOR = "Voice2Data";

export const Suite = {
  ERP: "V2D-ERP",
  PPQ: "V2D-PPQ",
  MMI: "V2D-MMI",
  ANC: "V2D-ANC",
  HRM: "V2D-HRM",
  SNM: "V2D-SNM",
  AAI: "V2D-AAI",
  AID: "V2D-AID",
  CHM: "V2D-CHM",
} as const;

export type SuiteCode = (typeof Suite)[keyof typeof Suite];

export interface SuiteSpec {
  readonly code: SuiteCode;
  readonly name: string;
  readonly summary: string;
  readonly available: boolean;
}

export const SUITES: Record<SuiteCode, SuiteSpec> = {
  [Suite.ERP]: {
    code: Suite.ERP,
    name: "V2D-ERP",
    summary: "Integrated ERP — umbrella suite covering all modules.",
    available: true,
  },
  [Suite.PPQ]: {
    code: Suite.PPQ,
    name: "Production Planning & Quality",
    summary:
      "Manufacturing core: orders, MRP, scheduling, MES capture, QC plans, maintenance, BoM/routing/recipe master data.",
    available: true,
  },
  [Suite.MMI]: {
    code: Suite.MMI,
    name: "Materials Management & Inventory",
    summary:
      "Inventory, lots, locations, traceability, purchase requisitions, RFQs, POs, GRNs.",
    available: true,
  },
  [Suite.ANC]: {
    code: Suite.ANC,
    name: "Accounting & Controls",
    summary:
      "AR, AP, GL, payments, period close, tag-based allocations, 3-way invoice match.",
    available: true,
  },
  [Suite.HRM]: {
    code: Suite.HRM,
    name: "Human Resource Management",
    summary:
      "Employee master, skills, qualifications, labor bookings, shift assignments.",
    available: true,
  },
  [Suite.SNM]: {
    code: Suite.SNM,
    name: "Sales & Merchandising",
    summary:
      "Inquiry → quote → SO → release → shipment, customer master, style/spec/consumption-rule merchandising, pricing engine.",
    available: true,
  },
  [Suite.AAI]: {
    code: Suite.AAI,
    name: "Analytics & AI",
    summary:
      "ETL, KPI tiles, drill-downs, voice capture, intent extraction, pgvector document search.",
    available: true,
  },
  [Suite.AID]: {
    code: Suite.AID,
    name: "AI Defect Management",
    summary:
      "Loom-state fabric grading (4-point), vision QC, voice-reported defect logging, anomaly detection.",
    available: true,
  },
  [Suite.CHM]: {
    code: Suite.CHM,
    name: "Specialty Chemicals",
    summary:
      "Goulston specialty-chemical edition: formulation lifecycle, controlled batch manufacturing, QA release & COA, regulatory document control (SDS/TDS), customer technical service, and the laboratory / experimentation workbench.",
    available: true,
  },
};
