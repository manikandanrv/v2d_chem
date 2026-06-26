/**
 * Tally-lite Phase 1 — voucher entry section under /finance · Vouchers.
 *
 * Type tabs across the top mirror Tally Prime's F4-F9 keyboard nav
 * (Sales / Purchase / Receipt / Payment / Contra / Journal / Debit
 * Note / Credit Note). The form below is type-shaped:
 *  - Sales / Purchase / Debit Note / Credit Note → party + GST lines
 *  - Receipt / Payment → amount + (optional) party
 *  - Contra → amount + direction
 *  - Journal → free-form dr/cr lines
 *
 * A recent-vouchers strip below lets the operator drill into the
 * underlying journal entry. The endpoint emits the balanced posting
 * with CGST/SGST or IGST split based on the tenant's home state vs
 * the party's state code.
 */

import { useEffect, useMemo, useState } from "react";

import {
  GstTaxRateOut,
  VoucherCreateIn,
  VoucherLineIn,
  VoucherTypeOut,
  useCreateVoucher,
  useCustomers,
  useGstTaxRates,
  usePreviewGstSplit,
  useSuppliers,
  useVoucherTypes,
  useVouchers,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";

type VchKind =
  | "SALES"
  | "PURCHASE"
  | "RECEIPT"
  | "PAYMENT"
  | "CONTRA"
  | "JOURNAL"
  | "DEBIT_NOTE"
  | "CREDIT_NOTE";

const KINDS: { code: VchKind; label: string; hotkey: string }[] = [
  { code: "SALES", label: "Sales", hotkey: "F8" },
  { code: "PURCHASE", label: "Purchase", hotkey: "F9" },
  { code: "RECEIPT", label: "Receipt", hotkey: "F6" },
  { code: "PAYMENT", label: "Payment", hotkey: "F5" },
  { code: "CONTRA", label: "Contra", hotkey: "F4" },
  { code: "JOURNAL", label: "Journal", hotkey: "F7" },
  { code: "DEBIT_NOTE", label: "Debit Note", hotkey: "Ctrl+F9" },
  { code: "CREDIT_NOTE", label: "Credit Note", hotkey: "Ctrl+F8" },
];

function _todayIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function VouchersSection() {
  const [kind, setKind] = useState<VchKind>("SALES");
  const types = useVoucherTypes();
  const vouchers = useVouchers();

  const typeMap = useMemo(() => {
    const m = new Map<VchKind, VoucherTypeOut>();
    for (const t of types.data ?? []) m.set(t.code as VchKind, t);
    return m;
  }, [types.data]);

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-1 rounded-md border border-slate-200 bg-slate-50 p-1 text-xs">
        {KINDS.map((k) => (
          <button
            key={k.code}
            onClick={() => setKind(k.code)}
            className={`rounded px-3 py-1.5 ${
              kind === k.code ? "bg-brand-600 text-white" : "text-slate-600 hover:bg-slate-200"
            }`}
            title={`Tally hotkey ${k.hotkey}`}
          >
            {k.label}
          </button>
        ))}
      </div>

      <VoucherForm kind={kind} voucherType={typeMap.get(kind) ?? null} />

      <RecentVouchers
        rows={vouchers.data ?? []}
        loading={vouchers.isLoading}
        types={types.data ?? []}
      />
    </section>
  );
}

// ---------------------------------------------------------------------------
// Form
// ---------------------------------------------------------------------------

