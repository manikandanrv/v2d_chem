"""Phase 2e PSM (Production Scheduling Management) services.

Internally renamed from "MQM" (Datatex's Machine Queue Management). The
key shift from a 1990s drag-and-drop Gantt to a real optimizer:

- ``build_jobs_from_production_orders`` materializes a job per
  (production_order × routing_op), pre-computing required_minutes,
  eligible_machine_ids (by process_family), and attribute_context for
  changeover lookup.
- ``optimize_heuristic`` runs an EDD (earliest-due-date) + critical-
  ratio sequencer per machine pool. Apparel/textile-friendly: fast,
  deterministic, no heavy deps. CP-SAT (OR-Tools) integration is the
  next iteration via a separate solver module.
- ``compute_kpis`` derives makespan, on-time%, total changeover
  minutes, machine utilization, and longest idle gap; cached on the
  scenario row.
- Scenario lifecycle: ``clone_main_to_scenario`` -> tweak -> compare /
  commit. Commit replaces MAIN's assignments atomically.
- ``calendar`` returns the swim-lane data (machine × time) — much
  cleaner than a Gantt for textile.
- ``critical_path`` returns the bottleneck chain so planners see
  exactly which jobs determine makespan.
- ``narrate`` returns a deterministic shift-summary; Phase 2j swaps
  it for a Gemini API call (gemini-2.5-flash).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.modules.base import models as BM
from app.modules.base.service import NotFoundError
from app.modules.master import models as MM
from app.modules.planning import models as M
from app.modules.production import models as PRDM


# --------------------------------------------------------------------------
# Scenario helpers
# --------------------------------------------------------------------------


def _ensure_main_scenario(session: Session, *, tenant_id: UUID) -> M.PsmScenario:
    """Get-or-create the tenant's MAIN scenario. Each tenant has exactly
    one MAIN; everything not in a what-if is in MAIN."""
    main = session.execute(
        select(M.PsmScenario).where(
            M.PsmScenario.tenant_id == tenant_id,
            M.PsmScenario.is_main.is_(True),
        )
    ).scalar_one_or_none()
    if main is not None:
        return main
    main = M.PsmScenario(
        tenant_id=tenant_id,
        code="MAIN",
        name="Main schedule",
        status="COMMITTED",
        is_main=True,
    )
    session.add(main)
    session.flush()
    return main


def clone_main_to_scenario(
    session: Session, *, tenant_id: UUID, code: str, name: str, notes: str | None = None
) -> dict:
    """Snapshot MAIN's assignments into a fresh DRAFT scenario for what-if."""
    main = _ensure_main_scenario(session, tenant_id=tenant_id)
    new = M.PsmScenario(
        tenant_id=tenant_id,
        code=code,
        name=name,
        status="DRAFT",
        is_main=False,
        parent_scenario_id=main.id,
        notes=notes,
    )
    session.add(new)
    session.flush()

    # Copy MAIN's assignments into the new scenario
    main_assignments = session.execute(
        select(M.PsmAssignment).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == main.id,
        )
    ).scalars().all()
    for a in main_assignments:
        session.add(
            M.PsmAssignment(
                tenant_id=tenant_id,
                scenario_id=new.id,
                psm_job_id=a.psm_job_id,
                psm_machine_id=a.psm_machine_id,
                sequence_in_machine=a.sequence_in_machine,
                planned_start=a.planned_start,
                planned_end=a.planned_end,
                changeover_minutes=a.changeover_minutes,
                is_late=a.is_late,
            )
        )
    session.commit()
    return {
        "id": new.id,
        "code": new.code,
        "name": new.name,
        "parent_scenario_id": main.id,
    }


def commit_scenario(session: Session, *, tenant_id: UUID, scenario_id: UUID) -> dict:
    """Replace MAIN's assignments with this scenario's. Atomic."""
    scenario = session.get(M.PsmScenario, scenario_id)
    if scenario is None or scenario.tenant_id != tenant_id:
        raise NotFoundError("PsmScenario not found")
    if scenario.is_main:
        raise ValueError("cannot commit MAIN onto itself")

    main = _ensure_main_scenario(session, tenant_id=tenant_id)

    session.execute(
        delete(M.PsmAssignment).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == main.id,
        )
    )
    session.flush()

    src_assignments = session.execute(
        select(M.PsmAssignment).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario.id,
        )
    ).scalars().all()
    count = 0
    for a in src_assignments:
        session.add(
            M.PsmAssignment(
                tenant_id=tenant_id,
                scenario_id=main.id,
                psm_job_id=a.psm_job_id,
                psm_machine_id=a.psm_machine_id,
                sequence_in_machine=a.sequence_in_machine,
                planned_start=a.planned_start,
                planned_end=a.planned_end,
                changeover_minutes=a.changeover_minutes,
                is_late=a.is_late,
            )
        )
        count += 1
    main.kpis = scenario.kpis
    scenario.status = "COMMITTED"
    session.commit()
    return {
        "scenario_id": scenario.id,
        "main_scenario_id": main.id,
        "assignments_replaced": count,
    }


# --------------------------------------------------------------------------
# Job builder
# --------------------------------------------------------------------------


