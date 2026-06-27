"""FML business logic — revision cloning, the 4-function approval
workflow, formula costing, and scale-up."""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.core_.models import OutboxEvent
from app.modules.formulation import models as M


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _get_revision(session: Session, rev_id: UUID, *, tenant_id: UUID) -> M.FormulaRevision:
    rev = session.get(M.FormulaRevision, rev_id)
    if rev is None or rev.tenant_id != tenant_id:
        raise NotFoundError("FormulaRevision not found")
    return rev


def create_revision(
    session: Session, *, tenant_id: UUID, master_id: UUID, payload: dict,
) -> M.FormulaRevision:
    """Create the next revision under a master. When ``from_revision_id`` is
    given, clone its components + parameters as the starting point. Seeds the
    four PENDING approval rows (RND / QA / MANUFACTURING / REGULATORY)."""
    master = session.get(M.FormulaMaster, master_id)
    if master is None or master.tenant_id != tenant_id:
        raise NotFoundError("FormulaMaster not found")

    from_revision_id = payload.pop("from_revision_id", None)

    next_no = session.execute(
        select(func.coalesce(func.max(M.FormulaRevision.rev_no), 0) + 1).where(
            M.FormulaRevision.tenant_id == tenant_id,
            M.FormulaRevision.formula_master_id == master_id,
        )
    ).scalar_one()

    rev = M.FormulaRevision(
        tenant_id=tenant_id,
        formula_master_id=master_id,
        rev_no=next_no,
        status="DRAFT",
        **payload,
    )
    session.add(rev)
    session.flush()

    if from_revision_id is not None:
        src = _get_revision(session, from_revision_id, tenant_id=tenant_id)
        comps = session.execute(
            select(M.FormulaComponent).where(
                M.FormulaComponent.tenant_id == tenant_id,
                M.FormulaComponent.formula_revision_id == src.id,
            )
        ).scalars().all()
        for c in comps:
            session.add(M.FormulaComponent(
                tenant_id=tenant_id,
                formula_revision_id=rev.id,
                sequence=c.sequence,
                component_variant_id=c.component_variant_id,
                percent=c.percent,
                tolerance_pct=c.tolerance_pct,
                addition_phase=c.addition_phase,
                substitute_group=c.substitute_group,
                is_active_ingredient=c.is_active_ingredient,
            ))
        params = session.execute(
            select(M.FormulaParameter).where(
                M.FormulaParameter.tenant_id == tenant_id,
                M.FormulaParameter.formula_revision_id == src.id,
            )
        ).scalars().all()
        for p in params:
            session.add(M.FormulaParameter(
                tenant_id=tenant_id,
                formula_revision_id=rev.id,
                code=p.code, target=p.target,
                lower_limit=p.lower_limit, upper_limit=p.upper_limit, unit=p.unit,
            ))

    for role in M.APPROVAL_ROLES:
        session.add(M.FormulaApproval(
            tenant_id=tenant_id, formula_revision_id=rev.id,
            role=role, decision="PENDING",
        ))

    session.commit()
    return rev


def submit_for_review(
    session: Session, *, tenant_id: UUID, rev_id: UUID,
) -> M.FormulaRevision:
    rev = _get_revision(session, rev_id, tenant_id=tenant_id)
    if rev.status != "DRAFT":
        raise ValueError(f"revision is {rev.status}, only DRAFT can be submitted")
    rev.status = "UNDER_REVIEW"
    session.commit()
    return rev


def record_approval(
    session: Session, *, tenant_id: UUID, rev_id: UUID,
    role: str, decision: str, approver_user_id: UUID | None, comment: str | None,
) -> M.FormulaRevision:
    """Record one function's sign-off. A REJECTED decision sends the revision
    back to DRAFT. When all four functions are APPROVED the revision is
    promoted to APPROVED (effective today) and any previously-APPROVED
    revision of the same master is retired to OBSOLETE."""
    if decision not in ("APPROVED", "REJECTED"):
        raise ValueError("decision must be APPROVED or REJECTED")
    rev = _get_revision(session, rev_id, tenant_id=tenant_id)
    if rev.status not in ("UNDER_REVIEW", "DRAFT"):
        raise ValueError(f"revision is {rev.status}; cannot record approval")

    appr = session.execute(
        select(M.FormulaApproval).where(
            M.FormulaApproval.tenant_id == tenant_id,
            M.FormulaApproval.formula_revision_id == rev_id,
            M.FormulaApproval.role == role,
        )
    ).scalar_one_or_none()
    if appr is None:
        raise NotFoundError(f"approval row for role {role} not found")

    appr.decision = decision
    appr.approver_user_id = approver_user_id
    appr.decided_at = _now()
    appr.comment = comment

    if decision == "REJECTED":
        rev.status = "DRAFT"
        session.commit()
        return rev

    # autoflush is off app-wide — flush so the count below sees this decision.
    session.flush()
    decisions = session.execute(
        select(M.FormulaApproval.decision).where(
            M.FormulaApproval.tenant_id == tenant_id,
            M.FormulaApproval.formula_revision_id == rev_id,
        )
    ).scalars().all()
    if all(d == "APPROVED" for d in decisions) and len(decisions) == len(M.APPROVAL_ROLES):
        # Retire any prior approved revision of this master.
        prior = session.execute(
            select(M.FormulaRevision).where(
                M.FormulaRevision.tenant_id == tenant_id,
                M.FormulaRevision.formula_master_id == rev.formula_master_id,
                M.FormulaRevision.status == "APPROVED",
                M.FormulaRevision.id != rev.id,
            )
        ).scalars().all()
        for p in prior:
            p.status = "OBSOLETE"
            p.effective_to = date.today()
        rev.status = "APPROVED"
        if rev.effective_from is None:
            rev.effective_from = date.today()
        session.add(OutboxEvent(
            tenant_id=tenant_id,
            event_type="formulation.revision.approved",
            aggregate_type="FormulaRevision",
            aggregate_id=str(rev.id),
            payload={"formula_master_id": str(rev.formula_master_id), "rev_no": rev.rev_no},
        ))
    session.commit()
    return rev


