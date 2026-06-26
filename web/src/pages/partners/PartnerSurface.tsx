/**
 * Shared CRUD surface used by both the SNM CustomersPage and the
 * MMI SuppliersPage. The two pages call this component with the
 * matching mutation hooks injected — same UI, different backing
 * endpoint set.
 */

import { ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { PartnerOut } from "@/api/queries";
import { RowActions } from "@/components/RowActions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


export interface PartnerInput {
  code: string;
  name: string;
  tax_id?: string;
}


export function PartnerSurface({
  kind,
  data,
  onCreate,
  onUpdate,
  onDelete,
  isPending,
  extraRowAction,
}: {
  kind: string;
  data: PartnerOut[];
  onCreate: (body: PartnerInput) => Promise<unknown>;
  onUpdate: (id: string, patch: Partial<PartnerOut>) => Promise<unknown>;
  onDelete: (id: string) => Promise<unknown>;
  isPending: boolean;
  /** MMI-UX1: optional per-row action rendered next to Edit / Delete. */
  extraRowAction?: (record: PartnerOut) => ReactNode;
}) {
  const { t } = useTranslation();
  const toast = useToast();

  const [dialog, setDialog] = useState<{
    mode: "create" | "edit";
    record?: PartnerOut;
  } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<PartnerOut | null>(null);

  async function handleDelete(record: PartnerOut) {
    try {
      await onDelete(record.id);
      toast.success(t("masters.deleted"));
      setConfirmDelete(null);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <>
      <div className="flex justify-end">
        <Button onClick={() => setDialog({ mode: "create" })}>
          {t("masters.add")} {kind.toLowerCase()}
        </Button>
      </div>

      <div className="mt-3 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Code</Th>
              <Th>Name</Th>
              <Th>Tax ID</Th>
              <Th>Status</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {data.map((p) => (
              <tr key={p.id}>
                <Td className="font-medium">{p.code}</Td>
                <Td>{p.name}</Td>
                <Td>{p.tax_id ?? "—"}</Td>
                <Td>{p.is_active ? "Active" : "Inactive"}</Td>
                <Td>
                  <div className="flex items-center gap-2">
                    {extraRowAction?.(p)}
                    <RowActions
                      onEdit={() => setDialog({ mode: "edit", record: p })}
                      onDelete={() => setConfirmDelete(p)}
                    />
                  </div>
                </Td>
              </tr>
            ))}
            {data.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                  No {kind.toLowerCase()}s yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {dialog && (
        <PartnerDialog
          kind={kind}
          mode={dialog.mode}
          record={dialog.record}
          isPending={isPending}
          onClose={() => setDialog(null)}
          onSubmit={async (body) => {
            try {
              if (dialog.mode === "create") {
                await onCreate(body);
                toast.success(t("masters.created"));
              } else if (dialog.record) {
                await onUpdate(dialog.record.id, body);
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
          primaryDisabled={isPending}
          onPrimary={() => handleDelete(confirmDelete)}
        >
          <p className="text-sm text-slate-600">
            {t("masters.confirmDelete", { name: confirmDelete.code })}
          </p>
        </Modal>
      )}
    </>
  );
}


function PartnerDialog({
  kind,
  mode,
  record,
  isPending,
  onClose,
  onSubmit,
}: {
  kind: string;
  mode: "create" | "edit";
  record?: PartnerOut;
  isPending: boolean;
  onClose: () => void;
  onSubmit: (body: PartnerInput) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [code, setCode] = useState(record?.code ?? "");
  const [name, setName] = useState(record?.name ?? "");
  const [taxId, setTaxId] = useState(record?.tax_id ?? "");
  const isEdit = mode === "edit";

  return (
    <Modal
      open
      title={isEdit ? `${t("masters.edit")} ${record?.code}` : `Add ${kind.toLowerCase()}`}
      onClose={onClose}
      primaryLabel={isPending ? t("masters.saving") : t("masters.save")}
      primaryDisabled={!code || !name || isPending}
      onPrimary={() => onSubmit({ code, name, tax_id: taxId || undefined })}
    >
      <Field label="Code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} disabled={isEdit} />
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Tax ID (optional)">
        <Input value={taxId} onChange={(e) => setTaxId(e.target.value)} />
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
