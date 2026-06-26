/**
 * V2D-MMI · MMI-F — FIFO valuation layers.
 *
 * Reads ``/inventory/valuation/layers``. Filters by variant +
 * location + open_only. Each row shows the layer's receipt qty,
 * remaining qty, and unit cost — drains follow FIFO so the
 * oldest layer with remaining capacity is consumed next.
 *
 * Variance posting (variance → ADJUST → consumption row) lands
 * automatically because ``post_movement`` is the single hook.
 */

import { useMemo, useState } from "react";

import {
  ValuationLayerOut,
  useLocations,
  useProductVariants,
  useValuationLayers,
} from "@/api/queries";


export function ValuationLayersPage() {
  const [variantId, setVariantId] = useState("");
  const [locationId, setLocationId] = useState("");
  const [openOnly, setOpenOnly] = useState(true);

  const variants = useProductVariants();
  const locations = useLocations();
  const layers = useValuationLayers({
    variant_id: variantId || undefined,
    location_id: locationId || undefined,
    open_only: openOnly,
  });

  const variantCodeById = useMemo(() => {
    const m = new Map<string, string>();
    variants.data?.forEach((v) => m.set(v.id, v.code));
    return m;
  }, [variants.data]);
  const locCodeById = useMemo(() => {
    const m = new Map<string, string>();
    locations.data?.forEach((l) => m.set(l.id, l.code));
    return m;
  }, [locations.data]);

  const totalCost = useMemo(() => {
    return (layers.data ?? []).reduce(
      (sum, l) => sum + Number(l.remaining_qty) * Number(l.unit_cost),
      0,
    );
  }, [layers.data]);

  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Valuation layers (FIFO)</h1>
        <p className="text-sm text-slate-500">
          One bucket per receipt. Issues drain oldest-first;
          adjustments add or consume; transfers drain source and
          open a destination layer at weighted-average cost. Total
          inventory value below is computed across the current
          filter.
        </p>
      </header>

      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
        <Field label="Variant">
          <select
            className="rounded border border-slate-300 px-2 py-1"
            value={variantId}
            onChange={(e) => setVariantId(e.target.value)}
          >
            <option value="">— all —</option>
            {variants.data?.map((v) => (
              <option key={v.id} value={v.id}>{v.code}</option>
            ))}
          </select>
        </Field>
        <Field label="Location">
          <select
            className="rounded border border-slate-300 px-2 py-1"
            value={locationId}
            onChange={(e) => setLocationId(e.target.value)}
          >
            <option value="">— all —</option>
            {locations.data?.map((l) => (
              <option key={l.id} value={l.id}>{l.code}</option>
            ))}
          </select>
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={openOnly}
            onChange={(e) => setOpenOnly(e.target.checked)}
          />
          <span>Open only (hide exhausted)</span>
        </label>
        <div className="ml-auto text-sm">
          <span className="text-slate-500">Total inventory value (filtered):</span>{" "}
          <strong>{totalCost.toFixed(2)}</strong>
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <Th>Variant</Th>
              <Th>Location</Th>
              <Th align="right">Receipt qty</Th>
              <Th align="right">Remaining</Th>
              <Th align="right">Unit cost</Th>
              <Th>Currency</Th>
              <Th>Method</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {layers.data?.map((l) => (
              <Row key={l.id} layer={l}
                   variantCode={variantCodeById.get(l.product_variant_id)}
                   locationCode={locCodeById.get(l.location_id)} />
            ))}
            {layers.data?.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-slate-500">
                  No layers match this filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}


function Row({
  layer,
  variantCode,
  locationCode,
}: {
  layer: ValuationLayerOut;
  variantCode: string | undefined;
  locationCode: string | undefined;
}) {
  const exhausted = Number(layer.remaining_qty) === 0;
  return (
    <tr className={exhausted ? "opacity-60" : ""}>
      <td className="px-4 py-2 font-medium">
        {variantCode ?? layer.product_variant_id.slice(0, 6)}
      </td>
      <td className="px-4 py-2">{locationCode ?? layer.location_id.slice(0, 6)}</td>
      <td className="px-4 py-2 text-right">{layer.receipt_qty}</td>
      <td className="px-4 py-2 text-right">{layer.remaining_qty}</td>
      <td className="px-4 py-2 text-right">{layer.unit_cost}</td>
      <td className="px-4 py-2">{layer.currency_code}</td>
      <td className="px-4 py-2 text-xs text-slate-500">{layer.valuation_method}</td>
    </tr>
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
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-xs">
      <span className="mb-0.5 block font-medium uppercase tracking-wide text-slate-500">
        {label}
      </span>
      {children}
    </label>
  );
}
