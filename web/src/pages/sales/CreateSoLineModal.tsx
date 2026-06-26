/**
 * Phase 5a.1 — Add Sales-Order Line modal.
 *
 * Uses the shared ``VariantPicker`` (Phase C-vp) so the clerk can
 * type the customer's part number and have the picker resolve to
 * the internal ``product_variant``.
 */

import { useEffect, useState } from "react";

import {
  ProductVariantOut,
  ResolvePriceOut,
  SalesOrderLineCreateIn,
  useCreateSalesOrderLine,
  useResolvePrice,
  useUoms,
} from "@/api/queries";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { VariantPicker } from "@/components/widgets/VariantPicker";

interface Props {
  open: boolean;
  onClose: () => void;
  salesOrderId: string;
  customerId: string;
  nextSequence: number;
}

export function CreateSoLineModal({
  open,
  onClose,
  salesOrderId,
  customerId,
  nextSequence,
}: Props) {
  const toast = useToast();
  const uoms = useUoms();
  const create = useCreateSalesOrderLine();
  const resolvePrice = useResolvePrice();

  const [variantId, setVariantId] = useState("");
  const [variant, setVariant] = useState<ProductVariantOut | null>(null);
  const [qty, setQty] = useState("1");
  const [uomId, setUomId] = useState("");
  const [price, setPrice] = useState("0");
  const [resolved, setResolved] = useState<ResolvePriceOut | null>(null);
  const [priceTouched, setPriceTouched] = useState(false);

  useEffect(() => {
    if (!open) return;
    setVariantId("");
    setVariant(null);
    setQty("1");
    setUomId("");
    setPrice("0");
    setResolved(null);
    setPriceTouched(false);
  }, [open]);

  // Default UoM = variant base UoM
  useEffect(() => {
    if (variant && !uomId) setUomId(variant.base_uom_id);
  }, [variant, uomId]);

  // Phase 5a.2 — auto-resolve price when (variant, qty) settle and the
  // user hasn't manually edited the price yet.
  useEffect(() => {
    if (!variantId || !customerId || !qty || Number(qty) <= 0) {
      setResolved(null);
      return;
    }
    let cancelled = false;
    resolvePrice
      .mutateAsync({
        customer_id: customerId,
        product_variant_id: variantId,
        qty,
      })
      .then((out) => {
        if (cancelled) return;
        setResolved(out);
        if (!priceTouched && out.effective_unit_price) {
          setPrice(out.effective_unit_price);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [variantId, customerId, qty]);

  const canSubmit = Boolean(
    variantId && uomId && Number(qty) > 0 && !create.isPending,
  );

  async function submit() {
    if (!canSubmit) return;
    const lineTotal = (Number(qty) * Number(price)).toFixed(4);
    const body: SalesOrderLineCreateIn = {
      sales_order_id: salesOrderId,
      sequence: nextSequence,
      product_variant_id: variantId,
      qty_ordered: qty,
      uom_id: uomId,
      unit_price: price,
      line_total: lineTotal,
    };
    try {
      await create.mutateAsync(body);
      toast.success(`Line added (qty ${qty}).`);
      onClose();
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Add SO line"
      primaryLabel={create.isPending ? "Adding…" : "Add line"}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
    >
      <Field label="Variant">
        <VariantPicker
          value={variantId}
          onChange={(id, v) => {
            setVariantId(id);
            setVariant(v ?? null);
            if (v) setUomId(v.base_uom_id);
          }}
          customerId={customerId}
          autoFocus
        />
        <p className="mt-1 text-[10px] text-slate-500">
          Search by code, name, or this customer's part number.
        </p>
      </Field>
      <div className="grid grid-cols-3 gap-2">
        <Field label="Qty">
          <Input
            type="number"
            min="0"
            step="any"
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
        <Field label="Unit price">
          <Input
            type="number"
            step="any"
            value={price}
            onChange={(e) => {
              setPrice(e.target.value);
              setPriceTouched(true);
            }}
          />
        </Field>
      </div>
      {resolved && resolved.source !== "no_match" && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 p-2 text-[11px] text-emerald-700">
          <strong>Auto-priced</strong> from{" "}
          <code className="font-mono">{resolved.price_list_code}</code> ·{" "}
          {resolved.source === "customer_list" ? "customer-specific" : "default"} list
          {resolved.discount_pct && Number(resolved.discount_pct) > 0 && (
            <> · {Number(resolved.discount_pct).toFixed(1)}% discount</>
          )}
          {resolved.min_qty_tier && Number(resolved.min_qty_tier) > 0 && (
            <> · qty-tier ≥ {Number(resolved.min_qty_tier).toLocaleString()}</>
          )}
          {priceTouched && (
            <span className="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-amber-800">
              overridden
            </span>
          )}
        </div>
      )}
      {resolved && resolved.source === "no_match" && (
        <div className="rounded-md border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-700">
          No matching price list — enter the unit price manually.
        </div>
      )}
      <div className="rounded-md bg-slate-50 p-2 text-[11px] text-slate-500">
        Line total ={" "}
        <strong className="tabular-nums text-slate-700">
          {(Number(qty || 0) * Number(price || 0)).toLocaleString()}
        </strong>{" "}
        {variant?.base_uom_id ? `(${variant.code})` : ""}
      </div>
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
