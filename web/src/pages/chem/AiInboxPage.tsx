/**
 * V2D-CHM · CAI — AI recommendation inbox.
 *
 * The single human-in-the-loop surface for all embedded-AI output (SDS
 * change-detection, predictive yield, flush-minimisation scheduling). No
 * recommendation auto-executes — the operator acknowledges, acts, or dismisses.
 */

import { useState } from "react";

import {
  useRecommendations,
  useDecideRecommendation,
  type AiRecommendation,
} from "@/api/chemQueries";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toaster";

const KINDS = ["", "SDS", "YIELD", "SCHEDULE"];

export function AiInboxPage() {
  const toast = useToast();
  const [kind, setKind] = useState("");
  const [statusFilter, setStatusFilter] = useState("PENDING");
  const recs = useRecommendations({
    source_kind: kind || undefined,
    status: statusFilter || undefined,
  });
  const decide = useDecideRecommendation();

  const act = async (recId: string, decision: string) => {
    try {
      await decide.mutateAsync({ recId, decision });
      toast.success(`Recommendation ${decision.toLowerCase()}`);
    } catch (err) {
      toast.errorFromApi(err);
    }
  };

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">AI recommendation inbox</h1>
          <p className="text-sm text-slate-500">
            Embedded-AI suggestions (SDS change-detection, predictive yield, flush scheduling). Human-in-the-loop — nothing auto-executes.
          </p>
        </div>
        <div className="flex gap-2">
          <select className="rounded border border-slate-300 px-2 py-1 text-sm" value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map((k) => (
              <option key={k} value={k}>{k || "All sources"}</option>
            ))}
          </select>
          <select className="rounded border border-slate-300 px-2 py-1 text-sm" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            {["PENDING", "ACKNOWLEDGED", "ACTED", "DISMISSED", ""].map((s) => (
              <option key={s} value={s}>{s || "All statuses"}</option>
            ))}
          </select>
        </div>
      </header>

      <div className="mt-6 space-y-3">
        {recs.data?.map((r: AiRecommendation) => (
          <div key={r.id} className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex items-start justify-between">
              <div>
                <div className="flex items-center gap-2">
                  <KindBadge kind={r.source_kind} />
                  <span className="font-medium text-slate-900">{r.title}</span>
                  <span className="text-xs text-slate-400">{r.number}</span>
                </div>
                {r.summary && <p className="mt-1 text-sm text-slate-600">{r.summary}</p>}
                {r.confidence && (
                  <p className="mt-1 text-xs text-slate-400">confidence {(Number(r.confidence) * 100).toFixed(0)}%</p>
                )}
              </div>
              {r.status === "PENDING" ? (
                <div className="flex shrink-0 gap-2">
                  <Button size="sm" variant="outline" onClick={() => act(r.id, "ACKNOWLEDGED")}>Acknowledge</Button>
                  <Button size="sm" onClick={() => act(r.id, "ACTED")}>Act</Button>
                  <Button size="sm" variant="ghost" onClick={() => act(r.id, "DISMISSED")}>Dismiss</Button>
                </div>
              ) : (
                <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600">{r.status}</span>
              )}
            </div>
          </div>
        ))}
        {recs.data?.length === 0 && (
          <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-8 text-center text-slate-400">
            No recommendations for this filter.
          </div>
        )}
      </div>
    </section>
  );
}

function KindBadge({ kind }: { kind: string }) {
  const color =
    kind === "SDS" ? "bg-violet-100 text-violet-700"
      : kind === "YIELD" ? "bg-amber-100 text-amber-700"
        : "bg-sky-100 text-sky-700";
  return <span className={`rounded px-2 py-0.5 text-xs font-semibold ${color}`}>{kind}</span>;
}
