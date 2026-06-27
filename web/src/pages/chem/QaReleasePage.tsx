/**
 * V2D-CHM · QAR — QA release board.
 *
 * The release gate between batch completion and shipment eligibility.
 * Move a release QUARANTINE → UNDER_TEST → APPROVED/BLOCKED; an approved
 * release flips the lot to RELEASED and can issue a COA.
 */

import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  useQaReleases,
  useStartTesting,
  useDecideRelease,
  useGenerateCoa,
  type QaRelease,
} from "@/api/chemQueries";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toaster";

export function QaReleasePage() {
  const { t } = useTranslation();
  const toast = useToast();
  const releases = useQaReleases();
  const startTesting = useStartTesting();
  const decide = useDecideRelease();
  const coa = useGenerateCoa();

  const [lastCoa, setLastCoa] = useState<string | null>(null);

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn();
      toast.success(ok);
    } catch (err) {
      toast.errorFromApi(err);
    }
  };

  return (
    <section>
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">{t("nav.qaRelease")}</h1>
        <p className="text-sm text-slate-500">
          Batches stay in quarantine until QA approves. Approval releases the lot and enables shipment.
        </p>
      </header>

      {lastCoa && (
        <div className="mt-4 rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
          COA issued: <span className="font-mono">{lastCoa}</span>
        </div>
      )}

      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-2">Release</th>
              <th className="px-4 py-2">Lot</th>
              <th className="px-4 py-2">Status</th>
              <th className="px-4 py-2">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {releases.data?.map((r: QaRelease) => (
              <tr key={r.id}>
                <td className="px-4 py-2 font-medium">{r.number}</td>
                <td className="px-4 py-2 font-mono text-xs">{r.lot_id?.slice(0, 8) ?? "—"}</td>
                <td className="px-4 py-2">
                  <ReleaseBadge status={r.status} />
                </td>
                <td className="px-4 py-2">
                  <div className="flex flex-wrap gap-2">
                    {r.status === "QUARANTINE" && (
                      <Button size="sm" variant="outline" onClick={() => act(() => startTesting.mutateAsync(r.id), "Testing started")}>
                        Start testing
                      </Button>
                    )}
                    {["QUARANTINE", "UNDER_TEST"].includes(r.status) && (
                      <>
                        <Button size="sm" onClick={() => act(() => decide.mutateAsync({ relId: r.id, decision: "APPROVED" }), "Approved — lot released")}>
                          Approve
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => act(() => decide.mutateAsync({ relId: r.id, decision: "BLOCKED" }), "Blocked")}>
                          Block
                        </Button>
                      </>
                    )}
                    {r.status === "APPROVED" && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={async () => {
                          try {
                            const doc = await coa.mutateAsync({ relId: r.id });
                            setLastCoa(doc.number);
                            toast.success("COA generated");
                          } catch (err) {
                            toast.errorFromApi(err);
                          }
                        }}
                      >
                        Generate COA
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {releases.data?.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                  No QA releases yet. Close a batch to open one.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function ReleaseBadge({ status }: { status: string }) {
  const color =
    status === "APPROVED"
      ? "bg-emerald-100 text-emerald-700"
      : status === "BLOCKED"
        ? "bg-rose-100 text-rose-700"
        : status === "UNDER_TEST"
          ? "bg-amber-100 text-amber-700"
          : "bg-slate-100 text-slate-600";
  return <span className={`rounded px-2 py-0.5 text-xs font-medium ${color}`}>{status}</span>;
}
