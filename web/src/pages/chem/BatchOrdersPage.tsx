/**
 * V2D-CHM · BMF — Batch orders.
 *
 * Lists batch orders and lets QA/production close a completed batch,
 * which materialises the output lot (in QUARANTINE), draws a retained
 * sample, writes genealogy, and opens a QA-release record.
 */

import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useBatchOrders, useCloseBatch, type BatchOrder } from "@/api/chemQueries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

export function BatchOrdersPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const orders = useBatchOrders();
  const close = useCloseBatch();

  const [closing, setClosing] = useState<BatchOrder | null>(null);
  const [yieldQty, setYieldQty] = useState("");
  const [shelf, setShelf] = useState("365");

  return (
    <section>
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">{t("nav.batchOrders")}</h1>
        <p className="text-sm text-slate-500">
          Controlled batch manufacturing — close a batch to draw a retained sample and open QA release.
        </p>
      </header>

      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-2">Number</th>
              <th className="px-4 py-2">Target qty</th>
              <th className="px-4 py-2">Status</th>
              <th className="px-4 py-2">Yield</th>
              <th className="px-4 py-2">Output lot</th>
              <th className="px-4 py-2"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {orders.data?.map((o) => (
              <tr key={o.id}>
                <td className="px-4 py-2 font-medium">{o.number}</td>
                <td className="px-4 py-2">{o.target_qty}</td>
                <td className="px-4 py-2">{o.status}</td>
                <td className="px-4 py-2">{o.actual_yield_qty ?? "—"}</td>
                <td className="px-4 py-2 font-mono text-xs">{o.output_lot_id?.slice(0, 8) ?? "—"}</td>
                <td className="px-4 py-2 text-right">
                  {["PLANNED", "RELEASED", "IN_PROGRESS"].includes(o.status) && (
                    <Button
                      size="sm"
                      onClick={() => {
                        setClosing(o);
                        setYieldQty(o.target_qty);
                      }}
                    >
                      Close batch
                    </Button>
                  )}
                </td>
              </tr>
            ))}
            {orders.data?.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                  No batch orders. Create one from an approved formula revision.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {closing && (
        <Modal
          open
          title={`Close batch ${closing.number}`}
          onClose={() => setClosing(null)}
          primaryLabel="Close batch"
          primaryDisabled={close.isPending}
          onPrimary={async () => {
            try {
              await close.mutateAsync({
                orderId: closing.id,
                body: { actual_yield_qty: yieldQty || null, shelf_life_days: Number(shelf) || null },
              });
              toast.success("Batch closed — QA release opened");
              setClosing(null);
            } catch (err) {
              toast.errorFromApi(err);
            }
          }}
        >
          <label className="block text-sm">
            <span className="text-slate-600">Actual yield qty</span>
            <Input value={yieldQty} onChange={(e) => setYieldQty(e.target.value)} />
          </label>
          <label className="block text-sm">
            <span className="text-slate-600">Shelf life (days)</span>
            <Input value={shelf} onChange={(e) => setShelf(e.target.value)} />
          </label>
        </Modal>
      )}
    </section>
  );
}
