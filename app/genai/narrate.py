"""Generic shift-summary / narration helper.

Today's only caller is ``planning.psm_service.narrate``. The PSM call
constructs a ``NarrateRequest`` (deterministic facts only — no PII,
no free-form transcripts) and asks ``compose_summary`` for a Gemini-
flavored prose summary. If Gemini is unreachable, the fallback returns
the same template string the deterministic narrator already produces.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.genai import client as genai_client


@dataclass
class NarrateRequest:
    scenario_code: str
    job_count: int
    machine_count: int
    makespan_minutes: str
    on_time_pct: str
    total_changeover_minutes: str
    machine_utilization_pct: str
    longest_idle_gap_minutes: str
    late_job_codes: list[str]


def _fallback(req: NarrateRequest) -> tuple[str, list[str]]:
    summary = (
        f"Scenario {req.scenario_code}: {req.job_count} jobs across "
        f"{req.machine_count} machine(s); makespan {req.makespan_minutes}m, "
        f"on-time {req.on_time_pct}%, "
        f"changeover {req.total_changeover_minutes}m, "
        f"utilization {req.machine_utilization_pct}%."
    )
    highlights: list[str] = []
    if req.late_job_codes:
        head = ", ".join(req.late_job_codes[:5])
        if len(req.late_job_codes) > 5:
            head += "..."
        highlights.append(
            f"{len(req.late_job_codes)} job(s) past due: {head}"
        )
    try:
        from decimal import Decimal as _D

        if _D(req.longest_idle_gap_minutes) > _D("60"):
            highlights.append(
                f"Longest idle gap is {req.longest_idle_gap_minutes}m — "
                f"investigate sequencing on that machine."
            )
        if _D(req.total_changeover_minutes) > _D("120"):
            highlights.append(
                f"Total changeover {req.total_changeover_minutes}m — group "
                f"jobs by attribute (shade, GSM) to reduce."
            )
    except Exception:
        pass
    return summary, highlights


@dataclass
class CompareJobMove:
    job_code: str
    a_machine_code: str | None
    b_machine_code: str | None
    a_start: str | None
    b_start: str | None


@dataclass
class CompareNarrateRequest:
    a_code: str
    b_code: str
    a_kpis: dict
    b_kpis: dict
    moves: list[CompareJobMove]
    unchanged_count: int


def _compare_fallback(req: CompareNarrateRequest) -> tuple[str, list[str]]:
    """Deterministic compare narrative used when Gemini isn't reachable.
    Surfaces the same observations a human would: KPI deltas (signed)
    and the top few job moves by name."""
    a_make = req.a_kpis.get("makespan_minutes", "—")
    b_make = req.b_kpis.get("makespan_minutes", "—")
    a_on = req.a_kpis.get("on_time_pct", "—")
    b_on = req.b_kpis.get("on_time_pct", "—")
    a_util = req.a_kpis.get("machine_utilization_pct", "—")
    b_util = req.b_kpis.get("machine_utilization_pct", "—")

    summary = (
        f"Comparing {req.a_code} vs {req.b_code}: "
        f"makespan {a_make}m → {b_make}m, "
        f"on-time {a_on}% → {b_on}%, "
        f"utilization {a_util}% → {b_util}%. "
        f"{len(req.moves)} job(s) changed, {req.unchanged_count} unchanged."
    )
    highlights: list[str] = []
    moved = [m for m in req.moves if (m.a_machine_code or "") != (m.b_machine_code or "")]
    if moved:
        head = ", ".join(
            f"{m.job_code} ({m.a_machine_code or '—'}→{m.b_machine_code or '—'})"
            for m in moved[:3]
        )
        if len(moved) > 3:
            head += f" + {len(moved) - 3} more"
        highlights.append(f"Machine reassignments: {head}")
    rescheduled = [
        m for m in req.moves if m.a_start != m.b_start and (m.a_machine_code or "") == (m.b_machine_code or "")
    ]
    if rescheduled:
        highlights.append(f"{len(rescheduled)} job(s) rescheduled on same machine.")
    return summary, highlights


def compose_compare_narrative(req: CompareNarrateRequest) -> tuple[str, list[str]]:
    """Phase 3h Gemini-flavored "what changed" summary for a scenario
    comparison. Same Gemini-or-fallback pattern as ``compose_summary``."""
    client = genai_client.get_client()
    if client is None:
        return _compare_fallback(req)

    schema = {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "highlights": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["summary", "highlights"],
    }
    move_lines = "\n".join(
        f"- {m.job_code}: machine {m.a_machine_code or 'none'} → {m.b_machine_code or 'none'}; "
        f"start {m.a_start or '?'} → {m.b_start or '?'}"
        for m in req.moves[:25]  # cap to keep prompt small
    )
    prompt = f"""You are a textile/apparel production planning assistant.
Two scheduling scenarios are being compared. Write a 1-2 sentence
summary of what changed between them and a short list of risk
highlights (KPI regressions, machine reassignments, lateness shifts).
Stay terse; do not invent facts that aren't in the data below.

Scenario A: {req.a_code}
A KPIs: makespan={req.a_kpis.get('makespan_minutes', '—')}m, on-time={req.a_kpis.get('on_time_pct', '—')}%, util={req.a_kpis.get('machine_utilization_pct', '—')}%, changeover={req.a_kpis.get('total_changeover_minutes', '—')}m

Scenario B: {req.b_code}
B KPIs: makespan={req.b_kpis.get('makespan_minutes', '—')}m, on-time={req.b_kpis.get('on_time_pct', '—')}%, util={req.b_kpis.get('machine_utilization_pct', '—')}%, changeover={req.b_kpis.get('total_changeover_minutes', '—')}m

{len(req.moves)} job(s) differ between A and B. {req.unchanged_count} unchanged.
Job moves (showing up to 25):
{move_lines}
"""
    try:
        body = client.generate_json(
            model="gemini-2.5-flash",
            prompt=prompt,
            schema=schema,
        )
    except Exception:
        return _compare_fallback(req)
    summary = (body.get("summary") or "").strip()
    highlights = body.get("highlights") or []
    if not summary:
        return _compare_fallback(req)
    return summary, [str(h) for h in highlights if h]


def compose_summary(req: NarrateRequest) -> tuple[str, list[str]]:
    """Return ``(summary, highlights)``. Uses Gemini when available,
    deterministic fallback otherwise."""
    client = genai_client.get_client()
    if client is None:
        return _fallback(req)

    schema = {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "highlights": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["summary", "highlights"],
    }
    prompt = f"""You are a textile/apparel production planning assistant.
Produce a concise shift summary and a short list of risk highlights for
the production schedule below. Keep the summary to one or two sentences;
the highlights should each be a single line and only mention real
issues (late jobs, idle gaps over 60 minutes, total changeover over
120 minutes).

Scenario: {req.scenario_code}
Jobs scheduled: {req.job_count} on {req.machine_count} machine(s)
Makespan minutes: {req.makespan_minutes}
On-time percentage: {req.on_time_pct}
Total changeover minutes: {req.total_changeover_minutes}
Machine utilization percentage: {req.machine_utilization_pct}
Longest idle gap minutes: {req.longest_idle_gap_minutes}
Late job codes: {", ".join(req.late_job_codes) if req.late_job_codes else "none"}
"""
    try:
        body = client.generate_json(
            model="gemini-2.5-flash",
            prompt=prompt,
            schema=schema,
        )
    except Exception:
        return _fallback(req)
    summary = (body.get("summary") or "").strip()
    highlights = body.get("highlights") or []
    if not summary:
        return _fallback(req)
    return summary, [str(h) for h in highlights if h]