def build_jobs_from_production_orders(
    session: Session, *, tenant_id: UUID, plant_id: UUID | None = None, horizon_days: int = 30
) -> dict:
    """Build psm_job rows from RELEASED/IN_PROGRESS production_orders'
    operations. Idempotent: re-running deletes prior PROPOSED jobs and
    rebuilds; PLANNED/ACTIVE/COMPLETED jobs are preserved (the optimizer
    has already committed to them)."""
    today = date.today()
    horizon_end = today + timedelta(days=horizon_days)

    # Wipe PROPOSED jobs only; preserve any that have been promoted
    # downstream by a planner action.
    session.execute(
        delete(M.PsmJob).where(
            M.PsmJob.tenant_id == tenant_id,
            M.PsmJob.status == "PROPOSED",
        )
    )
    session.flush()

    # Available machines per process_family (so we can pre-compute eligible_machine_ids)
    machines = session.execute(
        select(M.PsmMachine, BM.WorkCenter).join(
            BM.WorkCenter, BM.WorkCenter.id == M.PsmMachine.work_center_id
        ).where(
            M.PsmMachine.tenant_id == tenant_id,
            M.PsmMachine.is_active.is_(True),
        )
    ).all()
    by_family: dict[str, list[UUID]] = {}
    for machine, wc in machines:
        if plant_id is not None and wc.plant_id != plant_id:
            continue
        for fam in (machine.eligible_process_families or []):
            by_family.setdefault(fam, []).append(machine.id)
        # Also include the host work_center's process_family by default
        by_family.setdefault(wc.process_family, []).append(machine.id)
    # Dedup + stable order
    for fam in by_family:
        by_family[fam] = sorted(set(by_family[fam]), key=str)

    # Walk production orders + their operations
    pos = session.execute(
        select(PRDM.ProductionOrder).where(
            PRDM.ProductionOrder.tenant_id == tenant_id,
            PRDM.ProductionOrder.status.in_(("RELEASED", "IN_PROGRESS")),
        )
    ).scalars().all()

    jobs_created = 0
    for po in pos:
        if plant_id is not None and po.plant_id != plant_id:
            continue
        if po.planned_start is not None and po.planned_start > horizon_end:
            continue

        ops = session.execute(
            select(PRDM.ProductionOperation).where(
                PRDM.ProductionOperation.tenant_id == tenant_id,
                PRDM.ProductionOperation.production_order_id == po.id,
                PRDM.ProductionOperation.status.in_(("PLANNED", "IN_PROGRESS")),
            ).order_by(PRDM.ProductionOperation.sequence)
        ).scalars().all()

        # Variant attribute context for changeover lookup
        variant = session.get(MM.ProductVariant, po.product_variant_id)
        attr_ctx: dict[str, object] = {}
        if variant is not None and variant.tenant_id == tenant_id:
            from app.modules.master import service as master_service

            attr_ctx = master_service.get_variant_attributes(
                session, tenant_id=tenant_id, variant_id=variant.id
            )

        for op in ops:
            if op.routing_operation_id is None:
                continue
            ro = session.get(MM.RoutingOperation, op.routing_operation_id)
            if ro is None or ro.tenant_id != tenant_id:
                continue

            required = (ro.setup_minutes or Decimal("0")) + (
                (ro.run_minutes_per_uom or Decimal("0")) * po.qty_planned
            )
            family = ro.process_family
            eligible = by_family.get(family, [])

            session.add(
                M.PsmJob(
                    tenant_id=tenant_id,
                    production_order_id=po.id,
                    production_operation_id=op.id,
                    code=f"{po.number}/{op.sequence:02d}",
                    process_family=family,
                    required_minutes=required,
                    eligible_machine_ids=[str(eid) for eid in eligible],
                    due_date=po.planned_end,
                    priority=100,
                    attribute_context=attr_ctx,
                    status="PROPOSED",
                )
            )
            jobs_created += 1
    session.commit()
    return {"jobs_created": jobs_created, "jobs_archived": 0}


# --------------------------------------------------------------------------
# Changeover rule resolution
# --------------------------------------------------------------------------


def _attrs_match(predicate: dict, ctx: dict) -> bool:
    if not predicate:
        return True
    for k, v in predicate.items():
        if ctx.get(k) != v:
            return False
    return True


def _resolve_changeover_minutes(
    session: Session,
    *,
    tenant_id: UUID,
    machine_id: UUID,
    process_family: str,
    from_ctx: dict,
    to_ctx: dict,
) -> Decimal:
    """Walk rules ordered by (most-specific from+to attribute count desc,
    priority asc, id). Most-specific match wins; otherwise 0."""
    rules = session.execute(
        select(M.PsmChangeoverRule).where(
            M.PsmChangeoverRule.tenant_id == tenant_id,
            (M.PsmChangeoverRule.psm_machine_id == machine_id)
            | (M.PsmChangeoverRule.psm_machine_id.is_(None)),
        )
    ).scalars().all()
    matches = []
    for r in rules:
        if r.process_family and r.process_family != process_family:
            continue
        if not _attrs_match(r.from_attributes or {}, from_ctx):
            continue
        if not _attrs_match(r.to_attributes or {}, to_ctx):
            continue
        specificity = len(r.from_attributes or {}) + len(r.to_attributes or {})
        matches.append((specificity, r.priority, str(r.id), r))
    if not matches:
        return Decimal("0")
    matches.sort(key=lambda t: (-t[0], t[1], t[2]))
    return matches[0][3].changeover_minutes or Decimal("0")


# --------------------------------------------------------------------------
# Heuristic optimizer
# --------------------------------------------------------------------------


def _critical_ratio(job: M.PsmJob, ref_dt: datetime) -> Decimal:
    """Smaller = more urgent. Days-to-due / required-minutes-in-days.
    Jobs with no due date go to the back."""
    if job.due_date is None:
        return Decimal("999999")
    days_left = Decimal((job.due_date - ref_dt.date()).days)
    if days_left <= 0:
        return Decimal("-1") + (Decimal(1) / (Decimal(1) + (job.required_minutes or Decimal("1"))))
    duration_days = (job.required_minutes or Decimal("1")) / Decimal("480")  # 8h shift
    return days_left / max(duration_days, Decimal("0.01"))


