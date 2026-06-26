/**
 * Warehouses list + full CRUD.
 *
 * Until now, the location-create dropdown (Inventory → Locations)
 * read from ``GET /base/warehouses`` but the only way to actually
 * *create* a warehouse was via the API or the demo seed. This page
 * closes that gap — same shape as PlantsPage (single dialog for
 * create + edit, RowActions for inline delete), with a plant-select
 * that pulls from ``usePlants()``.
 *
 * The "Locations" column joins ``useLocations`` so the operator can
 * see at a glance which warehouses have been populated.
 */

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  WarehouseOut,
  useCreateWarehouse,
  useDeleteWarehouse,
  useLocations,
  usePlants,
  useUpdateWarehouse,
  useWarehouses,
} from "@/api/queries";
import { RowActions } from "@/components/RowActions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


// The kinds the backend allows on Warehouse — kept loose here
// (free string) to match the schema, but offered as a curated
// dropdown so an operator doesn't have to know the exact codes.
const KINDS: { code: string; label: string }[] = [
  { code: "STD",      label: "Standard" },
  { code: "RAW",      label: "Raw materials" },
  { code: "FG",       label: "Finished goods" },
  { code: "BONDED",   label: "Bonded warehouse" },
  { code: "TRANSIT",  label: "In-transit" },
  { code: "QC_HOLD",  label: "Quality hold" },
  { code: "SCRAP",    label: "Scrap / wastage" },
];


interface DialogState {
  mode: "create" | "edit";
  record?: WarehouseOut;
}


export function WarehousesPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const warehouses = useWarehouses();
  const plants = usePlants();
  const locations = useLocations();
  const create = useCreateWarehouse();
  const update = useUpdateWarehouse();
  const remove = useDeleteWarehouse();

  const [dialog, setDialog] = useState<DialogState | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<WarehouseOut | null>(null);

  // Per-warehouse location counts so operators see which ones are
  // populated. Cheap — runs over the cached locations list.
  const locsByWarehouse = useMemo(() => {
    const m = new Map<string, number>();
    locations.data?.forEach((l) => m.set(l.warehouse_id, (m.get(l.warehouse_id) ?? 0) + 1));
    return m;
  }, [locations.data]);

  const plantById = useMemo(() => {
    const m = new Map<string, { code: string; name: string }>();
    plants.data?.forEach((p) => m.set(p.id, { code: p.code, name: p.name }));
    return m;
  }, [plants.data]);

  async function onDelete(record: WarehouseOut) {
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
          <h1 className="text-2xl font-semibold">Warehouses</h1>
          <p className="mt-1 text-sm text-slate-500">
            Pre-requisite for inventory locations — a warehouse lives
            under a plant, and locations (bins / staging / dispatch)
            live under a warehouse.
          </p>
        </div>
        <Button
          onClick={() => setDialog({ mode: "create" })}
          disabled={(plants.data?.length ?? 0) === 0}
          title={(plants.data?.length ?? 0) === 0 ? "Create a plant first" : ""}
        >
          {t("masters.add")} warehouse
        </Button>
      </header>

      {(plants.data?.length ?? 0) === 0 && (
        <div className="mt-4 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          You have no plants yet. A warehouse needs a plant — head to{" "}
          <strong>Master data → Plants</strong> to create one, then
          come back here.
        </div>
      )}

      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Code</Th>
              <Th>Name</Th>
              <Th>Plant</Th>
              <Th>Kind</Th>
              <Th>Locations</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {warehouses.data?.map((w) => {
              const p = plantById.get(w.plant_id);
              return (
                <tr key={w.id}>
                  <Td className="font-medium">{w.code}</Td>
                  <Td>{w.name}</Td>
                  <Td className="text-slate-600">
                    {p ? `${p.code} · ${p.name}` : w.plant_id.slice(0, 8)}
                  </Td>
                  <Td>
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                      {w.kind || "STD"}
                    </span>
                  </Td>
                  <Td className="text-slate-600">{locsByWarehouse.get(w.id) ?? 0}</Td>
                  <Td>
                    <RowActions
                      onEdit={() => setDialog({ mode: "edit", record: w })}
                      onDelete={() => setConfirmDelete(w)}
                    />
                  </Td>
                </tr>
              );
            })}
            {warehouses.data?.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-500">
                  No warehouses yet — the location-create dropdown
                  stays empty until you add at least one.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {dialog && (
        <WarehouseDialog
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
                await update.mutateAsync({
                  id: dialog.record.id,
                  patch: { name: body.name, kind: body.kind },
                });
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
          {(locsByWarehouse.get(confirmDelete.id) ?? 0) > 0 && (
            <p className="mt-2 rounded border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              This warehouse has{" "}
              <strong>{locsByWarehouse.get(confirmDelete.id)}</strong>{" "}
              location(s). The backend will reject the delete (FK
              RESTRICT) until those are removed.
            </p>
          )}
        </Modal>
      )}
    </section>
  );
}


// ---------------------------------------------------------------------------
// Create / edit dialog
// ---------------------------------------------------------------------------


function WarehouseDialog({
  mode,
  record,
  plants,
  isPending,
  onClose,
  onSubmit,
}: {
  mode: "create" | "edit";
  record?: WarehouseOut;
  plants: { id: string; code: string; name: string }[];
  isPending: boolean;
  onClose: () => void;
  onSubmit: (body: {
    code: string;
    name: string;
    plant_id: string;
    kind: string;
  }) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [code, setCode] = useState(record?.code ?? "");
  const [name, setName] = useState(record?.name ?? "");
  const [plantId, setPlantId] = useState(record?.plant_id ?? plants[0]?.id ?? "");
  const [kind, setKind] = useState(record?.kind || "STD");
  const isEdit = mode === "edit";

  return (
    <Modal
      open
      title={isEdit ? `${t("masters.edit")} ${record?.code}` : "Add warehouse"}
      onClose={onClose}
      primaryLabel={isPending ? t("masters.saving") : t("masters.save")}
      primaryDisabled={!code || !name || !plantId || isPending}
      onPrimary={() => onSubmit({ code, name, plant_id: plantId, kind })}
    >
      <Field label="Code">
        <Input
          value={code}
          onChange={(e) => setCode(e.target.value)}
          disabled={isEdit}
          maxLength={32}
        />
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Plant">
        <select
          value={plantId}
          onChange={(e) => setPlantId(e.target.value)}
          disabled={isEdit}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm disabled:bg-slate-50"
        >
          <option value="">—</option>
          {plants.map((p) => (
            <option key={p.id} value={p.id}>
              {p.code} · {p.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Kind">
        <select
          value={kind}
          onChange={(e) => setKind(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          {KINDS.map((k) => (
            <option key={k.code} value={k.code}>
              {k.code} · {k.label}
            </option>
          ))}
        </select>
      </Field>
      {isEdit && (
        <p className="mt-2 rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500">
          Code and plant are immutable after creation — they're FK
          targets across the inventory schema. Edit the name or kind
          instead, or delete + re-create if you really need to
          re-key.
        </p>
      )}
    </Modal>
  );
}


// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------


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
    <label className="mb-3 block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}
