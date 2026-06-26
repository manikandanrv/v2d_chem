/**
 * IAM-4 — Tenant admin: Policies.
 *
 * Lists every policy visible to the tenant (system + custom) with a
 * JSON-editor modal for create + new-version-publish. The editor
 * calls ``/iam/policies/validate`` on each blur to surface parser
 * errors before the user hits Save.
 */

import { useMemo, useState } from "react";

import {
  IamPolicyOut,
  useIamCreatePolicy,
  useIamDeletePolicy,
  useIamPolicies,
  useIamPolicyVersions,
  useIamPublishPolicyVersion,
  useIamValidatePolicy,
} from "@/api/queries";
import { useAuth } from "@/auth/AuthContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


function _starterDoc(tenantId: string): string {
  return JSON.stringify(
    {
      Version: "2026-01-01",
      Statement: [
        {
          Sid: "ExampleAllow",
          Effect: "Allow",
          Action: ["sales:order.read"],
          Resource: `v2d:sales:in-south-1:${tenantId}:order/*`,
        },
      ],
    },
    null, 2,
  );
}


export function PoliciesPage() {
  const policies = useIamPolicies();
  const [showCreate, setShowCreate] = useState(false);
  const [detail, setDetail] = useState<IamPolicyOut | null>(null);

  return (
    <section className="space-y-4">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Policies</h1>
          <p className="text-sm text-slate-500">
            JSON policy documents. System policies are read-only — your custom
            policies extend the standard set.
          </p>
        </div>
        <Button onClick={() => setShowCreate(true)}>+ New policy</Button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs uppercase text-slate-500">
              <th className="px-3 py-2">Name</th>
              <th className="px-3 py-2">Type</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Kind</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {(policies.data ?? []).map((p) => (
              <tr key={p.id} className="border-b border-slate-100">
                <td className="px-3 py-2 font-medium text-slate-900">{p.name}</td>
                <td className="px-3 py-2 text-slate-600">{p.policy_type}</td>
                <td className="px-3 py-2 text-slate-600">{p.status}</td>
                <td className="px-3 py-2">
                  {p.is_system ? (
                    <Badge variant="revoked">system</Badge>
                  ) : (
                    <Badge variant="active">custom</Badge>
                  )}
                </td>
                <td className="px-3 py-2 text-right">
                  <button className="text-xs text-brand-600 hover:underline"
                          onClick={() => setDetail(p)}>
                    Details
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {showCreate && <CreatePolicyModal onClose={() => setShowCreate(false)} />}
      {detail && <PolicyDetail policy={detail} onClose={() => setDetail(null)} />}
    </section>
  );
}


function CreatePolicyModal({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const auth = useAuth();
  const create = useIamCreatePolicy();
  const validate = useIamValidatePolicy();
  const [name, setName] = useState("");
  const [type, setType] = useState<"managed" | "inline" | "boundary">("managed");
  const [text, setText] = useState(() => _starterDoc(auth.tenantId ?? "TENANT_ID"));
  const [validationMsg, setValidationMsg] = useState<string | null>(null);

  async function onBlurValidate() {
    try {
      const doc = JSON.parse(text);
      const res = await validate.mutateAsync({
        document: doc, tenant_id: auth.tenantId ?? undefined,
      });
      setValidationMsg(
        res.valid
          ? `✓ Valid · ${res.statementCount} statement(s)`
          : `✗ ${res.error}`,
      );
    } catch (e: unknown) {
      setValidationMsg(`✗ JSON parse error: ${e instanceof Error ? e.message : e}`);
    }
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      const doc = JSON.parse(text);
      await create.mutateAsync({ name, policy_type: type, document: doc });
      toast.success(`Created policy ${name}`);
      onClose();
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <Modal open={true} title="Create policy" onClose={onClose}>
      <form onSubmit={onSubmit} className="space-y-3">
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} required />
        </label>
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Type</span>
          <select
            className="w-full rounded border border-slate-300 px-2 py-1.5 text-sm"
            value={type}
            onChange={(e) => setType(e.target.value as typeof type)}
          >
            <option value="managed">managed</option>
            <option value="inline">inline</option>
            <option value="boundary">boundary</option>
          </select>
        </label>
        <label className="block text-xs">
          <span className="mb-1 block text-slate-500">Document (JSON)</span>
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            onBlur={onBlurValidate}
            className="h-72 w-full rounded border border-slate-300 bg-slate-50 px-2 py-2 font-mono text-xs"
          />
          {validationMsg && (
            <p className={`mt-1 text-xs ${validationMsg.startsWith("✓") ? "text-emerald-600" : "text-rose-600"}`}>
              {validationMsg}
            </p>
          )}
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


function PolicyDetail({ policy, onClose }: { policy: IamPolicyOut; onClose: () => void }) {
  const toast = useToast();
  const versions = useIamPolicyVersions(policy.id);
  const publish = useIamPublishPolicyVersion(policy.id);
  const del = useIamDeletePolicy();
  const validate = useIamValidatePolicy();
  const auth = useAuth();
  const [text, setText] = useState("");
  const [validationMsg, setValidationMsg] = useState<string | null>(null);

  const currentDoc = useMemo(() => {
    if (!versions.data || versions.data.length === 0) return null;
    return versions.data.find((v) => v.id === policy.current_version_id)
      ?? versions.data[0];
  }, [versions.data, policy.current_version_id]);

  function loadCurrent() {
    if (currentDoc) setText(JSON.stringify(currentDoc.document_json, null, 2));
  }

  async function onBlurValidate() {
    try {
      const doc = JSON.parse(text);
      const res = await validate.mutateAsync({
        document: doc, tenant_id: auth.tenantId ?? undefined,
      });
      setValidationMsg(
        res.valid
          ? `✓ Valid · ${res.statementCount} statement(s)`
          : `✗ ${res.error}`,
      );
    } catch (e: unknown) {
      setValidationMsg(`✗ JSON parse error: ${e instanceof Error ? e.message : e}`);
    }
  }

  async function onPublish() {
    try {
      const doc = JSON.parse(text);
      await publish.mutateAsync({ document: doc });
      toast.success("Published new version");
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <Modal open={true} title={`${policy.name} · ${policy.is_system ? "system" : "custom"}`} onClose={onClose}>
      <div className="space-y-4">
        <section>
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-700">Versions</h3>
            <Button size="sm" variant="outline" onClick={loadCurrent}>
              Load current
            </Button>
          </div>
          <ul className="mt-2 space-y-1">
            {(versions.data ?? []).map((v) => (
              <li key={v.id} className="rounded border border-slate-100 px-2 py-1 text-xs text-slate-600">
                <span className="font-mono">{v.version_label}</span>
                {v.id === policy.current_version_id && (
                  <span className="ml-2 rounded bg-emerald-50 px-1.5 text-[10px] uppercase text-emerald-700">
                    current
                  </span>
                )}
                <span className="ml-2 text-slate-400">
                  {v.published_at ? new Date(v.published_at).toLocaleString() : "draft"}
                </span>
              </li>
            ))}
          </ul>
        </section>

        {!policy.is_system && (
          <section className="border-t border-slate-200 pt-3">
            <h3 className="mb-2 text-sm font-semibold text-slate-700">Publish new version</h3>
            <textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              onBlur={onBlurValidate}
              placeholder="Paste the new JSON document here…"
              className="h-64 w-full rounded border border-slate-300 bg-slate-50 px-2 py-2 font-mono text-xs"
            />
            {validationMsg && (
              <p className={`mt-1 text-xs ${validationMsg.startsWith("✓") ? "text-emerald-600" : "text-rose-600"}`}>
                {validationMsg}
              </p>
            )}
            <div className="mt-2 flex justify-end gap-2">
              <Button size="sm" onClick={onPublish} disabled={!text || publish.isPending}>
                {publish.isPending ? "Publishing…" : "Publish version"}
              </Button>
            </div>
          </section>
        )}

        {!policy.is_system && (
          <section className="border-t border-slate-200 pt-3">
            <Button
              size="sm" variant="outline"
              onClick={async () => {
                if (!confirm(`Delete policy ${policy.name}?`)) return;
                try {
                  await del.mutateAsync(policy.id);
                  toast.success("Policy deleted");
                  onClose();
                } catch (e: unknown) {
                  toast.error(e instanceof Error ? e.message : String(e));
                }
              }}
            >
              Delete policy
            </Button>
          </section>
        )}

        {policy.is_system && (
          <p className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500">
            System policies are platform-owned and cannot be edited or deleted.
          </p>
        )}
      </div>
    </Modal>
  );
}
