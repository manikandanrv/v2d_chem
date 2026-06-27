"""QAR business logic — the release state machine, COA generation, and the
shipment-eligibility guard.

State machine: ``QUARANTINE → UNDER_TEST → {APPROVED | BLOCKED}`` plus the
time-driven ``EXPIRED`` / ``RETEST_DUE`` states. A batch lot is materialised
in QUARANTINE on batch close; it cannot ship until the release is APPROVED,
which flips ``inventory.lot.lot_status`` to RELEASED.
"""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.core_.models import OutboxEvent
from app.modules.inventory.models import Lot
from app.modules.qa_release import models as M


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _next_number(session: Session, model, *, tenant_id: UUID, prefix: str) -> str:
    n = session.execute(
        select(func.count()).select_from(model).where(model.tenant_id == tenant_id)
    ).scalar_one()
    return f"{prefix}-{n + 1:06d}"


def _resolve_spec_id(
    session: Session, *, tenant_id: UUID, lot_id: UUID | None,
) -> UUID | None:
    """Best-effort: find an ACTIVE generic specification for the lot's
    product variant."""
    if lot_id is None:
        return None
    lot = session.get(Lot, lot_id)
    if lot is None:
        return None
    spec = session.execute(
        select(M.ProductSpecification).where(
            M.ProductSpecification.tenant_id == tenant_id,
            M.ProductSpecification.product_variant_id == lot.product_variant_id,
            M.ProductSpecification.status == "ACTIVE",
            M.ProductSpecification.customer_id.is_(None),
        ).order_by(M.ProductSpecification.rev_no.desc())
    ).scalars().first()
    return spec.id if spec else None


def open_release_for_batch(
    session: Session, *, tenant_id: UUID,
    batch_order_id: UUID | None, lot_id: UUID | None,
    specification_id: UUID | None = None,
) -> M.QaRelease:
    """Open a QUARANTINE release. Called by batch close and by the manual
    endpoint. Idempotent per (batch_order, lot): returns the existing open
    release if one already exists."""
    existing = session.execute(
        select(M.QaRelease).where(
            M.QaRelease.tenant_id == tenant_id,
            M.QaRelease.batch_order_id == batch_order_id,
            M.QaRelease.lot_id == lot_id,
        )
    ).scalars().first()
    if existing is not None:
        return existing

    if specification_id is None:
        specification_id = _resolve_spec_id(session, tenant_id=tenant_id, lot_id=lot_id)

    rel = M.QaRelease(
        tenant_id=tenant_id,
        number=_next_number(session, M.QaRelease, tenant_id=tenant_id, prefix="QAR"),
        batch_order_id=batch_order_id,
        lot_id=lot_id,
        specification_id=specification_id,
        status="QUARANTINE",
    )
    session.add(rel)
    session.flush()
    return rel


def _get_release(session: Session, rel_id: UUID, *, tenant_id: UUID) -> M.QaRelease:
    r = session.get(M.QaRelease, rel_id)
    if r is None or r.tenant_id != tenant_id:
        raise NotFoundError("QaRelease not found")
    return r


def start_testing(session: Session, *, tenant_id: UUID, rel_id: UUID) -> M.QaRelease:
    rel = _get_release(session, rel_id, tenant_id=tenant_id)
    if rel.status != "QUARANTINE":
        raise ValueError(f"release is {rel.status}; only QUARANTINE can start testing")
    rel.status = "UNDER_TEST"
    if rel.lot_id:
        lot = session.get(Lot, rel.lot_id)
        if lot is not None:
            lot.lot_status = "QUARANTINE"
    session.commit()
    return rel


def decide_release(
    session: Session, *, tenant_id: UUID, rel_id: UUID,
    decision: str, user_id: UUID | None, notes: str | None,
) -> M.QaRelease:
    if decision not in ("APPROVED", "BLOCKED"):
        raise ValueError("decision must be APPROVED or BLOCKED")
    rel = _get_release(session, rel_id, tenant_id=tenant_id)
    if rel.status not in ("QUARANTINE", "UNDER_TEST"):
        raise ValueError(f"release is {rel.status}; cannot decide")
    rel.status = decision
    rel.decided_by_user_id = user_id
    rel.decided_at = _now()
    rel.notes = notes

    if rel.lot_id:
        lot = session.get(Lot, rel.lot_id)
        if lot is not None:
            if decision == "APPROVED":
                lot.lot_status = "RELEASED"
                lot.is_quarantined = False
            else:
                lot.lot_status = "BLOCKED"
                lot.is_quarantined = True

    session.add(OutboxEvent(
        tenant_id=tenant_id,
        event_type=f"qa_release.{decision.lower()}",
        aggregate_type="QaRelease",
        aggregate_id=str(rel.id),
        payload={"lot_id": str(rel.lot_id) if rel.lot_id else None},
    ))
    session.commit()
    return rel


