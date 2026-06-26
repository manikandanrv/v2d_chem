/**
 * Phase 4b/4c — Finance page with AR + AP top-level tabs.
 *
 * AR (Phase 4b): customer invoices, receipts, AR aging.
 * AP (Phase 4c): vendor invoices (with 3-way match badge), vendor
 * payments, AP aging, payment-due forecast.
 */

import { useMemo, useState } from "react";

import {
  CustomerInvoiceOut,
  CustomerPaymentOut,
  VendorInvoiceOut,
  VendorPaymentOut,
  useApAging,
  useApPaymentDue,
  useArAging,
  useCustomers,
  useInvoices,
  usePayments,
  usePostInvoice,
  usePostPayment,
  usePostVendorInvoice,
  usePostVendorPayment,
  useDeleteCustomerInvoice,
  useDeleteCustomerPayment,
  useDeleteVendorInvoice,
  useDeleteVendorPayment,
  useSuppliers,
  useVendorInvoices,
  useVendorPayments,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toaster";

import { CreateInvoiceModal } from "./finance/CreateInvoiceModal";
import { CreateVendorInvoiceModal } from "./finance/CreateVendorInvoiceModal";
import { GlSection } from "./finance/GlSection";
import { ReceivePaymentModal } from "./finance/ReceivePaymentModal";
import { VouchersSection } from "./finance/VouchersSection";

const STATUS_VARIANT: Record<string, "active" | "pending" | "revoked"> = {
  PAID: "active",
  POSTED: "active",
  MATCHED: "active",
  PARTIALLY_PAID: "pending",
  DRAFT: "pending",
  ON_HOLD: "revoked",
  VOIDED: "revoked",
  CANCELLED: "revoked",
};

type TopTab = "AR" | "AP" | "GL" | "VCH";

const TOP_SUBTITLE: Record<TopTab, string> = {
  AR: "Customer invoices, receipts, AR aging. Posting emits a balanced journal.",
  AP: "Vendor invoices with 3-way match, payments, AP aging, payment-due forecast.",
  GL: "Trial balance, posting periods (continuous close), tag-based allocations.",
  VCH: "Tally-style voucher entry — Sales / Purchase / Receipt / Payment / Contra / Journal / Notes.",
};

export function FinancePage() {
  const [topTab, setTopTab] = useState<TopTab>("AR");

  return (
    <section className="space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Finance · {topTab}</h1>
          <p className="text-sm text-slate-500">{TOP_SUBTITLE[topTab]}</p>
        </div>
        <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
          <button
            className={`rounded px-3 py-1 ${topTab === "AR" ? "bg-brand-600 text-white" : "text-slate-600"}`}
            onClick={() => setTopTab("AR")}
          >
            AR (receivables)
          </button>
          <button
            className={`rounded px-3 py-1 ${topTab === "AP" ? "bg-brand-600 text-white" : "text-slate-600"}`}
            onClick={() => setTopTab("AP")}
          >
            AP (payables)
          </button>
          <button
            className={`rounded px-3 py-1 ${topTab === "GL" ? "bg-brand-600 text-white" : "text-slate-600"}`}
            onClick={() => setTopTab("GL")}
          >
            GL (ledger)
          </button>
          <button
            className={`rounded px-3 py-1 ${topTab === "VCH" ? "bg-brand-600 text-white" : "text-slate-600"}`}
            onClick={() => setTopTab("VCH")}
          >
            Vouchers
          </button>
        </div>
      </header>

      {topTab === "AR" && <ArSection />}
      {topTab === "AP" && <ApSection />}
      {topTab === "GL" && <GlSection />}
      {topTab === "VCH" && <VouchersSection />}
    </section>
  );
}

// ---------------------------------------------------------------------------
// AR (Phase 4b)
// ---------------------------------------------------------------------------

function ArSection() {
  const aging = useArAging();
  const invoices = useInvoices();
  const payments = usePayments();
  const customers = useCustomers();
  const [showInvModal, setShowInvModal] = useState(false);
  const [showPayModal, setShowPayModal] = useState(false);
  const [tab, setTab] = useState<"invoices" | "payments">("invoices");

  const custMap = useMemo(() => {
    const m = new Map<string, string>();
    for (const c of customers.data ?? []) m.set(c.id, c.code);
    return m;
  }, [customers.data]);

  return (
    <>
      <div className="flex justify-end gap-2">
        <Button size="sm" variant="outline" onClick={() => setShowPayModal(true)}>
          + Receive payment
        </Button>
        <Button size="sm" onClick={() => setShowInvModal(true)}>
          + New invoice
        </Button>
      </div>

      <AgingTiles
        loading={aging.isLoading}
        buckets={aging.data?.buckets}
        total={aging.data?.total_outstanding}
        kind="AR"
      />

      {aging.data && aging.data.rows.length > 0 && (
        <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <h2 className="mb-2 text-base font-semibold text-slate-900">AR aging by customer</h2>
          <AgingTable
            rows={aging.data.rows.map((r) => ({
              key: r.customer_id,
              code: r.customer_code,
              current: r.current,
              d1_30: r.d1_30,
              d31_60: r.d31_60,
              d61_90: r.d61_90,
              d90_plus: r.d90_plus,
              total: r.total,
              count: r.invoice_count,
            }))}
            partyLabel="Customer"
          />
        </section>
      )}

      <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <header className="mb-3 flex items-center justify-between">
          <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
            <button
              className={`rounded px-3 py-1 ${tab === "invoices" ? "bg-brand-600 text-white" : "text-slate-600"}`}
              onClick={() => setTab("invoices")}
            >
              Invoices ({invoices.data?.length ?? 0})
            </button>
            <button
              className={`rounded px-3 py-1 ${tab === "payments" ? "bg-brand-600 text-white" : "text-slate-600"}`}
              onClick={() => setTab("payments")}
            >
              Payments ({payments.data?.length ?? 0})
            </button>
          </div>
        </header>
        {tab === "invoices" && <ArInvoiceTable rows={invoices.data ?? []} custMap={custMap} />}
        {tab === "payments" && <ArPaymentTable rows={payments.data ?? []} custMap={custMap} />}
      </section>

      <CreateInvoiceModal open={showInvModal} onClose={() => setShowInvModal(false)} />
      <ReceivePaymentModal open={showPayModal} onClose={() => setShowPayModal(false)} />
    </>
  );
}

// ---------------------------------------------------------------------------
// AP (Phase 4c)
// ---------------------------------------------------------------------------

function ApSection() {
  const aging = useApAging();
  const invoices = useVendorInvoices();
  const payments = useVendorPayments();
  const suppliers = useSuppliers();
  const [showVinvModal, setShowVinvModal] = useState(false);
  const [tab, setTab] = useState<"invoices" | "payments" | "due">("invoices");

  const supMap = useMemo(() => {
    const m = new Map<string, string>();
    for (const s of suppliers.data ?? []) m.set(s.id, s.code);
    return m;
  }, [suppliers.data]);

  const onHoldCount = (invoices.data ?? []).filter((v) => v.status === "ON_HOLD").length;

  return (
    <>
      <div className="flex justify-end gap-2">
        <Button size="sm" onClick={() => setShowVinvModal(true)}>
          + Log vendor invoice
        </Button>
      </div>

      {onHoldCount > 0 && (
        <p className="rounded-md border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs text-rose-700">
          {onHoldCount} vendor invoice(s) ON_HOLD — 3-way match failed. Review the row's match summary and post or cancel.
        </p>
      )}

      <AgingTiles
        loading={aging.isLoading}
        buckets={aging.data?.buckets}
        total={aging.data?.total_outstanding}
        kind="AP"
      />

      {aging.data && aging.data.rows.length > 0 && (
        <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <h2 className="mb-2 text-base font-semibold text-slate-900">AP aging by supplier</h2>
          <AgingTable
            rows={aging.data.rows.map((r) => ({
              key: r.supplier_id,
              code: r.supplier_code,
              current: r.current,
              d1_30: r.d1_30,
              d31_60: r.d31_60,
              d61_90: r.d61_90,
              d90_plus: r.d90_plus,
              total: r.total,
              count: r.invoice_count,
            }))}
            partyLabel="Supplier"
          />
        </section>
      )}

      <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <header className="mb-3 flex items-center justify-between">
          <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
            <button
              className={`rounded px-3 py-1 ${tab === "invoices" ? "bg-brand-600 text-white" : "text-slate-600"}`}
              onClick={() => setTab("invoices")}
            >
              Invoices ({invoices.data?.length ?? 0})
            </button>
            <button
              className={`rounded px-3 py-1 ${tab === "payments" ? "bg-brand-600 text-white" : "text-slate-600"}`}
              onClick={() => setTab("payments")}
            >
              Payments ({payments.data?.length ?? 0})
            </button>
            <button
              className={`rounded px-3 py-1 ${tab === "due" ? "bg-brand-600 text-white" : "text-slate-600"}`}
              onClick={() => setTab("due")}
            >
              Cash-out forecast
            </button>
          </div>
        </header>
        {tab === "invoices" && <VendorInvoiceTable rows={invoices.data ?? []} supMap={supMap} />}
        {tab === "payments" && <VendorPaymentTable rows={payments.data ?? []} supMap={supMap} />}
        {tab === "due" && <CashOutForecast />}
      </section>

      <CreateVendorInvoiceModal open={showVinvModal} onClose={() => setShowVinvModal(false)} />
    </>
  );
}

// ---------------------------------------------------------------------------
// Shared widgets
// ---------------------------------------------------------------------------

function AgingTiles({
  loading,
  buckets,
  total,
  kind,
}: {
  loading: boolean;
  buckets:
    | {
        CURRENT: string;
        D1_30: string;
        D31_60: string;
        D61_90: string;
        D90_PLUS: string;
      }
    | undefined;
  total: string | undefined;
  kind: "AR" | "AP";
}) {
  const fmt = (v: string | undefined) => (v == null ? "—" : Number(v).toLocaleString());
  const tiles = [
    {
      label: kind === "AR" ? "Outstanding" : "Owed",
      value: fmt(total),
      strong: true,
      tint: "",
    },
    { label: "Current", value: fmt(buckets?.CURRENT), tint: "" },
    { label: "1–30", value: fmt(buckets?.D1_30), tint: "text-amber-700" },
    { label: "31–60", value: fmt(buckets?.D31_60), tint: "text-amber-800" },
    { label: "61–90", value: fmt(buckets?.D61_90), tint: "text-rose-600" },
    { label: "90+", value: fmt(buckets?.D90_PLUS), tint: "text-rose-700 font-semibold" },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
      {tiles.map((t) => (
        <div
          key={t.label}
          className={`rounded-lg border bg-white p-3 shadow-sm ${
            t.strong ? "border-brand-200" : "border-slate-200"
          }`}
        >
          <div className="text-[10px] uppercase tracking-wide text-slate-500">{t.label}</div>
          <div className={`mt-1 text-lg tabular-nums ${t.tint}`}>{loading ? "…" : t.value}</div>
        </div>
      ))}
    </div>
  );
}

function AgingTable({
  rows,
  partyLabel,
}: {
  rows: Array<{
    key: string;
    code: string;
    current: string;
    d1_30: string;
    d31_60: string;
    d61_90: string;
    d90_plus: string;
    total: string;
    count: number;
  }>;
  partyLabel: string;
}) {
  return (
    <table className="w-full text-xs">
      <thead className="text-slate-500">
        <tr>
          <th className="px-2 py-1 text-left">{partyLabel}</th>
          <th className="px-2 py-1 text-right">Current</th>
          <th className="px-2 py-1 text-right">1–30</th>
          <th className="px-2 py-1 text-right">31–60</th>
          <th className="px-2 py-1 text-right">61–90</th>
          <th className="px-2 py-1 text-right">90+</th>
          <th className="px-2 py-1 text-right">Total</th>
          <th className="px-2 py-1 text-right">#</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key} className="border-t border-slate-100">
            <td className="px-2 py-1 font-medium">{r.code}</td>
            <td className="px-2 py-1 text-right tabular-nums">
              {Number(r.current).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right tabular-nums text-amber-700">
              {Number(r.d1_30).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right tabular-nums text-amber-800">
              {Number(r.d31_60).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right tabular-nums text-rose-700">
              {Number(r.d61_90).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right tabular-nums font-semibold text-rose-700">
              {Number(r.d90_plus).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right font-semibold tabular-nums">
              {Number(r.total).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right tabular-nums">{r.count}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// AR tables ----------------------------------------------------------------

function ArInvoiceTable({
  rows,
  custMap,
}: {
  rows: CustomerInvoiceOut[];
  custMap: Map<string, string>;
}) {
  const post = usePostInvoice();
  const del = useDeleteCustomerInvoice();
  const toast = useToast();

  if (rows.length === 0) {
    return (
      <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
        No invoices yet. Click <strong>+ New invoice</strong> to draft one.
      </p>
    );
  }
  const sorted = [...rows].sort((a, b) =>
    a.invoice_date < b.invoice_date ? 1 : -1,
  );
  return (
    <table className="w-full text-xs">
      <thead className="text-slate-500">
        <tr>
          <th className="px-2 py-1 text-left">Number</th>
          <th className="px-2 py-1 text-left">Customer</th>
          <th className="px-2 py-1 text-left">Inv. date</th>
          <th className="px-2 py-1 text-left">Due</th>
          <th className="px-2 py-1 text-right">Total</th>
          <th className="px-2 py-1 text-right">Paid</th>
          <th className="px-2 py-1 text-right">Balance</th>
          <th className="px-2 py-1 text-center">Status</th>
          <th className="px-2 py-1 text-right"></th>
        </tr>
      </thead>
      <tbody>
        {sorted.map((inv) => (
          <tr key={inv.id} className="border-t border-slate-100">
            <td className="px-2 py-1 font-mono">{inv.number}</td>
            <td className="px-2 py-1">{custMap.get(inv.customer_id) ?? "—"}</td>
            <td className="px-2 py-1">{inv.invoice_date}</td>
            <td className="px-2 py-1">{inv.due_date}</td>
            <td className="px-2 py-1 text-right tabular-nums">
              {Number(inv.total).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right tabular-nums text-emerald-700">
              {Number(inv.paid_total).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right tabular-nums">
              {Number(inv.balance).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-center">
              <Badge variant={STATUS_VARIANT[inv.status] ?? "pending"}>{inv.status}</Badge>
            </td>
            <td className="px-2 py-1 text-right">
              {inv.status === "DRAFT" && (
                <div className="inline-flex gap-1">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={post.isPending}
                    onClick={async () => {
                      try {
                        await post.mutateAsync(inv.id);
                        toast.success(`Invoice ${inv.number} posted.`);
                      } catch (e) {
                        toast.errorFromApi(e);
                      }
                    }}
                  >
                    Post
                  </Button>
                  <Button
                    size="sm"
                    variant="destructive"
                    disabled={del.isPending}
                    onClick={async () => {
                      if (!window.confirm(`Delete DRAFT invoice ${inv.number}? Lines will be removed too.`)) return;
                      try {
                        await del.mutateAsync(inv.id);
                        toast.success(`Deleted ${inv.number}`);
                      } catch (e) {
                        toast.errorFromApi(e);
                      }
                    }}
                  >
                    Delete
                  </Button>
                </div>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ArPaymentTable({
  rows,
  custMap,
}: {
  rows: CustomerPaymentOut[];
  custMap: Map<string, string>;
}) {
  const post = usePostPayment();
  const del = useDeleteCustomerPayment();
  const toast = useToast();
  if (rows.length === 0) {
    return (
      <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
        No payments yet. Click <strong>+ Receive payment</strong> to log one.
      </p>
    );
  }
  const sorted = [...rows].sort((a, b) => (a.payment_date < b.payment_date ? 1 : -1));
  return (
    <table className="w-full text-xs">
      <thead className="text-slate-500">
        <tr>
          <th className="px-2 py-1 text-left">Number</th>
          <th className="px-2 py-1 text-left">Customer</th>
          <th className="px-2 py-1 text-left">Date</th>
          <th className="px-2 py-1 text-left">Method</th>
          <th className="px-2 py-1 text-left">Reference</th>
          <th className="px-2 py-1 text-right">Amount</th>
          <th className="px-2 py-1 text-right">Applied</th>
          <th className="px-2 py-1 text-center">Status</th>
          <th className="px-2 py-1 text-right"></th>
        </tr>
      </thead>
      <tbody>
        {sorted.map((p) => (
          <tr key={p.id} className="border-t border-slate-100">
            <td className="px-2 py-1 font-mono">{p.number}</td>
            <td className="px-2 py-1">{custMap.get(p.customer_id) ?? "—"}</td>
            <td className="px-2 py-1">{p.payment_date}</td>
            <td className="px-2 py-1">{p.method}</td>
            <td className="px-2 py-1 font-mono text-[11px]">{p.reference ?? "—"}</td>
            <td className="px-2 py-1 text-right tabular-nums">
              {Number(p.amount).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right tabular-nums text-emerald-700">
              {Number(p.applied_total).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-center">
              <Badge variant={p.status === "POSTED" ? "active" : "pending"}>{p.status}</Badge>
            </td>
            <td className="px-2 py-1 text-right">
              {p.status === "DRAFT" && (
                <div className="inline-flex gap-1">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={post.isPending}
                    onClick={async () => {
                      try {
                        await post.mutateAsync(p.id);
                        toast.success(`Payment ${p.number} posted.`);
                      } catch (e) {
                        toast.errorFromApi(e);
                      }
                    }}
                  >
                    Post
                  </Button>
                  <Button
                    size="sm"
                    variant="destructive"
                    disabled={del.isPending}
                    onClick={async () => {
                      if (!window.confirm(`Delete DRAFT payment ${p.number}?`)) return;
                      try {
                        await del.mutateAsync(p.id);
                        toast.success(`Deleted ${p.number}`);
                      } catch (e) {
                        toast.errorFromApi(e);
                      }
                    }}
                  >
                    Delete
                  </Button>
                </div>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// AP tables ----------------------------------------------------------------

function VendorInvoiceTable({
  rows,
  supMap,
}: {
  rows: VendorInvoiceOut[];
  supMap: Map<string, string>;
}) {
  const post = usePostVendorInvoice();
  const del = useDeleteVendorInvoice();
  const toast = useToast();

  if (rows.length === 0) {
    return (
      <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
        No vendor invoices yet. Click <strong>+ Log vendor invoice</strong> to draft one.
      </p>
    );
  }
  const sorted = [...rows].sort((a, b) =>
    a.invoice_date < b.invoice_date ? 1 : -1,
  );
  return (
    <table className="w-full text-xs">
      <thead className="text-slate-500">
        <tr>
          <th className="px-2 py-1 text-left">Number</th>
          <th className="px-2 py-1 text-left">Supplier</th>
          <th className="px-2 py-1 text-left">Inv. date</th>
          <th className="px-2 py-1 text-left">Due</th>
          <th className="px-2 py-1 text-right">Total</th>
          <th className="px-2 py-1 text-right">Balance</th>
          <th className="px-2 py-1 text-center">Status</th>
          <th className="px-2 py-1 text-center">Match</th>
          <th className="px-2 py-1 text-right"></th>
        </tr>
      </thead>
      <tbody>
        {sorted.map((inv) => {
          const matchSummary = inv.match_summary?.lines ?? [];
          const failures = matchSummary.filter((m) =>
            m.match_status === "OVER_QTY" || m.match_status === "OVER_PRICE",
          ).length;
          const total = matchSummary.length;
          return (
            <tr key={inv.id} className="border-t border-slate-100">
              <td className="px-2 py-1 font-mono">{inv.number}</td>
              <td className="px-2 py-1">{supMap.get(inv.supplier_id) ?? "—"}</td>
              <td className="px-2 py-1">{inv.invoice_date}</td>
              <td className="px-2 py-1">{inv.due_date}</td>
              <td className="px-2 py-1 text-right tabular-nums">
                {Number(inv.total).toLocaleString()}
              </td>
              <td className="px-2 py-1 text-right tabular-nums">
                {Number(inv.balance).toLocaleString()}
              </td>
              <td className="px-2 py-1 text-center">
                <Badge variant={STATUS_VARIANT[inv.status] ?? "pending"}>{inv.status}</Badge>
              </td>
              <td className="px-2 py-1 text-center">
                {total === 0 ? (
                  <span className="text-slate-400">—</span>
                ) : failures > 0 ? (
                  <span className="text-rose-700">{failures}/{total} fail</span>
                ) : (
                  <span className="text-emerald-700">{total}/{total} ok</span>
                )}
              </td>
              <td className="px-2 py-1 text-right">
                <div className="inline-flex gap-1">
                  {(inv.status === "DRAFT" || inv.status === "MATCHED") && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={post.isPending}
                      onClick={async () => {
                        try {
                          await post.mutateAsync(inv.id);
                          toast.success(`Vendor invoice ${inv.number} posted.`);
                        } catch (e) {
                          toast.errorFromApi(e);
                        }
                      }}
                    >
                      Post
                    </Button>
                  )}
                  {(inv.status === "DRAFT" || inv.status === "MATCHED" || inv.status === "ON_HOLD") && (
                    <Button
                      size="sm"
                      variant="destructive"
                      disabled={del.isPending}
                      onClick={async () => {
                        if (!window.confirm(`Delete ${inv.status} vendor invoice ${inv.number}?`)) return;
                        try {
                          await del.mutateAsync(inv.id);
                          toast.success(`Deleted ${inv.number}`);
                        } catch (e) {
                          toast.errorFromApi(e);
                        }
                      }}
                    >
                      Delete
                    </Button>
                  )}
                </div>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function VendorPaymentTable({
  rows,
  supMap,
}: {
  rows: VendorPaymentOut[];
  supMap: Map<string, string>;
}) {
  const post = usePostVendorPayment();
  const del = useDeleteVendorPayment();
  const toast = useToast();
  if (rows.length === 0) {
    return (
      <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
        No vendor payments yet.
      </p>
    );
  }
  const sorted = [...rows].sort((a, b) => (a.payment_date < b.payment_date ? 1 : -1));
  return (
    <table className="w-full text-xs">
      <thead className="text-slate-500">
        <tr>
          <th className="px-2 py-1 text-left">Number</th>
          <th className="px-2 py-1 text-left">Supplier</th>
          <th className="px-2 py-1 text-left">Date</th>
          <th className="px-2 py-1 text-left">Method</th>
          <th className="px-2 py-1 text-left">Reference</th>
          <th className="px-2 py-1 text-right">Amount</th>
          <th className="px-2 py-1 text-right">Applied</th>
          <th className="px-2 py-1 text-center">Status</th>
          <th className="px-2 py-1 text-right"></th>
        </tr>
      </thead>
      <tbody>
        {sorted.map((p) => (
          <tr key={p.id} className="border-t border-slate-100">
            <td className="px-2 py-1 font-mono">{p.number}</td>
            <td className="px-2 py-1">{supMap.get(p.supplier_id) ?? "—"}</td>
            <td className="px-2 py-1">{p.payment_date}</td>
            <td className="px-2 py-1">{p.method}</td>
            <td className="px-2 py-1 font-mono text-[11px]">{p.reference ?? "—"}</td>
            <td className="px-2 py-1 text-right tabular-nums">
              {Number(p.amount).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-right tabular-nums text-emerald-700">
              {Number(p.applied_total).toLocaleString()}
            </td>
            <td className="px-2 py-1 text-center">
              <Badge variant={p.status === "POSTED" ? "active" : "pending"}>{p.status}</Badge>
            </td>
            <td className="px-2 py-1 text-right">
              {p.status === "DRAFT" && (
                <div className="inline-flex gap-1">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={post.isPending}
                    onClick={async () => {
                      try {
                        await post.mutateAsync(p.id);
                        toast.success(`Vendor payment ${p.number} posted.`);
                      } catch (e) {
                        toast.errorFromApi(e);
                      }
                    }}
                  >
                    Post
                  </Button>
                  <Button
                    size="sm"
                    variant="destructive"
                    disabled={del.isPending}
                    onClick={async () => {
                      if (!window.confirm(`Delete DRAFT vendor payment ${p.number}?`)) return;
                      try {
                        await del.mutateAsync(p.id);
                        toast.success(`Deleted ${p.number}`);
                      } catch (e) {
                        toast.errorFromApi(e);
                      }
                    }}
                  >
                    Delete
                  </Button>
                </div>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function CashOutForecast() {
  const due = useApPaymentDue();
  if (due.isLoading || !due.data) {
    return <p className="text-sm text-slate-500">Loading…</p>;
  }
  if (due.data.buckets.every((b) => Number(b.due_amount) === 0)) {
    return (
      <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
        No vendor invoices due in the next {due.data.horizon_days} days.
      </p>
    );
  }
  const max = Math.max(...due.data.buckets.map((b) => Number(b.due_amount)));
  return (
    <div className="space-y-1">
      <p className="text-[11px] text-slate-500">
        Per-week projected cash-out · total {Number(due.data.total_due).toLocaleString()}
      </p>
      {due.data.buckets.map((b) => {
        const pct = max > 0 ? (Number(b.due_amount) / max) * 100 : 0;
        return (
          <div key={b.bucket_start} className="flex items-center gap-2 text-xs">
            <span className="w-24 font-mono text-slate-500">{b.bucket_start}</span>
            <div className="h-4 flex-1 overflow-hidden rounded bg-slate-100">
              <div
                className="h-4 bg-rose-300"
                style={{ width: `${pct}%` }}
                title={`${Number(b.due_amount).toLocaleString()} (${b.invoice_count})`}
              />
            </div>
            <span className="w-28 text-right tabular-nums">
              {Number(b.due_amount).toLocaleString()} ({b.invoice_count})
            </span>
          </div>
        );
      })}
    </div>
  );
}
