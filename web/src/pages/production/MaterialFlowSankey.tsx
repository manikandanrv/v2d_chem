/**
 * Phase 3l.4 (rewritten) — d3-sankey material-flow visualizer.
 *
 * Renders the per-MO sankey returned by
 * ``GET /production/orders/{id}/material-flow``:
 *   inputs (variants/lots) → operation steps → output lots
 *
 * UX rewrite (2026-05-06):
 *  - **Responsive** width via ResizeObserver — fills its drawer.
 *  - **Synthesised step→step transitions** (kind="transition") from
 *    the backend so the chain reads as a connected flow even when
 *    nothing has been issued yet.
 *  - **Hover highlight** — the hovered link goes opaque and other
 *    links dim; nodes touched by it light up.
 *  - **Custom HTML tooltip** with formatted qty / UoM / lot id /
 *    edge kind, replacing the bare ``<title>``.
 *  - **Sticky legend** floats top-right of the chart.
 *  - **Per-kind stroke style**: issued solid, planned dashed,
 *    recipe dotted, output gradient, transition wispy.
 *  - **Empty / single-edge** states get an explanatory caption
 *    instead of just a blank rectangle.
 */

import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { sankey, sankeyLinkHorizontal, type SankeyGraph } from "d3-sankey";

import {
  MaterialFlowEdge,
  MaterialFlowNode,
  TraceabilityEdge,
  TraceabilityNode,
} from "@/api/queries";

interface SankeyNode {
  id: string;
  kind: string;
  label: string;
  sublabel?: string;
  // d3-sankey will mutate these in-place; declare them so TS is happy.
  x0?: number;
  x1?: number;
  y0?: number;
  y1?: number;
  index?: number;
}

interface SankeyLink {
  source: string | SankeyNode;
  target: string | SankeyNode;
  value: number;
  raw: MaterialFlowEdge | TraceabilityEdge;
  // d3-sankey mutates:
  width?: number;
  y0?: number;
  y1?: number;
}

const NODE_FILL: Record<string, string> = {
  input: "#6366f1",
  step: "#1e1b4b",
  output: "#10b981",
  // lineage modes
  ancestor: "#6366f1",
  root: "#1e1b4b",
  descendant: "#10b981",
};

interface KindStyle {
  stroke: string;
  dasharray?: string;
  /** dim opacity when not hovered */
  opacity: number;
}

const KIND_STYLE: Record<string, KindStyle> = {
  issued: { stroke: "#3a36d8", opacity: 0.55 },
  planned: { stroke: "#f59e0b", dasharray: "8 6", opacity: 0.55 },
  recipe: { stroke: "#a855f7", dasharray: "2 4", opacity: 0.6 },
  output: { stroke: "#10b981", opacity: 0.6 },
  transition: { stroke: "#cbd5e1", opacity: 0.35 },
  derived_from: { stroke: "#3a36d8", opacity: 0.55 },
};

interface MaterialFlowProps {
  mode?: "material";
  data: { nodes: MaterialFlowNode[]; edges: MaterialFlowEdge[] };
}

interface LineageProps {
  mode: "lineage";
  rootLotId: string;
  data: { nodes: TraceabilityNode[]; edges: TraceabilityEdge[] };
}

type Props = MaterialFlowProps | LineageProps;

