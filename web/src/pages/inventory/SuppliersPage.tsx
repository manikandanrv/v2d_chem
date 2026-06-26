/**
 * V2D-MMI — Suppliers master.
 *
 * Moved from the legacy combined ``/masters/partners`` view because
 * suppliers belong to the Materials & Inventory flow (POs, GRNs,
 * subcontracting, 3-way match). The customer half lives at
 * ``/sales/customers`` under V2D-SNM.
 *
 * MMI-UX1: adds an "Items supplied" drawer per supplier so the
 * operator can record which variants this supplier provides,
 * with last unit price, currency, lead time, supplier part
 * number, and a preferred flag. A bulk-paste CSV box at the
 * top of the drawer accepts ``variant_code,price,lead_days``
 * rows for fast onboarding.
 */

import { useMemo, useState } from "react";

import {
  MaterialSupplierIn,
  MaterialSupplierOut,
  PartnerOut,
  ProductVariantOut,
  useCreateMaterialSupplier,
  useCreateSupplier,
  useDeleteMaterialSupplier,
  useDeleteSupplier,
  useMaterialsForSupplier,
  useProductVariants,
  useSuppliers,
  useUpdateMaterialSupplier,
  useUpdateSupplier,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

import { PartnerSurface } from "../partners/PartnerSurface";


export function SuppliersPage() {
  const list = useSuppliers();
  const create = useCreateSupplier();
  const update = useUpdateSupplier();
  const remove = useDeleteSupplier();

  const [itemsForSupplier, setItemsForSupplier] = useState<PartnerOut | null>(null);

  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Suppliers</h1>
        <p className="text-sm text-slate-500">
          The purchase-side party master. Click <strong>Items</strong>{" "}
          on any row to see + edit the materials this supplier
          provides, with last unit price + lead time.
        </p>
      </header>

      <PartnerSurface
        kind="Supplier"
        data={list.data ?? []}
        onCreate={(b) => create.mutateAsync(b)}
        onUpdate={(id, patch) => update.mutateAsync({ id, patch })}
        onDelete={(id) => remove.mutateAsync(id)}
        isPending={create.isPending || update.isPending || remove.isPending}
        extraRowAction={(supplier) => (
          <Button variant="outline" size="sm" onClick={() => setItemsForSupplier(supplier)}>
            Items
          </Button>
        )}
      />

      {itemsForSupplier && (
        <SupplierItemsDrawer
          supplier={itemsForSupplier}
          onClose={() => setItemsForSupplier(null)}
        />
      )}
    </section>
  );
}


