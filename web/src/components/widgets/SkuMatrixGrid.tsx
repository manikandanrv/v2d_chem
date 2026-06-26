/**
 * Phase C-vp — SKU matrix grid.
 *
 * Renders a 2-axis (or higher with collapse) cell grid for a Style.
 * Used by:
 *   * `/merchandising/styles/{id}/explode` — read-only preview of the
 *     materialised cells.
 *   * `/sales/orders/{id}` — order-by-matrix entry. The clerk sees
 *     the SIZE × COLOR grid for the chosen style, types qty into
 *     each cell, and the form generates one SO line per non-zero
 *     cell.
 *
 * Axes beyond the first two collapse into a row label (e.g. for
 * SIZE × COLOR × FIT with 2 fits, the grid renders twice — once
 * per fit).
 */

import { ReactNode, useMemo } from "react";

export interface SkuCell {
  /** Map from axis code → axis value code, e.g. {COLOR:"RED", SIZE:"M"}. */
  axisValues: Record<string, string>;
  /** Variant id materialised for this cell (when StyleSku exists). */
  productVariantId?: string;
  /** Variant code (read-only display). */
  variantCode?: string;
}

export interface AxisSpec {
  code: string;
  name: string;
  values: Array<{ code: string; name: string }>;
}

interface ReadOnlyProps {
  axes: AxisSpec[];
  cells: SkuCell[];
  mode?: "readonly";
}

interface EditableProps {
  axes: AxisSpec[];
  cells: SkuCell[];
  mode: "qty";
  /** Map from cell key (axis-values JSON) → qty string. */
  values: Record<string, string>;
  onChange: (cellKey: string, value: string) => void;
  qtyPlaceholder?: string;
}

type Props = ReadOnlyProps | EditableProps;

function cellKey(axisValues: Record<string, string>): string {
  return Object.keys(axisValues)
    .sort()
    .map((k) => `${k}=${axisValues[k]}`)
    .join("|");
}

export function SkuMatrixGrid(props: Props) {
  const { axes, cells } = props;

  if (axes.length === 0) {
    return (
      <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
        Style has no axes — add at least one axis (e.g. SIZE) to render the matrix.
      </p>
    );
  }

  // Pick the first two axes as the X / Y of each grid; the rest
  // collapse into per-grid labels (one grid per remaining-axis combo).
  const xAxis = axes[0];
  const yAxis = axes.length > 1 ? axes[1] : null;
  const collapseAxes = axes.slice(2);

  // Build a list of "outer combos" — one per remaining-axis cartesian product.
  const outerCombos = useMemo(() => {
    if (collapseAxes.length === 0) return [{}] as Record<string, string>[];
    let acc: Record<string, string>[] = [{}];
    for (const ax of collapseAxes) {
      const next: Record<string, string>[] = [];
      for (const a of acc) {
        for (const v of ax.values) {
          next.push({ ...a, [ax.code]: v.code });
        }
      }
      acc = next;
    }
    return acc;
  }, [collapseAxes]);

  const cellByKey = useMemo(() => {
    const m = new Map<string, SkuCell>();
    for (const c of cells) m.set(cellKey(c.axisValues), c);
    return m;
  }, [cells]);

  return (
    <div className="space-y-4">
      {outerCombos.map((outer, i) => (
        <div key={i} className="rounded-md border border-slate-200 bg-white p-3">
          {Object.keys(outer).length > 0 && (
            <div className="mb-2 text-xs text-slate-500">
              {Object.entries(outer)
                .map(([k, v]) => `${k} = ${v}`)
                .join(" · ")}
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="text-xs">
              <thead>
                <tr>
                  <th className="px-2 py-1 text-left text-slate-500">
                    {yAxis ? `${yAxis.name} \\ ${xAxis.name}` : xAxis.name}
                  </th>
                  {xAxis.values.map((xv) => (
                    <th
                      key={xv.code}
                      className="border-b border-slate-200 px-2 py-1 text-center text-slate-600"
                    >
                      {xv.code}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(yAxis?.values ?? [{ code: "_", name: "" }]).map((yv) => (
                  <tr key={yv.code}>
                    <th className="px-2 py-1 text-left text-slate-600">
                      {yv.name || "—"}
                    </th>
                    {xAxis.values.map((xv) => {
                      const av: Record<string, string> = {
                        ...outer,
                        [xAxis.code]: xv.code,
                      };
                      if (yAxis) av[yAxis.code] = yv.code;
                      const key = cellKey(av);
                      const cell = cellByKey.get(key);
                      return (
                        <td
                          key={xv.code}
                          className="border-b border-r border-slate-100 px-1 py-1 align-top"
                          title={cell?.variantCode ?? ""}
                        >
                          <CellBody
                            mode={"mode" in props && props.mode === "qty" ? "qty" : "readonly"}
                            cell={cell}
                            cellKey={key}
                            qtyValue={
                              "mode" in props && props.mode === "qty"
                                ? props.values[key] ?? ""
                                : ""
                            }
                            onQty={(v) =>
                              "mode" in props && props.mode === "qty"
                                ? props.onChange(key, v)
                                : undefined
                            }
                            qtyPlaceholder={
                              "mode" in props && props.mode === "qty"
                                ? props.qtyPlaceholder
                                : undefined
                            }
                          />
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
}

function CellBody({
  mode,
  cell,
  cellKey,
  qtyValue,
  onQty,
  qtyPlaceholder,
}: {
  mode: "readonly" | "qty";
  cell: SkuCell | undefined;
  cellKey: string;
  qtyValue: string;
  onQty?: (v: string) => void;
  qtyPlaceholder?: string;
}): ReactNode {
  if (!cell) {
    return <span className="text-[10px] text-slate-300">—</span>;
  }
  if (mode === "readonly") {
    return (
      <div className="text-[10px] font-mono text-slate-600">
        {cell.variantCode ?? "✓"}
      </div>
    );
  }
  return (
    <input
      type="number"
      step="any"
      min="0"
      value={qtyValue}
      onChange={(e) => onQty?.(e.target.value)}
      placeholder={qtyPlaceholder ?? "0"}
      aria-label={`qty for ${cellKey}`}
      className="h-7 w-16 rounded border border-slate-200 px-1.5 text-right tabular-nums focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500"
    />
  );
}
