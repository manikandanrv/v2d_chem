/**
 * Phase 3g scenario lifecycle drawer. Lives next to the timeline so
 * the planner can:
 *   - Clone the main scenario into a draft (what-if).
 *   - Commit a draft to main (replaces the active assignment set).
 *   - Compare two scenarios side-by-side (per-job machine + start
 *     diffs and KPI deltas).
 *
 * All three flows already exist on the backend; this panel just
 * surfaces them.
 */

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  PsmCompareNarrateOut,
  PsmCompareOut,
  PsmScenarioOut,
  useCloneScenario,
  useCommitScenario,
  useCompareNarrate,
  useCompareScenarios,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface Props {
  scenarios: PsmScenarioOut[];
  activeScenarioId: string | undefined;
  onScenarioChange: (id: string | undefined) => void;
}

export function ScenarioPanel({ scenarios, activeScenarioId, onScenarioChange }: Props) {
  const { t } = useTranslation();
  const toast = useToast();
  const clone = useCloneScenario();
  const commit = useCommitScenario();
  const compare = useCompareScenarios();
  const compareNarrate = useCompareNarrate();

  const active = useMemo(
    () => scenarios.find((s) => s.id === activeScenarioId),
    [scenarios, activeScenarioId],
  );

  const [cloneOpen, setCloneOpen] = useState(false);
  const [confirmCommit, setConfirmCommit] = useState(false);
  const [compareTarget, setCompareTarget] = useState<string>("");
  const [compareResult, setCompareResult] = useState<PsmCompareOut | null>(null);
  const [compareNarrative, setCompareNarrative] = useState<PsmCompareNarrateOut | null>(null);

  return (
    <aside className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <h2 className="text-sm font-semibold text-slate-700">Scenarios</h2>

      <ul className="mt-3 space-y-1 text-xs">
        {scenarios.map((s) => (
          <li
            key={s.id}
            onClick={() => onScenarioChange(s.id)}
            className={`flex cursor-pointer items-center justify-between rounded px-2 py-1 ${
              s.id === activeScenarioId ? "bg-brand-50 text-brand-700" : "hover:bg-slate-50"
            }`}
          >
            <span>
              <span className="font-medium">{s.code}</span>
              <span className="ml-1 text-slate-500">· {s.name}</span>
            </span>
            <span className="text-[10px] uppercase tracking-wide text-slate-500">{s.status}</span>
          </li>
        ))}
        {scenarios.length === 0 && (
          <li className="text-slate-400">No scenarios yet.</li>
        )}
      </ul>

      <div className="mt-4 flex flex-wrap gap-2">
        <Button size="sm" variant="outline" onClick={() => setCloneOpen(true)}>
          Clone main
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={() => setConfirmCommit(true)}
          disabled={!active || active.is_main}
        >
          Commit to main
        </Button>
      </div>

      <div className="mt-4 border-t border-slate-100 pt-3">
        <label className="text-xs font-medium text-slate-600">Compare against</label>
        <div className="mt-1 flex gap-2">
          <select
            value={compareTarget}
            onChange={(e) => setCompareTarget(e.target.value)}
            className="h-8 flex-1 rounded-md border border-slate-300 bg-white px-2 text-xs"
          >
            <option value="">— pick scenario —</option>
            {scenarios
              .filter((s) => s.id !== activeScenarioId)
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.code} · {s.name}
                </option>
              ))}
          </select>
          <Button
            size="sm"
            disabled={!active || !compareTarget || compare.isPending || compareNarrate.isPending}
            onClick={async () => {
              if (!active) return;
              try {
                // Kick the deltas + narrative in parallel — Gemini
                // narrate runs server-side off the same compare data
                // so we always end up consistent.
                const [r, narrative] = await Promise.all([
                  compare.mutateAsync({
                    scenario_a_id: active.id,
                    scenario_b_id: compareTarget,
                  }),
                  compareNarrate.mutateAsync({
                    scenario_a_id: active.id,
                    scenario_b_id: compareTarget,
                  }),
                ]);
                setCompareResult(r);
                setCompareNarrative(narrative);
              } catch (err) {
                toast.errorFromApi(err);
              }
            }}
          >
            Compare
          </Button>
        </div>
      </div>

      <Modal
        open={cloneOpen}
        title="Clone main scenario"
        onClose={() => setCloneOpen(false)}
        primaryLabel={clone.isPending ? t("masters.saving") : "Clone"}
        primaryDisabled={clone.isPending}
        onPrimary={async () => {
          try {
            const result = await clone.mutateAsync({
              code: `SC-${Date.now().toString(36).toUpperCase()}`,
              name: `What-if ${new Date().toLocaleDateString()}`,
            });
            toast.success("Cloned.");
            onScenarioChange(result.id);
            setCloneOpen(false);
          } catch (err) {
            toast.errorFromApi(err);
          }
        }}
      >
        <p className="text-sm text-slate-600">
          Creates a DRAFT copy of the main scenario's jobs + assignments. Edit
          freely; commit later to replace main.
        </p>
      </Modal>

      <Modal
        open={confirmCommit}
        title="Commit scenario to main"
        onClose={() => setConfirmCommit(false)}
        primaryLabel={commit.isPending ? t("masters.saving") : "Commit"}
        primaryDisabled={commit.isPending}
        onPrimary={async () => {
          if (!active) return;
          try {
            const r = await commit.mutateAsync(active.id);
            toast.success(`Committed: replaced ${r.assignments_replaced} assignments.`);
            setConfirmCommit(false);
          } catch (err) {
            toast.errorFromApi(err);
          }
        }}
      >
        <p className="text-sm text-slate-600">
          Replaces the main scenario's assignment set with this one. Existing
          locked rows on main are dropped. This cannot be undone.
        </p>
      </Modal>

      {compareResult && (
        <Modal
          open
          title="Scenario comparison"
          onClose={() => {
            setCompareResult(null);
            setCompareNarrative(null);
          }}
          onPrimary={() => {
            setCompareResult(null);
            setCompareNarrative(null);
          }}
          primaryLabel="Close"
        >
          <CompareTable result={compareResult} narrative={compareNarrative} />
        </Modal>
      )}
    </aside>
  );
}

