/**
 * Phase 3m — KPI card with headline value, trend sparkline, sample
 * size, and a click handler that opens the drill drawer.
 */

import { ReactNode } from "react";

import { Sparkline } from "./Sparkline";

interface Props {
  label: string;
  value: string;
  unit?: string;
  sample?: string;
  trend?: number[];
  invertGood?: boolean;
  onClick?: () => void;
  status?: "neutral" | "good" | "warn" | "bad";
  footer?: ReactNode;
}

const STATUS_RING: Record<string, string> = {
  neutral: "border-slate-200",
  good: "border-emerald-200",
  warn: "border-amber-200",
  bad: "border-rose-200",
};

export function KpiCard({
  label,
  value,
  unit,
  sample,
  trend,
  invertGood,
  onClick,
  status = "neutral",
  footer,
}: Props) {
  const interactive = Boolean(onClick);
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={!interactive}
      className={`flex w-full flex-col rounded-lg border bg-white p-4 text-left shadow-sm transition-colors ${STATUS_RING[status]} ${
        interactive ? "hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-brand-500" : "cursor-default"
      }`}
    >
      <div className="flex items-start justify-between">
        <div className="text-xs uppercase tracking-wide text-slate-500">{label}</div>
        {trend && <Sparkline values={trend} invertGood={invertGood} />}
      </div>
      <div className="mt-2 flex items-baseline gap-1">
        <div className="text-2xl font-semibold text-slate-900 tabular-nums">{value}</div>
        {unit && <div className="text-sm text-slate-500">{unit}</div>}
      </div>
      {sample && <div className="mt-1 text-[11px] text-slate-500">{sample}</div>}
      {footer && <div className="mt-2 text-[11px] text-slate-500">{footer}</div>}
    </button>
  );
}
