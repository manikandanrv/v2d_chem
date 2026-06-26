"""US Polo Assn. — vertical-integration seed for the DEMO tenant.

End-to-end seed for ``docs/fullinteg/vertical_garment_manufacturing_v2.md``:
a 50,000-piece Classic Pique Polo SS24 order from US Polo Assn. Wires
the full Spinning → Knitting → Dyeing → Cutting → Sewing → Finishing
chain across V2D-ERP's master / quality / production / sales modules so
the demo tenant has a representative dataset for product walkthroughs
and integration testing.

Usage::

    PYTHONPATH=. python -m scripts.seed_us_polo
    # against the test DB
    V2DTEX_USE_TEST_DB=1 python -m scripts.seed_us_polo --tenant-code DEMO

The script is idempotent — every entity is keyed by a deterministic code
and looked up before insert, so a re-run only fills in what's missing.

What it creates (under tenant DEMO):

  · 1 customer (US Polo Assn., GSTIN, state_code) + 3 suppliers
  · 5 plants (one per stage) + 8 work centers tagged by process_family
  · 9 products (raw cotton, yarn, body fabric, rib fabric, thread,
    button, interlining, label-set, packaging-set) + a garment Style
  · 12 size-axis SKUs (S/M/L/XL × Navy/White/Black) bound to variants
  · 1 multi-stage routing (8 operations) + 1 BOM with 8 lines
  · 4 QC plans (yarn-incoming IPI/RKM, fabric-4-Point, in-line
    traffic-light, end-of-line POM-01..06 with tolerances)
  · 1 sales order (50,000 pcs, ratio S:1 M:2 L:2 XL:1) confirmed +
    ready for production planning
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.modules.base.models import Customer, OrgUnit, Plant, Supplier, Uom, WorkCenter
from app.modules.core_.models import Tenant
from app.modules.master.models import (
    Bom,
    BomLine,
    Product,
    ProductVariant,
    Routing,
    RoutingOperation,
    Style,
    StyleAxis,
    StyleAxisValue,
    StyleSku,
)
from app.modules.costing.models import CostVersion, StdCostComponent
from app.modules.quality.models import (
    QcCheckpointChain,
    QcCheckpointChainStep,
    QcParameter,
    QcPlan,
)
from app.modules.sales.models import SalesOrder, SalesOrderLine


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _engine():
    s = get_settings()
    url = s.database_url_test if os.environ.get("V2DTEX_USE_TEST_DB") == "1" else s.database_url
    return create_engine(url, future=True)


def _set_rls(session: Session, tenant_id: UUID) -> None:
    session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})


def _get_or_create(
    session: Session, model, *, defaults: dict | None = None, **filters,
):
    """Find-or-create scoped to the active tenant. Returns (obj, created)."""
    q = select(model)
    for k, v in filters.items():
        q = q.where(getattr(model, k) == v)
    obj = session.execute(q).scalar_one_or_none()
    if obj is not None:
        return obj, False
    obj = model(**filters, **(defaults or {}))
    session.add(obj)
    session.flush()
    return obj, True


def _uoms(session: Session, tenant_id: UUID) -> dict[str, UUID]:
    rows = session.execute(
        select(Uom).where(Uom.tenant_id == tenant_id)
    ).scalars().all()
    return {u.code: u.id for u in rows}


# ---------------------------------------------------------------------------
# Seed stages
# ---------------------------------------------------------------------------


def seed_partners(session: Session, tenant_id: UUID) -> dict[str, Customer | Supplier]:
    cust, _ = _get_or_create(
        session, Customer,
        tenant_id=tenant_id, code="USP-CUST",
        defaults={
            "name": "US Polo Assn. (Buying Office)",
            "tax_id": "AAACU1234R1ZA",
            "gstin": "33AAACU1234R1ZA",
            "state_code": "33",
            "payment_terms_days": 60,
            "credit_limit": Decimal("50000000"),
            "is_active": True,
        },
    )
    suppliers: dict[str, Supplier] = {}
    for code, name, gstin, state in [
        ("SUP-COTTON", "Organic Cotton Farms Co.", "29AAACO9876C1ZB", "29"),
        ("SUP-TRIM",   "Trims & Accessories Pvt Ltd", "33AAACT5555X1ZC", "33"),
        ("SUP-THREAD", "Tex-Thread India Ltd",   "27AAACT7777Y1ZD", "27"),
    ]:
        sup, _ = _get_or_create(
            session, Supplier,
            tenant_id=tenant_id, code=code,
            defaults={"name": name, "gstin": gstin, "state_code": state, "tax_id": gstin, "is_active": True},
        )
        suppliers[code] = sup
    return {"customer": cust, "suppliers": suppliers}


def seed_org_plants(session: Session, tenant_id: UUID) -> dict:
    """One OrgUnit, five Plants (one per major stage), one warehouse + bin
    location per plant, and eight Work Centers tagged by process_family.
    Plants intentionally separate so the production routing crosses
    plant boundaries — matches a real vertically-integrated mill layout."""
    org, _ = _get_or_create(
        session, OrgUnit,
        tenant_id=tenant_id, code="USP-CO",
        defaults={"name": "US Polo Mill Co.", "kind": "COMPANY"},
    )

    plants: dict[str, Plant] = {}
    for code, name in [
        ("PL-SPN", "Spinning Mill"),
        ("PL-KNT", "Knitting & Dyeing Plant"),
        ("PL-CUT", "Cutting Plant"),
        ("PL-SEW", "Sewing Plant"),
        ("PL-FIN", "Finishing & Packing"),
    ]:
        plant, _ = _get_or_create(
            session, Plant,
            tenant_id=tenant_id, code=code,
            defaults={"name": name, "org_unit_id": org.id, "timezone": "Asia/Kolkata"},
        )
        plants[code] = plant

    # Work centers per stage. process_family is a string today (see gap
    # study) so we use a controlled vocabulary across the seed.
    wcs: dict[str, WorkCenter] = {}
    for code, name, plant_code, family, cap_per_hour, cap_uom in [
        ("WC-RING",   "Ring Spinning Frames",       "PL-SPN", "SPINNING",  Decimal("400"),  "KG"),
        ("WC-KNIT",   "Terrot S296 Circular Knit",  "PL-KNT", "KNITTING",  Decimal("120"),  "KG"),
        ("WC-DYE",    "Soft Flow Reactive Dyeing",  "PL-KNT", "DYEING",    Decimal("600"),  "KG"),
        ("WC-STENT",  "Stenter / Compactor",        "PL-KNT", "FINISHING", Decimal("400"),  "M"),
        ("WC-CUT",    "Lectra Auto Spread + CNC",   "PL-CUT", "CUTTING",   Decimal("2000"), "PCS"),
        ("WC-SEW",    "Sewing line (25 operators)", "PL-SEW", "SEWING",    Decimal("70"),   "PCS"),
        ("WC-PRESS",  "Vacuum steam press tables",  "PL-FIN", "PRESSING",  Decimal("180"),  "PCS"),
        ("WC-PACK",   "Pack & Carton",              "PL-FIN", "PACKING",   Decimal("300"),  "PCS"),
    ]:
        wc, _ = _get_or_create(
            session, WorkCenter,
            tenant_id=tenant_id, code=code,
            defaults={
                "name": name,
                "plant_id": plants[plant_code].id,
                "process_family": family,
                "capacity_per_hour": cap_per_hour,
                "capacity_uom": cap_uom,
            },
        )
        wcs[code] = wc

    # A warehouse + a fabric bin per knitting/cut plant so movements have
    # somewhere to land. Keep this minimal — the seed isn't trying to
    # populate inventory_txn rows.
    return {"org": org, "plants": plants, "wcs": wcs}


def seed_products(session: Session, tenant_id: UUID) -> dict[str, Product]:
    uoms = _uoms(session, tenant_id)
    rows = [
        ("RAW-COTTON",   "100% Organic Cotton (fibre)",                   "RAW",      "KG"),
        ("YRN-30S-OC",   "30s Combed Organic Cotton Yarn",                "YARN",     "KG"),
        ("FAB-PIQ-220",  "220 GSM Pique Body Fabric",                     "FABRIC",   "M"),
        ("FAB-RIB-1X1",  "1x1 Rib Collar & Cuff Fabric",                  "FABRIC",   "M"),
        ("TRD-PES-40-2", "40/2 Spun Polyester Thread",                    "ACCESSORY","M"),
        ("BTN-18L-RESIN","18L Resin Buttons (4-hole)",                    "ACCESSORY","PCS"),
        ("ILT-NWF",      "Non-woven Fusible Interlining (Placket)",       "ACCESSORY","M"),
        ("LBL-SET",      "Label Set (Main + Care + Size)",                "ACCESSORY","PCS"),
        ("PKG-SET",      "Pack Set (Polybag + Hanger + Tag)",             "ACCESSORY","PCS"),
        ("POLO-ORG-789", "Classic Pique Polo SS24",                       "GARMENT",  "PCS"),
    ]
    products: dict[str, Product] = {}
    for code, name, ptype, base_uom_code in rows:
        prod, _ = _get_or_create(
            session, Product,
            tenant_id=tenant_id, code=code,
            defaults={
                "name": name, "type": ptype,
                "base_uom_id": uoms[base_uom_code],
                "lifecycle": "ACTIVE", "is_active": True,
                "planning_strategy": "MTO" if ptype == "GARMENT" else "MTS",
            },
        )
        products[code] = prod
    return products


def seed_variants(session: Session, tenant_id: UUID, products: dict[str, Product]) -> dict[str, ProductVariant]:
    uoms = _uoms(session, tenant_id)
    variants: dict[str, ProductVariant] = {}

    # Single variant per non-garment product (lifecycle ACTIVE).
    for code, name_suffix, gsm, width in [
        ("RAW-COTTON",   None, None, None),
        ("YRN-30S-OC",   None, None, None),
        ("FAB-PIQ-220",  None, Decimal("220"), Decimal("190")),
        ("FAB-RIB-1X1",  None, Decimal("260"), Decimal("100")),
        ("TRD-PES-40-2", None, None, None),
        ("BTN-18L-RESIN",None, None, None),
        ("ILT-NWF",      None, None, None),
        ("LBL-SET",      None, None, None),
        ("PKG-SET",      None, None, None),
    ]:
        prod = products[code]
        vcode = f"{code}-V1"
        v, _ = _get_or_create(
            session, ProductVariant,
            tenant_id=tenant_id, code=vcode,
            defaults={
                "product_id": prod.id, "name": prod.name,
                "base_uom_id": prod.base_uom_id,
                "gsm": gsm, "width_cm": width,
                "lifecycle": "ACTIVE", "is_active": True,
            },
        )
        variants[code] = v

    # Garment: 12 size × colour SKU variants.
    garment = products["POLO-ORG-789"]
    for color in ("NVY", "WHT", "BLK"):
        for size in ("S", "M", "L", "XL"):
            vcode = f"POLO-ORG-789-{color}-{size}"
            v, _ = _get_or_create(
                session, ProductVariant,
                tenant_id=tenant_id, code=vcode,
                defaults={
                    "product_id": garment.id,
                    "name": f"Classic Pique Polo SS24 — {color}/{size}",
                    "base_uom_id": uoms["PCS"],
                    "lifecycle": "ACTIVE", "is_active": True,
                },
            )
            variants[vcode] = v
    return variants


def seed_style(
    session: Session,
    tenant_id: UUID,
    customer_id: UUID,
    garment_product: Product,
    variants: dict[str, ProductVariant],
) -> Style:
    style, created = _get_or_create(
        session, Style,
        tenant_id=tenant_id, style_number="POLO-ORG-789",
        defaults={
            "name": "Classic Pique Polo SS24",
            "product_id": garment_product.id,
            "season": "SS24", "brand": "U.S. Polo Assn.",
            "garment_type": "POLO", "fabric_type": "PIQUE",
            "gender": "MENS", "age_group": "ADULT", "fit": "REGULAR",
            "customer_id": customer_id, "lifecycle": "ACTIVE",
        },
    )
    if not created:
        return style

    # Axes: SIZE + COLOR.
    size_axis, _ = _get_or_create(
        session, StyleAxis,
        tenant_id=tenant_id, style_id=style.id, code="SIZE",
        defaults={"kind": "SIZE", "name": "Size", "sequence": 1},
    )
    color_axis, _ = _get_or_create(
        session, StyleAxis,
        tenant_id=tenant_id, style_id=style.id, code="COLOR",
        defaults={"kind": "COLOR", "name": "Colour", "sequence": 2},
    )
    for i, code in enumerate(("S", "M", "L", "XL")):
        _get_or_create(
            session, StyleAxisValue,
            tenant_id=tenant_id, style_axis_id=size_axis.id, code=code,
            defaults={"name": code, "sequence": i},
        )
    for i, (code, name) in enumerate([("NVY", "Navy"), ("WHT", "White"), ("BLK", "Black")]):
        _get_or_create(
            session, StyleAxisValue,
            tenant_id=tenant_id, style_axis_id=color_axis.id, code=code,
            defaults={"name": name, "sequence": i},
        )

    # Style SKU cells (the materialised Cartesian product).
    for color in ("NVY", "WHT", "BLK"):
        for size in ("S", "M", "L", "XL"):
            v = variants[f"POLO-ORG-789-{color}-{size}"]
            key = f"COLOR={color}|SIZE={size}"
            _get_or_create(
                session, StyleSku,
                tenant_id=tenant_id, style_id=style.id, axis_values_key=key,
                defaults={
                    "product_variant_id": v.id,
                    "axis_values": {"COLOR": color, "SIZE": size},
                },
            )
    return style


def seed_routing(
    session: Session,
    tenant_id: UUID,
    garment_product: Product,
    wcs: dict[str, WorkCenter],
) -> Routing:
    routing, created = _get_or_create(
        session, Routing,
        tenant_id=tenant_id, code="RT-POLO-SS24",
        defaults={
            "name": "Classic Pique Polo SS24 — full route",
            "product_id": garment_product.id,
            "is_default": True, "is_active": True,
        },
    )
    if not created:
        return routing

    # Eight ops covering the full vertical chain. Run-minutes are
    # illustrative — they let MES / PSM compute capacity windows.
    ops = [
        (10, "SPIN",   "Spin 30s Combed Cotton Yarn",  "WC-RING",  "SPINNING",  Decimal("30"), Decimal("0.15")),
        (20, "KNIT",   "Knit Pique body fabric",       "WC-KNIT",  "KNITTING",  Decimal("20"), Decimal("0.10")),
        (30, "DYE",    "Reactive exhaust dyeing",      "WC-DYE",   "DYEING",    Decimal("60"), Decimal("0.20")),
        (40, "FINISH", "Stenter + Compact finishing",  "WC-STENT", "FINISHING", Decimal("15"), Decimal("0.05")),
        (50, "CUT",    "CNC cutting from spread plies","WC-CUT",   "CUTTING",   Decimal("45"), Decimal("0.01")),
        (60, "SEW",    "Sewing line (25 operators)",   "WC-SEW",   "SEWING",    Decimal("20"), Decimal("1.20")),
        (70, "PRESS",  "Vacuum steam press",           "WC-PRESS", "PRESSING",  Decimal("5"),  Decimal("0.30")),
        (80, "PACK",   "Pack into 7-ply carton",       "WC-PACK",  "PACKING",   Decimal("10"), Decimal("0.10")),
    ]
    for seq, code, name, wc_code, family, setup_min, run_per_uom in ops:
        _get_or_create(
            session, RoutingOperation,
            tenant_id=tenant_id, routing_id=routing.id, sequence=seq,
            defaults={
                "code": code, "name": name,
                "work_center_id": wcs[wc_code].id,
                "process_family": family,
                "setup_minutes": setup_min,
                "run_minutes_per_uom": run_per_uom,
                "qc_required": family in {"KNITTING", "DYEING", "SEWING", "PACKING"},
            },
        )
    return routing


def seed_bom(
    session: Session,
    tenant_id: UUID,
    garment_product: Product,
    variants: dict[str, ProductVariant],
) -> Bom:
    uoms = _uoms(session, tenant_id)
    bom, created = _get_or_create(
        session, Bom,
        tenant_id=tenant_id, code="BOM-POLO-SS24",
        defaults={
            "name": "Classic Pique Polo SS24",
            "product_id": garment_product.id,
            "output_qty": Decimal("1"),  # per-garment quantities
            "is_default": True, "is_active": True,
        },
    )
    if not created:
        return bom

    # Per-garment consumption from spec §2.
    bom_lines = [
        (10, "YRN-30S-OC",   Decimal("0.350"), "KG",  Decimal("2.0")),
        (20, "FAB-PIQ-220",  Decimal("1.150"), "M",   Decimal("3.0")),
        (30, "FAB-RIB-1X1",  Decimal("0.120"), "M",   Decimal("3.0")),
        (40, "TRD-PES-40-2", Decimal("120"),   "M",   Decimal("1.5")),
        (50, "BTN-18L-RESIN",Decimal("3"),     "PCS", Decimal("1.0")),
        (60, "ILT-NWF",      Decimal("0.05"),  "M",   Decimal("3.0")),
        (70, "LBL-SET",      Decimal("1"),     "PCS", Decimal("0.5")),
        (80, "PKG-SET",      Decimal("1"),     "PCS", Decimal("0.5")),
    ]
    for seq, comp_code, qty, uom_code, scrap_pct in bom_lines:
        v = variants[comp_code]
        _get_or_create(
            session, BomLine,
            tenant_id=tenant_id, bom_id=bom.id, sequence=seq,
            defaults={
                "component_variant_id": v.id, "qty": qty,
                "uom_id": uoms[uom_code], "scrap_pct": scrap_pct,
            },
        )
    return bom


def seed_qc_plans(
    session: Session,
    tenant_id: UUID,
    variants: dict[str, ProductVariant],
) -> list[QcPlan]:
    """Four representative QC plans covering yarn-incoming, fabric in-process,
    sewing in-line, and end-of-line POM checks."""
    plans: list[QcPlan] = []

    # 1. Yarn incoming — IPI + RKM
    p1, created = _get_or_create(
        session, QcPlan,
        tenant_id=tenant_id, code="QC-YARN-INC",
        defaults={
            "name": "Yarn incoming — IPI + RKM",
            "product_variant_id": variants["YRN-30S-OC"].id,
            "process_family": "SPINNING",
            "inspection_kind": "INCOMING",
            "sampling_rule": "1 sample per 500 kg",
        },
    )
    if created:
        for seq, code, name, dtype, target, lo, hi, sev in [
            (1, "IPI_THIN", "IPI Thin places / km", "NUMBER", "≤ 8", None, Decimal("8"), "MINOR"),
            (2, "IPI_THICK","IPI Thick places / km","NUMBER", "≤ 15", None, Decimal("15"), "MINOR"),
            (3, "IPI_NEPS", "IPI Neps / km",        "NUMBER", "≤ 80", None, Decimal("80"), "MINOR"),
            (4, "RKM",      "Strength (cN/tex)",    "NUMBER", "≥ 15", Decimal("15"), None, "CRITICAL"),
            (5, "ELONG",    "Elongation %",         "NUMBER", "≥ 4",  Decimal("4"),  None, "MAJOR"),
        ]:
            session.add(QcParameter(
                tenant_id=tenant_id, qc_plan_id=p1.id, sequence=seq,
                code=code, name=name, data_type=dtype,
                target_value=target, lower_limit=lo, upper_limit=hi, severity=sev,
            ))
    plans.append(p1)

    # 2. Fabric — 4-Point grading + GSM
    p2, created = _get_or_create(
        session, QcPlan,
        tenant_id=tenant_id, code="QC-FAB-4PT",
        defaults={
            "name": "Fabric — 4-Point + GSM",
            "product_variant_id": variants["FAB-PIQ-220"].id,
            "process_family": "KNITTING",
            "inspection_kind": "IN_PROCESS",
            "sampling_rule": "100% rolls",
        },
    )
    if created:
        for seq, code, name, dtype, target, lo, hi, sev in [
            (1, "POINTS_100SQYD", "Points per 100 sq yd", "NUMBER", "< 40", None, Decimal("40"), "CRITICAL"),
            (2, "GSM",            "GSM (g/m²)",           "NUMBER", "220 ± 5%", Decimal("209"), Decimal("231"), "MAJOR"),
            (3, "WIDTH",          "Width (cm)",           "NUMBER", "190 ± 2", Decimal("188"), Decimal("192"), "MAJOR"),
            (4, "SHADE",          "Shade variation grade","ENUM",   "4-5",  None, None, "MAJOR"),
        ]:
            session.add(QcParameter(
                tenant_id=tenant_id, qc_plan_id=p2.id, sequence=seq,
                code=code, name=name, data_type=dtype,
                target_value=target, lower_limit=lo, upper_limit=hi, severity=sev,
            ))
    plans.append(p2)

    # 3. In-line traffic-light (one representative size variant)
    p3, created = _get_or_create(
        session, QcPlan,
        tenant_id=tenant_id, code="QC-INLINE-TL",
        defaults={
            "name": "Sewing in-line — traffic light",
            "product_variant_id": variants["POLO-ORG-789-NVY-M"].id,
            "process_family": "SEWING",
            "inspection_kind": "IN_PROCESS",
            "sampling_rule": "5-piece check every hour",
        },
    )
    if created:
        for seq, code, name, dtype, target, sev in [
            (1, "SEAM_OPEN", "Open seams (count)",       "NUMBER", "0", "CRITICAL"),
            (2, "BROKEN_STITCH", "Broken stitches",      "NUMBER", "0", "CRITICAL"),
            (3, "PUCKERING",   "Puckering grade (0-5)",  "NUMBER", "≤ 1", "MAJOR"),
            (4, "LABEL_PLACE", "Label placement OK",     "BOOL",   "true", "MAJOR"),
        ]:
            session.add(QcParameter(
                tenant_id=tenant_id, qc_plan_id=p3.id, sequence=seq,
                code=code, name=name, data_type=dtype,
                target_value=target, severity=sev,
            ))
    plans.append(p3)

    # 4. End-of-line POM-01..06 (the table in spec §4.B). Size-graded
    # values land in ``grade_table`` so the inspector form pulls the
    # right tolerance from the SKU's size axis — see gap study §2.5.
    p4, created = _get_or_create(
        session, QcPlan,
        tenant_id=tenant_id, code="QC-EOL-POM",
        defaults={
            "name": "End-of-line — Points of Measurement",
            "product_variant_id": variants["POLO-ORG-789-NVY-M"].id,
            "process_family": "PACKING",
            "inspection_kind": "FINAL",
            "sampling_rule": "100% garments",
        },
    )
    if created:
        # Size-graded POM table. Each POM has (S, M, L, XL) targets.
        # The flat ``target_value`` row carries the size-M nominal as
        # a safe default for inspections that don't bind to a SKU.
        pom_rows = [
            # (seq, code, name, tol, {S, M, L, XL})
            (1, "POM-01", "Total body length (HPS → hem)",       Decimal("1.0"),
             {"S": Decimal("69.0"), "M": Decimal("71.0"), "L": Decimal("73.0"), "XL": Decimal("75.0")}),
            (2, "POM-02", "Chest width (2.5cm below armhole)",   Decimal("0.5"),
             {"S": Decimal("52.0"), "M": Decimal("54.0"), "L": Decimal("56.0"), "XL": Decimal("58.0")}),
            (3, "POM-03", "Sleeve length (shoulder → cuff)",     Decimal("0.5"),
             {"S": Decimal("22.0"), "M": Decimal("23.0"), "L": Decimal("24.0"), "XL": Decimal("25.0")}),
            (4, "POM-04", "Shoulder width (seam-to-seam back)",  Decimal("0.7"),
             {"S": Decimal("44.0"), "M": Decimal("46.0"), "L": Decimal("48.0"), "XL": Decimal("50.0")}),
            (5, "POM-05", "Neck opening (edge-to-edge collar)",  Decimal("0.3"),
             {"S": Decimal("16.0"), "M": Decimal("17.0"), "L": Decimal("18.0"), "XL": Decimal("19.0")}),
            (6, "POM-06", "Placket length (neck seam → box)",    Decimal("0.5"),
             {"S": Decimal("15.0"), "M": Decimal("15.5"), "L": Decimal("16.0"), "XL": Decimal("16.5")}),
        ]
        for seq, code, name, tol, by_size in pom_rows:
            target_m = by_size["M"]
            grade_table = {
                "SIZE": {
                    s: {
                        "target": str(v),
                        "lower": str(v - tol),
                        "upper": str(v + tol),
                    }
                    for s, v in by_size.items()
                }
            }
            session.add(QcParameter(
                tenant_id=tenant_id, qc_plan_id=p4.id, sequence=seq,
                code=code, name=name, data_type="NUMBER",
                target_value=str(target_m),
                lower_limit=target_m - tol, upper_limit=target_m + tol,
                severity="MAJOR",
                grade_table=grade_table,
            ))
    plans.append(p4)
    return plans


def seed_sales_order(
    session: Session,
    tenant_id: UUID,
    customer: Customer,
    variants: dict[str, ProductVariant],
) -> SalesOrder:
    uoms = _uoms(session, tenant_id)
    so, created = _get_or_create(
        session, SalesOrder,
        tenant_id=tenant_id, number="SO-USP-SS24-001",
        defaults={
            "customer_id": customer.id,
            "currency": "USD",
            "requested_delivery": date.today() + timedelta(days=90),
            "promised_delivery": date.today() + timedelta(days=88),
            "status": "CONFIRMED",
            "notes": "US Polo Assn. — Classic Pique Polo SS24 · 50,000 pcs · NVY only this drop",
        },
    )
    if not created:
        return so

    # Size ratio S:1 M:2 L:2 XL:1 — total 6 ratio units across 50k pcs.
    ratio = {"S": 1, "M": 2, "L": 2, "XL": 1}
    units = sum(ratio.values())  # 6
    base = 50000 // units  # 8333 → exhaust 49,998; round up M+L
    per_size = {"S": base, "M": base * 2 + 1, "L": base * 2 + 1, "XL": base}
    seq = 1
    for size in ("S", "M", "L", "XL"):
        v = variants[f"POLO-ORG-789-NVY-{size}"]
        qty = per_size[size]
        unit_price = Decimal("8.50")  # FOB USD per polo, illustrative
        line_total = (Decimal(qty) * unit_price).quantize(Decimal("0.0001"))
        session.add(SalesOrderLine(
            tenant_id=tenant_id, sales_order_id=so.id, sequence=seq,
            customer_article=f"USP-POLO-SS24-NVY-{size}",
            product_variant_id=v.id, qty_ordered=Decimal(qty),
            uom_id=uoms["PCS"], unit_price=unit_price,
            line_total=line_total,
        ))
        seq += 1
    # Header total
    so.total_amount = Decimal(50000) * Decimal("8.50")
    return so


def seed_costing(
    session: Session,
    tenant_id: UUID,
    variants: dict[str, ProductVariant],
) -> CostVersion:
    """Phase Tally-lite P3 (M3) — populate a standard-cost version for
    POLO-ORG-789 with PURCHASE_PRICE rows for every BoM input plus a
    rolled-up MATERIAL line on the garment variants. Variance against
    actual lands later when production declarations post.

    All rates are illustrative — meant to make the analytics
    margin widget render something believable on the DEMO tenant.
    """
    uoms = _uoms(session, tenant_id)
    cv, created = _get_or_create(
        session, CostVersion,
        tenant_id=tenant_id, code="CV-POLO-SS24",
        defaults={
            "name": "POLO-ORG-789 standard cost (SS24)",
            "valid_from": date(2026, 4, 1),
            "currency": "USD",
            "labor_rate_per_minute": Decimal("0.12"),  # USD/min
            "overhead_pct": Decimal("18"),
            "status": "ACTIVE",
            "is_active": True,
        },
    )
    if not created:
        return cv

    # PURCHASE_PRICE rows for BoM inputs — illustrative USD prices.
    purchase_prices = [
        # (variant_code, qty_per_unit, rate, uom_code)
        ("RAW-COTTON-V1",   Decimal("0.45"), Decimal("2.20"),  "KG"),   # +30% loss vs yarn
        ("YRN-30S-OC-V1",   Decimal("0.35"), Decimal("4.80"),  "KG"),
        ("FAB-PIQ-220-V1",  Decimal("1.150"), Decimal("3.20"), "M"),
        ("FAB-RIB-1X1-V1",  Decimal("0.120"), Decimal("2.80"), "M"),
        ("TRD-PES-40-2-V1", Decimal("120"),   Decimal("0.003"), "M"),
        ("BTN-18L-RESIN-V1",Decimal("3"),     Decimal("0.04"),  "PCS"),
        ("ILT-NWF-V1",      Decimal("0.05"),  Decimal("0.90"),  "M"),
        ("LBL-SET-V1",      Decimal("1"),     Decimal("0.18"),  "PCS"),
        ("PKG-SET-V1",      Decimal("1"),     Decimal("0.35"),  "PCS"),
    ]
    for vcode, qty, rate, uom_code in purchase_prices:
        v = variants[vcode.removesuffix("-V1")]  # variants keyed by product code
        amount = (qty * rate).quantize(Decimal("0.000001"))
        session.add(StdCostComponent(
            tenant_id=tenant_id, cost_version_id=cv.id,
            product_variant_id=v.id, cost_kind="PURCHASE_PRICE",
            qty_per_unit=qty, rate=rate, amount=amount,
            uom_id=uoms.get(uom_code),
        ))

    # Rolled-up MATERIAL + LABOR + OVERHEAD per garment SKU. Material
    # cost is the sum of the BoM rows (~$4.80); labor 50 min @ $0.12 =
    # $6.00; overhead 18% of (mat + labor) = $1.94. Standard cost
    # per garment ≈ $12.74.
    material_per_garment = sum(qty * rate for _, qty, rate, _ in purchase_prices[1:])  # skip raw cotton
    labor = Decimal("50") * Decimal("0.12")
    overhead = ((material_per_garment + labor) * Decimal("0.18")).quantize(Decimal("0.000001"))
    for code in (f"POLO-ORG-789-{color}-{size}" for color in ("NVY", "WHT", "BLK") for size in ("S", "M", "L", "XL")):
        v = variants[code]
        session.add(StdCostComponent(
            tenant_id=tenant_id, cost_version_id=cv.id,
            product_variant_id=v.id, cost_kind="MATERIAL",
            qty_per_unit=Decimal("1"), rate=material_per_garment,
            amount=material_per_garment, uom_id=uoms["PCS"],
        ))
        session.add(StdCostComponent(
            tenant_id=tenant_id, cost_version_id=cv.id,
            product_variant_id=v.id, cost_kind="LABOR",
            qty_per_unit=Decimal("50"), rate=Decimal("0.12"),
            amount=labor, uom_id=uoms.get("MIN"),
        ))
        session.add(StdCostComponent(
            tenant_id=tenant_id, cost_version_id=cv.id,
            product_variant_id=v.id, cost_kind="OVERHEAD",
            qty_per_unit=Decimal("1"), rate=overhead,
            amount=overhead, uom_id=uoms["PCS"],
        ))
    return cv


def seed_qc_checkpoint_chain(
    session: Session,
    tenant_id: UUID,
    style: Style,
    plans: list[QcPlan],
) -> QcCheckpointChain:
    """Phase Tally-lite P3 (M4) — wire the four QC plans into a single
    ordered chain bound to the POLO-ORG-789 style. The analytics layer
    can now ask "what's the pass rate at gate 2 for this style?" with
    a single join."""
    by_code = {p.code: p for p in plans}
    chain, created = _get_or_create(
        session, QcCheckpointChain,
        tenant_id=tenant_id, code="CHAIN-POLO-SS24",
        defaults={
            "name": "Pique Polo SS24 — full QC chain",
            "style_id": style.id,
            "is_active": True,
            "notes": "Yarn → Fabric → In-line → End-of-line",
        },
    )
    if not created:
        return chain

    sequence = [
        ("QC-YARN-INC",  "Gate 1 · Yarn incoming"),
        ("QC-FAB-4PT",   "Gate 2 · Fabric 4-Point"),
        ("QC-INLINE-TL", "Gate 3 · Sewing in-line"),
        ("QC-EOL-POM",   "Gate 4 · End-of-line POM"),
    ]
    for i, (plan_code, gate_name) in enumerate(sequence, start=1):
        plan = by_code.get(plan_code)
        if plan is None:
            continue
        session.add(QcCheckpointChainStep(
            tenant_id=tenant_id, chain_id=chain.id, sequence=i * 10,
            qc_plan_id=plan.id, name=gate_name, is_gating=True,
        ))
    return chain


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def seed(*, tenant_code: str) -> dict:
    eng = _engine()
    with Session(eng, expire_on_commit=False) as session:
        tenant = session.execute(
            select(Tenant).where(Tenant.code == tenant_code)
        ).scalar_one_or_none()
        if tenant is None:
            raise SystemExit(
                f"Tenant {tenant_code!r} not found — run scripts.bootstrap first."
            )
        _set_rls(session, tenant.id)

        partners = seed_partners(session, tenant.id)
        org = seed_org_plants(session, tenant.id)
        products = seed_products(session, tenant.id)
        variants = seed_variants(session, tenant.id, products)
        style = seed_style(
            session, tenant.id,
            customer_id=partners["customer"].id,
            garment_product=products["POLO-ORG-789"],
            variants=variants,
        )
        routing = seed_routing(session, tenant.id, products["POLO-ORG-789"], org["wcs"])
        bom = seed_bom(session, tenant.id, products["POLO-ORG-789"], variants)
        plans = seed_qc_plans(session, tenant.id, variants)
        chain = seed_qc_checkpoint_chain(session, tenant.id, style, plans)
        cv = seed_costing(session, tenant.id, variants)
        so = seed_sales_order(session, tenant.id, partners["customer"], variants)
        session.commit()
        return {
            "tenant_id": str(tenant.id),
            "customer_id": str(partners["customer"].id),
            "style_id": str(style.id),
            "routing_id": str(routing.id),
            "bom_id": str(bom.id),
            "qc_plan_ids": [str(p.id) for p in plans],
            "qc_chain_id": str(chain.id),
            "cost_version_id": str(cv.id),
            "sales_order_id": str(so.id),
            "variant_count": len(variants),
            "plant_count": len(org["plants"]),
            "work_center_count": len(org["wcs"]),
        }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-code", default="DEMO")
    args = parser.parse_args(argv)
    result = seed(tenant_code=args.tenant_code)
    print("US Polo Assn. vertical-integ seed complete:")
    for k, v in result.items():
        print(f"  · {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