def _fmt_range(p: M.SpecificationParameter) -> str:
    if p.lower_limit is not None and p.upper_limit is not None:
        return f"{p.lower_limit} – {p.upper_limit}"
    if p.target is not None:
        return f"target {p.target}"
    if p.upper_limit is not None:
        return f"≤ {p.upper_limit}"
    if p.lower_limit is not None:
        return f"≥ {p.lower_limit}"
    return ""


def generate_coa(
    session: Session, *, tenant_id: UUID, rel_id: UUID, issued_to: str | None,
) -> M.CoaDocument:
    """Build a COA from an APPROVED release: one line per spec parameter,
    filled with the measured value from the release's test results."""
    rel = _get_release(session, rel_id, tenant_id=tenant_id)
    if rel.status != "APPROVED":
        raise ValueError("COA can only be issued for an APPROVED release")

    # Gather measured results across the samples tied to this release's
    # batch/lot, keyed by parameter code.
    sample_ids = session.execute(
        select(M.QaSample.id).where(
            M.QaSample.tenant_id == tenant_id,
            (M.QaSample.batch_order_id == rel.batch_order_id)
            | (M.QaSample.lot_id == rel.lot_id),
        )
    ).scalars().all()
    measured: dict[str, M.TestResult] = {}
    if sample_ids:
        for r in session.execute(
            select(M.TestResult).where(
                M.TestResult.tenant_id == tenant_id,
                M.TestResult.qa_sample_id.in_(sample_ids),
            )
        ).scalars().all():
            measured[r.parameter_code] = r

    doc = M.CoaDocument(
        tenant_id=tenant_id,
        number=_next_number(session, M.CoaDocument, tenant_id=tenant_id, prefix="COA"),
        qa_release_id=rel.id,
        lot_id=rel.lot_id,
        batch_order_id=rel.batch_order_id,
        issued_to=issued_to,
        status="ISSUED",
    )
    session.add(doc)
    session.flush()

    params = []
    if rel.specification_id:
        params = session.execute(
            select(M.SpecificationParameter).where(
                M.SpecificationParameter.tenant_id == tenant_id,
                M.SpecificationParameter.specification_id == rel.specification_id,
            )
        ).scalars().all()

    if params:
        for p in params:
            res = measured.get(p.code)
            session.add(M.CoaLine(
                tenant_id=tenant_id,
                coa_document_id=doc.id,
                parameter_code=p.code,
                spec_range=_fmt_range(p),
                measured=(str(res.value) if res and res.value is not None
                          else (res.value_text if res else None)),
                unit=p.unit,
                verdict=(res.verdict if res else None),
            ))
    else:
        # No spec — emit a line per measured result so the COA isn't empty.
        for code, res in measured.items():
            session.add(M.CoaLine(
                tenant_id=tenant_id,
                coa_document_id=doc.id,
                parameter_code=code,
                spec_range=None,
                measured=(str(res.value) if res.value is not None else res.value_text),
                unit=res.unit,
                verdict=res.verdict,
            ))
    session.commit()
    return doc


def get_coa_detail(session: Session, *, tenant_id: UUID, coa_id: UUID) -> dict:
    doc = session.get(M.CoaDocument, coa_id)
    if doc is None or doc.tenant_id != tenant_id:
        raise NotFoundError("CoaDocument not found")
    lines = session.execute(
        select(M.CoaLine).where(
            M.CoaLine.tenant_id == tenant_id,
            M.CoaLine.coa_document_id == coa_id,
        )
    ).scalars().all()
    return {"document": doc, "lines": list(lines)}


def lot_shippable(session: Session, *, tenant_id: UUID, lot_id: UUID) -> dict:
    """Whether a lot may ship. A lot with NO release row is treated as
    shippable (non-chemical / open-mode). A lot with a release row is
    shippable only when that release is APPROVED."""
    rel = session.execute(
        select(M.QaRelease).where(
            M.QaRelease.tenant_id == tenant_id,
            M.QaRelease.lot_id == lot_id,
        ).order_by(M.QaRelease.created_at.desc())
    ).scalars().first()
    if rel is None:
        return {"lot_id": lot_id, "shippable": True, "release_status": None, "reason": None}
    ok = rel.status == "APPROVED"
    return {
        "lot_id": lot_id,
        "shippable": ok,
        "release_status": rel.status,
        "reason": None if ok else f"QA release is {rel.status}, not APPROVED",
    }


def assert_lot_shippable(session: Session, *, tenant_id: UUID, lot_id: UUID) -> None:
    """Raise ``ValueError`` when a lot is QA-blocked from shipping. Used as
    an additive guard by the sales/shipment flow."""
    result = lot_shippable(session, tenant_id=tenant_id, lot_id=lot_id)
    if not result["shippable"]:
        raise ValueError(result["reason"] or "lot is not QA-released")
