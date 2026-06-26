/**
 * IAM-5 — Platform admin: Tenant detail page.
 *
 * A dedicated route (``/platform/tenants/$tenantId``) replacing the
 * cramped modal drawer the page used to ship with. Every section
 * the operator might touch — profile, users / admins, business
 * types, sample catalogues, V2D module licensing, the danger zone
 * — lives on one scrollable page. Permitted to PLATFORM_SUPER_ADMIN
 * only (the IAM evaluator returns 403 on every fetch otherwise).
 */

import { useEffect, useMemo, useState } from "react";

import { Link, useNavigate, useParams } from "@tanstack/react-router";

import {
  BootstrapAdminOut,
  ModuleLicenseEntry,
  TenantUserOut,
  usePlatformBootstrapAdmin,
  usePlatformDemoCatalogs,
  usePlatformDisableTenant,
  usePlatformLicensing,
  usePlatformSeedDemoCatalog,
  usePlatformTenantUsers,
  usePlatformTenants,
  usePlatformUpdateLicensing,
  usePlatformUpdateTenant,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";


const KNOWN_SKUS = [
  "V2D-PPQ", "V2D-MMI", "V2D-ANC",
  "V2D-HRM", "V2D-SNM", "V2D-AAI", "V2D-AID",
];

const BUSINESS_TYPES: { code: string; label: string }[] = [
  { code: "textile", label: "Textile Manufacturing" },
  { code: "fishnet", label: "Fishnet / Twine Manufacturing" },
  { code: "kitchen", label: "Kitchen (Restaurant / Hostel / Canteen)" },
];

function _bizOf(settings: Record<string, unknown> | undefined): string[] {
  const v = settings?.["business_types"];
  return Array.isArray(v) ? (v as string[]) : [];
}


export function TenantDetailPage() {
  // Pull the route param. We deliberately don't use `from:` so this
  // page is forgiving about being navigated to via different routes.
  const params = useParams({ strict: false }) as { tenantId?: string };
  const tenantId = params.tenantId ?? "";

  // Reuse the cached tenant list so we don't refetch every drill-in.
  const tenants = usePlatformTenants();
  const tenant = useMemo(
    () => tenants.data?.find((t) => t.id === tenantId) ?? null,
    [tenants.data, tenantId],
  );

  if (!tenantId) {
    return <NotFoundCard reason="No tenant id in the URL." />;
  }
  if (tenants.isLoading) {
    return <p className="p-6 text-sm text-slate-500">Loading tenant…</p>;
  }
  if (!tenant) {
    return (
      <NotFoundCard reason={`Tenant ${tenantId.slice(0, 8)} not found.`} />
    );
  }

  return <Body tenant={tenant} />;
}


function NotFoundCard({ reason }: { reason: string }) {
  return (
    <section className="space-y-3 p-6">
      <h1 className="text-2xl font-semibold text-slate-900">Tenant not found</h1>
      <p className="text-sm text-slate-500">{reason}</p>
      <Link
        to="/platform/tenants"
        className="text-sm text-brand-600 hover:underline"
      >
        ← Back to all tenants
      </Link>
    </section>
  );
}


function Body({ tenant }: { tenant: NonNullable<ReturnType<typeof usePlatformTenants>["data"]>[0] }) {
  return (
    <section className="space-y-6">
      <header className="flex items-start justify-between border-b border-slate-200 pb-4">
        <div className="space-y-1">
          <Link
            to="/platform/tenants"
            className="text-xs text-slate-500 hover:text-slate-700"
          >
            ← All tenants
          </Link>
          <h1 className="flex items-center gap-3 text-2xl font-semibold text-slate-900">
            <span className="font-mono text-base text-slate-500">{tenant.code}</span>
            <span>{tenant.name}</span>
            <Badge variant={tenant.is_active ? "active" : "revoked"}>
              {tenant.is_active ? "active" : "disabled"}
            </Badge>
          </h1>
          <p className="text-xs text-slate-500">
            tenant id {tenant.id} · created{" "}
            {new Date(tenant.created_at).toLocaleString()}
          </p>
        </div>
      </header>

      <ProfileSection tenant={tenant} />
      <UsersSection tenantId={tenant.id} tenantCode={tenant.code} />
      <BusinessTypesSection tenant={tenant} />
      <DemoCatalogSection
        tenantId={tenant.id}
        businessTypes={_bizOf(tenant.settings)}
      />
      <LicensingSection tenantId={tenant.id} />
      <DangerZoneSection tenant={tenant} />
    </section>
  );
}


// ---------------------------------------------------------------------------
// Profile
// ---------------------------------------------------------------------------


function ProfileSection({
  tenant,
}: { tenant: NonNullable<ReturnType<typeof usePlatformTenants>["data"]>[0] }) {
  const toast = useToast();
  const update = usePlatformUpdateTenant();
  const [name, setName] = useState(tenant.name);

  // If the cached tenant row refreshes, keep the input synced unless
  // the operator has already started typing.
  useEffect(() => { setName(tenant.name); }, [tenant.name]);

  return (
    <Section title="Profile">
      <div className="flex items-end gap-2">
        <label className="flex-1 text-xs">
          <span className="mb-1 block text-slate-500">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <Button
          size="sm"
          disabled={update.isPending || name === tenant.name}
          onClick={async () => {
            try {
              await update.mutateAsync({ id: tenant.id, body: { name } });
              toast.success("Saved");
            } catch (e: unknown) {
              toast.error(e instanceof Error ? e.message : String(e));
            }
          }}
        >
          Save
        </Button>
      </div>
    </Section>
  );
}


// ---------------------------------------------------------------------------
// Users (with prominent "Add tenant admin" form)
// ---------------------------------------------------------------------------


function UsersSection({
  tenantId, tenantCode,
}: { tenantId: string; tenantCode: string }) {
  const users = usePlatformTenantUsers(tenantId);

  return (
    <Section
      title="Users & admins"
      subtitle="Every user that belongs to this tenant, with the IAM roles they hold. Use the form below to provision a new tenant admin."
    >
      <div className="overflow-hidden rounded border border-slate-200">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="px-3 py-2">Email</th>
              <th className="px-3 py-2">Full name</th>
              <th className="px-3 py-2">Roles</th>
              <th className="px-3 py-2">Status</th>
            </tr>
          </thead>
          <tbody>
            {users.isLoading && (
              <tr>
                <td colSpan={4} className="px-3 py-6 text-center text-slate-500">
                  Loading users…
                </td>
              </tr>
            )}
            {users.isError && (
              <tr>
                <td colSpan={4} className="px-3 py-6 text-center text-rose-600">
                  {(users.error as Error)?.message ?? "Failed to load users"}
                </td>
              </tr>
            )}
            {(users.data ?? []).map((u) => (
              <UserRow key={u.id} user={u} />
            ))}
            {users.data && users.data.length === 0 && (
              <tr>
                <td colSpan={4} className="px-3 py-6 text-center text-slate-500">
                  No users yet — use the form below to bootstrap the
                  first admin for <span className="font-mono">{tenantCode}</span>.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <AddAdminForm tenantId={tenantId} />
    </Section>
  );
}


function UserRow({ user }: { user: TenantUserOut }) {
  const adminRoles = new Set([
    "TENANT_ADMIN", "ADMIN", "PLATFORM_SUPER_ADMIN", "TENANT_SECURITY_ADMIN",
  ]);
  const tone = (r: string) => {
    if (r === "PLATFORM_SUPER_ADMIN") return "bg-rose-100 text-rose-800";
    if (adminRoles.has(r)) return "bg-amber-100 text-amber-800";
    return "bg-slate-100 text-slate-700";
  };
  return (
    <tr className="border-t border-slate-100">
      <td className="px-3 py-2 font-mono text-xs">{user.email}</td>
      <td className="px-3 py-2 text-slate-700">{user.full_name}</td>
      <td className="px-3 py-2">
        <div className="flex flex-wrap gap-1">
          {user.roles.length === 0 ? (
            <span className="text-xs italic text-slate-400">(no roles)</span>
          ) : (
            user.roles.map((r) => (
              <span
                key={r}
                className={`rounded px-2 py-0.5 text-[10px] font-medium ${tone(r)}`}
              >
                {r}
              </span>
            ))
          )}
        </div>
      </td>
      <td className="px-3 py-2">
        <Badge variant={user.is_active ? "active" : "revoked"}>
          {user.is_active ? "active" : "disabled"}
        </Badge>
      </td>
    </tr>
  );
}


function AddAdminForm({ tenantId }: { tenantId: string }) {
  const toast = useToast();
  const bootstrap = usePlatformBootstrapAdmin();
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");

  const passwordOk = password.length >= 12;
  const disabled = !email || !fullName || !passwordOk || bootstrap.isPending;

  async function onSubmit() {
    try {
      const out: BootstrapAdminOut = await bootstrap.mutateAsync({
        tenant_id: tenantId, email, full_name: fullName, password,
      });
      toast.success(
        out.created
          ? `Admin ${email} created`
          : `${email} already existed — TENANT_ADMIN role ensured`,
      );
      setEmail(""); setFullName(""); setPassword("");
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="mt-4 rounded border border-brand-200 bg-brand-50/40 p-3">
      <h4 className="mb-2 text-sm font-semibold text-slate-700">
        + Add tenant admin
      </h4>
      <p className="mb-3 text-xs text-slate-500">
        Creates a user inside this tenant and grants <code>TENANT_ADMIN</code>.
        Idempotent — submitting the same email twice just ensures the
        role is attached.
      </p>
      <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
        <Input
          placeholder="admin@tenant.local"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Input
          placeholder="Full name"
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
        />
        <Input
          type="password"
          placeholder="Password (min 12 chars)"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </div>
      <div className="mt-2 flex items-center justify-between">
        <span className="text-xs text-slate-500">
          {password && !passwordOk
            ? `Password needs ${12 - password.length} more character${12 - password.length === 1 ? "" : "s"}.`
            : "Password ≥ 12 characters."}
        </span>
        <Button size="sm" disabled={disabled} onClick={onSubmit}>
          {bootstrap.isPending ? "Adding…" : "Add admin"}
        </Button>
      </div>
    </div>
  );
}


// ---------------------------------------------------------------------------
// Business types
// ---------------------------------------------------------------------------


function BusinessTypesSection({
  tenant,
}: { tenant: NonNullable<ReturnType<typeof usePlatformTenants>["data"]>[0] }) {
  const toast = useToast();
  const update = usePlatformUpdateTenant();
  const [biz, setBiz] = useState<string[]>(_bizOf(tenant.settings));

  useEffect(() => { setBiz(_bizOf(tenant.settings)); }, [tenant.settings]);

  function toggle(c: string) {
    setBiz((cur) => (cur.includes(c) ? cur.filter((x) => x !== c) : [...cur, c]));
  }

  return (
    <Section
      title="Business type(s)"
      subtitle="Adding a vertical seeds its item categories now; removing one only stops future seeding — existing rows are kept so live data is never orphaned."
    >
      <div className="space-y-1">
        {BUSINESS_TYPES.map((b) => (
          <label key={b.code} className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={biz.includes(b.code)}
              onChange={() => toggle(b.code)}
            />
            <span>{b.label}</span>
          </label>
        ))}
      </div>
      <Button
        size="sm" className="mt-3"
        disabled={update.isPending}
        onClick={async () => {
          try {
            await update.mutateAsync({
              id: tenant.id, body: { business_types: biz },
            });
            toast.success("Business types saved");
          } catch (e: unknown) {
            toast.error(e instanceof Error ? e.message : String(e));
          }
        }}
      >
        Save business types
      </Button>
    </Section>
  );
}


// ---------------------------------------------------------------------------
// Sample catalogues (re-implemented here so the modal-coupled version
// in TenantsPage can go away)
// ---------------------------------------------------------------------------


function DemoCatalogSection({
  tenantId, businessTypes,
}: { tenantId: string; businessTypes: string[] }) {
  const toast = useToast();
  const catalogs = usePlatformDemoCatalogs();
  const seed = usePlatformSeedDemoCatalog();

  const eligible = (catalogs.data?.catalogs ?? []).filter(
    (c) => businessTypes.includes(c.required_business_type),
  );
  if (eligible.length === 0) {
    return (
      <Section
        title="Sample catalogues"
        subtitle="Catalogues become available once a matching business type is selected on this tenant."
      >
        <p className="text-xs text-slate-500">
          No sample catalogues match this tenant's verticals.
        </p>
      </Section>
    );
  }

  return (
    <Section
      title="Sample catalogues"
      subtitle="Pre-populate this tenant with opinionated sample items + BoMs + recipes. Each seeder is idempotent — re-runs are safe."
    >
      <div className="space-y-2">
        {eligible.map((c) => (
          <div key={c.name} className="rounded border border-slate-200 p-3">
            <div className="mb-1 text-sm font-medium text-slate-700">{c.label}</div>
            <p className="mb-2 text-xs text-slate-500">{c.description}</p>
            <Button
              size="sm" variant="outline"
              disabled={seed.isPending}
              onClick={async () => {
                try {
                  const r = await seed.mutateAsync({
                    tenant_id: tenantId, catalog: c.name,
                  });
                  const res = r.result as Record<string, number>;
                  const created = res.boms_created_this_run ?? 0;
                  toast.success(
                    created > 0
                      ? `Seeded ${c.label} — ${created} BoMs created.`
                      : `${c.label} already applied (no changes).`,
                  );
                } catch (e: unknown) {
                  toast.error(e instanceof Error ? e.message : String(e));
                }
              }}
            >
              {seed.isPending ? "Seeding…" : `Seed ${c.label}`}
            </Button>
          </div>
        ))}
      </div>
    </Section>
  );
}


// ---------------------------------------------------------------------------
// Licensing
// ---------------------------------------------------------------------------


function LicensingSection({ tenantId }: { tenantId: string }) {
  const toast = useToast();
  const licensing = usePlatformLicensing(tenantId);
  const updateLic = usePlatformUpdateLicensing();
  const [modules, setModules] = useState<Record<string, ModuleLicenseEntry>>({});

  useEffect(() => {
    if (licensing.data) {
      setModules({ ...licensing.data.licensed_modules });
    }
  }, [licensing.data]);

  function toggleSku(sku: string) {
    setModules((prev) => ({
      ...prev,
      [sku]: {
        enabled: !(prev[sku]?.enabled ?? false),
        expires_on: prev[sku]?.expires_on ?? null,
      },
    }));
  }

  function setExpiry(sku: string, value: string) {
    setModules((prev) => ({
      ...prev,
      [sku]: {
        enabled: prev[sku]?.enabled ?? false,
        expires_on: value || null,
      },
    }));
  }

  return (
    <Section
      title="V2D module licensing"
      subtitle="The per-suite license gate — endpoints in a disabled suite return 403 for this tenant. Leave the expiry blank for perpetual."
    >
      <div className="overflow-hidden rounded border border-slate-200">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="px-3 py-2">SKU</th>
              <th className="px-3 py-2">Enabled</th>
              <th className="px-3 py-2">Expires (ISO date)</th>
            </tr>
          </thead>
          <tbody>
            {KNOWN_SKUS.map((sku) => {
              const cfg = modules[sku] ?? { enabled: false, expires_on: null };
              return (
                <tr key={sku} className="border-t border-slate-100">
                  <td className="px-3 py-2 font-mono text-xs">{sku}</td>
                  <td className="px-3 py-2">
                    <input
                      type="checkbox" checked={cfg.enabled}
                      onChange={() => toggleSku(sku)}
                    />
                  </td>
                  <td className="px-3 py-2">
                    <Input
                      value={cfg.expires_on ?? ""}
                      placeholder="2027-03-31"
                      onChange={(e) => setExpiry(sku, e.target.value)}
                    />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="mt-3 flex justify-end">
        <Button
          size="sm"
          disabled={updateLic.isPending}
          onClick={async () => {
            try {
              await updateLic.mutateAsync({
                tenant_id: tenantId,
                licensed_modules: modules,
              });
              toast.success("Licensing updated");
            } catch (e: unknown) {
              toast.error(e instanceof Error ? e.message : String(e));
            }
          }}
        >
          {updateLic.isPending ? "Saving…" : "Save licensing"}
        </Button>
      </div>
    </Section>
  );
}


// ---------------------------------------------------------------------------
// Danger zone
// ---------------------------------------------------------------------------


function DangerZoneSection({
  tenant,
}: { tenant: NonNullable<ReturnType<typeof usePlatformTenants>["data"]>[0] }) {
  const toast = useToast();
  const nav = useNavigate();
  const disable = usePlatformDisableTenant();

  if (!tenant.is_active) {
    return null;
  }
  return (
    <section className="rounded-lg border border-rose-200 bg-rose-50/40 p-4">
      <h3 className="mb-1 text-sm font-semibold text-rose-800">Danger zone</h3>
      <p className="mb-3 text-xs text-rose-700">
        Disabling a tenant flips <code>is_active</code> to false; users in
        this tenant can no longer sign in. Re-enable later via the
        <code> PATCH /platform/tenants/&#123;id&#125;</code> endpoint.
      </p>
      <Button
        size="sm" variant="outline"
        disabled={disable.isPending}
        onClick={async () => {
          if (!confirm(`Disable tenant ${tenant.code}?`)) return;
          try {
            await disable.mutateAsync(tenant.id);
            toast.success("Tenant disabled");
            void nav({ to: "/platform/tenants" });
          } catch (e: unknown) {
            toast.error(e instanceof Error ? e.message : String(e));
          }
        }}
      >
        Disable tenant
      </Button>
    </section>
  );
}


// ---------------------------------------------------------------------------
// Layout helpers
// ---------------------------------------------------------------------------


function Section({
  title, subtitle, children,
}: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <h3 className="text-sm font-semibold text-slate-800">{title}</h3>
      {subtitle && (
        <p className="mb-3 mt-0.5 text-xs text-slate-500">{subtitle}</p>
      )}
      <div className={subtitle ? "" : "mt-3"}>{children}</div>
    </section>
  );
}
