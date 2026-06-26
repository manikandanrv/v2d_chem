/**
 * Phase B1 — create a new BOM header.
 *
 * Lines are added separately on the detail page via
 * ``AddBomLineModal``.
 */

import { useEffect, useState } from "react";

import {
  ProductVariantOut,
  useCreateBom,
  useProducts,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { VariantPicker } from "@/components/widgets/VariantPicker";

interface Props {
  open: boolean;
  onClose: (createdId?: string) => void;
}

export function CreateBomModal({ open, onClose }: Props) {
  const toast = useToast();
  const products = useProducts();
  const create = useCreateBom();

  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [variantId, setVariantId] = useState("");
  const [variant, setVariant] = useState<ProductVariantOut | null>(null);
  const [productId, setProductId] = useState("");
  const [outputQty, setOutputQty] = useState("1");
  const [isDefault, setIsDefault] = useState(false);

  useEffect(() => {
    if (!open) return;
    const suffix = Math.random().toString(36).slice(2, 5).toUpperCase();
    setCode(`BOM-${suffix}`);
    setName("");
    setVariantId("");
    setVariant(null);
    setProductId("");
    setOutputQty("1");
    setIsDefault(true);
  }, [open]);

  // Variant → product auto-fill
  useEffect(() => {
    if (variant && !productId) setProductId(variant.product_id);
  }, [variant, productId]);

  const canSubmit = Boolean(
    code && name && productId && Number(outputQty) > 0 && !create.isPending,
  );

  async function submit() {
    if (!canSubmit) return;
    try {
      const bom = await create.mutateAsync({
        code: code.trim(),
        name: name.trim(),
        product_id: productId,
        product_variant_id: variantId || undefined,
        output_qty: outputQty,
        is_default: isDefault,
      });
      toast.success(`BOM ${bom.code} created.`);
      onClose(bom.id);
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => onClose()}
      title="Create BOM"
      primaryLabel={create.isPending ? "Creating…" : "Create"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <div className="grid grid-cols-2 gap-2">
        <Field label="Code">
          <Input value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <Field label="Output qty">
          <Input
            type="number"
            step="any"
            min="0"
            value={outputQty}
            onChange={(e) => setOutputQty(e.target.value)}
          />
        </Field>
      </div>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Parent variant (sets product automatically)">
        <VariantPicker
          value={variantId}
          onChange={(id, v) => {
            setVariantId(id);
            setVariant(v ?? null);
            if (v) setProductId(v.product_id);
          }}
        />
      </Field>
      <Field label="Product (override)">
        <select
          value={productId}
          onChange={(e) => setProductId(e.target.value)}
          className="block h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">— pick a product —</option>
          {(products.data ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.code} · {p.name}
            </option>
          ))}
        </select>
      </Field>
      <label className="flex items-center gap-2 text-xs text-slate-600">
        <input
          type="checkbox"
          checked={isDefault}
          onChange={(e) => setIsDefault(e.target.checked)}
        />
        Mark as default BOM for this variant
      </label>
      <p className="rounded-md bg-slate-50 p-2 text-[11px] text-slate-500">
        Lines are added on the BOM detail panel after creation. Default BOMs
        are picked up by <code>create_production_order</code> when no explicit
        BOM is supplied.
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