export function MaterialFlowSankey(props: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [containerWidth, setContainerWidth] = useState(720);
  const [hoverLink, setHoverLink] = useState<number | null>(null);
  const [tooltip, setTooltip] = useState<{
    x: number;
    y: number;
    raw: MaterialFlowEdge | TraceabilityEdge;
  } | null>(null);

  // Resize observer so the chart fills its drawer.
  useLayoutEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const e of entries) {
        const w = Math.max(360, Math.floor(e.contentRect.width));
        setContainerWidth(w);
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const { sankeyNodes, sankeyLinks, layoutWidth, layoutHeight } = useMemo(() => {
    const w = containerWidth;
    if (props.mode === "lineage") return buildLineage(props.data, props.rootLotId, w);
    return buildMaterial(props.data, w);
  }, [props, containerWidth]);

  const isMaterial = props.mode !== "lineage";

  // Build a quick lookup of which nodes are touched by the hovered link
  // so we can dim everything else uniformly.
  const highlightedNodeIds = useMemo(() => {
    if (hoverLink === null) return null;
    const link = sankeyLinks[hoverLink];
    if (!link) return null;
    const s = typeof link.source === "string" ? link.source : link.source.id;
    const t = typeof link.target === "string" ? link.target : link.target.id;
    return new Set([s, t]);
  }, [hoverLink, sankeyLinks]);

  const onChartLeave = () => {
    setHoverLink(null);
    setTooltip(null);
  };

  return (
    <div
      ref={containerRef}
      className="relative rounded-md border border-slate-200 bg-white"
    >
      <Legend mode={isMaterial ? "material" : "lineage"} />

      {sankeyNodes.length === 0 ? (
        <EmptyState mode={isMaterial ? "material" : "lineage"} />
      ) : (
        <div className="relative" onMouseLeave={onChartLeave}>
          <svg
            width={layoutWidth}
            height={layoutHeight}
            role="img"
            aria-label={isMaterial ? "Material flow sankey" : "Lot lineage sankey"}
          >
            <defs>
              {/* Subtle gradient for output edges to suggest "leaving the chart". */}
              <linearGradient id="mf-output-grad" x1="0" x2="1" y1="0" y2="0">
                <stop offset="0%" stopColor="#10b981" stopOpacity="0.6" />
                <stop offset="100%" stopColor="#10b981" stopOpacity="0.85" />
              </linearGradient>
            </defs>

            {/* Edges */}
            <g fill="none">
              {sankeyLinks.map((link, i) => {
                const path = sankeyLinkHorizontal()(link as never) as string;
                const kind = edgeKind(link.raw);
                const style = KIND_STYLE[kind] ?? KIND_STYLE.derived_from;
                const isHovered = hoverLink === i;
                const isOther = hoverLink !== null && hoverLink !== i;
                const opacity = isHovered ? 0.9 : isOther ? 0.1 : style.opacity;
                const stroke = kind === "output" ? "url(#mf-output-grad)" : style.stroke;
                return (
                  <path
                    key={i}
                    d={path}
                    stroke={stroke}
                    strokeOpacity={opacity}
                    strokeWidth={Math.max(1.5, link.width ?? 1)}
                    strokeDasharray={style.dasharray}
                    style={{
                      cursor: "pointer",
                      transition: "stroke-opacity 120ms",
                    }}
                    onMouseEnter={(e) => {
                      setHoverLink(i);
                      const rect = containerRef.current?.getBoundingClientRect();
                      setTooltip({
                        x: e.clientX - (rect?.left ?? 0),
                        y: e.clientY - (rect?.top ?? 0),
                        raw: link.raw,
                      });
                    }}
                    onMouseMove={(e) => {
                      const rect = containerRef.current?.getBoundingClientRect();
                      setTooltip((t) =>
                        t
                          ? {
                              ...t,
                              x: e.clientX - (rect?.left ?? 0),
                              y: e.clientY - (rect?.top ?? 0),
                            }
                          : t,
                      );
                    }}
                    onMouseLeave={() => {
                      setHoverLink(null);
                      setTooltip(null);
                    }}
                  />
                );
              })}
            </g>
            {/* Nodes */}
            <g>
              {sankeyNodes.map((n) => {
                const x0 = n.x0 ?? 0;
                const x1 = n.x1 ?? 0;
                const y0 = n.y0 ?? 0;
                const y1 = n.y1 ?? 0;
                const isHighlighted =
                  highlightedNodeIds === null || highlightedNodeIds.has(n.id);
                const fill = NODE_FILL[n.kind] ?? "#94a3b8";
                const labelLeftSide = x0 < layoutWidth / 2;
                return (
                  <g
                    key={n.id}
                    style={{
                      opacity: isHighlighted ? 1 : 0.25,
                      transition: "opacity 120ms",
                    }}
                  >
                    <rect
                      x={x0}
                      y={y0}
                      width={Math.max(2, x1 - x0)}
                      height={Math.max(2, y1 - y0)}
                      fill={fill}
                      rx={3}
                    />
                    <text
                      x={labelLeftSide ? x1 + 8 : x0 - 8}
                      y={(y0 + y1) / 2}
                      dy={n.sublabel ? "-0.1em" : "0.35em"}
                      textAnchor={labelLeftSide ? "start" : "end"}
                      fontSize={12}
                      fontWeight={600}
                      fill="#0f172a"
                    >
                      {n.label}
                      {n.sublabel && (
                        <tspan
                          x={labelLeftSide ? x1 + 8 : x0 - 8}
                          dy="1.2em"
                          fontSize={10}
                          fontWeight={400}
                          fill="#64748b"
                        >
                          {n.sublabel}
                        </tspan>
                      )}
                    </text>
                  </g>
                );
              })}
            </g>
          </svg>
          {tooltip && <Tooltip x={tooltip.x} y={tooltip.y} raw={tooltip.raw} />}
          {isMaterial && <FlowSummary data={(props as MaterialFlowProps).data} />}
        </div>
      )}
    </div>
  );
}

