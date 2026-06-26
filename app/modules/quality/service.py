"""Phase 1h services.

Spawn helpers (called from purchase + production services):

- ``spawn_inspection_for_grn_line`` creates an INCOMING inspection lot tied
  to the grn_line + the lot the GRN line just produced.
- ``spawn_inspection_for_operation`` creates an IN_PROCESS or FINAL lot
  tied to a production_operation.

Closing a passed inspection releases the underlying ``inventory.lot`` from
quarantine. A failed inspection leaves the lot quarantined; the caller can
raise a NonConformance + CAPA via the standard CRUD endpoints.
"""

from __future__ import annotations

from datetime import date as _date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as IM
from app.modules.purchase import models as PURM
from app.modules.production import models as PRDM
from app.modules.quality import models as M


def _resolve_qc_plan(
    session: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID | None,
    inspection_kind: str,
) -> M.QcPlan | None:
    """Pick the most-specific ACTIVE QC plan: variant-bound first, then
    process_family-only, then None."""
    candidates = session.execute(
        select(M.QcPlan).where(
            M.QcPlan.tenant_id == tenant_id,
            M.QcPlan.status == "ACTIVE",
            M.QcPlan.inspection_kind == inspection_kind,
        )
    ).scalars().all()
    if variant_id is not None:
        for p in candidates:
            if p.product_variant_id == variant_id:
                return p
    for p in candidates:
        if p.product_variant_id is None:
            return p
    return None


def spawn_inspection_for_grn_line(
    session: Session, *, tenant_id: UUID, grn_line_id: UUID
) -> M.InspectionLot:
    grn_line = session.get(PURM.GrnLine, grn_line_id)
    if grn_line is None or grn_line.tenant_id != tenant_id:
        raise NotFoundError("GRN line not found")
    plan = _resolve_qc_plan(
        session,
        tenant_id=tenant_id,
        variant_id=grn_line.product_variant_id,
        inspection_kind="INCOMING",
    )
    insp = M.InspectionLot(
        tenant_id=tenant_id,
        number=f"INS-IN-{uuid4().hex[:8].upper()}",
        qc_plan_id=plan.id if plan else None,
        kind="INCOMING",
        lot_id=grn_line.lot_id,
        grn_line_id=grn_line.id,
        product_variant_id=grn_line.product_variant_id,
        status="PLANNED",
    )
    session.add(insp)
    session.flush()
    return insp


def spawn_inspection_for_subcontract(
    session: Session, *, tenant_id: UUID, subcontract_id: UUID
) -> M.InspectionLot:
    """SC2 — raise an INCOMING inspection on subcontract return. Anchored
    to the returned lot if the job carries one; falls back to no lot.
    Plan resolution: variant-bound INCOMING first, then any INCOMING.
    Idempotent on the caller side — production.return_subcontract checks
    ``job.inspection_lot_id`` before calling this."""
    from app.modules.production import models as PRDM

    job = session.get(PRDM.SubcontractJob, subcontract_id)
    if job is None or job.tenant_id != tenant_id:
        raise NotFoundError("SubcontractJob not found")
    plan = _resolve_qc_plan(
        session,
        tenant_id=tenant_id,
        variant_id=job.product_variant_id,
        inspection_kind="INCOMING",
    )
    insp = M.InspectionLot(
        tenant_id=tenant_id,
        number=f"INS-SUB-{uuid4().hex[:8].upper()}",
        qc_plan_id=plan.id if plan else None,
        kind="INCOMING",
        lot_id=job.lot_id,
        product_variant_id=job.product_variant_id,
        status="PLANNED",
    )
    session.add(insp)
    session.flush()
    return insp


