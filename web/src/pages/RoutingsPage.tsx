/**
 * Phase 3l.1 — Routings + visual step editor.
 *
 * Layout: left rail = list of routings with "Clone from template" CTA,
 * right pane = vertical chain editor for the selected routing. Each
 * step is a draggable card showing process_family · code · run_min/UoM
 * · QC flag; drag to reorder, click to open a per-step drawer for
 * detail edits, × to remove.
 *
 * Why drag-to-reorder over a sequence-number input? The chain flow is
 * the primary thing the planner is mentally modelling — a vertical
 * spatial list is closer to that than a flat seq column. We renumber
 * `sequence` server-side after every drop (stride 10) so explicit
 * insertion between rows still works.
 */

import { useMemo, useState } from "react";

import {
  RoutingOperationOut,
  RoutingOut,
  RoutingTemplateOut,
  useCloneRoutingFromTemplate,
  useCreateRoutingOperation,
  useDeleteRoutingOperation,
  useProducts,
  useProductVariants,
  useRoutingOperations,
  useRoutings,
  useRoutingTemplateSteps,
  useRoutingTemplates,
  useUpdateRoutingOperation,
  useWorkCenters,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

export function RoutingsPage() {
  const routings = useRoutings();
  const products = useProducts();

  const [selectedId, setSelectedId] = useState<string | undefined>();
  const [cloneOpen, setCloneOpen] = useState(false);

  const productByVariant = useMemo(() => {
    const m = new Map<string, string>();
    products.data?.forEach((p) => m.set(p.id, p.code));
    return m;
  }, [products.data]);

  const selected = routings.data?.find((r) => r.id === selectedId);

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Routings</h1>
          <p className="mt-1 text-sm text-slate-500">
            Production chains per product/variant. Pick a routing to edit its steps,
            or clone a preset template.
          </p>
        </div>
        <Button onClick={() => setCloneOpen(true)}>+ Clone from template</Button>
      </header>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-[320px_1fr]">
        {/* List */}
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
          <ul className="divide-y divide-slate-100 text-sm">
            {routings.data?.map((r) => (
              <li
                key={r.id}
                onClick={() => setSelectedId(r.id)}
                className={`cursor-pointer px-3 py-2 ${
                  r.id === selectedId ? "bg-brand-50" : "hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-medium">{r.code}</span>
                  {r.is_default && <Badge variant="active">default</Badge>}
                </div>
                <div className="text-xs text-slate-500">
                  {r.name} · {productByVariant.get(r.product_id) ?? r.product_id.slice(0, 8)}
                </div>
              </li>
            ))}
            {(routings.data?.length ?? 0) === 0 && (
              <li className="px-3 py-6 text-center text-slate-500">
                No routings yet. Clone one from a template to get started.
              </li>
            )}
          </ul>
        </div>

        {/* Editor */}
        <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
          {selected ? (
            <RoutingChainEditor routing={selected} />
          ) : (
            <div className="p-12 text-center text-sm text-slate-500">
              Select a routing on the left.
            </div>
          )}
        </div>
      </div>

      {cloneOpen && (
        <CloneFromTemplateDialog
          onClose={() => setCloneOpen(false)}
          onCloned={(routingId) => {
            setSelectedId(routingId);
            setCloneOpen(false);
          }}
        />
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Chain editor — vertical drag-to-reorder list of routing operations
// ---------------------------------------------------------------------------

function RoutingChainEditor({ routing }: { routing: RoutingOut }) {
  const ops = useRoutingOperations(routing.id);
  const update = useUpdateRoutingOperation();
  const remove = useDeleteRoutingOperation();
  const create = useCreateRoutingOperation();
  const wcs = useWorkCenters();
  const toast = useToast();

  const [editing, setEditing] = useState<RoutingOperationOut | null>(null);
  const [adding, setAdding] = useState(false);

  // Drag-to-reorder uses HTML5 native DnD. ``draggedSeq`` is the
  // sequence of the bar currently being dragged; ``hoverSeq`` is the
  // sequence we'd drop above. On drop, we renumber the affected ops
  // (stride 10) and PATCH each row whose sequence changed.
  const [draggingId, setDraggingId] = useState<string | null>(null);

  async function reorderAfter(sourceId: string, targetSequence: number) {
    if (!ops.data) return;
    const items = [...ops.data].sort((a, b) => a.sequence - b.sequence);
    const sourceIdx = items.findIndex((x) => x.id === sourceId);
    if (sourceIdx < 0) return;
    const source = items.splice(sourceIdx, 1)[0];
    const targetIdx = items.findIndex((x) => x.sequence > targetSequence);
    const insertAt = targetIdx < 0 ? items.length : targetIdx;
    items.splice(insertAt, 0, source);

    // Renumber all rows so post-drop sequence is monotonic.
    const updates = items
      .map((row, i) => ({ row, newSeq: (i + 1) * 10 }))
      .filter(({ row, newSeq }) => row.sequence !== newSeq);

    try {
      // Patch sequentially — the sequence column has a UNIQUE
      // (tenant_id, routing_id, sequence) so two parallel patches
      // would race. Sequential is fast enough for 10-step chains.
      for (const { row, newSeq } of updates) {
        await update.mutateAsync({
          id: row.id,
          routingId: routing.id,
          patch: { sequence: newSeq },
        });
      }
      if (updates.length) toast.success(`Reordered ${updates.length} step(s).`);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <div>
      <header className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div>
          <h2 className="text-base font-semibold">{routing.code}</h2>
          <p className="text-xs text-slate-500">{routing.name}</p>
        </div>
        <Button size="sm" onClick={() => setAdding(true)}>
          + Add step
        </Button>
      </header>

      <ol className="space-y-2 p-4">
        {(ops.data ?? []).map((op, idx) => (
          <li
            key={op.id}
            draggable
            onDragStart={(e) => {
              setDraggingId(op.id);
              e.dataTransfer.effectAllowed = "move";
            }}
            onDragEnd={() => setDraggingId(null)}
            onDragOver={(e) => {
              e.preventDefault();
              e.dataTransfer.dropEffect = "move";
            }}
            onDrop={(e) => {
              e.preventDefault();
              if (draggingId && draggingId !== op.id) {
                void reorderAfter(draggingId, op.sequence);
              }
            }}
            className={`flex cursor-grab items-center gap-3 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 ${
              draggingId === op.id ? "opacity-40" : "hover:border-brand-400 hover:bg-white"
            }`}
            onClick={() => setEditing(op)}
          >
            <span className="select-none text-slate-400">⋮⋮</span>
            <span className="font-mono text-xs text-slate-500">{idx + 1}</span>
            <div className="flex-1">
              <div className="flex items-center gap-2">
                <strong className="text-sm">{op.code}</strong>
                <span className="text-xs text-slate-500">{op.name}</span>
                {op.qc_required && <Badge variant="pending">QC</Badge>}
              </div>
              <div className="text-[11px] text-slate-500">
                {op.process_family} ·{" "}
                {op.work_center_id
                  ? wcs.data?.find((w) => w.id === op.work_center_id)?.code ?? "?"
                  : "—"}{" "}
                · run {op.run_minutes_per_uom} min/UoM · setup {op.setup_minutes} min
              </div>
            </div>
            <button
              onClick={(e) => {
                e.stopPropagation();
                if (!confirm(`Remove step ${op.code}?`)) return;
                void (async () => {
                  try {
                    await remove.mutateAsync({ id: op.id, routingId: routing.id });
                    toast.success("Removed.");
                  } catch (err) {
                    toast.errorFromApi(err);
                  }
                })();
              }}
              className="rounded px-2 py-1 text-xs text-rose-600 hover:bg-rose-50"
            >
              ✕
            </button>
          </li>
        ))}
        {(ops.data?.length ?? 0) === 0 && (
          <li className="rounded-md border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
            No steps yet. Add the first one or clone the routing from a template.
          </li>
        )}
      </ol>

      {editing && (
        <StepDrawer
          op={editing}
          routingId={routing.id}
          workCenters={wcs.data ?? []}
          onClose={() => setEditing(null)}
          onSave={async (patch) => {
            try {
              await update.mutateAsync({ id: editing.id, routingId: routing.id, patch });
              toast.success("Saved.");
              setEditing(null);
            } catch (err) {
              toast.errorFromApi(err);
            }
          }}
        />
      )}

      {adding && (
        <AddStepDialog
          routingId={routing.id}
          nextSequence={(ops.data?.length ?? 0) * 10 + 10}
          workCenters={wcs.data ?? []}
          onClose={() => setAdding(false)}
          onCreate={async (body) => {
            try {
              await create.mutateAsync(body);
              toast.success("Step added.");
              setAdding(false);
            } catch (err) {
              toast.errorFromApi(err);
            }
          }}
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Per-step drawer
// ---------------------------------------------------------------------------

function StepDrawer({
  op,
  routingId: _routingId,
  workCenters,
  onClose,
  onSave,
}: {
  op: RoutingOperationOut;
  routingId: string;
  workCenters: { id: string; code: string; process_family: string }[];
  onClose: () => void;
  onSave: (patch: Partial<RoutingOperationOut>) => Promise<void>;
}) {
  const [draft, setDraft] = useState({
    name: op.name,
    process_family: op.process_family,
    work_center_id: op.work_center_id ?? "",
    setup_minutes: op.setup_minutes,
    run_minutes_per_uom: op.run_minutes_per_uom,
    qc_required: op.qc_required,
  });

  return (
    <Drawer
      open
      onClose={onClose}
      title={`${op.code} · ${op.process_family}`}
      subtitle="Step detail. Code is locked once created since downstream rows reference it."
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          <Button onClick={() => void onSave({
            ...draft,
            work_center_id: draft.work_center_id || null,
          } as Partial<RoutingOperationOut>)}>Save</Button>
        </div>
      }
    >
      <Field label="Name">
        <Input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
      </Field>
      <Field label="Process family">
        <Input
          value={draft.process_family}
          onChange={(e) => setDraft({ ...draft, process_family: e.target.value })}
        />
      </Field>
      <Field label="Work centre">
        <select
          value={draft.work_center_id}
          onChange={(e) => setDraft({ ...draft, work_center_id: e.target.value })}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">— unassigned —</option>
          {workCenters.map((w) => (
            <option key={w.id} value={w.id}>
              {w.code} · {w.process_family}
            </option>
          ))}
        </select>
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Setup minutes">
          <Input
            inputMode="decimal"
            value={draft.setup_minutes}
            onChange={(e) => setDraft({ ...draft, setup_minutes: e.target.value })}
          />
        </Field>
        <Field label="Run min / UoM">
          <Input
            inputMode="decimal"
            value={draft.run_minutes_per_uom}
            onChange={(e) => setDraft({ ...draft, run_minutes_per_uom: e.target.value })}
          />
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={draft.qc_required}
          onChange={(e) => setDraft({ ...draft, qc_required: e.target.checked })}
        />
        QC required for this step
      </label>
    </Drawer>
  );
}

// ---------------------------------------------------------------------------
// Add step dialog
// ---------------------------------------------------------------------------

function AddStepDialog({
  routingId,
  nextSequence,
  workCenters,
  onClose,
  onCreate,
}: {
  routingId: string;
  nextSequence: number;
  workCenters: { id: string; code: string; process_family: string }[];
  onClose: () => void;
  onCreate: (body: {
    routing_id: string;
    sequence: number;
    code: string;
    name: string;
    work_center_id?: string;
    process_family: string;
    run_minutes_per_uom?: string;
    qc_required?: boolean;
  }) => Promise<void>;
}) {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [pf, setPf] = useState("");
  const [wc, setWc] = useState("");
  const [run, setRun] = useState("0");

  return (
    <Modal
      open
      title="Add routing step"
      onClose={onClose}
      primaryLabel="Add"
      primaryDisabled={!code || !name || !pf}
      onPrimary={() =>
        onCreate({
          routing_id: routingId,
          sequence: nextSequence,
          code,
          name,
          process_family: pf,
          work_center_id: wc || undefined,
          run_minutes_per_uom: run || undefined,
        })
      }
    >
      <Field label="Code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} />
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Process family">
        <Input value={pf} onChange={(e) => setPf(e.target.value)} />
      </Field>
      <Field label="Work centre (optional)">
        <select
          value={wc}
          onChange={(e) => setWc(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">—</option>
          {workCenters.map((w) => (
            <option key={w.id} value={w.id}>
              {w.code} · {w.process_family}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Run min / UoM">
        <Input inputMode="decimal" value={run} onChange={(e) => setRun(e.target.value)} />
      </Field>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Clone-from-template dialog
// ---------------------------------------------------------------------------

function CloneFromTemplateDialog({
  onClose,
  onCloned,
}: {
  onClose: () => void;
  onCloned: (routingId: string) => void;
}) {
  const templates = useRoutingTemplates();
  const products = useProducts();
  const variants = useProductVariants();
  const clone = useCloneRoutingFromTemplate();
  const toast = useToast();

  const [templateId, setTemplateId] = useState("");
  const [productId, setProductId] = useState("");
  const [variantId, setVariantId] = useState("");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [isDefault, setIsDefault] = useState(false);

  const steps = useRoutingTemplateSteps(templateId || undefined);

  async function submit() {
    try {
      const r = await clone.mutateAsync({
        template_id: templateId,
        product_id: productId,
        product_variant_id: variantId || undefined,
        code,
        name,
        is_default: isDefault,
      });
      toast.success(`Cloned: ${r.operations_created} step(s).`);
      onCloned(r.routing_id);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  const variantsForProduct = (variants.data ?? []).filter((v) => v.product_id === productId);

  return (
    <Modal
      open
      title="Clone routing from template"
      onClose={onClose}
      primaryLabel={clone.isPending ? "Cloning…" : "Clone"}
      primaryDisabled={!templateId || !productId || !code || !name || clone.isPending}
      onPrimary={submit}
    >
      <Field label="Template">
        <select
          value={templateId}
          onChange={(e) => setTemplateId(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">—</option>
          {templates.data?.map((t: RoutingTemplateOut) => (
            <option key={t.id} value={t.id}>
              {t.code} · {t.name}
            </option>
          ))}
        </select>
      </Field>

      {steps.data && steps.data.length > 0 && (
        <div className="rounded-md border border-slate-200 bg-slate-50 p-2 text-xs">
          <div className="mb-1 font-medium text-slate-600">Preview · {steps.data.length} steps</div>
          <ol className="space-y-0.5">
            {steps.data.map((s) => (
              <li key={s.id} className="flex justify-between">
                <span>
                  {s.sequence}. {s.code} · {s.process_family}
                </span>
                <span className="text-slate-500">{s.default_run_minutes_per_uom} min/UoM</span>
              </li>
            ))}
          </ol>
          <p className="mt-2 text-[11px] text-slate-500">
            Each step is bound to the first work-centre matching its
            ``process_family`` on clone. Missing families will 409 — create the
            work-centre first.
          </p>
        </div>
      )}

      <Field label="Product">
        <select
          value={productId}
          onChange={(e) => setProductId(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">—</option>
          {products.data?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.code} · {p.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Variant (optional)">
        <select
          value={variantId}
          onChange={(e) => setVariantId(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          disabled={!productId}
        >
          <option value="">— bind at product level —</option>
          {variantsForProduct.map((v) => (
            <option key={v.id} value={v.id}>
              {v.code} · {v.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Routing code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} placeholder="e.g. RT-G-05" />
      </Field>
      <Field label="Routing name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)} />
        Mark as default routing for this product
      </label>
    </Modal>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}
