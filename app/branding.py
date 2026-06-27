"""Single source of truth for the V2D-ERP brand and its modular suites.

The product is sold as **V2D-ERP**, an integrated suite that bundles
seven à-la-carte product lines. Each suite owns one or more FastAPI
modules (see ``modules`` below). Other parts of the codebase
(OpenAPI tags, license gating, documentation generation, marketing
metadata) read from this module rather than hard-coding strings.

See ``docs/rebranding_plan.md`` §2 for the full module → suite map.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


PRODUCT_NAME = "V2D-ERP"
PRODUCT_TAGLINE = "Modular cloud ERP — Voice2Data"
PRODUCT_VERSION = "0.1.0"
VENDOR = "Voice2Data"


class Suite(str, Enum):
    """Each value is the public-facing SKU code customers buy."""

    ERP = "V2D-ERP"
    PPQ = "V2D-PPQ"
    MMI = "V2D-MMI"
    ANC = "V2D-ANC"
    HRM = "V2D-HRM"
    SNM = "V2D-SNM"
    AAI = "V2D-AAI"
    AID = "V2D-AID"
    CHM = "V2D-CHM"


@dataclass(frozen=True)
class SuiteSpec:
    code: Suite
    name: str
    summary: str
    modules: tuple[str, ...]
    available: bool = True


SUITES: dict[Suite, SuiteSpec] = {
    Suite.ERP: SuiteSpec(
        code=Suite.ERP,
        name="V2D-ERP",
        summary="Integrated ERP — umbrella suite covering all modules.",
        modules=(),  # umbrella — bundles every other suite
    ),
    Suite.PPQ: SuiteSpec(
        code=Suite.PPQ,
        name="Production Planning & Quality",
        summary="Manufacturing core: orders, MRP, scheduling, MES capture, "
        "QC plans, maintenance, BoM/routing/recipe master data, "
        "cutting room.",
        modules=(
            "production",
            "planning",
            "quality",
            "mes",
            "costing",
            "maintenance",
            "workflow",
            "cutting",
            # The BoM/routing/recipe halves of master are PPQ-owned;
            # the Python module is shared with SNM.
            "master",
        ),
    ),
    Suite.MMI: SuiteSpec(
        code=Suite.MMI,
        name="Materials Management & Inventory",
        summary="Inventory, lots, locations, traceability, purchase requisitions, "
        "RFQs, POs, GRNs.",
        modules=("inventory", "purchase"),
    ),
    Suite.ANC: SuiteSpec(
        code=Suite.ANC,
        name="Accounting & Controls",
        summary="AR, AP, GL, payments, period close, tag-based allocations, "
        "3-way invoice match.",
        modules=("finance",),
    ),
    Suite.HRM: SuiteSpec(
        code=Suite.HRM,
        name="Human Resource Management",
        summary="Employee master, skills, qualifications, labor bookings, "
        "shift assignments.",
        modules=("hr",),
    ),
    Suite.SNM: SuiteSpec(
        code=Suite.SNM,
        name="Sales & Merchandising",
        summary="Inquiry → quote → SO → release → shipment, customer master, "
        "style/spec/consumption-rule merchandising data, pricing engine.",
        modules=(
            "sales",
            # Style/spec/consumption-rule halves of master share the
            # Python module with PPQ.
            "master",
        ),
    ),
    Suite.AAI: SuiteSpec(
        code=Suite.AAI,
        name="Analytics & AI",
        summary="ETL, KPI tiles, drill-downs, voice capture, intent extraction, "
        "pgvector document search.",
        modules=("analytics", "ai"),
    ),
    Suite.AID: SuiteSpec(
        code=Suite.AID,
        name="AI Defect Management",
        summary="Loom-state fabric grading (4-point), vision QC, voice-reported "
        "defect logging, anomaly detection on production telemetry.",
        # R6 LS1-LS4 shipped — backend + web for loom-state QA.
        # Vision QC, voice defect, anomaly detection still on the roadmap.
        modules=("quality",),
        available=True,
    ),
    Suite.CHM: SuiteSpec(
        code=Suite.CHM,
        name="Specialty Chemicals",
        summary="Goulston specialty-chemical edition: formulation lifecycle, "
        "controlled batch manufacturing, QA release & COA, regulatory document "
        "control (SDS/TDS), customer technical service, and the laboratory / "
        "experimentation (application-development) workbench.",
        modules=(
            "formulation",
            "batch",
            "qa_release",
            "regulatory",
            "cts",
            "lab",
            "chem_ai",
        ),
        available=True,
    ),
}


def suite_for_module(module_name: str) -> Suite:
    """Return the *primary* suite that owns a given backend module.

    For the dual-owned ``master`` module we return PPQ as the primary
    owner (BoM / routing / recipe is the larger surface). The SNM
    half is exposed via routing-level tags rather than module-level
    ownership.
    """
    primary_owner: dict[str, Suite] = {
        "production": Suite.PPQ,
        "planning": Suite.PPQ,
        "quality": Suite.PPQ,
        "mes": Suite.PPQ,
        "costing": Suite.PPQ,
        "maintenance": Suite.PPQ,
        "workflow": Suite.PPQ,
        "master": Suite.PPQ,
        "cutting": Suite.PPQ,
        "inventory": Suite.MMI,
        "purchase": Suite.MMI,
        "finance": Suite.ANC,
        "hr": Suite.HRM,
        "sales": Suite.SNM,
        "analytics": Suite.AAI,
        "ai": Suite.AAI,
        # V2D-CHM — Specialty Chemicals edition (Goulston). Both the
        # Python module names and the hyphenated URL path heads map to
        # the suite so the license gate resolves either form.
        "formulation": Suite.CHM,
        "batch": Suite.CHM,
        "qa_release": Suite.CHM,
        "qa-release": Suite.CHM,
        "regulatory": Suite.CHM,
        "cts": Suite.CHM,
        "lab": Suite.CHM,
        "chem_ai": Suite.CHM,
        "chem-ai": Suite.CHM,
    }
    return primary_owner.get(module_name, Suite.ERP)


__all__ = [
    "PRODUCT_NAME",
    "PRODUCT_TAGLINE",
    "PRODUCT_VERSION",
    "VENDOR",
    "Suite",
    "SuiteSpec",
    "SUITES",
    "suite_for_module",
]