def spawn_inspection_for_operation(
    session: Session, *, tenant_id: UUID, operation_id: UUID, kind: str = "IN_PROCESS"
) -> M.InspectionLot:
    op = session.get(PRDM.ProductionOperation, operation_id)
    if op is None or op.tenant_id != tenant_id:
        raise NotFoundError("ProductionOperation not found")
    po = session.get(PRDM.ProductionOrder, op.production_order_id)
    variant_id = po.product_variant_id if po and po.tenant_id == tenant_id else None
    plan = _resolve_qc_plan(
        session, tenant_id=tenant_id, variant_id=variant_id, inspection_kind=kind
    )
    insp = M.InspectionLot(
        tenant_id=tenant_id,
        number=f"INS-{kind[:4]}-{uuid4().hex[:8].upper()}",
        qc_plan_id=plan.id if plan else None,
        kind=kind,
        lot_id=None,
        production_operation_id=operation_id,
        product_variant_id=variant_id,
        status="PLANNED",
    )
    session.add(insp)
    session.flush()
    return insp


def close_inspection(
    session: Session, *, tenant_id: UUID, payload: dict
) -> dict:
    insp = session.get(M.InspectionLot, payload["inspection_lot_id"])
    if insp is None or insp.tenant_id != tenant_id:
        raise NotFoundError("InspectionLot not found")
    if insp.status in ("PASSED", "FAILED", "CANCELLED"):
        raise ValueError(f"InspectionLot in terminal status {insp.status}")

    verdict = payload["verdict"]
    insp.status = verdict
    insp.inspected_date = payload.get("inspected_date") or insp.inspected_date
    if payload.get("notes"):
        insp.notes = payload["notes"]

    lot_released = False
    if verdict == "PASSED" and insp.lot_id is not None:
        lot = session.get(IM.Lot, insp.lot_id)
        if lot is not None and lot.tenant_id == tenant_id and lot.is_quarantined:
            lot.is_quarantined = False
            lot_released = True

    session.commit()
    return {
        "inspection_lot_id": insp.id,
        "status": insp.status,
        "lot_released": lot_released,
    }


def spawn_rework(
    session: Session, *, tenant_id: UUID, inspection_lot_id: UUID, qty: float | str, number: str
) -> dict:
    """Create a DRAFT rework production order from a failed inspection lot.
    The PO is flagged ``is_rework=True`` and links back via
    ``rework_source_inspection_id``. Caller must release the PO and run
    issues/outputs through the standard production endpoints."""
    from decimal import Decimal as _D

    from app.modules.inventory import models as IM2
    from app.modules.master import models as MM2
    from app.modules.production import models as PRDM2

    insp = session.get(M.InspectionLot, inspection_lot_id)
    if insp is None or insp.tenant_id != tenant_id:
        raise NotFoundError("InspectionLot not found")
    if insp.status != "FAILED":
        raise ValueError(f"rework requires a FAILED inspection_lot, got {insp.status}")

    variant_id = insp.product_variant_id
    if variant_id is None and insp.lot_id is not None:
        lot = session.get(IM2.Lot, insp.lot_id)
        if lot is not None and lot.tenant_id == tenant_id:
            variant_id = lot.product_variant_id
    if variant_id is None:
        raise ValueError("inspection_lot has no resolvable product_variant_id; pass it on the rework call")

    variant = session.get(MM2.ProductVariant, variant_id)
    if variant is None or variant.tenant_id != tenant_id:
        raise NotFoundError("ProductVariant not found")

    rework = PRDM2.ProductionOrder(
        tenant_id=tenant_id,
        number=number,
        product_variant_id=variant_id,
        qty_planned=_D(str(qty)),
        uom_id=variant.base_uom_id,
        status="DRAFT",
        is_rework=True,
        rework_source_inspection_id=insp.id,
    )
    session.add(rework)
    session.flush()
    session.commit()
    return {
        "production_order_id": rework.id,
        "number": rework.number,
        "is_rework": True,
        "source_inspection_lot_id": insp.id,
    }


# ---------------------------------------------------------------------------
# Phase 3k — measurement entry + certificate rendering
# ---------------------------------------------------------------------------


