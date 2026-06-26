/**
 * Plants list + full CRUD. Single dialog component handles both
 * create and edit (the open-mode is driven by whether a `record` is
 * passed). Toasts surface backend error_codes via i18n.
 */

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  PlantOut,
  useCreatePlant,
  useDeletePlant,
  useOrgUnits,
  usePlants,
  useUpdatePlant,
  useWorkCenters,
} from "@/api/queries";
import { RowActions } from "@/components/RowActions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface DialogState {
  mode: "create" | "edit";
  record?: PlantOut;
}

export function PlantsPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const plants = usePlants();
  const wcs = useWorkCenters();
  const orgs = useOrgUnits();
  const create = useCreatePlant();
  const update = useUpdatePlant();
  const remove = useDeletePlant();

  const [dialog, setDialog] = useState<DialogState | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<PlantOut | null>(null);

  const wcByPlant = useMemo(() => {
    const m = new Map<string, number>();
    wcs.data?.forEach((w) => m.set(w.plant_id, (m.get(w.plant_id) ?? 0) + 1));
    return m;
  }, [wcs.data]);

  async function onDelete(record: PlantOut) {
    try {
      await remove.mutateAsync(record.id);
      toast.success(t("masters.deleted"));
      setConfirmDelete(null);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Plants</h1>
          <p className="mt-1 text-sm text-slate-500">{t("nav.masters")}</p>
        </div>
        <Button onClick={() => setDialog({ mode: "create" })}>
          {t("masters.add")} plant
        </Button>
      </header>

      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Code</Th>
              <Th>Name</Th>
              <Th>Work centers</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {plants.data?.map((p) => (
              <tr key={p.id}>
                <Td className="font-medium">{p.code}</Td>
                <Td>{p.name}</Td>
                <Td className="text-slate-600">{wcByPlant.get(p.id) ?? 0}</Td>
                <Td>
                  <RowActions
                    onEdit={() => setDialog({ mode: "edit", record: p })}
                    onDelete={() => setConfirmDelete(p)}
                  />
                </Td>
              </tr>
            ))}
            {plants.data?.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-6 text-center text-slate-500">
                  No plants yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {dialog && (
        <PlantDialog
          mode={dialog.mode}
          record={dialog.record}
          orgUnits={orgs.data ?? []}
          isPending={create.isPending || update.isPending}
          onClose={() => setDialog(null)}
          onSubmit={async (body) => {
            try {
              if (dialog.mode === "create") {
                await create.mutateAsync(body);
                toast.success(t("masters.created"));
              } else if (dialog.record) {
                await update.mutateAsync({ id: dialog.record.id, patch: body });
                toast.success(t("masters.saved"));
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
          title={t("masters.delete")}
          onClose={() => setConfirmDelete(null)}
          primaryLabel={t("masters.delete")}
          primaryDisabled={remove.isPending}
          onPrimary={() => onDelete(confirmDelete)}
        >
          <p className="text-sm text-slate-600">
            {t("masters.confirmDelete", { name: confirmDelete.code })}
          </p>
        </Modal>
      )}
    </section>
  );
}

function PlantDialog({
  mode,
  record,
  orgUnits,
  isPending,
  onClose,
  onSubmit,
}: {
  mode: "create" | "edit";
  record?: PlantOut;
  orgUnits: { id: string; code: string; name: string }[];
  isPending: boolean;
  onClose: () => void;
  onSubmit: (body: { code: string; name: string; org_unit_id?: string }) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [code, setCode] = useState(record?.code ?? "");
  const [name, setName] = useState(record?.name ?? "");
  const [orgUnitId, setOrgUnitId] = useState(record?.org_unit_id ?? "");
  const isEdit = mode === "edit";

  return (
    <Modal
      open
      title={isEdit ? `${t("masters.edit")} ${record?.code}` : "Add plant"}
      onClose={onClose}
      primaryLabel={isPending ? t("masters.saving") : t("masters.save")}
      primaryDisabled={!code || !name || isPending}
      onPrimary={() => onSubmit({ code, name, org_unit_id: orgUnitId || undefined })}
    >
      <Field label="Code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} disabled={isEdit} />
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Org unit">
        <select
          value={orgUnitId}
          onChange={(e) => setOrgUnitId(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">—</option>
          {orgUnits.map((o) => (
            <option key={o.id} value={o.id}>
              {o.code} · {o.name}
            </option>
          ))}
        </select>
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
