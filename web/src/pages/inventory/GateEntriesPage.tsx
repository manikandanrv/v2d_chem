/**
 * V2D-MMI · MMI-GRN — Gate Entries.
 *
 * Security-gate arrival log. Operator types a per-tenant number,
 * picks supplier (optional for COURIER / PERSON), records the
 * bill / DC / DA reference + vehicle. The entry walks NEW →
 * ACKNOWLEDGED (warehouse acknowledges receipt) → GRN_CREATED
 * (automatic, when a GRN posts citing this gate) → CLOSED
 * (automatic, when the GRN finalises).
 */

import { useMemo, useState } from "react";

import {
  CreateGrnFromGateBody,
  GateEntryIn,
  GateEntryOut,
  GateEntryStatus,
  useCreateGateEntry,
  useCreateGrnFromGate,
  useGateEntries,
  useGateTransition,
  useLocations,
  usePlants,
  useSuppliers,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { useNavigate } from "@tanstack/react-router";


const STATUS_TONE: Record<GateEntryStatus, string> = {
  NEW: "bg-slate-100 text-slate-700",
  ACKNOWLEDGED: "bg-sky-100 text-sky-800",
  GRN_CREATED: "bg-amber-100 text-amber-800",
  CLOSED: "bg-emerald-100 text-emerald-800",
  CANCELLED: "bg-rose-50 text-rose-700",
};


export function GateEntriesPage() {
  const list = useGateEntries();
  const suppliers = useSuppliers();
  const plants = usePlants();
  const ack = useGateTransition("acknowledge");
  const close = useGateTransition("close");
  const cancel = useGateTransition("cancel");
  const toast = useToast();
  const nav = useNavigate();
  const [creating, setCreating] = useState(false);
  const [deriving, setDeriving] = useState<GateEntryOut | null>(null);

  const supplierCode = useMemo(() => {
    const m = new Map<string, string>();
    suppliers.data?.forEach((s) => m.set(s.id, s.code));
    return m;
  }, [suppliers.data]);
  const plantCode = useMemo(() => {
    const m = new Map<string, string>();
    plants.data?.forEach((p) => m.set(p.id, p.code));
    return m;
  }, [plants.data]);

  async function transition(
    fn: typeof ack, id: string, verb: string,
  ) {
    try {
      await fn.mutateAsync(id);
      toast.success(`Gate entry ${verb}.`);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section className="space-y-4">
      <header className="flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Gate entries</h1>
          <p className="text-sm text-slate-500">
            Security-gate arrival log. Acknowledge once the bay
            confirms the load; a GRN posted against the entry
            advances it automatically.
          </p>
        </div>
        <button
          onClick={() => setCreating(true)}
          className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700"
        >
          + Gate entry
        </button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <Th>Number</Th>
              <Th>Receipt</Th>
              <Th>Plant</Th>
              <Th>Supplier</Th>
              <Th>DC / Bill</Th>
              <Th>Vehicle</Th>
              <Th>Status</Th>
              <Th align="right">Actions</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {(list.data ?? []).map((g) => (
              <tr key={g.id}>
                <Td className="font-medium">{g.number}</Td>
                <Td>{g.receipt_type}</Td>
                <Td>{g.plant_id ? plantCode.get(g.plant_id) ?? g.plant_id.slice(0, 6) : "—"}</Td>
                <Td>
                  {g.supplier_id
                    ? supplierCode.get(g.supplier_id) ?? g.supplier_id.slice(0, 6)
                    : g.supplier_customer ?? "—"}
                </Td>
                <Td>{g.bill_dc_da_no ?? "—"}</Td>
                <Td>{g.vehicle_no ?? "—"}</Td>
                <Td>
                  <span className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_TONE[g.status]}`}>
                    {g.status}
                  </span>
                </Td>
                <Td align="right">
                  <div className="flex justify-end gap-2 text-xs">
                    {g.status === "NEW" && (
                      <button
                        onClick={() => void transition(ack, g.id, "acknowledged")}
                        className="rounded bg-sky-600 px-2 py-1 text-white hover:bg-sky-700"
                      >
                        Acknowledge
                      </button>
                    )}
                    {(g.status === "NEW" || g.status === "ACKNOWLEDGED")
                      && g.supplier_id && (
                      <button
                        onClick={() => setDeriving(g)}
                        className="rounded bg-emerald-600 px-2 py-1 text-white hover:bg-emerald-700"
                      >
                        Create GRN
                      </button>
                    )}
                    {(g.status === "NEW" || g.status === "ACKNOWLEDGED") && (
                      <button
                        onClick={() => void transition(cancel, g.id, "cancelled")}
                        className="rounded bg-rose-50 px-2 py-1 text-rose-700 hover:bg-rose-100"
                      >
                        Cancel
                      </button>
                    )}
                    {g.status === "GRN_CREATED" && (
                      <button
                        onClick={() => void transition(close, g.id, "closed")}
                        className="rounded bg-emerald-600 px-2 py-1 text-white hover:bg-emerald-700"
                      >
                        Close
                      </button>
                    )}
                  </div>
                </Td>
              </tr>
            ))}
            {(list.data?.length ?? 0) === 0 && (
              <tr>
                <td colSpan={8} className="px-4 py-6 text-center text-slate-500">
                  No gate entries yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {creating && (
        <CreateModal
          onClose={() => setCreating(false)}
          onSaved={() => setCreating(false)}
        />
      )}
      {deriving && (
        <DeriveGrnModal
          gate={deriving}
          onClose={() => setDeriving(null)}
          onCreated={(grnId) => {
            setDeriving(null);
            void nav({
              to: "/inventory/goods-receipts",
              search: { focus: grnId } as Record<string, string>,
            });
          }}
        />
      )}
    </section>
  );
}


// ---------------------------------------------------------------------------
// Derive-GRN-from-gate modal (MMI-GRN-OCR)
// ---------------------------------------------------------------------------


function DeriveGrnModal({
  gate, onClose, onCreated,
}: {
  gate: GateEntryOut;
  onClose: () => void;
  onCreated: (grnId: string) => void;
}) {
  const toast = useToast();
  const locs = useLocations();
  const create = useCreateGrnFromGate();
  const [body, setBody] = useState<CreateGrnFromGateBody>({
    received_at_location_id: "",
    number: null,
    dc_invoice_no: gate.bill_dc_da_no ?? null,
    invoice_date: gate.bill_date ?? null,
  });

  function set<K extends keyof CreateGrnFromGateBody>(
    k: K, v: CreateGrnFromGateBody[K],
  ) {
    setBody((b) => ({ ...b, [k]: v }));
  }

  async function onSave() {
    if (!body.received_at_location_id) {
      toast.error("Pick a receiving store.");
      return;
    }
    try {
      const grn = await create.mutateAsync({ gateId: gate.id, body });
      toast.success(`GRN ${grn.number} drafted from gate ${gate.number}.`);
      onCreated(grn.id);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title={`Create GRN from gate ${gate.number}`}
      onClose={onClose}
      size="lg"
      primaryLabel={create.isPending ? "Saving…" : "Create DRAFT GRN"}
      primaryDisabled={create.isPending}
      onPrimary={onSave}
      secondaryLabel="Cancel"
    >
      <div className="grid grid-cols-2 gap-3 text-sm">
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
        <Field label="GRN number (auto if blank)">
          <Input
            value={body.number ?? ""}
            onChange={(e) => set("number", e.target.value || null)}
          />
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
        <Field label="Notes">
          <Input
            value={body.notes ?? ""}
            onChange={(e) => set("notes", e.target.value || null)}
          />
        </Field>
      </div>
      <p className="mt-3 text-xs text-slate-500">
        After saving, you'll land on the new GRN where you can
        upload the supplier's invoice / packing list and let
        Gemini extract the line items.
      </p>
    </Modal>
  );
}


function CreateModal({
  onClose, onSaved,
}: { onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const suppliers = useSuppliers();
  const plants = usePlants();
  const create = useCreateGateEntry();
  const [body, setBody] = useState<GateEntryIn>({
    number: "",
    receipt_type: "GOODS",
    plant_id: null,
    supplier_id: null,
    supplier_customer: null,
    bill_dc_da_no: null,
    bill_date: null,
    vehicle_no: null,
    no_of_items: null,
    notes: null,
  });

  function set<K extends keyof GateEntryIn>(k: K, v: GateEntryIn[K]) {
    setBody((b) => ({ ...b, [k]: v }));
  }

  async function onSave() {
    if (!body.number.trim()) {
      toast.error("Number is required.");
      return;
    }
    try {
      await create.mutateAsync(body);
      toast.success(`Gate entry ${body.number} created.`);
      onSaved();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title="New gate entry"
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
        <Field label="Receipt type">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.receipt_type}
            onChange={(e) => set("receipt_type", e.target.value as GateEntryIn["receipt_type"])}
          >
            <option value="GOODS">GOODS</option>
            <option value="COURIER">COURIER</option>
            <option value="PERSON">PERSON</option>
          </select>
        </Field>
        <Field label="Plant">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.plant_id ?? ""}
            onChange={(e) => set("plant_id", e.target.value || null)}
          >
            <option value="">—</option>
            {plants.data?.map((p) => (
              <option key={p.id} value={p.id}>{p.code} · {p.name}</option>
            ))}
          </select>
        </Field>
        <Field label="Supplier">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={body.supplier_id ?? ""}
            onChange={(e) => set("supplier_id", e.target.value || null)}
          >
            <option value="">—</option>
            {suppliers.data?.map((s) => (
              <option key={s.id} value={s.id}>{s.code} · {s.name}</option>
            ))}
          </select>
        </Field>
        <Field label="Supplier / customer (free text)">
          <Input
            value={body.supplier_customer ?? ""}
            onChange={(e) => set("supplier_customer", e.target.value || null)}
          />
        </Field>
        <Field label="Bill / DC / DA No">
          <Input
            value={body.bill_dc_da_no ?? ""}
            onChange={(e) => set("bill_dc_da_no", e.target.value || null)}
          />
        </Field>
        <Field label="Bill date">
          <Input
            type="date"
            value={body.bill_date ?? ""}
            onChange={(e) => set("bill_date", e.target.value || null)}
          />
        </Field>
        <Field label="Vehicle no">
          <Input
            value={body.vehicle_no ?? ""}
            onChange={(e) => set("vehicle_no", e.target.value || null)}
          />
        </Field>
        <Field label="No. of items">
          <Input
            type="number"
            value={body.no_of_items ?? ""}
            onChange={(e) => set("no_of_items", e.target.value === "" ? null : Number(e.target.value))}
          />
        </Field>
        <Field label="Notes">
          <Input
            value={body.notes ?? ""}
            onChange={(e) => set("notes", e.target.value || null)}
          />
        </Field>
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
