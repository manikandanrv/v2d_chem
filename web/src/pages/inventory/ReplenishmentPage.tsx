/**
 * V2D-MMI · MMI-G — Replenishment suggestions.
 *
 * Reads ``inventory.replenishment_suggestion``. Operator can
 * refresh the engine, filter by status / urgency, acknowledge,
 * convert (link to a PO / MR), or suppress.
 *
 * The engine consumes the MMI-A ``inventory.reorder_policy``
 * table and the MMI-E reservation rows; on-order accounting
 * (open POs) ships later.
 */

import { useMemo, useState } from "react";

import { ApiError } from "@/api/client";
import {
  ReplenishmentStatus,
  ReplenishmentSuggestionOut,
  ReplenishmentUrgency,
  useAcknowledgeReplenishment,
  useConvertReplenishment,
  useLocations,
  useProductVariants,
  useRefreshReplenishment,
  useReplenishmentSuggestions,
  useSuppressReplenishment,
  useUoms,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


const STATUS_TONE: Record<ReplenishmentStatus, string> = {
  NEW: "bg-amber-100 text-amber-800",
  ACKNOWLEDGED: "bg-sky-100 text-sky-800",
  CONVERTED: "bg-emerald-100 text-emerald-800",
  SUPPRESSED: "bg-slate-200 text-slate-600",
};

const URGENCY_TONE: Record<ReplenishmentUrgency, string> = {
  MEDIUM: "bg-amber-100 text-amber-800",
  HIGH: "bg-orange-100 text-orange-800",
  CRITICAL: "bg-rose-100 text-rose-800",
};


const STATUS_FILTERS: (ReplenishmentStatus | "ALL")[] = [
  "ALL", "NEW", "ACKNOWLEDGED", "CONVERTED", "SUPPRESSED",
];


export function ReplenishmentPage() {
  const [status, setStatus] = useState<ReplenishmentStatus | "ALL">("NEW");
  const list = useReplenishmentSuggestions(
    status === "ALL" ? undefined : { status },
  );
  const refresh = useRefreshReplenishment();
  const toast = useToast();
  const [converting, setConverting] = useState<ReplenishmentSuggestionOut | null>(null);

  const variants = useProductVariants();
  const locations = useLocations();
  const uoms = useUoms();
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
  const uomCodeById = useMemo(() => {
    const m = new Map<string, string>();
    uoms.data?.forEach((u) => m.set(u.id, u.code));
    return m;
  }, [uoms.data]);

  async function onRefresh() {
    try {
      const summary = await refresh.mutateAsync();
      toast.success(
        `Engine ran: ${summary.suggestions_created} created, ` +
        `${summary.suggestions_updated} updated, ` +
        `${summary.suggestions_resolved} resolved.`,
      );
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section className="space-y-4">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Replenishment suggestions</h1>
          <p className="text-sm text-slate-500">
            Engine output from <code>inventory.reorder_policy</code>.
            Triggered when <code>on_hand − reservations</code> drops
            below <code>min + safety</code>. Acknowledge to claim,
            convert to link a raised PO / MR, suppress to ignore.
          </p>
        </div>
        <Button onClick={onRefresh} disabled={refresh.isPending}>
          {refresh.isPending ? "Running…" : "Re-run engine"}
        </Button>
      </header>

      <div className="flex flex-wrap gap-2">
        {STATUS_FILTERS.map((s) => (
          <button
            key={s}
            onClick={() => setStatus(s)}
            className={`rounded-full px-3 py-1 text-xs font-medium transition ${
              status === s ? "bg-slate-900 text-white"
                          : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            {s}
          </button>
        ))}
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <Th>Variant</Th>
              <Th>Location</Th>
              <Th align="right">On hand</Th>
              <Th align="right">Reserved</Th>
              <Th align="right">Available</Th>
              <Th align="right">Min + safety</Th>
              <Th align="right">Suggested</Th>
              <Th>Urgency</Th>
              <Th>Status</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((s) => (
              <Row
                key={s.id}
                row={s}
                variantCode={variantCodeById.get(s.product_variant_id)}
                locationCode={s.location_id ? locCodeById.get(s.location_id) : "All"}
                uomCode={uomCodeById.get(s.primary_uom_id)}
                onConvert={() => setConverting(s)}
              />
            ))}
            {list.data?.length === 0 && (
              <tr>
                <td colSpan={10} className="px-4 py-6 text-center text-slate-500">
                  No suggestions in this view.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {converting && (
        <ConvertDialog
          row={converting}
          onClose={() => setConverting(null)}
        />
      )}
    </section>
  );
}


function Row({
  row,
  variantCode,
  locationCode,
  uomCode,
  onConvert,
}: {
  row: ReplenishmentSuggestionOut;
  variantCode: string | undefined;
  locationCode: string | undefined;
  uomCode: string | undefined;
  onConvert: () => void;
}) {
  const toast = useToast();
  const ack = useAcknowledgeReplenishment();
  const suppress = useSuppressReplenishment();

  async function run(label: string, fn: () => Promise<unknown>) {
    try {
      await fn();
      toast.success(`${label} — done.`);
    } catch (err) {
      const status = (err as ApiError).status;
      if (status === 409) toast.error((err as ApiError).message);
      else toast.errorFromApi(err);
    }
  }

  return (
    <tr>
      <td className="px-4 py-2 font-medium">
        {variantCode ?? row.product_variant_id.slice(0, 6)}
      </td>
      <td className="px-4 py-2">{locationCode ?? "—"}</td>
      <td className="px-4 py-2 text-right">{row.on_hand_qty}</td>
      <td className="px-4 py-2 text-right">{row.reserved_qty}</td>
      <td
        className={`px-4 py-2 text-right ${
          Number(row.available_qty) <= 0 ? "font-medium text-rose-700" : ""
        }`}
      >
        {row.available_qty}
      </td>
      <td className="px-4 py-2 text-right">{row.trigger_qty}</td>
      <td className="px-4 py-2 text-right">
        {row.suggested_qty} {uomCode}
      </td>
      <td className="px-4 py-2">
        <span className={`rounded px-2 py-0.5 text-xs font-medium ${URGENCY_TONE[row.urgency]}`}>
          {row.urgency}
        </span>
      </td>
      <td className="px-4 py-2">
        <span className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_TONE[row.status]}`}>
          {row.status}
        </span>
      </td>
      <td className="px-4 py-2">
        <div className="flex flex-wrap gap-1">
          {row.status === "NEW" && (
            <Button size="sm" variant="outline"
                    onClick={() => run("Acknowledged", () => ack.mutateAsync(row.id))}>
              Ack
            </Button>
          )}
          {(row.status === "NEW" || row.status === "ACKNOWLEDGED") && (
            <Button size="sm" onClick={onConvert}>
              Convert
            </Button>
          )}
          {(row.status === "NEW" || row.status === "ACKNOWLEDGED") && (
            <Button size="sm" variant="outline"
                    onClick={() => run("Suppressed", () => suppress.mutateAsync(row.id))}>
              Suppress
            </Button>
          )}
        </div>
      </td>
    </tr>
  );
}


function ConvertDialog({
  row,
  onClose,
}: {
  row: ReplenishmentSuggestionOut;
  onClose: () => void;
}) {
  const toast = useToast();
  const convert = useConvertReplenishment();
  const [docType, setDocType] = useState("purchase_order");
  const [docId, setDocId] = useState("");
  const [notes, setNotes] = useState("");

  async function onSave() {
    if (!docId) {
      toast.error("Enter the linked document id.");
      return;
    }
    try {
      await convert.mutateAsync({
        id: row.id,
        converted_to_doc_type: docType,
        converted_to_doc_id: docId,
        notes: notes || undefined,
      });
      toast.success("Marked CONVERTED.");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title="Convert suggestion"
      onClose={onClose}
      primaryLabel={convert.isPending ? "Saving…" : "Mark converted"}
      primaryDisabled={!docId || convert.isPending}
      onPrimary={onSave}
    >
      <Field label="Linked doc type">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={docType}
          onChange={(e) => setDocType(e.target.value)}
        >
          <option value="purchase_order">Purchase order</option>
          <option value="material_request">Material request (internal)</option>
          <option value="transfer">Stock transfer</option>
          <option value="production_order">Production order</option>
        </select>
      </Field>
      <Field label="Linked doc id (UUID)">
        <Input value={docId} onChange={(e) => setDocId(e.target.value)} />
      </Field>
      <Field label="Notes (optional)">
        <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
    </Modal>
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
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}
