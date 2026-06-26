/**
 * Phase 5a.2 — add a price-list entry.
 *
 * Variant is optional (NULL → list-wide catch-all). Qty-break tiers
 * are encoded by ``min_qty``: the resolver picks the largest
 * min_qty ≤ requested qty.
 */

import { useEffect, useState } from "react";

import {
  ProductVariantOut,
  PriceListEntryCreateIn,
  useCreatePriceListEntry,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { VariantPicker } from "@/components/widgets/VariantPicker";

interface Props {
  open: boolean;
  onClose: () => void;
  priceListId: string;
}

export function AddPriceEntryModal({ open, onClose, priceListId }: Props) {
  const toast = useToast();
  const create = useCreatePriceListEntry();

  const [variantId, setVariantId] = useState("");
  const [variant, setVariant] = useState<ProductVariantOut | null>(null);
  const [minQty, setMinQty] = useState("0");
  const [unitPrice, setUnitPrice] = useState("");
  const [discountPct, setDiscountPct] = useState("0");
  const [validFrom, setValidFrom] = useState("");
  const [validTo, setValidTo] = useState("");

  useEffect(() => {
    if (!open) return;
    setVariantId("");
    setVariant(null);
    setMinQty("0");
    setUnitPrice("");
    setDiscountPct("0");
    setValidFrom("");
    setValidTo("");
  }, [open]);

  const canSubmit = Boolean(unitPrice && Number(unitPrice) > 0 && !create.isPending);

  async function submit() {
    if (!canSubmit) return;
    const body: PriceListEntryCreateIn = {
      price_list_id: priceListId,
      unit_price: unitPrice,
      min_qty: minQty || "0",
      discount_pct: discountPct || "0",
    };
    if (variantId) body.product_variant_id = variantId;
    if (validFrom) body.valid_from = validFrom;
    if (validTo) body.valid_to = validTo;
    try {
      await create.mutateAsync(body);
      toast.success("Entry added.");
      onClose();
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Add price-list entry"
      primaryLabel={create.isPending ? "Adding…" : "Add entry"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <Field label="Variant (leave blank for list-wide catch-all)">
        <VariantPicker
          value={variantId}
          onChange={(id, v) => {
            setVariantId(id);
            setVariant(v ?? null);
          }}
        />
        {variant && (
          <p className="mt-1 text-[10px] text-slate-500">
            Selected: <span className="font-mono">{variant.code}</span> · {variant.name}
          </p>
        )}
      </Field>
      <div className="grid grid-cols-3 gap-2">
        <Field label="Min qty">
          <Input
            type="number"
            step="any"
            min="0"
            value={minQty}
            onChange={(e) => setMinQty(e.target.value)}
          />
        </Field>
        <Field label="Unit price">
          <Input
            type="number"
            step="any"
            min="0"
            value={unitPrice}
            onChange={(e) => setUnitPrice(e.target.value)}
          />
        </Field>
        <Field label="Discount %">
          <Input
            type="number"
            step="any"
            min="0"
            value={discountPct}
            onChange={(e) => setDiscountPct(e.target.value)}
          />
        </Field>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Valid from">
          <Input type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
        </Field>
        <Field label="Valid to">
          <Input type="date" value={validTo} onChange={(e) => setValidTo(e.target.value)} />
        </Field>
      </div>
      <p className="rounded-md bg-slate-50 p-2 text-[11px] text-slate-500">
        Effective price = <code>unit_price × (1 − discount_pct/100)</code>.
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
