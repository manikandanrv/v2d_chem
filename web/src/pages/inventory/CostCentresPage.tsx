/**
 * Cost centres admin — manage finance.cost_centre rows (the dimension
 * postings/issues are charged to, e.g. Kitchen, Temple, Office). Add,
 * rename, activate/deactivate, and delete unused ones.
 */

import { useState } from "react";

import {
  type CostCentreOut,
  useCostCentres,
  useCreateCostCentre,
  useDeleteCostCentre,
  useUpdateCostCentre,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

interface Dialog {
  mode: "create" | "edit";
  record?: CostCentreOut;
}

export function CostCentresPage() {
  const toast = useToast();
  const list = useCostCentres();
  const create = useCreateCostCentre();
  const update = useUpdateCostCentre();
  const remove = useDeleteCostCentre();

  const [dialog, setDialog] = useState<Dialog | null>(null);

  const rows = [...(list.data ?? [])].sort((a, b) => a.code.localeCompare(b.code));

  const toggleActive = async (c: CostCentreOut) => {
    try {
      await update.mutateAsync({ id: c.id, body: { is_active: !c.is_active } });
      toast.success(c.is_active ? "Deactivated" : "Activated");
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  };

  const onDelete = async (c: CostCentreOut) => {
    if (!window.confirm(`Delete cost centre "${c.name}"? Postings that used it keep their history (the link is cleared).`)) return;
    try {
      await remove.mutateAsync(c.id);
      toast.success("Deleted");
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="space-y-4 p-6">
      <div className="flex items-center gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Cost centres</h1>
          <p className="text-sm text-slate-500">
            The dimension that store issues / postings are charged to (Kitchen, Temple, Office…).
          </p>
        </div>
        <Button className="ml-auto" onClick={() => setDialog({ mode: "create" })}>
          Add cost centre
        </Button>
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <th className="px-4 py-2 text-left text-xs font-medium text-slate-500">Code</th>
              <th className="px-4 py-2 text-left text-xs font-medium text-slate-500">Name</th>
              <th className="px-4 py-2 text-left text-xs font-medium text-slate-500">Status</th>
              <th className="px-4 py-2 text-right text-xs font-medium text-slate-500">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.length === 0 ? (
              <tr><td colSpan={4} className="px-4 py-8 text-center text-slate-500">No cost centres yet.</td></tr>
            ) : rows.map((c) => (
              <tr key={c.id} className={c.is_active ? "" : "opacity-60"}>
                <td className="px-4 py-2 font-mono text-[12px] text-slate-900">{c.code}</td>
                <td className="px-4 py-2">{c.name}</td>
                <td className="px-4 py-2">
                  <span className={`rounded px-1.5 py-0.5 text-[11px] ${c.is_active ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                    {c.is_active ? "Active" : "Inactive"}
                  </span>
                </td>
                <td className="space-x-2 px-4 py-2 text-right">
                  <Button size="sm" variant="outline" onClick={() => setDialog({ mode: "edit", record: c })}>Edit</Button>
                  <Button size="sm" variant="outline" onClick={() => toggleActive(c)}>
                    {c.is_active ? "Deactivate" : "Activate"}
                  </Button>
                  <Button size="sm" variant="destructive" onClick={() => onDelete(c)}>Delete</Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {dialog && (
        <CostCentreDialog
          dialog={dialog}
          onClose={() => setDialog(null)}
          onSubmit={async (body) => {
            try {
              if (dialog.mode === "create") {
                await create.mutateAsync(body);
                toast.success("Created");
              } else if (dialog.record) {
                await update.mutateAsync({ id: dialog.record.id, body: { name: body.name } });
                toast.success("Saved");
              }
              setDialog(null);
            } catch (e: unknown) {
              toast.error(e instanceof Error ? e.message : String(e));
            }
          }}
        />
      )}
    </div>
  );
}

function CostCentreDialog({
  dialog,
  onClose,
  onSubmit,
}: {
  dialog: Dialog;
  onClose: () => void;
  onSubmit: (body: { code: string; name: string }) => void;
}) {
  const isEdit = dialog.mode === "edit";
  const [code, setCode] = useState(dialog.record?.code ?? "");
  const [name, setName] = useState(dialog.record?.name ?? "");
  const codeClean = code.trim().toUpperCase().replace(/[^A-Z0-9_]/g, "_");
  const valid = (isEdit || codeClean.length > 0) && name.trim().length > 0;

  return (
    <Modal
      open
      title={isEdit ? `Edit ${dialog.record?.code}` : "Add cost centre"}
      onClose={onClose}
      primaryLabel="Save"
      primaryDisabled={!valid}
      onPrimary={() => onSubmit({ code: codeClean, name: name.trim() })}
    >
      <div className="space-y-3">
        <label className="block text-xs text-slate-500">
          <span className="mb-1 block">Code {isEdit && "(locked)"}</span>
          <Input
            value={isEdit ? dialog.record!.code : code}
            onChange={(e) => setCode(e.target.value)}
            disabled={isEdit}
            placeholder="TEMPLE"
          />
        </label>
        <label className="block text-xs text-slate-500">
          <span className="mb-1 block">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Temple" />
        </label>
      </div>
    </Modal>
  );
}
