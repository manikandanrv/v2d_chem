/**
 * V2D-MMI · MMI-B — Store Issues page.
 *
 * Two halves:
 *   · Top — picks a Material Request that's eligible for issuing
 *     (status ∈ {APPROVED, RESERVED, PARTIALLY_ISSUED}) and lets
 *     the operator key in per-line qty + optional lot. POST'ing
 *     ``/material-requests/{id}/issue`` writes one
 *     ``inventory_txn(ISSUE)`` per body line and decrements stock
 *     at the request's supply location.
 *   · Bottom — chronological list of all issued requests, with the
 *     full line breakdown. The existing ``prod_material_issue``
 *     ledger is still the source of truth for production-driven
 *     issues — this page surfaces inventory-side issues only.
 */

import { useEffect, useMemo, useState } from "react";

import { ApiError } from "@/api/client";
import {
  MaterialRequestOut,
  useIssueMaterialRequest,
  useLots,
  useMaterialRequest,
  useMaterialRequests,
  useProductVariants,
  useUoms,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";


function _useSearchParam(name: string): string | null {
  // Tiny helper — TanStack Router URL params would be overkill for
  // a single optional deep-link param.
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get(name);
}


export function StoreIssuesPage() {
  const eligible = useMaterialRequests(undefined);
  const issued = useMaterialRequests("ISSUED");
  const partial = useMaterialRequests("PARTIALLY_ISSUED");

  // Allow deep-link from the Material Requests detail drawer.
  const deepLinkId = _useSearchParam("mr");
  const [selectedId, setSelectedId] = useState<string | null>(deepLinkId);
  useEffect(() => {
    if (deepLinkId) setSelectedId(deepLinkId);
  }, [deepLinkId]);

  const candidates = useMemo(
    () => (eligible.data ?? []).filter((r) =>
      ["APPROVED", "RESERVED", "PARTIALLY_ISSUED"].includes(r.status)
    ),
    [eligible.data],
  );
  const selected = useMaterialRequest(selectedId);

  const history = useMemo(() => {
    const rows = [...(issued.data ?? []), ...(partial.data ?? [])];
    rows.sort((a, b) => {
      const at = a.issued_at ?? a.requested_at ?? "";
      const bt = b.issued_at ?? b.requested_at ?? "";
      return bt.localeCompare(at);
    });
    return rows;
  }, [issued.data, partial.data]);

  return (
    <section className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Store issues</h1>
        <p className="text-sm text-slate-500">
          Issue stock against an approved or reserved material
          request. The action posts a real <code>inventory_txn(ISSUE)</code>
          per line and decrements the supply-location balance.
        </p>
      </header>

      <div className="grid gap-4 md:grid-cols-[300px,1fr]">
        <aside className="space-y-2 rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Eligible requests
          </div>
          {candidates.length === 0 && (
            <div className="rounded border border-dashed border-slate-300 p-3 text-xs text-slate-500">
              Nothing to issue. Approve or reserve a request first.
            </div>
          )}
          {candidates.map((mr) => (
            <button
              key={mr.id}
              onClick={() => setSelectedId(mr.id)}
              className={`block w-full rounded px-3 py-2 text-left text-sm transition ${
                selectedId === mr.id
                  ? "bg-slate-900 text-white"
                  : "bg-slate-50 hover:bg-slate-100"
              }`}
            >
              <div className="font-medium">{mr.number}</div>
              <div className="text-xs opacity-80">
                {mr.status} · {mr.lines.length} line(s)
              </div>
            </button>
          ))}
        </aside>

        <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          {selected.data ? (
            <IssueForm mr={selected.data} />
          ) : (
            <div className="text-sm text-slate-500">
              Select a request on the left to begin issuing.
            </div>
          )}
        </div>
      </div>

      <section className="space-y-2">
        <h2 className="text-lg font-semibold text-slate-900">History</h2>
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2 text-left">Number</th>
                <th className="px-4 py-2 text-left">Status</th>
                <th className="px-4 py-2 text-left">Issued at</th>
                <th className="px-4 py-2 text-right">Lines</th>
                <th className="px-4 py-2 text-right">Total issued</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {history.map((mr) => {
                const total = mr.lines.reduce((acc, ln) => acc + Number(ln.issued_qty), 0);
                return (
                  <tr key={mr.id}>
                    <td className="px-4 py-2 font-medium">{mr.number}</td>
                    <td className="px-4 py-2">{mr.status}</td>
                    <td className="px-4 py-2">
                      {mr.issued_at ? new Date(mr.issued_at).toLocaleString() : "—"}
                    </td>
                    <td className="px-4 py-2 text-right">{mr.lines.length}</td>
                    <td className="px-4 py-2 text-right">{total}</td>
                  </tr>
                );
              })}
              {history.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                    No issued requests yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </section>
  );
}


function IssueForm({ mr }: { mr: MaterialRequestOut }) {
  const toast = useToast();
  const variants = useProductVariants();
  const uoms = useUoms();
  const lots = useLots();
  const issue = useIssueMaterialRequest();

  type LineEntry = { qty: string; lot_id?: string };
  const [entries, setEntries] = useState<Record<string, LineEntry>>(() =>
    Object.fromEntries(
      mr.lines.map((ln) => [
        ln.id,
        { qty: String(Number(ln.required_qty) - Number(ln.issued_qty)) },
      ]),
    ),
  );

  // Refresh defaults when switching requests.
  useEffect(() => {
    setEntries(Object.fromEntries(
      mr.lines.map((ln) => [
        ln.id,
        { qty: String(Number(ln.required_qty) - Number(ln.issued_qty)) },
      ]),
    ));
  }, [mr.id, mr.lines]);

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
  const lotsByVariant = useMemo(() => {
    const m = new Map<string, typeof lots.data>();
    lots.data?.forEach((l) => {
      const list = m.get(l.product_variant_id) ?? [];
      list.push(l);
      m.set(l.product_variant_id, list);
    });
    return m;
  }, [lots.data]);

  async function onIssue() {
    const issues = mr.lines
      .map((ln) => ({
        line_id: ln.id,
        qty: entries[ln.id]?.qty ?? "0",
        lot_id: entries[ln.id]?.lot_id,
      }))
      .filter((it) => Number(it.qty) > 0);
    if (issues.length === 0) {
      toast.error("Enter at least one line quantity to issue.");
      return;
    }
    try {
      await issue.mutateAsync({ id: mr.id, issues });
      toast.success("Stock issued.");
    } catch (err) {
      if ((err as ApiError).status === 409) {
        toast.error((err as ApiError).message);
      } else {
        toast.errorFromApi(err);
      }
    }
  }

  if (!mr.supply_from_location_id) {
    return (
      <div className="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
        This request has no supply location set. Edit the request in
        DRAFT to pick one before issuing.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-baseline justify-between">
        <div>
          <h2 className="text-lg font-semibold">{mr.number}</h2>
          <p className="text-xs text-slate-500">
            {mr.status} · {mr.request_type}
          </p>
        </div>
        <Button onClick={onIssue} disabled={issue.isPending}>
          {issue.isPending ? "Issuing…" : "Issue selected lines"}
        </Button>
      </div>

      <div className="overflow-hidden rounded border border-slate-200">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="px-3 py-2 text-left">Line</th>
              <th className="px-3 py-2 text-left">Variant</th>
              <th className="px-3 py-2 text-right">Required</th>
              <th className="px-3 py-2 text-right">Already issued</th>
              <th className="px-3 py-2 text-left">Lot (optional)</th>
              <th className="px-3 py-2 text-right">Issue now</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {mr.lines.map((ln) => {
              const remaining = Number(ln.required_qty) - Number(ln.issued_qty);
              const entry = entries[ln.id] ?? { qty: "0" };
              const lotChoices = lotsByVariant.get(ln.product_variant_id) ?? [];
              return (
                <tr key={ln.id}>
                  <td className="px-3 py-2">{ln.line_no}</td>
                  <td className="px-3 py-2">
                    {variantCodeById.get(ln.product_variant_id) ?? "?"}
                  </td>
                  <td className="px-3 py-2 text-right">
                    {ln.required_qty} {uomCodeById.get(ln.primary_uom_id)}
                  </td>
                  <td className="px-3 py-2 text-right">{ln.issued_qty}</td>
                  <td className="px-3 py-2">
                    <select
                      className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                      value={entry.lot_id ?? ""}
                      onChange={(e) =>
                        setEntries((s) => ({
                          ...s, [ln.id]: { ...entry, lot_id: e.target.value || undefined },
                        }))
                      }
                    >
                      <option value="">— any —</option>
                      {(lotChoices ?? []).map((l) => (
                        <option key={l.id} value={l.id}>{l.code}</option>
                      ))}
                    </select>
                  </td>
                  <td className="px-3 py-2 text-right">
                    <Input
                      className="w-28 text-right"
                      value={entry.qty}
                      onChange={(e) =>
                        setEntries((s) => ({
                          ...s, [ln.id]: { ...entry, qty: e.target.value },
                        }))
                      }
                    />
                    <div className="text-xs text-slate-400">remaining {remaining}</div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