def get_detail(session: Session, *, tenant_id: UUID, rev_id: UUID) -> dict:
    rev = _get_revision(session, rev_id, tenant_id=tenant_id)
    components = session.execute(
        select(M.FormulaComponent).where(
            M.FormulaComponent.tenant_id == tenant_id,
            M.FormulaComponent.formula_revision_id == rev_id,
        ).order_by(M.FormulaComponent.sequence)
    ).scalars().all()
    parameters = session.execute(
        select(M.FormulaParameter).where(
            M.FormulaParameter.tenant_id == tenant_id,
            M.FormulaParameter.formula_revision_id == rev_id,
        )
    ).scalars().all()
    approvals = session.execute(
        select(M.FormulaApproval).where(
            M.FormulaApproval.tenant_id == tenant_id,
            M.FormulaApproval.formula_revision_id == rev_id,
        )
    ).scalars().all()
    return {
        "revision": rev,
        "components": list(components),
        "parameters": list(parameters),
        "approvals": list(approvals),
    }


def list_revisions(session: Session, *, tenant_id: UUID, master_id: UUID):
    return session.execute(
        select(M.FormulaRevision).where(
            M.FormulaRevision.tenant_id == tenant_id,
            M.FormulaRevision.formula_master_id == master_id,
        ).order_by(M.FormulaRevision.rev_no)
    ).scalars().all()


def _unit_cost(session: Session, *, tenant_id: UUID, variant_id: UUID) -> Decimal:
    """Best-effort latest unit cost for a component from the inventory
    valuation layers (weighted by remaining qty); 0 when none exist."""
    from app.modules.inventory.models import ValuationLayer

    rows = session.execute(
        select(ValuationLayer.unit_cost, ValuationLayer.remaining_qty).where(
            ValuationLayer.tenant_id == tenant_id,
            ValuationLayer.product_variant_id == variant_id,
        )
    ).all()
    num = Decimal(0)
    den = Decimal(0)
    last: Decimal | None = None
    for unit_cost, remaining in rows:
        last = unit_cost
        if remaining and remaining > 0:
            num += unit_cost * remaining
            den += remaining
    if den > 0:
        return (num / den).quantize(Decimal("0.000001"))
    return last or Decimal(0)


def compute_cost(session: Session, *, tenant_id: UUID, rev_id: UUID) -> dict:
    rev = _get_revision(session, rev_id, tenant_id=tenant_id)
    components = session.execute(
        select(M.FormulaComponent).where(
            M.FormulaComponent.tenant_id == tenant_id,
            M.FormulaComponent.formula_revision_id == rev_id,
        ).order_by(M.FormulaComponent.sequence)
    ).scalars().all()

    base_qty = Decimal(rev.base_qty)
    lines = []
    total = Decimal(0)
    for c in components:
        qty = (Decimal(c.percent) / Decimal(100) * base_qty).quantize(Decimal("0.000001"))
        unit_cost = _unit_cost(session, tenant_id=tenant_id, variant_id=c.component_variant_id)
        line_cost = (qty * unit_cost).quantize(Decimal("0.000001"))
        total += line_cost
        lines.append({
            "component_variant_id": c.component_variant_id,
            "percent": c.percent,
            "qty": qty,
            "unit_cost": unit_cost,
            "line_cost": line_cost,
        })
    cost_per_unit = (total / base_qty).quantize(Decimal("0.000001")) if base_qty else Decimal(0)
    return {
        "formula_revision_id": rev_id,
        "base_qty": base_qty,
        "total_cost": total.quantize(Decimal("0.000001")),
        "cost_per_unit": cost_per_unit,
        "lines": lines,
    }


def scale_up(session: Session, *, tenant_id: UUID, rev_id: UUID, factor: Decimal) -> dict:
    rev = _get_revision(session, rev_id, tenant_id=tenant_id)
    components = session.execute(
        select(M.FormulaComponent).where(
            M.FormulaComponent.tenant_id == tenant_id,
            M.FormulaComponent.formula_revision_id == rev_id,
        ).order_by(M.FormulaComponent.sequence)
    ).scalars().all()
    target_qty = (Decimal(rev.base_qty) * factor).quantize(Decimal("0.000001"))
    scaled = [{
        "component_variant_id": c.component_variant_id,
        "sequence": c.sequence,
        "percent": c.percent,
        "qty": (Decimal(c.percent) / Decimal(100) * target_qty).quantize(Decimal("0.000001")),
    } for c in components]
    return {
        "formula_revision_id": rev_id,
        "factor": factor,
        "target_qty": target_qty,
        "components": scaled,
    }
