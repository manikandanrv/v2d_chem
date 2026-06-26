/**
 * Phase 3l.2 — per-MO route critical path drawer.
 *
 * Renders the linear chain of operations as a horizontal step strip:
 * each step shows code · process_family · duration · slack, and is
 * colour-coded by status (PLANNED amber / IN_PROGRESS blue / COMPLETED
 * green / BLOCKED rose). Below the strip we plot a stacked bar showing
 * cumulative duration per step against the MO's planned-end window
 * so the planner can eyeball "where the slack runs out".
 */

import { useMemo } from "react";

import {
  RouteCriticalPathOut,
  RouteCriticalPathStepOut,
  useRouteCriticalPath,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Drawer } from "@/components/ui/drawer";

const STATUS_TINT: Record<string, string> = {
  PLANNED: "#fbbf24",
  IN_PROGRESS: "#3b82f6",
  COMPLETED: "#10b981",
  BLOCKED: "#ef4444",
};

export function RouteCriticalPathDrawer({
  poId,
  poNumber,
  open,
  onClose,
}: {
  poId: string | undefined;
  poNumber: string;
  open: boolean;
  onClose: () => void;
}) {
  const { data, isLoading, isError } = useRouteCriticalPath(open ? poId : undefined);

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={`Route critical path · ${poNumber}`}
      subtitle="Authored vs. actual duration per step, with cumulative slack against the MO window."
      widthPx={780}
    >
      {isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {isError && <p className="text-sm text-rose-700">Could not load route.</p>}
      {data && <Body data={data} />}
    </Drawer>
  );
}

function Body({ data }: { data: RouteCriticalPathOut }) {
  const totalMinutes = Number(data.total_minutes);
  const cumulative = useMemo(() => {
    let acc = 0;
    return data.steps.map((s) => {
      const dur = Number(s.duration_minutes);
      const start = acc;
      acc += dur;
      return { step: s, startMin: start, durationMin: dur };
    });
  }, [data.steps]);

  return (
    <div className="space-y-4">
      <header className="flex items-center justify-between text-xs">
        <span>
          Total run-time:{" "}
          <strong className="tabular-nums">{Number(data.total_minutes).toLocaleString()} min</strong>
        </span>
        <span className="text-slate-500">
          Window: {data.planned_start ?? "—"} → {data.planned_end ?? "—"}
        </span>
      </header>

      {/* Step strip */}
      <ol className="space-y-2">
        {data.steps.map((s, i) => (
          <StepRow key={s.production_operation_id} step={s} idx={i} />
        ))}
      </ol>

      {/* Cumulative bar */}
      {totalMinutes > 0 && (
        <div>
          <div className="mb-1 text-xs font-medium text-slate-600">
            Cumulative duration vs. window
          </div>
          <div className="flex h-6 w-full overflow-hidden rounded-md border border-slate-200">
            {cumulative.map(({ step, durationMin }) => {
              const pct = (durationMin / totalMinutes) * 100;
              return (
                <div
                  key={step.production_operation_id}
                  className="border-r border-white/60 last:border-r-0"
                  style={{
                    width: `${pct}%`,
                    backgroundColor: STATUS_TINT[step.status] ?? "#94a3b8",
                  }}
                  title={`${step.code} · ${durationMin.toFixed(1)} min`}
                />
              );
            })}
          </div>
          <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-slate-500">
            {Object.entries(STATUS_TINT).map(([status, color]) => (
              <span key={status} className="inline-flex items-center gap-1">
                <span
                  className="inline-block h-2 w-2 rounded-sm"
                  style={{ backgroundColor: color }}
                />
                {status}
              </span>
            ))}
          </div>
        </div>
      )}

      <p className="rounded-md bg-slate-50 p-3 text-[11px] text-slate-500">
        Phase 1f models a linear route — every step blocks the next, so the
        whole chain is the critical path. ``slack_minutes`` per step is the
        gap from the cumulative end to the MO's ``planned_end``; once it
        hits zero the MO is at risk of running late.
      </p>
    </div>
  );
}

function StepRow({ step, idx }: { step: RouteCriticalPathStepOut; idx: number }) {
  const slack = Number(step.slack_minutes);
  const authored = Number(step.duration_minutes);
  const actual =
    step.actual_minutes != null ? Number(step.actual_minutes) : null;
  const variance =
    step.variance_minutes != null ? Number(step.variance_minutes) : null;

  // Variance pill: green when ahead/equal, amber for small overrun
  // (≤10% of authored), rose when materially over. Live (non-final)
  // estimates carry a dashed border so the planner knows they'll move.
  let varianceClass = "border-slate-200 text-slate-500";
  if (variance != null) {
    if (variance <= 0) varianceClass = "border-emerald-200 bg-emerald-50 text-emerald-700";
    else if (authored > 0 && variance / authored <= 0.1)
      varianceClass = "border-amber-200 bg-amber-50 text-amber-700";
    else varianceClass = "border-rose-200 bg-rose-50 text-rose-700";
  }
  if (variance != null && !step.is_actual) varianceClass += " border-dashed";

  return (
    <li className="flex items-center gap-3 rounded-md border border-slate-200 bg-white px-3 py-2">
      <span className="font-mono text-xs text-slate-400">{idx + 1}</span>
      <div className="flex-1">
        <div className="flex items-center gap-2">
          <strong className="text-sm">{step.code}</strong>
          <span className="text-xs text-slate-500">{step.name}</span>
          {step.qc_required && <Badge variant="pending">QC</Badge>}
          <Badge
            variant={
              step.status === "COMPLETED"
                ? "active"
                : step.status === "BLOCKED"
                ? "revoked"
                : step.status === "IN_PROGRESS"
                ? "active"
                : "pending"
            }
          >
            {step.status}
          </Badge>
        </div>
        <div className="text-[11px] text-slate-500">
          {step.process_family ?? "—"} · qty {Number(step.qty_planned).toLocaleString()} ·{" "}
          good {Number(step.qty_good).toLocaleString()}
        </div>
      </div>
      <div className="grid grid-cols-3 gap-2 text-right">
        <div>
          <div className="text-[10px] uppercase tracking-wide text-slate-400">Authored</div>
          <div className="text-sm tabular-nums">{authored.toFixed(1)} m</div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-wide text-slate-400">
            Actual{actual != null && !step.is_actual ? " (live)" : ""}
          </div>
          <div className="text-sm tabular-nums text-slate-700">
            {actual != null ? `${actual.toFixed(1)} m` : "—"}
          </div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-wide text-slate-400">Variance</div>
          {variance != null ? (
            <span
              className={`inline-block rounded border px-1.5 py-0.5 text-[11px] tabular-nums ${varianceClass}`}
            >
              {variance >= 0 ? "+" : ""}
              {variance.toFixed(1)} m
            </span>
          ) : (
            <span className="text-[11px] text-slate-400">—</span>
          )}
          <div
            className={`text-[10px] tabular-nums ${slack > 0 ? "text-emerald-600" : "text-rose-600"}`}
          >
            slack {slack.toFixed(1)} m
          </div>
        </div>
      </div>
    </li>
  );
}
