/**
 * V2D-MMI — Stock Transfers page (MMI-UX1).
 *
 * Today's transfers are a single ``inventory_txn(kind=TRANSFER)``
 * that decrements the source location and increments the
 * destination atomically. This page is a focused form on top of
 * ``POST /inventory/movements`` — no new tables, no
 * in-transit / approval workflow yet (those ship later).
 *
 * Available-qty (from MMI-E) is shown alongside the source
 * location dropdown so the operator can see what's actually
 * movable before committing.
 */

import { useMemo, useState } from "react";

import { ApiError } from "@/api/client";
import {
  PostMovementIn,
  useBalances,
  useLocations,
  useLots,
  usePostMovement,
  useProductVariants,
  useUoms,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";


export function StockTransfersPage() {
  const toast = useToast();
  const variants = useProductVariants();
  const locations = useLocations();
  const lots = useLots();
  const uoms = useUoms();
  const balances = useBalances();
  const post = usePostMovement();

  const [variantId, setVariantId] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [destId, setDestId] = useState("");
  const [qty, setQty] = useState("");
  const [uomId, setUomId] = useState("");
  const [lotId, setLotId] = useState("");
  const [note, setNote] = useState("");

  const variantById = useMemo(() => {
    const m = new Map<string, string>();
    variants.data?.forEach((v) => m.set(v.id, v.code));
    return m;
  }, [variants.data]);
  const locById = useMemo(() => {
    const m = new Map<string, string>();
    locations.data?.forEach((l) => m.set(l.id, l.code));
    return m;
  }, [locations.data]);
  const uomById = useMemo(() => {
    const m = new Map<string, string>();
    uoms.data?.forEach((u) => m.set(u.id, u.code));
    return m;
  }, [uoms.data]);

  // Available at source = on_hand − reservation hold (from /balances).
  const sourceAvailable = useMemo(() => {
    if (!variantId || !sourceId) return null;
    const row = (balances.data ?? []).find(
      (b) => b.product_variant_id === variantId && b.location_id === sourceId,
    );
    return row?.available_qty ?? row?.qty_primary ?? "0";
  }, [balances.data, variantId, sourceId]);

  // Recent TRANSFER txns at the locations — fast at-a-glance log.
  const recentTransfers = useMemo(() => {
    return (balances.data ?? [])
      .filter((b) => Number(b.qty_primary) > 0)
      .slice(0, 12);
  }, [balances.data]);

  async function onTransfer() {
    if (!variantId || !sourceId || !destId || !qty || !uomId) {
      toast.error("Pick variant, source, destination, qty, and UoM.");
      return;
    }
    if (sourceId === destId) {
      toast.error("Source and destination must differ.");
      return;
    }
    const body: PostMovementIn = {
      kind: "TRANSFER",
      product_variant_id: variantId,
      location_id: destId,                  // destination
      counterparty_location_id: sourceId,   // source
      qty_primary: qty,
      primary_uom_id: uomId,
      lot_id: lotId || undefined,
      note: note || undefined,
    };
    try {
      await post.mutateAsync(body);
      toast.success("Transfer posted.");
      setQty("");
      setNote("");
    } catch (err) {
      if ((err as ApiError).status === 409) {
        toast.error((err as ApiError).message);
      } else {
        toast.errorFromApi(err);
      }
    }
  }

  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Stock transfers</h1>
        <p className="text-sm text-slate-500">
          Move stock between locations. One ``TRANSFER`` movement
          atomically decrements the source and increments the
          destination. FIFO valuation layers drain at source and
          reopen at the destination using weighted-average cost.
        </p>
      </header>

      <div className="grid gap-4 md:grid-cols-[1fr,360px]">
        <div className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Variant">
              <select
                className="w-full rounded border border-slate-300 px-2 py-1"
                value={variantId}
                onChange={(e) => setVariantId(e.target.value)}
              >
                <option value="">— select —</option>
                {variants.data?.map((v) => (
                  <option key={v.id} value={v.id}>{v.code} · {v.name}</option>
                ))}
              </select>
            </Field>
            <Field label="UoM">
              <select
                className="w-full rounded border border-slate-300 px-2 py-1"
                value={uomId}
                onChange={(e) => setUomId(e.target.value)}
              >
                <option value="">— select —</option>
                {uoms.data?.map((u) => (
                  <option key={u.id} value={u.id}>{u.code}</option>
                ))}
              </select>
            </Field>
            <Field label={`Source location ${sourceAvailable !== null ? `(avail ${sourceAvailable})` : ""}`}>
              <select
                className="w-full rounded border border-slate-300 px-2 py-1"
                value={sourceId}
                onChange={(e) => setSourceId(e.target.value)}
              >
                <option value="">— select —</option>
                {locations.data?.map((l) => (
                  <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
                ))}
              </select>
            </Field>
            <Field label="Destination location">
              <select
                className="w-full rounded border border-slate-300 px-2 py-1"
                value={destId}
                onChange={(e) => setDestId(e.target.value)}
              >
                <option value="">— select —</option>
                {locations.data?.filter((l) => l.id !== sourceId).map((l) => (
                  <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
                ))}
              </select>
            </Field>
            <Field label="Qty">
              <Input value={qty} onChange={(e) => setQty(e.target.value)} />
            </Field>
            <Field label="Lot (optional)">
              <select
                className="w-full rounded border border-slate-300 px-2 py-1"
                value={lotId}
                onChange={(e) => setLotId(e.target.value)}
              >
                <option value="">— any lot —</option>
                {lots.data?.filter((l) => !variantId || l.product_variant_id === variantId).map((l) => (
                  <option key={l.id} value={l.id}>{l.code}</option>
                ))}
              </select>
            </Field>
          </div>
          <Field label="Note (optional)">
            <Input value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <div className="flex justify-end">
            <Button onClick={onTransfer} disabled={post.isPending}>
              {post.isPending ? "Posting…" : "Post transfer"}
            </Button>
          </div>
        </div>

        <aside className="space-y-2 rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Current balances (top 12)
          </div>
          {recentTransfers.length === 0 && (
            <div className="text-xs text-slate-400">No balances yet.</div>
          )}
          {recentTransfers.map((b) => (
            <div key={b.id} className="flex items-baseline justify-between text-xs">
              <span>
                <strong>{variantById.get(b.product_variant_id) ?? "?"}</strong>{" "}
                @ {locById.get(b.location_id) ?? "?"}
              </span>
              <span className="text-slate-500">
                {b.qty_primary}{" "}
                {uomById.get(b.product_variant_id) ?? ""}
              </span>
            </div>
          ))}
        </aside>
      </div>
    </section>
  );
}


function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}
