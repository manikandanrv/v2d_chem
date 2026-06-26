/**
 * Phase 3m — Analytics dashboard.
 *
 * Replaces the long-standing ``StubPage`` for ``/analytics``. Renders
 * five headline KPI cards (OTIF / FPY / defects-per-100m / plan
 * adherence / machine util) with weekly-bucketed sparklines, a
 * margin breakdown table grouped by customer or article, and a
 * drill drawer that opens the underlying fact rows when the planner
 * clicks a card.
 *
 * The KPI numbers come from the existing Phase 2i endpoints; the
 * sparklines + drills are the new Phase 3m endpoints. An ETL
 * Refresh button kicks off ``POST /analytics/refresh`` so users
 * don't have to drop into the API to repopulate after a fresh
 * shipment / completion.
 */

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  KpiPeriod,
  useAnalyticsRefresh,
  useDefectsTrend,
  useFpyTrend,
  useKpiDefects,
  useKpiFpy,
  useKpiMachineUtil,
  useKpiMargin,
  useKpiOtif,
  useKpiPlanAdherence,
  useMachineUtilTrend,
  useOtifTrend,
  usePlanAdherenceTrend,
} from "@/api/queries";
import { Button } from "@/components/ui/button";

import { DrillDrawer, DrillMetric } from "./analytics/DrillDrawer";
import { KpiCard } from "./analytics/KpiCard";
import { Sparkline } from "./analytics/Sparkline";

type RangeKey = "30D" | "90D" | "YTD";

function rangeFor(key: RangeKey): KpiPeriod {
  const today = new Date();
  const iso = (d: Date) => d.toISOString().slice(0, 10);
  if (key === "30D") {
    const from = new Date(today);
    from.setDate(from.getDate() - 30);
    return { from: iso(from), to: iso(today) };
  }
  if (key === "90D") {
    const from = new Date(today);
    from.setDate(from.getDate() - 90);
    return { from: iso(from), to: iso(today) };
  }
  // YTD
  const from = new Date(today.getFullYear(), 0, 1);
  return { from: iso(from), to: iso(today) };
}

