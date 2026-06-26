/**
 * Phase 5a.1 — Create Sales Order modal.
 *
 * Header-only — lines are added on the SO detail screen via the
 * ``CreateSoLineModal`` (with ``VariantPicker``).
 */

import { useEffect, useState } from "react";

import {
  SalesOrderCreateIn,
  useCreateSalesOrder,
  useCustomers,
  usePlants,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface Props {
  open: boolean;
  onClose: (createdId?: string) => void;
}

function defaultSoNumber(): string {
  const d = new Date();
  const ymd = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(
    d.getDate(),
  ).padStart(2, "0")}`;
  const suffix = Math.random().toString(36).slice(2, 5).toUpperCase();
  return `SO-${ymd}-${suffix}`;
}

export function CreateSalesOrderModal({ open, onClose }: Props) {
  const toast = useToast();
  const customers = useCustomers();
  const plants = usePlants();
  const create = useCreateSalesOrder();

  const [number, setNumber] = useState(defaultSoNumber);
  const [customerId, setCustomerId] = useState<string>("");
  const [plantId, setPlantId] = useState<string>("");
  const [currency, setCurrency] = useState("INR");
  const [requested, setRequested] = useState("");
  const [promised, setPromised] = useState("");
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!open) return;
    setNumber(defaultSoNumber());
    setCustomerId("");
    setPlantId("");
    setCurrency("INR");
    setRequested("");
    setPromised("");
    setNotes("");
  }, [open]);

  const canSubmit = Boolean(number && customerId && !create.isPending);

  async function submit() {
    if (!canSubmit) return;
    const body: SalesOrderCreateIn = {
      number: number.trim(),
      customer_id: customerId,
      currency,
      status: "DRAFT",
    };
    if (plantId) body.plant_id = plantId;
    if (requested) body.requested_delivery = requested;
    if (promised) body.promised_delivery = promised;
    if (notes.trim()) body.notes = notes.trim();
    try {
      const so = await create.mutateAsync(body);
      toast.success(`SO ${so.number} drafted.`);
      onClose(so.id);
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => onClose()}
      title="Create sales order"
      primaryLabel={create.isPending ? "Creating…" : "Create"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <Field label="Number">
        <Input value={number} onChange={(e) => setNumber(e.target.value)} />
      </Field>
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
      <div className="grid grid-cols-2 gap-2">
        <Field label="Plant (optional)">
          <Select
            value={plantId}
            onChange={setPlantId}
            options={[
              { value: "", label: "— inherit —" },
              ...(plants.data ?? []).map((p) => ({ value: p.id, label: p.code })),
            ]}
          />
        </Field>
        <Field label="Currency">
          <Input value={currency} onChange={(e) => setCurrency(e.target.value)} />
        </Field>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Requested delivery">
          <Input type="date" value={requested} onChange={(e) => setRequested(e.target.value)} />
        </Field>
        <Field label="Promised delivery">
          <Input type="date" value={promised} onChange={(e) => setPromised(e.target.value)} />
        </Field>
      </div>
      <Field label="Notes">
        <textarea
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          rows={2}
          className="block w-full rounded-md border border-slate-300 bg-white p-2 text-sm"
        />
      </Field>
      <p className="rounded-md bg-slate-50 p-2 text-[11px] text-slate-500">
        Lines are added on the order detail panel after creation. SO lands in
        <code className="mx-1">DRAFT</code>; confirm it once lines + dates are
        finalised.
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

interface Option { value: string; label: string }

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
