/**
 * Phase B1 — add a line to an existing BOM.
 *
 * Reuses the shared ``VariantPicker`` so the user types a component
 * code and the picker resolves to a product variant.
 */

import { useEffect, useState } from "react";

import {
  ProductVariantOut,
  useCreateBomLine,
  useUoms,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { VariantPicker } from "@/components/widgets/VariantPicker";

interface Props {
  open: boolean;
  onClose: () => void;
  bomId: string;
  nextSequence: number;
}

export function AddBomLineModal({ open, onClose, bomId, nextSequence }: Props) {
  const toast = useToast();
  const uoms = useUoms();
  const create = useCreateBomLine();

  const [variantId, setVariantId] = useState("");
  const [variant, setVariant] = useState<ProductVariantOut | null>(null);
  const [qty, setQty] = useState("1");
  const [uomId, setUomId] = useState("");
  const [scrapPct, setScrapPct] = useState("0");
  const [opSeq, setOpSeq] = useState("");

  useEffect(() => {
    if (!open) return;
    setVariantId("");
    setVariant(null);
    setQty("1");
    setUomId("");
    setScrapPct("0");
    setOpSeq("");
  }, [open]);

  useEffect(() => {
    if (variant && !uomId) setUomId(variant.base_uom_id);
  }, [variant, uomId]);

  const canSubmit = Boolean(
    variantId && uomId && Number(qty) > 0 && !create.isPending,
  );

  async function submit() {
    if (!canSubmit) return;
    try {
      await create.mutateAsync({
        bom_id: bomId,
        sequence: nextSequence,
        component_variant_id: variantId,
        qty,
        uom_id: uomId,
        scrap_pct: scrapPct || "0",
        operation_sequence: opSeq ? Number(opSeq) : undefined,
      });
      toast.success("BOM line added.");
      onClose();
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Add BOM line"
      primaryLabel={create.isPending ? "Adding…" : "Add line"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <Field label="Component variant">
        <VariantPicker
          value={variantId}
          onChange={(id, v) => {
            setVariantId(id);
            setVariant(v ?? null);
            if (v) setUomId(v.base_uom_id);
          }}
          autoFocus
        />
      </Field>
      <div className="grid grid-cols-3 gap-2">
        <Field label="Qty">
          <Input
            type="number"
            step="any"
            min="0"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
          />
        </Field>
        <Field label="UoM">
          <select
            value={uomId}
            onChange={(e) => setUomId(e.target.value)}
            className="block h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            <option value="">— pick —</option>
            {(uoms.data ?? []).map((u) => (
              <option key={u.id} value={u.id}>
                {u.code}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Scrap %">
          <Input
            type="number"
            step="any"
            min="0"
            value={scrapPct}
            onChange={(e) => setScrapPct(e.target.value)}
          />
        </Field>
      </div>
      <Field label="Routing op sequence (optional)">
        <Input
          type="number"
          step="1"
          value={opSeq}
          onChange={(e) => setOpSeq(e.target.value)}
          placeholder="e.g. 10 → consumed at the first routing op"
        />
        <p className="mt-1 text-[10px] text-slate-500">
          When set, the material-flow sankey attributes this line's consumption
          to the matching routing operation.
        </p>
      </Field>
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
