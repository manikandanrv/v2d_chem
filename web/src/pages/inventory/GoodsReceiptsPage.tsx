/**
 * V2D-MMI · MMI-GRN — Goods Receipts (GRN) + per-line QA approve.
 *
 * Two-pane page:
 *
 *   · Left: GRN list grouped by status. Click a row to drill in.
 *   · Right (drawer): the selected GRN's lines, each with an
 *     `Approve` / `Reject` action that opens a modal.
 *
 * QA Approve modal:
 *   - Pick destination store_location_id.
 *   - Operator-supplied batch_code, shade, manufacture / expiry
 *     dates, optional unit_cost (opens the FIFO valuation layer).
 *   - Add one row per physical package (HU) — package_type
 *     (CONE / ROLL / BAG / …), quantity, UoM, optional QR.
 *   - "Approve" → ``POST /grns/{id}/lines/{line}/qa-approve``;
 *     RECEIPT inventory_txn is written + balance updated.
 *   - "Reject" → same endpoint with ``reject_reason``; no
 *     inventory is created.
 *
 * Once every line on the GRN is terminal (ACCEPTED or REJECTED)
 * the GRN flips to POSTED automatically, the linked PO (if any)
 * advances to RECEIVING, and the gate entry closes.
 */

import { useMemo, useState } from "react";

import {
  GrnDocumentKind,
  GrnIn,
  GrnLineIn,
  GrnLineItemStatus,
  GrnLineOut,
  GrnOcrProposed,
  GrnOcrScanResult,
  GrnOut,
  GrnStatus,
  QaApproveBody,
  QaApproveUnit,
  useCreateGrn,
  useCreateGrnFromOcr,
  useCreateGrnLine,
  useDeleteGrnLine,
  useGateEntries,
  useGrnDocuments,
  useGrnLines,
  useGrnOcrScan,
  useGrns,
  useLocations,
  usePatchGrnLine,
  useProductVariants,
  usePurchaseOrders,
  useQaApproveLine,
  useSuppliers,
  useUoms,
  useUploadGrnDocument,
} from "@/api/queries";
import { ApiError } from "@/api/client";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


const GRN_TONE: Record<GrnStatus, string> = {
  DRAFT: "bg-slate-100 text-slate-700",
  POSTED: "bg-emerald-100 text-emerald-800",
  CANCELLED: "bg-rose-50 text-rose-700",
};

const LINE_TONE: Record<GrnLineItemStatus, string> = {
  PENDING: "bg-slate-100 text-slate-700",
  ACCEPTED: "bg-emerald-100 text-emerald-800",
  REJECTED: "bg-rose-50 text-rose-700",
};


