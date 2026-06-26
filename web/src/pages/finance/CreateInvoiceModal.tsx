/**
 * Phase 4b — Create-customer-invoice modal.
 *
 * Two modes share one form:
 *
 *  - **Manual** (default): pick a customer, add lines (variant + qty
 *    + price + tax%), submit.
 *  - **From shipment**: pick a shipment from the dropdown; lines are
 *    derived server-side via ``POST /finance/invoices/from-shipment``
 *    using each shipment_line's parent SO unit_price.
 *
 * Submitted invoices land in ``DRAFT``. Posting is a separate
 * action on the invoice list so the user can sanity-check totals
 * before the journal hits the books.
 */

import { useEffect, useMemo, useState } from "react";

import {
  CustomerInvoiceLineIn,
  useCreateInvoice,
  useCustomers,
  useProductVariants,
  useUoms,
} from "@/api/queries";
import { apiFetch } from "@/api/client";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { useQueryClient } from "@tanstack/react-query";

interface Props {
  open: boolean;
  onClose: () => void;
}

interface ShipmentLite {
  id: string;
  number: string;
  customer_id: string;
  shipped_date: string | null;
  status: string;
}

function defaultInvNumber(): string {
  const d = new Date();
  const ymd = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(
    d.getDate(),
  ).padStart(2, "0")}`;
  const suffix = Math.random().toString(36).slice(2, 5).toUpperCase();
  return `INV-${ymd}-${suffix}`;
}

export function CreateInvoiceModal({ open, onClose }: Props) {
  const toast = useToast();
  const qc = useQueryClient();
  const customers = useCustomers();
  const variants = useProductVariants();
  const uoms = useUoms();
  const create = useCreateInvoice();

  const [mode, setMode] = useState<"MANUAL" | "FROM_SHIPMENT">("MANUAL");
  const [number, setNumber] = useState(defaultInvNumber);
  const [customerId, setCustomerId] = useState<string>("");
  const [shipmentId, setShipmentId] = useState<string>("");
  const [shipments, setShipments] = useState<ShipmentLite[]>([]);
  const [taxRate, setTaxRate] = useState("5");
  const [lines, setLines] = useState<CustomerInvoiceLineIn[]>([
    { qty: "100", unit_price: "100", tax_rate: "5" },
  ]);

  useEffect(() => {
    if (!open) return;
    setNumber(defaultInvNumber());
    setMode("MANUAL");
    setCustomerId("");
    setShipmentId("");
    setLines([{ qty: "100", unit_price: "100", tax_rate: "5" }]);
  }, [open]);

  // Fetch shipments lazily once when "from shipment" is opened.
  useEffect(() => {
    if (mode !== "FROM_SHIPMENT" || shipments.length > 0) return;
    void apiFetch<ShipmentLite[]>("/sales/shipments")
      .then(setShipments)
      .catch(() => setShipments([]));
  }, [mode, shipments.length]);

  const totals = useMemo(() => {
    let sub = 0;
    let tax = 0;
    for (const ln of lines) {
      const lsub = Number(ln.qty || 0) * Number(ln.unit_price || 0);
      sub += lsub;
      tax += (lsub * Number(ln.tax_rate || 0)) / 100;
    }
    return { subtotal: sub, tax_total: tax, total: sub + tax };
  }, [lines]);

  function setLine(idx: number, patch: Partial<CustomerInvoiceLineIn>) {
    setLines((rows) => rows.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  }

  function addLine() {
    setLines((rows) => [
      ...rows,
      { qty: "1", unit_price: "0", tax_rate: taxRate },
    ]);
  }

  function removeLine(idx: number) {
    setLines((rows) => rows.filter((_, i) => i !== idx));
  }

  const canSubmit =
    mode === "MANUAL"
      ? Boolean(customerId && number && lines.length > 0 && !create.isPending)
      : Boolean(shipmentId && number && !create.isPending);

  async function submit() {
    if (!canSubmit) return;
    try {
      if (mode === "FROM_SHIPMENT") {
        const inv = await apiFetch<{ id: string; number: string }>(
          "/finance/invoices/from-shipment",
          {
            method: "POST",
            body: {
              shipment_id: shipmentId,
              number,
              tax_rate: taxRate,
            },
          },
        );
        toast.success(`Invoice ${inv.number} drafted from shipment.`);
      } else {
        const inv = await create.mutateAsync({
          number,
          customer_id: customerId,
          lines: lines.map((ln) => ({
            qty: ln.qty,
            unit_price: ln.unit_price,
            tax_rate: ln.tax_rate,
            product_variant_id: ln.product_variant_id,
            uom_id: ln.uom_id,
            description: ln.description,
          })),
        });
        toast.success(`Invoice ${inv.number} drafted.`);
      }
      void qc.invalidateQueries({ queryKey: ["finance"] });
      onClose();
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Draft customer invoice"
      primaryLabel={create.isPending ? "Saving…" : "Create draft"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
        <button
          className={`rounded px-3 py-1 ${mode === "MANUAL" ? "bg-brand-600 text-white" : "text-slate-600"}`}
          onClick={() => setMode("MANUAL")}
        >
          Manual lines
        </button>
        <button
          className={`rounded px-3 py-1 ${mode === "FROM_SHIPMENT" ? "bg-brand-600 text-white" : "text-slate-600"}`}
          onClick={() => setMode("FROM_SHIPMENT")}
        >
          From shipment
        </button>
      </div>

      <Field label="Number">
        <Input value={number} onChange={(e) => setNumber(e.target.value)} />
      </Field>

      {mode === "MANUAL" ? (
        <>
          <Field label="Customer">
            <Select
              value={customerId}
              onChange={setCustomerId}
              options={[
                { value: "", label: "— pick a customer —" },
                ...(customers.data ?? []).map((c) => ({
                  value: c.id,
                  label: `${c.code} · ${c.name}`,
                })),
              ]}
            />
          </Field>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-slate-600">Lines</span>
              <button
                onClick={addLine}
                className="text-xs text-brand-600 hover:underline"
                type="button"
              >
                + Add line
              </button>
            </div>
            {lines.map((ln, i) => (
              <div key={i} className="rounded-md border border-slate-200 bg-slate-50 p-2 text-xs">
                <div className="grid grid-cols-12 gap-2">
                  <div className="col-span-5">
                    <span className="block text-slate-500">Variant</span>
                    <Select
                      value={ln.product_variant_id ?? ""}
                      onChange={(v) =>
                        setLine(i, {
                          product_variant_id: v || undefined,
                          uom_id: variants.data?.find((vv) => vv.id === v)?.base_uom_id,
                        })
                      }
                      options={[
                        { value: "", label: "— optional —" },
                        ...(variants.data ?? []).map((v) => ({
                          value: v.id,
                          label: `${v.code} · ${v.name}`,
                        })),
                      ]}
                    />
                  </div>
                  <div className="col-span-2">
                    <span className="block text-slate-500">Qty</span>
                    <Input
                      type="number"
                      step="any"
                      value={ln.qty}
                      onChange={(e) => setLine(i, { qty: e.target.value })}
                    />
                  </div>
                  <div className="col-span-2">
                    <span className="block text-slate-500">UoM</span>
                    <Select
                      value={ln.uom_id ?? ""}
                      onChange={(v) => setLine(i, { uom_id: v || undefined })}
                      options={[
                        { value: "", label: "—" },
                        ...(uoms.data ?? []).map((u) => ({ value: u.id, label: u.code })),
                      ]}
                    />
                  </div>
                  <div className="col-span-2">
                    <span className="block text-slate-500">Price</span>
                    <Input
                      type="number"
                      step="any"
                      value={ln.unit_price}
                      onChange={(e) => setLine(i, { unit_price: e.target.value })}
                    />
                  </div>
                  <div className="col-span-1">
                    <span className="block text-slate-500">Tax%</span>
                    <Input
                      type="number"
                      step="any"
                      value={ln.tax_rate}
                      onChange={(e) => setLine(i, { tax_rate: e.target.value })}
                    />
                  </div>
                </div>
                {lines.length > 1 && (
                  <button
                    onClick={() => removeLine(i)}
                    type="button"
                    className="mt-1 text-[11px] text-rose-600 hover:underline"
                  >
                    Remove
                  </button>
                )}
              </div>
            ))}
          </div>
        </>
      ) : (
        <>
          <Field label="Shipment">
            <Select
              value={shipmentId}
              onChange={setShipmentId}
              options={[
                { value: "", label: "— pick a shipment —" },
                ...shipments
                  .filter((s) => s.status === "SHIPPED" || s.status === "DELIVERED")
                  .map((s) => ({
                    value: s.id,
                    label: `${s.number} · ${s.shipped_date ?? "—"}`,
                  })),
              ]}
            />
          </Field>
          <Field label="Tax rate (% applied to every line)">
            <Input
              type="number"
              step="any"
              value={taxRate}
              onChange={(e) => setTaxRate(e.target.value)}
            />
          </Field>
        </>
      )}

      <div className="rounded-md bg-slate-50 p-2 text-[11px] text-slate-600">
        <div className="flex justify-between">
          <span>Subtotal</span>
          <span className="tabular-nums">{totals.subtotal.toLocaleString()}</span>
        </div>
        <div className="flex justify-between">
          <span>Tax</span>
          <span className="tabular-nums">{totals.tax_total.toLocaleString()}</span>
        </div>
        <div className="mt-1 flex justify-between border-t border-slate-200 pt-1 font-semibold text-slate-900">
          <span>Total</span>
          <span className="tabular-nums">{totals.total.toLocaleString()}</span>
        </div>
      </div>

      <p className="text-[11px] text-slate-500">
        Invoice lands in <code>DRAFT</code>. Click Post on the invoice list to
        emit the journal.
      </p>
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
