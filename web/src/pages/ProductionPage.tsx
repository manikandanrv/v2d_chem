/**
 * Production board — Phase 3d.
 *
 * Layout: master MO list on the left, detail panel on the right.
 * Picking an MO loads its operations and exposes the actions a
 * supervisor needs:
 *
 *   - Release a DRAFT MO  → POST /production/orders/{id}/release
 *   - Complete an op      → POST /production/operations/complete
 *
 * Polling every 8 s keeps the surface fresh as shop-floor MES
 * captures advance the underlying state. Real-time push (SSE / WS)
 * is a follow-up; polling sidesteps server-side fan-out plumbing
 * for v1.
 */

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  MoStatus,
  OperationStatus,
  ProductionOperationOut,
  ProductionOrderOut,
  useCompleteOperation,
  useLocations,
  useMachines,
  useProductionOperations,
  useProductionOrders,
  useProducts,
  useReleaseOrder,
  useRequestMaterialsFromOrder,
  useDeleteProductionOrder,
  useWorkCenters,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { cn } from "@/lib/utils";
import { CreateOrderModal } from "./production/CreateOrderModal";
import { MaterialIssuesPage } from "./production/MaterialIssuesPage";
import { OutputsPage } from "./production/OutputsPage";
import { MaterialFlowDrawer } from "./production/MaterialFlowDrawer";
import { ProductionGantt } from "./production/ProductionGantt";
import { RouteCriticalPathDrawer } from "./production/RouteCriticalPathDrawer";
import { SubcontractPage } from "./production/SubcontractPage";

type ProductionTab = "list" | "gantt" | "materials" | "outputs" | "subcontract";

const MO_FILTERS: Array<{ key: "ALL" | MoStatus; }> = [
  { key: "ALL" },
  { key: "DRAFT" },
  { key: "RELEASED" },
  { key: "IN_PROCESS" },
  { key: "COMPLETED" },
];

export function ProductionPage() {
  const { t } = useTranslation();
  const orders = useProductionOrders();
  const products = useProducts();
  const wcs = useWorkCenters();

  const [view, setView] = useState<ProductionTab>("list");
  const [filter, setFilter] = useState<"ALL" | MoStatus>("ALL");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  const filtered = useMemo(() => {
    const all = orders.data ?? [];
    if (filter === "ALL") return all;
    return all.filter((o) => o.status === filter);
  }, [orders.data, filter]);

  // Auto-select the first row whenever the filtered list changes and
  // the current selection is no longer visible.
  const visibleSelection = useMemo(() => {
    if (selectedId && filtered.some((o) => o.id === selectedId)) return selectedId;
    return filtered[0]?.id ?? null;
  }, [selectedId, filtered]);

  const productByVariant = useMemo(() => {
    // Phase 1 MOs are keyed on product_variant_id; we surface the
    // top-level product code by walking the products list. The
    // variants endpoint exists separately but is overkill for the
    // board summary — supervisors recognise their products by code.
    const m = new Map<string, string>();
    products.data?.forEach((p) => m.set(p.id, p.code));
    return m;
  }, [products.data]);

  const wcByCenter = useMemo(() => {
    const m = new Map<string, string>();
    wcs.data?.forEach((w) => m.set(w.id, w.code));
    return m;
  }, [wcs.data]);

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">{t("production.title")}</h1>
          <p className="mt-1 text-sm text-slate-500">{t("production.subtitle")}</p>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-xs text-slate-400">{t("production.refreshing")}</span>
          <Button size="sm" onClick={() => setShowCreate(true)}>
            + New MO
          </Button>
        </div>
      </header>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        {MO_FILTERS.map(({ key }) => (
          <button
            key={key}
            onClick={() => setFilter(key)}
            className={`rounded-full px-3 py-1 text-xs font-medium transition ${
              filter === key
                ? "bg-brand-600 text-white"
                : "bg-white text-slate-600 hover:bg-slate-100 border border-slate-200"
            }`}
          >
            {key === "ALL" ? "All" : t(`production.moStatus.${key}`)}
          </button>
        ))}
        <div className="ml-auto flex rounded-md border border-slate-200 bg-white p-0.5 text-xs">
          <ViewTab tab="list" current={view} onChange={setView}>
            List
          </ViewTab>
          <ViewTab tab="gantt" current={view} onChange={setView}>
            Gantt
          </ViewTab>
          <ViewTab tab="materials" current={view} onChange={setView}>
            Materials
          </ViewTab>
          <ViewTab tab="outputs" current={view} onChange={setView}>
            Outputs
          </ViewTab>
          <ViewTab tab="subcontract" current={view} onChange={setView}>
            Subcontract
          </ViewTab>
        </div>
      </div>

      <div className="mt-4">
        {view === "list" && (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_2fr]">
            <OrdersList
              orders={filtered}
              productByVariant={productByVariant}
              selectedId={visibleSelection}
              onSelect={setSelectedId}
            />
            <DetailPane
              order={filtered.find((o) => o.id === visibleSelection) ?? null}
              wcByCenter={wcByCenter}
            />
          </div>
        )}
        {view === "gantt" && <ProductionGantt filter={filter} />}
        {view === "materials" && <MaterialIssuesPage />}
        {view === "outputs" && <OutputsPage />}
        {view === "subcontract" && <SubcontractPage />}
      </div>

      <CreateOrderModal open={showCreate} onClose={() => setShowCreate(false)} />
    </section>
  );
}

