/**
 * IAM-4 — Tenant admin: Groups.
 *
 * A group is a collection of users that carries roles. Membership +
 * role assignments are managed inline. The IAM evaluator walks
 * user_group → group_role → role_policy when resolving a request,
 * so a user inherits every role their groups carry.
 */

import { useState } from "react";

import {
  IamGroupOut,
  useIamAddGroupMember,
  useIamAssignRoleToGroup,
  useIamCreateGroup,
  useIamDeleteGroup,
  useIamGroups,
  useIamRoles,
  useIamUsers,
  useIamWhoami,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


export function GroupsPage() {
  const groups = useIamGroups();
  const [showCreate, setShowCreate] = useState(false);
  const [drawerGroup, setDrawerGroup] = useState<IamGroupOut | null>(null);

  return (
    <section className="space-y-4">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Groups</h1>
          <p className="text-sm text-slate-500">
            Bundle users with shared roles. Roles inherited via group flow into
            every member's effective permission set.
          </p>
        </div>
        <Button onClick={() => setShowCreate(true)}>+ New group</Button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs uppercase text-slate-500">
              <th className="px-3 py-2">Name</th>
              <th className="px-3 py-2">Description</th>
              <th className="px-3 py-2">Active</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {groups.isLoading && (
              <tr><td colSpan={4} className="px-3 py-6 text-center text-slate-500">Loading…</td></tr>
            )}
            {!groups.isLoading && (groups.data ?? []).length === 0 && (
              <tr><td colSpan={4} className="px-3 py-6 text-center text-slate-500">No groups yet.</td></tr>
            )}
            {(groups.data ?? []).map((g) => (
              <tr key={g.id} className="border-b border-slate-100">
                <td className="px-3 py-2 font-medium text-slate-900">{g.name}</td>
                <td className="px-3 py-2 text-slate-600">{g.description ?? "—"}</td>
                <td className="px-3 py-2">
                  {g.is_active ? (
                    <span className="text-emerald-600">●</span>
                  ) : (
                    <span className="text-rose-500">●</span>
                  )}
                </td>
                <td className="px-3 py-2 text-right">
                  <button className="text-xs text-brand-600 hover:underline"
                          onClick={() => setDrawerGroup(g)}>
                    Manage
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {showCreate && <CreateGroupModal onClose={() => setShowCreate(false)} />}
      {drawerGroup && (
        <GroupDrawer group={drawerGroup} onClose={() => setDrawerGroup(null)} />
      )}
    </section>
  );
}


function CreateGroupModal({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const create = useIamCreateGroup();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      await create.mutateAsync({ name, description: description || undefined });
      toast.success(`Created ${name}`);
      onClose();
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <Modal open={true} title="Create group" onClose={onClose}>
      <form onSubmit={onSubmit} className="space-y-3">
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} required />
        </label>
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Description</span>
          <Input value={description} onChange={(e) => setDescription(e.target.value)} />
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


function GroupDrawer({ group, onClose }: { group: IamGroupOut; onClose: () => void }) {
  const toast = useToast();
  const users = useIamUsers();
  const roles = useIamRoles();
  const whoami = useIamWhoami();
  const isPlatform = whoami.data?.is_platform_admin ?? false;
  const assignableRoles = (roles.data ?? []).filter(
    (r) => isPlatform || r.code !== "PLATFORM_SUPER_ADMIN",
  );
  const del = useIamDeleteGroup();
  const addMember = useIamAddGroupMember();
  const assignRole = useIamAssignRoleToGroup();
  const [newMember, setNewMember] = useState("");
  const [newRole, setNewRole] = useState("");

  return (
    <Modal open={true} title={`Manage · ${group.name}`} onClose={onClose}>
      <div className="space-y-4">
        <section>
          <h3 className="mb-2 text-sm font-semibold text-slate-700">Membership</h3>
          <div className="flex items-end gap-2">
            <label className="flex-1 text-xs">
              <span className="mb-1 block text-slate-500">Add user</span>
              <select
                className="w-full rounded border border-slate-300 px-2 py-1.5 text-sm"
                value={newMember}
                onChange={(e) => setNewMember(e.target.value)}
              >
                <option value="">— select —</option>
                {(users.data ?? []).map((u) => (
                  <option key={u.id} value={u.id}>{u.email}</option>
                ))}
              </select>
            </label>
            <Button
              size="sm" disabled={!newMember}
              onClick={async () => {
                try {
                  await addMember.mutateAsync({ group_id: group.id, user_id: newMember });
                  toast.success("Member added");
                  setNewMember("");
                } catch (e: unknown) {
                  toast.error(e instanceof Error ? e.message : String(e));
                }
              }}
            >
              Add
            </Button>
          </div>
        </section>

        <section>
          <h3 className="mb-2 text-sm font-semibold text-slate-700">Roles</h3>
          <div className="flex items-end gap-2">
            <label className="flex-1 text-xs">
              <span className="mb-1 block text-slate-500">Assign role</span>
              <select
                className="w-full rounded border border-slate-300 px-2 py-1.5 text-sm"
                value={newRole}
                onChange={(e) => setNewRole(e.target.value)}
              >
                <option value="">— select —</option>
                {assignableRoles.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.code}{r.is_system ? " · system" : ""}
                  </option>
                ))}
              </select>
            </label>
            <Button
              size="sm" disabled={!newRole}
              onClick={async () => {
                try {
                  await assignRole.mutateAsync({ group_id: group.id, role_id: newRole });
                  toast.success("Role assigned");
                  setNewRole("");
                } catch (e: unknown) {
                  toast.error(e instanceof Error ? e.message : String(e));
                }
              }}
            >
              Assign
            </Button>
          </div>
        </section>

        <section className="border-t border-slate-200 pt-3">
          <Button
            size="sm" variant="outline"
            onClick={async () => {
              if (!confirm(`Delete group "${group.name}"?`)) return;
              try {
                await del.mutateAsync(group.id);
                toast.success("Group deleted");
                onClose();
              } catch (e: unknown) {
                toast.error(e instanceof Error ? e.message : String(e));
              }
            }}
          >
            Delete group
          </Button>
        </section>
      </div>
    </Modal>
  );
}
