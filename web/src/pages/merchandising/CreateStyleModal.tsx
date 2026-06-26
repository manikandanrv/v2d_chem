/**
 * Phase M1 — create a new Style header.
 *
 * The backend's `create_style` service auto-creates the Style's
 * Product when ``product_id`` is omitted (using ``base_uom_code``);
 * v1 of this modal exercises that path so the merchandiser doesn't
 * need to pre-create a Product first.
 */

import { useEffect, useState } from "react";

import { useCreateStyle, useCustomers, useUoms } from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface Props {
  open: boolean;
  onClose: (createdId?: string) => void;
}

const LIFECYCLES = ["DRAFT", "DEVELOPMENT", "APPROVED", "IN_PRODUCTION", "DISCONTINUED"];

export function CreateStyleModal({ open, onClose }: Props) {
  const toast = useToast();
  const customers = useCustomers();
  const uoms = useUoms();
  const create = useCreateStyle();

  const [styleNumber, setStyleNumber] = useState("");
  const [name, setName] = useState("");
  const [season, setSeason] = useState("");
  const [brand, setBrand] = useState("");
  const [garmentType, setGarmentType] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [baseUomCode, setBaseUomCode] = useState("PCS");
  const [lifecycle, setLifecycle] = useState("DRAFT");

  useEffect(() => {
    if (!open) return;
    const suffix = Math.random().toString(36).slice(2, 5).toUpperCase();
    setStyleNumber(`STY-${suffix}`);
    setName("");
    setSeason("");
    setBrand("");
    setGarmentType("");
    setCustomerId("");
    setBaseUomCode("PCS");
    setLifecycle("DRAFT");
  }, [open]);

  const canSubmit = Boolean(
    styleNumber && name && baseUomCode && !create.isPending,
  );

  async function submit() {
    if (!canSubmit) return;
    try {
      const s = await create.mutateAsync({
        style_number: styleNumber.trim(),
        name: name.trim(),
        season: season || undefined,
        brand: brand || undefined,
        garment_type: garmentType || undefined,
        customer_id: customerId || undefined,
        lifecycle,
        base_uom_code: baseUomCode,
      });
      toast.success(`Style ${s.style_number} created.`);
      onClose(s.id);
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => onClose()}
      title="Create style"
      primaryLabel={create.isPending ? "Creating…" : "Create"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <div className="grid grid-cols-2 gap-2">
        <Field label="Style number">
          <Input value={styleNumber} onChange={(e) => setStyleNumber(e.target.value)} />
        </Field>
        <Field label="Lifecycle">
          <select
            value={lifecycle}
            onChange={(e) => setLifecycle(e.target.value)}
            className="block h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            {LIFECYCLES.map((l) => (
              <option key={l} value={l}>
                {l}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Season">
          <Input value={season} onChange={(e) => setSeason(e.target.value)} placeholder="SS26 / AW26" />
        </Field>
        <Field label="Brand">
          <Input value={brand} onChange={(e) => setBrand(e.target.value)} />
        </Field>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Garment type">
          <Input value={garmentType} onChange={(e) => setGarmentType(e.target.value)} placeholder="TEE / SHIRT / DENIM" />
        </Field>
        <Field label="Base UoM">
          <select
            value={baseUomCode}
            onChange={(e) => setBaseUomCode(e.target.value)}
            className="block h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            {(uoms.data ?? []).map((u) => (
              <option key={u.id} value={u.code}>
                {u.code}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <Field label="Customer (optional)">
        <select
          value={customerId}
          onChange={(e) => setCustomerId(e.target.value)}
          className="block h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">— none —</option>
          {(customers.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              {c.code} · {c.name}
            </option>
          ))}
        </select>
      </Field>
      <p className="rounded-md bg-slate-50 p-2 text-[11px] text-slate-500">
        The backend creates a matching <code>master.product</code> automatically
        from the chosen base UoM. Add axes (COLOR / SIZE / FIT / LENGTH) on the
        detail panel, then click <strong>Explode</strong> to materialise the
        size matrix into product variants.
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
