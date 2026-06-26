/**
 * Daily stock report — movements + opening/closing balances for a day,
 * with a one-click .xlsx download (two sheets: Daily Stock Movement,
 * Daily Stock Balance). Backed by /inventory/reports/daily-stock.
 */

import { useState } from "react";

import {
  downloadStockReportXlsx,
  useDailyStockReport,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";

function _today(): string {
  // Local (IST for this deployment) calendar date as YYYY-MM-DD.
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

const Th = ({ children, right }: { children: React.ReactNode; right?: boolean }) => (
  <th className={`px-3 py-2 text-${right ? "right" : "left"} text-xs font-medium text-slate-500`}>
    {children}
  </th>
);
const Td = ({ children, right, mono }: { children: React.ReactNode; right?: boolean; mono?: boolean }) => (
  <td className={`px-3 py-2 text-sm ${right ? "text-right tabular-nums" : ""} ${mono ? "font-mono text-[12px]" : ""}`}>
    {children}
  </td>
);

export function StockReportPage() {
  const toast = useToast();
  const [date, setDate] = useState(_today());
  const [downloading, setDownloading] = useState(false);
  const report = useDailyStockReport(date);

  const onDownload = async () => {
    setDownloading(true);
    try {
      await downloadStockReportXlsx(date);
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : String(e));
    } finally {
      setDownloading(false);
    }
  };

  const data = report.data;

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Daily stock report</h1>
          <p className="text-sm text-slate-500">
            Movements and opening → closing balances for the selected day.
          </p>
        </div>
        <label className="text-xs text-slate-500">
          <span className="mb-1 block">Date</span>
          <Input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="w-44" />
        </label>
        <Button onClick={onDownload} disabled={downloading || !data}>
          {downloading ? "Preparing…" : "Download Excel"}
        </Button>
      </div>

      {report.isLoading && <div className="text-sm text-slate-500">Loading…</div>}
      {report.isError && (
        <div className="text-sm text-rose-600">Could not load the report.</div>
      )}

      {data && (
        <>
          <div className="flex flex-wrap gap-4 text-sm text-slate-600">
            <span><b>{data.summary.items}</b> items</span>
            <span><b>{data.summary.movements}</b> movements</span>
            <span>Receipts <b>{data.summary.total_receipts}</b></span>
            <span>Issues <b>{data.summary.total_issues}</b></span>
          </div>

          {/* Daily Stock Balance */}
          <section className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
            <div className="border-b border-slate-100 px-4 py-3 text-sm font-medium text-slate-700">
              Daily stock balance
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200">
                <thead className="bg-slate-50">
                  <tr>
                    <Th>Item</Th><Th>UoM</Th><Th right>Opening</Th><Th right>Receipts</Th>
                    <Th right>Issues</Th><Th right>Adjust</Th><Th right>Closing</Th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.balances.length === 0 ? (
                    <tr><td colSpan={7} className="px-3 py-6 text-center text-sm text-slate-500">No balances.</td></tr>
                  ) : data.balances.map((b) => (
                    <tr key={b.variant_code}>
                      <Td>
                        <div className="font-mono text-[12px] text-slate-900">{b.variant_code}</div>
                        {b.item_name && <div className="text-xs text-slate-500">{b.item_name}</div>}
                      </Td>
                      <Td>{b.uom_code}</Td>
                      <Td right>{b.opening}</Td>
                      <Td right>{b.receipts}</Td>
                      <Td right>{b.issues}</Td>
                      <Td right>{b.adjustments}</Td>
                      <Td right><b>{b.closing}</b></Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Daily Stock Movement */}
          <section className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
            <div className="border-b border-slate-100 px-4 py-3 text-sm font-medium text-slate-700">
              Daily stock movement
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200">
                <thead className="bg-slate-50">
                  <tr>
                    <Th>Time</Th><Th>Item</Th><Th>Type</Th><Th right>Qty</Th><Th>UoM</Th>
                    <Th>Location</Th><Th>From/To</Th><Th>Cost centre</Th><Th>Reference</Th><Th>By</Th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.movements.length === 0 ? (
                    <tr><td colSpan={10} className="px-3 py-6 text-center text-sm text-slate-500">No movements.</td></tr>
                  ) : data.movements.map((m, i) => (
                    <tr key={i}>
                      <Td>{(m.time ?? "").slice(11, 19)}</Td>
                      <Td>
                        <div className="font-mono text-[12px] text-slate-900">{m.variant_code}</div>
                        {m.item_name && <div className="text-xs text-slate-500">{m.item_name}</div>}
                      </Td>
                      <Td>{m.kind}</Td>
                      <Td right>{m.qty}</Td>
                      <Td>{m.uom_code}</Td>
                      <Td>{m.location_code}</Td>
                      <Td>{m.counterparty_code ?? "—"}</Td>
                      <Td>{m.cost_centre ?? "—"}</Td>
                      <Td>{m.reference ?? "—"}</Td>
                      <Td>{m.by ?? "—"}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
