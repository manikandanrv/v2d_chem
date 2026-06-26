/**
 * Items list + full CRUD. (DB table is still ``master.product`` for
 * FK stability; the UI brands them as Items.) Three classification
 * flags decide which ERP flow surfaces the row:
 *   · usable_as_sales         — Sales Order picker
 *   · usable_as_raw_material  — BoM / Material-Request / Issue
 *   · usable_as_wastage       — scrap-sale workflow (MMI-J)
 * Multi-classification is allowed (e.g. Twine = sales + raw). The
 * legacy ``type`` enum is kept as a hint; flags drive behaviour.
 */

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  ItemCategoryOut,
  ProductOut,
  ProductType,
  useCreateProduct,
  useDeleteProduct,
  useItemCategories,
  useProducts,
  useUoms,
  useUpdateProduct,
} from "@/api/queries";
import { useAuth } from "@/auth/AuthContext";
import { RowActions } from "@/components/RowActions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

const TYPES: ProductType[] = [
  "RAW", "YARN", "FABRIC", "ACCESSORY", "CHEMICAL", "FG", "GARMENT",
  // Phase MMI-BIZTYPE — fishnet + kitchen verticals.
  "TWINE", "NETTING", "ROPE", "INGREDIENT", "DISH", "BEVERAGE",
];

const DOMAINS = ["textile", "fishnet", "kitchen", "common"] as const;

interface DialogState {
  mode: "create" | "edit";
  record?: ProductOut;
}

export function ProductsPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const { businessTypes } = useAuth();

  // Phase MMI-BIZTYPE — default the domain filter to the tenant's
  // verticals; "" = show everything (open mode or operator override).
  const [domain, setDomain] = useState<string>(
    businessTypes.length ? businessTypes.join(",") : "",
  );
  const products = useProducts(domain ? { domain } : undefined);
  const categories = useItemCategories();
  const uoms = useUoms();
  const create = useCreateProduct();
  const update = useUpdateProduct();
  const remove = useDeleteProduct();

  const [dialog, setDialog] = useState<DialogState | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<ProductOut | null>(null);

  const uomNameById = useMemo(() => {
    const m = new Map<string, string>();
    uoms.data?.forEach((u) => m.set(u.id, u.code));
    return m;
  }, [uoms.data]);

  async function onDelete(record: ProductOut) {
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
        <h1 className="text-2xl font-semibold">Items</h1>
        <div className="flex items-end gap-3">
          <label className="text-xs">
            <span className="mb-1 block text-slate-500">Business domain</span>
            <select
              value={domain}
              onChange={(e) => setDomain(e.target.value)}
              className="h-9 rounded-md border border-slate-300 bg-white px-3 text-sm"
            >
              <option value="">All domains</option>
              {businessTypes.length > 0 && (
                <option value={businessTypes.join(",")}>
                  My verticals ({businessTypes.join(", ")})
                </option>
              )}
              {DOMAINS.map((d) => (
                <option key={d} value={d}>{d}</option>
              ))}
            </select>
          </label>
          <Button
            onClick={() => setDialog({ mode: "create" })}
            disabled={(uoms.data?.length ?? 0) === 0}
          >
            {t("masters.add")} item
          </Button>
        </div>
      </header>

      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Code</Th>
              <Th>Name</Th>
              <Th>Type</Th>
              <Th>Base UoM</Th>
              <Th>Classification</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {products.data?.map((p) => (
              <tr key={p.id}>
                <Td className="font-medium">{p.code}</Td>
                <Td>{p.name}</Td>
                <Td>{p.type}</Td>
                <Td>{uomNameById.get(p.base_uom_id) ?? "—"}</Td>
                <Td><ClassificationBadges record={p} /></Td>
                <Td>
                  <RowActions
                    onEdit={() => setDialog({ mode: "edit", record: p })}
                    onDelete={() => setConfirmDelete(p)}
                  />
                </Td>
              </tr>
            ))}
            {products.data?.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-500">
                  No items yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {dialog && (
        <ProductDialog
          mode={dialog.mode}
          record={dialog.record}
          uoms={uoms.data ?? []}
          categories={categories.data ?? []}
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
                  patch: {
                    name: body.name,
                    base_uom_id: body.base_uom_id,
                    category_id: body.category_id,
                    usable_as_sales: body.usable_as_sales,
                    usable_as_raw_material: body.usable_as_raw_material,
                    usable_as_wastage: body.usable_as_wastage,
                  },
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
        </Modal>
      )}
    </section>
  );
}