function CompareTable({
  result,
  narrative,
}: {
  result: PsmCompareOut;
  narrative: PsmCompareNarrateOut | null;
}) {
  const changed = result.deltas.filter((d) => d.changed);
  const unchanged = result.deltas.length - changed.length;
  const kpiKeys = Array.from(
    new Set([...Object.keys(result.a_kpis ?? {}), ...Object.keys(result.b_kpis ?? {})]),
  );

  return (
    <div className="space-y-3 text-xs">
      {/* Phase 3h "what changed" narrative — Gemini-generated when the
          API key is configured, deterministic fallback otherwise. */}
      {narrative && narrative.summary && (
        <div className="rounded-md border border-brand-200 bg-brand-50 p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-brand-700">
            What changed
          </div>
          <p className="mt-1 text-slate-700">{narrative.summary}</p>
          {narrative.highlights && narrative.highlights.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-slate-600">
              {narrative.highlights.map((h, i) => (
                <li key={i}>{h}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="grid grid-cols-3 gap-2 rounded border border-slate-200 p-2">
        <div className="font-medium text-slate-500">KPI</div>
        <div className="font-medium text-slate-500">{result.a_code ?? "A"}</div>
        <div className="font-medium text-slate-500">{result.b_code ?? "B"}</div>
        {kpiKeys.map((k) => (
          <Kpi3 key={k} label={k} a={result.a_kpis?.[k]} b={result.b_kpis?.[k]} />
        ))}
      </div>

      <div>
        <div className="mb-1 text-slate-500">
          Δ {changed.length} changed · {unchanged} same
        </div>
        <div className="max-h-72 overflow-auto rounded border border-slate-200">
          <table className="min-w-full text-xs">
            <thead className="bg-slate-50">
              <tr>
                <th className="px-2 py-1 text-left">Job</th>
                <th className="px-2 py-1 text-left">Machine A → B</th>
                <th className="px-2 py-1 text-left">A start</th>
                <th className="px-2 py-1 text-left">B start</th>
              </tr>
            </thead>
            <tbody>
              {result.deltas.map((d) => {
                const moved =
                  (d.a_machine_code ?? "") !== (d.b_machine_code ?? "");
                return (
                  <tr key={d.psm_job_id} className={d.changed ? "bg-amber-50" : ""}>
                    <td className="px-2 py-1 font-medium">{d.job_code}</td>
                    <td className="px-2 py-1">
                      <span className="tabular-nums">
                        {d.a_machine_code ?? "—"}
                      </span>
                      <span className="mx-1 text-slate-400">→</span>
                      <span
                        className={`tabular-nums ${moved ? "font-semibold text-amber-700" : ""}`}
                      >
                        {d.b_machine_code ?? "—"}
                      </span>
                    </td>
                    <td className="px-2 py-1">{fmt(d.a_start)}</td>
                    <td className="px-2 py-1">{fmt(d.b_start)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function Kpi3({ label, a, b }: { label: string; a?: string; b?: string }) {
  return (
    <>
      <div className="text-slate-700">{label}</div>
      <div className="tabular-nums">{a ?? "—"}</div>
      <div className="tabular-nums">{b ?? "—"}</div>
    </>
  );
}

function fmt(s: string | null): string {
  return s ? new Date(s).toLocaleString() : "—";
}