function FlowSummary({
  data,
}: {
  data: { nodes: MaterialFlowNode[]; edges: MaterialFlowEdge[] };
}) {
  const counts: Record<string, number> = {};
  for (const e of data.edges) counts[e.kind] = (counts[e.kind] ?? 0) + 1;
  const order: Array<[string, string]> = [
    ["issued", "issued"],
    ["planned", "planned"],
    ["recipe", "recipe"],
    ["output", "output"],
    ["transition", "transition"],
  ];
  const parts = order
    .filter(([k]) => (counts[k] ?? 0) > 0)
    .map(([k, label]) => `${counts[k]} ${label}`);
  if (parts.length === 0) return null;
  const realCount =
    (counts.issued ?? 0) + (counts.planned ?? 0) + (counts.recipe ?? 0) + (counts.output ?? 0);
  return (
    <div className="flex items-center justify-between gap-3 border-t border-slate-100 px-3 py-1.5 text-[10px] text-slate-500">
      <span className="truncate">{parts.join(" · ")}</span>
      {realCount === 0 && (
        <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700">
          Nothing issued yet — chain is illustrative.
        </span>
      )}
    </div>
  );
}

function edgeKind(raw: MaterialFlowEdge | TraceabilityEdge): string {
  if ("kind" in raw && typeof raw.kind === "string") return raw.kind;
  return "derived_from";
}

// ---------------------------------------------------------------------------
// Tooltip + legend + empty state
// ---------------------------------------------------------------------------

function Tooltip({
  x,
  y,
  raw,
}: {
  x: number;
  y: number;
  raw: MaterialFlowEdge | TraceabilityEdge;
}) {
  const isMaterial = "qty" in raw;
  return (
    <div
      className="pointer-events-none absolute z-30 rounded-md border border-slate-200 bg-white p-2 text-[11px] shadow-lg"
      style={{
        left: x + 12,
        top: y + 12,
        minWidth: 160,
      }}
    >
      {isMaterial ? (
        <>
          <div className="flex items-center justify-between gap-3">
            <strong className="text-slate-900">
              {Number((raw as MaterialFlowEdge).qty).toLocaleString()}{" "}
              {(raw as MaterialFlowEdge).uom_code}
            </strong>
            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono uppercase text-[9px] text-slate-600">
              {(raw as MaterialFlowEdge).kind}
            </span>
          </div>
          {(raw as MaterialFlowEdge).lot_id && (
            <div className="mt-1 font-mono text-[10px] text-slate-500">
              lot {(raw as MaterialFlowEdge).lot_id!.slice(0, 8)}…
            </div>
          )}
        </>
      ) : (
        <div className="text-slate-700">
          relation:{" "}
          <strong className="font-mono">
            {(raw as TraceabilityEdge).relation ?? "—"}
          </strong>
        </div>
      )}
    </div>
  );
}