function SupplierItemsDrawer({
  supplier,
  onClose,
}: {
  supplier: PartnerOut;
  onClose: () => void;
}) {
  const toast = useToast();
  const items = useMaterialsForSupplier(supplier.id);
  const variants = useProductVariants();
  const create = useCreateMaterialSupplier();
  const update = useUpdateMaterialSupplier();
  const remove = useDeleteMaterialSupplier();

  const variantById = useMemo(() => {
    const m = new Map<string, ProductVariantOut>();
    variants.data?.forEach((v) => m.set(v.id, v));
    return m;
  }, [variants.data]);
  const variantByCode = useMemo(() => {
    const m = new Map<string, ProductVariantOut>();
    variants.data?.forEach((v) => m.set(v.code, v));
    return m;
  }, [variants.data]);

  const [bulkCsv, setBulkCsv] = useState("");
  const [bulkBusy, setBulkBusy] = useState(false);
  const [draft, setDraft] = useState<{
    variantId: string;
    part: string;
    price: string;
    leadDays: string;
    preferred: boolean;
  }>({ variantId: "", part: "", price: "", leadDays: "", preferred: false });

  async function onAddRow() {
    if (!draft.variantId) {
      toast.error("Pick a variant.");
      return;
    }
    const body: MaterialSupplierIn = {
      product_variant_id: draft.variantId,
      supplier_id: supplier.id,
      supplier_part_number: draft.part || undefined,
      last_unit_price: draft.price || undefined,
      lead_time_days: draft.leadDays ? Number(draft.leadDays) : undefined,
      is_preferred: draft.preferred,
    };
    try {
      await create.mutateAsync(body);
      toast.success("Item linked.");
      setDraft({ variantId: "", part: "", price: "", leadDays: "", preferred: false });
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function togglePreferred(row: MaterialSupplierOut) {
    try {
      await update.mutateAsync({
        id: row.id, body: { is_preferred: !row.is_preferred },
      });
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function onRemove(row: MaterialSupplierOut) {
    try {
      await remove.mutateAsync(row.id);
      toast.success("Removed.");
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function onBulkImport() {
    const rows = bulkCsv
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line && !line.startsWith("#"))
      .map((line) => line.split(/\s*,\s*/));
    if (rows.length === 0) {
      toast.error("Paste at least one row.");
      return;
    }
    setBulkBusy(true);
    let ok = 0;
    let skipped = 0;
    for (const cols of rows) {
      const [code, price, leadDays, part] = cols;
      const variant = variantByCode.get(code);
      if (!variant) {
        skipped++;
        continue;
      }
      try {
        await create.mutateAsync({
          product_variant_id: variant.id,
          supplier_id: supplier.id,
          last_unit_price: price || undefined,
          lead_time_days: leadDays ? Number(leadDays) : undefined,
          supplier_part_number: part || undefined,
        });
        ok++;
      } catch {
        skipped++;
      }
    }
    setBulkBusy(false);
    if (ok > 0) toast.success(`Imported ${ok} item(s)${skipped > 0 ? `, skipped ${skipped}` : ""}.`);
    else toast.error(`Imported 0, skipped ${skipped}. Check variant codes.`);
    setBulkCsv("");
  }

  return (
    <Modal
      open
      title={`Items from ${supplier.code} · ${supplier.name}`}
      onClose={onClose}
      hideFooter
      size="xl"
    >
      <div className="space-y-4 text-sm">
        <div className="overflow-hidden rounded border border-slate-200">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-3 py-2 text-left">Variant</th>
                <th className="px-3 py-2 text-left">Supplier part #</th>
                <th className="px-3 py-2 text-right">Last unit price</th>
                <th className="px-3 py-2 text-right">Lead (days)</th>
                <th className="px-3 py-2 text-left">Currency</th>
                <th className="px-3 py-2 text-left">Preferred</th>
                <th className="px-3 py-2"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.data?.map((r) => {
                const v = variantById.get(r.product_variant_id);
                return (
                  <tr key={r.id}>
                    <td className="px-3 py-2 font-medium">
                      {v ? `${v.code} · ${v.name}` : r.product_variant_id.slice(0, 8)}
                    </td>
                    <td className="px-3 py-2">{r.supplier_part_number ?? "—"}</td>
                    <td className="px-3 py-2 text-right">{r.last_unit_price ?? "—"}</td>
                    <td className="px-3 py-2 text-right">{r.lead_time_days ?? "—"}</td>
                    <td className="px-3 py-2">{r.currency}</td>
                    <td className="px-3 py-2">
                      <button
                        onClick={() => togglePreferred(r)}
                        className={`rounded px-2 py-0.5 text-xs font-medium ${
                          r.is_preferred
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                        }`}
                      >
                        {r.is_preferred ? "Preferred" : "Make preferred"}
                      </button>
                    </td>
                    <td className="px-3 py-2">
                      <button
                        onClick={() => onRemove(r)}
                        className="text-xs text-rose-600 hover:underline"
                      >
                        Remove
                      </button>
                    </td>
                  </tr>
                );
              })}
              {items.data?.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-3 py-4 text-center text-slate-500">
                    No items linked to this supplier yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="rounded border border-slate-200 bg-slate-50 p-3">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">
            Add one item
          </div>
          <div className="grid grid-cols-5 gap-2">
            <select
              className="rounded border border-slate-300 px-2 py-1 text-sm"
              value={draft.variantId}
              onChange={(e) => setDraft((d) => ({ ...d, variantId: e.target.value }))}
            >
              <option value="">Variant…</option>
              {variants.data?.map((v) => (
                <option key={v.id} value={v.id}>{v.code}</option>
              ))}
            </select>
            <Input
              placeholder="Supplier part #"
              value={draft.part}
              onChange={(e) => setDraft((d) => ({ ...d, part: e.target.value }))}
            />
            <Input
              placeholder="Unit price"
              value={draft.price}
              onChange={(e) => setDraft((d) => ({ ...d, price: e.target.value }))}
            />
            <Input
              placeholder="Lead days"
              value={draft.leadDays}
              onChange={(e) => setDraft((d) => ({ ...d, leadDays: e.target.value }))}
            />
            <label className="flex items-center gap-2 text-xs">
              <input
                type="checkbox"
                checked={draft.preferred}
                onChange={(e) => setDraft((d) => ({ ...d, preferred: e.target.checked }))}
              />
              <span>Preferred</span>
            </label>
          </div>
          <div className="flex justify-end pt-2">
            <Button variant="outline" size="sm" onClick={onAddRow} disabled={create.isPending}>
              + Add item
            </Button>
          </div>
        </div>

        <div className="rounded border border-slate-200 bg-white p-3">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">
            Bulk import (paste CSV)
          </div>
          <p className="text-xs text-slate-500 mb-2">
            One row per line:{" "}
            <code>variant_code, unit_price, lead_days, supplier_part_number</code>.
            Empty columns OK. Lines starting with <code>#</code> are
            skipped. Unknown variant codes are reported in the
            toast.
          </p>
          <textarea
            className="w-full rounded border border-slate-300 p-2 text-xs font-mono"
            rows={5}
            placeholder="YRN-30s-V1, 120.50, 14, SP-001
FAB-PLAIN-V1, 80, 21,
# this line is a comment"
            value={bulkCsv}
            onChange={(e) => setBulkCsv(e.target.value)}
          />
          <div className="flex justify-end pt-2">
            <Button
              variant="outline" size="sm"
              onClick={onBulkImport}
              disabled={!bulkCsv.trim() || bulkBusy}
            >
              {bulkBusy ? "Importing…" : "Import rows"}
            </Button>
          </div>
        </div>

        <div className="flex justify-end pt-2">
          <Button variant="ghost" onClick={onClose}>Close</Button>
        </div>
      </div>
    </Modal>
  );
}
