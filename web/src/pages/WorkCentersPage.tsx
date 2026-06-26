/**
 * Work centers list + full CRUD. Code field is locked once created
 * (downstream MES capture events stamp it onto every row); name +
 * process_family + plant assignment are all editable.
 */

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  WorkCenterOut,
  useCreateWorkCenter,
  useDeleteWorkCenter,
  usePlants,
  useUpdateWorkCenter,
  useWorkCenters,
} from "@/api/queries";
import { RowActions } from "@/components/RowActions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface DialogState {
  mode: "create" | "edit";
  record?: WorkCenterOut;
}

export function WorkCentersPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const wcs = useWorkCenters();
  const plants = usePlants();
  const create = useCreateWorkCenter();
  const update = useUpdateWorkCenter();
  const remove = useDeleteWorkCenter();

  const [dialog, setDialog] = useState<DialogState | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<WorkCenterOut | null>(null);

  const plantNameById = useMemo(() => {
    const m = new Map<string, string>();
    plants.data?.forEach((p) => m.set(p.id, p.code));
    return m;
  }, [plants.data]);

  async function onDelete(record: WorkCenterOut) {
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
        <h1 className="text-2xl font-semibold">Work centers</h1>
        <Button
          onClick={() => setDialog({ mode: "create" })}
          disabled={(plants.data?.length ?? 0) === 0}
        >
          {t("masters.add")} work center
        </Button>
      </header>

      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Code</Th>
              <Th>Name</Th>
              <Th>Plant</Th>
              <Th>Process family</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {wcs.data?.map((w) => (
              <tr key={w.id}>
                <Td className="font-medium">{w.code}</Td>
                <Td>{w.name}</Td>
                <Td className="text-slate-600">{plantNameById.get(w.plant_id) ?? "—"}</Td>
                <Td>{w.process_family ?? "—"}</Td>
                <Td>
                  <RowActions
                    onEdit={() => setDialog({ mode: "edit", record: w })}
                    onDelete={() => setConfirmDelete(w)}
                  />
                </Td>
              </tr>
            ))}
            {wcs.data?.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                  No work centers yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {dialog && (
        <WorkCenterDialog
          mode={dialog.mode}
          record={dialog.record}
          plants={plants.data ?? []}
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

function WorkCenterDialog({
  mode,
  record,
  plants,
  isPending,
  onClose,
  onSubmit,
}: {
  mode: "create" | "edit";
  record?: WorkCenterOut;
  plants: { id: string; code: string; name: string }[];
  isPending: boolean;
  onClose: () => void;
  onSubmit: (body: {
    plant_id: string;
    code: string;
    name: string;
    process_family: string;
  }) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [plantId, setPlantId] = useState(record?.plant_id ?? "");
  const [code, setCode] = useState(record?.code ?? "");
  const [name, setName] = useState(record?.name ?? "");
  const [pf, setPf] = useState(record?.process_family ?? "DYE");
  const isEdit = mode === "edit";

  return (
    <Modal
      open
      title={isEdit ? `${t("masters.edit")} ${record?.code}` : "Add work center"}
      onClose={onClose}
      primaryLabel={isPending ? t("masters.saving") : t("masters.save")}
      primaryDisabled={!plantId || !code || !name || !pf || isPending}
      onPrimary={() => onSubmit({ plant_id: plantId, code, name, process_family: pf })}
    >
      <Field label="Plant">
        <select
          value={plantId}
          onChange={(e) => setPlantId(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">—</option>
          {plants.map((p) => (
            <option key={p.id} value={p.id}>
              {p.code} · {p.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} disabled={isEdit} />
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Process family">
        <Input
          value={pf}
          onChange={(e) => setPf(e.target.value)}
          placeholder="e.g. DYE / WEAVE / CUT / SEW"
        />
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
