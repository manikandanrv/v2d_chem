/**
 * V2D-MMI · MMI-C — Stock Counts workflow page.
 *
 * State machine: PLANNED → IN_COUNT → VARIANCE_REVIEW → APPROVED →
 * POSTED → CLOSED, with cancel as the side path from any
 * non-terminal pre-POSTED state. The ``review`` transition
 * pre-computes per-line ``variance_qty := counted - system`` so
 * approvers see the deltas without doing the math.
 *
 * Per MMI-C scope: FROZEN unused this phase, ``post`` flips
 * status only (variance → ADJUST txns ship later).
 */

import { useMemo, useState } from "react";

import { ApiError } from "@/api/client";
import {
  StockCountLineOut,
  StockCountOut,
  StockCountScope,
  StockCountStatus,
  useApproveStockCount,
  useCancelStockCount,
  useCloseStockCount,
  useCreateStockCount,
  useCreateStockCountLine,
  useLocations,
  usePostStockCount,
  useProductVariants,
  useReopenStockCount,
  useReviewStockCount,
  useStartStockCount,
  useStockCountLines,
  useStockCounts,
  useUoms,
  useUpdateStockCountLine,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


const STATUS_TONE: Record<StockCountStatus, string> = {
  PLANNED: "bg-slate-100 text-slate-700",
  IN_COUNT: "bg-amber-100 text-amber-800",
  FROZEN: "bg-blue-100 text-blue-800",
  VARIANCE_REVIEW: "bg-purple-100 text-purple-800",
  APPROVED: "bg-sky-100 text-sky-800",
  POSTED: "bg-emerald-100 text-emerald-800",
  CLOSED: "bg-slate-200 text-slate-700",
  CANCELLED: "bg-rose-50 text-rose-700",
};


export function StockCountsPage() {
  const counts = useStockCounts();
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<StockCountOut | null>(null);

  const locations = useLocations();
  const locationCodeById = useMemo(() => {
    const m = new Map<string, string>();
    locations.data?.forEach((l) => m.set(l.id, l.code));
    return m;
  }, [locations.data]);

  return (
    <section className="space-y-4">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Stock counts</h1>
          <p className="text-sm text-slate-500">
            Physical-count documents (FULL · CYCLE · BLIND). Status flow:
            PLANNED → IN_COUNT → VARIANCE_REVIEW → APPROVED → POSTED → CLOSED.
            Variance-driven adjustment txns ship in a follow-up phase.
          </p>
        </div>
        <Button onClick={() => setCreating(true)}>New count</Button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <Th>Number</Th>
              <Th>Location</Th>
              <Th>Scope</Th>
              <Th>Status</Th>
              <Th>Counted</Th>
              <Th>Posted</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {counts.data?.map((sc) => (
              <tr key={sc.id}>
                <Td className="font-medium">{sc.number}</Td>
                <Td>{locationCodeById.get(sc.location_id) ?? sc.location_id.slice(0, 6)}</Td>
                <Td>{sc.scope}</Td>
                <Td><StatusBadge status={sc.status} /></Td>
                <Td>{sc.counted_at ? new Date(sc.counted_at).toLocaleDateString() : "—"}</Td>
                <Td>{sc.posted_at ? new Date(sc.posted_at).toLocaleDateString() : "—"}</Td>
                <Td>
                  <Button variant="outline" size="sm" onClick={() => setSelected(sc)}>
                    Open
                  </Button>
                </Td>
              </tr>
            ))}
            {counts.data?.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-slate-500">
                  No counts yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {creating && <CreateCountDialog onClose={() => setCreating(false)} />}
      {selected && (
        <CountDetailDrawer
          sc={selected}
          onClose={() => setSelected(null)}
        />
      )}
    </section>
  );
}


function StatusBadge({ status }: { status: StockCountStatus }) {
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_TONE[status]}`}>
      {status}
    </span>
  );
}


function CreateCountDialog({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const locations = useLocations();
  const create = useCreateStockCount();
  const [number, setNumber] = useState(`SC-${Date.now().toString(36).toUpperCase()}`);
  const [locationId, setLocationId] = useState("");
  const [scope, setScope] = useState<StockCountScope>("CYCLE");

  async function onSave() {
    try {
      await create.mutateAsync({ number, location_id: locationId, scope });
      toast.success("Stock count created (PLANNED).");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title="New stock count"
      onClose={onClose}
      primaryLabel={create.isPending ? "Saving…" : "Create"}
      primaryDisabled={!number || !locationId || create.isPending}
      onPrimary={onSave}
    >
      <Field label="Document number">
        <Input value={number} onChange={(e) => setNumber(e.target.value)} />
      </Field>
      <Field label="Location">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={locationId}
          onChange={(e) => setLocationId(e.target.value)}
        >
          <option value="">— select —</option>
          {locations.data?.map((l) => (
            <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
          ))}
        </select>
      </Field>
      <Field label="Scope">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={scope}
          onChange={(e) => setScope(e.target.value as StockCountScope)}
        >
          {(["FULL", "CYCLE", "BLIND"] as StockCountScope[]).map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
      </Field>
    </Modal>
  );
}


function CountDetailDrawer({
  sc,
  onClose,
}: {
  sc: StockCountOut;
  onClose: () => void;
}) {
  const toast = useToast();
  const variants = useProductVariants();
  const uoms = useUoms();
  const lines = useStockCountLines();
  const addLine = useCreateStockCountLine();
  const patchLine = useUpdateStockCountLine();

  const start = useStartStockCount();
  const review = useReviewStockCount();
  const approve = useApproveStockCount();
  const postCount = usePostStockCount();
  const close = useCloseStockCount();
  const cancel = useCancelStockCount();
  const reopen = useReopenStockCount();

  const scLines = useMemo(
    () => (lines.data ?? []).filter((ln) => ln.stock_count_id === sc.id),
    [lines.data, sc.id],
  );
  const variantCodeById = useMemo(() => {
    const m = new Map<string, string>();
    variants.data?.forEach((v) => m.set(v.id, v.code));
    return m;
  }, [variants.data]);
  const uomCodeById = useMemo(() => {
    const m = new Map<string, string>();
    uoms.data?.forEach((u) => m.set(u.id, u.code));
    return m;
  }, [uoms.data]);

  const isPlanned = sc.status === "PLANNED";
  const isInCount = sc.status === "IN_COUNT";
  const isVarianceReview = sc.status === "VARIANCE_REVIEW";
  const canAddLines = isPlanned || isInCount;
  // MMI-UX1: VARIANCE_REVIEW also unlocks counted-qty edits so an
  // operator can correct a wrong reading after Reopen.
  const canEditCounted = isInCount || isVarianceReview;

  const [draft, setDraft] = useState<{ variant: string; system: string; uom: string }>({
    variant: "", system: "", uom: "",
  });

  async function run(label: string, fn: () => Promise<unknown>, opts?: { keepOpen?: boolean }) {
    try {
      await fn();
      toast.success(`${label} — done.`);
      if (!opts?.keepOpen) onClose();
    } catch (err) {
      if ((err as ApiError).status === 409) {
        toast.error((err as ApiError).message);
      } else {
        toast.errorFromApi(err);
      }
    }
  }

  async function onAddLine() {
    if (!draft.variant || !draft.system || !draft.uom) {
      toast.error("Pick variant, qty, and UoM.");
      return;
    }
    try {
      await addLine.mutateAsync({
        stock_count_id: sc.id,
        product_variant_id: draft.variant,
        system_qty: draft.system,
        primary_uom_id: draft.uom,
      });
      setDraft({ variant: "", system: "", uom: "" });
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function onCountedChange(ln: StockCountLineOut, counted: string) {
    if (counted === "" || isNaN(Number(counted))) return;
    const counted_qty = counted;
    const variance_qty = String(Number(counted_qty) - Number(ln.system_qty));
    try {
      await patchLine.mutateAsync({
        id: ln.id,
        // MMI-UX1: keep variance_qty in lockstep so VARIANCE_REVIEW
        // edits (post-reopen) re-stamp the delta the next post will
        // emit.
        patch: { counted_qty, variance_qty },
      });
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal open title={`${sc.number} · ${sc.status}`} onClose={onClose} hideFooter size="lg">
      <div className="space-y-3 text-sm">
        <div className="flex items-center gap-2">
          <StatusBadge status={sc.status} />
          <span className="text-xs text-slate-500">{sc.scope}</span>
        </div>

        <div className="rounded border border-slate-200 bg-slate-50 p-3">
          <table className="w-full text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left">Variant</th>
                <th className="text-right">System</th>
                <th className="text-right">Counted</th>
                <th className="text-right">Variance</th>
              </tr>
            </thead>
            <tbody>
              {scLines.map((ln) => (
                <tr key={ln.id}>
                  <td>
                    {variantCodeById.get(ln.product_variant_id) ?? ln.product_variant_id.slice(0, 6)}
                  </td>
                  <td className="text-right">
                    {ln.system_qty} {uomCodeById.get(ln.primary_uom_id)}
                  </td>
                  <td className="text-right">
                    {canEditCounted ? (
                      <Input
                        key={`${ln.id}-${ln.counted_qty ?? ""}`}
                        className="w-20 text-right"
                        defaultValue={ln.counted_qty ?? ""}
                        onBlur={(e) => onCountedChange(ln, e.target.value)}
                      />
                    ) : (
                      ln.counted_qty ?? "—"
                    )}
                  </td>
                  <td
                    className={`text-right ${
                      ln.variance_qty && Number(ln.variance_qty) !== 0
                        ? "font-medium text-rose-700"
                        : ""
                    }`}
                  >
                    {ln.variance_qty ?? "—"}
                  </td>
                </tr>
              ))}
              {scLines.length === 0 && (
                <tr>
                  <td colSpan={4} className="text-center text-slate-400 py-2">
                    No lines yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {canAddLines && (
          <div className="space-y-2 rounded border border-slate-200 bg-white p-3">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Add line
            </div>
            <div className="grid grid-cols-3 gap-2">
              <select
                className="rounded border border-slate-300 px-2 py-1 text-xs"
                value={draft.variant}
                onChange={(e) => setDraft((d) => ({ ...d, variant: e.target.value }))}
              >
                <option value="">Variant…</option>
                {variants.data?.map((v) => (
                  <option key={v.id} value={v.id}>{v.code}</option>
                ))}
              </select>
              <Input
                placeholder="System qty"
                value={draft.system}
                onChange={(e) => setDraft((d) => ({ ...d, system: e.target.value }))}
              />
              <select
                className="rounded border border-slate-300 px-2 py-1 text-xs"
                value={draft.uom}
                onChange={(e) => setDraft((d) => ({ ...d, uom: e.target.value }))}
              >
                <option value="">UoM…</option>
                {uoms.data?.map((u) => (
                  <option key={u.id} value={u.id}>{u.code}</option>
                ))}
              </select>
            </div>
            <Button variant="outline" size="sm" onClick={onAddLine}>
              + Add
            </Button>
          </div>
        )}

        <div className="flex flex-wrap gap-2 pt-2">
          {sc.status === "PLANNED" && (
            <Button size="sm" onClick={() => run("Started", () => start.mutateAsync(sc.id))}>
              Start counting
            </Button>
          )}
          {sc.status === "IN_COUNT" && (
            <Button size="sm" onClick={() => run("Ready for review", () => review.mutateAsync(sc.id))}>
              Move to review
            </Button>
          )}
          {sc.status === "VARIANCE_REVIEW" && (
            <Button size="sm" onClick={() => run("Approved", () => approve.mutateAsync(sc.id))}>
              Approve
            </Button>
          )}
          {sc.status === "APPROVED" && (
            <Button size="sm" onClick={() => run("Posted", () => postCount.mutateAsync(sc.id))}>
              Post → emit ADJUST txns
            </Button>
          )}
          {sc.status === "POSTED" && (
            <>
              <Button size="sm" onClick={() => run("Closed", () => close.mutateAsync(sc.id))}>
                Close
              </Button>
              <Button
                size="sm" variant="outline"
                onClick={() => run("Reopened", () => reopen.mutateAsync(sc.id))}
              >
                Reopen to correct
              </Button>
            </>
          )}
          {["PLANNED", "IN_COUNT", "VARIANCE_REVIEW", "APPROVED"].includes(sc.status) && (
            <Button
              size="sm" variant="destructive"
              onClick={() => run("Cancelled", () => cancel.mutateAsync(sc.id))}
            >
              Cancel this count
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={onClose} className="ml-auto">
            Close
          </Button>
        </div>
      </div>
    </Modal>
  );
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
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}