export function GoodsReceiptsPage() {
  const grns = useGrns();
  const lines = useGrnLines();
  const suppliers = useSuppliers();
  const [selected, setSelected] = useState<GrnOut | null>(null);
  const [creating, setCreating] = useState(false);
  const [addLineFor, setAddLineFor] = useState<GrnOut | null>(null);
  const [qaTarget, setQaTarget] = useState<{ grn: GrnOut; line: GrnLineOut } | null>(null);
  const [editTarget, setEditTarget] = useState<{ grn: GrnOut; line: GrnLineOut } | null>(null);
  const [ocrReview, setOcrReview] = useState<{
    grn: GrnOut;
    scan: GrnOcrScanResult;
  } | null>(null);

  const supplierCode = useMemo(() => {
    const m = new Map<string, string>();
    suppliers.data?.forEach((s) => m.set(s.id, s.code));
    return m;
  }, [suppliers.data]);

  const linesForSelected = useMemo(
    () => (lines.data ?? []).filter((l) => l.grn_id === selected?.id),
    [lines.data, selected],
  );

  return (
    <section className="space-y-4">
      <header className="flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Goods receipts</h1>
          <p className="text-sm text-slate-500">
            Per-line QA approve materialises a Lot + handling
            units + RECEIPT inventory transaction (FIFO layer
            opens). When every line is terminal the GRN flips
            to POSTED automatically.
          </p>
        </div>
        <button
          onClick={() => setCreating(true)}
          className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700"
        >
          + GRN
        </button>
      </header>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr,1.4fr]">
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <Th>Number</Th>
                <Th>Supplier</Th>
                <Th>DC / Invoice</Th>
                <Th>Status</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(grns.data ?? []).map((g) => {
                const isSel = selected?.id === g.id;
                return (
                  <tr
                    key={g.id}
                    onClick={() => setSelected(g)}
                    className={`cursor-pointer ${
                      isSel ? "bg-brand-50" : "hover:bg-slate-50"
                    }`}
                  >
                    <Td className="font-medium">{g.number}</Td>
                    <Td>{supplierCode.get(g.supplier_id) ?? g.supplier_id.slice(0, 6)}</Td>
                    <Td>{g.dc_invoice_no ?? "—"}</Td>
                    <Td>
                      <span className={`rounded px-2 py-0.5 text-xs font-medium ${GRN_TONE[g.status]}`}>
                        {g.status}
                      </span>
                    </Td>
                  </tr>
                );
              })}
              {(grns.data?.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={4} className="px-4 py-6 text-center text-slate-500">
                    No goods receipts yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
          {selected ? (
            <div>
              <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-2">
                <div className="text-sm">
                  <strong>{selected.number}</strong>
                  <span className="ml-2 text-xs text-slate-500">
                    {selected.purchase_order_id ? "PO-bound" : "Direct (no PO)"}
                  </span>
                </div>
                {selected.status === "DRAFT" && (
                  <button
                    onClick={() => setAddLineFor(selected)}
                    className="rounded bg-slate-700 px-2 py-1 text-xs font-medium text-white hover:bg-slate-800"
                  >
                    + Line
                  </button>
                )}
              </div>
              {selected.status === "DRAFT" && (
                <DocsPanel
                  grn={selected}
                  onScanComplete={(scan) => setOcrReview({ grn: selected, scan })}
                />
              )}
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <Th>#</Th>
                    <Th>Description</Th>
                    <Th align="right">Qty</Th>
                    <Th>Status</Th>
                    <Th align="right">Action</Th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {linesForSelected.map((ln) => (
                    <tr key={ln.id}>
                      <Td>{ln.sequence}</Td>
                      <Td>{ln.description ?? ln.product_variant_id.slice(0, 8)}</Td>
                      <Td align="right">{ln.qty_primary}</Td>
                      <Td>
                        <span className={`rounded px-2 py-0.5 text-xs font-medium ${LINE_TONE[ln.item_status]}`}>
                          {ln.item_status}
                        </span>
                      </Td>
                      <Td align="right">
                        {ln.item_status === "PENDING" && selected.status === "DRAFT" && (
                          <div className="flex justify-end gap-1">
                            <button
                              onClick={() => setEditTarget({ grn: selected, line: ln })}
                              className="rounded bg-slate-100 px-2 py-1 text-xs text-slate-700 hover:bg-slate-200"
                              title="Edit line"
                            >
                              Edit
                            </button>
                            <button
                              onClick={() => setQaTarget({ grn: selected, line: ln })}
                              className="rounded bg-sky-600 px-2 py-1 text-xs font-medium text-white hover:bg-sky-700"
                            >
                              QA approve
                            </button>
                          </div>
                        )}
                      </Td>
                    </tr>
                  ))}
                  {linesForSelected.length === 0 && (
                    <tr>
                      <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                        No lines on this GRN.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="p-6 text-center text-sm text-slate-500">
              Select a GRN on the left to see its lines.
            </p>
          )}
        </div>
      </div>

      {creating && (
        <CreateGrnModal
          onClose={() => setCreating(false)}
          onSaved={(g) => { setCreating(false); setSelected(g); }}
        />
      )}
      {addLineFor && (
        <AddLineModal
          grn={addLineFor}
          onClose={() => setAddLineFor(null)}
        />
      )}
      {qaTarget && (
        <QaApproveModal
          target={qaTarget}
          onClose={() => setQaTarget(null)}
        />
      )}
      {editTarget && (
        <EditLineModal
          target={editTarget}
          onClose={() => setEditTarget(null)}
        />
      )}
      {ocrReview && (
        <OcrReviewModal
          grn={ocrReview.grn}
          scan={ocrReview.scan}
          onClose={() => setOcrReview(null)}
        />
      )}
    </section>
  );
}


// ---------------------------------------------------------------------------
// DocsPanel — upload + Gemini OCR drop-zone (MMI-GRN-OCR)
// ---------------------------------------------------------------------------


function DocsPanel({
  grn, onScanComplete,
}: {
  grn: GrnOut;
  onScanComplete: (s: GrnOcrScanResult) => void;
}) {
  const toast = useToast();
  const docs = useGrnDocuments(grn.id);
  const upload = useUploadGrnDocument(grn.id);
  const scan = useGrnOcrScan();
  const [kind, setKind] = useState<GrnDocumentKind>("INVOICE");

  async function onFile(file: File | null | undefined, withOcr: boolean) {
    if (!file) return;
    try {
      if (withOcr) {
        const r = await scan.mutateAsync({
          file, kind, gateEntryId: grn.gate_entry_id ?? null,
        });
        toast.success(
          r.needs.length
            ? `OCR done; ${r.needs.length} field(s) need your input before save.`
            : "OCR done — review extracted lines and save.",
        );
        onScanComplete(r);
      } else {
        await upload.mutateAsync({ file, kind });
        toast.success("Uploaded.");
      }
    } catch (err) {
      const status = (err as ApiError).status;
      if (status === 503) {
        toast.error("Gemini API key not configured — upload still saved, OCR skipped.");
      } else if (status === 415) {
        toast.error("Unsupported file type. Use PNG / JPEG / WEBP / PDF.");
      } else {
        toast.errorFromApi(err);
      }
    }
  }

  return (
    <div className="border-b border-slate-200 bg-slate-50/60 px-4 py-3 text-xs">
      <div className="mb-2 flex items-center gap-3">
        <label className="font-medium text-slate-600">Document kind:</label>
        <select
          className="rounded border border-slate-300 px-1 py-0.5"
          value={kind}
          onChange={(e) => setKind(e.target.value as GrnDocumentKind)}
        >
          {(
            ["INVOICE", "PACKING_LIST", "DELIVERY_CHALLAN", "TEST_CERTIFICATE", "OTHER"] as const
          ).map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
        <label className="ml-auto cursor-pointer rounded bg-slate-200 px-2 py-1 hover:bg-slate-300">
          Upload only
          <input
            type="file" hidden
            accept="image/png,image/jpeg,image/webp,image/heic,application/pdf"
            onChange={(e) => void onFile(e.target.files?.[0], false)}
          />
        </label>
        <label className="cursor-pointer rounded bg-brand-600 px-2 py-1 text-white hover:bg-brand-700">
          {scan.isPending ? "Scanning…" : "Upload + OCR"}
          <input
            type="file" hidden
            accept="image/png,image/jpeg,image/webp,image/heic,application/pdf"
            onChange={(e) => void onFile(e.target.files?.[0], true)}
          />
        </label>
      </div>
      {(docs.data?.length ?? 0) > 0 ? (
        <ul className="space-y-0.5">
          {docs.data?.map((d) => (
            <li key={d.id} className="flex items-center justify-between">
              <a
                href={d.url}
                target="_blank"
                rel="noreferrer"
                className="text-brand-700 hover:underline"
              >
                {d.file_name}
              </a>
              <span className="text-slate-500">
                {d.kind} · {Math.round(d.size_bytes / 1024)} KB · OCR {d.ocr_status}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-slate-500">
          No documents yet. Upload the supplier's invoice or packing list;
          'Upload + OCR' runs Gemini Vision and proposes line items.
        </p>
      )}
    </div>
  );
}


// ---------------------------------------------------------------------------
// EditLineModal — patch a PENDING GRN line in place
// ---------------------------------------------------------------------------


function EditLineModal({
  target, onClose,
}: { target: { grn: GrnOut; line: GrnLineOut }; onClose: () => void }) {
  const { line } = target;
  const toast = useToast();
  const variants = useProductVariants();
  const uoms = useUoms();
  const patch = usePatchGrnLine();
  const del = useDeleteGrnLine();
  const [body, setBody] = useState({
    product_variant_id: line.product_variant_id,
    qty_primary: line.qty_primary,
    primary_uom_id: line.primary_uom_id,
    description: line.description ?? "",
    supplier_batch: line.supplier_batch ?? "",
    shade: line.shade ?? "",
  });

  async function onSave() {
    try {
      await patch.mutateAsync({
        lineId: line.id,
        patch: {
          product_variant_id: body.product_variant_id,
          qty_primary: body.qty_primary,
          primary_uom_id: body.primary_uom_id,
          description: body.description || null,
          supplier_batch: body.supplier_batch || null,
          shade: body.shade || null,
        },
      });
      toast.success("Line updated.");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function onDelete() {
    try {
      await del.mutateAsync(line.id);
      toast.success("Line deleted.");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title={`Edit line ${line.sequence}`}
      onClose={onClose}
      size="lg"
      primaryLabel={patch.isPending ? "Saving…" : "Save"}
      primaryDisabled={patch.isPending}
      onPrimary={onSave}
      secondaryLabel="Cancel"
    >
      <div className="grid grid-cols-2 gap-3 text-sm">
        <Field label="Variant">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.product_variant_id}
            onChange={(e) => setBody((b) => ({ ...b, product_variant_id: e.target.value }))}
          >
            {variants.data?.map((v) => (
              <option key={v.id} value={v.id}>{v.code}</option>
            ))}
          </select>
        </Field>
        <Field label="Primary UoM">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.primary_uom_id}
            onChange={(e) => setBody((b) => ({ ...b, primary_uom_id: e.target.value }))}
          >
            {uoms.data?.map((u) => (
              <option key={u.id} value={u.id}>{u.code}</option>
            ))}
          </select>
        </Field>
        <Field label="Qty (primary)">
          <Input
            value={body.qty_primary}
            onChange={(e) => setBody((b) => ({ ...b, qty_primary: e.target.value }))}
          />
        </Field>
        <Field label="Description">
          <Input
            value={body.description}
            onChange={(e) => setBody((b) => ({ ...b, description: e.target.value }))}
          />
        </Field>
        <Field label="Supplier batch">
          <Input
            value={body.supplier_batch}
            onChange={(e) => setBody((b) => ({ ...b, supplier_batch: e.target.value }))}
          />
        </Field>
        <Field label="Shade">
          <Input
            value={body.shade}
            onChange={(e) => setBody((b) => ({ ...b, shade: e.target.value }))}
          />
        </Field>
      </div>
      <div className="mt-4 border-t border-slate-200 pt-3">
        <button
          onClick={onDelete}
          disabled={del.isPending}
          className="text-xs text-rose-600 hover:underline disabled:opacity-50"
        >
          Delete this line
        </button>
      </div>
    </Modal>
  );
}


// ---------------------------------------------------------------------------
// OcrReviewModal — review Gemini's proposed lines, edit, and persist
// the (possibly updated) body via /grn/from-ocr.
//
// We intentionally re-create the GRN from the proposed body rather
// than patch the open one — that way the operator can review +
// commit OCR-extracted lines in one shot. The original DRAFT GRN
// is left for the operator to discard (cancel) if duplicated.
// ---------------------------------------------------------------------------


function OcrReviewModal({
  grn, scan, onClose,
}: {
  grn: GrnOut;
  scan: GrnOcrScanResult;
  onClose: () => void;
}) {
  const toast = useToast();
  const variants = useProductVariants();
  const uoms = useUoms();
  const create = useCreateGrnFromOcr();
  const [proposed, setProposed] = useState<GrnOcrProposed>({
    ...scan.proposed,
    // Default to the open GRN's receiving location so the operator
    // doesn't have to re-pick it.
    received_at_location_id: grn.received_at_location_id,
    supplier_id: grn.supplier_id,
  });

  function patchLine(idx: number, p: Partial<GrnOcrProposed["lines"][number]>) {
    setProposed((b) => {
      const lines = [...b.lines];
      lines[idx] = { ...lines[idx], ...p };
      return { ...b, lines };
    });
  }

  async function onSave() {
    if (!proposed.supplier_id) {
      toast.error("Pick a supplier before saving.");
      return;
    }
    const bad = proposed.lines.findIndex(
      (ln) => !ln.product_variant_id || !ln.uom_id || !ln.qty,
    );
    if (bad !== -1) {
      toast.error(`Line ${bad + 1} needs variant + UoM + qty before save.`);
      return;
    }
    try {
      const newGrn = await create.mutateAsync({
        proposed,
        gate_entry_id: grn.gate_entry_id,
        source_document_id: scan.document_id,
      });
      toast.success(
        `GRN ${newGrn.number} drafted from OCR. ` +
        `(You may want to cancel the empty GRN ${grn.number} if it was a placeholder.)`,
      );
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title={`Review extracted GRN · ${scan.proposed.dc_invoice_no ?? "(no DC #)"}`}
      onClose={onClose}
      size="xl"
      primaryLabel={create.isPending ? "Saving…" : "Save as DRAFT GRN"}
      primaryDisabled={create.isPending}
      onPrimary={onSave}
      secondaryLabel="Discard"
    >
      <div className="space-y-3 text-sm">
        {scan.needs.length > 0 && (
          <div className="rounded border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            <strong>Needs your input:</strong> {scan.needs.join(", ")}.
            Confidence: {Math.round(scan.confidence * 100)}%.
          </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <Field label="DC / Invoice no">
            <Input
              value={proposed.dc_invoice_no ?? ""}
              onChange={(e) => setProposed((b) => ({ ...b, dc_invoice_no: e.target.value || null }))}
            />
          </Field>
          <Field label="Invoice date">
            <Input
              type="date"
              value={proposed.invoice_date ?? ""}
              onChange={(e) => setProposed((b) => ({ ...b, invoice_date: e.target.value || null }))}
            />
          </Field>
        </div>

        <div className="rounded border border-slate-200">
          <table className="min-w-full text-xs">
            <thead className="bg-slate-50 text-slate-500">
              <tr>
                <th className="px-2 py-1 text-left">#</th>
                <th className="px-2 py-1 text-left">Item (Items master)</th>
                <th className="px-2 py-1 text-left">Description / Supplier part</th>
                <th className="px-2 py-1 text-right">Qty</th>
                <th className="px-2 py-1 text-left">UoM</th>
                <th className="px-2 py-1 text-right">Unit price</th>
                <th className="px-2 py-1 text-right">Line total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {proposed.lines.map((ln, i) => (
                <tr key={i} className={!ln.product_variant_id || !ln.uom_id ? "bg-amber-50" : ""}>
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
                    <div className="text-xs">
                      {ln.description ?? "—"}
                      {ln.supplier_part_number && (
                        <span className="ml-2 rounded bg-slate-100 px-1 text-slate-500">
                          {ln.supplier_part_number}
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-2 py-1 text-right">
                    <Input
                      className="w-20 text-right"
                      value={ln.qty ?? ""}
                      onChange={(e) => patchLine(i, { qty: e.target.value || null })}
                    />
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
                      className="w-20 text-right"
                      value={ln.unit_price ?? ""}
                      onChange={(e) => patchLine(i, { unit_price: e.target.value || null })}
                    />
                  </td>
                  <td className="px-2 py-1 text-right">{ln.line_total ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <p className="text-xs text-slate-500">
          Rows highlighted in amber haven't auto-resolved to your Items
          master yet — pick the matching item / UoM before saving.
        </p>
      </div>
    </Modal>
  );
}


// ---------------------------------------------------------------------------
// Create-GRN modal
// ---------------------------------------------------------------------------


function CreateGrnModal({
  onClose, onSaved,
}: { onClose: () => void; onSaved: (g: GrnOut) => void }) {
  const toast = useToast();
  const create = useCreateGrn();
  const suppliers = useSuppliers();
  const pos = usePurchaseOrders();
  const locs = useLocations();
  const gates = useGateEntries();
  const [body, setBody] = useState<GrnIn>({
    number: "",
    supplier_id: "",
    received_at_location_id: "",
    purchase_order_id: null,
    gate_entry_id: null,
    dc_invoice_no: null,
    invoice_date: null,
  });

  function set<K extends keyof GrnIn>(k: K, v: GrnIn[K]) {
    setBody((b) => ({ ...b, [k]: v }));
  }

  async function onSave() {
    if (!body.number.trim() || !body.supplier_id || !body.received_at_location_id) {
      toast.error("Number, supplier and receiving location are required.");
      return;
    }
    try {
      const g = await create.mutateAsync(body);
      toast.success(`GRN ${g.number} created.`);
      onSaved(g);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open title="New goods receipt"
      onClose={onClose}
      size="lg"
      primaryLabel={create.isPending ? "Saving…" : "Save"}
      primaryDisabled={create.isPending}
      onPrimary={onSave}
      secondaryLabel="Cancel"
    >
      <div className="grid grid-cols-2 gap-3 text-sm">
        <Field label="Number">
          <Input value={body.number} onChange={(e) => set("number", e.target.value)} />
        </Field>
        <Field label="Supplier">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.supplier_id}
            onChange={(e) => set("supplier_id", e.target.value)}
          >
            <option value="">—</option>
            {suppliers.data?.map((s) => (
              <option key={s.id} value={s.id}>{s.code} · {s.name}</option>
            ))}
          </select>
        </Field>
        <Field label="Receiving store">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.received_at_location_id}
            onChange={(e) => set("received_at_location_id", e.target.value)}
          >
            <option value="">—</option>
            {locs.data?.map((l) => (
              <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
            ))}
          </select>
        </Field>
        <Field label="Purchase order (optional)">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.purchase_order_id ?? ""}
            onChange={(e) => set("purchase_order_id", e.target.value || null)}
          >
            <option value="">— direct receipt —</option>
            {pos.data?.map((p) => (
              <option key={p.id} value={p.id}>{p.number}</option>
            ))}
          </select>
        </Field>
        <Field label="Gate entry (optional)">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.gate_entry_id ?? ""}
            onChange={(e) => set("gate_entry_id", e.target.value || null)}
          >
            <option value="">—</option>
            {gates.data?.filter((g) => g.status === "ACKNOWLEDGED" || g.status === "NEW").map((g) => (
              <option key={g.id} value={g.id}>{g.number} · {g.status}</option>
            ))}
          </select>
        </Field>
        <Field label="DC / Invoice no">
          <Input
            value={body.dc_invoice_no ?? ""}
            onChange={(e) => set("dc_invoice_no", e.target.value || null)}
          />
        </Field>
        <Field label="Invoice date">
          <Input
            type="date"
            value={body.invoice_date ?? ""}
            onChange={(e) => set("invoice_date", e.target.value || null)}
          />
        </Field>
      </div>
    </Modal>
  );
}


// ---------------------------------------------------------------------------
// Add-line modal
// ---------------------------------------------------------------------------


function AddLineModal({
  grn, onClose,
}: { grn: GrnOut; onClose: () => void }) {
  const toast = useToast();
  const variants = useProductVariants();
  const uoms = useUoms();
  const create = useCreateGrnLine();
  const lines = useGrnLines();
  const nextSeq = useMemo(() => {
    const existing = (lines.data ?? []).filter((l) => l.grn_id === grn.id);
    return (Math.max(0, ...existing.map((l) => l.sequence)) + 1) || 1;
  }, [lines.data, grn.id]);

  const [body, setBody] = useState<GrnLineIn>({
    grn_id: grn.id,
    sequence: nextSeq,
    product_variant_id: "",
    qty_primary: "",
    primary_uom_id: "",
    description: null,
  });

  function set<K extends keyof GrnLineIn>(k: K, v: GrnLineIn[K]) {
    setBody((b) => ({ ...b, [k]: v }));
  }

  async function onSave() {
    if (!body.product_variant_id || !body.qty_primary || !body.primary_uom_id) {
      toast.error("Variant, qty and UoM are required.");
      return;
    }
    try {
      await create.mutateAsync(body);
      toast.success("Line added.");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open title={`Add line · GRN ${grn.number}`}
      onClose={onClose}
      size="md"
      primaryLabel={create.isPending ? "Saving…" : "Add"}
      primaryDisabled={create.isPending}
      onPrimary={onSave}
      secondaryLabel="Cancel"
    >
      <div className="grid grid-cols-2 gap-3 text-sm">
        <Field label="Sequence">
          <Input
            type="number"
            value={body.sequence}
            onChange={(e) => set("sequence", Number(e.target.value))}
          />
        </Field>
        <Field label="Variant">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.product_variant_id}
            onChange={(e) => set("product_variant_id", e.target.value)}
          >
            <option value="">—</option>
            {variants.data?.map((v) => (
              <option key={v.id} value={v.id}>{v.code}</option>
            ))}
          </select>
        </Field>
        <Field label="Qty (primary)">
          <Input value={body.qty_primary} onChange={(e) => set("qty_primary", e.target.value)} />
        </Field>
        <Field label="Primary UoM">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.primary_uom_id}
            onChange={(e) => set("primary_uom_id", e.target.value)}
          >
            <option value="">—</option>
            {uoms.data?.map((u) => (
              <option key={u.id} value={u.id}>{u.code}</option>
            ))}
          </select>
        </Field>
        <Field label="Description (supplier label)">
          <Input
            value={body.description ?? ""}
            onChange={(e) => set("description", e.target.value || null)}
          />
        </Field>
      </div>
    </Modal>
  );
}


// ---------------------------------------------------------------------------
// QA-approve modal
// ---------------------------------------------------------------------------


type QaTab = "approve" | "reject";


function QaApproveModal({
  target, onClose,
}: { target: { grn: GrnOut; line: GrnLineOut }; onClose: () => void }) {
  const { grn, line } = target;
  const toast = useToast();
  const approve = useQaApproveLine();
  const locs = useLocations();
  const [tab, setTab] = useState<QaTab>("approve");
  const [body, setBody] = useState<QaApproveBody>({
    store_location_id: grn.received_at_location_id,
    batch_code: "",
    shade: null,
    manufacture_date: null,
    expiry_date: null,
    unit_cost: null,
    currency_code: null,
    units: [{ package_type: "CONE", quantity: line.qty_primary, uom_code: "KG" }],
    reject_reason: null,
  });

  function set<K extends keyof QaApproveBody>(k: K, v: QaApproveBody[K]) {
    setBody((b) => ({ ...b, [k]: v }));
  }
  function patchUnit(idx: number, p: Partial<QaApproveUnit>) {
    setBody((b) => {
      const units = [...(b.units ?? [])];
      units[idx] = { ...units[idx], ...p };
      return { ...b, units };
    });
  }
  function addUnit() {
    setBody((b) => ({
      ...b,
      units: [...(b.units ?? []), { package_type: "CONE", quantity: "", uom_code: "KG" }],
    }));
  }
  function removeUnit(idx: number) {
    setBody((b) => ({ ...b, units: (b.units ?? []).filter((_, i) => i !== idx) }));
  }

  async function onSubmit() {
    if (tab === "reject" && !body.reject_reason?.trim()) {
      toast.error("Enter a reject reason.");
      return;
    }
    if (tab === "approve") {
      if (!body.store_location_id) {
        toast.error("Pick a destination store.");
        return;
      }
      if (!(body.units ?? []).length || (body.units ?? []).some((u) => !u.quantity)) {
        toast.error("Add at least one package with a quantity.");
        return;
      }
    }
    const payload: QaApproveBody = tab === "reject"
      ? {
        store_location_id: body.store_location_id,
        reject_reason: body.reject_reason,
        units: [],
      }
      : { ...body, reject_reason: null };
    try {
      const r = await approve.mutateAsync({
        grnId: grn.id, lineId: line.id, body: payload,
      });
      toast.success(
        r.item_status === "ACCEPTED"
          ? `Accepted ${r.handling_unit_ids.length} package(s). GRN now ${r.grn_status_after}.`
          : `Line rejected. GRN now ${r.grn_status_after}.`,
      );
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title={`QA · GRN ${grn.number} · line ${line.sequence}`}
      onClose={onClose}
      size="xl"
      primaryLabel={
        approve.isPending ? "Submitting…" : tab === "approve" ? "Approve & post" : "Reject"
      }
      primaryDisabled={approve.isPending}
      onPrimary={onSubmit}
      secondaryLabel="Cancel"
    >
      <div className="space-y-3 text-sm">
        <div className="flex gap-2 border-b border-slate-200">
          <TabButton active={tab === "approve"} onClick={() => setTab("approve")}>
            Approve
          </TabButton>
          <TabButton active={tab === "reject"} onClick={() => setTab("reject")}>
            Reject
          </TabButton>
        </div>

        {tab === "approve" ? (
          <>
            <div className="grid grid-cols-3 gap-3">
              <Field label="Destination store">
                <select
                  className="w-full rounded border border-slate-300 px-2 py-1"
                  value={body.store_location_id}
                  onChange={(e) => set("store_location_id", e.target.value)}
                >
                  <option value="">—</option>
                  {locs.data?.map((l) => (
                    <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
                  ))}
                </select>
              </Field>
              <Field label="Batch code">
                <Input
                  value={body.batch_code ?? ""}
                  onChange={(e) => set("batch_code", e.target.value || null)}
                />
              </Field>
              <Field label="Shade (optional)">
                <Input
                  value={body.shade ?? ""}
                  onChange={(e) => set("shade", e.target.value || null)}
                />
              </Field>
              <Field label="Mfg date">
                <Input
                  type="date"
                  value={body.manufacture_date ?? ""}
                  onChange={(e) => set("manufacture_date", e.target.value || null)}
                />
              </Field>
              <Field label="Expiry date">
                <Input
                  type="date"
                  value={body.expiry_date ?? ""}
                  onChange={(e) => set("expiry_date", e.target.value || null)}
                />
              </Field>
              <Field label="Unit cost (opens FIFO layer)">
                <Input
                  value={body.unit_cost ?? ""}
                  onChange={(e) => set("unit_cost", e.target.value || null)}
                />
              </Field>
            </div>

            <div className="rounded border border-slate-200">
              <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-600">
                Packages (handling units)
                <button
                  onClick={addUnit}
                  className="text-brand-700 underline"
                >
                  + add
                </button>
              </div>
              <table className="min-w-full text-xs">
                <thead className="bg-slate-50 text-slate-500">
                  <tr>
                    <th className="px-2 py-1 text-left">Type</th>
                    <th className="px-2 py-1 text-right">Qty</th>
                    <th className="px-2 py-1 text-left">UoM</th>
                    <th className="px-2 py-1 text-left">Supplier ref</th>
                    <th className="px-2 py-1 text-left">QR code</th>
                    <th className="px-2 py-1"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(body.units ?? []).map((u, i) => (
                    <tr key={i}>
                      <td className="px-2 py-1">
                        <select
                          className="rounded border border-slate-300 px-1 py-0.5"
                          value={u.package_type}
                          onChange={(e) => patchUnit(i, { package_type: e.target.value })}
                        >
                          {["CONE", "ROLL", "BAG", "CARTON", "BUNDLE", "BEAM", "DRUM", "PALLET"].map(
                            (t) => <option key={t} value={t}>{t}</option>,
                          )}
                        </select>
                      </td>
                      <td className="px-2 py-1 text-right">
                        <Input
                          className="w-20 text-right"
                          value={u.quantity}
                          onChange={(e) => patchUnit(i, { quantity: e.target.value })}
                        />
                      </td>
                      <td className="px-2 py-1">
                        <Input
                          className="w-16"
                          value={u.uom_code}
                          onChange={(e) => patchUnit(i, { uom_code: e.target.value.toUpperCase() })}
                        />
                      </td>
                      <td className="px-2 py-1">
                        <Input
                          className="w-32"
                          value={u.supplier_reference_code ?? ""}
                          onChange={(e) => patchUnit(i, { supplier_reference_code: e.target.value || null })}
                        />
                      </td>
                      <td className="px-2 py-1">
                        <Input
                          className="w-28"
                          value={u.qr_code ?? ""}
                          onChange={(e) => patchUnit(i, { qr_code: e.target.value || null })}
                        />
                      </td>
                      <td className="px-2 py-1">
                        <button
                          onClick={() => removeUnit(i)}
                          className="text-xs text-rose-600 hover:underline"
                        >
                          ×
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <p className="text-xs text-slate-500">
              Sum of package qty must equal the supplier-delivered
              quantity; FIFO valuation opens at the unit_cost
              entered above (or carry-over from the PO if blank).
            </p>
          </>
        ) : (
          <Field label="Reject reason">
            <textarea
              className="w-full rounded border border-slate-300 px-2 py-1 text-sm"
              rows={3}
              value={body.reject_reason ?? ""}
              onChange={(e) => set("reject_reason", e.target.value)}
            />
          </Field>
        )}
      </div>
    </Modal>
  );
}


// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------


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
function TabButton({
  active, onClick, children,
}: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={`px-3 py-1.5 text-sm font-medium ${
        active
          ? "border-b-2 border-brand-600 text-brand-700"
          : "text-slate-500 hover:text-slate-800"
      }`}
    >
      {children}
    </button>
  );
}
