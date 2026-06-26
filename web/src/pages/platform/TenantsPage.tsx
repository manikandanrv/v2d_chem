/**
 * IAM-5 — Platform admin: Tenants.
 *
 * Cross-tenant view available only to PLATFORM_SUPER_ADMIN. Lists
 * every tenant, supports create + disable + bootstrap-admin +
 * per-module licensing. Without the role, the page renders but
 * every fetch returns 403 (the IAM evaluator's job).
 */

import { useState } from "react";

import { Link } from "@tanstack/react-router";

import {
  usePlatformCreateTenant,
  usePlatformDemoCatalogs,
  usePlatformTenants,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


// Phase MMI-BIZTYPE — the verticals a tenant can be provisioned for.
// An empty selection = open mode (no per-vertical category seed;
// every domain visible in lists). Multi-select is allowed.
// The drawer-level versions of these constants moved into
// TenantDetailPage when the modal was retired.
const BUSINESS_TYPES: { code: string; label: string }[] = [
  { code: "textile", label: "Textile Manufacturing" },
  { code: "fishnet", label: "Fishnet / Twine Manufacturing" },
  { code: "kitchen", label: "Kitchen (Restaurant / Hostel / Canteen)" },
];


export function TenantsPage() {
  const tenants = usePlatformTenants();
  const [showCreate, setShowCreate] = useState(false);

  return (
    <section className="space-y-4">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Tenants</h1>
          <p className="text-sm text-slate-500">
            Provision new tenants, manage admin users, and toggle V2D module
            licensing. Cross-tenant — requires PLATFORM_SUPER_ADMIN.
          </p>
        </div>
        <Button onClick={() => setShowCreate(true)}>+ New tenant</Button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs uppercase text-slate-500">
              <th className="px-3 py-2">Code</th>
              <th className="px-3 py-2">Name</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Created</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {tenants.isLoading && (
              <tr><td colSpan={5} className="px-3 py-6 text-center text-slate-500">Loading…</td></tr>
            )}
            {tenants.isError && (
              <tr>
                <td colSpan={5} className="px-3 py-6 text-center text-rose-600">
                  {(tenants.error as Error)?.message ?? "Failed to load tenants"}
                </td>
              </tr>
            )}
            {(tenants.data ?? []).map((t) => (
              <tr key={t.id} className="border-b border-slate-100">
                <td className="px-3 py-2 font-mono text-xs">{t.code}</td>
                <td className="px-3 py-2 font-medium text-slate-900">{t.name}</td>
                <td className="px-3 py-2">
                  <Badge variant={t.is_active ? "active" : "revoked"}>
                    {t.is_active ? "active" : "disabled"}
                  </Badge>
                </td>
                <td className="px-3 py-2 text-xs text-slate-500">
                  {new Date(t.created_at).toLocaleDateString()}
                </td>
                <td className="px-3 py-2 text-right">
                  <Link
                    to="/platform/tenants/$tenantId"
                    params={{ tenantId: t.id }}
                    className="text-xs text-brand-600 hover:underline"
                  >
                    Manage →
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {showCreate && <CreateTenantModal onClose={() => setShowCreate(false)} />}
    </section>
  );
}


function CreateTenantModal({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const create = usePlatformCreateTenant();
  const catalogs = usePlatformDemoCatalogs();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [biz, setBiz] = useState<string[]>([]);
  const [demoCatalogs, setDemoCatalogs] = useState<string[]>([]);

  function toggleBiz(c: string) {
    setBiz((cur) => (cur.includes(c) ? cur.filter((x) => x !== c) : [...cur, c]));
  }
  function toggleCatalog(name: string) {
    setDemoCatalogs((cur) => (cur.includes(name) ? cur.filter((x) => x !== name) : [...cur, name]));
  }

  // Catalogues are filtered to those whose required vertical the
  // operator has actually selected — keeps the modal clean for a
  // tenant that's all-textile.
  const eligibleCatalogs = (catalogs.data?.catalogs ?? []).filter(
    (c) => biz.includes(c.required_business_type),
  );

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      await create.mutateAsync({
        code, name, business_types: biz,
        demo_catalogs: demoCatalogs,
      });
      const extra = demoCatalogs.length
        ? ` + seeded ${demoCatalogs.join(", ")} sample data`
        : "";
      toast.success(`Created tenant ${code}${extra}`);
      onClose();
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <Modal open={true} title="Create tenant" onClose={onClose}>
      <form onSubmit={onSubmit} className="space-y-3">
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">
            Code <span className="text-slate-400">(uppercase, 2–32 chars)</span>
          </span>
          <Input
            value={code}
            onChange={(e) => setCode(e.target.value.toUpperCase())}
            required
          />
        </label>
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} required />
        </label>
        <div className="block text-xs">
          <span className="mb-1 block text-slate-500">
            Business type(s){" "}
            <span className="text-slate-400">
              (drives the seeded item categories; leave empty for open mode)
            </span>
          </span>
          <div className="space-y-1">
            {BUSINESS_TYPES.map((b) => (
              <label key={b.code} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={biz.includes(b.code)}
                  onChange={() => toggleBiz(b.code)}
                />
                <span>{b.label}</span>
              </label>
            ))}
          </div>
        </div>
        {eligibleCatalogs.length > 0 && (
          <div className="block text-xs">
            <span className="mb-1 block text-slate-500">
              Pre-populate sample data{" "}
              <span className="text-slate-400">(optional)</span>
            </span>
            <div className="space-y-2">
              {eligibleCatalogs.map((c) => (
                <label
                  key={c.name}
                  className="flex items-start gap-2 rounded border border-slate-200 p-2 hover:bg-slate-50"
                >
                  <input
                    type="checkbox"
                    checked={demoCatalogs.includes(c.name)}
                    onChange={() => toggleCatalog(c.name)}
                    className="mt-0.5"
                  />
                  <div className="flex-1">
                    <div className="font-medium text-slate-700">{c.label}</div>
                    <div className="text-slate-500">{c.description}</div>
                  </div>
                </label>
              ))}
            </div>
          </div>
        )}
        <p className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">
          After creation, use <strong>Bootstrap admin</strong> to give the
          tenant its first sign-in user.
        </p>
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? "Provisioning…" : "Create"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
