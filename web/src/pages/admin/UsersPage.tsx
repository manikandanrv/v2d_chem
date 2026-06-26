/**
 * IAM-4 — Tenant admin: Users.
 *
 * List, create, edit, disable, reset password, and manage role
 * assignments for users within the current tenant. Every action
 * hits the IAM evaluator server-side; an unauthorised caller (no
 * ``admin:user.*``) sees a 403 toast with the matched-statement
 * trace.
 */

import { useState } from "react";

import {
  IamUserOut,
  useIamAssignRoleToUser,
  useIamCreateUser,
  useIamDisableUser,
  useIamResetPassword,
  useIamSetPin,
  useIamRevokeRoleFromUser,
  useIamRoles,
  useIamUserRoles,
  useIamUsers,
  useIamWhoami,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


export function UsersPage() {
  const users = useIamUsers();
  const [showCreate, setShowCreate] = useState(false);
  const [drawerUser, setDrawerUser] = useState<IamUserOut | null>(null);

  return (
    <section className="space-y-4">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Users</h1>
          <p className="text-sm text-slate-500">
            Tenant-scoped user directory. Roles flow through here or via groups.
          </p>
        </div>
        <Button onClick={() => setShowCreate(true)}>+ New user</Button>
      </header>

      <UsersTable
        rows={users.data ?? []}
        loading={users.isLoading}
        onSelect={setDrawerUser}
      />

      {showCreate && <CreateUserModal onClose={() => setShowCreate(false)} />}
      {drawerUser && (
        <UserDrawer user={drawerUser} onClose={() => setDrawerUser(null)} />
      )}
    </section>
  );
}


function UsersTable({
  rows, loading, onSelect,
}: {
  rows: IamUserOut[];
  loading: boolean;
  onSelect: (u: IamUserOut) => void;
}) {
  return (
    <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs uppercase text-slate-500">
            <th className="px-3 py-2">Email</th>
            <th className="px-3 py-2">Full name</th>
            <th className="px-3 py-2">Active</th>
            <th className="px-3 py-2">Superuser</th>
            <th className="px-3 py-2"></th>
          </tr>
        </thead>
        <tbody>
          {loading && (
            <tr><td colSpan={5} className="px-3 py-6 text-center text-slate-500">Loading…</td></tr>
          )}
          {!loading && rows.length === 0 && (
            <tr><td colSpan={5} className="px-3 py-6 text-center text-slate-500">No users.</td></tr>
          )}
          {rows.map((u) => (
            <tr key={u.id} className="border-b border-slate-100">
              <td className="px-3 py-2 font-medium text-slate-900">{u.email}</td>
              <td className="px-3 py-2 text-slate-700">{u.full_name}</td>
              <td className="px-3 py-2">
                {u.is_active ? (
                  <span className="text-emerald-600">●</span>
                ) : (
                  <span className="text-rose-500">●</span>
                )}
              </td>
              <td className="px-3 py-2 text-slate-700">{u.is_superuser ? "yes" : ""}</td>
              <td className="px-3 py-2 text-right">
                <button className="text-xs text-brand-600 hover:underline"
                        onClick={() => onSelect(u)}>
                  Manage
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}


function CreateUserModal({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const create = useIamCreateUser();
  const roles = useIamRoles();
  const whoami = useIamWhoami();
  const isPlatform = whoami.data?.is_platform_admin ?? false;
  // Hide platform-reserved roles from non-platform admins so the
  // dropdown doesn't show an option the server will reject.
  const assignable = (roles.data ?? []).filter(
    (r) => isPlatform || r.code !== "PLATFORM_SUPER_ADMIN",
  );
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [roleCodes, setRoleCodes] = useState<string[]>([]);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      await create.mutateAsync({
        email, full_name: fullName, password,
        initial_role_codes: roleCodes,
      });
      toast.success(`Created ${email}`);
      onClose();
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      toast.error(msg);
    }
  }

  return (
    <Modal open={true} title="Create user" onClose={onClose}>
      <form onSubmit={onSubmit} className="space-y-3">
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Email</span>
          <Input value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Full name</span>
          <Input value={fullName} onChange={(e) => setFullName(e.target.value)} required />
        </label>
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">
            Password <span className="text-slate-400">(min 12 chars)</span>
          </span>
          <Input type="password" value={password}
                 onChange={(e) => setPassword(e.target.value)} required />
        </label>
        <fieldset className="block text-xs">
          <legend className="mb-1 text-slate-500">Initial roles</legend>
          <div className="grid grid-cols-2 gap-1">
            {assignable.map((r) => (
              <label key={r.id} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={roleCodes.includes(r.code)}
                  onChange={(e) =>
                    setRoleCodes((prev) =>
                      e.target.checked
                        ? [...prev, r.code]
                        : prev.filter((c) => c !== r.code),
                    )
                  }
                />
                <span>{r.code}</span>
              </label>
            ))}
          </div>
        </fieldset>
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


function UserDrawer({ user, onClose }: { user: IamUserOut; onClose: () => void }) {
  const roles = useIamUserRoles(user.id);
  const allRoles = useIamRoles();
  const whoami = useIamWhoami();
  const isPlatform = whoami.data?.is_platform_admin ?? false;
  const assignableRoles = (allRoles.data ?? []).filter(
    (r) => isPlatform || r.code !== "PLATFORM_SUPER_ADMIN",
  );
  const assign = useIamAssignRoleToUser();
  const revoke = useIamRevokeRoleFromUser();
  const disable = useIamDisableUser();
  const reset = useIamResetPassword();
  const setPin = useIamSetPin();
  const toast = useToast();

  const [newPassword, setNewPassword] = useState("");
  const [newPin, setNewPin] = useState("");
  const pinValid = /^\d{4,8}$/.test(newPin);

  const attachedIds = new Set((roles.data ?? []).map((r) => r.id));

  return (
    <Modal open={true} title={`Manage · ${user.email}`} onClose={onClose}>
      <div className="space-y-4">
        <section>
          <h3 className="mb-2 text-sm font-semibold text-slate-700">Status</h3>
          <div className="flex items-center gap-2">
            <span className="text-sm text-slate-600">
              {user.is_active ? "Active" : "Disabled"}
            </span>
            {user.is_active && (
              <Button
                size="sm" variant="outline"
                onClick={async () => {
                  try {
                    await disable.mutateAsync(user.id);
                    toast.success("User disabled");
                  } catch (e: unknown) {
                    toast.error(e instanceof Error ? e.message : String(e));
                  }
                }}
              >
                Disable
              </Button>
            )}
          </div>
        </section>

        <section>
          <h3 className="mb-2 text-sm font-semibold text-slate-700">Roles</h3>
          <div className="space-y-1">
            {assignableRoles.map((r) => {
              const attached = attachedIds.has(r.id);
              return (
                <div key={r.id} className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-sm">
                    <span className="font-medium text-slate-800">{r.code}</span>
                    {r.is_system && (
                      <span className="rounded bg-slate-100 px-1.5 text-[10px] uppercase text-slate-500">
                        system
                      </span>
                    )}
                  </div>
                  <button
                    className={`text-xs ${attached ? "text-rose-600" : "text-brand-600"} hover:underline`}
                    onClick={async () => {
                      try {
                        if (attached) {
                          await revoke.mutateAsync({ user_id: user.id, role_id: r.id });
                          toast.success(`Revoked ${r.code}`);
                        } else {
                          await assign.mutateAsync({ user_id: user.id, role_id: r.id });
                          toast.success(`Assigned ${r.code}`);
                        }
                      } catch (e: unknown) {
                        toast.error(e instanceof Error ? e.message : String(e));
                      }
                    }}
                  >
                    {attached ? "Revoke" : "Assign"}
                  </button>
                </div>
              );
            })}
          </div>
        </section>

        <section>
          <h3 className="mb-2 text-sm font-semibold text-slate-700">Reset password</h3>
          <div className="flex items-end gap-2">
            <label className="flex-1 text-xs">
              <span className="mb-1 block text-slate-500">New password (min 12)</span>
              <Input
                type="password" value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </label>
            <Button
              size="sm"
              disabled={newPassword.length < 12}
              onClick={async () => {
                try {
                  await reset.mutateAsync({ id: user.id, new_password: newPassword });
                  toast.success("Password reset");
                  setNewPassword("");
                } catch (e: unknown) {
                  toast.error(e instanceof Error ? e.message : String(e));
                }
              }}
            >
              Reset
            </Button>
          </div>
        </section>

        <section>
          <h3 className="mb-1 text-sm font-semibold text-slate-700">Mobile login PIN</h3>
          <p className="mb-2 text-xs text-slate-500">
            4–8 digit PIN the operator uses to sign in on a paired handheld.{" "}
            <span className={user.has_pin ? "text-emerald-600" : "text-slate-400"}>
              {user.has_pin ? "PIN is set." : "No PIN set."}
            </span>
          </p>
          <div className="flex items-end gap-2">
            <label className="flex-1 text-xs">
              <span className="mb-1 block text-slate-500">New PIN (4–8 digits)</span>
              <Input
                type="password"
                inputMode="numeric"
                value={newPin}
                onChange={(e) => setNewPin(e.target.value.replace(/\D/g, "").slice(0, 8))}
                placeholder="••••"
              />
            </label>
            <Button
              size="sm"
              disabled={!pinValid || setPin.isPending}
              onClick={async () => {
                try {
                  await setPin.mutateAsync({ id: user.id, pin: newPin });
                  toast.success("PIN set");
                  setNewPin("");
                } catch (e: unknown) {
                  toast.error(e instanceof Error ? e.message : String(e));
                }
              }}
            >
              Set PIN
            </Button>
            {user.has_pin && (
              <Button
                size="sm"
                variant="outline"
                disabled={setPin.isPending}
                onClick={async () => {
                  try {
                    await setPin.mutateAsync({ id: user.id, pin: null });
                    toast.success("PIN cleared");
                    setNewPin("");
                  } catch (e: unknown) {
                    toast.error(e instanceof Error ? e.message : String(e));
                  }
                }}
              >
                Clear
              </Button>
            )}
          </div>
        </section>
      </div>
    </Modal>
  );
}
