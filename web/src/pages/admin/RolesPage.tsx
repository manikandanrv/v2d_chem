/**
 * IAM-4 — Tenant admin: Roles.
 *
 * Shows every tenant role with a "system" badge for protected entries.
 * Tenant admins can create custom roles and attach policies (system
 * roles are read-only — PATCH/DELETE returns 409 from the backend).
 */

import { useMemo, useState } from "react";

import {
  IamRoleOut,
  useIamAttachPolicyToRole,
  useIamCreateRole,
  useIamDeleteRole,
  useIamDetachPolicyFromRole,
  useIamPolicies,
  useIamRolePolicies,
  useIamRoles,
  useIamWhoami,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


export function RolesPage() {
  const roles = useIamRoles();
  const whoami = useIamWhoami();
  const isPlatform = whoami.data?.is_platform_admin ?? false;
  // Hide PLATFORM_SUPER_ADMIN from non-platform admins. The row is
  // platform-reserved; showing it but blocking assignment would be
  // confusing UX.
  const visible = (roles.data ?? []).filter(
    (r) => isPlatform || r.code !== "PLATFORM_SUPER_ADMIN",
  );
  const [showCreate, setShowCreate] = useState(false);
  const [drawerRole, setDrawerRole] = useState<IamRoleOut | null>(null);

  return (
    <section className="space-y-4">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Roles</h1>
          <p className="text-sm text-slate-500">
            Roles are policy containers. System roles ship with V2D-ERP and
            can't be edited; custom roles live alongside them.
          </p>
        </div>
        <Button onClick={() => setShowCreate(true)}>+ New role</Button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs uppercase text-slate-500">
              <th className="px-3 py-2">Code</th>
              <th className="px-3 py-2">Name</th>
              <th className="px-3 py-2">Kind</th>
              <th className="px-3 py-2">Boundary</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {visible.map((r) => (
              <tr key={r.id} className="border-b border-slate-100">
                <td className="px-3 py-2 font-medium text-slate-900">{r.code}</td>
                <td className="px-3 py-2 text-slate-700">{r.name}</td>
                <td className="px-3 py-2">
                  {r.is_system ? (
                    <Badge variant="revoked">system</Badge>
                  ) : (
                    <Badge variant="active">custom</Badge>
                  )}
                </td>
                <td className="px-3 py-2 text-xs text-slate-500">
                  {r.boundary_policy_id ? "bounded" : "—"}
                </td>
                <td className="px-3 py-2 text-right">
                  <button className="text-xs text-brand-600 hover:underline"
                          onClick={() => setDrawerRole(r)}>
                    Policies
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {showCreate && <CreateRoleModal onClose={() => setShowCreate(false)} />}
      {drawerRole && (
        <RoleDrawer role={drawerRole} onClose={() => setDrawerRole(null)} />
      )}
    </section>
  );
}


function CreateRoleModal({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const create = useIamCreateRole();
  const policies = useIamPolicies();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [boundary, setBoundary] = useState("");

  const boundaries = useMemo(
    () => (policies.data ?? []).filter((p) => p.policy_type === "boundary"),
    [policies.data],
  );

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      await create.mutateAsync({
        code, name,
        boundary_policy_id: boundary || undefined,
      });
      toast.success(`Created role ${code}`);
      onClose();
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <Modal open={true} title="Create role" onClose={onClose}>
      <form onSubmit={onSubmit} className="space-y-3">
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Code (uppercase identifier)</span>
          <Input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} required />
        </label>
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} required />
        </label>
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Boundary (optional)</span>
          <select
            className="w-full rounded border border-slate-300 px-2 py-1.5 text-sm"
            value={boundary}
            onChange={(e) => setBoundary(e.target.value)}
          >
            <option value="">— none —</option>
            {boundaries.map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </label>
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? "Saving…" : "Create"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}


function RoleDrawer({ role, onClose }: { role: IamRoleOut; onClose: () => void }) {
  const toast = useToast();
  const policies = useIamPolicies();
  const rolePolicies = useIamRolePolicies(role.id);
  const attach = useIamAttachPolicyToRole();
  const detach = useIamDetachPolicyFromRole();
  const del = useIamDeleteRole();
  const [pid, setPid] = useState("");

  const attachedIds = new Set((rolePolicies.data ?? []).map((p) => p.id));
  const unattached = (policies.data ?? []).filter(
    (p) => !attachedIds.has(p.id) && p.policy_type !== "boundary",
  );

  return (
    <Modal open={true} title={`${role.code} · policies`} onClose={onClose}>
      <div className="space-y-4">
        <section>
          <h3 className="mb-2 text-sm font-semibold text-slate-700">Attached policies</h3>
          {(rolePolicies.data ?? []).length === 0 && (
            <p className="text-sm text-slate-500">No policies attached.</p>
          )}
          <ul className="space-y-1">
            {(rolePolicies.data ?? []).map((p) => (
              <li key={p.id} className="flex items-center justify-between rounded border border-slate-100 px-3 py-1.5">
                <div className="flex items-center gap-2 text-sm">
                  <span className="font-medium text-slate-800">{p.name}</span>
                  {p.is_system && (
                    <span className="rounded bg-slate-100 px-1.5 text-[10px] uppercase text-slate-500">
                      system
                    </span>
                  )}
                </div>
                {!role.is_system && (
                  <button
                    className="text-xs text-rose-600 hover:underline"
                    onClick={async () => {
                      try {
                        await detach.mutateAsync({ role_id: role.id, policy_id: p.id });
                        toast.success("Detached");
                      } catch (e: unknown) {
                        toast.error(e instanceof Error ? e.message : String(e));
                      }
                    }}
                  >
                    Detach
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>

        {!role.is_system && (
          <section className="border-t border-slate-200 pt-3">
            <h3 className="mb-2 text-sm font-semibold text-slate-700">Attach policy</h3>
            <div className="flex items-end gap-2">
              <label className="flex-1 text-xs">
                <span className="mb-1 block text-slate-500">Policy</span>
                <select
                  className="w-full rounded border border-slate-300 px-2 py-1.5 text-sm"
                  value={pid}
                  onChange={(e) => setPid(e.target.value)}
                >
                  <option value="">— select —</option>
                  {unattached.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}{p.is_system ? " · system" : ""}
                    </option>
                  ))}
                </select>
              </label>
              <Button
                size="sm" disabled={!pid}
                onClick={async () => {
                  try {
                    await attach.mutateAsync({ role_id: role.id, policy_id: pid });
                    toast.success("Attached");
                    setPid("");
                  } catch (e: unknown) {
                    toast.error(e instanceof Error ? e.message : String(e));
                  }
                }}
              >
                Attach
              </Button>
            </div>
          </section>
        )}

        {!role.is_system && (
          <section className="border-t border-slate-200 pt-3">
            <Button
              size="sm" variant="outline"
              onClick={async () => {
                if (!confirm(`Delete role ${role.code}?`)) return;
                try {
                  await del.mutateAsync(role.id);
                  toast.success("Role deleted");
                  onClose();
                } catch (e: unknown) {
                  toast.error(e instanceof Error ? e.message : String(e));
                }
              }}
            >
              Delete role
            </Button>
          </section>
        )}

        {role.is_system && (
          <p className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500">
            System roles are platform-owned and cannot be edited.
          </p>
        )}
      </div>
    </Modal>
  );
}
