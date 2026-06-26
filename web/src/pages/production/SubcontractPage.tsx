/**
 * Phase 3i — subcontract jobs.
 *
 * Layout: list of every subcontract_job row with status pill, plus
 * inline Dispatch / Return actions per row. Create dialog supports
 * the v1 minimum (number + MO + supplier + dispatch_qty + UoM + the
 * two location ids that the dispatch service writes against).
 *
 * Status flow: PLANNED → (Dispatch) → DISPATCHED → (Return) →
 * RETURNED. The service flips the row's status atomically; we just
 * render the buttons it allows.
 */

import { useMemo, useState } from "react";

import {
  SubcontractJobOut,
  SubcontractStatus,
  useCreateSubcontractJob,
  useDispatchSubcontract,
  useLocations,
  useProductionOrders,
  useProductVariants,
  useReturnSubcontract,
  useSubcontractJobs,
  useSuppliers,
  useUoms,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

const STATUS_VARIANT: Record<SubcontractStatus, "default" | "active" | "pending" | "revoked"> = {
  PLANNED: "pending",
  DISPATCHED: "active",
  RETURNED: "default",
  CLOSED: "default",
  CANCELLED: "revoked",
};

export function SubcontractPage() {
  const toast = useToast();
  const list = useSubcontractJobs();
  const orders = useProductionOrders();
  const suppliers = useSuppliers();
  const variants = useProductVariants();
  const locations = useLocations();
  const uoms = useUoms();
  const create = useCreateSubcontractJob();
  const dispatch = useDispatchSubcontract();
  const ret = useReturnSubcontract();

  const orderByNumber = useMemo(() => {
    const m = new Map<string, string>();
    orders.data?.forEach((o) => m.set(o.id, o.number));
    return m;
  }, [orders.data]);
  const supplierByCode = useMemo(() => {
    const m = new Map<string, string>();
    suppliers.data?.forEach((s) => m.set(s.id, s.code));
    return m;
  }, [suppliers.data]);

  const [open, setOpen] = useState(false);
  const [returningId, setReturningId] = useState<string | null>(null);
  const [returnQty, setReturnQty] = useState("");

  const [number, setNumber] = useState("");
  const [poId, setPoId] = useState("");
  const [supplierId, setSupplierId] = useState("");
  const [variantId, setVariantId] = useState("");
  const [dispatchQty, setDispatchQty] = useState("");
  const [uomId, setUomId] = useState("");
  const [dispatchLocationId, setDispatchLocationId] = useState("");
  const [subcontractLocationId, setSubcontractLocationId] = useState("");
  const [notes, setNotes] = useState("");

  function reset() {
    setNumber("");
    setPoId("");
    setSupplierId("");
    setVariantId("");
    setDispatchQty("");
    setUomId("");
    setDispatchLocationId("");
    setSubcontractLocationId("");
    setNotes("");
  }

  async function submit() {
    try {
      await create.mutateAsync({
        number,
        production_order_id: poId,
        supplier_id: supplierId,
        dispatch_qty: dispatchQty,
        product_variant_id: variantId || undefined,
        primary_uom_id: uomId || undefined,
        dispatch_location_id: dispatchLocationId || undefined,
        subcontract_location_id: subcontractLocationId || undefined,
        notes: notes || undefined,
      });
      toast.success("Subcontract job created.");
      setOpen(false);
      reset();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function onDispatch(id: string) {
    try {
      await dispatch.mutateAsync(id);
      toast.success("Dispatched.");
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function onReturnSubmit() {
    if (!returningId || !returnQty) return;
    try {
      await ret.mutateAsync({ id: returningId, return_qty: returnQty });
      toast.success("Return recorded.");
      setReturningId(null);
      setReturnQty("");
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h2 className="text-lg font-semibold">Subcontract jobs</h2>
          <p className="mt-1 text-xs text-slate-500">
            PLANNED → Dispatch → DISPATCHED → Return → RETURNED. Polling every 15 s.
          </p>
        </div>
        <Button onClick={() => setOpen(true)}>New subcontract job</Button>
      </header>

      <div className="mt-4 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Number</Th>
              <Th>MO</Th>
              <Th>Supplier</Th>
              <Th>Dispatch / Return</Th>
              <Th>Status</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((row) => (
              <Row
                key={row.id}
                row={row}
                orderByNumber={orderByNumber}
                supplierByCode={supplierByCode}
                onDispatch={() => onDispatch(row.id)}
                onReturn={() => {
                  setReturningId(row.id);
                  setReturnQty(row.dispatch_qty);
                }}
              />
            ))}
            {(list.data?.length ?? 0) === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-500">
                  No subcontract jobs yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={open}
        title="New subcontract job"
        onClose={() => {
          setOpen(false);
          reset();
        }}
        primaryLabel={create.isPending ? "Saving…" : "Create"}
        primaryDisabled={!number || !poId || !supplierId || !dispatchQty || create.isPending}
        onPrimary={submit}
      >
        <Field label="Number">
          <Input value={number} onChange={(e) => setNumber(e.target.value)} />
        </Field>
        <Field label="Production order">
          <Select
            value={poId}
            onChange={setPoId}
            options={(orders.data ?? []).map((o) => ({ value: o.id, label: `${o.number} · ${o.status}` }))}
          />
        </Field>
        <Field label="Supplier">
          <Select
            value={supplierId}
            onChange={setSupplierId}
            options={(suppliers.data ?? []).map((s) => ({ value: s.id, label: `${s.code} · ${s.name}` }))}
          />
        </Field>
        <Field label="Variant (optional)">
          <Select
            value={variantId}
            onChange={setVariantId}
            options={(variants.data ?? []).map((v) => ({ value: v.id, label: `${v.code} · ${v.name}` }))}
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Dispatch qty">
            <Input inputMode="decimal" value={dispatchQty} onChange={(e) => setDispatchQty(e.target.value)} />
          </Field>
          <Field label="UoM">
            <Select
              value={uomId}
              onChange={setUomId}
              options={(uoms.data ?? []).map((u) => ({ value: u.id, label: u.code }))}
            />
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Dispatch location">
            <Select
              value={dispatchLocationId}
              onChange={setDispatchLocationId}
              options={(locations.data ?? []).map((l) => ({ value: l.id, label: l.code }))}
            />
          </Field>
          <Field label="Subcontractor location">
            <Select
              value={subcontractLocationId}
              onChange={setSubcontractLocationId}
              options={(locations.data ?? []).map((l) => ({ value: l.id, label: l.code }))}
            />
          </Field>
        </div>
        <Field label="Notes (optional)">
          <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </Modal>

      <Modal
        open={Boolean(returningId)}
        title="Return subcontract qty"
        onClose={() => {
          setReturningId(null);
          setReturnQty("");
        }}
        primaryLabel={ret.isPending ? "Saving…" : "Return"}
        primaryDisabled={!returnQty || ret.isPending}
        onPrimary={onReturnSubmit}
      >
        <Field label="Return qty">
          <Input inputMode="decimal" value={returnQty} onChange={(e) => setReturnQty(e.target.value)} />
        </Field>
        <p className="text-xs text-slate-500">
          Cumulative against ``return_qty_total``. Crossing ``dispatch_qty``
          flips the job to ``RETURNED`` automatically (Phase 1l service).
        </p>
      </Modal>
    </section>
  );
}

function Row({
  row,
  orderByNumber,
  supplierByCode,
  onDispatch,
  onReturn,
}: {
  row: SubcontractJobOut;
  orderByNumber: Map<string, string>;
  supplierByCode: Map<string, string>;
  onDispatch: () => void;
  onReturn: () => void;
}) {
  return (
    <tr>
      <Td className="font-medium">{row.number}</Td>
      <Td>{orderByNumber.get(row.production_order_id) ?? row.production_order_id.slice(0, 8)}</Td>
      <Td>{supplierByCode.get(row.supplier_id) ?? row.supplier_id.slice(0, 8)}</Td>
      <Td className="tabular-nums">
        {Number(row.dispatch_qty).toLocaleString()} / {Number(row.return_qty).toLocaleString()}
      </Td>
      <Td>
        <Badge variant={STATUS_VARIANT[row.status] ?? "default"}>{row.status}</Badge>
      </Td>
      <Td className="space-x-2 text-right">
        {row.status === "PLANNED" && (
          <Button size="sm" variant="outline" onClick={onDispatch}>
            Dispatch
          </Button>
        )}
        {row.status === "DISPATCHED" && (
          <Button size="sm" variant="outline" onClick={onReturn}>
            Return
          </Button>
        )}
      </Td>
    </tr>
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

function Select({
  value,
  onChange,
  options,
}: {
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
}) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
    >
      <option value="">—</option>
      {options.map((o) => (
        <option key={o.value || "__empty"} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}
