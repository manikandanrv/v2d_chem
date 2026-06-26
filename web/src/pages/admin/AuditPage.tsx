/**
 * IAM-4 — Tenant admin: Audit log viewer.
 *
 * Lists every authorisation decision the evaluator wrote in the
 * current tenant's scope, with filters by action, decision type, and
 * principal. Selecting a row opens the decision detail panel showing
 * matched statements and (where present) failed conditions.
 */

import { useMemo, useState } from "react";

import {
  IamAuditOut,
  useIamAudit,
  useIamUsers,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";


const DECISION_VARIANT: Record<string, "active" | "pending" | "revoked"> = {
  Allow: "active",
  ImplicitDeny: "pending",
  ExplicitDeny: "revoked",
  Error: "revoked",
};


export function AuditPage() {
  const [action, setAction] = useState("");
  const [decision, setDecision] = useState("");
  const [principal, setPrincipal] = useState("");
  const [appliedAction, setAppliedAction] = useState("");
  const [appliedDecision, setAppliedDecision] = useState("");
  const [appliedPrincipal, setAppliedPrincipal] = useState("");
  const [detail, setDetail] = useState<IamAuditOut | null>(null);

  const audit = useIamAudit({
    action: appliedAction || undefined,
    decision_type: appliedDecision || undefined,
    principal_id: appliedPrincipal || undefined,
    limit: 200,
  });
  const users = useIamUsers();
  const userMap = useMemo(() => {
    const m = new Map<string, string>();
    for (const u of users.data ?? []) m.set(u.id, u.email);
    return m;
  }, [users.data]);

  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Audit</h1>
        <p className="text-sm text-slate-500">
          Every authorisation decision recorded by the IAM evaluator in this
          tenant. ExplicitDeny + ImplicitDeny rows are worth attention.
        </p>
      </header>

      <div className="flex flex-wrap items-end gap-2 rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
        <label className="text-xs">
          <span className="mb-1 block text-slate-500">Action</span>
          <Input
            value={action} placeholder="finance:invoice.post"
            onChange={(e) => setAction(e.target.value)}
          />
        </label>
        <label className="text-xs">
          <span className="mb-1 block text-slate-500">Decision</span>
          <select
            className="h-9 rounded border border-slate-300 px-2 text-sm"
            value={decision} onChange={(e) => setDecision(e.target.value)}
          >
            <option value="">— any —</option>
            <option value="Allow">Allow</option>
            <option value="ExplicitDeny">ExplicitDeny</option>
            <option value="ImplicitDeny">ImplicitDeny</option>
            <option value="Error">Error</option>
          </select>
        </label>
        <label className="text-xs">
          <span className="mb-1 block text-slate-500">Principal</span>
          <select
            className="h-9 rounded border border-slate-300 px-2 text-sm"
            value={principal} onChange={(e) => setPrincipal(e.target.value)}
          >
            <option value="">— any —</option>
            {(users.data ?? []).map((u) => (
              <option key={u.id} value={u.id}>{u.email}</option>
            ))}
          </select>
        </label>
        <Button
          size="sm"
          onClick={() => {
            setAppliedAction(action);
            setAppliedDecision(decision);
            setAppliedPrincipal(principal);
          }}
        >
          Apply
        </Button>
        <Button
          size="sm" variant="outline"
          onClick={() => {
            setAction("");
            setDecision("");
            setPrincipal("");
            setAppliedAction("");
            setAppliedDecision("");
            setAppliedPrincipal("");
          }}
        >
          Reset
        </Button>
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs uppercase text-slate-500">
              <th className="px-3 py-2">When</th>
              <th className="px-3 py-2">Action</th>
              <th className="px-3 py-2">Resource</th>
              <th className="px-3 py-2">Principal</th>
              <th className="px-3 py-2">Decision</th>
              <th className="px-3 py-2 text-right">ms</th>
            </tr>
          </thead>
          <tbody>
            {(audit.data ?? []).map((row) => (
              <tr
                key={row.id}
                className="cursor-pointer border-b border-slate-100 hover:bg-slate-50"
                onClick={() => setDetail(row)}
              >
                <td className="px-3 py-1.5 text-xs text-slate-500">
                  {new Date(row.created_at).toLocaleTimeString()}
                </td>
                <td className="px-3 py-1.5 font-mono text-xs text-slate-800">{row.action}</td>
                <td className="px-3 py-1.5 font-mono text-xs text-slate-600">
                  {row.resource.length > 56 ? row.resource.slice(0, 56) + "…" : row.resource}
                </td>
                <td className="px-3 py-1.5 text-xs text-slate-600">
                  {row.principal_id ? userMap.get(row.principal_id) ?? row.principal_id.slice(0, 8) : "—"}
                </td>
                <td className="px-3 py-1.5">
                  <Badge variant={DECISION_VARIANT[row.decision_type] ?? "pending"}>
                    {row.decision_type}
                  </Badge>
                </td>
                <td className="px-3 py-1.5 text-right text-xs text-slate-500">{row.latency_ms ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {detail && <DecisionDetail row={detail} onClose={() => setDetail(null)} />}
    </section>
  );
}


function DecisionDetail({ row, onClose }: { row: IamAuditOut; onClose: () => void }) {
  return (
    <Modal open={true} title={`Decision · ${row.decision_type}`} onClose={onClose}>
      <div className="space-y-3 text-sm">
        <div>
          <div className="text-xs text-slate-500">Trace</div>
          <div className="font-mono text-xs text-slate-800">{row.evaluation_trace_id}</div>
        </div>
        <div>
          <div className="text-xs text-slate-500">Action</div>
          <div className="font-mono text-xs">{row.action}</div>
        </div>
        <div>
          <div className="text-xs text-slate-500">Resource</div>
          <div className="font-mono text-xs">{row.resource}</div>
        </div>
        <div>
          <div className="text-xs text-slate-500">Matched statements</div>
          {row.matched_statement_sids.length === 0 && (
            <p className="text-xs text-slate-500">— none —</p>
          )}
          <ul className="space-y-0.5">
            {row.matched_statement_sids.map((sid) => (
              <li key={sid} className="font-mono text-xs">{sid}</li>
            ))}
          </ul>
        </div>
        {row.failed_conditions.length > 0 && (
          <div>
            <div className="text-xs text-slate-500">Failed conditions</div>
            <ul className="space-y-0.5">
              {row.failed_conditions.map((fc, i) => (
                <li key={i} className="text-xs">
                  <span className="font-mono">{fc.sid ?? "<none>"}</span>
                  <span className="text-slate-500"> · {fc.failed.join(", ")}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div>
          <div className="text-xs text-slate-500">Context (raw)</div>
          <pre className="max-h-48 overflow-auto rounded bg-slate-50 px-2 py-2 font-mono text-[11px]">
            {JSON.stringify(row.context_json, null, 2)}
          </pre>
        </div>
      </div>
    </Modal>
  );
}