function ViewTab({
  tab,
  current,
  onChange,
  children,
}: {
  tab: ProductionTab;
  current: ProductionTab;
  onChange: (t: ProductionTab) => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={() => onChange(tab)}
      className={cn(
        "rounded px-3 py-1",
        current === tab ? "bg-brand-600 text-white" : "text-slate-600",
      )}
    >
      {children}
    </button>
  );
}

function OrdersList({
  orders,
  productByVariant,
  selectedId,
  onSelect,
}: {
  orders: ProductionOrderOut[];
  productByVariant: Map<string, string>;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50">
          <tr>
            <Th>{t("production.number")}</Th>
            <Th>{t("production.product")}</Th>
            <Th>{t("production.qty")}</Th>
            <Th>{t("production.statusLabel")}</Th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {orders.map((o) => {
            const isSelected = o.id === selectedId;
            return (
              <tr
                key={o.id}
                className={`cursor-pointer ${isSelected ? "bg-brand-50" : "hover:bg-slate-50"}`}
                onClick={() => onSelect(o.id)}
              >
                <Td className="font-medium">{o.number}</Td>
                <Td className="text-slate-600">
                  {productByVariant.get(o.product_variant_id) ?? o.product_variant_id.slice(0, 8)}
                </Td>
                <Td className="tabular-nums">
                  {fmtQty(o.qty_produced)} / {fmtQty(o.qty_planned)}
                </Td>
                <Td>
                  <MoBadge status={o.status} />
                </Td>
              </tr>
            );
          })}
          {orders.length === 0 && (
            <tr>
              <td colSpan={4} className="px-4 py-6 text-center text-slate-500">
                No orders yet.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function DetailPane({
  order,
  wcByCenter,
}: {
  order: ProductionOrderOut | null;
  wcByCenter: Map<string, string>;
}) {
  const { t } = useTranslation();
  const toast = useToast();
  const release = useReleaseOrder();
  const deleteMo = useDeleteProductionOrder();
  const ops = useProductionOperations(order?.id);
  const [showRouteCp, setShowRouteCp] = useState(false);
  const [showMaterialFlow, setShowMaterialFlow] = useState(false);
  // MMI-X — auto-MR from the PO's BoM.
  const [requestMaterialsOpen, setRequestMaterialsOpen] = useState(false);

  if (!order) {
    return (
      <div className="flex items-center justify-center rounded-lg border border-dashed border-slate-300 bg-white p-12 text-sm text-slate-500">
        {t("production.noSelection")}
      </div>
    );
  }

  async function onRelease() {
    if (!order) return;
    try {
      await release.mutateAsync(order.id);
      toast.success(t("masters.saved"));
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
      <header className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
        <div>
          <div className="text-sm font-semibold text-slate-900">{order.number}</div>
          <div className="text-xs text-slate-500">
            {fmtRange(order.planned_start, order.planned_end)}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <MoBadge status={order.status} />
          {order.status !== "DRAFT" && (
            <>
              <Button size="sm" variant="outline" onClick={() => setShowRouteCp(true)}>
                Route critical path
              </Button>
              <Button size="sm" variant="outline" onClick={() => setShowMaterialFlow(true)}>
                Material flow
              </Button>
            </>
          )}
          {/* MMI-X — Request materials from BoM. Available on
              every status; supervisors usually fire it once the
              MO is RELEASED, but DRAFT is also legal so a planner
              can stage the MR before the floor commits. */}
          <Button
            size="sm" variant="outline"
            onClick={() => setRequestMaterialsOpen(true)}
          >
            Request materials from BoM
          </Button>
          {order.status === "DRAFT" && (
            <Button size="sm" onClick={onRelease} disabled={release.isPending}>
              {t("production.release")}
            </Button>
          )}
          {order.status === "DRAFT" && (
            <Button
              size="sm"
              variant="destructive"
              disabled={deleteMo.isPending}
              onClick={async () => {
                if (!window.confirm(`Delete MO ${order.number}? Only DRAFT MOs can be deleted.`)) return;
                try {
                  await deleteMo.mutateAsync(order.id);
                  toast.success(`Deleted ${order.number}`);
                } catch (e) {
                  toast.errorFromApi(e);
                }
              }}
            >
              Delete MO
            </Button>
          )}
        </div>
      </header>
      <RouteCriticalPathDrawer
        poId={showRouteCp ? order.id : undefined}
        poNumber={order.number}
        open={showRouteCp}
        onClose={() => setShowRouteCp(false)}
      />
      <MaterialFlowDrawer
        poId={showMaterialFlow ? order.id : undefined}
        poNumber={order.number}
        open={showMaterialFlow}
        onClose={() => setShowMaterialFlow(false)}
      />
      {requestMaterialsOpen && (
        <RequestMaterialsDialog
          order={order}
          onClose={() => setRequestMaterialsOpen(false)}
        />
      )}
      <div className="px-4 py-3">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          {t("production.operations")}
        </h2>
        <div className="mt-2 overflow-hidden rounded-md border border-slate-100">
          <table className="min-w-full divide-y divide-slate-100 text-sm">
            <thead className="bg-slate-50">
              <tr>
                <Th>#</Th>
                <Th>Code</Th>
                <Th>Work centre</Th>
                <Th>Qty (good / planned)</Th>
                <Th>{t("production.statusLabel")}</Th>
                <Th>{""}</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {ops.data?.map((op) => (
                <OperationRow
                  key={op.id}
                  op={op}
                  wcCode={op.work_center_id ? wcByCenter.get(op.work_center_id) ?? "—" : "—"}
                />
              ))}
              {(ops.data?.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-4 text-center text-xs text-slate-500">
                    No operations.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function OperationRow({ op, wcCode }: { op: ProductionOperationOut; wcCode: string }) {
  const { t } = useTranslation();
  const toast = useToast();
  const [expanded, setExpanded] = useState(false);
  const [qtyGood, setQtyGood] = useState(op.qty_planned);
  const [qtyScrap, setQtyScrap] = useState("0");
  const [note, setNote] = useState("");
  const complete = useCompleteOperation();

  async function submit() {
    try {
      await complete.mutateAsync({
        production_operation_id: op.id,
        qty_good: qtyGood,
        qty_scrap: qtyScrap || undefined,
        note: note || undefined,
      });
      toast.success(t("masters.saved"));
      setExpanded(false);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <>
      <tr>
        <Td className="text-slate-500 tabular-nums">{op.sequence}</Td>
        <Td className="font-medium">{op.code}</Td>
        <Td className="text-slate-600">{wcCode}</Td>
        <Td className="tabular-nums">
          {fmtQty(op.qty_good)} / {fmtQty(op.qty_planned)}
        </Td>
        <Td>
          <OpBadge status={op.status} />
        </Td>
        <Td className="text-right">
          {op.status !== "COMPLETED" && (
            <Button size="sm" variant="outline" onClick={() => setExpanded((v) => !v)}>
              {t("production.completeOp")}
            </Button>
          )}
        </Td>
      </tr>
      {expanded && (
        <tr className="bg-slate-50">
          <td colSpan={6} className="px-4 py-3">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
              <Field label={t("production.completeOpQtyGood")}>
                <Input
                  inputMode="decimal"
                  value={qtyGood}
                  onChange={(e) => setQtyGood(e.target.value)}
                />
              </Field>
              <Field label={t("production.completeOpQtyScrap")}>
                <Input
                  inputMode="decimal"
                  value={qtyScrap}
                  onChange={(e) => setQtyScrap(e.target.value)}
                />
              </Field>
              <Field label={t("production.completeOpNote")} wide>
                <Input value={note} onChange={(e) => setNote(e.target.value)} />
              </Field>
            </div>
            <div className="mt-3 flex justify-end gap-2">
              <Button size="sm" variant="outline" onClick={() => setExpanded(false)}>
                Cancel
              </Button>
              <Button size="sm" onClick={submit} disabled={complete.isPending}>
                {t("production.completeOpSubmit")}
              </Button>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

// --- helpers --------------------------------------------------------------

function MoBadge({ status }: { status: MoStatus }) {
  const { t } = useTranslation();
  const variant: "default" | "active" | "pending" | "revoked" =
    status === "RELEASED" || status === "IN_PROCESS"
      ? "active"
      : status === "DRAFT"
      ? "pending"
      : status === "CANCELLED"
      ? "revoked"
      : "default";
  return <Badge variant={variant}>{t(`production.moStatus.${status}`)}</Badge>;
}

function OpBadge({ status }: { status: OperationStatus }) {
  const { t } = useTranslation();
  const variant: "default" | "active" | "pending" | "revoked" =
    status === "IN_PROGRESS"
      ? "active"
      : status === "PENDING"
      ? "pending"
      : status === "BLOCKED"
      ? "revoked"
      : "default";
  return <Badge variant={variant}>{t(`production.opStatus.${status}`)}</Badge>;
}

function Th({ children }: { children: React.ReactNode }) {
  return (
    <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
      {children}
    </th>
  );
}

function Td({ children, className }: { children: React.ReactNode; className?: string }) {
  return <td className={`px-4 py-2 align-middle ${className ?? ""}`}>{children}</td>;
}

function Field({
  label,
  children,
  wide,
}: {
  label: string;
  children: React.ReactNode;
  wide?: boolean;
}) {
  return (
    <label className={`block text-xs ${wide ? "md:col-span-2" : ""}`}>
      <span className="mb-1 block font-medium text-slate-600">{label}</span>
      {children}
    </label>
  );
}

function fmtQty(value: string) {
  // Backend serializes Decimal as a string (e.g. "100.000000"). Trim
  // trailing zeros + dot for display so the board doesn't look like
  // scientific data.
  if (!value) return "0";
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  return n.toLocaleString(undefined, { maximumFractionDigits: 3 });
}

function fmtRange(start: string | null, end: string | null) {
  if (!start && !end) return "—";
  return `${start ?? "?"} → ${end ?? "?"}`;
}



function RequestMaterialsDialog({
  order,
  onClose,
}: {
  order: ProductionOrderOut;
  onClose: () => void;
}) {
  const toast = useToast();
  const locations = useLocations();
  const machines = useMachines();
  const request = useRequestMaterialsFromOrder();
  const [requestFrom, setRequestFrom] = useState("");
  const [supplyFrom, setSupplyFrom] = useState("");
  const [machineId, setMachineId] = useState("");

  async function onSave() {
    if (!requestFrom) {
      toast.error("Pick a consuming location.");
      return;
    }
    try {
      const mr = await request.mutateAsync({
        id: order.id,
        body: {
          request_from_location_id: requestFrom,
          supply_from_location_id: supplyFrom || undefined,
          machine_id: machineId || undefined,
        },
      });
      toast.success(
        `Created ${mr.number} · ${mr.lines.length} line(s) · DRAFT — review on Material Requests.`,
      );
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title={`Request materials for ${order.number}`}
      onClose={onClose}
      size="lg"
      primaryLabel={request.isPending ? "Creating…" : "Create DRAFT request"}
      primaryDisabled={!requestFrom || request.isPending}
      onPrimary={onSave}
      secondaryLabel="Don't create"
    >
      <div className="space-y-3 text-sm">
        <p className="text-slate-600">
          Walks the production order's BoM and emits a DRAFT
          material request with one line per component, scaled by{" "}
          <strong>qty_planned ({order.qty_planned}) × scrap_pct</strong>.
          The MR plugs into the standard Submit → Approve → Reserve
          → Issue → Close workflow.
        </p>
        <label className="block">
          <span className="mb-1 block text-xs font-medium uppercase tracking-wide text-slate-500">
            Consuming location (request from)
          </span>
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={requestFrom}
            onChange={(e) => setRequestFrom(e.target.value)}
          >
            <option value="">— select —</option>
            {locations.data?.map((l) => (
              <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="mb-1 block text-xs font-medium uppercase tracking-wide text-slate-500">
            Supply location (optional — required before Reserve)
          </span>
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={supplyFrom}
            onChange={(e) => setSupplyFrom(e.target.value)}
          >
            <option value="">— pick later —</option>
            {locations.data?.map((l) => (
              <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="mb-1 block text-xs font-medium uppercase tracking-wide text-slate-500">
            Machine (optional)
          </span>
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={machineId}
            onChange={(e) => setMachineId(e.target.value)}
          >
            <option value="">— none —</option>
            {machines.data?.map((m) => (
              <option key={m.id} value={m.id}>{m.code} · {m.name}</option>
            ))}
          </select>
        </label>
      </div>
    </Modal>
  );
}