function Legend({ mode }: { mode: "material" | "lineage" }) {
  const items =
    mode === "material"
      ? [
          { type: "swatch" as const, color: "#6366f1", label: "Input" },
          { type: "swatch" as const, color: "#1e1b4b", label: "Operation" },
          { type: "swatch" as const, color: "#10b981", label: "Output lot" },
          { type: "stroke" as const, color: "#3a36d8", label: "Issued" },
          { type: "stroke" as const, color: "#f59e0b", dasharray: "4 3", label: "Planned (BOM)" },
          { type: "stroke" as const, color: "#a855f7", dasharray: "2 3", label: "Recipe" },
          { type: "stroke" as const, color: "#10b981", label: "Output" },
          { type: "stroke" as const, color: "#cbd5e1", label: "Transition" },
        ]
      : [
          { type: "swatch" as const, color: "#6366f1", label: "Ancestor" },
          { type: "swatch" as const, color: "#1e1b4b", label: "Root lot" },
          { type: "swatch" as const, color: "#10b981", label: "Descendant" },
        ];
  return (
    <div className="absolute right-2 top-2 z-20 flex max-w-[40%] flex-wrap gap-x-3 gap-y-1 rounded-md border border-slate-200 bg-white/90 px-2 py-1 text-[10px] text-slate-600 shadow-sm backdrop-blur-sm">
      {items.map((it, i) => (
        <span key={i} className="inline-flex items-center gap-1">
          {it.type === "swatch" ? (
            <span
              className="inline-block h-2 w-3 rounded-sm"
              style={{ backgroundColor: it.color }}
            />
          ) : (
            <svg width="20" height="6">
              <line
                x1="0"
                y1="3"
                x2="20"
                y2="3"
                stroke={it.color}
                strokeWidth="2"
                strokeDasharray={it.dasharray}
              />
            </svg>
          )}
          {it.label}
        </span>
      ))}
    </div>
  );
}