def _auto_verdict(parameter: M.QcParameter, item: dict) -> str:
    """Suggest OK / NOT_OK / NOT_APPLICABLE from the captured value
    against the parameter's limits. The web side passes this back as
    the inspector's default; they can override per-row before saving.
    """
    if (
        item.get("measured_text") is None
        and item.get("measured_number") is None
        and item.get("measured_bool") is None
    ):
        return "NOT_APPLICABLE"
    dt = parameter.data_type
    if dt == "NUMBER":
        v = item.get("measured_number")
        if v is None:
            return "NOT_APPLICABLE"
        if parameter.lower_limit is not None and v < parameter.lower_limit:
            return "NOT_OK"
        if parameter.upper_limit is not None and v > parameter.upper_limit:
            return "NOT_OK"
        return "OK"
    if dt == "BOOL":
        v = item.get("measured_bool")
        target = (parameter.target_value or "").strip().lower()
        if v is None:
            return "NOT_APPLICABLE"
        if target in ("true", "1", "yes"):
            return "OK" if v else "NOT_OK"
        if target in ("false", "0", "no"):
            return "OK" if not v else "NOT_OK"
        return "OK"
    if dt == "ENUM":
        v = (item.get("measured_text") or "").strip()
        target = (parameter.target_value or "").strip()
        if not v:
            return "NOT_APPLICABLE"
        return "OK" if v == target else "NOT_OK"
    # STRING (free-form) — verdict left to the inspector unless they
    # passed a target_value to compare against verbatim.
    v = item.get("measured_text")
    target = parameter.target_value
    if v is None:
        return "NOT_APPLICABLE"
    if target:
        return "OK" if v == target else "NOT_OK"
    return "OK"


def upsert_inspection_results(
    session: Session,
    *,
    tenant_id: UUID,
    inspection_lot_id: UUID,
    items: list[dict],
) -> list[M.InspectionResult]:
    """Phase 3k bulk save from the measurement drawer. Each item is
    matched against an existing row by ``id`` (when supplied) or by
    ``(inspection_lot_id, qc_parameter_id)`` (the natural key in v1).
    Auto-verdict fills in ``verdict`` when the caller leaves it
    blank."""
    insp = session.get(M.InspectionLot, inspection_lot_id)
    if insp is None or insp.tenant_id != tenant_id:
        raise NotFoundError("InspectionLot not found")

    # Pre-fetch every parameter referenced; auto-verdict needs the
    # limits and the data_type to compare.
    param_ids = [it["qc_parameter_id"] for it in items if it.get("qc_parameter_id")]
    params: dict[UUID, M.QcParameter] = {}
    if param_ids:
        rows = session.execute(
            select(M.QcParameter).where(
                M.QcParameter.tenant_id == tenant_id,
                M.QcParameter.id.in_(param_ids),
            )
        ).scalars().all()
        params = {p.id: p for p in rows}

    # Pre-fetch existing rows for this inspection lot keyed by
    # parameter id so we can do upsert by natural key.
    existing_rows = session.execute(
        select(M.InspectionResult).where(
            M.InspectionResult.tenant_id == tenant_id,
            M.InspectionResult.inspection_lot_id == inspection_lot_id,
        )
    ).scalars().all()
    by_param: dict[UUID, M.InspectionResult] = {
        r.qc_parameter_id: r for r in existing_rows if r.qc_parameter_id
    }
    by_id: dict[UUID, M.InspectionResult] = {r.id: r for r in existing_rows}

    out: list[M.InspectionResult] = []
    for it in items:
        param = params.get(it["qc_parameter_id"])
        if param is None:
            raise ValueError(f"unknown qc_parameter_id {it['qc_parameter_id']}")
        verdict = it.get("verdict") or _auto_verdict(param, it)

        row = None
        if it.get("id") and it["id"] in by_id:
            row = by_id[it["id"]]
        elif it["qc_parameter_id"] in by_param:
            row = by_param[it["qc_parameter_id"]]

        if row is None:
            row = M.InspectionResult(
                tenant_id=tenant_id,
                inspection_lot_id=inspection_lot_id,
                qc_parameter_id=it["qc_parameter_id"],
                parameter_code=it.get("parameter_code") or param.code,
                verdict=verdict,
            )
            session.add(row)

        row.parameter_code = it.get("parameter_code") or param.code
        row.measured_text = it.get("measured_text")
        row.measured_number = it.get("measured_number")
        row.measured_bool = it.get("measured_bool")
        row.verdict = verdict
        row.notes = it.get("notes")
        out.append(row)

    session.flush()
    session.commit()
    return out


