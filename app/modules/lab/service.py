"""LAB business logic — trial intake from CTS, experiment run lifecycle,
trial comparison matrix, lab-sample custody, and the scale-up handoff that
clones a winning run into a new FML formula revision (the LAB→FML bridge)."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.core_.models import OutboxEvent
from app.modules.formulation import models as FM
from app.modules.lab import models as M


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _get(session: Session, model, obj_id: UUID, *, tenant_id: UUID):
    obj = session.get(model, obj_id)
    if obj is None or obj.tenant_id != tenant_id:
        raise NotFoundError(f"{model.__name__} not found")
    return obj


def start_run(session: Session, *, tenant_id: UUID, run_id: UUID, user_id: UUID | None) -> M.ExperimentRun:
    run = _get(session, M.ExperimentRun, run_id, tenant_id=tenant_id)
    if run.status not in ("PLANNED", "RUNNING"):
        raise ValueError(f"run is {run.status}; cannot start")
    run.status = "RUNNING"
    run.run_at = _now()
    run.operator_user_id = user_id
    session.commit()
    return run


def complete_run(session: Session, *, tenant_id: UUID, run_id: UUID, outcome: str | None) -> M.ExperimentRun:
    run = _get(session, M.ExperimentRun, run_id, tenant_id=tenant_id)
    run.status = "DONE"
    if outcome is not None:
        run.outcome = outcome
    session.commit()
    return run


def abandon_run(session: Session, *, tenant_id: UUID, run_id: UUID) -> M.ExperimentRun:
    run = _get(session, M.ExperimentRun, run_id, tenant_id=tenant_id)
    run.status = "ABANDONED"
    session.commit()
    return run


def compare_runs(session: Session, *, tenant_id: UUID, run_ids: list[UUID]) -> dict:
    """Build a parameter × run matrix of observations for the comparison screen."""
    runs = {
        r.id: r for r in session.execute(
            select(M.ExperimentRun).where(
                M.ExperimentRun.tenant_id == tenant_id,
                M.ExperimentRun.id.in_(run_ids),
            )
        ).scalars()
    }
    obs = session.execute(
        select(M.ExperimentObservation).where(
            M.ExperimentObservation.tenant_id == tenant_id,
            M.ExperimentObservation.experiment_run_id.in_(run_ids),
        )
    ).scalars().all()

    # parameter_code -> {run_id -> observation}
    by_param: dict[str, dict] = {}
    targets: dict[str, str | None] = {}
    for o in obs:
        by_param.setdefault(o.parameter_code, {})[o.experiment_run_id] = o
        if o.target is not None:
            targets[o.parameter_code] = str(o.target)

    ordered = [rid for rid in run_ids if rid in runs]
    rows = []
    for code, run_map in by_param.items():
        cells = []
        for rid in ordered:
            o = run_map.get(rid)
            measured = None
            verdict = "NA"
            if o is not None:
                measured = str(o.measured_number) if o.measured_number is not None else o.measured_text
                verdict = o.verdict
            cells.append({
                "run_number": runs[rid].number,
                "measured": measured,
                "verdict": verdict,
            })
        rows.append({"parameter_code": code, "target": targets.get(code), "cells": cells})
    return {"run_ids": ordered, "rows": rows}


def handoff_sample(
    session: Session, *, tenant_id: UUID, sample_id: UUID,
    from_user_id: UUID | None, to_user_id: UUID | None, action: str, note: str | None,
) -> M.LabSample:
    """Custody transfer — used by the mobile sample-custody capture."""
    if action not in ("HANDOFF", "RETURN", "DISPOSE"):
        raise ValueError("action must be HANDOFF, RETURN or DISPOSE")
    sample = _get(session, M.LabSample, sample_id, tenant_id=tenant_id)
    session.add(M.LabSampleCustody(
        tenant_id=tenant_id, sample_id=sample.id,
        from_user_id=from_user_id, to_user_id=to_user_id, action=action, note=note,
    ))
    if action == "DISPOSE":
        sample.status = "DISPOSED"
    elif to_user_id is not None:
        sample.custody_user_id = to_user_id
    session.commit()
    return sample


def transfer_scale_up(
    session: Session, *, tenant_id: UUID, handoff_id: UUID, user_id: UUID | None,
) -> M.ScaleUpHandoff:
    """Clone the run's base formula revision into a new DRAFT formula revision,
    applying the run's ``variables`` deltas to component percentages, then route
    it into the FML approval workflow. The LAB→FML→BMF bridge."""
    handoff = _get(session, M.ScaleUpHandoff, handoff_id, tenant_id=tenant_id)
    if handoff.status == "TRANSFERRED":
        raise ValueError("scale-up already transferred")
    run = _get(session, M.ExperimentRun, handoff.experiment_run_id, tenant_id=tenant_id)
    if run.base_formula_revision_id is None:
        raise ValueError("experiment run has no base formula revision to clone")

    base = session.get(FM.FormulaRevision, run.base_formula_revision_id)
    if base is None or base.tenant_id != tenant_id:
        raise NotFoundError("base formula revision not found")

    next_no = session.execute(
        select(func.coalesce(func.max(FM.FormulaRevision.rev_no), 0) + 1).where(
            FM.FormulaRevision.tenant_id == tenant_id,
            FM.FormulaRevision.formula_master_id == base.formula_master_id,
        )
    ).scalar_one()

    new_rev = FM.FormulaRevision(
        tenant_id=tenant_id,
        formula_master_id=base.formula_master_id,
        rev_no=next_no,
        status="DRAFT",
        confidentiality=base.confidentiality,
        base_qty=base.base_qty,
        base_uom_id=base.base_uom_id,
        notes=f"Scaled up from experiment {run.number} (handoff {handoff.number})",
    )
    session.add(new_rev)
    session.flush()

    # Clone components, applying variable deltas (action: adjust/swap with delta_pct).
    deltas: dict[str, dict] = {}
    if isinstance(run.variables, list):
        for v in run.variables:
            if isinstance(v, dict) and v.get("component"):
                deltas[str(v["component"])] = v

    src_components = session.execute(
        select(FM.FormulaComponent).where(
            FM.FormulaComponent.tenant_id == tenant_id,
            FM.FormulaComponent.formula_revision_id == base.id,
        ).order_by(FM.FormulaComponent.sequence)
    ).scalars().all()
    for c in src_components:
        pct = c.percent
        d = deltas.get(str(c.component_variant_id))
        if d and d.get("delta_pct") is not None:
            from decimal import Decimal
            pct = (Decimal(c.percent) + Decimal(str(d["delta_pct"]))).max(Decimal(0))
        session.add(FM.FormulaComponent(
            tenant_id=tenant_id,
            formula_revision_id=new_rev.id,
            sequence=c.sequence,
            component_variant_id=c.component_variant_id,
            percent=pct,
            tolerance_pct=c.tolerance_pct,
            addition_phase=c.addition_phase,
            substitute_group=c.substitute_group,
            is_active_ingredient=c.is_active_ingredient,
        ))

    for role in FM.APPROVAL_ROLES:
        session.add(FM.FormulaApproval(
            tenant_id=tenant_id, formula_revision_id=new_rev.id, role=role, decision="PENDING",
        ))

    handoff.formula_revision_id = new_rev.id
    handoff.status = "TRANSFERRED"
    handoff.approved_by_user_id = user_id

    session.add(OutboxEvent(
        tenant_id=tenant_id,
        event_type="lab.scaleup.transferred",
        aggregate_type="ScaleUpHandoff",
        aggregate_id=str(handoff.id),
        payload={"formula_revision_id": str(new_rev.id), "run": run.number},
    ))
    session.commit()
    return handoff