export function AnalyticsPage() {
  const { t } = useTranslation();
  const [rangeKey, setRangeKey] = useState<RangeKey>("30D");
  const [groupBy, setGroupBy] = useState<"customer" | "article">("customer");
  const [drill, setDrill] = useState<DrillMetric | null>(null);

  const period = useMemo(() => rangeFor(rangeKey), [rangeKey]);

  // Headline KPIs
  const otif = useKpiOtif(period);
  const fpy = useKpiFpy(period);
  const defects = useKpiDefects(period);
  const adherence = useKpiPlanAdherence(period);
  const machineUtil = useKpiMachineUtil(period);
  const margin = useKpiMargin(period, groupBy);

  // Trends (one query per metric, all weekly)
  const otifTr = useOtifTrend(period);
  const fpyTr = useFpyTrend(period);
  const defectsTr = useDefectsTrend(period);
  const adherenceTr = usePlanAdherenceTrend(period);
  const utilTr = useMachineUtilTrend(period);

  const refresh = useAnalyticsRefresh();

  const series = <T,>(rows: T[] | undefined, key: keyof T) =>
    (rows ?? []).map((r) => Number(r[key] as unknown as string));

  const otifSeries = series(otifTr.data?.buckets, "otif_pct");
  const fpySeries = series(fpyTr.data?.buckets, "first_pass_yield_pct");
  const defectsSeries = series(defectsTr.data?.buckets, "defects_per_100m");
  const adherenceSeries = series(adherenceTr.data?.buckets, "plan_adherence_pct");
  const utilSeries = series(utilTr.data?.buckets, "utilization_pct");

  return (
    <section className="space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">{t("nav.analytics")}</h1>
          <p className="text-sm text-slate-500">
            OTIF, yield, defects and margin from the analytics warehouse.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <RangeToggle value={rangeKey} onChange={setRangeKey} />
          <Button
            size="sm"
            variant="outline"
            disabled={refresh.isPending}
            onClick={() => refresh.mutate()}
          >
            {refresh.isPending ? "Refreshing…" : "Refresh ETL"}
          </Button>
        </div>
      </header>

      {refresh.isSuccess && (
        <p className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs text-emerald-700">
          ETL refreshed · {refresh.data.fact_sales} sales · {refresh.data.fact_production} production ·{" "}
          {refresh.data.fact_quality} quality · {refresh.data.fact_maintenance} maintenance facts.
        </p>
      )}
      {refresh.isError && (
        <p className="rounded-md border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs text-rose-700">
          ETL refresh failed. Check the server logs.
        </p>
      )}

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <KpiCard
          label="OTIF"
          value={otif.data ? `${Number(otif.data.otif_pct).toFixed(1)}` : "—"}
          unit="%"
          sample={otif.data ? `${otif.data.rows_evaluated} shipments` : undefined}
          trend={otifSeries}
          status={statusForPct(otif.data?.otif_pct, [95, 85])}
          onClick={() => setDrill("otif")}
          footer={<span>On-time {fmtPct(otif.data?.on_time_pct)} · In-full {fmtPct(otif.data?.in_full_pct)}</span>}
        />
        <KpiCard
          label="First-pass yield"
          value={fpy.data ? `${Number(fpy.data.first_pass_yield_pct).toFixed(1)}` : "—"}
          unit="%"
          sample={fpy.data ? `${fpy.data.operations_evaluated} ops` : undefined}
          trend={fpySeries}
          status={statusForPct(fpy.data?.first_pass_yield_pct, [95, 80])}
          onClick={() => setDrill("fpy")}
          footer={
            <span>
              {fpy.data ? `Good ${Number(fpy.data.qty_good).toLocaleString()} · Scrap ${Number(
                fpy.data.qty_scrap,
              ).toLocaleString()}` : "—"}
            </span>
          }
        />
        <KpiCard
          label="Defects / 100m"
          value={defects.data ? Number(defects.data.defects_per_100m).toFixed(2) : "—"}
          sample={defects.data ? `${defects.data.inspections_evaluated} lots` : undefined}
          trend={defectsSeries}
          invertGood
          status={statusForDefects(defects.data?.defects_per_100m)}
          onClick={() => setDrill("defects")}
          footer={
            <span>
              {defects.data
                ? `${defects.data.total_defects} defects · ${Number(defects.data.total_qty_inspected_m).toLocaleString()} m inspected`
                : "—"}
            </span>
          }
        />
        <KpiCard
          label="Plan adherence"
          value={adherence.data ? `${Number(adherence.data.plan_adherence_pct).toFixed(1)}` : "—"}
          unit="%"
          sample={adherence.data ? `${adherence.data.operations_evaluated} ops` : undefined}
          trend={adherenceSeries}
          status={statusForPct(adherence.data?.plan_adherence_pct, [95, 85])}
          footer={
            <span>
              {adherence.data
                ? `Planned ${Number(adherence.data.qty_planned).toLocaleString()} · Done ${Number(adherence.data.qty_completed).toLocaleString()}`
                : "—"}
            </span>
          }
        />
        <KpiCard
          label="Machine utilization"
          value={
            machineUtil.data && machineUtil.data.rows.length > 0
              ? `${avgPct(machineUtil.data.rows.map((r) => Number(r.utilization_pct))).toFixed(1)}`
              : "—"
          }
          unit="%"
          sample={
            machineUtil.data
              ? `${machineUtil.data.rows.length} machines`
              : undefined
          }
          trend={utilSeries}
          status="neutral"
          footer={<span>Trend across all machines (planned vs. actual minutes).</span>}
        />
      </div>

      <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <header className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-900">Margin breakdown</h2>
            <p className="text-xs text-slate-500">
              Revenue, COGS and margin pivoted by {groupBy}. Click a row group to switch.
            </p>
          </div>
          <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
            <button
              className={`rounded px-3 py-1 ${groupBy === "customer" ? "bg-brand-600 text-white" : "text-slate-600"}`}
              onClick={() => setGroupBy("customer")}
            >
              By customer
            </button>
            <button
              className={`rounded px-3 py-1 ${groupBy === "article" ? "bg-brand-600 text-white" : "text-slate-600"}`}
              onClick={() => setGroupBy("article")}
            >
              By article
            </button>
          </div>
        </header>
        {margin.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
        {margin.data && margin.data.rows.length === 0 && (
          <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
            No revenue rows in this window. Try Refresh ETL or expand the range.
          </p>
        )}
        {margin.data && margin.data.rows.length > 0 && (
          <table className="w-full text-sm">
            <thead className="text-xs text-slate-500">
              <tr>
                <th className="px-2 py-1 text-left">{groupBy === "customer" ? "Customer" : "Article"}</th>
                <th className="px-2 py-1 text-right">Revenue</th>
                <th className="px-2 py-1 text-right">COGS</th>
                <th className="px-2 py-1 text-right">Margin</th>
                <th className="px-2 py-1 text-right">Margin %</th>
              </tr>
            </thead>
            <tbody>
              {margin.data.rows.map((r) => (
                <tr key={r.grouping_key} className="border-t border-slate-100">
                  <td className="px-2 py-1 font-medium">{r.grouping_value}</td>
                  <td className="px-2 py-1 text-right tabular-nums">{Number(r.revenue).toLocaleString()}</td>
                  <td className="px-2 py-1 text-right tabular-nums">{Number(r.cogs).toLocaleString()}</td>
                  <td className="px-2 py-1 text-right tabular-nums">{Number(r.margin).toLocaleString()}</td>
                  <td className="px-2 py-1 text-right tabular-nums">
                    {Number(r.margin_pct).toFixed(1)}%
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <header className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-900">Machine utilization</h2>
            <p className="text-xs text-slate-500">
              Per-machine planned vs. actual minutes (in window).
            </p>
          </div>
          <div className="text-xs text-slate-500">
            <Sparkline values={utilSeries} />
          </div>
        </header>
        {machineUtil.data && machineUtil.data.rows.length === 0 && (
          <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
            No completed operations bound to a machine in this window.
          </p>
        )}
        {machineUtil.data && machineUtil.data.rows.length > 0 && (
          <table className="w-full text-sm">
            <thead className="text-xs text-slate-500">
              <tr>
                <th className="px-2 py-1 text-left">Machine</th>
                <th className="px-2 py-1 text-right">Planned min</th>
                <th className="px-2 py-1 text-right">Actual min</th>
                <th className="px-2 py-1 text-right">Util %</th>
              </tr>
            </thead>
            <tbody>
              {machineUtil.data.rows.map((r) => {
                const u = Number(r.utilization_pct);
                return (
                  <tr key={r.psm_machine_id} className="border-t border-slate-100">
                    <td className="px-2 py-1 font-medium">{r.machine_code}</td>
                    <td className="px-2 py-1 text-right tabular-nums">
                      {Number(r.planned_minutes).toLocaleString()}
                    </td>
                    <td className="px-2 py-1 text-right tabular-nums">
                      {Number(r.actual_minutes).toLocaleString()}
                    </td>
                    <td
                      className={`px-2 py-1 text-right tabular-nums ${
                        u >= 70 ? "text-emerald-600" : u >= 40 ? "text-amber-600" : "text-rose-600"
                      }`}
                    >
                      {u.toFixed(1)}%
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>

      <DrillDrawer
        metric={drill}
        open={drill !== null}
        onClose={() => setDrill(null)}
        period={period}
      />
    </section>
  );
}

function RangeToggle({ value, onChange }: { value: RangeKey; onChange: (v: RangeKey) => void }) {
  const opts: { key: RangeKey; label: string }[] = [
    { key: "30D", label: "Last 30 days" },
    { key: "90D", label: "Last 90 days" },
    { key: "YTD", label: "Year to date" },
  ];
  return (
    <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
      {opts.map((o) => (
        <button
          key={o.key}
          onClick={() => onChange(o.key)}
          className={`rounded px-3 py-1 ${
            value === o.key ? "bg-brand-600 text-white" : "text-slate-600"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function statusForPct(
  raw: string | undefined,
  thresholds: [number, number],
): "good" | "warn" | "bad" | "neutral" {
  if (raw === undefined) return "neutral";
  const v = Number(raw);
  if (v >= thresholds[0]) return "good";
  if (v >= thresholds[1]) return "warn";
  return "bad";
}

function statusForDefects(raw: string | undefined): "good" | "warn" | "bad" | "neutral" {
  if (raw === undefined) return "neutral";
  const v = Number(raw);
  // Industry rule of thumb: <2 per 100 m good, 2–5 watch, >5 bad.
  if (v <= 2) return "good";
  if (v <= 5) return "warn";
  return "bad";
}

function fmtPct(raw: string | undefined): string {
  if (raw === undefined) return "—";
  return `${Number(raw).toFixed(1)}%`;
}

function avgPct(values: number[]): number {
  if (values.length === 0) return 0;
  return values.reduce((a, b) => a + b, 0) / values.length;
}
