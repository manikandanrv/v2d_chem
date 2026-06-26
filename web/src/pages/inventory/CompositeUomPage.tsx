/**
 * Composite (pack) UoM setup — MMI-PACKUOM.
 *
 * Two parts:
 *   1. Define composite units and their factor to a base unit
 *      ("1 BAG = 25 KG"). New units can be created inline.
 *   2. Assign a per-item pack UoM so on-hand balances are shown as
 *      "N bags + M kg loose".
 *
 * Stock is always stored in the item's base UoM; these definitions only
 * drive conversion on movements and the bags+loose presentation.
 */

import { useMemo, useState } from "react";

import {
  type UomConversionOut,
  useCreateUom,
  useCreateUomConversion,
  useDeleteUomConversion,
  useProductVariants,
  useUoms,
  useUomConversions,
  useUpdateProductVariant,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";

const selectCls =
  "rounded border border-slate-300 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-brand";

export function CompositeUomPage() {
  const toast = useToast();
  const uoms = useUoms();
  const conversions = useUomConversions();
  const variants = useProductVariants();
  const createUom = useCreateUom();
  const createConv = useCreateUomConversion();
  const deleteConv = useDeleteUomConversion();
  const updateVariant = useUpdateProductVariant();

  const uomById = useMemo(
    () => new Map((uoms.data ?? []).map((u) => [u.id, u])),
    [uoms.data],
  );

  // --- composite-conversion form state ---
  const [fromUom, setFromUom] = useState("");
  const [toUom, setToUom] = useState("");
  const [factor, setFactor] = useState("");

  // --- new-unit form state ---
  const [newCode, setNewCode] = useState("");
  const [newName, setNewName] = useState("");
  const [newDim, setNewDim] = useState("MASS");

  const addConversion = async () => {
    if (!fromUom || !toUom || !factor) {
      toast.error("Pick both units and a factor.");
      return;
    }
    if (fromUom === toUom) {
      toast.error("Composite and base unit must differ.");
      return;
    }
    if (Number(factor) <= 0) {
      toast.error("Factor must be greater than zero.");
      return;
    }
    try {
      await createConv.mutateAsync({ from_uom_id: fromUom, to_uom_id: toUom, factor });
      setFactor("");
      toast.success("Conversion saved.");
    } catch (e) {
      toast.error(`Could not save: ${(e as Error).message}`);
    }
  };

  const addUnit = async () => {
    if (!newCode.trim() || !newName.trim()) {
      toast.error("Code and name are required.");
      return;
    }
    try {
      await createUom.mutateAsync({
        code: newCode.trim().toUpperCase(),
        name: newName.trim(),
        dimension: newDim,
      });
      setNewCode("");
      setNewName("");
      toast.success("Unit created.");
    } catch (e) {
      toast.error(`Could not create: ${(e as Error).message}`);
    }
  };

  const setPackUom = async (variantId: string, packUomId: string | null) => {
    try {
      await updateVariant.mutateAsync({ id: variantId, body: { pack_uom_id: packUomId } });
      toast.success("Pack unit updated.");
    } catch (e) {
      toast.error(`Could not update: ${(e as Error).message}`);
    }
  };

  // Only global (item-agnostic) conversions are managed on this screen.
  const globalConversions = (conversions.data ?? []).filter((c) => c.product_variant_id == null);

  return (
    <div className="space-y-6 p-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Composite units</h1>
        <p className="text-sm text-slate-500">
          Define pack units and how many base units they hold (e.g. 1 BAG = 25 KG), then
          assign a pack unit to each item. Stock stays in the base unit; the app shows it as
          "N packs + loose".
        </p>
      </div>

      {/* --- Conversions --- */}
      <section className="rounded-lg border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-100 px-4 py-3 text-sm font-medium text-slate-700">
          Pack ↔ base conversions
        </div>
        <div className="flex flex-wrap items-end gap-2 border-b border-slate-100 px-4 py-3">
          <label className="flex flex-col gap-1 text-xs text-slate-500">
            1 of (pack unit)
            <select className={selectCls} value={fromUom} onChange={(e) => setFromUom(e.target.value)}>
              <option value="">— pack unit —</option>
              {(uoms.data ?? []).map((u) => (
                <option key={u.id} value={u.id}>
                  {u.code} · {u.name}
                </option>
              ))}
            </select>
          </label>
          <span className="pb-2 text-slate-400">=</span>
          <label className="flex flex-col gap-1 text-xs text-slate-500">
            factor
            <Input
              type="number"
              value={factor}
              onChange={(e) => setFactor(e.target.value)}
              className="w-24"
              placeholder="25"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-500">
            of (base unit)
            <select className={selectCls} value={toUom} onChange={(e) => setToUom(e.target.value)}>
              <option value="">— base unit —</option>
              {(uoms.data ?? []).map((u) => (
                <option key={u.id} value={u.id}>
                  {u.code} · {u.name}
                </option>
              ))}
            </select>
          </label>
          <Button onClick={addConversion} disabled={createConv.isPending}>
            Add
          </Button>
        </div>
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <th className="px-4 py-2 text-left font-medium text-slate-500">Pack unit</th>
              <th className="px-4 py-2 text-left font-medium text-slate-500">Equals</th>
              <th className="px-4 py-2 text-left font-medium text-slate-500">Base unit</th>
              <th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {globalConversions.length === 0 ? (
              <tr>
                <td colSpan={4} className="px-4 py-6 text-center text-slate-500">
                  No conversions yet.
                </td>
              </tr>
            ) : (
              globalConversions.map((c: UomConversionOut) => (
                <tr key={c.id}>
                  <td className="px-4 py-2 font-mono text-[12px]">
                    {uomById.get(c.from_uom_id)?.code ?? c.from_uom_id.slice(0, 8)}
                  </td>
                  <td className="px-4 py-2 text-slate-600">
                    1 = {Number(c.factor).toLocaleString()}{" "}
                    {uomById.get(c.to_uom_id)?.code ?? ""}
                  </td>
                  <td className="px-4 py-2 font-mono text-[12px]">
                    {uomById.get(c.to_uom_id)?.code ?? c.to_uom_id.slice(0, 8)}
                  </td>
                  <td className="px-4 py-2 text-right">
                    <Button
                      variant="ghost"
                      onClick={() => deleteConv.mutate(c.id)}
                      disabled={deleteConv.isPending}
                    >
                      Delete
                    </Button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      {/* --- New unit --- */}
      <section className="rounded-lg border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-100 px-4 py-3 text-sm font-medium text-slate-700">
          Create a new unit
        </div>
        <div className="flex flex-wrap items-end gap-2 px-4 py-3">
          <label className="flex flex-col gap-1 text-xs text-slate-500">
            Code
            <Input
              value={newCode}
              onChange={(e) => setNewCode(e.target.value)}
              className="w-28"
              placeholder="BAG"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-500">
            Name
            <Input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              className="w-48"
              placeholder="Bag (25 kg)"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-500">
            Dimension
            <select className={selectCls} value={newDim} onChange={(e) => setNewDim(e.target.value)}>
              {["MASS", "LENGTH", "COUNT", "AREA", "VOLUME", "TIME"].map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </label>
          <Button onClick={addUnit} disabled={createUom.isPending}>
            Create unit
          </Button>
        </div>
      </section>

      {/* --- Per-item pack UoM --- */}
      <section className="rounded-lg border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-100 px-4 py-3 text-sm font-medium text-slate-700">
          Item pack units
        </div>
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <th className="px-4 py-2 text-left font-medium text-slate-500">Item</th>
              <th className="px-4 py-2 text-left font-medium text-slate-500">Base unit</th>
              <th className="px-4 py-2 text-left font-medium text-slate-500">Pack unit</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {(variants.data ?? []).map((v) => (
              <tr key={v.id}>
                <td className="px-4 py-2">
                  <div className="font-mono text-[12px] text-slate-900">{v.code}</div>
                  <div className="text-xs text-slate-500">{v.name}</div>
                </td>
                <td className="px-4 py-2 font-mono text-[12px] text-slate-600">
                  {uomById.get(v.base_uom_id)?.code ?? "—"}
                </td>
                <td className="px-4 py-2">
                  <select
                    className={selectCls}
                    value={v.pack_uom_id ?? ""}
                    onChange={(e) => setPackUom(v.id, e.target.value || null)}
                  >
                    <option value="">— none —</option>
                    {(uoms.data ?? [])
                      .filter((u) => u.id !== v.base_uom_id)
                      .map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.code}
                        </option>
                      ))}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