function ClassificationBadges({ record }: { record: ProductOut }) {
  const tags: { label: string; tone: string }[] = [];
  if (record.usable_as_sales) tags.push({ label: "Sales", tone: "bg-emerald-100 text-emerald-800" });
  if (record.usable_as_raw_material) tags.push({ label: "Raw", tone: "bg-sky-100 text-sky-800" });
  if (record.usable_as_wastage) tags.push({ label: "Wastage", tone: "bg-rose-100 text-rose-800" });
  if (tags.length === 0) return <span className="text-xs text-slate-400">—</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {tags.map((t) => (
        <span key={t.label} className={`rounded px-2 py-0.5 text-xs font-medium ${t.tone}`}>
          {t.label}
        </span>
      ))}
    </div>
  );
}


function ProductDialog({
  mode,
  record,
  uoms,
  categories,
  isPending,
  onClose,
  onSubmit,
}: {
  mode: "create" | "edit";
  record?: ProductOut;
  uoms: { id: string; code: string; name: string }[];
  categories: ItemCategoryOut[];
  isPending: boolean;
  onClose: () => void;
  onSubmit: (body: {
    code: string;
    name: string;
    type: ProductType;
    base_uom_id: string;
    category_id: string | null;
    usable_as_sales: boolean;
    usable_as_raw_material: boolean;
    usable_as_wastage: boolean;
  }) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [code, setCode] = useState(record?.code ?? "");
  const [name, setName] = useState(record?.name ?? "");
  const [type, setType] = useState<ProductType>((record?.type as ProductType) ?? "FABRIC");
  const [uomId, setUomId] = useState(record?.base_uom_id ?? "");
  const [categoryId, setCategoryId] = useState<string>(record?.category_id ?? "");
  const [usableAsSales, setUsableAsSales] = useState<boolean>(record?.usable_as_sales ?? false);
  const [usableAsRaw, setUsableAsRaw] = useState<boolean>(record?.usable_as_raw_material ?? false);
  const [usableAsWastage, setUsableAsWastage] = useState<boolean>(record?.usable_as_wastage ?? false);
  const isEdit = mode === "edit";

  return (
    <Modal
      open
      title={isEdit ? `${t("masters.edit")} ${record?.code}` : "Add item"}
      onClose={onClose}
      primaryLabel={isPending ? t("masters.saving") : t("masters.save")}
      primaryDisabled={!code || !name || !uomId || isPending}
      onPrimary={() =>
        onSubmit({
          code,
          name,
          type,
          base_uom_id: uomId,
          category_id: categoryId || null,
          usable_as_sales: usableAsSales,
          usable_as_raw_material: usableAsRaw,
          usable_as_wastage: usableAsWastage,
        })
      }
    >
      <Field label="Code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} disabled={isEdit} />
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Type">
        <select
          value={type}
          onChange={(e) => setType(e.target.value as ProductType)}
          disabled={isEdit}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm disabled:bg-slate-50"
        >
          {TYPES.map((tt) => (
            <option key={tt} value={tt}>
              {tt}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Base UoM">
        <select
          value={uomId}
          onChange={(e) => setUomId(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm disabled:bg-slate-50"
        >
          <option value="">—</option>
          {uoms.map((u) => (
            <option key={u.id} value={u.id}>
              {u.code} · {u.name}
            </option>
          ))}
        </select>
        {isEdit && uomId !== record?.base_uom_id && (
          <p className="mt-1 text-xs text-amber-600">
            Changing the base unit relabels existing stock numbers (they are
            not converted) and applies to this item's variants. Only change it
            to fix a mistake.
          </p>
        )}
      </Field>
      <Field label="Item category (sets the business domain)">
        <select
          value={categoryId}
          onChange={(e) => setCategoryId(e.target.value)}
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="">— none (treated as 'common') —</option>
          {categories.map((c) => (
            <option key={c.id} value={c.id}>
              {c.code} · {c.name} ({c.industry_domain})
            </option>
          ))}
        </select>
      </Field>
      <Field label="Classification">
        <div className="space-y-1 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={usableAsSales} onChange={(e) => setUsableAsSales(e.target.checked)} />
            <span>For sale (Sales Orders)</span>
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={usableAsRaw} onChange={(e) => setUsableAsRaw(e.target.checked)} />
            <span>Raw material (BoM / Material Request)</span>
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={usableAsWastage} onChange={(e) => setUsableAsWastage(e.target.checked)} />
            <span>Wastage (scrap sale)</span>
          </label>
        </div>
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
