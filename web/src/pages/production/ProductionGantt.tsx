/**
 * Production Gantt — Phase 3e timeline overlay.
 *
 * Layout: rows = MOs filtered by status, columns = days across the
 * planning window inferred from each MO's planned_start / planned_end
 * (operations inherit the parent window when their own dates are
 * blank — Phase 1f doesn't yet stamp per-op planned dates, so we
 * spread them evenly across the parent window proportional to
 * `routing_operation.run_minutes_per_uom`-weighted shares).
 *
 * No external charting lib — a simple SVG with day-grid columns is
 * cheap to ship, prints cleanly, and we control the styling. When
 * the supervisor needs interactive scrubbing / zoom / drag-rescheduling
 * we'll graduate to `vis-timeline` or similar; v1 is read-only.
 */

import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import {
  MoStatus,
  OperationStatus,
  ProductionOperationOut,
  ProductionOrderOut,
  useProductionOperations,
  useProductionOrders,
  useProducts,
  useWorkCenters,
} from "@/api/queries";

const DAY = 24 * 3600 * 1000;
const ROW_HEIGHT = 56;
const HEADER_HEIGHT = 32;
const LEFT_GUTTER = 220;

interface Props {
  filter: "ALL" | MoStatus;
}

export function ProductionGantt({ filter }: Props) {
  const orders = useProductionOrders();
  const products = useProducts();
  const wcs = useWorkCenters();

  const { rows, dayFrom, dayTo, dayCount } = useMemo(() => {
    const all = (orders.data ?? []).filter((o) => filter === "ALL" || o.status === filter);
    const windowed = all.map(parseWindow).filter((r) => r.start && r.end);
    if (windowed.length === 0) {
      return { rows: [] as TimelineRow[], dayFrom: 0, dayTo: 0, dayCount: 0 };
    }
    const minMs = Math.min(...windowed.map((r) => r.start!.getTime()));
    const maxMs = Math.max(...windowed.map((r) => r.end!.getTime()));
    const from = floorDay(minMs);
    const to = ceilDay(maxMs);
    const days = Math.max(1, Math.round((to - from) / DAY));
    return { rows: windowed, dayFrom: from, dayTo: to, dayCount: days };
  }, [orders.data, filter]);

  const productCode = useMemo(() => {
    const m = new Map<string, string>();
    products.data?.forEach((p) => m.set(p.id, p.code));
    return m;
  }, [products.data]);

  const wcCode = useMemo(() => {
    const m = new Map<string, string>();
    wcs.data?.forEach((w) => m.set(w.id, w.code));
    return m;
  }, [wcs.data]);

  if (rows.length === 0) {
    return (
      <div className="flex items-center justify-center rounded-lg border border-dashed border-slate-300 bg-white p-12 text-sm text-slate-500">
        No orders with planned dates fall in the current filter.
      </div>
    );
  }

  const totalWidth = LEFT_GUTTER + dayCount * 28;
  const totalHeight = HEADER_HEIGHT + rows.length * ROW_HEIGHT;

  return (
    <div className="overflow-auto rounded-lg border border-slate-200 bg-white shadow-sm">
      <svg width={totalWidth} height={totalHeight} className="block">
        {/* day grid + header */}
        <DayHeader from={dayFrom} count={dayCount} />
        {Array.from({ length: dayCount }).map((_, i) => (
          <line
            key={`grid-${i}`}
            x1={LEFT_GUTTER + (i + 1) * 28}
            x2={LEFT_GUTTER + (i + 1) * 28}
            y1={0}
            y2={totalHeight}
            stroke="#f1f5f9"
          />
        ))}
        {/* rows */}
        {rows.map((r, i) => (
          <GanttRow
            key={r.order.id}
            row={r}
            index={i}
            dayFrom={dayFrom}
            dayCount={dayCount}
            productCode={productCode.get(r.order.product_variant_id) ?? r.order.number}
            wcCode={wcCode}
          />
        ))}
      </svg>
    </div>
  );
}

interface TimelineRow {
  order: ProductionOrderOut;
  start: Date | null;
  end: Date | null;
}

function parseWindow(o: ProductionOrderOut): TimelineRow {
  const start = o.planned_start ? new Date(o.planned_start) : null;
  let end = o.planned_end ? new Date(o.planned_end) : null;
  // Some MOs come in with planned_start only — pad to a 1-day window
  // so the bar still renders. Phase 1f's release path stamps both
  // dates today, but defensively we handle the partial case.
  if (start && !end) end = new Date(start.getTime() + DAY);
  if (!start && end) return { order: o, start: end, end };
  return { order: o, start, end };
}

