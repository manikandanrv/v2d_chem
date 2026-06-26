/**
 * V2D-MMI · MMI-A — Reorder Policies master (UI).
 *
 * Per-(variant, location) replenishment targets that drive the
 * MMI-G replenishment engine. ``location_id`` NULL means the
 * policy is tenant-wide for the variant.
 *
 * MMI-UX1: replaces the previous stub.
 */

import { useMemo, useState } from "react";

import {
  ReorderPolicyIn,
  ReorderPolicyOut,
  useCreateReorderPolicy,
  useDeleteReorderPolicy,
  useLocations,
  useProductVariants,
  useReorderPolicies,
  useUoms,
  useUpdateReorderPolicy,
} from "@/api/queries";
import { RowActions } from "@/components/RowActions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


const REPL_TYPES = ["PURCHASE", "TRANSFER", "PRODUCTION"] as const;


export function ReorderPoliciesPage() {
  const list = useReorderPolicies();
  const variants = useProductVariants();
  const locations = useLocations();
  const uoms = useUoms();
  const create = useCreateReorderPolicy();
  const update = useUpdateReorderPolicy();
  const remove = useDeleteReorderPolicy();
  const toast = useToast();

  const [dialog, setDialog] = useState<{
    mode: "create" | "edit"; record?: ReorderPolicyOut;
  } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<ReorderPolicyOut | null>(null);

  const variantCodeById = useMemo(() => {
    const m = new Map<string, string>();
    variants.data?.forEach((v) => m.set(v.id, v.code));
    return m;
  }, [variants.data]);
  const locCodeById = useMemo(() => {
    const m = new Map<string, string>();
    locations.data?.forEach((l) => m.set(l.id, l.code));
    return m;
  }, [locations.data]);
  const uomCodeById = useMemo(() => {
    const m = new Map<string, string>();
    uoms.data?.forEach((u) => m.set(u.id, u.code));
    return m;
  }, [uoms.data]);

  async function onDelete(record: ReorderPolicyOut) {
    try {
      await remove.mutateAsync(record.id);
      toast.success("Policy deleted.");
      setConfirmDelete(null);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section className="space-y-4">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Reorder policies</h1>
          <p className="text-sm text-slate-500">
            Per-(variant, location) replenishment targets. The
            MMI-G engine triggers a suggestion when
            <code> available &lt; min + safety</code>.
          </p>
        </div>
        <Button onClick={() => setDialog({ mode: "create" })}>+ New policy</Button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <Th>Variant</Th>
              <Th>Location</Th>
              <Th align="right">Min</Th>
              <Th align="right">Max</Th>
              <Th align="right">Reorder</Th>
              <Th align="right">Safety</Th>
              <Th align="right">Lead-time (d)</Th>
              <Th>Type</Th>
              <Th>Active</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((p) => (
              <tr key={p.id}>
                <Td className="font-medium">
                  {variantCodeById.get(p.product_variant_id) ?? p.product_variant_id.slice(0, 6)}
                </Td>
                <Td>{p.location_id ? (locCodeById.get(p.location_id) ?? p.location_id.slice(0, 6)) : "Tenant-wide"}</Td>
                <Td align="right">{p.min_qty}</Td>
                <Td align="right">{p.max_qty ?? "—"}</Td>
                <Td align="right">
                  {p.reorder_qty}{" "}
                  <span className="text-xs text-slate-400">
                    {p.reorder_uom_id ? uomCodeById.get(p.reorder_uom_id) ?? "" : ""}
                  </span>
                </Td>
                <Td align="right">{p.safety_stock_qty}</Td>
                <Td align="right">{p.lead_time_days ?? "—"}</Td>
                <Td>{p.replenishment_type}</Td>
                <Td>{p.is_active ? "Yes" : "No"}</Td>
                <Td>
                  <RowActions
                    onEdit={() => setDialog({ mode: "edit", record: p })}
                    onDelete={() => setConfirmDelete(p)}
                  />
                </Td>
              </tr>
            ))}
            {list.data?.length === 0 && (
              <tr>
                <td colSpan={10} className="px-4 py-6 text-center text-slate-500">
                  No reorder policies yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {dialog && (
        <PolicyDialog
          mode={dialog.mode}
          record={dialog.record}
          isPending={create.isPending || update.isPending}
          onClose={() => setDialog(null)}
          onSubmit={async (body) => {
            try {
              if (dialog.mode === "create") {
                await create.mutateAsync(body);
                toast.success("Policy created.");
              } else if (dialog.record) {
                await update.mutateAsync({
                  id: dialog.record.id,
                  body: body as unknown as Record<string, unknown>,
                });
                toast.success("Policy saved.");
              }
              setDialog(null);
            } catch (err) {
              toast.errorFromApi(err);
            }
          }}
        />
      )}

      {confirmDelete && (
        <Modal
          open
          title="Delete reorder policy?"
          onClose={() => setConfirmDelete(null)}
          primaryLabel={remove.isPending ? "Deleting…" : "Delete"}
          primaryDisabled={remove.isPending}
          onPrimary={() => onDelete(confirmDelete)}
          secondaryLabel="Keep it"
        >
          <p className="text-sm text-slate-600">
            Delete the policy for variant{" "}
            <strong>{variantCodeById.get(confirmDelete.product_variant_id)}</strong>?
            Existing suggestions for this policy stay; the engine
            will just stop emitting new ones.
          </p>
        </Modal>
      )}
    </section>
  );
}


function PolicyDialog({
  mode,
  record,
  isPending,
  onClose,
  onSubmit,
}: {
  mode: "create" | "edit";
  record?: ReorderPolicyOut;
  isPending: boolean;
  onClose: () => void;
  onSubmit: (body: ReorderPolicyIn) => Promise<void>;
}) {
  const variants = useProductVariants();
  const locations = useLocations();
  const uoms = useUoms();

  const [variantId, setVariantId] = useState(record?.product_variant_id ?? "");
  const [locationId, setLocationId] = useState(record?.location_id ?? "");
  const [minQty, setMinQty] = useState(record?.min_qty ?? "0");
  const [maxQty, setMaxQty] = useState(record?.max_qty ?? "");
  const [reorderQty, setReorderQty] = useState(record?.reorder_qty ?? "0");
  const [safety, setSafety] = useState(record?.safety_stock_qty ?? "0");
  const [leadTime, setLeadTime] = useState(record?.lead_time_days?.toString() ?? "");
  const [uom, setUom] = useState(record?.reorder_uom_id ?? "");
  const [type, setType] = useState<(typeof REPL_TYPES)[number]>(
    (record?.replenishment_type ?? "PURCHASE") as (typeof REPL_TYPES)[number],
  );
  const [active, setActive] = useState(record?.is_active ?? true);
  const isEdit = mode === "edit";

  return (
    <Modal
      open
      title={isEdit ? `Edit reorder policy` : "New reorder policy"}
      onClose={onClose}
      size="lg"
      primaryLabel={isPending ? "Saving…" : "Save policy"}
      primaryDisabled={!variantId || !minQty || !reorderQty || isPending}
      onPrimary={() => onSubmit({
        product_variant_id: variantId,
        location_id: locationId || undefined,
        min_qty: minQty,
        max_qty: maxQty || undefined,
        reorder_qty: reorderQty,
        safety_stock_qty: safety,
        lead_time_days: leadTime ? Number(leadTime) : undefined,
        reorder_uom_id: uom || undefined,
        replenishment_type: type,
        is_active: active,
      })}
      secondaryLabel="Don't save"
    >
      <Field label="Product variant">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={variantId}
          onChange={(e) => setVariantId(e.target.value)}
          disabled={isEdit}
        >
          <option value="">— select —</option>
          {variants.data?.map((v) => (
            <option key={v.id} value={v.id}>{v.code} · {v.name}</option>
          ))}
        </select>
      </Field>
      <Field label="Location (blank = tenant-wide)">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={locationId}
          onChange={(e) => setLocationId(e.target.value)}
          disabled={isEdit}
        >
          <option value="">— tenant-wide —</option>
          {locations.data?.map((l) => (
            <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
          ))}
        </select>
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Min qty">
          <Input value={minQty} onChange={(e) => setMinQty(e.target.value)} />
        </Field>
        <Field label="Max qty (optional)">
          <Input value={maxQty} onChange={(e) => setMaxQty(e.target.value)} />
        </Field>
        <Field label="Reorder qty (min batch)">
          <Input value={reorderQty} onChange={(e) => setReorderQty(e.target.value)} />
        </Field>
        <Field label="Safety stock">
          <Input value={safety} onChange={(e) => setSafety(e.target.value)} />
        </Field>
        <Field label="Lead time (days)">
          <Input value={leadTime} onChange={(e) => setLeadTime(e.target.value)} />
        </Field>
        <Field label="UoM">
          <select
            className="w-full rounded border border-slate-300 px-2 py-1"
            value={uom}
            onChange={(e) => setUom(e.target.value)}
          >
            <option value="">— variant base UoM —</option>
            {uoms.data?.map((u) => (
              <option key={u.id} value={u.id}>{u.code}</option>
            ))}
          </select>
        </Field>
      </div>
      <Field label="Replenishment type">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={type}
          onChange={(e) => setType(e.target.value as (typeof REPL_TYPES)[number])}
        >
          {REPL_TYPES.map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
        <span>Active (engine considers this policy on refresh)</span>
      </label>
    </Modal>
  );
}


function Th({ children, align }: { children: React.ReactNode; align?: "right" }) {
  return (
    <th className={`px-4 py-2 text-xs font-medium uppercase tracking-wide text-slate-500 ${
      align === "right" ? "text-right" : "text-left"
    }`}>
      {children}
    </th>
  );
}
function Td({ children, align, className }: {
  children: React.ReactNode;
  align?: "right";
  className?: string;
}) {
  return (
    <td className={`px-4 py-2 align-middle ${align === "right" ? "text-right" : ""} ${className ?? ""}`}>
      {children}
    </td>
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
