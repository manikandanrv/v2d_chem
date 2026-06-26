/**
 * Phase B2 — multi-level BOM explode drawer.
 *
 * Drives the Phase C-pre ``POST /master/boms/{id}/explode`` endpoint.
 * Renders a recursive tree where every BomLine that has a sub-BOM
 * is expandable; nested levels carry their own scrap multiplier
 * via ``qty_extended`` so the leaf-level qty is the true raw-material
 * requirement for the requested top-level output.
 *
 * Cycle errors from the backend (400 with "cycle detected …") are
 * surfaced verbatim so the editor can fix the BOM structure.
 */

import { useEffect, useState } from "react";

import { BomExplodeNode, useExplodeBom } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";

interface Props {
  open: boolean;
  onClose: () => void;
  bomId: string;
  bomCode: string;
}

export function BomExplodeDrawer({ open, onClose, bomId, bomCode }: Props) {
  const explode = useExplodeBom();
  const [qty, setQty] = useState("1");
  const [maxDepth, setMaxDepth] = useState("6");
  const [tree, setTree] = useState<BomExplodeNode | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setQty("1");
    setMaxDepth("6");
    setTree(null);
    setErrorMsg(null);
    void run("1", 6);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, bomId]);

  async function run(qtyArg: string, depthArg: number) {
    setErrorMsg(null);
    try {
      const out = await explode.mutateAsync({
        bom_id: bomId,
        qty: qtyArg,
        max_depth: depthArg,
      });
      setTree(out);
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
      setTree(null);
    }
  }

  const totalLeaves = tree ? countLeaves(tree) : 0;
  const totalLevels = tree ? deepestLevel(tree) : 0;

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={`Multi-level explode · ${bomCode}`}
      subtitle="Recursive walk — each line's sub-BOM expands its own components, scrap multipliers compound through every level."
      widthPx={920}
      footer={
        <div className="flex items-center justify-between text-xs text-slate-500">
          <span>
            {tree
              ? `${totalLeaves} leaf line${totalLeaves === 1 ? "" : "s"} across ${totalLevels} level${totalLevels === 1 ? "" : "s"}`
              : "—"}
          </span>
          <Button size="sm" variant="outline" onClick={onClose}>
            Close
          </Button>
        </div>
      }
    >
      <div className="mb-3 flex flex-wrap items-end gap-2 text-xs">
        <label className="flex flex-col">
          <span className="text-slate-500">Top-level qty</span>
          <Input
            type="number"
            step="any"
            min="0"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
            className="w-32"
          />
        </label>
        <label className="flex flex-col">
          <span className="text-slate-500">Max depth</span>
          <Input
            type="number"
            min="1"
            max="20"
            value={maxDepth}
            onChange={(e) => setMaxDepth(e.target.value)}
            className="w-24"
          />
        </label>
        <Button
          size="sm"
          disabled={explode.isPending}
          onClick={() => run(qty, Number(maxDepth) || 6)}
        >
          {explode.isPending ? "Exploding…" : "Recompute"}
        </Button>
      </div>

      {errorMsg && (
        <p className="rounded-md border border-rose-200 bg-rose-50 p-2 text-xs text-rose-700">
          {errorMsg}
        </p>
      )}

      {tree && (
        <div className="space-y-1">
          <div className="text-xs text-slate-500">
            <strong className="font-mono">{tree.code}</strong> · output{" "}
            <span className="tabular-nums">{Number(tree.output_qty).toLocaleString()}</span> ·
            requested{" "}
            <span className="tabular-nums">{Number(tree.requested_qty).toLocaleString()}</span>
          </div>
          <BomTree node={tree} depth={0} />
        </div>
      )}
    </Drawer>
  );
}

function BomTree({ node, depth }: { node: BomExplodeNode; depth: number }) {
  return (
    <ul className="ml-2 border-l border-slate-200 pl-3">
      {node.lines.map((line) => (
        <BomTreeLine key={`${line.sequence}-${line.component_variant_id}`} line={line} depth={depth} />
      ))}
    </ul>
  );
}

function BomTreeLine({
  line,
  depth,
}: {
  line: BomExplodeNode["lines"][number];
  depth: number;
}) {
  const [open, setOpen] = useState(depth === 0);
  const hasSub = line.sub_bom !== null;
  const baseQty = Number(line.qty);
  const extQty = Number(line.qty_extended);
  const scrap = Number(line.scrap_pct);

  return (
    <li className="my-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md bg-white px-2 py-1 text-xs hover:bg-slate-50">
        <button
          type="button"
          aria-label={hasSub ? (open ? "collapse" : "expand") : "leaf"}
          onClick={() => hasSub && setOpen((v) => !v)}
          className={`w-4 select-none text-slate-400 ${hasSub ? "cursor-pointer hover:text-slate-700" : ""}`}
        >
          {hasSub ? (open ? "▼" : "▶") : "·"}
        </button>
        <span className="font-mono font-medium">{line.variant_code ?? "—"}</span>
        <span className="text-slate-500">{line.variant_name ?? ""}</span>
        <span className="ml-auto text-right tabular-nums">
          <span className="text-slate-400">{baseQty.toLocaleString()}</span>{" "}
          <span className="text-slate-300">×{" "}</span>
          <strong className="text-slate-900">{extQty.toLocaleString()}</strong>{" "}
          <span className="text-slate-500">{line.uom_code ?? ""}</span>
        </span>
        {scrap > 0 && (
          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-800">
            +{scrap.toFixed(1)}% scrap
          </span>
        )}
        {line.operation_sequence != null && (
          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
            op #{line.operation_sequence}
          </span>
        )}
      </div>
      {hasSub && open && line.sub_bom && (
        <div className="ml-3 mt-1 rounded-md bg-slate-50 p-2">
          <div className="mb-1 flex items-center gap-2 text-[11px] text-slate-500">
            <span className="font-mono">{line.sub_bom.code}</span>
            <span>·</span>
            <span>output {Number(line.sub_bom.output_qty).toLocaleString()}</span>
            <span>·</span>
            <span>requested {Number(line.sub_bom.requested_qty).toLocaleString()}</span>
          </div>
          <BomTree node={line.sub_bom} depth={depth + 1} />
        </div>
      )}
    </li>
  );
}

function countLeaves(node: BomExplodeNode): number {
  let n = 0;
  for (const line of node.lines) {
    if (line.sub_bom) n += countLeaves(line.sub_bom);
    else n += 1;
  }
  return n || 1;
}

function deepestLevel(node: BomExplodeNode): number {
  let d = node.depth + 1;
  for (const line of node.lines) {
    if (line.sub_bom) d = Math.max(d, deepestLevel(line.sub_bom));
  }
  return d;
}
