/**
 * Phase 3f / 3g planning canvas.
 *
 * Layout:
 *   ┌────────────────────────────────────────────┬──────────────┐
 *   │ Toolbar (scenario + Rerun heuristic / CP-SAT)              │
 *   │ KPI strip                                                  │
 *   │ vis-timeline (resource Gantt, multi-select drag)           │   Scenario
 *   │ Gemini narration                                           │   Panel
 *   │ PCM heatmap (click a cell → filters timeline)              │
 *   └────────────────────────────────────────────┴──────────────┘
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  fetchHeatmapContributors,
  useOptimizeCpSat,
  useOptimizeHeuristic,
  usePcmHeatmap,
  usePsmAssignments,
  usePsmCriticalPath,
  usePsmJobs,
  usePsmLoadByFamily,
  usePsmMachines,
  usePsmNarrate,
  usePsmScenarios,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toaster";
import { PcmHeatmap } from "./planning/PcmHeatmap";
import { PsmTimeline } from "./planning/PsmTimeline";
import { ScenarioPanel } from "./planning/ScenarioPanel";
import { useUndoRedo } from "./planning/useUndoRedo";

export function PlanningPage() {
  const { t } = useTranslation();
  const toast = useToast();

  const scenarios = usePsmScenarios();
  const machines = usePsmMachines();
  const jobs = usePsmJobs();
  const heatmap = usePcmHeatmap(14);

  const [scenarioId, setScenarioId] = useState<string | undefined>();
  // Phase 3g — filter set + active heatmap cell. ``filterIds === null``
  // means no filter, ``new Set()`` means "filter to nothing" (which
  // we never hit; we clear the filter when contributors comes back
  // empty so the planner doesn't see a fully-greyed timeline).
  const [filterIds, setFilterIds] = useState<Set<string> | null>(null);
  const [activeCell, setActiveCell] = useState<{
    workCenterId: string;
    periodStart: string;
  } | null>(null);

  useEffect(() => {
    if (!scenarioId && scenarios.data && scenarios.data.length > 0) {
      const active = scenarios.data.find((s) => s.status === "ACTIVE") ?? scenarios.data[0];
      setScenarioId(active.id);
    }
  }, [scenarios.data, scenarioId]);

  // Drop the cell filter whenever the planner switches scenarios —
  // contributors are scenario-scoped.
  useEffect(() => {
    setFilterIds(null);
    setActiveCell(null);
  }, [scenarioId]);

  const assignments = usePsmAssignments(scenarioId);
  const narrate = usePsmNarrate(scenarioId);
  const cp = usePsmCriticalPath(scenarioId);
  const [showCriticalPath, setShowCriticalPath] = useState(true);
  const [groupBy, setGroupBy] = useState<"machine" | "step">("machine");
  // Only fetch load-by-family when the planner has actually toggled
  // into step mode — saves a round-trip on the common case.
  const loadByFamily = usePsmLoadByFamily(
    groupBy === "step" ? scenarioId : undefined,
    60,
  );
  const criticalPathIds = useMemo(() => {
    if (!showCriticalPath || !cp.data) return null;
    const ids = new Set<string>();
    for (const step of cp.data.path) {
      if (step.assignment_id) ids.add(step.assignment_id);
    }
    return ids.size ? ids : null;
  }, [showCriticalPath, cp.data]);
  const heuristic = useOptimizeHeuristic();
  const cpSat = useOptimizeCpSat();

  const scenario = useMemo(
    () => scenarios.data?.find((s) => s.id === scenarioId),
    [scenarios.data, scenarioId],
  );

  // Phase 3h: drag undo / redo. The timeline callback hands us
  // before/after snapshots after every successful drag; we turn
  // those into an entry on the undo stack.
  const undoRedo = useUndoRedo();
  const onMutationCommitted = useCallback(
    (before: Parameters<typeof undoRedo.buildEntry>[0], after: Parameters<typeof undoRedo.buildEntry>[1]) => {
      undoRedo.push(undoRedo.buildEntry(before, after));
    },
    [undoRedo],
  );

  const onUndo = useCallback(async () => {
    if (!undoRedo.canUndo()) return;
    try {
      const updated = await undoRedo.undo();
      if (updated) toast.info(`Undid ${updated.length} edit${updated.length === 1 ? "" : "s"}.`);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }, [undoRedo, toast]);

  const onRedo = useCallback(async () => {
    if (!undoRedo.canRedo()) return;
    try {
      const updated = await undoRedo.redo();
      if (updated) toast.info(`Redid ${updated.length} edit${updated.length === 1 ? "" : "s"}.`);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }, [undoRedo, toast]);

  // Bind Ctrl+Z / Cmd+Z and Ctrl+Shift+Z / Cmd+Shift+Z to undo/redo.
  // Skip when focus is in a text field so PIN-edit and form fields
  // keep their native undo behaviour.
  useEffect(() => {
    function isFormFocus(): boolean {
      const t = document.activeElement;
      if (!t) return false;
      const tag = t.tagName;
      return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t as HTMLElement).isContentEditable;
    }
    function onKey(e: KeyboardEvent) {
      if (isFormFocus()) return;
      const mod = e.ctrlKey || e.metaKey;
      if (!mod) return;
      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) {
        e.preventDefault();
        void onUndo();
      } else if ((key === "z" && e.shiftKey) || key === "y") {
        e.preventDefault();
        void onRedo();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onUndo, onRedo]);

  async function rerunHeuristic() {
    if (!scenarioId) return;
    try {
      const r = await heuristic.mutateAsync(scenarioId);
      toast.success(`Heuristic: ${r.assignments_created} assignments`);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function rerunCpSat() {
    if (!scenarioId) return;
    try {
      const r = await cpSat.mutateAsync({ scenarioId });
      toast.success(`CP-SAT (${r.solver_status}): ${r.assignments_created} assignments`);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function onHeatmapCellClick(workCenterId: string, periodStart: string) {
    if (!scenarioId) return;
    // Toggle off when the same cell is clicked again.
    if (
      activeCell &&
      activeCell.workCenterId === workCenterId &&
      activeCell.periodStart === periodStart
    ) {
      setActiveCell(null);
      setFilterIds(null);
      return;
    }
    try {
      const r = await fetchHeatmapContributors(scenarioId, workCenterId, periodStart);
      if (r.assignment_ids.length === 0) {
        toast.info("No contributing assignments on this cell.");
        return;
      }
      setActiveCell({ workCenterId, periodStart });
      setFilterIds(new Set(r.assignment_ids));
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold">{t("planning.title")}</h1>
          <p className="mt-1 text-sm text-slate-500">{t("planning.subtitle")}</p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={scenarioId ?? ""}
            onChange={(e) => setScenarioId(e.target.value || undefined)}
            className="h-9 rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            <option value="">— {t("planning.scenario")} —</option>
            {scenarios.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.code} · {s.name} · {s.status}
              </option>
            ))}
          </select>
          <Button
            variant="outline"
            size="sm"
            disabled={!undoRedo.canUndo()}
            onClick={onUndo}
            title="Undo last drag (Ctrl/Cmd+Z)"
          >
            ↶ Undo
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!undoRedo.canRedo()}
            onClick={onRedo}
            title="Redo (Ctrl/Cmd+Shift+Z)"
          >
            ↷ Redo
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!scenarioId || heuristic.isPending}
            onClick={rerunHeuristic}
          >
            {heuristic.isPending ? t("planning.optimizing") : t("planning.rerunHeuristic")}
          </Button>
          <Button size="sm" disabled={!scenarioId || cpSat.isPending} onClick={rerunCpSat}>
            {cpSat.isPending ? t("planning.optimizing") : t("planning.rerunCpSat")}
          </Button>
        </div>
      </header>

      {/* Phase 3l discoverability: PCM heatmap is the cross-MO
           capacity surface — render it whether or not a scenario is
           selected, so users land on /planning and immediately see
           "this is where PCM lives". */}
      <div className="mt-6">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-700">
            {t("planning.capacityHeatmap")} (PCM, next 14 days)
          </h2>
          <span className="text-[11px] text-slate-400">
            <span
              className="mr-1 inline-block h-2 w-2 rounded-sm align-middle"
              style={{ backgroundColor: "#d1fae5" }}
            />
            idle
            <span
              className="ml-2 mr-1 inline-block h-2 w-2 rounded-sm align-middle"
              style={{ backgroundColor: "#f59e0b" }}
            />
            ~80%
            <span
              className="ml-2 mr-1 inline-block h-2 w-2 rounded-sm align-middle"
              style={{ backgroundColor: "#e11d48" }}
            />
            overloaded
          </span>
        </div>
        <div className="mt-2">
          <PcmHeatmap
            data={heatmap.data}
            onCellClick={onHeatmapCellClick}
            activeCell={activeCell}
          />
        </div>
        <p className="mt-1 text-[11px] text-slate-400">
          Click a cell to filter the timeline below to its contributing
          assignments. PCM seed: ``python -m scripts.seed_demo`` (or
          POST /planning/pcm/seed-capacity per work-centre).
        </p>
      </div>

      {!scenarioId ? (
        <div className="mt-6 rounded-lg border border-dashed border-slate-300 bg-white p-12 text-center text-sm text-slate-500">
          {t("planning.noScenario")}
        </div>
      ) : (
        <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-[1fr_280px]">
          <div className="space-y-4">
            <KpiStrip kpis={scenario?.kpis} />

            {filterIds && (
              <div className="flex items-center justify-between rounded-lg border border-brand-200 bg-brand-50 px-3 py-2 text-xs">
                <span>
                  Filtering to <strong>{filterIds.size}</strong> assignment{filterIds.size === 1 ? "" : "s"}{" "}
                  contributing to the selected heatmap cell.
                </span>
                <button
                  className="rounded px-2 py-0.5 text-brand-700 hover:bg-brand-100"
                  onClick={() => {
                    setFilterIds(null);
                    setActiveCell(null);
                  }}
                >
                  Clear filter
                </button>
              </div>
            )}

            {/* Phase 3l.3 — Group-by toggle. Step mode collapses
                machines into process_family parents + paints
                aggregated load bars on the family rows. */}
            <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs">
              <span className="text-slate-500">Group rows by:</span>
              <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5">
                <button
                  onClick={() => setGroupBy("machine")}
                  className={`rounded px-3 py-1 ${
                    groupBy === "machine" ? "bg-brand-600 text-white" : "text-slate-600"
                  }`}
                >
                  Machine
                </button>
                <button
                  onClick={() => setGroupBy("step")}
                  className={`rounded px-3 py-1 ${
                    groupBy === "step" ? "bg-brand-600 text-white" : "text-slate-600"
                  }`}
                >
                  Step
                </button>
              </div>
            </div>

            {/* Phase 3l.2 — critical path overlay toggle. Hidden when
                no scenario data has produced a CP yet. */}
            {cp.data && cp.data.path.length > 0 && (
              <div className="flex items-center justify-between rounded-lg border border-rose-100 bg-rose-50 px-3 py-2 text-xs">
                <span>
                  <span className="mr-1 inline-block h-2 w-2 rounded-sm align-middle bg-rose-600" />
                  Critical path · {cp.data.path.length} steps · makespan{" "}
                  <strong>{cp.data.makespan_minutes}m</strong>
                </span>
                <label className="flex cursor-pointer items-center gap-2">
                  <input
                    type="checkbox"
                    checked={showCriticalPath}
                    onChange={(e) => setShowCriticalPath(e.target.checked)}
                  />
                  Show on chart
                </label>
              </div>
            )}

            {assignments.data && assignments.data.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-300 bg-white p-12 text-center text-sm text-slate-500">
                {t("planning.noAssignments")}
              </div>
            ) : (
              <div className="rounded-lg border border-slate-200 bg-white p-2 shadow-sm">
                <PsmTimeline
                  assignments={assignments.data ?? []}
                  machines={machines.data ?? []}
                  jobs={jobs.data ?? []}
                  filterIds={filterIds}
                  onMutationCommitted={onMutationCommitted}
                  criticalPathIds={criticalPathIds}
                  groupBy={groupBy}
                  loadByFamily={groupBy === "step" ? loadByFamily.data : null}
                />
              </div>
            )}

            {narrate.data && narrate.data.summary && (
              <div className="rounded-lg border border-brand-100 bg-brand-50 p-4 text-sm">
                <div className="text-xs font-semibold uppercase tracking-wide text-brand-700">
                  {t("planning.narrate")}
                </div>
                <p className="mt-1 text-slate-700">{narrate.data.summary}</p>
                {narrate.data.highlights && narrate.data.highlights.length > 0 && (
                  <ul className="mt-2 list-disc pl-5 text-xs text-slate-600">
                    {narrate.data.highlights.map((h, i) => (
                      <li key={i}>{h}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <p className="text-[11px] text-slate-400">
              Tip · hold Ctrl/Cmd to multi-select bars on the timeline and
              drag any to apply the same delta to all selected.
            </p>
          </div>

          <ScenarioPanel
            scenarios={scenarios.data ?? []}
            activeScenarioId={scenarioId}
            onScenarioChange={setScenarioId}
          />
        </div>
      )}
    </section>
  );
}

function KpiStrip({ kpis }: { kpis: Record<string, string> | undefined }) {
  const { t } = useTranslation();
  if (!kpis) return null;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      <Kpi label={t("planning.kpiMakespan")} value={kpis.makespan_minutes ?? "—"} />
      <Kpi label={t("planning.kpiOnTime")} value={`${kpis.on_time_pct ?? "—"}%`} />
      <Kpi label={t("planning.kpiUtil")} value={`${kpis.machine_utilization_pct ?? "—"}%`} />
      <Kpi label={t("planning.kpiCO")} value={kpis.total_changeover_minutes ?? "—"} />
    </div>
  );
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
      <div className="text-[10px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-lg font-semibold tabular-nums text-slate-900">{value}</div>
    </div>
  );
}