def optimize_heuristic(
    session: Session,
    *,
    tenant_id: UUID,
    scenario_id: UUID,
    horizon_start: datetime | None = None,
) -> dict:
    """EDD + critical-ratio sequencer. For each job (sorted by priority,
    then critical ratio, then due date), pick the eligible machine with
    the earliest available end-time accounting for changeover from the
    previous job on that machine. Writes PsmAssignment rows."""
    scenario = session.get(M.PsmScenario, scenario_id)
    if scenario is None or scenario.tenant_id != tenant_id:
        raise NotFoundError("PsmScenario not found")

    horizon_start = horizon_start or datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    # Pull all PROPOSED jobs (the optimizer is the source of truth for
    # PROPOSED -> PLANNED transitions in this scenario)
    jobs = session.execute(
        select(M.PsmJob).where(
            M.PsmJob.tenant_id == tenant_id,
            M.PsmJob.status.in_(("PROPOSED", "PLANNED")),
        )
    ).scalars().all()

    # Phase 3f: locked rows (planner manually moved them in the Gantt)
    # are preserved and act as fixed obstacles in the schedule. We
    # delete only the unlocked rows below.
    locked_rows = session.execute(
        select(M.PsmAssignment).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario_id,
            M.PsmAssignment.is_locked.is_(True),
        )
    ).scalars().all()
    locked_job_ids = {a.psm_job_id for a in locked_rows}

    if not jobs:
        # Wipe unlocked assignments for the scenario; nothing to schedule
        session.execute(
            delete(M.PsmAssignment).where(
                M.PsmAssignment.tenant_id == tenant_id,
                M.PsmAssignment.scenario_id == scenario_id,
                M.PsmAssignment.is_locked.is_(False),
            )
        )
        session.commit()
        return {
            "scenario_id": scenario_id,
            "assignments_created": 0,
            "kpis": {
                "makespan_minutes": "0",
                "on_time_pct": "100",
                "total_changeover_minutes": "0",
                "machine_utilization_pct": "0",
                "longest_idle_gap_minutes": "0",
            },
        }

    # Sort jobs (priority asc, critical-ratio asc, due_date asc, code)
    jobs.sort(
        key=lambda j: (
            j.priority,
            _critical_ratio(j, horizon_start),
            j.due_date or date(2099, 1, 1),
            j.code,
        )
    )

    machines = session.execute(
        select(M.PsmMachine).where(
            M.PsmMachine.tenant_id == tenant_id,
            M.PsmMachine.is_active.is_(True),
        )
    ).scalars().all()
    machine_by_id = {m.id: m for m in machines}

    # Per-machine: tail_end (last assignment's end) + last_attribute_context
    tail_end: dict[UUID, datetime] = {m.id: horizon_start for m in machines}
    last_ctx: dict[UUID, dict] = {m.id: {} for m in machines}
    seq_in_machine: dict[UUID, int] = {m.id: 0 for m in machines}

    # Phase 3f: seed the per-machine cursors from the locked rows so
    # newly-scheduled jobs queue *after* the planner's manual edits.
    # We sort locked rows on each machine by sequence_in_machine and
    # treat them as a fixed prefix.
    locked_jobs_by_id = {
        j.id: j for j in jobs if j.id in locked_job_ids
    }
    locked_by_machine: dict[UUID, list[M.PsmAssignment]] = {}
    for row in locked_rows:
        locked_by_machine.setdefault(row.psm_machine_id, []).append(row)
    for mid, rows in locked_by_machine.items():
        rows.sort(key=lambda r: (r.planned_start or horizon_start, r.sequence_in_machine))
        if mid in tail_end:
            tail = max((r.planned_end for r in rows if r.planned_end), default=horizon_start)
            tail_end[mid] = tail
            seq_in_machine[mid] = max(seq_in_machine[mid], max(r.sequence_in_machine for r in rows))
            # last_ctx tracks the most recent locked job's attribute_context
            last = rows[-1]
            jb = locked_jobs_by_id.get(last.psm_job_id)
            if jb is not None:
                last_ctx[mid] = jb.attribute_context or {}

    # Reset only the unlocked assignments for this scenario; locked
    # rows are kept verbatim and re-counted as ``assignments_created``.
    session.execute(
        delete(M.PsmAssignment).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario_id,
            M.PsmAssignment.is_locked.is_(False),
        )
    )
    session.flush()

    assignments_created = len(locked_rows)  # locked rows already exist
    total_changeover = sum((r.changeover_minutes or Decimal("0")) for r in locked_rows)
    late_count = sum(1 for r in locked_rows if r.is_late)

    for job in jobs:
        if job.id in locked_job_ids:
            # Locked — already in the schedule, skip re-allocation.
            continue
        eligible_ids = [UUID(s) for s in (job.eligible_machine_ids or [])]
        eligible = [machine_by_id[mid] for mid in eligible_ids if mid in machine_by_id]
        if not eligible:
            continue
        # Pick the machine whose tail_end is earliest (after adding changeover)
        best: tuple[datetime, Decimal, M.PsmMachine] | None = None
        for m in eligible:
            co = _resolve_changeover_minutes(
                session,
                tenant_id=tenant_id,
                machine_id=m.id,
                process_family=job.process_family,
                from_ctx=last_ctx.get(m.id, {}),
                to_ctx=job.attribute_context or {},
            )
            candidate_start = tail_end[m.id] + timedelta(minutes=float(co))
            if best is None or candidate_start < best[0]:
                best = (candidate_start, co, m)
        assert best is not None
        start, changeover, machine = best
        end = start + timedelta(minutes=float(job.required_minutes or 0))
        seq_in_machine[machine.id] += 1
        is_late = (
            job.due_date is not None and end.date() > job.due_date
        )
        if is_late:
            late_count += 1
        total_changeover += changeover

        session.add(
            M.PsmAssignment(
                tenant_id=tenant_id,
                scenario_id=scenario_id,
                psm_job_id=job.id,
                psm_machine_id=machine.id,
                sequence_in_machine=seq_in_machine[machine.id],
                planned_start=start,
                planned_end=end,
                changeover_minutes=changeover,
                is_late=is_late,
            )
        )
        assignments_created += 1
        tail_end[machine.id] = end
        last_ctx[machine.id] = job.attribute_context or {}

    session.flush()
    kpis = compute_kpis(
        session,
        tenant_id=tenant_id,
        scenario_id=scenario_id,
        horizon_start=horizon_start,
    )
    scenario.kpis = kpis
    session.commit()
    return {"scenario_id": scenario_id, "assignments_created": assignments_created, "kpis": kpis}


# --------------------------------------------------------------------------
# KPIs
# --------------------------------------------------------------------------