def render_certificate(
    session: Session,
    *,
    tenant_id: UUID,
    certificate_id: UUID,
) -> dict:
    """Render the certificate as a PDF when ``reportlab`` is
    installed, falling back to a deterministic HTML otherwise. The
    HTML path is always available so dev / CI work without the
    optional dependency.

    Returns a dict with ``body`` (bytes/str), ``media_type``, and
    ``headers`` so the caller can stuff them straight into a
    ``Response``."""
    cert = session.get(M.Certificate, certificate_id)
    if cert is None or cert.tenant_id != tenant_id:
        raise NotFoundError("Certificate not found")

    lot = session.get(IM.Lot, cert.lot_id) if cert.lot_id else None
    insp = session.get(M.InspectionLot, cert.inspection_lot_id) if cert.inspection_lot_id else None

    fields = {
        "number": cert.number,
        "issued_date": cert.issued_date.isoformat() if cert.issued_date else "—",
        "issued_to": cert.issued_to or "—",
        "lot_code": lot.code if lot else "—",
        "inspection_number": insp.number if insp else "—",
        "inspection_status": insp.status if insp else "—",
        "notes": cert.notes or "",
        "status": cert.status,
    }

    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas
        import io

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        width, height = A4
        c.setFont("Helvetica-Bold", 18)
        c.drawString(20 * mm, height - 25 * mm, "Voice2Data — Quality Certificate")
        c.setFont("Helvetica", 11)
        y = height - 40 * mm
        line_h = 8 * mm
        for label, value in [
            ("Certificate #", fields["number"]),
            ("Status", fields["status"]),
            ("Issued to", fields["issued_to"]),
            ("Issued date", fields["issued_date"]),
            ("Lot", fields["lot_code"]),
            ("Inspection lot", fields["inspection_number"]),
            ("Inspection status", fields["inspection_status"]),
        ]:
            c.drawString(20 * mm, y, f"{label}:")
            c.drawString(60 * mm, y, str(value))
            y -= line_h
        if fields["notes"]:
            y -= line_h
            c.drawString(20 * mm, y, "Notes:")
            y -= line_h
            for line in fields["notes"].splitlines() or [fields["notes"]]:
                c.drawString(20 * mm, y, line[:90])
                y -= line_h
        c.setFont("Helvetica-Oblique", 9)
        c.drawString(20 * mm, 15 * mm, "Generated by Voice2Data Textile ERP")
        c.showPage()
        c.save()
        body = buf.getvalue()
        return {
            "body": body,
            "media_type": "application/pdf",
            "headers": {"Content-Disposition": f'attachment; filename="cert-{cert.number}.pdf"'},
        }
    except ImportError:
        # Deterministic HTML fallback — always works without extras.
        html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Certificate {fields['number']}</title>
