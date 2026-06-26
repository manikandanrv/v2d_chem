/**
 * Phase 4d — General Ledger panel.
 *
 * Three sub-surfaces:
 *  - **Trial balance** — per-account debit/credit/net at ``as_of``,
 *    with an optional ``cost_center`` tag filter.
 *  - **Posting periods** — soft-close / hard-close / reopen per
 *    YYYY-MM. Soft-closed periods stamp ``late_post=true`` on
 *    subsequent journal lines; hard-closed blocks them.
 *  - **Allocations** — list of allocation rules + preview / run
 *    against a target month.
 */

import { useMemo, useState } from "react";

import {
  AllocationRuleOut,
  PostingPeriodOut,
  TrialBalanceRow,
  useAllocationRules,
  useHardClosePeriod,
  usePostingPeriods,
  usePreviewAllocation,
  useReopenPeriod,
  useRunAllocation,
  useSoftClosePeriod,
  useTrialBalance,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";

const PERIOD_BADGE: Record<string, "active" | "pending" | "revoked"> = {
  OPEN: "active",
  SOFT_CLOSED: "pending",
  HARD_CLOSED: "revoked",
};

export function GlSection() {
  const [sub, setSub] = useState<"tb" | "periods" | "allocations">("tb");
  return (
    <>
      <div className="flex justify-end gap-2">
        <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
          <SubTab label="Trial balance" value="tb" current={sub} onChange={setSub} />
          <SubTab label="Periods" value="periods" current={sub} onChange={setSub} />
          <SubTab label="Allocations" value="allocations" current={sub} onChange={setSub} />
        </div>
      </div>
      {sub === "tb" && <TrialBalancePanel />}
      {sub === "periods" && <PeriodsPanel />}
      {sub === "allocations" && <AllocationsPanel />}
    </>
  );
}

function SubTab<V extends string>({
  label,
  value,
  current,
  onChange,
}: {
  label: string;
  value: V;
  current: V;
  onChange: (v: V) => void;
}) {
  return (
    <button
      className={`rounded px-3 py-1 ${current === value ? "bg-brand-600 text-white" : "text-slate-600"}`}
      onClick={() => onChange(value)}
    >
      {label}
    </button>
  );
}

// ---------------------------------------------------------------------------
// Trial balance
// ---------------------------------------------------------------------------

function TrialBalancePanel() {
  const today = new Date().toISOString().slice(0, 10);
  const [asOf, setAsOf] = useState(today);
  const [tagKey, setTagKey] = useState("");
  const [tagValue, setTagValue] = useState("");
  const filters = useMemo(
    () => (tagKey && tagValue ? { [tagKey]: tagValue } : {}),
    [tagKey, tagValue],
  );
  const tb = useTrialBalance({ as_of: asOf, tag_filters: filters });

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <header className="mb-3 flex flex-wrap items-end gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">Trial balance</h2>
          <p className="text-xs text-slate-500">
            Per-account debit / credit / net. Posting auto-emits balanced
            journals from every sub-ledger.
          </p>
        </div>
        <div className="ml-auto flex flex-wrap items-end gap-2 text-xs">
          <label className="flex flex-col">
            <span className="text-slate-500">As of</span>
            <Input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
          </label>
          <label className="flex flex-col">
            <span className="text-slate-500">Tag key</span>
            <Input
              placeholder="cost_center"
              value={tagKey}
              onChange={(e) => setTagKey(e.target.value)}
              className="w-40"
            />
          </label>
          <label className="flex flex-col">
            <span className="text-slate-500">Tag value</span>
            <Input
              placeholder="MARKETING"
              value={tagValue}
              onChange={(e) => setTagValue(e.target.value)}
              className="w-40"
            />
          </label>
        </div>
      </header>

      {tb.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {tb.data && tb.data.rows.length === 0 && (
        <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
          No journal lines match this window / filter.
        </p>
      )}
      {tb.data && tb.data.rows.length > 0 && (
        <>
          <table className="w-full text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="px-2 py-1 text-left">Code</th>
                <th className="px-2 py-1 text-left">Name</th>
                <th className="px-2 py-1 text-left">Type</th>
                <th className="px-2 py-1 text-right">Debit</th>
                <th className="px-2 py-1 text-right">Credit</th>
                <th className="px-2 py-1 text-right">Net</th>
              </tr>
            </thead>
            <tbody>
              {tb.data.rows.map((r: TrialBalanceRow) => (
                <tr key={r.gl_account_id} className="border-t border-slate-100">
                  <td className="px-2 py-1 font-mono">{r.code}</td>
                  <td className="px-2 py-1">{r.name}</td>
                  <td className="px-2 py-1 text-slate-500">{r.type}</td>
                  <td className="px-2 py-1 text-right tabular-nums">
                    {Number(r.debit).toLocaleString()}
                  </td>
                  <td className="px-2 py-1 text-right tabular-nums">
                    {Number(r.credit).toLocaleString()}
                  </td>
                  <td className="px-2 py-1 text-right font-semibold tabular-nums">
                    {Number(r.net).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot className="border-t border-slate-200 text-xs">
              <tr>
                <td colSpan={3} className="px-2 py-1 text-right font-semibold text-slate-600">
                  Totals
                </td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(tb.data.total_debit).toLocaleString()}
                </td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(tb.data.total_credit).toLocaleString()}
                </td>
                <td className="px-2 py-1 text-right">
                  <Badge variant={tb.data.is_balanced ? "active" : "revoked"}>
                    {tb.data.is_balanced ? "balanced" : "off-balance"}
                  </Badge>
                </td>
              </tr>
            </tfoot>
          </table>
        </>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Posting periods
// ---------------------------------------------------------------------------

function defaultMonth() {
  return new Date().toISOString().slice(0, 7);
}

function PeriodsPanel() {
  const periods = usePostingPeriods();
  const soft = useSoftClosePeriod();
  const hard = useHardClosePeriod();
  const reopen = useReopenPeriod();
  const toast = useToast();
  const [ym, setYm] = useState(defaultMonth);

  const sorted = useMemo(
    () => [...(periods.data ?? [])].sort((a, b) => (a.year_month < b.year_month ? 1 : -1)),
    [periods.data],
  );

  async function action(fn: typeof soft, label: string) {
    try {
      await fn.mutateAsync({ year_month: ym });
      toast.success(`${ym}: ${label} done.`);
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <header className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">Posting periods</h2>
          <p className="text-xs text-slate-500">
            Soft-close stamps subsequent posts with{" "}
            <code>late_post=true</code> for audit. Hard-close blocks
            posting entirely. Reopen flips back to OPEN.
          </p>
        </div>
        <div className="flex items-end gap-2 text-xs">
          <label className="flex flex-col">
            <span className="text-slate-500">Period (YYYY-MM)</span>
            <Input
              value={ym}
              onChange={(e) => setYm(e.target.value)}
              className="w-32 font-mono"
            />
          </label>
          <Button
            size="sm"
            variant="outline"
            disabled={soft.isPending}
            onClick={() => action(soft, "soft-close")}
          >
            Soft-close
          </Button>
          <Button
            size="sm"
            variant="destructive"
            disabled={hard.isPending}
            onClick={() => action(hard, "hard-close")}
          >
            Hard-close
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={reopen.isPending}
            onClick={() => action(reopen, "reopen")}
          >
            Reopen
          </Button>
        </div>
      </header>

      {sorted.length === 0 ? (
        <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
          No periods configured. Soft-close or hard-close any month above to seed one.
        </p>
      ) : (
        <table className="w-full text-xs">
          <thead className="text-slate-500">
            <tr>
              <th className="px-2 py-1 text-left">Period</th>
              <th className="px-2 py-1 text-center">Status</th>
              <th className="px-2 py-1 text-left">Notes</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((p: PostingPeriodOut) => (
              <tr key={p.id} className="border-t border-slate-100">
                <td className="px-2 py-1 font-mono">{p.year_month}</td>
                <td className="px-2 py-1 text-center">
                  <Badge variant={PERIOD_BADGE[p.status] ?? "pending"}>{p.status}</Badge>
                </td>
                <td className="px-2 py-1 text-slate-500">{p.notes ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Allocations
// ---------------------------------------------------------------------------

function AllocationsPanel() {
  const rules = useAllocationRules();
  const preview = usePreviewAllocation();
  const run = useRunAllocation();
  const toast = useToast();
  const [ym, setYm] = useState(defaultMonth);
  const [previewId, setPreviewId] = useState<string | null>(null);

  async function doPreview(ruleId: string) {
    try {
      const out = await preview.mutateAsync({ rule_id: ruleId, year_month: ym });
      setPreviewId(ruleId);
      toast.success(
        `Preview: source ${Number(out.source_total).toLocaleString()} → ${out.lines.length} lines${
          out.balanced ? " (balanced)" : " (off-balance!)"
        }`,
      );
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  async function doRun(ruleId: string) {
    try {
      const out = await run.mutateAsync({ rule_id: ruleId, year_month: ym });
      if (out.executed) {
        toast.success(
          `Allocation posted (JE ${out.journal_entry_id?.slice(0, 8)}) — source ${Number(
            out.source_total,
          ).toLocaleString()} re-distributed.`,
        );
      } else {
        toast.success(out.note ?? "Allocation source is zero — nothing posted.");
      }
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <header className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">Allocation rules</h2>
          <p className="text-xs text-slate-500">
            Driver-based reallocation by tag. A rule re-distributes a
            source bucket (e.g. <code>cost_center=ADMIN</code>) across
            target tags weighted proportionally. Preview before posting.
          </p>
        </div>
        <label className="flex flex-col text-xs">
          <span className="text-slate-500">Run for period (YYYY-MM)</span>
          <Input value={ym} onChange={(e) => setYm(e.target.value)} className="w-32 font-mono" />
        </label>
      </header>

      {rules.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {rules.data && rules.data.length === 0 && (
        <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
          No allocation rules yet. Create one via{" "}
          <code>POST /finance/allocation-rules</code> (UI form lands in a follow-up).
        </p>
      )}
      {rules.data && rules.data.length > 0 && (
        <table className="w-full text-xs">
          <thead className="text-slate-500">
            <tr>
              <th className="px-2 py-1 text-left">Code</th>
              <th className="px-2 py-1 text-left">Name</th>
              <th className="px-2 py-1 text-left">Source</th>
              <th className="px-2 py-1 text-left">Targets</th>
              <th className="px-2 py-1 text-center">Status</th>
              <th className="px-2 py-1 text-right"></th>
            </tr>
          </thead>
          <tbody>
            {rules.data.map((r: AllocationRuleOut) => (
              <tr key={r.id} className="border-t border-slate-100">
                <td className="px-2 py-1 font-mono">{r.code}</td>
                <td className="px-2 py-1">{r.name}</td>
                <td className="px-2 py-1">
                  <code>{r.source_account_tag}</code>{" "}
                  <span className="text-slate-500">
                    {Object.entries(r.source_filter_tags ?? {})
                      .map(([k, v]) => `${k}=${v}`)
                      .join(", ")}
                  </span>
                </td>
                <td className="px-2 py-1 text-slate-500">
                  {(r.targets ?? []).map((t, i) => (
                    <div key={i}>
                      <span className="tabular-nums">{t.weight}</span>
                      {" → "}
                      {Object.entries(t.tags ?? {})
                        .map(([k, v]) => `${k}=${v}`)
                        .join(", ") || "(no tags)"}
                    </div>
                  ))}
                </td>
                <td className="px-2 py-1 text-center">
                  <Badge variant={r.status === "ACTIVE" ? "active" : "pending"}>{r.status}</Badge>
                </td>
                <td className="px-2 py-1 text-right">
                  <div className="inline-flex gap-1">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={preview.isPending || r.status !== "ACTIVE"}
                      onClick={() => doPreview(r.id)}
                    >
                      Preview
                    </Button>
                    <Button
                      size="sm"
                      disabled={run.isPending || r.status !== "ACTIVE"}
                      onClick={() => doRun(r.id)}
                    >
                      Run
                    </Button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {previewId && preview.data && preview.data.rule_id === previewId && (
        <section className="mt-4 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
          <header className="mb-2 flex items-center justify-between">
            <strong>Preview lines for {preview.data.year_month}</strong>
            <span>
              Source total{" "}
              <strong className="tabular-nums">
                {Number(preview.data.source_total).toLocaleString()}
              </strong>{" "}
              · {preview.data.balanced ? "balanced" : "off-balance!"}
            </span>
          </header>
          {preview.data.lines.length === 0 ? (
            <p className="text-slate-500">{preview.data.note ?? "No lines."}</p>
          ) : (
            <table className="w-full">
              <thead className="text-slate-500">
                <tr>
                  <th className="px-2 py-1 text-left">#</th>
                  <th className="px-2 py-1 text-left">Tag (account)</th>
                  <th className="px-2 py-1 text-left">Tags</th>
                  <th className="px-2 py-1 text-right">Debit</th>
                  <th className="px-2 py-1 text-right">Credit</th>
                </tr>
              </thead>
              <tbody>
                {preview.data.lines.map((ln) => (
                  <tr key={ln.sequence} className="border-t border-slate-100">
                    <td className="px-2 py-1">{ln.sequence}</td>
                    <td className="px-2 py-1 font-mono">{ln.tag}</td>
                    <td className="px-2 py-1 text-slate-500">
                      {Object.entries(ln.tags ?? {})
                        .map(([k, v]) => `${k}=${v}`)
                        .join(", ") || "—"}
                    </td>
                    <td className="px-2 py-1 text-right tabular-nums">
                      {Number(ln.debit_amount).toLocaleString()}
                    </td>
                    <td className="px-2 py-1 text-right tabular-nums">
                      {Number(ln.credit_amount).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </section>
  );
}