def compute_kpis(
    session: Session, *, tenant_id: UUID, scenario_id: UUID, horizon_start: datetime
) -> dict:
    rows = session.execute(
        select(M.PsmAssignment, M.PsmMachine).join(
            M.PsmMachine, M.PsmMachine.id == M.PsmAssignment.psm_machine_id
        ).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario_id,
        )
    ).all()
    if not rows:
        return {
            "makespan_minutes": "0",
            "on_time_pct": "100",
            "total_changeover_minutes": "0",
            "machine_utilization_pct": "0",
            "longest_idle_gap_minutes": "0",
        }

    makespan_end = max(a.planned_end or horizon_start for a, _ in rows)
    makespan_min = Decimal((makespan_end - horizon_start).total_seconds() / 60.0)

    total_load = sum((a.planned_end - a.planned_start).total_seconds() / 60.0 for a, _ in rows if a.planned_start and a.planned_end)
    machine_count = len({m.id for _, m in rows})
    available = float(makespan_min) * machine_count
    utilization = (Decimal(total_load) / Decimal(available) * Decimal("100")) if available > 0 else Decimal("0")

    total_co = sum((a.changeover_minutes or Decimal("0")) for a, _ in rows)
    late = sum(1 for a, _ in rows if a.is_late)
    on_time = ((Decimal(len(rows)) - Decimal(late)) / Decimal(len(rows)) * Decimal("100")) if rows else Decimal("100")

    # Longest idle gap per machine, then max across machines
    by_machine: dict[UUID, list[M.PsmAssignment]] = {}
    for a, m in rows:
        by_machine.setdefault(m.id, []).append(a)
    longest_gap = Decimal("0")
    for m_id, aas in by_machine.items():
        aas.sort(key=lambda a: (a.sequence_in_machine, a.planned_start or horizon_start))
        prev_end = horizon_start
        for a in aas:
            if a.planned_start and a.planned_start > prev_end:
                gap = Decimal((a.planned_start - prev_end).total_seconds() / 60.0)
                if gap > longest_gap:
                    longest_gap = gap
            if a.planned_end:
                prev_end = a.planned_end
    return {
        "makespan_minutes": str(round(makespan_min, 2)),
        "on_time_pct": str(round(on_time, 2)),
        "total_changeover_minutes": str(total_co),
        "machine_utilization_pct": str(round(utilization, 2)),
        "longest_idle_gap_minutes": str(round(longest_gap, 2)),
    }


# --------------------------------------------------------------------------
# Calendar / critical path / compare / narrate
# --------------------------------------------------------------------------


def patch_assignment(
    session: Session,
    *,
    tenant_id: UUID,
    assignment_id: UUID,
    patch: dict,
) -> M.PsmAssignment:
    """Phase 3f manual drag-reschedule. The Gantt UI calls this when a
    bar is moved or dropped on a different machine row. We:

    1. Validate the new ``psm_machine_id`` (if any) is in the job's
       ``eligible_machine_ids`` list — manual overrides still respect
       the eligibility rules the planner set on the job.
    2. Compute a fresh ``planned_end`` from the new start and the
       job's ``required_minutes`` so the bar's duration stays honest.
    3. Recompute ``sequence_in_machine`` for both the source and
       destination machines so the optimizer's tail-end heuristic
       sees consistent data on the next rerun.
    4. Flip ``is_locked=True`` (unless the caller explicitly cleared
       it) so the next optimize-rerun preserves the manual edit.
    """
    row = session.get(M.PsmAssignment, assignment_id)
    if row is None or row.tenant_id != tenant_id:
        raise NotFoundError("PsmAssignment not found")

    job = session.get(M.PsmJob, row.psm_job_id)
    if job is None:
        raise NotFoundError("PsmJob not found")

    new_machine_id = patch.get("psm_machine_id") or row.psm_machine_id
    if "psm_machine_id" in patch and patch["psm_machine_id"] is not None:
        eligible_str = job.eligible_machine_ids or []
        eligible = {UUID(s) for s in eligible_str}
        if new_machine_id not in eligible:
            raise ValueError(
                f"machine {new_machine_id} not in job's eligible_machine_ids"
            )

    new_start = patch.get("planned_start") or row.planned_start
    if new_start is not None:
        duration_min = float(job.required_minutes or 0)
        new_end = new_start + timedelta(minutes=duration_min)
    else:
        new_end = row.planned_end

    old_machine_id = row.psm_machine_id
    row.psm_machine_id = new_machine_id
    row.planned_start = new_start
    row.planned_end = new_end

    if patch.get("is_locked") is False:
        row.is_locked = False
    else:
        row.is_locked = True

    # Renumber sequence_in_machine on both source and destination so
    # the next optimize-pass sees consistent ordering.
    for mid in {old_machine_id, new_machine_id}:
        siblings = session.execute(
            select(M.PsmAssignment).where(
                M.PsmAssignment.tenant_id == tenant_id,
                M.PsmAssignment.scenario_id == row.scenario_id,
                M.PsmAssignment.psm_machine_id == mid,
            )
        ).scalars().all()
        siblings.sort(key=lambda a: (a.planned_start or datetime.max, a.sequence_in_machine))
        for i, s in enumerate(siblings, start=1):
            s.sequence_in_machine = i

    session.flush()
    session.commit()
    return row


