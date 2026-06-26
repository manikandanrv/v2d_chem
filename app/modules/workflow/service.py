"""Phase 2a services.

Three primitives the rest of the system uses:

- ``maybe_start_workflow(trigger_event, target_entity, target_entity_id,
  context)`` — looks up an ACTIVE ``WorkflowDef`` whose ``trigger_event``
  matches and ``target_entity`` matches; if found, spawns an instance and
  returns the new instance id (or ``None`` if no def matched).
- ``decide_task(task_id, decision, user)`` — records the human decision,
  advances the instance, materializes the next pending task(s), and on
  rejection terminates the instance.
- ``is_approved(target_entity, target_entity_id)`` — gate other modules'
  mutating actions. Returns ``True`` if there is an APPROVED instance for
  the given target, ``False`` if RUNNING/REJECTED/missing.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.workflow import models as M


def _get_path(ctx: dict, path: str):
    """Tiny dotted-path getter so step conditions can read nested ctx."""
    cur = ctx
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _matches_condition(condition: dict, ctx: dict) -> bool:
    """Empty -> True. Otherwise every (path, expected) must match.

    Operator forms supported:
      ``{path: value}``                — equality
      ``{path: {"gte": v}}``           — greater-or-equal (numeric)
      ``{path: {"gt": v}}``            — greater-than (numeric)
      ``{path: {"lte": v}}``           — less-or-equal (numeric)
      ``{path: {"in": [v1, v2]}}``     — membership
    """
    if not condition:
        return True
    for path, expected in condition.items():
        actual = _get_path(ctx, path)
        if isinstance(expected, dict):
            for op_, v in expected.items():
                if op_ == "gte":
                    if actual is None or Decimal(str(actual)) < Decimal(str(v)):
                        return False
                elif op_ == "gt":
                    if actual is None or Decimal(str(actual)) <= Decimal(str(v)):
                        return False
                elif op_ == "lte":
                    if actual is None or Decimal(str(actual)) > Decimal(str(v)):
                        return False
                elif op_ == "in":
                    if actual not in v:
                        return False
                else:
                    return False
        else:
            if actual != expected:
                return False
    return True


def maybe_start_workflow(
    session: Session,
    *,
    tenant_id: UUID,
    trigger_event: str,
    target_entity: str,
    target_entity_id: str,
    context: dict,
    started_by_user_id: UUID | None = None,
) -> dict | None:
    wf_def = session.execute(
        select(M.WorkflowDef).where(
            M.WorkflowDef.tenant_id == tenant_id,
            M.WorkflowDef.trigger_event == trigger_event,
            M.WorkflowDef.target_entity == target_entity,
            M.WorkflowDef.status == "ACTIVE",
        )
    ).scalar_one_or_none()
    if wf_def is None:
        return None

    instance = M.WorkflowInstance(
        tenant_id=tenant_id,
        workflow_def_id=wf_def.id,
        target_entity=target_entity,
        target_entity_id=target_entity_id,
        status="RUNNING",
        started_by_user_id=started_by_user_id,
        current_step_seq=0,
        context=context or {},
    )
    session.add(instance)
    session.flush()

    pending_ids = _advance(session, tenant_id=tenant_id, instance=instance)
    session.commit()
    return {
        "instance_id": instance.id,
        "status": instance.status,
        "pending_task_ids": pending_ids,
    }


def _advance(
    session: Session, *, tenant_id: UUID, instance: M.WorkflowInstance
) -> list[UUID]:
    """Move the instance forward from its current sequence. Auto-skip
    steps whose condition fails. Stop when an APPROVAL step's task is
    materialized, or when there are no more steps (mark COMPLETED+
    APPROVED)."""
    steps = session.execute(
        select(M.WorkflowStep).where(
            M.WorkflowStep.tenant_id == tenant_id,
            M.WorkflowStep.workflow_def_id == instance.workflow_def_id,
            M.WorkflowStep.sequence > instance.current_step_seq,
        ).order_by(M.WorkflowStep.sequence)
    ).scalars().all()

    pending_ids: list[UUID] = []

    for step in steps:
        instance.current_step_seq = step.sequence
        if not _matches_condition(step.condition or {}, instance.context or {}):
            session.add(
                M.WorkflowTask(
                    tenant_id=tenant_id,
                    workflow_instance_id=instance.id,
                    workflow_step_id=step.id,
                    sequence=step.sequence,
                    status="SKIPPED",
                    assignee_role=step.assignee_role,
                    assignee_user_id=step.assignee_user_id,
                )
            )
            session.flush()
            continue

        if step.kind in ("AUTO", "NOTIFICATION"):
            session.add(
                M.WorkflowTask(
                    tenant_id=tenant_id,
                    workflow_instance_id=instance.id,
                    workflow_step_id=step.id,
                    sequence=step.sequence,
                    status="APPROVED",
                    assignee_role=step.assignee_role,
                    assignee_user_id=step.assignee_user_id,
                    decided_at=datetime.now(timezone.utc),
                )
            )
            session.flush()
            continue

        # APPROVAL step -> materialize a pending task and stop.
        task = M.WorkflowTask(
            tenant_id=tenant_id,
            workflow_instance_id=instance.id,
            workflow_step_id=step.id,
            sequence=step.sequence,
            status="PENDING",
            assignee_role=step.assignee_role,
            assignee_user_id=step.assignee_user_id,
        )
        session.add(task)
        session.flush()
        pending_ids.append(task.id)
        return pending_ids

    # Walked off the end -> instance is fully approved.
    instance.status = "APPROVED"
    instance.completed_at = datetime.now(timezone.utc)
    session.flush()
    return pending_ids


def decide_task(
    session: Session,
    *,
    tenant_id: UUID,
    task_id: UUID,
    decision: str,
    user_id: UUID | None,
    comments: str | None = None,
) -> dict:
    if decision not in ("APPROVED", "REJECTED"):
        raise ValueError("decision must be APPROVED or REJECTED")

    task = session.get(M.WorkflowTask, task_id)
    if task is None or task.tenant_id != tenant_id:
        raise NotFoundError("WorkflowTask not found")
    if task.status != "PENDING":
        raise ValueError(f"task is in terminal state {task.status}")

    instance = session.get(M.WorkflowInstance, task.workflow_instance_id)
    if instance is None or instance.tenant_id != tenant_id:
        raise NotFoundError("WorkflowInstance not found")

    task.status = decision
    task.decided_by_user_id = user_id
    task.decided_at = datetime.now(timezone.utc)
    task.comments = comments

    next_pending: list[UUID] = []
    if decision == "REJECTED":
        instance.status = "REJECTED"
        instance.completed_at = datetime.now(timezone.utc)
    else:
        next_pending = _advance(session, tenant_id=tenant_id, instance=instance)

    session.commit()
    return {
        "task_id": task.id,
        "instance_id": instance.id,
        "instance_status": instance.status,
        "next_pending_task_ids": next_pending,
    }


def is_approved(
    session: Session,
    *,
    tenant_id: UUID,
    target_entity: str,
    target_entity_id: str,
) -> bool:
    """True iff there is at least one APPROVED instance for the target
    AND no RUNNING/REJECTED instance currently blocking it. Callers use
    this to gate mutating actions (e.g., shipment shipping)."""
    instances = session.execute(
        select(M.WorkflowInstance).where(
            M.WorkflowInstance.tenant_id == tenant_id,
            M.WorkflowInstance.target_entity == target_entity,
            M.WorkflowInstance.target_entity_id == target_entity_id,
        ).order_by(M.WorkflowInstance.created_at.desc())
    ).scalars().all()
    if not instances:
        return False
    latest = instances[0]
    return latest.status == "APPROVED"


def list_pending_for_user(
    session: Session, *, tenant_id: UUID, user_id: UUID, roles: list[str] | None = None
) -> list[M.WorkflowTask]:
    rows = session.execute(
        select(M.WorkflowTask).where(
            M.WorkflowTask.tenant_id == tenant_id,
            M.WorkflowTask.status == "PENDING",
        )
    ).scalars().all()
    out = []
    for t in rows:
        if t.assignee_user_id == user_id:
            out.append(t)
            continue
        if roles and t.assignee_role and t.assignee_role in roles:
            out.append(t)
    return out
