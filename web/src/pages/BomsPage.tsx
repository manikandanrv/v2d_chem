/**
 * Phase B1 — `/master/boms` page.
 *
 * Master-detail layout matching `/production` and `/sales`:
 *  - Left: BOM list with code, name, parent variant, default badge.
 *  - Right: BOM detail with line table + Add-line + per-line
 *    Where-used drawer (calls Phase C-pre `/master/bom-where-used`).
 *
 * Recursive multi-level explode tree-view lands in Sprint 3 (Phase B2).
 */

import { useMemo, useState } from "react";

import {
  BomLineOut,
  BomOut,
  useBomLines,
  useBomWhereUsed,
  useBoms,
  useDeleteBom,
  useDeleteBomLine,
  useProductVariants,
  useUoms,
  useUpdateBom,
  useUpdateBomLine,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { cn } from "@/lib/utils";

import { AddBomLineModal } from "./master/AddBomLineModal";
import { BomExplodeDrawer } from "./master/BomExplodeDrawer";
import { CreateBomModal } from "./master/CreateBomModal";

export function BomsPage() {
  const boms = useBoms();
  const variants = useProductVariants();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  const variantById = useMemo(() => {
    const m = new Map<string, string>();
    for (const v of variants.data ?? []) m.set(v.id, v.code);
    return m;
  }, [variants.data]);

  const sorted = useMemo(
    () => [...(boms.data ?? [])].sort((a, b) => a.code.localeCompare(b.code)),
    [boms.data],
  );
  const selected = sorted.find((b) => b.id === selectedId) ?? sorted[0] ?? null;

  return (
    <section className="space-y-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Bills of materials</h1>
          <p className="text-sm text-slate-500">
            Single-level BOM headers + lines. Default-active BOMs feed
            <code className="mx-1">create_production_order</code> and the
            material-flow sankey. Where-used drawer surfaces every BOM that
            consumes a given component.
          </p>
        </div>
        <Button size="sm" onClick={() => setShowCreate(true)}>
          + New BOM
        </Button>
      </header>

      <div className="grid grid-cols-12 gap-4">
        <aside className="col-span-12 md:col-span-5 lg:col-span-4">
          <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
            <header className="border-b border-slate-200 px-3 py-2 text-xs font-medium text-slate-600">
              BOMs ({sorted.length})
            </header>
            <ul className="max-h-[60vh] overflow-y-auto">
              {sorted.length === 0 && (
                <li className="px-3 py-6 text-center text-sm text-slate-500">
                  No BOMs yet — click <strong>+ New BOM</strong>.
                </li>
              )}
              {sorted.map((bom) => (
                <li
                  key={bom.id}
                  className={cn(
                    "cursor-pointer border-b border-slate-100 px-3 py-2 text-xs hover:bg-slate-50",
                    bom.id === selected?.id && "bg-brand-50",
                  )}
                  onClick={() => setSelectedId(bom.id)}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-medium">{bom.code}</span>
                    <div className="flex gap-1">
                      {bom.is_default && <Badge variant="active">default</Badge>}
                      {!bom.is_active && <Badge variant="revoked">inactive</Badge>}
                    </div>
                  </div>
                  <div className="text-slate-600">{bom.name}</div>
                  <div className="text-slate-500">
                    output {Number(bom.output_qty).toLocaleString()} ·{" "}
                    {bom.product_variant_id
                      ? variantById.get(bom.product_variant_id) ?? "—"
                      : "(product-level)"}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </aside>

        <main className="col-span-12 md:col-span-7 lg:col-span-8">
          {selected ? (
            <BomDetail
              bom={selected}
              variantById={variantById}
              onDeleted={() => setSelectedId(null)}
            />
          ) : (
            <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
              Pick a BOM on the left.
            </div>
          )}
        </main>
      </div>

      <CreateBomModal
        open={showCreate}
        onClose={(createdId) => {
          setShowCreate(false);
          if (createdId) setSelectedId(createdId);
        }}
      />
    </section>
  );
}

function BomDetail({
  bom,
  variantById,
  onDeleted,
}: {
  bom: BomOut;
  variantById: Map<string, string>;
  onDeleted: () => void;
}) {
  const lines = useBomLines(bom.id);
  const uoms = useUoms();
  const del = useDeleteBomLine();
  const updateLine = useUpdateBomLine();
  const updateBom = useUpdateBom();
  const deleteBom = useDeleteBom();
  const toast = useToast();
  const [showAdd, setShowAdd] = useState(false);
  const [whereUsedFor, setWhereUsedFor] = useState<string | null>(null);
  const [showExplode, setShowExplode] = useState(false);
  const [editingBom, setEditingBom] = useState(false);
  const [editingLine, setEditingLine] = useState<BomLineOut | null>(null);

  const uomById = useMemo(() => {
    const m = new Map<string, string>();
    for (const u of uoms.data ?? []) m.set(u.id, u.code);
    return m;
  }, [uoms.data]);

  const sortedLines = useMemo(
    () => [...(lines.data ?? [])].sort((a, b) => a.sequence - b.sequence),
    [lines.data],
  );
  const nextSequence = sortedLines.length
    ? sortedLines[sortedLines.length - 1].sequence + 10
    : 10;

  return (
    <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="font-mono text-lg font-semibold text-slate-900">{bom.code}</h2>
            {bom.is_default && <Badge variant="active">default</Badge>}
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            {bom.name} · output{" "}
            <strong className="tabular-nums">{Number(bom.output_qty).toLocaleString()}</strong> ·{" "}
            {bom.product_variant_id
              ? `parent ${variantById.get(bom.product_variant_id) ?? "—"}`
              : "(product-level)"}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="outline" onClick={() => setShowExplode(true)}>
            Multi-level explode
          </Button>
          <Button size="sm" variant="outline" onClick={() => setEditingBom(true)}>
            Edit BOM
          </Button>
          <Button
            size="sm"
            variant="destructive"
            disabled={deleteBom.isPending}
            onClick={async () => {
              if (!window.confirm(`Delete BOM "${bom.code}"? Lines will be removed too.`)) return;
              try {
                await deleteBom.mutateAsync(bom.id);
                toast.success(`Deleted ${bom.code}`);
                onDeleted();
              } catch (e) {
                toast.errorFromApi(e);
              }
            }}
          >
            Delete BOM
          </Button>
          <Button size="sm" onClick={() => setShowAdd(true)}>
            + Add line
          </Button>
        </div>
      </header>

      {sortedLines.length === 0 ? (
        <p className="m-4 rounded-md border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
          No lines yet. Click <strong>+ Add line</strong> to add one.
        </p>
      ) : (
        <table className="w-full text-xs">
          <thead className="text-slate-500">
            <tr>
              <th className="px-2 py-1 text-left">#</th>
              <th className="px-2 py-1 text-left">Component</th>
              <th className="px-2 py-1 text-right">Qty</th>
              <th className="px-2 py-1 text-left">UoM</th>
              <th className="px-2 py-1 text-right">Scrap %</th>
              <th className="px-2 py-1 text-right">Op seq</th>
              <th className="px-2 py-1 text-right"></th>
            </tr>
          </thead>
          <tbody>
            {sortedLines.map((ln) => (
              <BomLineRow
                key={ln.id}
                line={ln}
                variantCode={variantById.get(ln.component_variant_id) ?? "—"}
                uomCode={uomById.get(ln.uom_id) ?? "—"}
                onWhereUsed={() => setWhereUsedFor(ln.component_variant_id)}
                onEdit={() => setEditingLine(ln)}
                onDelete={async () => {
                  if (!confirm(`Delete line #${ln.sequence}?`)) return;
                  try {
                    await del.mutateAsync(ln.id);
                    toast.success("Line deleted.");
                  } catch (e) {
                    toast.errorFromApi(e);
                  }
                }}
              />
            ))}
          </tbody>
        </table>
      )}

      <AddBomLineModal
        open={showAdd}
        onClose={() => setShowAdd(false)}
        bomId={bom.id}
        nextSequence={nextSequence}
      />
      <WhereUsedDrawer
        componentVariantId={whereUsedFor}
        componentCode={
          whereUsedFor ? variantById.get(whereUsedFor) ?? whereUsedFor : ""
        }
        onClose={() => setWhereUsedFor(null)}
      />
      <BomExplodeDrawer
        open={showExplode}
        onClose={() => setShowExplode(false)}
        bomId={bom.id}
        bomCode={bom.code}
      />

      {editingBom && (
        <EditBomModal
          bom={bom}
          busy={updateBom.isPending}
          onClose={() => setEditingBom(false)}
          onSave={async (body) => {
            try {
              await updateBom.mutateAsync({ id: bom.id, body });
              toast.success("BOM updated.");
              setEditingBom(false);
            } catch (e) {
              toast.errorFromApi(e);
            }
          }}
        />
      )}

      {editingLine && (
        <EditBomLineModal
          line={editingLine}
          busy={updateLine.isPending}
          onClose={() => setEditingLine(null)}
          onSave={async (body) => {
            try {
              await updateLine.mutateAsync({ id: editingLine.id, body });
              toast.success("Line updated.");
              setEditingLine(null);
            } catch (e) {
              toast.errorFromApi(e);
            }
          }}
        />
      )}
    </div>
  );
}

function EditBomModal({
  bom,
  busy,
  onClose,
  onSave,
}: {
  bom: BomOut;
  busy: boolean;
  onClose: () => void;
  onSave: (body: Record<string, unknown>) => void;
}) {
  const [name, setName] = useState(bom.name);
  const [outputQty, setOutputQty] = useState(String(bom.output_qty));
  const [isDefault, setIsDefault] = useState(bom.is_default);
  const [isActive, setIsActive] = useState(bom.is_active);
  return (
    <Modal
      open
      title={`Edit ${bom.code}`}
      onClose={onClose}
      primaryLabel={busy ? "Saving…" : "Save"}
      primaryDisabled={busy || !name.trim()}
      onPrimary={() =>
        onSave({
          name: name.trim(),
          output_qty: outputQty,
          is_default: isDefault,
          is_active: isActive,
        })
      }
    >
      <div className="space-y-3">
        <label className="block text-sm">
          <span className="mb-1 block font-medium text-slate-700">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="block text-sm">
          <span className="mb-1 block font-medium text-slate-700">Output qty</span>
          <Input
            value={outputQty}
            onChange={(e) => setOutputQty(e.target.value)}
            inputMode="decimal"
          />
        </label>
        <div className="flex gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={isDefault}
              onChange={(e) => setIsDefault(e.target.checked)}
            />
            Default for variant
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
            />
            Active
          </label>
        </div>
      </div>
    </Modal>
  );
}

function EditBomLineModal({
  line,
  busy,
  onClose,
  onSave,
}: {
  line: BomLineOut;
  busy: boolean;
  onClose: () => void;
  onSave: (body: Record<string, unknown>) => void;
}) {
  const [qty, setQty] = useState(String(line.qty));
  const [scrapPct, setScrapPct] = useState(String(line.scrap_pct));
  const [opSeq, setOpSeq] = useState(
    line.operation_sequence != null ? String(line.operation_sequence) : "",
  );
  return (
    <Modal
      open
      title={`Edit line #${line.sequence}`}
      onClose={onClose}
      primaryLabel={busy ? "Saving…" : "Save"}
      primaryDisabled={busy}
      onPrimary={() =>
        onSave({
          qty,
          scrap_pct: scrapPct,
          operation_sequence: opSeq === "" ? null : Number(opSeq),
        })
      }
    >
      <div className="grid grid-cols-3 gap-3">
        <label className="text-sm">
          <span className="mb-1 block font-medium text-slate-700">Qty</span>
          <Input value={qty} onChange={(e) => setQty(e.target.value)} inputMode="decimal" />
        </label>
        <label className="text-sm">
          <span className="mb-1 block font-medium text-slate-700">Scrap %</span>
          <Input
            value={scrapPct}
            onChange={(e) => setScrapPct(e.target.value)}
            inputMode="decimal"
          />
        </label>
        <label className="text-sm">
          <span className="mb-1 block font-medium text-slate-700">Op seq</span>
          <Input
            value={opSeq}
            onChange={(e) => setOpSeq(e.target.value)}
            inputMode="numeric"
            placeholder="any"
          />
        </label>
      </div>
    </Modal>
  );
}

function BomLineRow({
  line,
  variantCode,
  uomCode,
  onWhereUsed,
  onEdit,
  onDelete,
}: {
  line: BomLineOut;
  variantCode: string;
  uomCode: string;
  onWhereUsed: () => void;
  onEdit: () => void;
  onDelete: () => void;
}) {
  return (
    <tr className="border-t border-slate-100">
      <td className="px-2 py-1 text-slate-400">{line.sequence}</td>
      <td className="px-2 py-1 font-mono">{variantCode}</td>
      <td className="px-2 py-1 text-right tabular-nums">
        {Number(line.qty).toLocaleString()}
      </td>
      <td className="px-2 py-1">{uomCode}</td>
      <td className="px-2 py-1 text-right tabular-nums">
        {Number(line.scrap_pct).toFixed(2)}
      </td>
      <td className="px-2 py-1 text-right tabular-nums text-slate-500">
        {line.operation_sequence ?? "—"}
      </td>
      <td className="px-2 py-1 text-right">
        <div className="inline-flex gap-1">
          <button
            onClick={onWhereUsed}
            className="rounded border border-slate-200 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-100"
          >
            Where used
          </button>
          <button
            onClick={onEdit}
            className="rounded border border-slate-200 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-100"
          >
            Edit
          </button>
          <button
            onClick={onDelete}
            className="rounded border border-rose-200 px-2 py-0.5 text-[11px] text-rose-600 hover:bg-rose-50"
          >
            Delete
          </button>
        </div>
      </td>
    </tr>
  );
}

function WhereUsedDrawer({
  componentVariantId,
  componentCode,
  onClose,
}: {
  componentVariantId: string | null;
  componentCode: string;
  onClose: () => void;
}) {
  const wu = useBomWhereUsed(componentVariantId ?? undefined);
  return (
    <Drawer
      open={Boolean(componentVariantId)}
      onClose={onClose}
      title={`Where used · ${componentCode}`}
      subtitle="BOMs that consume this component on at least one line."
      widthPx={780}
    >
      {wu.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {wu.data && wu.data.row_count === 0 && (
        <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
          No other BOM consumes this component.
        </p>
      )}
      {wu.data && wu.data.row_count > 0 && (
        <table className="w-full text-xs">
          <thead className="text-slate-500">
            <tr>
              <th className="px-2 py-1 text-left">BOM</th>
              <th className="px-2 py-1 text-left">Parent variant</th>
              <th className="px-2 py-1 text-right">Qty</th>
              <th className="px-2 py-1 text-right">Scrap %</th>
              <th className="px-2 py-1 text-center">Default</th>
            </tr>
          </thead>
          <tbody>
            {wu.data.rows.map((r) => (
              <tr key={r.line_id} className="border-t border-slate-100">
                <td className="px-2 py-1 font-mono">{r.bom_code}</td>
                <td className="px-2 py-1">{r.parent_variant_code ?? "—"}</td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(r.qty).toLocaleString()}
                </td>
                <td className="px-2 py-1 text-right tabular-nums">
                  {Number(r.scrap_pct).toFixed(2)}
                </td>
                <td className="px-2 py-1 text-center">
                  {r.is_default ? <Badge variant="active">yes</Badge> : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Drawer>
  );
}
