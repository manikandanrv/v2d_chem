/**
 * V2D-MMI · MMI-UX1 — Traceability explorer.
 *
 * Pick a lot + direction (BACKWARD = ancestry, FORWARD =
 * descendants), the page renders the depth-indented genealogy
 * tree. Each node shows the lot code, relation type, current
 * on-hand qty across all locations, and the edge that brought
 * it into the walk.
 *
 * Backed by ``GET /api/v1/inventory/traceability/{lot_id}``.
 */

import { useMemo, useState } from "react";

import {
  TraceabilityNode,
  useLots,
  useTraceability,
} from "@/api/queries";


type Direction = "BACKWARD" | "FORWARD";


export function TraceabilityPage() {
  const lots = useLots();
  const [lotId, setLotId] = useState<string>("");
  const [direction, setDirection] = useState<Direction>("BACKWARD");
  const graph = useTraceability(lotId || undefined, direction);

  const sortedLots = useMemo(
    () => [...(lots.data ?? [])].sort((a, b) => a.code.localeCompare(b.code)),
    [lots.data],
  );

  const selectedLot = useMemo(
    () => lots.data?.find((l) => l.id === lotId),
    [lots.data, lotId],
  );

  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Traceability explorer</h1>
        <p className="text-sm text-slate-500">
          Walk the lineage of any lot.{" "}
          <strong>BACKWARD</strong> traces the lot's ancestors
          (raw → semi → finished); <strong>FORWARD</strong> traces
          its descendants (which downstream lots inherited this
          material).
        </p>
      </header>

      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
        <Field label="Lot">
          <select
            className="rounded border border-slate-300 px-2 py-1 min-w-[16rem]"
            value={lotId}
            onChange={(e) => setLotId(e.target.value)}
          >
            <option value="">— select a lot —</option>
            {sortedLots.map((l) => (
              <option key={l.id} value={l.id}>{l.code}</option>
            ))}
          </select>
        </Field>
        <Field label="Direction">
          <div className="flex gap-1 rounded border border-slate-300 p-1">
            {(["BACKWARD", "FORWARD"] as Direction[]).map((d) => (
              <button
                key={d}
                onClick={() => setDirection(d)}
                className={`rounded px-3 py-1 text-xs font-medium transition ${
                  direction === d
                    ? "bg-slate-900 text-white"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {d}
              </button>
            ))}
          </div>
        </Field>
        {selectedLot && (
          <div className="ml-auto text-xs text-slate-500">
            Root: <strong>{selectedLot.code}</strong>
            {selectedLot.loom_state_grade && (
              <> · grade <strong>{selectedLot.loom_state_grade}</strong></>
            )}
          </div>
        )}
      </div>

      {!lotId && (
        <div className="rounded border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
          Pick a lot to see its lineage.
        </div>
      )}

      {lotId && graph.isLoading && (
        <div className="text-sm text-slate-500">Loading lineage…</div>
      )}

      {lotId && graph.data && (
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2 text-left">Lot</th>
                <th className="px-4 py-2 text-left">Relation</th>
                <th className="px-4 py-2 text-right">Depth</th>
                <th className="px-4 py-2 text-right">Qty on hand</th>
                <th className="px-4 py-2 text-left">UoM</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {graph.data.nodes.map((n) => (
                <NodeRow key={n.lot_id} node={n} direction={direction} />
              ))}
              {graph.data.nodes.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                    No genealogy for this lot.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <div className="border-t border-slate-100 bg-slate-50 px-4 py-2 text-xs text-slate-500">
            {graph.data.nodes.length} node(s) · {graph.data.edges.length} edge(s)
          </div>
        </div>
      )}

      {lotId && graph.data && graph.data.edges.length > 0 && (
        <details className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
          <summary className="cursor-pointer text-sm font-medium text-slate-700">
            Edges ({graph.data.edges.length})
          </summary>
          <ul className="mt-2 space-y-1 text-xs">
            {graph.data.edges.map((e, i) => (
              <li key={i} className="flex gap-2">
                <code className="text-slate-500">{e.from_lot_id.slice(0, 8)}</code>
                <span className="text-slate-400">→</span>
                <code className="text-slate-500">{e.to_lot_id.slice(0, 8)}</code>
                {e.relation && (
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">
                    {e.relation}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}


function NodeRow({ node, direction }: { node: TraceabilityNode; direction: Direction }) {
  const indent = node.depth * 16;
  return (
    <tr>
      <td className="px-4 py-2">
        <span style={{ paddingLeft: indent }}>
          {node.depth > 0 && (
            <span className="text-slate-400">
              {direction === "BACKWARD" ? "↑ " : "↓ "}
            </span>
          )}
          <strong>{node.code}</strong>
        </span>
      </td>
      <td className="px-4 py-2 text-xs text-slate-600">
        {node.relation ? (
          <span className="rounded bg-slate-100 px-1.5 py-0.5">{node.relation}</span>
        ) : (
          "root"
        )}
      </td>
      <td className="px-4 py-2 text-right">{node.depth}</td>
      <td className="px-4 py-2 text-right">{node.qty_on_hand ?? "—"}</td>
      <td className="px-4 py-2">{node.uom_code ?? "—"}</td>
    </tr>
  );
}


function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-xs">
      <span className="mb-0.5 block font-medium uppercase tracking-wide text-slate-500">
        {label}
      </span>
      {children}
    </label>
  );
}
