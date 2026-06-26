/**
 * V2D-MMI · MMI-D — Stock Adjustment / Wastage Declaration UI.
 *
 * One physical doc, two operator-facing surfaces. ``Surface``
 * decides:
 *   · which API path to call (``/adjustments`` vs
 *     ``/wastage-declarations``)
 *   · whether the user can pick ``adjustment_type`` (general
 *     surface yes; wastage surface locks to WASTAGE)
 *
 * The page is the same workflow shell used by Material Requests:
 * list with status badges, modal create, drawer detail with the
 * transition buttons that are legal in the current state.
 */

import { useMemo, useState } from "react";

import { ApiError } from "@/api/client";
import {
  StockAdjustmentCreate,
  StockAdjustmentOut,
  StockAdjustmentStatus,
  StockAdjustmentType,
  adjustments,
  useLocations,
  useProductVariants,
  useUoms,
  wastage,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


const STATUS_TONE: Record<StockAdjustmentStatus, string> = {
  DRAFT: "bg-slate-100 text-slate-700",
  SUBMITTED: "bg-amber-100 text-amber-800",
  APPROVED: "bg-sky-100 text-sky-800",
  REJECTED: "bg-rose-100 text-rose-800",
  POSTED: "bg-emerald-100 text-emerald-800",
  CANCELLED: "bg-rose-50 text-rose-700",
};

const ALL_TYPES: StockAdjustmentType[] = [
  "STOCK_VARIANCE", "WASTAGE", "EXPIRY", "DAMAGE", "EXCESS", "SHORTAGE",
];


type SurfaceMode = "general" | "wastage";


function _hooks(mode: SurfaceMode) {
  return mode === "wastage" ? wastage : adjustments;
}


export function AdjustmentDocSurface({
  mode,
  title,
  description,
}: {
  mode: SurfaceMode;
  title: string;
  description: string;
}) {
  const list = _hooks(mode).useList();
  const locations = useLocations();
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<StockAdjustmentOut | null>(null);

  const locationCodeById = useMemo(() => {
    const m = new Map<string, string>();
    locations.data?.forEach((l) => m.set(l.id, l.code));
    return m;
  }, [locations.data]);

  return (
    <section className="space-y-4">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">{title}</h1>
          <p className="text-sm text-slate-500">{description}</p>
        </div>
        <Button onClick={() => setCreating(true)}>
          {mode === "wastage" ? "New wastage" : "New adjustment"}
        </Button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <Th>Number</Th>
              {mode === "general" && <Th>Type</Th>}
              <Th>Location</Th>
              <Th>Status</Th>
              <Th>Lines</Th>
              <Th>Posted</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((doc) => (
              <tr key={doc.id}>
                <Td className="font-medium">{doc.number}</Td>
                {mode === "general" && <Td>{doc.adjustment_type}</Td>}
                <Td>{locationCodeById.get(doc.location_id) ?? doc.location_id.slice(0, 6)}</Td>
                <Td><StatusBadge status={doc.status} /></Td>
                <Td>{doc.lines.length}</Td>
                <Td>{doc.posted_at ? new Date(doc.posted_at).toLocaleDateString() : "—"}</Td>
                <Td>
                  <Button variant="outline" size="sm" onClick={() => setSelected(doc)}>
                    Open
                  </Button>
                </Td>
              </tr>
            ))}
            {list.data?.length === 0 && (
              <tr>
                <td colSpan={mode === "general" ? 7 : 6} className="px-4 py-6 text-center text-slate-500">
                  No documents yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {creating && (
        <CreateAdjustmentDialog mode={mode} onClose={() => setCreating(false)} />
      )}
      {selected && (
        <DocDetailDrawer mode={mode} doc={selected} onClose={() => setSelected(null)} />
      )}
    </section>
  );
}


function StatusBadge({ status }: { status: StockAdjustmentStatus }) {
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_TONE[status]}`}>
      {status}
    </span>
  );
}


interface DraftLine {
  product_variant_id: string;
  qty_delta: string;
  primary_uom_id: string;
}


function CreateAdjustmentDialog({
  mode,
  onClose,
}: {
  mode: SurfaceMode;
  onClose: () => void;
}) {
  const toast = useToast();
  const locations = useLocations();
  const variants = useProductVariants();
  const uoms = useUoms();
  const create = _hooks(mode).useCreate();

  const [number, setNumber] = useState(
    `${mode === "wastage" ? "WST" : "ADJ"}-${Date.now().toString(36).toUpperCase()}`,
  );
  const [type, setType] = useState<StockAdjustmentType>(
    mode === "wastage" ? "WASTAGE" : "STOCK_VARIANCE",
  );
  const [locationId, setLocationId] = useState("");
  const [reason, setReason] = useState("");
  const [lines, setLines] = useState<DraftLine[]>([]);
  const [draft, setDraft] = useState<DraftLine>({
    product_variant_id: "", qty_delta: "", primary_uom_id: "",
  });

  function addLine() {
    if (!draft.product_variant_id || !draft.qty_delta || !draft.primary_uom_id) {
      toast.error("Pick variant, qty (signed), and UoM.");
      return;
    }
    if (Number(draft.qty_delta) === 0) {
      toast.error("qty_delta must be non-zero.");
      return;
    }
    setLines((p) => [...p, draft]);
    setDraft({ product_variant_id: "", qty_delta: "", primary_uom_id: "" });
  }

  async function onSave() {
    const body: StockAdjustmentCreate = {
      number, location_id: locationId,
      reason_code: reason || undefined,
      lines,
    };
    if (mode === "general") body.adjustment_type = type;
    try {
      await create.mutateAsync(body);
      toast.success("Created (DRAFT).");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title={mode === "wastage" ? "New wastage declaration" : "New stock adjustment"}
      onClose={onClose}
      primaryLabel={create.isPending ? "Saving…" : "Create"}
      primaryDisabled={!number || !locationId || lines.length === 0 || create.isPending}
      onPrimary={onSave}
    >
      <Field label="Document number">
        <Input value={number} onChange={(e) => setNumber(e.target.value)} />
      </Field>

      {mode === "general" && (
        <Field label="Adjustment type">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={type}
            onChange={(e) => setType(e.target.value as StockAdjustmentType)}
          >
            {ALL_TYPES.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
        </Field>
      )}

      <Field label="Location">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={locationId}
          onChange={(e) => setLocationId(e.target.value)}
        >
          <option value="">— select —</option>
          {locations.data?.map((l) => (
            <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
          ))}
        </select>
      </Field>

      <Field label="Reason code (optional)">
        <Input value={reason} onChange={(e) => setReason(e.target.value)} />
      </Field>

      <div className="mt-2 space-y-2 rounded border border-slate-200 bg-slate-50 p-3">
        <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Lines</div>
        {lines.length === 0 && <div className="text-xs text-slate-400">No lines yet.</div>}
        {lines.map((ln, i) => {
          const v = variants.data?.find((x) => x.id === ln.product_variant_id);
          const u = uoms.data?.find((x) => x.id === ln.primary_uom_id);
          const sign = Number(ln.qty_delta) > 0 ? "+" : "";
          return (
            <div key={i} className="flex items-center justify-between text-sm">
              <span>
                {i + 1}. {v?.code ?? "?"} · {sign}{ln.qty_delta} {u?.code ?? ""}
              </span>
              <button
                className="text-xs text-rose-600 hover:underline"
                onClick={() => setLines((p) => p.filter((_, j) => j !== i))}
              >
                Remove
              </button>
            </div>
          );
        })}
        <div className="grid grid-cols-3 gap-2 pt-2">
          <select
            className="rounded border border-slate-300 px-2 py-1 text-sm"
            value={draft.product_variant_id}
            onChange={(e) => setDraft((d) => ({ ...d, product_variant_id: e.target.value }))}
          >
            <option value="">Variant…</option>
            {variants.data?.map((v) => (
              <option key={v.id} value={v.id}>{v.code}</option>
            ))}
          </select>
          <Input
            placeholder="±Qty"
            value={draft.qty_delta}
            onChange={(e) => setDraft((d) => ({ ...d, qty_delta: e.target.value }))}
          />
          <select
            className="rounded border border-slate-300 px-2 py-1 text-sm"
            value={draft.primary_uom_id}
            onChange={(e) => setDraft((d) => ({ ...d, primary_uom_id: e.target.value }))}
          >
            <option value="">UoM…</option>
            {uoms.data?.map((u) => (
              <option key={u.id} value={u.id}>{u.code}</option>
            ))}
          </select>
        </div>
        <Button variant="outline" size="sm" onClick={addLine}>
          + Add line
        </Button>
        <p className="text-xs text-slate-500">
          Sign convention: positive ⇒ stock added, negative ⇒ stock removed.
        </p>
      </div>
    </Modal>
  );
}


function DocDetailDrawer({
  mode,
  doc,
  onClose,
}: {
  mode: SurfaceMode;
  doc: StockAdjustmentOut;
  onClose: () => void;
}) {
  const toast = useToast();
  const variants = useProductVariants();
  const uoms = useUoms();
  const submit = _hooks(mode).useSubmit();
  const approve = _hooks(mode).useApprove();
  const reject = _hooks(mode).useReject();
  const postDoc = _hooks(mode).usePost();
  const cancel = _hooks(mode).useCancel();

  const variantCodeById = useMemo(() => {
    const m = new Map<string, string>();
    variants.data?.forEach((v) => m.set(v.id, v.code));
    return m;
  }, [variants.data]);
  const uomCodeById = useMemo(() => {
    const m = new Map<string, string>();
    uoms.data?.forEach((u) => m.set(u.id, u.code));
    return m;
  }, [uoms.data]);

  async function run(label: string, fn: () => Promise<unknown>) {
    try {
      await fn();
      toast.success(`${label} — done.`);
      onClose();
    } catch (err) {
      if ((err as ApiError).status === 409) {
        toast.error((err as ApiError).message);
      } else {
        toast.errorFromApi(err);
      }
    }
  }

  const docLabel = doc.adjustment_type === "WASTAGE" ? "wastage declaration" : "adjustment";

  return (
    <Modal open title={`${doc.number} · ${doc.status}`} onClose={onClose} hideFooter size="lg">
      <div className="space-y-3 text-sm">
        <div className="flex items-center gap-2">
          <StatusBadge status={doc.status} />
          <span className="text-xs text-slate-500">
            {doc.adjustment_type}
            {doc.reason_code ? ` · ${doc.reason_code}` : ""}
          </span>
        </div>

        <div className="rounded border border-slate-200 bg-slate-50 p-3">
          <table className="w-full text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left">#</th>
                <th className="text-left">Variant</th>
                <th className="text-right">Δ Qty</th>
                <th className="text-right">UoM</th>
              </tr>
            </thead>
            <tbody>
              {doc.lines.map((ln) => {
                const sign = Number(ln.qty_delta) > 0 ? "text-emerald-700" : "text-rose-700";
                return (
                  <tr key={ln.id}>
                    <td>{ln.line_no}</td>
                    <td>{variantCodeById.get(ln.product_variant_id) ?? ln.product_variant_id.slice(0, 6)}</td>
                    <td className={`text-right font-medium ${sign}`}>
                      {Number(ln.qty_delta) > 0 ? "+" : ""}{ln.qty_delta}
                    </td>
                    <td className="text-right">{uomCodeById.get(ln.primary_uom_id)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap gap-2 pt-2">
          {doc.status === "DRAFT" && (
            <Button size="sm" onClick={() => run("Submitted", () => submit.mutateAsync(doc.id))}>
              Submit
            </Button>
          )}
          {doc.status === "SUBMITTED" && (
            <>
              <Button size="sm" onClick={() => run("Approved", () => approve.mutateAsync(doc.id))}>
                Approve
              </Button>
              <Button
                size="sm" variant="outline"
                onClick={() => run("Rejected", () => reject.mutateAsync(doc.id))}
              >
                Reject
              </Button>
            </>
          )}
          {doc.status === "APPROVED" && (
            <Button size="sm" onClick={() => run("Posted", () => postDoc.mutateAsync(doc.id))}>
              Post → ADJUST txns
            </Button>
          )}
          {["DRAFT", "SUBMITTED", "APPROVED"].includes(doc.status) && (
            <Button
              size="sm" variant="destructive"
              onClick={() => run("Cancelled", () => cancel.mutateAsync(doc.id))}
            >
              Cancel this {docLabel}
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={onClose} className="ml-auto">
            Close
          </Button>
        </div>
      </div>
    </Modal>
  );
}


function Th({ children }: { children: React.ReactNode }) {
  return (
    <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
      {children}
    </th>
  );
}
function Td({ children, className }: { children: React.ReactNode; className?: string }) {
  return <td className={`px-4 py-2 align-middle ${className ?? ""}`}>{children}</td>;
}
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}


export function AdjustmentsPage() {
  return (
    <AdjustmentDocSurface
      mode="general"
      title="Stock adjustments"
      description={
        "Reason-coded adjustment documents. DRAFT → SUBMITTED → APPROVED → " +
        "POSTED writes inventory_txn(ADJUST) per line + updates balance " +
        "at the doc's location."
      }
    />
  );
}

export function WastagePage() {
  return (
    <AdjustmentDocSurface
      mode="wastage"
      title="Wastage declarations"
      description={
        "Reason-coded wastage records. Same workflow as adjustments " +
        "with adjustment_type=WASTAGE; the post action writes ADJUST " +
        "txns scoped to the loss reason."
      }
    />
  );
}
