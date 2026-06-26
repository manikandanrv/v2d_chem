/**
 * Phase 3m — drill drawer.
 *
 * Polymorphic on ``metric``: the same drawer hosts the sales / FPY /
 * defects drilldowns. Each metric exposes a "narrow to breaches"
 * toggle so the planner can pivot from headline → exception list
 * without leaving the drawer.
 */

import { useState } from "react";

import {
  KpiPeriod,
  useDrillProduction,
  useDrillQuality,
  useDrillSales,
} from "@/api/queries";
import { Drawer } from "@/components/ui/drawer";

export type DrillMetric = "otif" | "fpy" | "defects";

export function DrillDrawer({
  metric,
  open,
  onClose,
  period,
}: {
  metric: DrillMetric | null;
  open: boolean;
  onClose: () => void;
  period: KpiPeriod;
}) {
  const [filterOnly, setFilterOnly] = useState(false);
  const sales = useDrillSales(period, filterOnly, open && metric === "otif");
  const prod = useDrillProduction(period, filterOnly, 95, open && metric === "fpy");
  const qa = useDrillQuality(period, filterOnly, open && metric === "defects");

  const title =
    metric === "otif"
      ? "OTIF · shipments"
      : metric === "fpy"
      ? "First-pass yield · operations"
      : metric === "defects"
      ? "Defects · inspection lots"
      : "Drill";

  const subtitle = `${period.from} → ${period.to}`;
  const filterLabel =
    metric === "otif"
      ? "Only breaches"
      : metric === "fpy"
      ? "Only FPY < 95%"
      : "Only with defects";

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={title}
      subtitle={subtitle}
      widthPx={780}
      footer={
        <label className="flex items-center gap-2 text-xs text-slate-600">
          <input
            type="checkbox"
            checked={filterOnly}
            onChange={(e) => setFilterOnly(e.target.checked)}
          />
          {filterLabel}
        </label>
      }
    >
      {metric === "otif" && (
        <SalesTable
          loading={sales.isLoading}
          rows={sales.data?.rows ?? []}
          rowCount={sales.data?.row_count ?? 0}
        />
      )}
      {metric === "fpy" && (
        <ProductionTable
          loading={prod.isLoading}
          rows={prod.data?.rows ?? []}
          rowCount={prod.data?.row_count ?? 0}
        />
      )}
      {metric === "defects" && (
        <QualityTable
          loading={qa.isLoading}
          rows={qa.data?.rows ?? []}
          rowCount={qa.data?.row_count ?? 0}
        />
      )}
    </Drawer>
  );
}

function Empty({ children }: { children: string }) {
  return (
    <div className="rounded-md border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-sm text-slate-500">
      {children}
    </div>
  );
}

