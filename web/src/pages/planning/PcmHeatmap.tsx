/**
 * Phase 3f capacity heatmap. One row per work-centre, columns = days.
 * Cell colour ramps from emerald (idle) → amber (~80%) → rose (overloaded).
 *
 * Lives next to the PSM timeline so the planner can see "this scenario
 * is overloading WC-DYE on Friday" without leaving the page.
 */

import { useMemo } from "react";

import { PcmHeatmapOut } from "@/api/queries";

interface Props {
  data: PcmHeatmapOut | undefined;
  /**
   * Phase 3g — when set, clicking a cell calls back with the
   * (work_center_id, period_start) pair so the parent can fetch
   * the contributing assignments and filter the timeline.
   */
  onCellClick?: (workCenterId: string, periodStart: string) => void;
  /** Currently-active filter cell (highlighted with a ring). */
  activeCell?: { workCenterId: string; periodStart: string } | null;
}

export function PcmHeatmap({ data, onCellClick, activeCell }: Props) {
  const dayHeaders = useMemo(() => {
    if (!data || data.rows.length === 0) return [] as string[];
    return data.rows[0].cells.map((c) => {
      const d = new Date(c.period_start);
      return `${d.getMonth() + 1}/${d.getDate()}`;
    });
  }, [data]);

  if (!data || data.rows.length === 0) {
    return (
      <div className="rounded-md border border-dashed border-slate-300 bg-white p-4 text-center text-xs text-slate-500">
        No capacity data — seed PCM via /planning/pcm/seed-capacity.
      </div>
    );
  }

  return (
    <div className="overflow-auto rounded-lg border border-slate-200 bg-white shadow-sm">
      <table className="min-w-full text-xs">
        <thead>
          <tr>
            <th className="sticky left-0 z-10 bg-slate-50 px-3 py-2 text-left font-medium text-slate-600">
              Work centre
            </th>
            {dayHeaders.map((d) => (
              <th key={d} className="bg-slate-50 px-2 py-2 text-center font-medium text-slate-600">
                {d}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row) => (
            <tr key={row.work_center_id}>
              <td className="sticky left-0 z-10 border-t border-slate-100 bg-white px-3 py-1 font-medium">
                {row.work_center_code}
              </td>
              {row.cells.map((c) => {
                const util = Number(c.utilization_pct ?? 0);
                const periodKey = c.period_start.slice(0, 10);
                const isActive =
                  activeCell &&
                  activeCell.workCenterId === row.work_center_id &&
                  activeCell.periodStart === periodKey;
                const clickable = Boolean(onCellClick);
                return (
                  <td
                    key={`${row.work_center_id}-${c.period_start}`}
                    className={`border-t border-l border-slate-100 px-1 py-1 text-center tabular-nums transition ${
                      clickable ? "cursor-pointer hover:ring-2 hover:ring-brand-500" : ""
                    } ${isActive ? "ring-2 ring-brand-700" : ""}`}
                    style={{ backgroundColor: heatColor(util), color: util > 60 ? "white" : "#0f172a" }}
                    title={`${row.work_center_code} ${c.period_start}\nUtilization: ${util}%\nCommitted: ${c.committed_minutes} / Available: ${c.available_minutes}`}
                    onClick={() => onCellClick?.(row.work_center_id, periodKey)}
                  >
                    {Math.round(util)}%
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function heatColor(util: number): string {
  // 0% → emerald (#d1fae5), 80% → amber (#f59e0b), 100%+ → rose (#e11d48)
  if (util <= 0) return "#f1f5f9";
  if (util < 80) {
    // linear lerp from emerald to amber
    const t = util / 80;
    return mix("#d1fae5", "#f59e0b", t);
  }
  if (util < 100) {
    const t = (util - 80) / 20;
    return mix("#f59e0b", "#e11d48", t);
  }
  return "#9f1239";
}

function mix(a: string, b: string, t: number): string {
  const ah = parseInt(a.slice(1), 16);
  const bh = parseInt(b.slice(1), 16);
  const ar = (ah >> 16) & 0xff;
  const ag = (ah >> 8) & 0xff;
  const ab = ah & 0xff;
  const br = (bh >> 16) & 0xff;
  const bg = (bh >> 8) & 0xff;
  const bb = bh & 0xff;
  const r = Math.round(ar + (br - ar) * t);
  const g = Math.round(ag + (bg - ag) * t);
  const bl = Math.round(ab + (bb - ab) * t);
  return `#${((r << 16) | (g << 8) | bl).toString(16).padStart(6, "0")}`;
}