function EmptyState({ mode }: { mode: "material" | "lineage" }) {
  return (
    <div className="flex h-64 flex-col items-center justify-center gap-2 px-8 text-center">
      <div className="text-4xl text-slate-300">⌥</div>
      <p className="text-sm text-slate-500">
        {mode === "material" ? (
          <>
            Nothing to visualise yet — issue some material or declare an
            output to populate the chart.
          </>
        ) : (
          <>
            This lot has no traceability edges yet. Derive a child lot from it
            (or attach a parent) and the lineage graph will appear here.
          </>
        )}
      </p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Layout builders
// ---------------------------------------------------------------------------

function buildMaterial(
  data: { nodes: MaterialFlowNode[]; edges: MaterialFlowEdge[] },
  width: number,
): {
  sankeyNodes: SankeyNode[];
  sankeyLinks: SankeyLink[];
  layoutWidth: number;
  layoutHeight: number;
} {
  if (data.nodes.length === 0) {
    return { sankeyNodes: [], sankeyLinks: [], layoutWidth: 0, layoutHeight: 0 };
  }
  const sNodes: SankeyNode[] = data.nodes.map((n) => ({
    id: n.id,
    kind: n.kind,
    label: n.label,
    sublabel: n.sublabel ?? undefined,
  }));
  const ids = new Set(sNodes.map((n) => n.id));

  // Synthetic step→step transitions need a value that matches the
  // chain throughput, otherwise d3-sankey collapses the downstream
  // step nodes to slivers (the "vertical stripes" bug). Use the
  // *max* real-edge qty so transitions carry the busiest leg of the
  // chain — every step then renders at a comparable height and the
  // ribbon reads as a connected flow even pre-issue.
  const realValues = data.edges
    .filter((e) => e.kind !== "transition")
    .map((e) => Math.max(0, Number(e.qty)));
  const transitionValue =
    realValues.length > 0 ? Math.max(...realValues) : 1;

  const sLinks: SankeyLink[] = data.edges
    .filter((e) => ids.has(e.source) && ids.has(e.target))
    .map((e) => ({
      source: e.source,
      target: e.target,
      value:
        e.kind === "transition"
          ? transitionValue
          : Math.max(0.0001, Number(e.qty)),
      raw: e,
    } as unknown as SankeyLink));

  const stepCount = sNodes.filter((n) => n.kind === "step").length;
  const inOutCount = sNodes.filter((n) => n.kind !== "step").length;
  const dynamicHeight = Math.max(340, 96 + 48 * Math.max(stepCount, inOutCount));

  return runSankey(sNodes, sLinks, width, dynamicHeight);
}

function buildLineage(
  data: { nodes: TraceabilityNode[]; edges: TraceabilityEdge[] },
  rootLotId: string,
  width: number,
): {
  sankeyNodes: SankeyNode[];
  sankeyLinks: SankeyLink[];
  layoutWidth: number;
  layoutHeight: number;
} {
  if (data.nodes.length === 0) {
    return { sankeyNodes: [], sankeyLinks: [], layoutWidth: 0, layoutHeight: 0 };
  }
  // Phase 3l.5 — surface qty-on-hand per node so the lineage chart isn't
  // just topology. Combine relation + qty into the sublabel; drop blanks.
  const sNodes: SankeyNode[] = data.nodes.map((n) => {
    const qtyTxt =
      n.qty_on_hand != null
        ? `${Number(n.qty_on_hand).toLocaleString()} ${n.uom_code ?? ""}`.trim()
        : null;
    const parts = [n.relation, qtyTxt].filter(Boolean);
    return {
      id: n.lot_id,
      kind: n.lot_id === rootLotId ? "root" : n.depth > 0 ? "ancestor" : "descendant",
      label: n.code,
      sublabel: parts.length ? parts.join(" · ") : undefined,
    };
  });
  const ids = new Set(sNodes.map((n) => n.id));
  const sLinks: SankeyLink[] = data.edges
    .filter((e) => ids.has(e.from_lot_id) && ids.has(e.to_lot_id))
    .map((e) => ({
      source: e.from_lot_id,
      target: e.to_lot_id,
      value: 1,
      raw: e,
    } as unknown as SankeyLink));
  const dynamicHeight = Math.max(260, 80 + 36 * sNodes.length);
  return runSankey(sNodes, sLinks, width, dynamicHeight);
}

function runSankey(
  sNodes: SankeyNode[],
  sLinks: SankeyLink[],
  width: number,
  height: number,
) {
  const layout = sankey<SankeyNode, SankeyLink>()
    .nodeId((n) => n.id)
    .nodeWidth(14)
    .nodePadding(22)
    // Reserve label gutters on both sides so text doesn't clip when the
    // chart fills its container. Top gutter (44) leaves room for the
    // floating legend; bottom gutter (16) keeps the last node off the
    // border.
    .extent([
      [120, 44],
      [width - 120, height - 16],
    ]);
  const graph: SankeyGraph<SankeyNode, SankeyLink> = layout({
    nodes: sNodes,
    links: sLinks,
  } as unknown as SankeyGraph<SankeyNode, SankeyLink>);
  return {
    sankeyNodes: graph.nodes as SankeyNode[],
    sankeyLinks: graph.links as SankeyLink[],
    layoutWidth: width,
    layoutHeight: height,
  };
}

