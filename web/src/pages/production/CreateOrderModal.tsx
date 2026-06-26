/**
 * Phase 3n — Create MO modal.
 *
 * Closes the API-only gap from the v1 manual. Wraps
 * ``POST /production/orders`` in a small form with sensible defaults:
 *
 *  - **Number** auto-suggested as ``MO-YYYYMMDD-XXX`` (3-char random
 *    suffix) so the user can hit Enter without picking one;
 *  - **Variant + UoM** dropdowns from the master-data caches;
 *  - **Plant** optional — only relevant when the variant is produced
 *    in more than one plant;
 *  - **Planned start / end** optional date inputs (the route-CP
 *    drawer needs them to compute slack so we encourage them in the
 *    helper text).
 *
 * BOM and routing are intentionally **not** in the form — the backend
 * service auto-resolves the variant's defaults via ``resolve_bom`` /
 * ``resolve_routing``. Power users can still override via the API.
 */

import { useEffect, useMemo, useState } from "react";

import {
  ProductionOrderCreateIn,
  useCreateOrder,
  usePlants,
  useProductVariants,
  useUoms,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface Props {
  open: boolean;
  onClose: () => void;
}

function defaultMoNumber(): string {
  const d = new Date();
  const ymd = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(
    d.getDate(),
  ).padStart(2, "0")}`;
  const suffix = Math.random().toString(36).slice(2, 5).toUpperCase();
  return `MO-${ymd}-${suffix}`;
}

export function CreateOrderModal({ open, onClose }: Props) {
  const toast = useToast();
  const variants = useProductVariants();
  const uoms = useUoms();
  const plants = usePlants();
  const create = useCreateOrder();

  const [number, setNumber] = useState(defaultMoNumber);
  const [variantId, setVariantId] = useState<string>("");
  const [qtyPlanned, setQtyPlanned] = useState<string>("100");
  const [uomId, setUomId] = useState<string>("");
  const [plantId, setPlantId] = useState<string>("");
  const [plannedStart, setPlannedStart] = useState<string>("");
  const [plannedEnd, setPlannedEnd] = useState<string>("");

  // When a variant is picked, default the UoM to its base UoM.
  const selectedVariant = useMemo(
    () => variants.data?.find((v) => v.id === variantId),
    [variants.data, variantId],
  );
  useEffect(() => {
    if (selectedVariant && !uomId) setUomId(selectedVariant.base_uom_id);
  }, [selectedVariant, uomId]);

  // Re-roll the suggested number whenever the modal opens fresh.
  useEffect(() => {
    if (open) {
      setNumber(defaultMoNumber());
      setVariantId("");
      setUomId("");
      setQtyPlanned("100");
      setPlantId("");
      setPlannedStart("");
      setPlannedEnd("");
    }
  }, [open]);

  const canSubmit = Boolean(
    number.trim() && variantId && uomId && Number(qtyPlanned) > 0 && !create.isPending,
  );

  async function submit() {
    if (!canSubmit) return;
    const body: ProductionOrderCreateIn = {
      number: number.trim(),
      product_variant_id: variantId,
      qty_planned: qtyPlanned,
      uom_id: uomId,
    };
    if (plantId) body.plant_id = plantId;
    if (plannedStart) body.planned_start = plannedStart;
    if (plannedEnd) body.planned_end = plannedEnd;
    try {
      const created = await create.mutateAsync(body);
      toast.success(`MO ${created.number} created (${created.status})`);
      onClose();
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Create production order"
      primaryLabel={create.isPending ? "Creating…" : "Create"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <Field label="Number">
        <Input value={number} onChange={(e) => setNumber(e.target.value)} />
      </Field>

      <Field label="Product variant">
        <Select
          value={variantId}
          onChange={(v) => {
            setVariantId(v);
            setUomId(""); // re-default to base on next render
          }}
          options={[
            { value: "", label: "— pick a variant —" },
            ...(variants.data ?? []).map((v) => ({
              value: v.id,
              label: `${v.code} · ${v.name}`,
            })),
          ]}
        />
      </Field>

      <div className="grid grid-cols-2 gap-2">
        <Field label="Qty planned">
          <Input
            type="number"
            min="0"
            step="any"
            value={qtyPlanned}
            onChange={(e) => setQtyPlanned(e.target.value)}
          />
        </Field>
        <Field label="UoM">
          <Select
            value={uomId}
            onChange={setUomId}
            options={[
              { value: "", label: "— pick UoM —" },
              ...(uoms.data ?? []).map((u) => ({ value: u.id, label: u.code })),
            ]}
          />
        </Field>
      </div>

      <Field label="Plant (optional)">
        <Select
          value={plantId}
          onChange={setPlantId}
          options={[
            { value: "", label: "— inherit from variant —" },
            ...(plants.data ?? []).map((p) => ({ value: p.id, label: `${p.code} · ${p.name}` })),
          ]}
        />
      </Field>

      <div className="grid grid-cols-2 gap-2">
        <Field label="Planned start">
          <Input type="date" value={plannedStart} onChange={(e) => setPlannedStart(e.target.value)} />
        </Field>
        <Field label="Planned end">
          <Input type="date" value={plannedEnd} onChange={(e) => setPlannedEnd(e.target.value)} />
        </Field>
      </div>

      <p className="rounded-md bg-slate-50 p-2 text-[11px] text-slate-500">
        BOM and routing are auto-resolved from the variant's defaults. The MO is
        created in <code className="font-mono">DRAFT</code> status — release it from
        the production board once dates / quantities are confirmed.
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
