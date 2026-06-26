/**
 * Phase 3l.4 — drawer wrapping the per-MO material-flow sankey.
 * The sankey itself is in ``MaterialFlowSankey``; this is the
 * production-board entry point that fetches the data and surfaces
 * a brief context header.
 */

import { useMaterialFlow } from "@/api/queries";
import { Drawer } from "@/components/ui/drawer";
import { MaterialFlowSankey } from "./MaterialFlowSankey";

export function MaterialFlowDrawer({
  poId,
  poNumber,
  open,
  onClose,
}: {
  poId: string | undefined;
  poNumber: string;
  open: boolean;
  onClose: () => void;
}) {
  const { data, isLoading, isError } = useMaterialFlow(open ? poId : undefined);

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={`Material flow · ${poNumber}`}
      subtitle="Issued + planned consumption (left), operations (centre), declared outputs (right). Edge width ∝ qty."
      widthPx={820}
    >
      {isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {isError && <p className="text-sm text-rose-700">Could not load material flow.</p>}
      {data && <MaterialFlowSankey data={{ nodes: data.nodes, edges: data.edges }} />}
    </Drawer>
  );
}
