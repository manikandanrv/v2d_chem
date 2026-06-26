/**
 * Phase 3j — QC Plans CRUD.
 *
 * QC plans pin (process_family or product_variant) → inspection_kind →
 * sampling_rule. Inspection lots draw their parameters from the plan
 * they cite. Phase 3j v1 surfaces plan-level CRUD only; QC parameter
 * rows live one level deeper and ship in 3j+.
 */

import { useMemo, useState } from "react";

import {
  QcInspectionKind,
  QcPlanOut,
  useCreateQcPlan,
  useDeleteQcPlan,
  useProductVariants,
  useQcPlans,
  useUpdateQcPlan,
} from "@/api/queries";
import { RowActions } from "@/components/RowActions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { QcParameterDrawer } from "./QcParameterDrawer";

const KINDS: QcInspectionKind[] = ["INCOMING", "IN_PROCESS", "FINAL", "PERIODIC"];

export function QcPlansPage() {
  const toast = useToast();
  const plans = useQcPlans();
  const variants = useProductVariants();
  const create = useCreateQcPlan();
  const update = useUpdateQcPlan();
  const remove = useDeleteQcPlan();

  const variantByCode = useMemo(() => {
    const m = new Map<string, string>();
    variants.data?.forEach((v) => m.set(v.id, v.code));
    return m;
  }, [variants.data]);

  const [dialog, setDialog] = useState<{ mode: "create" | "edit"; record?: QcPlanOut } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<QcPlanOut | null>(null);
  const [paramDrawer, setParamDrawer] = useState<QcPlanOut | null>(null);

  async function onDelete(record: QcPlanOut) {
    try {
      await remove.mutateAsync(record.id);
      toast.success("Deleted.");
      setConfirmDelete(null);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h2 className="text-lg font-semibold">QC Plans</h2>
          <p className="mt-1 text-xs text-slate-500">
            Sampling + inspection-kind binding. Drives auto-generated inspection lots when
            GRNs land or QC-required ops complete.
          </p>
        </div>
        <Button onClick={() => setDialog({ mode: "create" })}>Add plan</Button>
      </header>

      <div className="mt-4 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Code</Th>
              <Th>Name</Th>
              <Th>Kind</Th>
              <Th>Process / Variant</Th>
              <Th>Sampling</Th>
              <Th>Status</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {plans.data?.map((p) => (
              <tr key={p.id}>
                <Td className="font-medium">{p.code}</Td>
                <Td>{p.name}</Td>
                <Td>{p.inspection_kind}</Td>
                <Td className="text-slate-600">
                  {p.product_variant_id ? variantByCode.get(p.product_variant_id) : p.process_family ?? "—"}
                </Td>
                <Td>{p.sampling_rule ?? "—"}</Td>
                <Td>{p.status}</Td>
                <Td>
                  <div className="flex justify-end gap-1">
                    <Button size="sm" variant="outline" onClick={() => setParamDrawer(p)}>
                      Parameters
                    </Button>
                    <RowActions
                      onEdit={() => setDialog({ mode: "edit", record: p })}
                      onDelete={() => setConfirmDelete(p)}
                    />
                  </div>
                </Td>
              </tr>
            ))}
            {(plans.data?.length ?? 0) === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-slate-500">
                  No QC plans yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {dialog && (
        <PlanDialog
          mode={dialog.mode}
          record={dialog.record}
          variants={variants.data ?? []}
          isPending={create.isPending || update.isPending}
          onClose={() => setDialog(null)}
          onSubmit={async (body) => {
            try {
              if (dialog.mode === "create") {
                await create.mutateAsync(body);
                toast.success("Created.");
              } else if (dialog.record) {
                await update.mutateAsync({ id: dialog.record.id, patch: body });
                toast.success("Saved.");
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
          title="Delete QC plan"
          onClose={() => setConfirmDelete(null)}
          primaryLabel="Delete"
          primaryDisabled={remove.isPending}
          onPrimary={() => onDelete(confirmDelete)}
        >
          <p className="text-sm text-slate-600">
            Delete <strong>{confirmDelete.code}</strong>? Inspection lots referencing this plan
            will keep their stored ``qc_plan_id`` (no FK cascade).
          </p>
        </Modal>
      )}

      <QcParameterDrawer
        open={Boolean(paramDrawer)}
        planId={paramDrawer?.id}
        planCode={paramDrawer?.code ?? ""}
        onClose={() => setParamDrawer(null)}
      />
    </section>
  );
}

function PlanDialog({
  mode,
  record,
  variants,
  isPending,
  onClose,
  onSubmit,
}: {
  mode: "create" | "edit";
  record?: QcPlanOut;
  variants: { id: string; code: string; name: string }[];
  isPending: boolean;
  onClose: () => void;
  onSubmit: (body: {
    code: string;
    name: string;
    inspection_kind: QcInspectionKind;
    product_variant_id?: string;
    process_family?: string;
    sampling_rule?: string;
  }) => Promise<void>;
}) {
  const [code, setCode] = useState(record?.code ?? "");
  const [name, setName] = useState(record?.name ?? "");
  const [kind, setKind] = useState<QcInspectionKind>(record?.inspection_kind ?? "INCOMING");
  const [variantId, setVariantId] = useState(record?.product_variant_id ?? "");
  const [pf, setPf] = useState(record?.process_family ?? "");
  const [sampling, setSampling] = useState(record?.sampling_rule ?? "");
  const isEdit = mode === "edit";

  return (
    <Modal
      open
      title={isEdit ? `Edit ${record?.code}` : "Add QC plan"}
      onClose={onClose}
      primaryLabel={isPending ? "Saving…" : "Save"}
      primaryDisabled={!code || !name || isPending}
      onPrimary={() =>
        onSubmit({
          code,
          name,
          inspection_kind: kind,
          product_variant_id: variantId || undefined,
          process_family: pf || undefined,
          sampling_rule: sampling || undefined,
        })
      }
    >
      <Field label="Code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} disabled={isEdit} />
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Inspection kind">
        <select
          value={kind}
          onChange={(e) => setKind(e.target.value as QcInspectionKind)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Product variant (optional)">
        <select
          value={variantId}
          onChange={(e) => setVariantId(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">—</option>
          {variants.map((v) => (
            <option key={v.id} value={v.id}>
              {v.code} · {v.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Process family (optional)">
        <Input value={pf} onChange={(e) => setPf(e.target.value)} placeholder="e.g. DYE / CUT" />
      </Field>
      <Field label="Sampling rule (optional)">
        <Input value={sampling} onChange={(e) => setSampling(e.target.value)} placeholder="e.g. AQL 2.5" />
      </Field>
    </Modal>
  );
}

function Th({ children }: { children: React.ReactNode }) {
  return (
    <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
      {children}
    </th>
  );
}

function Td({ children, className }: { children: React.ReactNode; className?: string }) {
  return <td className={`px-4 py-2 align-middle ${className ?? ""}`}>{children}</td>;
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}
