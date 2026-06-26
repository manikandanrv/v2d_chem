/**
 * Phase 5a.2 — `/sales/price-lists` page.
 *
 * List + detail with header summary + entries table. Lets the
 * sales-ops user define customer-specific or default lists, add
 * variant entries with qty-break tiers, and confirm the resolver
 * picks them up via the auto-pricing hook on SO line creation.
 */

import { useMemo, useState } from "react";

import {
  PriceListEntryOut,
  PriceListOut,
  useCustomers,
  useDeletePriceList,
  useDeletePriceListEntry,
  useProductVariants,
  usePriceListEntries,
  usePriceLists,
  useUpdatePriceList,
  useUpdatePriceListEntry,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { cn } from "@/lib/utils";

import { AddPriceEntryModal } from "./sales/AddPriceEntryModal";
import { CreatePriceListModal } from "./sales/CreatePriceListModal";

const STATUS_VARIANT: Record<string, "active" | "pending" | "revoked"> = {
  ACTIVE: "active",
  DRAFT: "pending",
  ARCHIVED: "revoked",
};

export function PriceListsPage() {
  const lists = usePriceLists();
  const customers = useCustomers();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  const custMap = useMemo(() => {
    const m = new Map<string, string>();
    for (const c of customers.data ?? []) m.set(c.id, c.code);
    return m;
  }, [customers.data]);

  const sorted = useMemo(
    () => [...(lists.data ?? [])].sort((a, b) => a.code.localeCompare(b.code)),
    [lists.data],
  );
  const selected = sorted.find((l) => l.id === selectedId) ?? sorted[0] ?? null;

  return (
    <section className="space-y-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Sales · Price lists</h1>
          <p className="text-sm text-slate-500">
            Customer-specific and default price lists. The SO line resolver
            picks the most-specific (list, entry) match — customer over default,
            variant-specific entry over list-wide, largest qty-tier ≤ requested
            qty wins.
          </p>
        </div>
        <Button size="sm" onClick={() => setShowCreate(true)}>
          + New price list
        </Button>
      </header>

      <div className="grid grid-cols-12 gap-4">
        <aside className="col-span-12 md:col-span-5 lg:col-span-4">
          <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
            <header className="border-b border-slate-200 px-3 py-2 text-xs font-medium text-slate-600">
              Price lists ({sorted.length})
            </header>
            <ul className="max-h-[60vh] overflow-y-auto">
              {sorted.length === 0 && (
                <li className="px-3 py-6 text-center text-sm text-slate-500">
                  No price lists yet — click <strong>+ New price list</strong>.
                </li>
              )}
              {sorted.map((l) => (
                <li
                  key={l.id}
                  className={cn(
                    "cursor-pointer border-b border-slate-100 px-3 py-2 text-xs hover:bg-slate-50",
                    l.id === selected?.id && "bg-brand-50",
                  )}
                  onClick={() => setSelectedId(l.id)}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-medium">{l.code}</span>
                    <Badge variant={STATUS_VARIANT[l.status] ?? "pending"}>
                      {l.status}
                    </Badge>
                  </div>
                  <div className="text-slate-600">{l.name}</div>
                  <div className="text-slate-500">
                    {l.customer_id
                      ? `customer ${custMap.get(l.customer_id) ?? "?"}`
                      : l.is_default
                      ? "default fallback"
                      : "default"}{" "}
                    · {l.currency}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </aside>

        <main className="col-span-12 md:col-span-7 lg:col-span-8">
          {selected ? (
            <PriceListDetail
              list={selected}
              customerCode={selected.customer_id ? custMap.get(selected.customer_id) ?? "—" : null}
              onDeleted={() => setSelectedId(null)}
            />
          ) : (
            <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
              Pick a list on the left.
            </div>
          )}
        </main>
      </div>

      <CreatePriceListModal
        open={showCreate}
        onClose={(createdId) => {
          setShowCreate(false);
          if (createdId) setSelectedId(createdId);
        }}
      />
    </section>
  );
}

function PriceListDetail({
  list,
  customerCode,
  onDeleted,
}: {
  list: PriceListOut;
  customerCode: string | null;
  onDeleted: () => void;
}) {
  const entries = usePriceListEntries(list.id);
  const variants = useProductVariants();
  const toast = useToast();
  const updateList = useUpdatePriceList();
  const deleteList = useDeletePriceList();
  const updateEntry = useUpdatePriceListEntry();
  const deleteEntry = useDeletePriceListEntry();
  const [showAdd, setShowAdd] = useState(false);
  const [editingList, setEditingList] = useState(false);
  const [editEntry, setEditEntry] = useState<PriceListEntryOut | null>(null);

  const variantById = useMemo(() => {
    const m = new Map<string, string>();
    for (const v of variants.data ?? []) m.set(v.id, v.code);
    return m;
  }, [variants.data]);

  const sortedEntries = useMemo(
    () =>
      [...(entries.data ?? [])].sort((a, b) => {
        const ac = variantById.get(a.product_variant_id ?? "") ?? "";
        const bc = variantById.get(b.product_variant_id ?? "") ?? "";
        if (ac !== bc) return ac.localeCompare(bc);
        return Number(a.min_qty) - Number(b.min_qty);
      }),
    [entries.data, variantById],
  );

  return (
    <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="font-mono text-lg font-semibold text-slate-900">{list.code}</h2>
            <Badge variant={STATUS_VARIANT[list.status] ?? "pending"}>{list.status}</Badge>
            {list.is_default && <Badge variant="active">default</Badge>}
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            {list.name} · {list.currency} ·{" "}
            {customerCode ? `customer ${customerCode}` : "all customers (default scope)"} ·
            valid {list.valid_from ?? "—"} → {list.valid_to ?? "—"}
          </p>
        </div>
        <div className="flex items-center gap-1.5">
          <Button size="sm" variant="outline" onClick={() => setEditingList(true)}>
            Edit list
          </Button>
          <Button
            size="sm"
            variant="destructive"
            disabled={deleteList.isPending}
            onClick={async () => {
              if (!window.confirm(`Delete price list "${list.code}"? This cannot be undone.`)) return;
              try {
                await deleteList.mutateAsync(list.id);
                toast.success(`Deleted ${list.code}`);
                onDeleted();
              } catch (err) {
                toast.errorFromApi(err);
              }
            }}
          >
            Delete
          </Button>
          <Button size="sm" onClick={() => setShowAdd(true)}>
            + Add entry
          </Button>
        </div>
      </header>

      {sortedEntries.length === 0 ? (
        <p className="m-4 rounded-md border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
          No entries yet. Click <strong>+ Add entry</strong> to add one.
        </p>
      ) : (
        <table className="w-full text-xs">
          <thead className="text-slate-500">
            <tr>
              <th className="px-2 py-1 text-left">Variant</th>
              <th className="px-2 py-1 text-right">Min qty</th>
              <th className="px-2 py-1 text-right">Unit price</th>
              <th className="px-2 py-1 text-right">Discount %</th>
              <th className="px-2 py-1 text-right">Effective</th>
              <th className="px-2 py-1 text-left">Valid window</th>
              <th className="px-2 py-1 text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {sortedEntries.map((e: PriceListEntryOut) => {
              const eff = (
                Number(e.unit_price) *
                (1 - Number(e.discount_pct) / 100)
              ).toFixed(4);
              return (
                <tr key={e.id} className="border-t border-slate-100">
                  <td className="px-2 py-1 font-mono">
                    {e.product_variant_id
                      ? variantById.get(e.product_variant_id) ?? "—"
                      : "(any variant)"}
                  </td>
                  <td className="px-2 py-1 text-right tabular-nums">
                    {Number(e.min_qty).toLocaleString()}
                  </td>
                  <td className="px-2 py-1 text-right tabular-nums">
                    {Number(e.unit_price).toLocaleString()}
                  </td>
                  <td className="px-2 py-1 text-right tabular-nums">
                    {Number(e.discount_pct).toFixed(2)}
                  </td>
                  <td className="px-2 py-1 text-right font-medium tabular-nums">
                    {Number(eff).toLocaleString()}
                  </td>
                  <td className="px-2 py-1 text-slate-500">
                    {e.valid_from ?? "—"} → {e.valid_to ?? "—"}
                  </td>
                  <td className="px-2 py-1 text-right">
                    <div className="flex justify-end gap-1">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setEditEntry(e)}
                      >
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="destructive"
                        disabled={deleteEntry.isPending}
                        onClick={async () => {
                          if (!window.confirm("Delete this entry?")) return;
                          try {
                            await deleteEntry.mutateAsync(e.id);
                            toast.success("Entry deleted");
                          } catch (err) {
                            toast.errorFromApi(err);
                          }
                        }}
                      >
                        Delete
                      </Button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      <AddPriceEntryModal
        open={showAdd}
        onClose={() => setShowAdd(false)}
        priceListId={list.id}
      />

      {editingList && (
        <EditListModal
          list={list}
          onClose={() => setEditingList(false)}
          onSave={async (body) => {
            try {
              await updateList.mutateAsync({ id: list.id, body });
              toast.success("Price list updated");
              setEditingList(false);
            } catch (err) {
              toast.errorFromApi(err);
            }
          }}
          busy={updateList.isPending}
        />
      )}

      {editEntry && (
        <EditEntryModal
          entry={editEntry}
          onClose={() => setEditEntry(null)}
          onSave={async (body) => {
            try {
              await updateEntry.mutateAsync({ id: editEntry.id, body });
              toast.success("Entry updated");
              setEditEntry(null);
            } catch (err) {
              toast.errorFromApi(err);
            }
          }}
          busy={updateEntry.isPending}
        />
      )}
    </div>
  );
}

function EditListModal({
  list,
  onClose,
  onSave,
  busy,
}: {
  list: PriceListOut;
  onClose: () => void;
  onSave: (body: Record<string, unknown>) => void;
  busy: boolean;
}) {
  const [name, setName] = useState(list.name);
  const [status, setStatus] = useState<string>(list.status);
  return (
    <Modal
      open
      title={`Edit ${list.code}`}
      onClose={onClose}
      primaryLabel={busy ? "Saving…" : "Save"}
      primaryDisabled={busy || !name.trim()}
      onPrimary={() => onSave({ name: name.trim(), status })}
    >
      <div className="space-y-3">
        <label className="block text-sm">
          <span className="mb-1 block font-medium text-slate-700">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="block text-sm">
          <span className="mb-1 block font-medium text-slate-700">Status</span>
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
          >
            <option value="DRAFT">DRAFT</option>
            <option value="ACTIVE">ACTIVE</option>
            <option value="ARCHIVED">ARCHIVED</option>
          </select>
        </label>
      </div>
    </Modal>
  );
}

function EditEntryModal({
  entry,
  onClose,
  onSave,
  busy,
}: {
  entry: PriceListEntryOut;
  onClose: () => void;
  onSave: (body: Record<string, unknown>) => void;
  busy: boolean;
}) {
  const [unitPrice, setUnitPrice] = useState(String(entry.unit_price));
  const [discountPct, setDiscountPct] = useState(String(entry.discount_pct));
  const [minQty, setMinQty] = useState(String(entry.min_qty));
  return (
    <Modal
      open
      title="Edit price-list entry"
      onClose={onClose}
      primaryLabel={busy ? "Saving…" : "Save"}
      primaryDisabled={busy}
      onPrimary={() =>
        onSave({
          unit_price: unitPrice,
          discount_pct: discountPct,
          min_qty: minQty,
        })
      }
    >
      <div className="grid grid-cols-3 gap-3">
        <label className="text-sm">
          <span className="mb-1 block font-medium text-slate-700">Min qty</span>
          <Input
            value={minQty}
            onChange={(e) => setMinQty(e.target.value)}
            inputMode="decimal"
          />
        </label>
        <label className="text-sm">
          <span className="mb-1 block font-medium text-slate-700">Unit price</span>
          <Input
            value={unitPrice}
            onChange={(e) => setUnitPrice(e.target.value)}
            inputMode="decimal"
          />
        </label>
        <label className="text-sm">
          <span className="mb-1 block font-medium text-slate-700">Discount %</span>
          <Input
            value={discountPct}
            onChange={(e) => setDiscountPct(e.target.value)}
            inputMode="decimal"
          />
        </label>
      </div>
    </Modal>
  );
}