function floorDay(ms: number) {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

function ceilDay(ms: number) {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime() + DAY;
}

function DayHeader({ from, count }: { from: number; count: number }) {
  return (
    <g>
      <rect x={0} y={0} width={LEFT_GUTTER + count * 28} height={HEADER_HEIGHT} fill="#f8fafc" />
      <line
        x1={0}
        x2={LEFT_GUTTER + count * 28}
        y1={HEADER_HEIGHT}
        y2={HEADER_HEIGHT}
        stroke="#e2e8f0"
      />
      {Array.from({ length: count }).map((_, i) => {
        const day = new Date(from + i * DAY);
        const label = `${day.getMonth() + 1}/${day.getDate()}`;
        const x = LEFT_GUTTER + i * 28;
        return (
          <text
            key={i}
            x={x + 14}
            y={HEADER_HEIGHT - 10}
            textAnchor="middle"
            fontSize={10}
            fill="#475569"
          >
            {label}
          </text>
        );
      })}
    </g>
  );
}

function GanttRow({
  row,
  index,
  dayFrom,
  dayCount,
  productCode,
  wcCode,
}: {
  row: TimelineRow;
  index: number;
  dayFrom: number;
  dayCount: number;
  productCode: string;
  wcCode: Map<string, string>;
}) {
  const ops = useProductionOperations(row.order.id);
  const y = HEADER_HEIGHT + index * ROW_HEIGHT;
  const labelY = y + ROW_HEIGHT / 2;

  // Draw the parent window as a faint backdrop bar so MOs without
  // op-level dates still show somewhere on the timeline.
  const startMs = row.start!.getTime();
  const endMs = row.end!.getTime();
  const x1 = LEFT_GUTTER + ((startMs - dayFrom) / DAY) * 28;
  const x2 = LEFT_GUTTER + ((endMs - dayFrom) / DAY) * 28;

  return (
    <g>
      <rect
        x={0}
        y={y}
        width={LEFT_GUTTER + dayCount * 28}
        height={ROW_HEIGHT}
        fill={index % 2 === 0 ? "white" : "#f8fafc"}
      />
      <text x={12} y={labelY - 4} fontSize={12} fontWeight={600} fill="#0f172a">
        {row.order.number}
      </text>
      <text x={12} y={labelY + 12} fontSize={10} fill="#64748b">
        {productCode} · {row.order.status}
      </text>

      {/* Parent window backdrop */}
      <rect
        x={x1}
        y={y + 12}
        width={Math.max(2, x2 - x1)}
        height={ROW_HEIGHT - 24}
        fill="#dbe2ff"
        opacity={0.5}
        rx={3}
      />

      {/* Ops painted as evenly-spaced segments across the window. */}
      {ops.data?.map((op, i, arr) => (
        <OperationBar
          key={op.id}
          op={op}
          y={y}
          windowX1={x1}
          windowX2={x2}
          index={i}
          total={arr.length}
          wcCode={op.work_center_id ? wcCode.get(op.work_center_id) ?? "" : ""}
        />
      ))}
    </g>
  );
}

function OperationBar({
  op,
  y,
  windowX1,
  windowX2,
  index,
  total,
  wcCode,
}: {
  op: ProductionOperationOut;
  y: number;
  windowX1: number;
  windowX2: number;
  index: number;
  total: number;
  wcCode: string;
}) {
  const span = Math.max(2, windowX2 - windowX1);
  // Equal share of the parent window per op, in routing-sequence
  // order. When per-op planned dates land in a follow-up phase, swap
  // to those directly.
  const segWidth = span / Math.max(1, total);
  const x = windowX1 + index * segWidth;
  const fill = OP_COLOR[op.status] ?? "#94a3b8";

  return (
    <g>
      <rect
        x={x + 1}
        y={y + 18}
        width={Math.max(2, segWidth - 2)}
        height={ROW_HEIGHT - 36}
        fill={fill}
        rx={3}
      >
        <title>
          {op.code} · {op.status} · {wcCode || "—"} · {op.qty_good}/{op.qty_planned}
        </title>
      </rect>
      {segWidth > 60 && (
        <text
          x={x + 6}
          y={y + ROW_HEIGHT / 2 + 3}
          fontSize={10}
          fill="white"
          fontWeight={500}
        >
          {op.code}
        </text>
      )}
    </g>
  );
}

const OP_COLOR: Record<OperationStatus, string> = {
  PENDING: "#fbbf24",
  IN_PROGRESS: "#3b82f6",
  COMPLETED: "#10b981",
  BLOCKED: "#ef4444",
};