def load_by_family(
    session: Session,
    *,
    tenant_id: UUID,
    scenario_id: UUID,
    bucket_minutes: int = 60,
) -> dict:
    """Phase 3l.3 — aggregate scheduled minutes per (process_family,
    time-bucket) for the step-row Gantt view. Each assignment's
    [planned_start, planned_end] is sliced into ``bucket_minutes``-
    wide windows and contributing minutes are summed by family.

    Output is "tall" — one row per (family, bucket_start) — so the
    front-end can paint a horizontal stack of variable-height bars
    per family row without per-machine clutter."""
    if bucket_minutes < 5 or bucket_minutes > 24 * 60:
        raise ValueError("bucket_minutes must be between 5 and 1440")

    rows = session.execute(
        select(M.PsmAssignment, M.PsmJob).join(
            M.PsmJob, M.PsmJob.id == M.PsmAssignment.psm_job_id
        ).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario_id,
            M.PsmAssignment.planned_start.is_not(None),
            M.PsmAssignment.planned_end.is_not(None),
        )
    ).all()
    if not rows:
        return {
            "scenario_id": scenario_id,
            "bucket_minutes": bucket_minutes,
            "horizon_start": None,
            "horizon_end": None,
            "families": [],
            "buckets": [],
        }

    bucket = timedelta(minutes=bucket_minutes)
    raw_horizon_start = min(a.planned_start for a, _ in rows)
    horizon_end = max(a.planned_end for a, _ in rows)
    # Snap horizon_start down to a bucket boundary aligned to UTC
    # midnight so all buckets across families share endpoints.
    midnight = raw_horizon_start.replace(hour=0, minute=0, second=0, microsecond=0)
    offset_min = (raw_horizon_start - midnight).total_seconds() // 60
    snapped_offset = int((offset_min // bucket_minutes) * bucket_minutes)
    horizon_start = midnight + timedelta(minutes=snapped_offset)

    by_key: dict[tuple[str, datetime], Decimal] = {}
    families: set[str] = set()
    for a, j in rows:
        family = j.process_family
        families.add(family)
        cursor = max(a.planned_start, horizon_start)
        end = a.planned_end
        while cursor < end:
            offset = (cursor - horizon_start).total_seconds() // 60
            bucket_offset_min = int((offset // bucket_minutes) * bucket_minutes)
            bucket_start = horizon_start + timedelta(minutes=bucket_offset_min)
            bucket_end = bucket_start + bucket
            slice_end = min(end, bucket_end)
            minutes = Decimal((slice_end - cursor).total_seconds() / 60.0)
            key = (family, bucket_start)
            by_key[key] = by_key.get(key, Decimal("0")) + minutes
            cursor = bucket_end

    buckets = [
        {
            "process_family": fam,
            "bucket_start": ts,
            "minutes": minutes,
        }
        for (fam, ts), minutes in sorted(by_key.items(), key=lambda x: (x[0][0], x[0][1]))
    ]

    return {
        "scenario_id": scenario_id,
        "bucket_minutes": bucket_minutes,
        "horizon_start": horizon_start,
        "horizon_end": horizon_end,
        "families": sorted(families),
        "buckets": buckets,
    }


def patch_assignments_bulk(
    session: Session,
    *,
    tenant_id: UUID,
    items: list[dict],
) -> list[M.PsmAssignment]:
    """Phase 3g atomic multi-edit. Validates every row first; only
    when all pass do we mutate. A single ineligible-machine error
    aborts the whole batch (the front-end reverts the drag).

    Note: re-numbering ``sequence_in_machine`` happens once per
    affected machine after all rows are patched, so a batch that
    moves three bars onto the same machine ends up with consistent
    [1, 2, 3] sequences instead of three independent renumber passes.
    """
    if not items:
        return []

    rows: list[tuple[M.PsmAssignment, M.PsmJob, dict]] = []
    for it in items:
        aid = it["id"]
        row = session.get(M.PsmAssignment, aid)
        if row is None or row.tenant_id != tenant_id:
            raise NotFoundError(f"PsmAssignment {aid} not found")
        job = session.get(M.PsmJob, row.psm_job_id)
        if job is None:
            raise NotFoundError(f"PsmJob {row.psm_job_id} not found")
        new_machine_id = it.get("psm_machine_id") or row.psm_machine_id
        if it.get("psm_machine_id") is not None:
            eligible = {UUID(s) for s in (job.eligible_machine_ids or [])}
            if new_machine_id not in eligible:
                raise ValueError(
                    f"machine {new_machine_id} not in job's eligible_machine_ids"
                )
        rows.append((row, job, {**it, "psm_machine_id": new_machine_id}))

    affected_machines: set[UUID] = set()
    scenario_ids: set[UUID] = set()
    for row, job, it in rows:
        new_start = it.get("planned_start") or row.planned_start
        if new_start is not None:
            duration_min = float(job.required_minutes or 0)
            row.planned_end = new_start + timedelta(minutes=duration_min)
        affected_machines.add(row.psm_machine_id)
        affected_machines.add(it["psm_machine_id"])
        scenario_ids.add(row.scenario_id)

        row.psm_machine_id = it["psm_machine_id"]
        row.planned_start = new_start
        if it.get("is_locked") is False:
            row.is_locked = False
        else:
            row.is_locked = True

    for sid in scenario_ids:
        for mid in affected_machines:
            siblings = session.execute(
                select(M.PsmAssignment).where(
                    M.PsmAssignment.tenant_id == tenant_id,
                    M.PsmAssignment.scenario_id == sid,
                    M.PsmAssignment.psm_machine_id == mid,
                )
            ).scalars().all()
            siblings.sort(
                key=lambda a: (a.planned_start or datetime.max, a.sequence_in_machine)
            )
            for i, s in enumerate(siblings, start=1):
                s.sequence_in_machine = i

    session.flush()
    session.commit()
    return [r for r, _, _ in rows]


def contributors_for_cell(
    session: Session,
    *,
    tenant_id: UUID,
    scenario_id: UUID,
    work_center_id: UUID,
    period_start: date,
) -> list[UUID]:
    """Phase 3g heatmap drill-down. Returns the assignment ids whose
    [planned_start, planned_end] window overlaps the (work_center,
    day) cell so the timeline can filter to just those bars."""
    day_start = datetime.combine(period_start, datetime.min.time(), tzinfo=timezone.utc)
    day_end = day_start + timedelta(days=1)

    rows = session.execute(
        select(M.PsmAssignment, M.PsmMachine).join(
            M.PsmMachine, M.PsmMachine.id == M.PsmAssignment.psm_machine_id
        ).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario_id,
            M.PsmMachine.work_center_id == work_center_id,
            M.PsmAssignment.planned_start.is_not(None),
            M.PsmAssignment.planned_end.is_not(None),
            M.PsmAssignment.planned_start < day_end,
            M.PsmAssignment.planned_end > day_start,
        )
    ).all()
    return [a.id for a, _ in rows]


def calendar(session: Session, *, tenant_id: UUID, scenario_id: UUID) -> dict:
    rows = session.execute(
        select(M.PsmAssignment, M.PsmMachine, M.PsmJob).join(
            M.PsmMachine, M.PsmMachine.id == M.PsmAssignment.psm_machine_id
        ).join(
            M.PsmJob, M.PsmJob.id == M.PsmAssignment.psm_job_id
        ).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario_id,
        ).order_by(M.PsmMachine.code, M.PsmAssignment.sequence_in_machine)
    ).all()
    scenario = session.get(M.PsmScenario, scenario_id)
    slots = []
    for a, machine, job in rows:
        slots.append({
            "machine_id": machine.id,
            "machine_code": machine.code,
            "sequence": a.sequence_in_machine,
            "job_code": job.code,
            "process_family": job.process_family,
            "planned_start": a.planned_start,
            "planned_end": a.planned_end,
            "changeover_minutes": a.changeover_minutes or Decimal("0"),
            "is_late": a.is_late,
            "due_date": job.due_date,
        })
    return {
        "scenario_id": scenario_id,
        "slots": slots,
        "kpis": (scenario.kpis if scenario else {}),
    }


def critical_path(session: Session, *, tenant_id: UUID, scenario_id: UUID) -> dict:
    """Per scenario, find the chain of jobs whose end-time equals
    makespan. Slack = makespan - end-time per job; the path is the
    sequence with zero slack."""
    rows = session.execute(
        select(M.PsmAssignment, M.PsmMachine, M.PsmJob).join(
            M.PsmMachine, M.PsmMachine.id == M.PsmAssignment.psm_machine_id
        ).join(
            M.PsmJob, M.PsmJob.id == M.PsmAssignment.psm_job_id
        ).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario_id,
        )
    ).all()
    if not rows:
        return {"scenario_id": scenario_id, "makespan_minutes": Decimal("0"), "path": []}

    horizon_start = min(a.planned_start or datetime.now(timezone.utc) for a, _, _ in rows)
    makespan_end = max(a.planned_end or horizon_start for a, _, _ in rows)
    makespan = Decimal((makespan_end - horizon_start).total_seconds() / 60.0)

    # Walk the machine that contains the makespan-end assignment; trace
    # back through preceding assignments on that machine.
    last = max(rows, key=lambda r: r[0].planned_end or horizon_start)
    last_machine_id = last[1].id
    machine_chain = sorted(
        [r for r in rows if r[1].id == last_machine_id],
        key=lambda r: r[0].sequence_in_machine,
    )
    path = []
    for a, m, j in machine_chain:
        duration = Decimal(((a.planned_end or horizon_start) - (a.planned_start or horizon_start)).total_seconds() / 60.0)
        slack = makespan - Decimal(((a.planned_end or horizon_start) - horizon_start).total_seconds() / 60.0)
        path.append({
            "job_code": j.code,
            "machine_code": m.code,
            "duration_minutes": duration,
            "slack_minutes": slack,
            "assignment_id": a.id,
        })
    return {"scenario_id": scenario_id, "makespan_minutes": makespan, "path": path}


def compare(session: Session, *, tenant_id: UUID, scenario_a_id: UUID, scenario_b_id: UUID) -> dict:
    sa = session.get(M.PsmScenario, scenario_a_id)
    sb = session.get(M.PsmScenario, scenario_b_id)
    if sa is None or sa.tenant_id != tenant_id:
        raise NotFoundError("scenario A not found")
    if sb is None or sb.tenant_id != tenant_id:
        raise NotFoundError("scenario B not found")

    def _by_job(scenario_id: UUID) -> dict[UUID, M.PsmAssignment]:
        return {
            a.psm_job_id: a
            for a in session.execute(
                select(M.PsmAssignment).where(
                    M.PsmAssignment.tenant_id == tenant_id,
                    M.PsmAssignment.scenario_id == scenario_id,
                )
            ).scalars().all()
        }

    a_map = _by_job(scenario_a_id)
    b_map = _by_job(scenario_b_id)
    all_job_ids = set(a_map.keys()) | set(b_map.keys())
    job_codes = {
        j.id: j.code
        for j in session.execute(
            select(M.PsmJob).where(
                M.PsmJob.tenant_id == tenant_id,
                M.PsmJob.id.in_(all_job_ids),
            )
        ).scalars().all()
    }

    # Phase 3h: surface human-readable machine codes alongside ids so
    # the compare modal can render "moved from M-DYE-1 → M-DYE-2"
    # without N+1ing through ``/psm/machines`` on the front-end.
    referenced_machine_ids: set[UUID] = set()
    for a in a_map.values():
        if a.psm_machine_id:
            referenced_machine_ids.add(a.psm_machine_id)
    for b in b_map.values():
        if b.psm_machine_id:
            referenced_machine_ids.add(b.psm_machine_id)
    machine_codes = {
        m.id: m.code
        for m in session.execute(
            select(M.PsmMachine).where(
                M.PsmMachine.tenant_id == tenant_id,
                M.PsmMachine.id.in_(referenced_machine_ids),
            )
        ).scalars().all()
    }

    deltas = []
    for jid in all_job_ids:
        a = a_map.get(jid)
        b = b_map.get(jid)
        a_machine = a.psm_machine_id if a else None
        b_machine = b.psm_machine_id if b else None
        a_start = a.planned_start if a else None
        b_start = b.planned_start if b else None
        changed = (a_machine != b_machine) or (a_start != b_start)
        deltas.append({
            "psm_job_id": jid,
            "job_code": job_codes.get(jid, str(jid)),
            "a_machine_id": a_machine,
            "a_machine_code": machine_codes.get(a_machine) if a_machine else None,
            "b_machine_id": b_machine,
            "b_machine_code": machine_codes.get(b_machine) if b_machine else None,
            "a_start": a_start,
            "b_start": b_start,
            "changed": changed,
        })
    return {
        "scenario_a_id": scenario_a_id,
        "scenario_b_id": scenario_b_id,
        "a_kpis": sa.kpis or {},
        "b_kpis": sb.kpis or {},
        "a_code": sa.code,
        "b_code": sb.code,
        "deltas": deltas,
    }


def compare_narrate(
    session: Session,
    *,
    tenant_id: UUID,
    scenario_a_id: UUID,
    scenario_b_id: UUID,
) -> dict:
    """Phase 3h "what changed" narrative for a scenario comparison.
    Reuses :func:`compare` to gather the deltas + KPIs, then routes
    them through :func:`app.genai.narrate.compose_compare_narrative`
    (Gemini ``gemini-2.5-flash`` when available, deterministic
    fallback otherwise)."""
    from app.genai.narrate import (
        CompareJobMove,
        CompareNarrateRequest,
        compose_compare_narrative,
    )

    cmp = compare(
        session,
        tenant_id=tenant_id,
        scenario_a_id=scenario_a_id,
        scenario_b_id=scenario_b_id,
    )
    moves = [
        CompareJobMove(
            job_code=d["job_code"],
            a_machine_code=d.get("a_machine_code"),
            b_machine_code=d.get("b_machine_code"),
            a_start=d["a_start"].isoformat() if d.get("a_start") else None,
            b_start=d["b_start"].isoformat() if d.get("b_start") else None,
        )
        for d in cmp["deltas"]
        if d["changed"]
    ]
    unchanged = sum(1 for d in cmp["deltas"] if not d["changed"])
    summary, highlights = compose_compare_narrative(
        CompareNarrateRequest(
            a_code=cmp.get("a_code") or str(scenario_a_id),
            b_code=cmp.get("b_code") or str(scenario_b_id),
            a_kpis=cmp.get("a_kpis") or {},
            b_kpis=cmp.get("b_kpis") or {},
            moves=moves,
            unchanged_count=unchanged,
        )
    )
    return {
        "scenario_a_id": scenario_a_id,
        "scenario_b_id": scenario_b_id,
        "summary": summary,
        "highlights": highlights,
    }


def narrate(session: Session, *, tenant_id: UUID, scenario_id: UUID) -> dict:
    """Shift summary. Routes through ``app.genai.narrate``: Gemini
    (gemini-2.5-flash) when configured, deterministic template fallback
    otherwise. Same return shape either way so callers don't branch."""
    from app.genai import narrate as genai_narrate

    scenario = session.get(M.PsmScenario, scenario_id)
    if scenario is None or scenario.tenant_id != tenant_id:
        raise NotFoundError("PsmScenario not found")
    cal = calendar(session, tenant_id=tenant_id, scenario_id=scenario_id)
    slots = cal["slots"]
    kpis = cal["kpis"] or {}

    if not slots:
        return {
            "scenario_id": scenario_id,
            "summary": f"Scenario {scenario.code} has no scheduled jobs yet.",
            "highlights": [],
        }

    late_jobs = [s for s in slots if s["is_late"]]
    machines_used = len({s["machine_id"] for s in slots})

    req = genai_narrate.NarrateRequest(
        scenario_code=scenario.code,
        job_count=len(slots),
        machine_count=machines_used,
        makespan_minutes=str(kpis.get("makespan_minutes", "0")),
        on_time_pct=str(kpis.get("on_time_pct", "100")),
        total_changeover_minutes=str(kpis.get("total_changeover_minutes", "0")),
        machine_utilization_pct=str(kpis.get("machine_utilization_pct", "0")),
        longest_idle_gap_minutes=str(kpis.get("longest_idle_gap_minutes", "0")),
        late_job_codes=[s["job_code"] for s in late_jobs],
    )
    summary, highlights = genai_narrate.compose_summary(req)
    return {"scenario_id": scenario_id, "summary": summary, "highlights": highlights}


# --------------------------------------------------------------------------
# CP-SAT optimizer (Phase 2e+; opt-in via [scheduling] dep group)
# --------------------------------------------------------------------------


def optimize_cp_sat(
    session: Session,
    *,
    tenant_id: UUID,
    scenario_id: UUID,
    horizon_start: datetime | None = None,
    time_budget_seconds: int = 10,
) -> dict:
    """OR-Tools CP-SAT optimizer. Provably-optimal-or-best-found-within-
    time-budget vs. the heuristic's greedy first-fit. Same input/output
    contract: reads PROPOSED+PLANNED jobs, writes PsmAssignment rows,
    caches KPIs on the scenario row.

    Model:
    - Each job has an integer ``start`` var; ``end = start + required_minutes``.
    - Each (job, eligible_machine) pair gets an OptionalIntervalVar with
      a presence boolean. ExactlyOne presence per job picks the machine.
    - Each machine has AddNoOverlap on its optional intervals — that's
      the resource constraint.
    - Sequence-dependent setup is **not** modeled in this MVP; the
      heuristic already handles it. Adding pairwise transition
      constraints scales O(N²×M) and is the next iteration.
    - Objective: minimize makespan = max(end_j over all jobs).

    Lateness: jobs whose ``end`` exceeds their due-date converted to
    minutes-from-horizon-start are flagged ``is_late=True`` after the
    fact (not in the objective for this MVP — keeping the model
    primary-objective-only since CP-SAT's lex-min of multi-objective
    is awkward for first iteration).

    Raises ``RuntimeError`` if the optional ``[scheduling]`` extras
    aren't installed (ortools missing)."""
    try:
        from ortools.sat.python import cp_model
    except ImportError as e:
        raise RuntimeError(
            "scheduling extras not installed. Run: pip install -e '.[scheduling]'"
        ) from e

    scenario = session.get(M.PsmScenario, scenario_id)
    if scenario is None or scenario.tenant_id != tenant_id:
        raise NotFoundError("PsmScenario not found")

    horizon_start = horizon_start or datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    jobs = session.execute(
        select(M.PsmJob).where(
            M.PsmJob.tenant_id == tenant_id,
            M.PsmJob.status.in_(("PROPOSED", "PLANNED")),
        ).order_by(M.PsmJob.code)
    ).scalars().all()

    # Phase 3f: locked rows (planner manually moved them in the Gantt)
    # are preserved verbatim. Their (start, machine) become hard
    # constraints on the matching CP-SAT vars below.
    locked_rows = session.execute(
        select(M.PsmAssignment).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario_id,
            M.PsmAssignment.is_locked.is_(True),
        )
    ).scalars().all()
    locked_by_job: dict[UUID, M.PsmAssignment] = {a.psm_job_id: a for a in locked_rows}

    if not jobs:
        session.execute(
            delete(M.PsmAssignment).where(
                M.PsmAssignment.tenant_id == tenant_id,
                M.PsmAssignment.scenario_id == scenario_id,
                M.PsmAssignment.is_locked.is_(False),
            )
        )
        session.commit()
        return {
            "scenario_id": scenario_id,
            "assignments_created": 0,
            "kpis": compute_kpis(
                session, tenant_id=tenant_id, scenario_id=scenario_id, horizon_start=horizon_start
            ),
            "solver_status": "EMPTY",
        }

    machines = session.execute(
        select(M.PsmMachine).where(
            M.PsmMachine.tenant_id == tenant_id,
            M.PsmMachine.is_active.is_(True),
        )
    ).scalars().all()
    machine_by_id = {m.id: m for m in machines}

    # Integer horizon: sum of all required_minutes is a safe upper bound.
    upper = int(sum(int(j.required_minutes or 0) for j in jobs)) or 1
    upper = max(upper, 60)  # at least one hour

    model = cp_model.CpModel()

    starts: dict[UUID, "cp_model.IntVar"] = {}
    ends: dict[UUID, "cp_model.IntVar"] = {}
    presences: dict[tuple[UUID, UUID], "cp_model.BoolVar"] = {}  # (job_id, machine_id)
    intervals_per_machine: dict[UUID, list] = {m.id: [] for m in machines}

    for job in jobs:
        eligible_ids_str = job.eligible_machine_ids or []
        eligible_ids = [UUID(s) for s in eligible_ids_str if UUID(s) in machine_by_id]
        if not eligible_ids:
            continue
        duration = int(job.required_minutes or 0)
        if duration <= 0:
            duration = 1
        start = model.NewIntVar(0, upper, f"start_{job.id.hex[:6]}")
        end = model.NewIntVar(0, upper, f"end_{job.id.hex[:6]}")
        starts[job.id] = start
        ends[job.id] = end
        presence_lits = []
        for mid in eligible_ids:
            pres = model.NewBoolVar(f"p_{job.id.hex[:6]}_{mid.hex[:6]}")
            presences[(job.id, mid)] = pres
            iv = model.NewOptionalIntervalVar(
                start, duration, end, pres, f"iv_{job.id.hex[:6]}_{mid.hex[:6]}"
            )
            intervals_per_machine[mid].append(iv)
            presence_lits.append(pres)
        model.AddExactlyOne(presence_lits)

        # Phase 3f: pin locked jobs to their recorded start + machine
        # so the solver schedules everything else around them.
        locked = locked_by_job.get(job.id)
        if locked and locked.planned_start is not None and locked.psm_machine_id in eligible_ids:
            offset_min = int((locked.planned_start - horizon_start).total_seconds() // 60)
            offset_min = max(0, min(offset_min, upper))
            model.Add(start == offset_min)
            model.Add(presences[(job.id, locked.psm_machine_id)] == 1)

    for mid, ivs in intervals_per_machine.items():
        if ivs:
            model.AddNoOverlap(ivs)

    # Objective: minimize makespan
    makespan = model.NewIntVar(0, upper, "makespan")
    if ends:
        model.AddMaxEquality(makespan, list(ends.values()))
    model.Minimize(makespan)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_budget_seconds)
    solver.parameters.num_search_workers = 4
    status = solver.Solve(model)

    status_str = solver.StatusName(status)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        # Don't mutate assignments on infeasible/unknown — leave whatever
        # heuristic placed.
        return {
            "scenario_id": scenario_id,
            "assignments_created": 0,
            "kpis": scenario.kpis or {},
            "solver_status": status_str,
        }

    # Wipe only the unlocked assignments — locked rows survive the
    # re-solve untouched (their start/machine were hard-pinned in the
    # model so the new placements respect them).
    session.execute(
        delete(M.PsmAssignment).where(
            M.PsmAssignment.tenant_id == tenant_id,
            M.PsmAssignment.scenario_id == scenario_id,
            M.PsmAssignment.is_locked.is_(False),
        )
    )
    session.flush()

    # Group solved jobs by machine to assign sequence_in_machine.
    # Seed each machine list with its locked rows so unlocked rows are
    # numbered after the locked prefix.
    placements: dict[UUID, list[tuple[int, M.PsmJob]]] = {}
    for job in jobs:
        if job.id not in starts:
            continue
        if job.id in locked_by_job:
            # Locked — already in DB; don't re-write from the solve.
            continue
        eligible_ids = [UUID(s) for s in (job.eligible_machine_ids or [])]
        chosen_mid = None
        for mid in eligible_ids:
            if (job.id, mid) in presences and solver.Value(presences[(job.id, mid)]):
                chosen_mid = mid
                break
        if chosen_mid is None:
            continue
        s_min = solver.Value(starts[job.id])
        placements.setdefault(chosen_mid, []).append((s_min, job))

    # Pre-existing locked rows on each machine define the starting
    # sequence number; new rows queue after them.
    locked_seq_by_machine: dict[UUID, int] = {}
    for row in locked_rows:
        prev = locked_seq_by_machine.get(row.psm_machine_id, 0)
        if row.sequence_in_machine > prev:
            locked_seq_by_machine[row.psm_machine_id] = row.sequence_in_machine

    assignments_created = len(locked_rows)
    for mid, items in placements.items():
        items.sort(key=lambda t: t[0])
        seq_start = locked_seq_by_machine.get(mid, 0)
        for seq_offset, (s_min, job) in enumerate(items, start=1):
            seq = seq_start + seq_offset
            start_dt = horizon_start + timedelta(minutes=s_min)
            end_dt = start_dt + timedelta(minutes=int(job.required_minutes or 0))
            is_late = job.due_date is not None and end_dt.date() > job.due_date
            session.add(
                M.PsmAssignment(
                    tenant_id=tenant_id,
                    scenario_id=scenario_id,
                    psm_job_id=job.id,
                    psm_machine_id=mid,
                    sequence_in_machine=seq,
                    planned_start=start_dt,
                    planned_end=end_dt,
                    changeover_minutes=Decimal("0"),  # CP-SAT MVP: not modeled
                    is_late=is_late,
                )
            )
            assignments_created += 1

    session.flush()
    kpis = compute_kpis(
        session,
        tenant_id=tenant_id,
        scenario_id=scenario_id,
        horizon_start=horizon_start,
    )
    scenario.kpis = kpis
    session.commit()
    return {
        "scenario_id": scenario_id,
        "assignments_created": assignments_created,
        "kpis": kpis,
        "solver_status": status_str,
    }
