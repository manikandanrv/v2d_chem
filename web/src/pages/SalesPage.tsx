/**
 * Phase 5a.1 — Sales Order page.
 *
 * Master-detail layout (mirrors /production):
 *  - Left: list of every SO with status pill.
 *  - Right: header summary + lines table for the selected SO,
 *    with **+ Add line** opening the variant-picker modal.
 *
 * Shipments lane is a sibling tab so the operator can see / ship
 * outstanding deliveries without leaving the page. Phase 4b AR
 * Invoice is deep-linked from the shipment row.
 */

import { useMemo, useState } from "react";
import { Link } from "@tanstack/react-router";

import {
  SalesOrderOut,
  ShipmentOut,
  useConfirmSalesOrder,
  useCreditExposure,
  useCustomers,
  useDeleteSalesOrder,
  useDeleteSalesOrderLine,
  useProductVariants,
  useSalesOrderLines,
  useSalesOrders,
  useShipShipment,
  useShipments,
  useUoms,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toaster";
import { cn } from "@/lib/utils";

import { CreateSalesOrderModal } from "./sales/CreateSalesOrderModal";
import { CreateSoLineModal } from "./sales/CreateSoLineModal";

const SO_STATUS_VARIANT: Record<string, "active" | "pending" | "revoked"> = {
  DRAFT: "pending",
  CONFIRMED: "active",
  IN_PRODUCTION: "active",
  PARTIALLY_SHIPPED: "active",
  SHIPPED: "active",
  INVOICED: "active",
  CLOSED: "active",
  CANCELLED: "revoked",
};

const SHIP_STATUS_VARIANT: Record<string, "active" | "pending" | "revoked"> = {
  DRAFT: "pending",
  PICKED: "pending",
  SHIPPED: "active",
  DELIVERED: "active",
  CANCELLED: "revoked",
};

type Tab = "orders" | "shipments";

export function SalesPage() {
  const [tab, setTab] = useState<Tab>("orders");
  const [selectedSoId, setSelectedSoId] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  return (
    <section className="space-y-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Sales</h1>
          <p className="text-sm text-slate-500">
            Sales orders, lines (with customer-article auto-resolve), and
            shipments. Posting an invoice happens on{" "}
            <code className="font-mono">/finance · AR</code>.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
            <button
              className={`rounded px-3 py-1 ${tab === "orders" ? "bg-brand-600 text-white" : "text-slate-600"}`}
              onClick={() => setTab("orders")}
            >
              Orders
            </button>
            <button
              className={`rounded px-3 py-1 ${tab === "shipments" ? "bg-brand-600 text-white" : "text-slate-600"}`}
              onClick={() => setTab("shipments")}
            >
              Shipments
            </button>
          </div>
          <Link
            to="/sales/price-lists"
            className="text-xs text-brand-700 hover:underline"
          >
            Price lists →
          </Link>
          {tab === "orders" && (
            <Button size="sm" onClick={() => setShowCreate(true)}>
              + New SO
            </Button>
          )}
        </div>
      </header>

      {tab === "orders" && (
        <OrdersBoard
          selectedSoId={selectedSoId}
          setSelectedSoId={setSelectedSoId}
        />
      )}
      {tab === "shipments" && <ShipmentsBoard />}

      <CreateSalesOrderModal
        open={showCreate}
        onClose={(createdId) => {
          setShowCreate(false);
          if (createdId) setSelectedSoId(createdId);
        }}
      />
    </section>
  );
}

function OrdersBoard({
  selectedSoId,
  setSelectedSoId,
}: {
  selectedSoId: string | null;
  setSelectedSoId: (id: string | null) => void;
}) {
  const orders = useSalesOrders();
  const customers = useCustomers();

  const custMap = useMemo(() => {
    const m = new Map<string, string>();
    for (const c of customers.data ?? []) m.set(c.id, c.code);
    return m;
  }, [customers.data]);

  const sorted = useMemo(
    () =>
      [...(orders.data ?? [])].sort((a, b) =>
        (a.requested_delivery ?? "") < (b.requested_delivery ?? "") ? 1 : -1,
      ),
    [orders.data],
  );

  const selected = sorted.find((o) => o.id === selectedSoId) ?? sorted[0] ?? null;

  return (
    <div className="grid grid-cols-12 gap-4">
      <aside className="col-span-12 md:col-span-5 lg:col-span-4">
        <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
          <header className="border-b border-slate-200 px-3 py-2 text-xs font-medium text-slate-600">
            Sales orders ({sorted.length})
          </header>
          <ul className="max-h-[60vh] overflow-y-auto">
            {sorted.length === 0 && (
              <li className="px-3 py-6 text-center text-sm text-slate-500">
                No sales orders yet — click <strong>+ New SO</strong>.
              </li>
            )}
            {sorted.map((so) => (
              <li
                key={so.id}
                className={cn(
                  "cursor-pointer border-b border-slate-100 px-3 py-2 text-xs hover:bg-slate-50",
                  so.id === selected?.id && "bg-brand-50",
                )}
                onClick={() => setSelectedSoId(so.id)}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono font-medium">{so.number}</span>
                  <Badge variant={SO_STATUS_VARIANT[so.status] ?? "pending"}>
                    {so.status}
                  </Badge>
                </div>
                <div className="text-slate-500">
                  {custMap.get(so.customer_id) ?? "—"} · req{" "}
                  {so.requested_delivery ?? "—"} · {so.currency}{" "}
                  {Number(so.total_amount).toLocaleString()}
                </div>
              </li>
            ))}
          </ul>
        </div>
      </aside>

      <main className="col-span-12 md:col-span-7 lg:col-span-8">
        {selected ? (
          <SoDetail
            so={selected}
            customerCode={custMap.get(selected.customer_id) ?? "—"}
            onDeleted={() => setSelectedSoId(null)}
          />
        ) : (
          <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
            Pick an SO on the left.
          </div>
        )}
      </main>
    </div>
  );
}

function SoDetail({
  so,
  customerCode,
  onDeleted,
}: {
  so: SalesOrderOut;
  customerCode: string;
  onDeleted: () => void;
}) {
  const lines = useSalesOrderLines(so.id);
  const variants = useProductVariants();
  const uoms = useUoms();
  const exposure = useCreditExposure(so.customer_id);
  const confirm = useConfirmSalesOrder();
  const deleteSo = useDeleteSalesOrder();
  const deleteLine = useDeleteSalesOrderLine();
  const toast = useToast();
  const [showAdd, setShowAdd] = useState(false);

  const variantById = useMemo(() => {
    const m = new Map<string, string>();
    for (const v of variants.data ?? []) m.set(v.id, v.code);
    return m;
  }, [variants.data]);
  const uomById = useMemo(() => {
    const m = new Map<string, string>();
    for (const u of uoms.data ?? []) m.set(u.id, u.code);
    return m;
  }, [uoms.data]);

  const sortedLines = useMemo(
    () => [...(lines.data ?? [])].sort((a, b) => a.sequence - b.sequence),
    [lines.data],
  );
  const nextSequence = sortedLines.length > 0
    ? sortedLines[sortedLines.length - 1].sequence + 1
    : 1;
  const lineSubtotal = sortedLines.reduce(
    (acc, ln) => acc + Number(ln.line_total || 0),
    0,
  );

  return (
    <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="font-mono text-lg font-semibold text-slate-900">
              {so.number}
            </h2>
            <Badge variant={SO_STATUS_VARIANT[so.status] ?? "pending"}>
              {so.status}
            </Badge>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            {customerCode} · {so.currency} · req {so.requested_delivery ?? "—"} ·
            promised {so.promised_delivery ?? "—"}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {so.status === "DRAFT" && sortedLines.length > 0 && (
            <ConfirmSoButton
              soId={so.id}
              soNumber={so.number}
              soTotal={lineSubtotal}
              exposure={exposure.data}
              onConfirm={async (override) => {
                try {
                  await confirm.mutateAsync({ id: so.id, override_credit: override });
                  toast.success(`SO ${so.number} confirmed.`);
                } catch (e) {
                  toast.errorFromApi(e);
                }
              }}
              pending={confirm.isPending}
            />
          )}
          {so.status === "DRAFT" && (
            <Button size="sm" onClick={() => setShowAdd(true)}>
              + Add line
            </Button>
          )}
          {so.status === "DRAFT" && (
            <Button
              size="sm"
              variant="destructive"
              disabled={deleteSo.isPending}
              onClick={async () => {
                if (!window.confirm(`Delete SO ${so.number}? Lines will be removed too.`)) return;
                try {
                  await deleteSo.mutateAsync(so.id);
                  toast.success(`Deleted ${so.number}`);
                  onDeleted();
                } catch (e) {
                  toast.errorFromApi(e);
                }
              }}
            >
              Delete SO
            </Button>
          )}
        </div>
      </header>

      {exposure.data && exposure.data.credit_limit !== null && (
        <CreditExposureStrip
          exposure={exposure.data}
          additionalSo={so.status === "DRAFT" ? lineSubtotal : 0}
        />
      )}

      {sortedLines.length === 0 ? (
        <p className="m-4 rounded-md border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
          No lines yet. Click <strong>+ Add line</strong> to add one.
        </p>
      ) : (
        <table className="w-full text-xs">
          <thead className="text-slate-500">
            <tr>
              <th className="px-2 py-1 text-left">#</th>
              <th className="px-2 py-1 text-left">Variant</th>
              <th className="px-2 py-1 text-left">Customer art.</th>
              <th className="px-2 py-1 text-right">Qty</th>
              <th className="px-2 py-1 text-right">Shipped</th>
              <th className="px-2 py-1 text-left">UoM</th>
              <th className="px-2 py-1 text-right">Unit price</th>
              <th className="px-2 py-1 text-right">Line total</th>
              <th className="px-2 py-1 text-right"></th>
            </tr>
          </thead>
          <tbody>
            {sortedLines.map((ln) => (
              <tr key={ln.id} className="border-t border-slate-100">
                <td className="px-2 py-1 text-slate-400">{ln.sequence}</td>
                <td className="px-2 py-1 font-mono">
                  {variantById.get(ln.product_variant_id) ?? "—"}
                </td>
                <td className="px-2 py-1 text-slate-500">
                  {ln.customer_article ?? "—"}
                </td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(ln.qty_ordered).toLocaleString()}
                </td>
                <td className="px-2 py-1 text-right tabular-nums text-emerald-700">
                  {Number(ln.qty_shipped).toLocaleString()}
                </td>
                <td className="px-2 py-1">{uomById.get(ln.uom_id) ?? "—"}</td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(ln.unit_price).toLocaleString()}
                </td>
                <td className="px-2 py-1 text-right font-medium tabular-nums">
                  {Number(ln.line_total).toLocaleString()}
                </td>
                <td className="px-2 py-1 text-right">
                  {so.status === "DRAFT" && Number(ln.qty_shipped) === 0 && (
                    <button
                      onClick={async () => {
                        if (!window.confirm(`Delete line #${ln.sequence}?`)) return;
                        try {
                          await deleteLine.mutateAsync(ln.id);
                          toast.success("Line deleted.");
                        } catch (e) {
                          toast.errorFromApi(e);
                        }
                      }}
                      className="rounded border border-rose-200 px-2 py-0.5 text-[11px] text-rose-600 hover:bg-rose-50"
                    >
                      Delete
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td colSpan={7} className="px-2 py-2 text-right text-xs font-medium text-slate-600">
                Subtotal
              </td>
              <td className="px-2 py-2 text-right text-sm font-semibold tabular-nums text-slate-900">
                {lineSubtotal.toLocaleString()}
              </td>
              <td />
            </tr>
          </tfoot>
        </table>
      )}

      <CreateSoLineModal
        open={showAdd}
        onClose={() => setShowAdd(false)}
        salesOrderId={so.id}
        customerId={so.customer_id}
        nextSequence={nextSequence}
      />
    </div>
  );
}

function ShipmentsBoard() {
  const shipments = useShipments();
  const orders = useSalesOrders();
  const ship = useShipShipment();
  const toast = useToast();

  const soNumberById = useMemo(() => {
    const m = new Map<string, string>();
    for (const so of orders.data ?? []) m.set(so.id, so.number);
    return m;
  }, [orders.data]);

  const sorted = useMemo(
    () =>
      [...(shipments.data ?? [])].sort((a, b) =>
        (a.shipped_date ?? "") < (b.shipped_date ?? "") ? 1 : -1,
      ),
    [shipments.data],
  );

  if (sorted.length === 0) {
    return (
      <p className="rounded-md border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
        No shipments yet. Create one via{" "}
        <code className="font-mono">POST /sales/shipments</code> after a confirmed SO.
      </p>
    );
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
      <table className="w-full text-xs">
        <thead className="text-slate-500">
          <tr>
            <th className="px-2 py-1 text-left">Number</th>
            <th className="px-2 py-1 text-left">SO</th>
            <th className="px-2 py-1 text-left">Shipped</th>
            <th className="px-2 py-1 text-center">Status</th>
            <th className="px-2 py-1 text-right"></th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((s: ShipmentOut) => (
            <tr key={s.id} className="border-t border-slate-100">
              <td className="px-2 py-1 font-mono">{s.number}</td>
              <td className="px-2 py-1 font-mono">
                {soNumberById.get(s.sales_order_id) ?? "—"}
              </td>
              <td className="px-2 py-1">{s.shipped_date ?? "—"}</td>
              <td className="px-2 py-1 text-center">
                <Badge variant={SHIP_STATUS_VARIANT[s.status] ?? "pending"}>
                  {s.status}
                </Badge>
              </td>
              <td className="px-2 py-1 text-right">
                {s.status === "DRAFT" && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={ship.isPending}
                    onClick={async () => {
                      try {
                        await ship.mutateAsync(s.id);
                        toast.success(`Shipment ${s.number} shipped.`);
                      } catch (e) {
                        toast.errorFromApi(e);
                      }
                    }}
                  >
                    Ship
                  </Button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ConfirmSoButton({
  soId,
  soNumber,
  soTotal,
  exposure,
  onConfirm,
  pending,
}: {
  soId: string;
  soNumber: string;
  soTotal: number;
  exposure: ReturnType<typeof useCreditExposure>["data"];
  onConfirm: (override: boolean) => void | Promise<void>;
  pending: boolean;
}) {
  // Compute whether this confirm would breach the limit purely
  // client-side so the button can show "Confirm + override" up
  // front (server still authoritative). Limit=null → unrestricted
  // (no override badge needed).
  const limit = exposure?.credit_limit ? Number(exposure.credit_limit) : null;
  const existing = exposure ? Number(exposure.exposure) : 0;
  const wouldBreach = limit !== null && existing + soTotal > limit;
  void soId;
  void soNumber;

  if (wouldBreach) {
    return (
      <div className="flex items-center gap-2">
        <span
          className="rounded-md border border-rose-200 bg-rose-50 px-2 py-1 text-[11px] text-rose-700"
          title={`existing ${existing.toLocaleString()} + SO ${soTotal.toLocaleString()} > limit ${limit.toLocaleString()}`}
        >
          credit breach · gap{" "}
          {(existing + soTotal - limit).toLocaleString()}
        </span>
        <Button
          size="sm"
          variant="destructive"
          disabled={pending}
          onClick={() => {
            if (
              window.confirm(
                `Confirm SO with credit override? gap = ${(
                  existing + soTotal -
                  limit
                ).toLocaleString()}`,
              )
            ) {
              void onConfirm(true);
            }
          }}
        >
          Confirm + override
        </Button>
      </div>
    );
  }
  return (
    <Button size="sm" disabled={pending} onClick={() => onConfirm(false)}>
      Confirm
    </Button>
  );
}

function CreditExposureStrip({
  exposure,
  additionalSo,
}: {
  exposure: NonNullable<ReturnType<typeof useCreditExposure>["data"]>;
  additionalSo: number;
}) {
  const limit = Number(exposure.credit_limit ?? 0);
  const existing = Number(exposure.exposure);
  const projected = existing + additionalSo;
  const pctExisting = limit > 0 ? Math.min(100, (existing / limit) * 100) : 0;
  const pctIncremental = limit > 0 ? Math.min(100 - pctExisting, (additionalSo / limit) * 100) : 0;
  const breach = projected > limit;
  return (
    <div className="border-b border-slate-200 bg-slate-50 px-4 py-2 text-[11px]">
      <div className="flex flex-wrap items-center justify-between gap-2 text-slate-600">
        <span>
          Credit · open AR{" "}
          <strong className="tabular-nums">
            {Number(exposure.open_ar).toLocaleString()}
          </strong>{" "}
          · open SO{" "}
          <strong className="tabular-nums">
            {Number(exposure.open_so).toLocaleString()}
          </strong>{" "}
          {additionalSo > 0 && (
            <>
              · this SO{" "}
              <strong className="tabular-nums text-amber-700">
                +{additionalSo.toLocaleString()}
              </strong>{" "}
            </>
          )}
          / limit{" "}
          <strong className="tabular-nums">{limit.toLocaleString()}</strong>
        </span>
        <span
          className={
            breach
              ? "font-semibold text-rose-700"
              : projected / Math.max(1, limit) > 0.8
              ? "font-semibold text-amber-700"
              : "text-emerald-700"
          }
        >
          {breach
            ? `breached by ${(projected - limit).toLocaleString()}`
            : `available ${Math.max(0, limit - projected).toLocaleString()}`}
        </span>
      </div>
      <div className="mt-1 flex h-2 w-full overflow-hidden rounded bg-slate-200">
        <div
          className="h-2 bg-brand-600"
          style={{ width: `${pctExisting}%` }}
          title={`existing exposure ${existing.toLocaleString()}`}
        />
        <div
          className={`h-2 ${breach ? "bg-rose-500" : "bg-amber-400"}`}
          style={{ width: `${pctIncremental}%` }}
          title={`this SO adds ${additionalSo.toLocaleString()}`}
        />
      </div>
    </div>
  );
}
