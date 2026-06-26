/**
 * V2D-MMI · MMI-B — Material Requests workflow page.
 *
 * Operator UX for the request → approve → reserve → issue → close
 * pipeline. The list filters by status; the drawer-style detail
 * panel shows the lines and exposes the transition buttons that are
 * legal in the current state.
 *
 * The Issue action ships in :file:`StoreIssuesPage.tsx` — from this
 * page the operator clicks "Issue" and lands on the same flow with
 * the request pre-selected; here we just stamp via the simpler
 * full-quantity shortcut to keep this page focused on the workflow.
 */

import { useMemo, useState } from "react";

import { ApiError } from "@/api/client";
import {
  MaterialRequestCreate,
  MaterialRequestOut,
  MaterialRequestStatus,
  MaterialRequestType,
  useApproveMaterialRequest,
  useCancelMaterialRequest,
  useCloseMaterialRequest,
  useCreateMaterialRequest,
  useLocations,
  useMachines,
  useMaterialRequests,
  useProductVariants,
  useRejectMaterialRequest,
  useReserveMaterialRequest,
  useSubmitMaterialRequest,
  useUoms,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


const STATUSES: (MaterialRequestStatus | "ALL")[] = [
  "ALL", "DRAFT", "SUBMITTED", "APPROVED", "RESERVED",
  "PARTIALLY_ISSUED", "ISSUED", "CLOSED", "REJECTED", "CANCELLED",
];

const STATUS_TONE: Record<MaterialRequestStatus, string> = {
  DRAFT: "bg-slate-100 text-slate-700",
  SUBMITTED: "bg-amber-100 text-amber-800",
  APPROVED: "bg-sky-100 text-sky-800",
  REJECTED: "bg-rose-100 text-rose-800",
  RESERVED: "bg-indigo-100 text-indigo-800",
  PARTIALLY_ISSUED: "bg-purple-100 text-purple-800",
  ISSUED: "bg-emerald-100 text-emerald-800",
  CLOSED: "bg-slate-200 text-slate-700",
  CANCELLED: "bg-rose-50 text-rose-700",
};


export function MaterialRequestsPage() {
  const [filter, setFilter] = useState<MaterialRequestStatus | "ALL">("ALL");
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<MaterialRequestOut | null>(null);

  const list = useMaterialRequests(filter === "ALL" ? undefined : filter);

  return (
    <section className="space-y-4">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Material requests</h1>
          <p className="text-sm text-slate-500">
            Request → approve → reserve → issue → close. The issue
            action posts a real <code>inventory_txn(ISSUE)</code> and
            decrements stock at the supply location.
          </p>
        </div>
        <Button onClick={() => setCreating(true)}>New request</Button>
      </header>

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
        <table className="min-w-full divide-y divide-slate-200">
          <thead className="bg-slate-50">
            <tr>
              <Th>Number</Th>
              <Th>Type</Th>
              <Th>Status</Th>
              <Th>Lines</Th>
              <Th>Issued / required</Th>
              <Th>Requested</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((mr) => {
              const required = mr.lines.reduce((acc, ln) => acc + Number(ln.required_qty), 0);
              const issued = mr.lines.reduce((acc, ln) => acc + Number(ln.issued_qty), 0);
              return (
                <tr key={mr.id}>
                  <Td className="font-medium">{mr.number}</Td>
                  <Td>{mr.request_type}</Td>
                  <Td><StatusBadge status={mr.status} /></Td>
                  <Td>{mr.lines.length}</Td>
                  <Td>{issued} / {required}</Td>
                  <Td>{mr.requested_at ? new Date(mr.requested_at).toLocaleString() : "—"}</Td>
                  <Td>
                    <Button variant="outline" size="sm" onClick={() => setSelected(mr)}>
                      Open
                    </Button>
                  </Td>
                </tr>
              );
            })}
            {list.data?.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-slate-500">
                  No requests in this view.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {creating && (
        <CreateRequestDialog
          onClose={() => setCreating(false)}
        />
      )}
      {selected && (
        <RequestDetailDrawer
          mr={selected}
          onClose={() => setSelected(null)}
        />
      )}
    </section>
  );
}


function StatusBadge({ status }: { status: MaterialRequestStatus }) {
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_TONE[status]}`}>
      {status}
    </span>
  );
}


interface DraftLine {
  product_variant_id: string;
  required_qty: string;
  primary_uom_id: string;
  notes?: string;
}


function CreateRequestDialog({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const locations = useLocations();
  const machines = useMachines();
  const variants = useProductVariants();
  const uoms = useUoms();
  const create = useCreateMaterialRequest();

  const [number, setNumber] = useState(`MR-${Date.now().toString(36).toUpperCase()}`);
  const [requestType, setRequestType] = useState<MaterialRequestType>("PRODUCTION");
  const [requestFrom, setRequestFrom] = useState("");
  const [supplyFrom, setSupplyFrom] = useState("");
  const [machineId, setMachineId] = useState("");
  const [lines, setLines] = useState<DraftLine[]>([]);
  const [editingLine, setEditingLine] = useState<DraftLine>({
    product_variant_id: "",
    required_qty: "",
    primary_uom_id: "",
  });

  const canSave = number && requestFrom && lines.length > 0;

  function addLine() {
    if (!editingLine.product_variant_id || !editingLine.required_qty || !editingLine.primary_uom_id) {
      toast.error("Pick a variant, quantity, and UoM before adding a line.");
      return;
    }
    setLines((prev) => [...prev, editingLine]);
    setEditingLine({ product_variant_id: "", required_qty: "", primary_uom_id: "" });
  }

  async function onSave() {
    const body: MaterialRequestCreate = {
      number, request_type: requestType,
      request_from_location_id: requestFrom,
      supply_from_location_id: supplyFrom || undefined,
      machine_id: machineId || undefined,
      lines,
    };
    try {
      await create.mutateAsync(body);
      toast.success("Material request created (DRAFT).");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title="New material request"
      onClose={onClose}
      primaryLabel={create.isPending ? "Saving…" : "Create DRAFT"}
      primaryDisabled={!canSave || create.isPending}
      onPrimary={onSave}
    >
      <Field label="Document number">
        <Input value={number} onChange={(e) => setNumber(e.target.value)} />
      </Field>
      <Field label="Request type">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={requestType}
          onChange={(e) => setRequestType(e.target.value as MaterialRequestType)}
        >
          {(["PRODUCTION", "KITCHEN", "MAINTENANCE", "TRANSFER", "MANUAL"] as MaterialRequestType[]).map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
      </Field>
      <Field label="Request from (consuming location)">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={requestFrom}
          onChange={(e) => setRequestFrom(e.target.value)}
        >
          <option value="">— select —</option>
          {locations.data?.map((l) => (
            <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
          ))}
        </select>
      </Field>
      <Field label="Supply from (issue location, optional until reserve)">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={supplyFrom}
          onChange={(e) => setSupplyFrom(e.target.value)}
        >
          <option value="">— none —</option>
          {locations.data?.map((l) => (
            <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
          ))}
        </select>
      </Field>
      <Field label="Machine (optional)">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={machineId}
          onChange={(e) => setMachineId(e.target.value)}
        >
          <option value="">— none —</option>
          {machines.data?.map((m) => (
            <option key={m.id} value={m.id}>{m.code} · {m.name}</option>
          ))}
        </select>
      </Field>

      <div className="mt-2 space-y-2 rounded border border-slate-200 bg-slate-50 p-3">
        <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Lines</div>
        {lines.length === 0 && <div className="text-xs text-slate-400">No lines yet.</div>}
        {lines.map((ln, i) => {
          const v = variants.data?.find((x) => x.id === ln.product_variant_id);
          const u = uoms.data?.find((x) => x.id === ln.primary_uom_id);
          return (
            <div key={i} className="flex items-center justify-between text-sm">
              <span>{i + 1}. {v?.code ?? "?"} · {ln.required_qty} {u?.code ?? ""}</span>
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
            value={editingLine.product_variant_id}
            onChange={(e) => setEditingLine((l) => ({ ...l, product_variant_id: e.target.value }))}
          >
            <option value="">Variant…</option>
            {variants.data?.map((v) => (
              <option key={v.id} value={v.id}>{v.code}</option>
            ))}
          </select>
          <Input
            placeholder="Qty"
            value={editingLine.required_qty}
            onChange={(e) => setEditingLine((l) => ({ ...l, required_qty: e.target.value }))}
          />
          <select
            className="rounded border border-slate-300 px-2 py-1 text-sm"
            value={editingLine.primary_uom_id}
            onChange={(e) => setEditingLine((l) => ({ ...l, primary_uom_id: e.target.value }))}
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
      </div>
    </Modal>
  );
}


function RequestDetailDrawer({
  mr,
  onClose,
}: {
  mr: MaterialRequestOut;
  onClose: () => void;
}) {
  const toast = useToast();
  const variants = useProductVariants();
  const uoms = useUoms();
  const submit = useSubmitMaterialRequest();
  const approve = useApproveMaterialRequest();
  const reject = useRejectMaterialRequest();
  const reserve = useReserveMaterialRequest();
  const close = useCloseMaterialRequest();
  const cancel = useCancelMaterialRequest();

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

  return (
    <Modal open title={`${mr.number} · ${mr.status}`} onClose={onClose} hideFooter size="lg">
      <div className="space-y-3 text-sm">
        <div className="flex items-center gap-2">
          <StatusBadge status={mr.status} />
          <span className="text-xs text-slate-500">{mr.request_type}</span>
        </div>

        <div className="rounded border border-slate-200 bg-slate-50 p-3">
          <table className="w-full text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left">#</th>
                <th className="text-left">Variant</th>
                <th className="text-right">Required</th>
                <th className="text-right">Reserved</th>
                <th className="text-right">Issued</th>
              </tr>
            </thead>
            <tbody>
              {mr.lines.map((ln) => (
                <tr key={ln.id}>
                  <td>{ln.line_no}</td>
                  <td>{variantCodeById.get(ln.product_variant_id) ?? ln.product_variant_id.slice(0, 6)}</td>
                  <td className="text-right">{ln.required_qty} {uomCodeById.get(ln.primary_uom_id)}</td>
                  <td className="text-right">{ln.reserved_qty}</td>
                  <td className="text-right">{ln.issued_qty}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap gap-2 pt-2">
          {mr.status === "DRAFT" && (
            <Button size="sm" onClick={() => run("Submitted", () => submit.mutateAsync(mr.id))}>
              Submit
            </Button>
          )}
          {mr.status === "SUBMITTED" && (
            <>
              <Button size="sm" onClick={() => run("Approved", () => approve.mutateAsync(mr.id))}>
                Approve
              </Button>
              <Button
                size="sm" variant="outline"
                onClick={() => run("Rejected", () => reject.mutateAsync(mr.id))}
              >
                Reject
              </Button>
            </>
          )}
          {mr.status === "APPROVED" && (
            <Button size="sm" onClick={() => run("Reserved", () => reserve.mutateAsync(mr.id))}>
              Reserve
            </Button>
          )}
          {(mr.status === "APPROVED" || mr.status === "RESERVED" || mr.status === "PARTIALLY_ISSUED") && (
            <a
              href={`/inventory/issues?mr=${mr.id}`}
              className="inline-flex items-center rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700"
            >
              Issue stock →
            </a>
          )}
          {mr.status === "ISSUED" && (
            <Button size="sm" onClick={() => run("Closed", () => close.mutateAsync(mr.id))}>
              Close
            </Button>
          )}
          {["DRAFT", "SUBMITTED", "APPROVED", "RESERVED", "PARTIALLY_ISSUED"].includes(mr.status) && (
            <Button
              size="sm" variant="destructive"
              onClick={() => run("Cancelled", () => cancel.mutateAsync(mr.id))}
            >
              Cancel this request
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
