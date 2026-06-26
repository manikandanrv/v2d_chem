/**
 * Phase M1 — `/merchandising/styles` MVP page.
 *
 * Master-detail layout matching `/sales` and `/master/boms`.
 * Detail tabs:
 *  - **Header** — read-only summary of header fields.
 *  - **Axes** — axis + value editor (size matrix designer).
 *  - **Matrix** — SkuMatrixGrid in readonly mode showing every
 *    materialised SKU; **Explode** button materialises the
 *    cartesian product into ProductVariants + StyleSkus.
 *  - **Rules** — list of consumption rules (read-only for v1;
 *    full editor lands in Phase M3).
 */

import { useMemo, useState } from "react";

import {
  StyleAxisOut,
  StyleAxisValueOut,
  StyleOut,
  useExplodeStyle,
  useDeleteStyle,
  useProductVariants,
  useStyleAxes,
  useStyleAxisValues,
  useStyleSkus,
  useStyles,
  useUoms,
  useConsumptionRules,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toaster";
import { cn } from "@/lib/utils";
import {
  AxisSpec,
  SkuCell,
  SkuMatrixGrid,
} from "@/components/widgets/SkuMatrixGrid";

import { CreateStyleModal } from "./merchandising/CreateStyleModal";
import { StyleAxisEditor } from "./merchandising/StyleAxisEditor";

const LIFECYCLE_VARIANT: Record<string, "active" | "pending" | "revoked"> = {
  DRAFT: "pending",
  DEVELOPMENT: "pending",
  APPROVED: "active",
  IN_PRODUCTION: "active",
  DISCONTINUED: "revoked",
};

export function StylesPage() {
  const styles = useStyles();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  const sorted = useMemo(
    () =>
      [...(styles.data ?? [])].sort((a, b) =>
        a.style_number.localeCompare(b.style_number),
      ),
    [styles.data],
  );
  const selected = sorted.find((s) => s.id === selectedId) ?? sorted[0] ?? null;

  return (
    <section className="space-y-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Merchandising · Styles</h1>
          <p className="text-sm text-slate-500">
            Apparel style master with size / colour matrix. Adding axes and
            clicking <strong>Explode</strong> materialises the cartesian
            product into product variants + StyleSkus that the rest of the
            ERP picks up unchanged.
          </p>
        </div>
        <Button size="sm" onClick={() => setShowCreate(true)}>
          + New style
        </Button>
      </header>

      <div className="grid grid-cols-12 gap-4">
        <aside className="col-span-12 md:col-span-5 lg:col-span-4">
          <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
            <header className="border-b border-slate-200 px-3 py-2 text-xs font-medium text-slate-600">
              Styles ({sorted.length})
            </header>
            <ul className="max-h-[60vh] overflow-y-auto">
              {sorted.length === 0 && (
                <li className="px-3 py-6 text-center text-sm text-slate-500">
                  No styles yet — click <strong>+ New style</strong>.
                </li>
              )}
              {sorted.map((s) => (
                <li
                  key={s.id}
                  className={cn(
                    "cursor-pointer border-b border-slate-100 px-3 py-2 text-xs hover:bg-slate-50",
                    s.id === selected?.id && "bg-brand-50",
                  )}
                  onClick={() => setSelectedId(s.id)}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-medium">{s.style_number}</span>
                    <Badge variant={LIFECYCLE_VARIANT[s.lifecycle] ?? "pending"}>
                      {s.lifecycle}
                    </Badge>
                  </div>
                  <div className="text-slate-600">{s.name}</div>
                  <div className="text-slate-500">
                    {[s.season, s.brand, s.garment_type].filter(Boolean).join(" · ") || "—"}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </aside>

        <main className="col-span-12 md:col-span-7 lg:col-span-8">
          {selected ? (
            <StyleDetail
              style={selected}
              onDeleted={() => setSelectedId(null)}
            />
          ) : (
            <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
              Pick a style on the left.
            </div>
          )}
        </main>
      </div>

      <CreateStyleModal
        open={showCreate}
        onClose={(createdId) => {
          setShowCreate(false);
          if (createdId) setSelectedId(createdId);
        }}
      />
    </section>
  );
}

function StyleDetail({ style, onDeleted }: { style: StyleOut; onDeleted: () => void }) {
  const [tab, setTab] = useState<"header" | "axes" | "matrix" | "rules">("header");
  const deleteStyle = useDeleteStyle();
  const toast = useToast();
  return (
    <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="font-mono text-lg font-semibold text-slate-900">
              {style.style_number}
            </h2>
            <Badge variant={LIFECYCLE_VARIANT[style.lifecycle] ?? "pending"}>
              {style.lifecycle}
            </Badge>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            {style.name} ·{" "}
            {[style.season, style.brand, style.garment_type, style.fit]
              .filter(Boolean)
              .join(" · ") || "—"}
          </p>
        </div>
        <div className="flex items-center gap-2">
        <Button
          size="sm"
          variant="destructive"
          disabled={deleteStyle.isPending}
          onClick={async () => {
            if (!window.confirm(
              `Delete style "${style.style_number}"? Axes, axis values, and matrix SKUs will cascade. ` +
              "ProductVariants explode-d from the style are kept (FK SET NULL)."
            )) return;
            try {
              await deleteStyle.mutateAsync(style.id);
              toast.success(`Deleted ${style.style_number}`);
              onDeleted();
            } catch (e) {
              toast.errorFromApi(e);
            }
          }}
        >
          Delete style
        </Button>
        <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
          {(["header", "axes", "matrix", "rules"] as const).map((t) => (
            <button
              key={t}
              className={`rounded px-3 py-1 ${
                tab === t ? "bg-brand-600 text-white" : "text-slate-600"
              }`}
              onClick={() => setTab(t)}
            >
              {t === "header" ? "Header" : t === "axes" ? "Axes" : t === "matrix" ? "Matrix" : "Rules"}
            </button>
          ))}
        </div>
        </div>
      </header>

      <div className="p-4">
        {tab === "header" && <HeaderPanel style={style} />}
        {tab === "axes" && <StyleAxisEditor styleId={style.id} />}
        {tab === "matrix" && <MatrixPanel style={style} />}
        {tab === "rules" && <RulesPanel style={style} />}
      </div>
    </div>
  );
}

function HeaderPanel({ style }: { style: StyleOut }) {
  const fields: Array<[string, string | null]> = [
    ["Style number", style.style_number],
    ["Name", style.name],
    ["Season", style.season],
    ["Brand", style.brand],
    ["Garment type", style.garment_type],
    ["Fabric type", style.fabric_type],
    ["Gender", style.gender],
    ["Age group", style.age_group],
    ["Fit", style.fit],
    ["Collection", style.collection],
    ["Lifecycle", style.lifecycle],
    ["Planning override", style.planning_strategy_override],
    ["Notes", style.notes],
  ];
  return (
    <table className="w-full text-xs">
      <tbody>
        {fields.map(([k, v]) => (
          <tr key={k} className="border-b border-slate-100">
            <td className="px-2 py-1 text-slate-500">{k}</td>
            <td className="px-2 py-1 font-medium">{v ?? "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function MatrixPanel({ style }: { style: StyleOut }) {
  const axes = useStyleAxes(style.id);
  const allValues = useStyleAxisValues();
  const skus = useStyleSkus(style.id);
  const variants = useProductVariants();
  const explode = useExplodeStyle();
  const toast = useToast();

  const valuesByAxisId = useMemo(() => {
    const m = new Map<string, StyleAxisValueOut[]>();
    for (const v of allValues.data ?? []) {
      const arr = m.get(v.style_axis_id) ?? [];
      arr.push(v);
      m.set(v.style_axis_id, arr);
    }
    return m;
  }, [allValues.data]);

  const axisSpecs = useMemo<AxisSpec[]>(() => {
    return [...(axes.data ?? [])]
      .sort((a, b) => a.sequence - b.sequence)
      .map((ax: StyleAxisOut) => ({
        code: ax.code,
        name: ax.name,
        values: (valuesByAxisId.get(ax.id) ?? [])
          .slice()
          .sort((a, b) => a.sequence - b.sequence)
          .map((v) => ({ code: v.code, name: v.name })),
      }));
  }, [axes.data, valuesByAxisId]);

  const variantById = useMemo(() => {
    const m = new Map<string, string>();
    for (const v of variants.data ?? []) m.set(v.id, v.code);
    return m;
  }, [variants.data]);

  const cells = useMemo<SkuCell[]>(() => {
    return (skus.data ?? []).map((s) => ({
      axisValues: s.axis_values,
      productVariantId: s.product_variant_id,
      variantCode: variantById.get(s.product_variant_id),
    }));
  }, [skus.data, variantById]);

  // Cartesian product cell-count vs. existing — simple gauge of "more
  // to materialise".
  const expectedCells = axisSpecs.reduce(
    (acc, ax) => acc * Math.max(1, ax.values.length),
    axisSpecs.length === 0 ? 0 : 1,
  );
  const remaining = Math.max(0, expectedCells - cells.length);

  async function doExplode() {
    try {
      const out = await explode.mutateAsync(style.id);
      toast.success(
        `Explode complete: ${out.created_variants} new variants · ${out.created_skus} new SKUs.`,
      );
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-slate-500">
          {axisSpecs.length === 0 ? (
            <>Add axes on the <strong>Axes</strong> tab to render the matrix.</>
          ) : (
            <>
              {expectedCells} cell{expectedCells === 1 ? "" : "s"} expected ·{" "}
              {cells.length} materialised
              {remaining > 0 ? (
                <span className="ml-1 text-amber-700">· {remaining} pending — click Explode</span>
              ) : (
                <span className="ml-1 text-emerald-700">· up to date</span>
              )}
            </>
          )}
        </p>
        <Button
          size="sm"
          onClick={doExplode}
          disabled={axisSpecs.length === 0 || explode.isPending}
        >
          {explode.isPending ? "Exploding…" : "Explode matrix"}
        </Button>
      </div>
      {axisSpecs.length > 0 && (
        <SkuMatrixGrid axes={axisSpecs} cells={cells} mode="readonly" />
      )}
    </div>
  );
}

function RulesPanel({ style }: { style: StyleOut }) {
  const rules = useConsumptionRules(style.id);
  const variants = useProductVariants();
  const uoms = useUoms();
  const variantById = useMemo(() => {
    const m = new Map<string, string>();
    for (const v of variants.data ?? []) m.set(v.id, v.code);
    return m;
  }, [variants.data]);
  const uomById = useMemo(() => {
    const m = new Map<string, string>();
    for (const u of uoms.data ?? []) m.set(u.id, u.code);
    return m;
  }, [uoms.data]);

  if (rules.isLoading) return <p className="text-sm text-slate-500">Loading…</p>;
  if ((rules.data ?? []).length === 0) {
    return (
      <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
        No consumption rules yet. Phase M3 ships the rule editor; for now,
        seed via <code>POST /master/consumption-rules</code> and they show up
        here read-only.
      </p>
    );
  }
  return (
    <table className="w-full text-xs">
      <thead className="text-slate-500">
        <tr>
          <th className="px-2 py-1 text-left">Component</th>
          <th className="px-2 py-1 text-left">Predicate</th>
          <th className="px-2 py-1 text-right">Qty / garment</th>
          <th className="px-2 py-1 text-left">UoM</th>
          <th className="px-2 py-1 text-right">Scrap %</th>
        </tr>
      </thead>
      <tbody>
        {rules.data!.map((r) => (
          <tr key={r.id} className="border-t border-slate-100">
            <td className="px-2 py-1 font-mono">
              {variantById.get(r.component_variant_id) ?? "—"}
            </td>
            <td className="px-2 py-1 font-mono text-[11px] text-slate-500">
              {Object.keys(r.axis_predicate).length === 0
                ? "(any)"
                : Object.entries(r.axis_predicate)
                    .map(([k, v]) => `${k}=${v}`)
                    .join(" · ")}
            </td>
            <td className="px-2 py-1 text-right tabular-nums">
              {Number(r.qty_per_garment).toLocaleString()}
            </td>
            <td className="px-2 py-1">{uomById.get(r.uom_id) ?? "—"}</td>
            <td className="px-2 py-1 text-right tabular-nums">
              {Number(r.scrap_pct).toFixed(2)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
