/**
 * Phase 4c — log a vendor invoice (AP).
 *
 * Two paths share the form:
 *  - **Manual**: pick a supplier, optionally a PO, add lines.
 *  - **OCR upload**: paste / type the raw invoice text → server-side
 *    heuristic extracts a draft body → user confirms.
 *
 * After submit, the backend runs the 3-way match (vs the PO + GRN
 * cumulative qty) and lands the invoice as MATCHED / ON_HOLD /
 * DRAFT (no PO link). The list view shows the badge.
 */

import { useEffect, useMemo, useState } from "react";

import {
  VendorInvoiceLineIn,
  useCreateVendorInvoice,
  useOcrExtractInvoice,
  useSuppliers,
  useUoms,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface Props {
  open: boolean;
  onClose: () => void;
}

function defaultVinvNumber(): string {
  const d = new Date();
  const ymd = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(
    d.getDate(),
  ).padStart(2, "0")}`;
  const suffix = Math.random().toString(36).slice(2, 5).toUpperCase();
  return `VINV-${ymd}-${suffix}`;
}

export function CreateVendorInvoiceModal({ open, onClose }: Props) {
  const toast = useToast();
  const suppliers = useSuppliers();
  const uoms = useUoms();
  const create = useCreateVendorInvoice();
  const ocr = useOcrExtractInvoice();

  const [mode, setMode] = useState<"MANUAL" | "OCR">("MANUAL");
  const [number, setNumber] = useState(defaultVinvNumber);
  const [supplierId, setSupplierId] = useState<string>("");
  const [rawText, setRawText] = useState("");
  const [lines, setLines] = useState<VendorInvoiceLineIn[]>([
    { qty: "1", unit_price: "0", tax_rate: "5" },
  ]);

  useEffect(() => {
    if (!open) return;
    setNumber(defaultVinvNumber());
    setMode("MANUAL");
    setSupplierId("");
    setRawText("");
    setLines([{ qty: "1", unit_price: "0", tax_rate: "5" }]);
  }, [open]);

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

  function setLine(idx: number, patch: Partial<VendorInvoiceLineIn>) {
    setLines((rows) => rows.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  }
  function addLine() {
    setLines((rows) => [...rows, { qty: "1", unit_price: "0", tax_rate: "5" }]);
  }
  function removeLine(idx: number) {
    setLines((rows) => rows.filter((_, i) => i !== idx));
  }

  async function runOcr() {
    if (!rawText.trim()) return;
    try {
      const out = await ocr.mutateAsync({ raw_text: rawText });
      if (out.number) setNumber(out.number);
      if (out.lines && out.lines.length > 0) {
        setLines(
          out.lines.map((ln, i) => ({
            sequence: i + 1,
            description: ln.description,
            qty: ln.qty,
            unit_price: ln.unit_price,
            tax_rate: ln.tax_rate,
          })),
        );
      }
      setMode("MANUAL");
      toast.success(
        `OCR extracted ${out.lines.length} line(s) at ${(Number(out.confidence) * 100).toFixed(0)}% confidence — review and save.`,
      );
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  const canSubmit = Boolean(
    number && supplierId && lines.length > 0 && !create.isPending,
  );

  async function submit() {
    if (!canSubmit) return;
    try {
      const inv = await create.mutateAsync({
        number,
        supplier_id: supplierId,
        lines: lines.map((ln) => ({
          qty: ln.qty,
          unit_price: ln.unit_price,
          tax_rate: ln.tax_rate,
          uom_id: ln.uom_id,
          description: ln.description,
          po_line_id: ln.po_line_id,
        })),
      });
      toast.success(
        `Vendor invoice ${inv.number} drafted (${inv.status}).`,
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
      title="Log vendor invoice"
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
          className={`rounded px-3 py-1 ${mode === "OCR" ? "bg-brand-600 text-white" : "text-slate-600"}`}
          onClick={() => setMode("OCR")}
        >
          OCR upload
        </button>
      </div>

      <Field label="Number">
        <Input value={number} onChange={(e) => setNumber(e.target.value)} />
      </Field>
      <Field label="Supplier">
        <Select
          value={supplierId}
          onChange={setSupplierId}
          options={[
            { value: "", label: "— pick a supplier —" },
            ...(suppliers.data ?? []).map((s) => ({
              value: s.id,
              label: `${s.code} · ${s.name}`,
            })),
          ]}
        />
      </Field>

      {mode === "OCR" && (
        <div className="space-y-2">
          <Field label="Paste invoice text (or scanned OCR text)">
            <textarea
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              rows={6}
              className="block w-full rounded-md border border-slate-300 bg-white p-2 text-sm font-mono"
              placeholder="PINV-9912\n100 m fabric @ 120\nTotal Rs 12000"
            />
          </Field>
          <button
            type="button"
            onClick={runOcr}
            disabled={!rawText.trim() || ocr.isPending}
            className="w-full rounded-md border border-brand-300 bg-brand-50 px-3 py-2 text-xs font-medium text-brand-700 hover:bg-brand-100 disabled:opacity-50"
          >
            {ocr.isPending ? "Extracting…" : "Extract lines via OCR"}
          </button>
          <p className="text-[11px] text-slate-500">
            v1 ships a heuristic OCR (50% confidence). Phase 4i swaps in a
            real document-AI adapter (BYO key). Extracted lines populate the
            Manual tab for review.
          </p>
        </div>
      )}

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
                <span className="block text-slate-500">Description</span>
                <Input
                  value={ln.description ?? ""}
                  onChange={(e) => setLine(i, { description: e.target.value })}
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
        On save, the 3-way match runs against the PO + GRN. Lines without
        a PO link skip the check; the invoice lands in <code>DRAFT</code>
        (or <code>ON_HOLD</code> if any line fails tolerance). Click{" "}
        <strong>Post</strong> on the row to emit the journal.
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
