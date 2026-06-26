/**
 * V2D-MMI · MMI-A — Item Categories master (UI).
 *
 * Hierarchical category master with per-category default issue
 * mode + rotation policy. Categories belong to one of the three
 * industry domains (textile / kitchen / common).
 *
 * MMI-UX1: replaces the previous stub page so operators can
 * actually edit the hierarchy.
 */

import { useMemo, useState } from "react";

import {
  ItemCategoryIn,
  ItemCategoryOut,
  useCreateItemCategory,
  useDeleteItemCategory,
  useItemCategories,
  useUpdateItemCategory,
} from "@/api/queries";
import { RowActions } from "@/components/RowActions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


const DOMAINS = ["textile", "kitchen", "common"] as const;
const ISSUE_MODES = ["MANUAL", "RESERVATION", "BACKFLUSH"] as const;
const ROTATIONS = ["FIFO", "FEFO", "MANUAL"] as const;


export function ItemCategoriesPage() {
  const list = useItemCategories();
  const create = useCreateItemCategory();
  const update = useUpdateItemCategory();
  const remove = useDeleteItemCategory();
  const toast = useToast();

  const [dialog, setDialog] = useState<{
    mode: "create" | "edit"; record?: ItemCategoryOut;
  } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<ItemCategoryOut | null>(null);

  const parentNameById = useMemo(() => {
    const m = new Map<string, string>();
    list.data?.forEach((c) => m.set(c.id, c.code));
    return m;
  }, [list.data]);

  async function onDelete(record: ItemCategoryOut) {
    try {
      await remove.mutateAsync(record.id);
      toast.success("Category deleted.");
      setConfirmDelete(null);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section className="space-y-4">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Item categories</h1>
          <p className="text-sm text-slate-500">
            Hierarchical category master. Per-category defaults
            (issue mode + rotation policy) flow down to items that
            don't override them. Domain filter is advisory for the
            picker UI only.
          </p>
        </div>
        <Button onClick={() => setDialog({ mode: "create" })}>+ New category</Button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <Th>Code</Th>
              <Th>Name</Th>
              <Th>Parent</Th>
              <Th>Domain</Th>
              <Th>Issue mode</Th>
              <Th>Rotation</Th>
              <Th>Active</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((c) => (
              <tr key={c.id}>
                <Td className="font-medium">{c.code}</Td>
                <Td>{c.name}</Td>
                <Td>{c.parent_id ? (parentNameById.get(c.parent_id) ?? c.parent_id.slice(0, 6)) : "—"}</Td>
                <Td>{c.industry_domain}</Td>
                <Td>{c.default_issue_mode}</Td>
                <Td>{c.default_rotation_policy}</Td>
                <Td>{c.is_active ? "Yes" : "No"}</Td>
                <Td>
                  <RowActions
                    onEdit={() => setDialog({ mode: "edit", record: c })}
                    onDelete={() => setConfirmDelete(c)}
                  />
                </Td>
              </tr>
            ))}
            {list.data?.length === 0 && (
              <tr>
                <td colSpan={8} className="px-4 py-6 text-center text-slate-500">
                  No item categories yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {dialog && (
        <CategoryDialog
          mode={dialog.mode}
          record={dialog.record}
          parents={list.data ?? []}
          isPending={create.isPending || update.isPending}
          onClose={() => setDialog(null)}
          onSubmit={async (body) => {
            try {
              if (dialog.mode === "create") {
                await create.mutateAsync(body);
                toast.success("Category created.");
              } else if (dialog.record) {
                await update.mutateAsync({
                  id: dialog.record.id,
                  body: body as unknown as Record<string, unknown>,
                });
                toast.success("Category saved.");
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
          title="Delete category?"
          onClose={() => setConfirmDelete(null)}
          primaryLabel={remove.isPending ? "Deleting…" : "Delete"}
          primaryDisabled={remove.isPending}
          onPrimary={() => onDelete(confirmDelete)}
          secondaryLabel="Keep it"
        >
          <p className="text-sm text-slate-600">
            Delete category <strong>{confirmDelete.code}</strong>?
            Child categories will be orphaned (parent link reset).
          </p>
        </Modal>
      )}
    </section>
  );
}


function CategoryDialog({
  mode,
  record,
  parents,
  isPending,
  onClose,
  onSubmit,
}: {
  mode: "create" | "edit";
  record?: ItemCategoryOut;
  parents: ItemCategoryOut[];
  isPending: boolean;
  onClose: () => void;
  onSubmit: (body: ItemCategoryIn) => Promise<void>;
}) {
  const [code, setCode] = useState(record?.code ?? "");
  const [name, setName] = useState(record?.name ?? "");
  const [domain, setDomain] = useState<(typeof DOMAINS)[number]>(
    (record?.industry_domain ?? "common") as (typeof DOMAINS)[number],
  );
  const [parentId, setParentId] = useState(record?.parent_id ?? "");
  const [issueMode, setIssueMode] = useState<(typeof ISSUE_MODES)[number]>(
    (record?.default_issue_mode ?? "MANUAL") as (typeof ISSUE_MODES)[number],
  );
  const [rotation, setRotation] = useState<(typeof ROTATIONS)[number]>(
    (record?.default_rotation_policy ?? "FIFO") as (typeof ROTATIONS)[number],
  );
  const [active, setActive] = useState(record?.is_active ?? true);
  const isEdit = mode === "edit";

  return (
    <Modal
      open
      title={isEdit ? `Edit ${record?.code}` : "New item category"}
      onClose={onClose}
      primaryLabel={isPending ? "Saving…" : "Save category"}
      primaryDisabled={!code || !name || isPending}
      onPrimary={() => onSubmit({
        code, name, industry_domain: domain,
        parent_id: parentId || undefined,
        default_issue_mode: issueMode,
        default_rotation_policy: rotation,
        is_active: active,
      })}
      secondaryLabel="Don't save"
    >
      <Field label="Code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} disabled={isEdit} />
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Industry domain">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={domain}
          onChange={(e) => setDomain(e.target.value as (typeof DOMAINS)[number])}
        >
          {DOMAINS.map((d) => (
            <option key={d} value={d}>{d}</option>
          ))}
        </select>
      </Field>
      <Field label="Parent (optional)">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={parentId}
          onChange={(e) => setParentId(e.target.value)}
        >
          <option value="">— no parent —</option>
          {parents
            .filter((p) => !record || p.id !== record.id)
            .map((p) => (
              <option key={p.id} value={p.id}>{p.code} · {p.name}</option>
            ))}
        </select>
      </Field>
      <Field label="Default issue mode">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={issueMode}
          onChange={(e) => setIssueMode(e.target.value as (typeof ISSUE_MODES)[number])}
        >
          {ISSUE_MODES.map((m) => (
            <option key={m} value={m}>{m}</option>
          ))}
        </select>
      </Field>
      <Field label="Default rotation policy">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={rotation}
          onChange={(e) => setRotation(e.target.value as (typeof ROTATIONS)[number])}
        >
          {ROTATIONS.map((r) => (
            <option key={r} value={r}>{r}</option>
          ))}
        </select>
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
        <span>Active</span>
      </label>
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