function VoucherForm({
  kind,
  voucherType,
}: {
  kind: VchKind;
  voucherType: VoucherTypeOut | null;
}) {
  const toast = useToast();
  const create = useCreateVoucher();
  const customers = useCustomers();
  const suppliers = useSuppliers();
  const rates = useGstTaxRates();

  const [entryDate, setEntryDate] = useState(_todayIso());
  const [narration, setNarration] = useState("");
  const [partyId, setPartyId] = useState("");
  const [amount, setAmount] = useState("");
  const [direction, setDirection] = useState<"CASH_TO_BANK" | "BANK_TO_CASH">("CASH_TO_BANK");
  const [cash, setCash] = useState(false);
  const [viaBank, setViaBank] = useState(false);
  const [gstLines, setGstLines] = useState<{ taxable: string; gst_rate_id: string; narration: string }[]>([
    { taxable: "", gst_rate_id: "", narration: "" },
  ]);
  const [journalLines, setJournalLines] = useState<{ tag: string; debit: string; credit: string }[]>([
    { tag: "EXPENSE", debit: "", credit: "" },
    { tag: "CASH", debit: "", credit: "" },
  ]);

  // Reset transient state when switching voucher kinds so a stale
  // amount/party from the previous form doesn't leak across.
  useEffect(() => {
    setPartyId("");
    setAmount("");
    setNarration("");
    setCash(false);
    setViaBank(false);
    setGstLines([{ taxable: "", gst_rate_id: "", narration: "" }]);
    setJournalLines([
      { tag: "EXPENSE", debit: "", credit: "" },
      { tag: "CASH", debit: "", credit: "" },
    ]);
  }, [kind]);

  const isParty = kind === "SALES" || kind === "CREDIT_NOTE";
  const isVendor = kind === "PURCHASE" || kind === "DEBIT_NOTE";
  const isGstLines = kind === "SALES" || kind === "PURCHASE" || kind === "DEBIT_NOTE" || kind === "CREDIT_NOTE";
  const isJournal = kind === "JOURNAL";

  const partyOptions = isParty
    ? customers.data ?? []
    : isVendor
      ? suppliers.data ?? []
      : [];

  async function onSubmit() {
    if (!voucherType) {
      toast.error("Voucher type not loaded yet");
      return;
    }
    const payload: VoucherCreateIn = {
      voucher_type_id: voucherType.id,
      entry_date: entryDate,
      narration: narration || undefined,
    };
    if (isParty || isVendor) {
      if (partyId) payload.party_id = partyId;
      payload.cash = cash;
    }
    if (kind === "RECEIPT" || kind === "PAYMENT") {
      payload.amount = amount;
      payload.via_bank = viaBank;
      if (partyId) payload.party_id = partyId;
    }
    if (kind === "CONTRA") {
      payload.amount = amount;
      payload.direction = direction;
    }
    if (isGstLines) {
      const lines: VoucherLineIn[] = gstLines
        .filter((l) => l.taxable && Number(l.taxable) > 0)
        .map((l) => ({
          taxable: l.taxable,
          gst_rate_id: l.gst_rate_id || undefined,
          narration: l.narration || undefined,
        }));
      if (lines.length === 0) {
        toast.error("Add at least one line with a taxable amount");
        return;
      }
      payload.lines = lines;
    }
    if (isJournal) {
      const lines: VoucherLineIn[] = journalLines
        .filter((l) => (l.debit && Number(l.debit) > 0) || (l.credit && Number(l.credit) > 0))
        .map((l, i) => ({
          sequence: i + 1,
          tag: l.tag,
          debit_amount: l.debit || undefined,
          credit_amount: l.credit || undefined,
        }));
      if (lines.length < 2) {
        toast.error("Journal needs at least two lines");
        return;
      }
      payload.lines = lines;
    }
    try {
      const v = await create.mutateAsync(payload);
      toast.success(`Posted ${v.number}`);
      setAmount("");
      setNarration("");
      if (isGstLines) setGstLines([{ taxable: "", gst_rate_id: "", narration: "" }]);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      toast.error(msg);
    }
  }

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <header className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-slate-900">
          {KINDS.find((k) => k.code === kind)?.label} voucher
          {voucherType?.numbering_prefix && (
            <span className="ml-2 text-xs font-normal text-slate-500">
              {voucherType.numbering_prefix.replace("{FY}", "<FY>").replace("{seq:04d}", "<seq>")}
            </span>
          )}
        </h2>
        <Button size="sm" onClick={onSubmit} disabled={create.isPending}>
          {create.isPending ? "Posting…" : "Post voucher"}
        </Button>
      </header>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <Field label="Entry date">
          <Input
            type="date"
            value={entryDate}
            onChange={(e) => setEntryDate(e.target.value)}
          />
        </Field>
        <Field label="Narration">
          <Input
            value={narration}
            placeholder="optional"
            onChange={(e) => setNarration(e.target.value)}
          />
        </Field>
        {(isParty || isVendor || kind === "RECEIPT" || kind === "PAYMENT") && (
          <Field label={isVendor ? "Supplier" : "Customer"}>
            <select
              value={partyId}
              onChange={(e) => setPartyId(e.target.value)}
              className="w-full rounded border border-slate-300 px-2 py-1.5 text-sm"
            >
              <option value="">— select —</option>
              {partyOptions.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.code} · {p.name}
                </option>
              ))}
            </select>
          </Field>
        )}
        {(isParty || isVendor) && (
          <Field label="Settlement">
            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={cash}
                onChange={(e) => setCash(e.target.checked)}
              />
              Cash sale (no AR/AP)
            </label>
          </Field>
        )}
        {(kind === "RECEIPT" || kind === "PAYMENT") && (
          <>
            <Field label="Amount">
              <Input value={amount} onChange={(e) => setAmount(e.target.value)} />
            </Field>
            <Field label="Settlement">
              <label className="flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={viaBank}
                  onChange={(e) => setViaBank(e.target.checked)}
                />
                Via bank
              </label>
            </Field>
          </>
        )}
        {kind === "CONTRA" && (
          <>
            <Field label="Amount">
              <Input value={amount} onChange={(e) => setAmount(e.target.value)} />
            </Field>
            <Field label="Direction">
              <select
                value={direction}
                onChange={(e) =>
                  setDirection(e.target.value as "CASH_TO_BANK" | "BANK_TO_CASH")
                }
                className="w-full rounded border border-slate-300 px-2 py-1.5 text-sm"
              >
                <option value="CASH_TO_BANK">Cash → Bank (deposit)</option>
                <option value="BANK_TO_CASH">Bank → Cash (withdraw)</option>
              </select>
            </Field>
          </>
        )}
      </div>

      {isGstLines && (
        <GstLineGrid
          lines={gstLines}
          setLines={setGstLines}
          rates={rates.data ?? []}
          partyStateCode={
            partyId
              ? partyOptions.find((p) => p.id === partyId)?.state_code ?? null
              : null
          }
        />
      )}

      {isJournal && (
        <JournalLineGrid lines={journalLines} setLines={setJournalLines} />
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Line grids
// ---------------------------------------------------------------------------

function GstLineGrid({
  lines,
  setLines,
  rates,
  partyStateCode,
}: {
  lines: { taxable: string; gst_rate_id: string; narration: string }[];
  setLines: (rows: { taxable: string; gst_rate_id: string; narration: string }[]) => void;
  rates: GstTaxRateOut[];
  partyStateCode: string | null;
}) {
  const preview = usePreviewGstSplit();
  const [splits, setSplits] = useState<Record<number, string>>({});

  async function refreshSplit(i: number) {
    const row = lines[i];
    if (!row?.taxable || !row.gst_rate_id) {
      setSplits((s) => ({ ...s, [i]: "" }));
      return;
    }
    try {
      const r = await preview.mutateAsync({
        taxable: row.taxable,
        gst_rate_id: row.gst_rate_id,
        party_state_code: partyStateCode ?? undefined,
      });
      const label = r.intra_state
        ? `CGST ${r.cgst} + SGST ${r.sgst}`
        : `IGST ${r.igst}`;
      setSplits((s) => ({ ...s, [i]: `${label} · total ${r.grand_total}` }));
    } catch {
      setSplits((s) => ({ ...s, [i]: "" }));
    }
  }

  return (
    <div className="mt-4">
      <table className="w-full table-fixed text-sm">
        <thead>
          <tr className="border-b border-slate-200 text-left text-xs uppercase text-slate-500">
            <th className="w-32 py-2">Taxable</th>
            <th className="w-48 py-2">GST rate</th>
            <th className="py-2">Narration</th>
            <th className="w-64 py-2">Split (intra-state)</th>
            <th className="w-12 py-2"></th>
          </tr>
        </thead>
        <tbody>
          {lines.map((row, i) => (
            <tr key={i} className="border-b border-slate-100">
              <td className="py-1.5 pr-2">
                <Input
                  value={row.taxable}
                  onChange={(e) => {
                    const next = [...lines];
                    next[i] = { ...next[i], taxable: e.target.value };
                    setLines(next);
                  }}
                  onBlur={() => refreshSplit(i)}
                />
              </td>
              <td className="py-1.5 pr-2">
                <select
                  className="w-full rounded border border-slate-300 px-2 py-1.5 text-sm"
                  value={row.gst_rate_id}
                  onChange={(e) => {
                    const next = [...lines];
                    next[i] = { ...next[i], gst_rate_id: e.target.value };
                    setLines(next);
                    setTimeout(() => refreshSplit(i), 0);
                  }}
                >
                  <option value="">— no GST —</option>
                  {rates.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.code} · {r.name}
                    </option>
                  ))}
                </select>
              </td>
              <td className="py-1.5 pr-2">
                <Input
                  value={row.narration}
                  onChange={(e) => {
                    const next = [...lines];
                    next[i] = { ...next[i], narration: e.target.value };
                    setLines(next);
                  }}
                />
              </td>
              <td className="py-1.5 pr-2 text-xs text-slate-600">{splits[i] || ""}</td>
              <td className="py-1.5">
                <button
                  className="text-xs text-rose-600"
                  onClick={() => setLines(lines.filter((_, j) => j !== i))}
                  disabled={lines.length === 1}
                >
                  ✕
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-2">
        <Button
          size="sm"
          variant="outline"
          onClick={() =>
            setLines([...lines, { taxable: "", gst_rate_id: "", narration: "" }])
          }
        >
          + Line
        </Button>
      </div>
    </div>
  );
}

function JournalLineGrid({
  lines,
  setLines,
}: {
  lines: { tag: string; debit: string; credit: string }[];
  setLines: (rows: { tag: string; debit: string; credit: string }[]) => void;
}) {
  const totalDr = lines.reduce((s, l) => s + (Number(l.debit) || 0), 0);
  const totalCr = lines.reduce((s, l) => s + (Number(l.credit) || 0), 0);
  const balanced = totalDr === totalCr && totalDr > 0;
  return (
    <div className="mt-4">
      <table className="w-full table-fixed text-sm">
        <thead>
          <tr className="border-b border-slate-200 text-left text-xs uppercase text-slate-500">
            <th className="w-48 py-2">Account tag</th>
            <th className="w-32 py-2">Debit</th>
            <th className="w-32 py-2">Credit</th>
            <th className="py-2"></th>
            <th className="w-12 py-2"></th>
          </tr>
        </thead>
        <tbody>
          {lines.map((row, i) => (
            <tr key={i} className="border-b border-slate-100">
              <td className="py-1.5 pr-2">
                <Input
                  value={row.tag}
                  onChange={(e) => {
                    const next = [...lines];
                    next[i] = { ...next[i], tag: e.target.value };
                    setLines(next);
                  }}
                />
              </td>
              <td className="py-1.5 pr-2">
                <Input
                  value={row.debit}
                  onChange={(e) => {
                    const next = [...lines];
                    next[i] = { ...next[i], debit: e.target.value, credit: e.target.value ? "" : next[i].credit };
                    setLines(next);
                  }}
                />
              </td>
              <td className="py-1.5 pr-2">
                <Input
                  value={row.credit}
                  onChange={(e) => {
                    const next = [...lines];
                    next[i] = { ...next[i], credit: e.target.value, debit: e.target.value ? "" : next[i].debit };
                    setLines(next);
                  }}
                />
              </td>
              <td></td>
              <td className="py-1.5">
                <button
                  className="text-xs text-rose-600"
                  onClick={() => setLines(lines.filter((_, j) => j !== i))}
                  disabled={lines.length === 2}
                >
                  ✕
                </button>
              </td>
            </tr>
          ))}
          <tr className="text-xs">
            <td className="py-2 text-right text-slate-500">Totals</td>
            <td className="py-2 text-slate-900">{totalDr.toFixed(2)}</td>
            <td className="py-2 text-slate-900">{totalCr.toFixed(2)}</td>
            <td className="py-2">
              {balanced ? (
                <span className="text-emerald-600">Balanced</span>
              ) : (
                <span className="text-amber-600">Unbalanced</span>
              )}
            </td>
            <td></td>
          </tr>
        </tbody>
      </table>
      <div className="mt-2">
        <Button
          size="sm"
          variant="outline"
          onClick={() =>
            setLines([...lines, { tag: "", debit: "", credit: "" }])
          }
        >
          + Line
        </Button>
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-xs">
      <span className="mb-1 block text-slate-500">{label}</span>
      {children}
    </label>
  );
}

// ---------------------------------------------------------------------------
// Recent vouchers strip
// ---------------------------------------------------------------------------

function RecentVouchers({
  rows,
  loading,
  types,
}: {
  rows: { id: string; number: string; entry_date: string; description: string | null; voucher_type_id: string | null }[];
  loading: boolean;
  types: VoucherTypeOut[];
}) {
  const typeMap = useMemo(() => {
    const m = new Map<string, string>();
    for (const t of types) m.set(t.id, t.code);
    return m;
  }, [types]);

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <h2 className="mb-2 text-base font-semibold text-slate-900">
        Recent vouchers
      </h2>
      {loading ? (
        <p className="text-sm text-slate-500">Loading…</p>
      ) : rows.length === 0 ? (
        <p className="text-sm text-slate-500">No vouchers yet.</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase text-slate-500">
              <th className="py-2 pr-3">Date</th>
              <th className="py-2 pr-3">Type</th>
              <th className="py-2 pr-3">Number</th>
              <th className="py-2">Narration</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 25).map((row) => (
              <tr key={row.id} className="border-b border-slate-100">
                <td className="py-1.5 pr-3 text-slate-600">{row.entry_date}</td>
                <td className="py-1.5 pr-3 text-slate-600">
                  {row.voucher_type_id
                    ? typeMap.get(row.voucher_type_id) ?? "—"
                    : "—"}
                </td>
                <td className="py-1.5 pr-3 font-medium text-slate-900">{row.number}</td>
                <td className="py-1.5 text-slate-600">{row.description ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
