/**
 * Phase 4b — Receive customer payment.
 *
 * Pick a customer → the modal lists the customer's open invoices
 * (POSTED + PARTIALLY_PAID with balance > 0). The user types an
 * amount; an "Auto-apply oldest first" button greedy-applies it
 * across the open invoices so the typical "send entire balance"
 * receipt is one click. Anything left over sits as on-account
 * credit (unapplied).
 */

import { useEffect, useMemo, useState } from "react";

import {
  CustomerInvoiceOut,
  PaymentApplicationIn,
  useCreatePayment,
  useCustomers,
  useInvoices,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface Props {
  open: boolean;
  onClose: () => void;
}

function defaultRctNumber(): string {
  const d = new Date();
  const ymd = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(
    d.getDate(),
  ).padStart(2, "0")}`;
  const suffix = Math.random().toString(36).slice(2, 5).toUpperCase();
  return `RCT-${ymd}-${suffix}`;
}

export function ReceivePaymentModal({ open, onClose }: Props) {
  const toast = useToast();
  const customers = useCustomers();
  const invoices = useInvoices();
  const create = useCreatePayment();

  const [number, setNumber] = useState(defaultRctNumber);
  const [customerId, setCustomerId] = useState<string>("");
  const [amount, setAmount] = useState("0");
  const [reference, setReference] = useState("");
  const [method, setMethod] = useState<"NEFT" | "RTGS" | "UPI" | "CHEQUE" | "CASH" | "BANK">(
    "NEFT",
  );
  const [applied, setApplied] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setNumber(defaultRctNumber());
    setCustomerId("");
    setAmount("0");
    setReference("");
    setApplied({});
  }, [open]);

  const openInvoices = useMemo<CustomerInvoiceOut[]>(() => {
    if (!customerId) return [];
    return (invoices.data ?? [])
      .filter(
        (inv) =>
          inv.customer_id === customerId &&
          (inv.status === "POSTED" || inv.status === "PARTIALLY_PAID") &&
          Number(inv.balance) > 0,
      )
      .sort((a, b) => (a.due_date < b.due_date ? -1 : 1));
  }, [invoices.data, customerId]);

  const totalApplied = useMemo(
    () =>
      Object.values(applied).reduce((acc, v) => acc + (Number(v) || 0), 0),
    [applied],
  );

  function autoApplyOldestFirst() {
    let remaining = Number(amount || 0);
    const next: Record<string, string> = {};
    for (const inv of openInvoices) {
      if (remaining <= 0) break;
      const bal = Number(inv.balance);
      const take = Math.min(bal, remaining);
      if (take > 0) next[inv.id] = take.toString();
      remaining -= take;
    }
    setApplied(next);
  }

  const canSubmit =
    Boolean(customerId && number && Number(amount) > 0 && !create.isPending) &&
    totalApplied <= Number(amount);

  async function submit() {
    if (!canSubmit) return;
    const applications: PaymentApplicationIn[] = Object.entries(applied)
      .filter(([, v]) => Number(v) > 0)
      .map(([invoice_id, applied_amount]) => ({ invoice_id, applied_amount }));
    try {
      const pay = await create.mutateAsync({
        number,
        customer_id: customerId,
        amount,
        method,
        reference: reference || undefined,
        applications,
      });
      toast.success(
        `Payment ${pay.number} drafted (₹${Number(pay.amount).toLocaleString()}, applied ₹${Number(
          pay.applied_total,
        ).toLocaleString()}).`,
      );
      onClose();
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Receive customer payment"
      primaryLabel={create.isPending ? "Saving…" : "Create draft"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <Field label="Number">
        <Input value={number} onChange={(e) => setNumber(e.target.value)} />
      </Field>
      <Field label="Customer">
        <Select
          value={customerId}
          onChange={(v) => {
            setCustomerId(v);
            setApplied({});
          }}
          options={[
            { value: "", label: "— pick a customer —" },
            ...(customers.data ?? []).map((c) => ({
              value: c.id,
              label: `${c.code} · ${c.name}`,
            })),
          ]}
        />
      </Field>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Amount">
          <Input
            type="number"
            step="any"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
        </Field>
        <Field label="Method">
          <Select
            value={method}
            onChange={(v) => setMethod(v as "NEFT")}
            options={[
              { value: "NEFT", label: "NEFT" },
              { value: "RTGS", label: "RTGS" },
              { value: "UPI", label: "UPI" },
              { value: "CHEQUE", label: "Cheque" },
              { value: "CASH", label: "Cash" },
              { value: "BANK", label: "Bank" },
            ]}
          />
        </Field>
      </div>
      <Field label="Reference (UTR / cheque #)">
        <Input value={reference} onChange={(e) => setReference(e.target.value)} />
      </Field>

      {customerId && (
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-600">
              Apply to open invoices ({openInvoices.length})
            </span>
            <button
              type="button"
              onClick={autoApplyOldestFirst}
              className="text-xs text-brand-600 hover:underline"
            >
              Auto-apply oldest first
            </button>
          </div>
          {openInvoices.length === 0 ? (
            <p className="rounded-md border border-dashed border-slate-300 bg-slate-50 p-3 text-center text-[11px] text-slate-500">
              No open invoices for this customer. The receipt will sit on-account.
            </p>
          ) : (
            <div className="max-h-44 space-y-1 overflow-auto rounded-md border border-slate-200 p-1">
              {openInvoices.map((inv) => (
                <div key={inv.id} className="flex items-center gap-2 px-2 py-1 text-xs">
                  <span className="flex-1">
                    <strong>{inv.number}</strong>{" "}
                    <span className="text-slate-500">
                      due {inv.due_date} · bal {Number(inv.balance).toLocaleString()}
                    </span>
                  </span>
                  <Input
                    type="number"
                    step="any"
                    value={applied[inv.id] ?? ""}
                    placeholder="0"
                    onChange={(e) =>
                      setApplied((m) => ({ ...m, [inv.id]: e.target.value }))
                    }
                    className="h-7 w-24 text-right"
                  />
                </div>
              ))}
            </div>
          )}
          <div className="flex justify-between text-[11px] text-slate-500">
            <span>Applied total</span>
            <span className="tabular-nums">{totalApplied.toLocaleString()}</span>
          </div>
          {totalApplied > Number(amount) && (
            <p className="text-[11px] text-rose-600">
              Applied total exceeds payment amount.
            </p>
          )}
          {totalApplied < Number(amount) && Number(amount) > 0 && (
            <p className="text-[11px] text-amber-700">
              ₹{(Number(amount) - totalApplied).toLocaleString()} will sit as on-account credit.
            </p>
          )}
        </div>
      )}
    </Modal>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-xs">
      <span className="mb-1 block font-medium text-slate-600">{label}</span>
      {children}
    </label>
  );
}

interface Option {
  value: string;
  label: string;
}

function Select({
  value,
  onChange,
  options,
}: {
  value: string;
  onChange: (v: string) => void;
  options: Option[];
}) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="block h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500"
    >
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}