function SalesTable({
  loading,
  rows,
  rowCount,
}: {
  loading: boolean;
  rows: Array<{
    fact_id: string;
    shipped_date: string | null;
    requested_delivery: string | null;
    customer_code: string | null;
    article_code: string | null;
    qty_shipped: string;
    revenue: string;
    is_on_time: boolean;
    is_in_full: boolean;
  }>;
  rowCount: number;
}) {
  if (loading) return <p className="text-sm text-slate-500">Loading…</p>;
  if (rows.length === 0) return <Empty>No rows in this window.</Empty>;
  return (
    <div>
      <p className="mb-2 text-[11px] text-slate-500">{rowCount} rows</p>
      <table className="w-full text-xs">
        <thead className="bg-slate-50 text-slate-500">
          <tr>
            <th className="px-2 py-1 text-left">Shipped</th>
            <th className="px-2 py-1 text-left">Requested</th>
            <th className="px-2 py-1 text-left">Customer</th>
            <th className="px-2 py-1 text-left">Article</th>
            <th className="px-2 py-1 text-right">Qty</th>
            <th className="px-2 py-1 text-right">Revenue</th>
            <th className="px-2 py-1 text-center">OT</th>
            <th className="px-2 py-1 text-center">IF</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.fact_id} className="border-t border-slate-100">
              <td className="px-2 py-1">{r.shipped_date ?? "—"}</td>
              <td className="px-2 py-1">{r.requested_delivery ?? "—"}</td>
              <td className="px-2 py-1">{r.customer_code ?? "—"}</td>
              <td className="px-2 py-1">{r.article_code ?? "—"}</td>
              <td className="px-2 py-1 text-right tabular-nums">
                {Number(r.qty_shipped).toLocaleString()}
              </td>
              <td className="px-2 py-1 text-right tabular-nums">
                {Number(r.revenue).toLocaleString()}
              </td>
              <td className={`px-2 py-1 text-center ${r.is_on_time ? "text-emerald-600" : "text-rose-600"}`}>
                {r.is_on_time ? "✓" : "✗"}
              </td>
              <td className={`px-2 py-1 text-center ${r.is_in_full ? "text-emerald-600" : "text-rose-600"}`}>
                {r.is_in_full ? "✓" : "✗"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ProductionTable({
  loading,
  rows,
  rowCount,
}: {
  loading: boolean;
  rows: Array<{
    fact_id: string;
    completed_date: string | null;
    article_code: string | null;
    qty_planned: string;
    qty_good: string;
    qty_scrap: string;
    first_pass_yield_pct: string;
    planned_minutes: string;
    actual_minutes: string;
  }>;
  rowCount: number;
}) {
  if (loading) return <p className="text-sm text-slate-500">Loading…</p>;
  if (rows.length === 0) return <Empty>No completed operations in this window.</Empty>;
  return (
    <div>
      <p className="mb-2 text-[11px] text-slate-500">{rowCount} ops</p>
      <table className="w-full text-xs">
        <thead className="bg-slate-50 text-slate-500">
          <tr>
            <th className="px-2 py-1 text-left">Completed</th>
            <th className="px-2 py-1 text-left">Article</th>
            <th className="px-2 py-1 text-right">Planned</th>
            <th className="px-2 py-1 text-right">Good</th>
            <th className="px-2 py-1 text-right">Scrap</th>
            <th className="px-2 py-1 text-right">FPY</th>
            <th className="px-2 py-1 text-right">Plan min</th>
            <th className="px-2 py-1 text-right">Act min</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const fpy = Number(r.first_pass_yield_pct);
            return (
              <tr key={r.fact_id} className="border-t border-slate-100">
                <td className="px-2 py-1">{r.completed_date ?? "—"}</td>
                <td className="px-2 py-1">{r.article_code ?? "—"}</td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(r.qty_planned).toLocaleString()}
                </td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(r.qty_good).toLocaleString()}
                </td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(r.qty_scrap).toLocaleString()}
                </td>
                <td
                  className={`px-2 py-1 text-right tabular-nums ${
                    fpy >= 95 ? "text-emerald-600" : fpy >= 80 ? "text-amber-600" : "text-rose-600"
                  }`}
                >
                  {fpy.toFixed(1)}%
                </td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(r.planned_minutes).toFixed(0)}
                </td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(r.actual_minutes).toFixed(0)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function QualityTable({
  loading,
  rows,
  rowCount,
}: {
  loading: boolean;
  rows: Array<{
    fact_id: string;
    inspected_date: string | null;
    kind: string;
    status: string;
    article_code: string | null;
    defect_count: number;
    qty_inspected_m: string;
  }>;
  rowCount: number;
}) {
  if (loading) return <p className="text-sm text-slate-500">Loading…</p>;
  if (rows.length === 0) return <Empty>No inspection lots in this window.</Empty>;
  return (
    <div>
      <p className="mb-2 text-[11px] text-slate-500">{rowCount} lots</p>
      <table className="w-full text-xs">
        <thead className="bg-slate-50 text-slate-500">
          <tr>
            <th className="px-2 py-1 text-left">Inspected</th>
            <th className="px-2 py-1 text-left">Kind</th>
            <th className="px-2 py-1 text-left">Status</th>
            <th className="px-2 py-1 text-left">Article</th>
            <th className="px-2 py-1 text-right">Defects</th>
            <th className="px-2 py-1 text-right">Qty (m)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.fact_id} className="border-t border-slate-100">
              <td className="px-2 py-1">{r.inspected_date ?? "—"}</td>
              <td className="px-2 py-1">{r.kind}</td>
              <td className="px-2 py-1">{r.status}</td>
              <td className="px-2 py-1">{r.article_code ?? "—"}</td>
              <td
                className={`px-2 py-1 text-right tabular-nums ${
                  r.defect_count > 0 ? "text-rose-600" : "text-slate-700"
                }`}
              >
                {r.defect_count}
              </td>
              <td className="px-2 py-1 text-right tabular-nums">
                {Number(r.qty_inspected_m).toLocaleString()}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