<style>
body {{ font-family: -apple-system, Helvetica, sans-serif; padding: 40px; color: #0f172a; }}
h1 {{ color: #1f2272; margin-bottom: 4px; }}
.muted {{ color: #64748b; font-size: 0.85rem; }}
table {{ margin-top: 24px; border-collapse: collapse; }}
td {{ padding: 6px 12px; }}
td.label {{ color: #64748b; }}
.notes {{ margin-top: 24px; padding: 12px; background: #f8fafc; border-radius: 6px; white-space: pre-wrap; }}
.foot {{ margin-top: 48px; color: #94a3b8; font-size: 0.8rem; }}
</style></head><body>
<h1>Voice2Data · Quality Certificate</h1>
<div class="muted">Issued {fields['issued_date']}</div>
<table>
<tr><td class="label">Certificate #</td><td><strong>{fields['number']}</strong></td></tr>
<tr><td class="label">Status</td><td>{fields['status']}</td></tr>
<tr><td class="label">Issued to</td><td>{fields['issued_to']}</td></tr>
<tr><td class="label">Lot</td><td>{fields['lot_code']}</td></tr>
<tr><td class="label">Inspection lot</td><td>{fields['inspection_number']}</td></tr>
<tr><td class="label">Inspection status</td><td>{fields['inspection_status']}</td></tr>
</table>
{f'<div class="notes">{fields["notes"]}</div>' if fields["notes"] else ""}
<div class="foot">Generated by Voice2Data Textile ERP</div>
</body></html>"""
        return {
            "body": html.encode("utf-8"),
            "media_type": "text/html; charset=utf-8",
            "headers": {"Content-Disposition": f'inline; filename="cert-{cert.number}.html"'},
        }

# ============================================================
# R6 / V2D-AID — Loom-state fabric grading (4-point system)
# ============================================================


def compute_defect_points(length_in: Decimal | None, is_hole: bool) -> int:
    """R6 LS1 — pure 4-point rule.

    | Defect length          | Points |
    |------------------------|--------|
    | Hole / opening (any)   |   4    |
    | <= 3 in                |   1    |
    | 3 - 6 in               |   2    |
    | 6 - 9 in               |   3    |
    | > 9 in                 |   4    |

    A hole always scores 4 regardless of measured length. A linear
    defect with no length supplied conservatively scores 4 too (we
    can't downgrade an unmeasured defect)."""
    if is_hole:
        return 4
    if length_in is None:
        return 4
    L = Decimal(str(length_in))
    if L <= Decimal('3'):
        return 1
    if L <= Decimal('6'):
        return 2
    if L <= Decimal('9'):
        return 3
    return 4


def _grade_for_points_per_100sqyd(p: Decimal) -> str:
    """Map normalised points (per 100 sq.yd) to a grade label.

    Industry-standard thresholds for first-quality fabric:

    | Points/100 sq.yd | Grade  |
    |------------------|--------|
    | <= 20            |   A    |
    | 20 - 40          |   B    |
    | 40 - 60          |   C    |
    | > 60             | REJECT |
    """
    if p <= Decimal('20'):
        return 'A'
    if p <= Decimal('40'):
        return 'B'
    if p <= Decimal('60'):
        return 'C'
    return 'REJECT'


def _area_sqyd(length_m: Decimal, width_cm: Decimal) -> Decimal:
    """length × width converted to square yards. 1 m = 1.0936133 yd,
    1 cm = 0.01093613 yd, so area_sqyd = length_m * width_cm * 0.011960."""
    return (Decimal(str(length_m)) * Decimal(str(width_cm)) * Decimal('0.011960')).quantize(Decimal('0.0001'))


def start_loom_state_inspection(
    session: Session,
    *,
    tenant_id: UUID,
    payload: dict,
) -> M.InspectionLot:
    """R6 LS3 — create an IN_PROCESS InspectionLot for one fabric roll.

    Required payload fields:
      lot_id, roll_number, length_m, width_cm
    Optional:
      gsm, qc_plan_id, product_variant_id, inspector_user_id, notes"""
    plan_id = payload.get('qc_plan_id')
    if plan_id is None:
        plan = _resolve_qc_plan(
            session,
            tenant_id=tenant_id,
            variant_id=payload.get('product_variant_id'),
            inspection_kind='IN_PROCESS',
        )
        plan_id = plan.id if plan else None

    insp = M.InspectionLot(
        tenant_id=tenant_id,
        number=f"INS-LS-{uuid4().hex[:8].upper()}",
        qc_plan_id=plan_id,
        kind='IN_PROCESS',
        lot_id=payload.get('lot_id'),
        product_variant_id=payload.get('product_variant_id'),
        status='IN_PROGRESS',
        inspector_user_id=payload.get('inspector_user_id'),
        notes=payload.get('notes'),
        roll_number=payload.get('roll_number'),
        length_m=Decimal(str(payload['length_m'])) if payload.get('length_m') is not None else None,
        width_cm=Decimal(str(payload['width_cm'])) if payload.get('width_cm') is not None else None,
        gsm=Decimal(str(payload['gsm'])) if payload.get('gsm') is not None else None,
    )
    session.add(insp)
    session.flush()
    return insp


def add_fabric_defects(
    session: Session,
    *,
    tenant_id: UUID,
    inspection_lot_id: UUID,
    defects: list[dict],
) -> list[M.FabricDefect]:
    """R6 LS3 — bulk-insert FabricDefect rows. Each row's points value
    is computed via compute_defect_points unless the catalog has a
    points_override for that defect_type."""
    insp = session.get(M.InspectionLot, inspection_lot_id)
    if insp is None or insp.tenant_id != tenant_id:
        raise NotFoundError('InspectionLot not found')
    if insp.status not in ('PLANNED', 'IN_PROGRESS'):
        raise ValueError(f"cannot add defects to inspection in status {insp.status}")

    catalog_overrides: dict[str, int | None] = {}
    if defects:
        cat_codes = {d.get('defect_type') for d in defects if d.get('defect_type')}
        rows = session.execute(
            select(M.FabricDefectCatalog).where(
                M.FabricDefectCatalog.tenant_id == tenant_id,
                M.FabricDefectCatalog.code.in_(cat_codes),
                M.FabricDefectCatalog.is_active.is_(True),
            )
        ).scalars().all()
        catalog_overrides = {r.code: r.points_override for r in rows}

    created: list[M.FabricDefect] = []
    for d in defects:
        is_hole = bool(d.get('is_hole'))
        length_in = d.get('length_in')
        if length_in is not None:
            length_in = Decimal(str(length_in))
        defect_type = d['defect_type']
        override = catalog_overrides.get(defect_type)
        points = override if override is not None else compute_defect_points(length_in, is_hole)
        row = M.FabricDefect(
            tenant_id=tenant_id,
            inspection_lot_id=inspection_lot_id,
            position_m=Decimal(str(d['position_m'])) if d.get('position_m') is not None else None,
            width_position_cm=Decimal(str(d['width_position_cm'])) if d.get('width_position_cm') is not None else None,
            defect_type=defect_type,
            length_in=length_in,
            points=int(points),
            is_hole=is_hole,
            photo_url=d.get('photo_url'),
            notes=d.get('notes'),
        )
        session.add(row)
        created.append(row)
    session.flush()
    return created


def finalize_loom_state_inspection(
    session: Session,
    *,
    tenant_id: UUID,
    inspection_lot_id: UUID,
    pass_threshold_points_per_100sqyd: Decimal | None = None,
    apply_grade_to_lot: bool = True,
) -> dict:
    """R6 LS3 — sum all FabricDefect points, normalise to per-100-sq-yd,
    map to a grade (A/B/C/REJECT), close the InspectionLot, and tag
    the inventory.lot.attributes JSON with the grade.

    Returns {total_points, points_per_100sqyd, final_grade,
    insp_status}."""
    insp = session.get(M.InspectionLot, inspection_lot_id)
    if insp is None or insp.tenant_id != tenant_id:
        raise NotFoundError('InspectionLot not found')
    if insp.status in ('PASSED', 'FAILED', 'CANCELLED'):
        raise ValueError(f"InspectionLot in terminal status {insp.status}")
    if insp.length_m is None or insp.width_cm is None:
        raise ValueError('inspection requires length_m and width_cm to grade')

    total = session.execute(
        select(M.FabricDefect).where(
            M.FabricDefect.tenant_id == tenant_id,
            M.FabricDefect.inspection_lot_id == inspection_lot_id,
        )
    ).scalars().all()
    total_points = sum(d.points for d in total)

    area_sqyd = _area_sqyd(insp.length_m, insp.width_cm)
    if area_sqyd <= 0:
        raise ValueError('roll area is zero — check length_m / width_cm')

    p_per_100 = (Decimal(total_points) * Decimal('100') / area_sqyd).quantize(Decimal('0.01'))
    grade = _grade_for_points_per_100sqyd(p_per_100)

    insp.total_points = int(total_points)
    insp.points_per_100sqyd = p_per_100
    insp.final_grade = grade
    insp.status = 'PASSED' if grade in ('A', 'B') else 'FAILED'
    insp.inspected_date = _date.today()

    if apply_grade_to_lot and insp.lot_id is not None:
        lot = session.get(IM.Lot, insp.lot_id)
        if lot is not None and lot.tenant_id == tenant_id:
            attrs = dict(lot.attributes or {})
            attrs['loom_state_grade'] = grade
            attrs['loom_state_points_per_100sqyd'] = str(p_per_100)
            lot.attributes = attrs

    session.commit()
    return {
        'inspection_lot_id': insp.id,
        'total_points': insp.total_points,
        'points_per_100sqyd': insp.points_per_100sqyd,
        'final_grade': insp.final_grade,
        'status': insp.status,
    }


def list_loom_state_inspections(
    session: Session,
    *,
    tenant_id: UUID,
    grade: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> list[M.InspectionLot]:
    q = select(M.InspectionLot).where(
        M.InspectionLot.tenant_id == tenant_id,
        M.InspectionLot.roll_number.is_not(None),  # loom-state rows only
    )
    if grade:
        q = q.where(M.InspectionLot.final_grade == grade)
    if status:
        q = q.where(M.InspectionLot.status == status)
    q = q.order_by(M.InspectionLot.created_at.desc()).limit(limit)
    return list(session.execute(q).scalars().all())


# ---------------------------------------------------------------------------
# Phase Tally-lite P3 (M2) — size-graded POM tolerance resolver
# ---------------------------------------------------------------------------


def resolve_grade_value(
    parameter: "M.QcParameter", *, axis_values: dict[str, str] | None = None
) -> dict:
    """Return ``{target, lower, upper, source}`` for a ``QcParameter``,
    honouring ``grade_table`` when an ``axis_values`` map is supplied.

    ``axis_values`` mirrors ``master.style_sku.axis_values``:
    ``{"SIZE": "M", "COLOR": "NVY"}``. The grade table is looked up by
    axis code → axis value code; first match wins. When no match (or
    the grade_table is empty), we fall back to the flat
    ``target_value`` / ``lower_limit`` / ``upper_limit`` on the
    parameter.
    """
    grade_table = getattr(parameter, "grade_table", None) or {}
    if axis_values and isinstance(grade_table, dict):
        for axis_code, value_code in axis_values.items():
            axis_block = grade_table.get(axis_code)
            if not isinstance(axis_block, dict):
                continue
            cell = axis_block.get(value_code)
            if isinstance(cell, dict):
                return {
                    "target": cell.get("target", parameter.target_value),
                    "lower": cell.get("lower", parameter.lower_limit),
                    "upper": cell.get("upper", parameter.upper_limit),
                    "source": f"grade_table[{axis_code}][{value_code}]",
                }
    return {
        "target": parameter.target_value,
        "lower": parameter.lower_limit,
        "upper": parameter.upper_limit,
        "source": "flat",
    }

