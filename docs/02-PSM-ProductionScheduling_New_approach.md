Pausing the PSM implementation. The user's question is fundamental — getting buy-in on the engine + visualization before coding is the right call.

Phase 2e Redesign: Better than Gantt + Basic Queues
What's wrong with the original plan
The dev plan called for planning.psm_queue (an ordered list per machine), planning.changeover_rule, and a "Gantt API". That's just storage + visualization — no actual optimizer. A planner manually drags jobs around a Gantt chart while the system tracks changeovers.

That's 1990s textile ERP. We can do significantly better.

Better optimization engines
Approach	Best for	Tradeoffs
OR-Tools CP-SAT ⭐ recommended	Textile/apparel scheduling — sequence-dependent changeovers, due dates, eligible-machine constraints, multi-shift calendars. Apache 2.0, used by Google internally, proven at scale.	~5min runtime ceiling for huge instances; provably optimal or best-found-within-time.
MILP via HiGHS / CBC	Cleaner problems with linear changeover penalties; multi-plant balancing	Less natural for sequence-dependent constraints than CP-SAT.
Heuristic priority rules (EDD, SPT, critical-ratio, slack-per-op)	Sub-second triage runs, online/event-driven re-sequencing	Suboptimal vs. CP-SAT but ~100x faster.
Genetic algorithms / Simulated annealing	Very large problems where CP-SAT times out	Hard to validate, no optimality guarantee, harder to debug.
Reinforcement Learning	Repetitive patterns where you can train on past outcomes	Expensive to train, validation nightmare, regulator-unfriendly. Premature for us.
Hybrid CP-SAT + heuristic warm-start	Best of both worlds: fast initial sequence + CP-SAT refinement	What I'd actually recommend in production.
My recommendation: OR-Tools CP-SAT as the core, with EDD heuristics for instant triage and event-driven re-runs. Skip RL until we have a year of run data and a real ML team.

Better visualizations than Gantt
Gantt charts are bad at:

Comparing scenarios side-by-side
Showing bottleneck/slack
High job counts (>50 jobs becomes spaghetti)
Mobile/tablet viewing
Layered alternatives (each is just a different shape of the same underlying data — pick whichever fits the question being asked):

Per-machine resource calendar (Google-Calendar-style swim lanes). Default view. Cleaner than Gantt for sequence + duration; readable on mobile.
Capacity heatmap (already shipped in PCM): (machine × time-block) with color-coded utilization. Best for spotting overload patterns.
Critical-Path Method (CPM) network diagram — shows dependencies + slack visually; reveals the bottleneck path that determines makespan.
Sankey diagram for material flow through machines — useful for the "where does the bottleneck propagate?" question.
Schedule-quality KPI card — single-pane dashboard showing makespan, on-time %, total changeover minutes, machine utilization, % of jobs late, longest idle gap. The "is the schedule any good?" view.
Side-by-side scenario diff — two compact KPI cards + a "what changed" list. Far better than overlaying two Gantts.
🧠 AI shift summary (Claude haiku) — natural-language narration of the schedule: "Loom #3 idle 14:00–18:00 Tue because dye batch 23 runs 90min long — moving job 47 (white shade, 40m fabric) into that window saves 3 hours of makespan." Goes to ops via Slack/SMS, not just a UI.
What-if probe API — "if I reduce loom 5 capacity 50%, what's the impact on Q3 deliveries?" Returns the diff in 5 seconds. Beats interactive Gantt dragging.
Revised Phase 2e architecture
Replace the original 3-table plan with this 5-table + optimizer plan:

Table	Purpose
planning.psm_machine	Per-machine config: eligible_process_families, available_minutes_per_day, setup_time_default. Lets a CP-SAT model treat machines as discrete resources.
planning.psm_job	One row per production_order × routing_op. Columns: required_minutes, eligible_machine_ids JSON, due_date (from SO), priority, attribute_context JSON (shade/GSM/etc. for changeover lookup).
planning.psm_changeover_rule	(kept from original): from_attrs JSON, to_attrs JSON, machine_id?, family?, changeover_minutes, priority.
planning.psm_assignment	The optimizer's output: (job_id, machine_id, planned_start, planned_end, sequence_in_machine, scenario_id). Replaces psm_queue.
planning.psm_scenario	Scenario container: code, name, status (DRAFT/COMMITTED/ARCHIVED), parent_scenario_id, kpis JSON (makespan, on-time %, total_changeover_minutes), notes.
Service layer:

psm_optimizer.solve(scenario_id, time_budget_seconds=60) — calls OR-Tools CP-SAT. Returns assignments.
psm_optimizer.solve_heuristic(scenario_id) — EDD + critical-ratio fast path; useful for inline calls.
psm_service.compute_kpis(scenario_id) — makespan, on-time %, util%, changeover minutes.
psm_service.clone_main_to_scenario(name) — what-if scaffolding.
psm_service.commit_scenario(scenario_id) — replace MAIN with this scenario's assignments.
psm_service.compare_scenarios(a, b) — side-by-side KPI diff + per-job changes.
psm_service.ai_narrate(scenario_id) — Claude API call; returns text summary.
Endpoints under /api/v1/planning/psm/*:

POST /jobs/build-from-production-orders (one-off: turn live POs into jobs)
POST /optimize (CP-SAT) and /optimize-fast (heuristic)
POST /scenarios, /scenarios/{id}/clone-from-main, /scenarios/{id}/commit
GET /scenarios/{id}/kpis, /scenarios/{id}/calendar (machine swim lanes), /scenarios/{id}/critical-path, /scenarios/{id}/ai-narrate
POST /scenarios/compare
POST /probe (what-if without persisting: pass a delta, get KPIs)
Dependencies:

[scheduling] optional group: ortools>=9.10 (~50MB; Apache 2.0)
AI narration uses the existing Claude API path (Phase 2j later); for now narrate via a deterministic template + KPIs.
Disciplined scope for the commit
To keep this a single sub-phase commit:

Tables + RLS migration.
Job-builder service (production_order × routing_op → psm_job rows).
Heuristic optimizer (EDD + critical-ratio) — proves the architecture without OR-Tools dep.
KPI computation.
Scenarios (clone/commit/compare).
Calendar + critical-path data endpoints (no rendering — JSON only).
Tests.
OR-Tools CP-SAT lands in Phase 2e+ (a follow-up commit in the same chain) so the heavy dep is opt-in and the heuristic path is the always-available fallback. AI narration lands in Phase 2j alongside the other Claude API integrations.


