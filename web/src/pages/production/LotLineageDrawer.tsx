/**
 * Phase 3l.4 — lot lineage viewer.
 *
 * Walks ``inventory.traceability_link`` BACKWARD (ancestors) or
 * FORWARD (descendants) from the supplied root lot and renders the
 * resulting DAG via the shared d3-sankey component.
 *
 * Direction toggle on the header so the planner can flip from "what
 * went into this lot" to "what came out of it" without leaving the
 * drawer.
 */

import { useState } from "react";

import { useTraceability } from "@/api/queries";
import { Drawer } from "@/components/ui/drawer";
import { MaterialFlowSankey } from "./MaterialFlowSankey";

export function LotLineageDrawer({
  lotId,
  lotCode,
  open,
  onClose,
}: {
  lotId: string | undefined;
  lotCode: string;
  open: boolean;
  onClose: () => void;
}) {
  const [direction, setDirection] = useState<"BACKWARD" | "FORWARD">("BACKWARD");
  const { data, isLoading, isError } = useTraceability(open ? lotId : undefined, direction);

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={`Lot lineage · ${lotCode}`}
      subtitle="DERIVED_FROM links from the inventory traceability log."
      widthPx={820}
      footer={
        <div className="flex items-center justify-between text-xs">
          <span className="text-slate-500">Direction</span>
          <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5">
            <button
              onClick={() => setDirection("BACKWARD")}
              className={`rounded px-3 py-1 ${
                direction === "BACKWARD" ? "bg-brand-600 text-white" : "text-slate-600"
              }`}
            >
              Ancestors
            </button>
            <button
              onClick={() => setDirection("FORWARD")}
              className={`rounded px-3 py-1 ${
                direction === "FORWARD" ? "bg-brand-600 text-white" : "text-slate-600"
              }`}
            >
              Descendants
            </button>
          </div>
        </div>
      }
    >
      {isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {isError && <p className="text-sm text-rose-700">Could not load lineage.</p>}
      {data && lotId && (
        <MaterialFlowSankey
          mode="lineage"
          rootLotId={lotId}
          data={{ nodes: data.nodes, edges: data.edges }}
        />
      )}
    </Drawer>
  );
}
