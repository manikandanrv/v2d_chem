/**
 * V2D-MMI · MMI-E — Reservations workbench.
 *
 * Lists every reservation row. Active rows reduce available_qty
 * distinct from on-hand. MMI-B's reserve creates these; issue
 * consumes; cancel / close releases them. Operator can also
 * manually release a row.
 */

import { useMemo, useState } from "react";

import { ApiError } from "@/api/client";
import {
  ReservationOut,
  ReservationStatus,
  useLocations,
  useProductVariants,
  useReleaseReservation,
  useReservations,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toaster";


const STATUS_TONE: Record<ReservationStatus, string> = {
  ACTIVE: "bg-amber-100 text-amber-800",
  PARTIALLY_ISSUED: "bg-purple-100 text-purple-800",
  CLOSED: "bg-emerald-100 text-emerald-800",
  RELEASED: "bg-slate-200 text-slate-600",
};


const STATUSES: (ReservationStatus | "ALL")[] = [
  "ALL", "ACTIVE", "PARTIALLY_ISSUED", "CLOSED", "RELEASED",
];


export function ReservationsPage() {
  const [filter, setFilter] = useState<ReservationStatus | "ALL">("ACTIVE");
  const list = useReservations(
    filter === "ALL" ? undefined : { status: filter },
  );
  const release = useReleaseReservation();
  const toast = useToast();

  const locations = useLocations();
  const variants = useProductVariants();
  const locById = useMemo(() => {
    const m = new Map<string, string>();
    locations.data?.forEach((l) => m.set(l.id, l.code));
    return m;
  }, [locations.data]);
  const varById = useMemo(() => {
    const m = new Map<string, string>();
    variants.data?.forEach((v) => m.set(v.id, v.code));
    return m;
  }, [variants.data]);

  async function onRelease(res: ReservationOut) {
    try {
      await release.mutateAsync(res.id);
      toast.success("Released.");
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
        <h1 className="text-2xl font-semibold text-slate-900">Reservation workbench</h1>
        <p className="text-sm text-slate-500">
          Active reservations reduce <code>available_qty</code> from
          on-hand. Created by material-request reserve, consumed by
          issue, released by cancel / close. The Stock dashboard's
          available column is derived from these rows.
        </p>
      </header>

      <div className="flex flex-wrap gap-2">
        {STATUSES.map((s) => (
          <button
            key={s}
            onClick={() => setFilter(s)}
            className={`rounded-full px-3 py-1 text-xs font-medium transition ${
              filter === s
                ? "bg-slate-900 text-white"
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
              <Th>Reserved</Th>
              <Th>Issued</Th>
              <Th>Status</Th>
              <Th>Source</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((r) => (
              <tr key={r.id}>
                <Td className="font-medium">
                  {varById.get(r.product_variant_id) ?? r.product_variant_id.slice(0, 6)}
                </Td>
                <Td>{locById.get(r.location_id) ?? r.location_id.slice(0, 6)}</Td>
                <Td>{r.reserved_qty}</Td>
                <Td>{r.issued_qty}</Td>
                <Td>
                  <span className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_TONE[r.status]}`}>
                    {r.status}
                  </span>
                </Td>
                <Td>
                  <span className="text-xs text-slate-500">
                    {r.source_doc_type}
                  </span>
                </Td>
                <Td>
                  {(r.status === "ACTIVE" || r.status === "PARTIALLY_ISSUED") && (
                    <Button variant="outline" size="sm" onClick={() => onRelease(r)}>
                      Release
                    </Button>
                  )}
                </Td>
              </tr>
            ))}
            {list.data?.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-slate-500">
                  No reservations in this view.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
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
