/**
 * V2D-MMI · MMI-I — Purchase Orders + Gemini PO OCR.
 *
 * Three things on one page:
 *   1. List of POs by status (DRAFT / CONFIRMED / RECEIVING /
 *      CLOSED / CANCELLED).
 *   2. Drop-zone for uploading a paper PO photo / PDF page —
 *      hits ``/purchasing/po/ocr-scan`` which runs Gemini
 *      Flash-latest vision extraction + supplier / variant
 *      resolution, then returns a proposed PO the operator
 *      reviews + edits in the modal.
 *   3. Review modal — pre-populated with the OCR result; any
 *      "needs" the resolver flagged are highlighted so the
 *      operator must pick them before save. "Save as DRAFT"
 *      hits ``/purchasing/po/from-ocr``.
 */

import { useMemo, useRef, useState } from "react";

import { ApiError } from "@/api/client";
import {
  PoOcrProposed,
  PoOcrProposedLine,
  PoOcrScanResult,
  PoStatus,
  useCreatePoFromOcr,
  usePoOcrScan,
  useProductVariants,
  usePurchaseOrders,
  useSuppliers,
  useUoms,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


const STATUS_TONE: Record<PoStatus, string> = {
  DRAFT: "bg-slate-100 text-slate-700",
  CONFIRMED: "bg-sky-100 text-sky-800",
  RECEIVING: "bg-amber-100 text-amber-800",
  CLOSED: "bg-emerald-100 text-emerald-800",
  CANCELLED: "bg-rose-50 text-rose-700",
};

const STATUSES: (PoStatus | "ALL")[] = [
  "ALL", "DRAFT", "CONFIRMED", "RECEIVING", "CLOSED", "CANCELLED",
];


export function PurchaseOrdersPage() {
  const [filter, setFilter] = useState<PoStatus | "ALL">("ALL");
  const list = usePurchaseOrders();
  const suppliers = useSuppliers();
  const supplierCodeById = useMemo(() => {
    const m = new Map<string, string>();
    suppliers.data?.forEach((s) => m.set(s.id, s.code));
    return m;
  }, [suppliers.data]);

  const [proposal, setProposal] = useState<PoOcrScanResult | null>(null);

  const filtered = useMemo(
    () => (list.data ?? []).filter((p) => filter === "ALL" || p.status === filter),
    [list.data, filter],
  );

  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Purchase orders</h1>
        <p className="text-sm text-slate-500">
          Upload a paper PO photo or PDF — Gemini Flash-latest
          extracts the header + line items; the resolver matches
          supplier / variant / UoM codes against your masters
          (or the MI-1 supplier-part-number table). Review +
          edit + save as <code>DRAFT</code>.
        </p>
      </header>

      <OcrDropZone onScanned={setProposal} />

      <div className="flex flex-wrap gap-2">
        {STATUSES.map((s) => (
          <button
            key={s}
            onClick={() => setFilter(s)}
            className={`rounded-full px-3 py-1 text-xs font-medium transition ${
              filter === s
                ? "bg-slate-900 text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            {s}
          </button>
        ))}
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <Th>Number</Th>
              <Th>Supplier</Th>
              <Th>Currency</Th>
              <Th>Status</Th>
              <Th>Expected</Th>
              <Th align="right">Total</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {filtered.map((po) => (
              <tr key={po.id}>
                <Td className="font-medium">{po.number}</Td>
                <Td>{supplierCodeById.get(po.supplier_id) ?? po.supplier_id.slice(0, 6)}</Td>
                <Td>{po.currency}</Td>
                <Td>
                  <span className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_TONE[po.status]}`}>
                    {po.status}
                  </span>
                </Td>
                <Td>{po.expected_delivery ?? "—"}</Td>
                <Td align="right">{po.total_amount}</Td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-500">
                  No purchase orders in this view.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {proposal && (
        <ReviewModal
          scan={proposal}
          onClose={() => setProposal(null)}
          onSaved={() => setProposal(null)}
        />
      )}
    </section>
  );
}


// ---------------------------------------------------------------------------
// Drop-zone — accepts a file (drag, click-to-pick, or paste).
// ---------------------------------------------------------------------------


function OcrDropZone({ onScanned }: { onScanned: (r: PoOcrScanResult) => void }) {
  const scan = usePoOcrScan();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const toast = useToast();

  async function handleFile(file: File | undefined | null) {
    if (!file) return;
    try {
      const out = await scan.mutateAsync(file);
      onScanned(out);
      toast.success(
        out.needs.length
          ? `Extracted, but ${out.needs.length} field(s) need your input.`
          : "Extracted — review + save as DRAFT.",
      );
    } catch (err) {
      const status = (err as ApiError).status;
      if (status === 503) {
        toast.error("Gemini API key not configured — paste the PO manually for now.");
      } else if (status === 415) {
        toast.error("Unsupported file type. Use PNG / JPEG / WEBP / PDF.");
      } else {
        toast.errorFromApi(err);
      }
    }
  }

  return (
    <div
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        const file = e.dataTransfer.files?.[0];
        void handleFile(file);
      }}
      className={`rounded-lg border-2 border-dashed p-6 text-center transition ${
        dragging
          ? "border-brand-500 bg-brand-50"
          : "border-slate-300 bg-slate-50"
      }`}
    >
      <input
        ref={inputRef}
        type="file"
        accept="image/png,image/jpeg,image/webp,image/heic,application/pdf"
        hidden
        onChange={(e) => void handleFile(e.target.files?.[0])}
      />
      <p className="text-sm text-slate-700">
        <strong>Drop a PO file</strong> or{" "}
        <button
          className="text-brand-600 underline"
          onClick={() => inputRef.current?.click()}
        >
          pick from disk
        </button>
        . Supported: PNG / JPEG / WEBP / PDF.
      </p>
      <p className="mt-1 text-xs text-slate-500">
        {scan.isPending ? "Calling Gemini…" : "Vision-extracted by Gemini-2.5-pro."}
      </p>
    </div>
  );
}


// ---------------------------------------------------------------------------
// Review modal — editable proposed PO body before save.
// ---------------------------------------------------------------------------


function ReviewModal({
  scan,
  onClose,
  onSaved,
}: {
  scan: PoOcrScanResult;
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  const suppliers = useSuppliers();
  const variants = useProductVariants();
  const uoms = useUoms();
  const create = useCreatePoFromOcr();
  const [proposed, setProposed] = useState<PoOcrProposed>(scan.proposed);
  const needs = scan.needs;

  function patch<K extends keyof PoOcrProposed>(k: K, v: PoOcrProposed[K]) {
    setProposed((p) => ({ ...p, [k]: v }));
  }
  function patchLine(idx: number, patchObj: Partial<PoOcrProposedLine>) {
    setProposed((p) => {
      const copy = { ...p, lines: [...p.lines] };
      copy.lines[idx] = { ...copy.lines[idx], ...patchObj };
      return copy;
    });
  }

  async function onSave() {
    if (!proposed.supplier_id) {
      toast.error("Pick a supplier before saving.");
      return;
    }
    const bad = proposed.lines.findIndex(
      (ln) => !ln.product_variant_id || !ln.uom_id || !ln.qty_ordered,
    );
    if (bad !== -1) {
      toast.error(`Line ${bad + 1} is missing variant / UoM / qty.`);
      return;
    }
    try {
      await create.mutateAsync(proposed);
      toast.success(`PO ${proposed.number} saved as DRAFT.`);
      onSaved();
    } catch (err) {
      if ((err as ApiError).status === 422) {
        toast.error((err as ApiError).message);
      } else {
        toast.errorFromApi(err);
      }
    }
  }

  return (
    <Modal
      open
      title={`Review extracted PO · ${proposed.number}`}
      onClose={onClose}
      size="xl"
      primaryLabel={create.isPending ? "Saving…" : "Save as DRAFT"}
      primaryDisabled={create.isPending}
      onPrimary={onSave}
      secondaryLabel="Discard"
    >
      <div className="space-y-3 text-sm">
        {needs.length > 0 && (
          <div className="rounded border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            <strong>Needs your input:</strong> {needs.join(", ")}.
          </div>
        )}

        <div className="grid grid-cols-2 gap-3">
          <Field label="PO number">
            <Input value={proposed.number} onChange={(e) => patch("number", e.target.value)} />
          </Field>
          <Field label="Supplier">
            <select
              className="w-full rounded border border-slate-300 px-2 py-1"
              value={proposed.supplier_id ?? ""}
              onChange={(e) => patch("supplier_id", e.target.value || null)}
            >
              <option value="">
                — {proposed.supplier_name ? `pick (extracted: ${proposed.supplier_name})` : "select"} —
              </option>
              {suppliers.data?.map((s) => (
                <option key={s.id} value={s.id}>{s.code} · {s.name}</option>
              ))}
            </select>
          </Field>
          <Field label="Currency">
            <Input value={proposed.currency} onChange={(e) => patch("currency", e.target.value.toUpperCase())} />
          </Field>
          <Field label="Expected delivery (YYYY-MM-DD)">
            <Input
              value={proposed.expected_delivery ?? ""}
              onChange={(e) => patch("expected_delivery", e.target.value || null)}
            />
          </Field>
        </div>

        <div className="rounded border border-slate-200">
          <table className="min-w-full text-xs">
            <thead className="bg-slate-50 text-slate-500">
              <tr>
                <th className="px-2 py-1 text-left">#</th>
                <th className="px-2 py-1 text-left">Variant</th>
                <th className="px-2 py-1 text-left">UoM</th>
                <th className="px-2 py-1 text-right">Qty</th>
                <th className="px-2 py-1 text-right">Unit price</th>
                <th className="px-2 py-1 text-right">Line total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {proposed.lines.map((ln, i) => (
                <tr key={i}>
                  <td className="px-2 py-1">{ln.sequence}</td>
                  <td className="px-2 py-1">
                    <select
                      className="rounded border border-slate-300 px-1 py-0.5 text-xs"
                      value={ln.product_variant_id ?? ""}
                      onChange={(e) => patchLine(i, { product_variant_id: e.target.value || null })}
                    >
                      <option value="">
                        — {ln.variant_code ?? ln.supplier_part_number ?? "?"} —
                      </option>
                      {variants.data?.map((v) => (
                        <option key={v.id} value={v.id}>{v.code}</option>
                      ))}
                    </select>
                  </td>
                  <td className="px-2 py-1">
                    <select
                      className="rounded border border-slate-300 px-1 py-0.5 text-xs"
                      value={ln.uom_id ?? ""}
                      onChange={(e) => patchLine(i, { uom_id: e.target.value || null })}
                    >
                      <option value="">— {ln.uom_code ?? "?"} —</option>
                      {uoms.data?.map((u) => (
                        <option key={u.id} value={u.id}>{u.code}</option>
                      ))}
                    </select>
                  </td>
                  <td className="px-2 py-1 text-right">
                    <Input
                      className="w-24 text-right"
                      value={ln.qty_ordered ?? ""}
                      onChange={(e) => patchLine(i, { qty_ordered: e.target.value || null })}
                    />
                  </td>
                  <td className="px-2 py-1 text-right">
                    <Input
                      className="w-24 text-right"
                      value={ln.unit_price ?? ""}
                      onChange={(e) => patchLine(i, { unit_price: e.target.value || null })}
                    />
                  </td>
                  <td className="px-2 py-1 text-right">
                    <Input
                      className="w-24 text-right"
                      value={ln.line_total ?? ""}
                      onChange={(e) => patchLine(i, { line_total: e.target.value || null })}
                    />
                  </td>
                </tr>
              ))}
              {proposed.lines.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-2 py-3 text-center text-slate-400">
                    Gemini didn't extract any lines.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {proposed.extracted_total && (
          <p className="text-xs text-slate-500">
            Gemini saw a total of <strong>{proposed.extracted_total}</strong>{" "}
            on the document. Confidence:{" "}
            <strong>{Math.round(scan.confidence * 100)}%</strong>.
          </p>
        )}
      </div>
    </Modal>
  );
}


function Th({ children, align }: { children: React.ReactNode; align?: "right" }) {
  return (
    <th className={`px-4 py-2 text-xs font-medium uppercase tracking-wide text-slate-500 ${
      align === "right" ? "text-right" : "text-left"
    }`}>
      {children}
    </th>
  );
}
function Td({
  children, align, className,
}: { children: React.ReactNode; align?: "right"; className?: string }) {
  return (
    <td className={`px-4 py-2 align-middle ${align === "right" ? "text-right" : ""} ${className ?? ""}`}>
      {children}
    </td>
  );
}
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}
