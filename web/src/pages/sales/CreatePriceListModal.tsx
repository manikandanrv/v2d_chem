/**
 * Phase 5a.2 — Create Price List header.
 *
 * Entries (per-variant qty-tier rows) are added on the detail
 * pane after creation.
 */

import { useEffect, useState } from "react";

import {
  PriceListCreateIn,
  useCreatePriceList,
  useCustomers,
  useUoms,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface Props {
  open: boolean;
  onClose: (createdId?: string) => void;
}

export function CreatePriceListModal({ open, onClose }: Props) {
  const toast = useToast();
  const customers = useCustomers();
  const uoms = useUoms();
  const create = useCreatePriceList();

  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [currency, setCurrency] = useState("INR");
  const [validFrom, setValidFrom] = useState("");
  const [validTo, setValidTo] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [status, setStatus] = useState<"DRAFT" | "ACTIVE" | "ARCHIVED">("ACTIVE");

  useEffect(() => {
    if (!open) return;
    const suffix = Math.random().toString(36).slice(2, 5).toUpperCase();
    setCode(`PL-${suffix}`);
    setName("");
    setCustomerId("");
    setCurrency("INR");
    setValidFrom("");
    setValidTo("");
    setIsDefault(false);
    setStatus("ACTIVE");
  }, [open]);

  const canSubmit = Boolean(code && name && currency && !create.isPending);

  async function submit() {
    if (!canSubmit) return;
    const body: PriceListCreateIn = {
      code: code.trim(),
      name: name.trim(),
      currency,
      status,
      is_default: isDefault,
    };
    if (customerId) body.customer_id = customerId;
    if (validFrom) body.valid_from = validFrom;
    if (validTo) body.valid_to = validTo;
    try {
      const pl = await create.mutateAsync(body);
      toast.success(`Price list ${pl.code} created.`);
      onClose(pl.id);
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => onClose()}
      title="Create price list"
      primaryLabel={create.isPending ? "Creating…" : "Create"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <div className="grid grid-cols-2 gap-2">
        <Field label="Code">
          <Input value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <Field label="Currency">
          <select
            value={currency}
            onChange={(e) => setCurrency(e.target.value)}
            className="block h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            {(uoms.data ?? []).length === 0 ? <option value="INR">INR</option> : null}
            {["INR", "USD", "EUR", "GBP", "AED"].map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
        </Field>
      </div>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Customer (leave blank for default list)">
        <select
          value={customerId}
          onChange={(e) => setCustomerId(e.target.value)}
          className="block h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">— default for all customers —</option>
          {(customers.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              {c.code} · {c.name}
            </option>
          ))}
        </select>
      </Field>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Valid from">
          <Input type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
        </Field>
        <Field label="Valid to">
          <Input type="date" value={validTo} onChange={(e) => setValidTo(e.target.value)} />
        </Field>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Status">
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value as "DRAFT" | "ACTIVE" | "ARCHIVED")}
            className="block h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            {["DRAFT", "ACTIVE", "ARCHIVED"].map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </Field>
        <label className="mt-5 flex items-center gap-2 text-xs text-slate-600">
          <input
            type="checkbox"
            checked={isDefault}
            onChange={(e) => setIsDefault(e.target.checked)}
          />
          Mark as default fallback
        </label>
      </div>
      <p className="rounded-md bg-slate-50 p-2 text-[11px] text-slate-500">
        Customer-specific lists win over default. Within a list, variant-specific
        entries beat list-wide rows; the largest qty-tier ≤ requested qty wins.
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
