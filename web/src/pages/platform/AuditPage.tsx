/**
 * IAM-5 — Platform admin: cross-tenant audit viewer.
 *
 * Same shape as the tenant audit page but pulls from
 * ``/platform/audit/decisions`` (no RLS filter) and shows the
 * tenant column so the operator can see which tenant generated
 * each decision.
 */

import { useState } from "react";

import {
  IamAuditOut,
  usePlatformAudit,
  usePlatformTenants,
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


export function PlatformAuditPage() {
  const [tenantFilter, setTenantFilter] = useState("");
  const [actionFilter, setActionFilter] = useState("");
  const [decisionFilter, setDecisionFilter] = useState("");
  type Applied = { tenant_id?: string; action?: string; decision_type?: string };
  const [applied, setApplied] = useState<Applied>({});
  const [detail, setDetail] = useState<IamAuditOut | null>(null);

  const tenants = usePlatformTenants();
  const audit = usePlatformAudit({
    tenant_id: applied.tenant_id || undefined,
    action: applied.action || undefined,
    decision_type: applied.decision_type || undefined,
    limit: 500,
  });
  const tenantMap = new Map((tenants.data ?? []).map((t) => [t.id, t.code]));

  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Global Audit</h1>
        <p className="text-sm text-slate-500">
          Every authorisation decision recorded across every tenant.
          Platform principals only.
        </p>
      </header>

      <div className="flex flex-wrap items-end gap-2 rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
        <label className="text-xs">
          <span className="mb-1 block text-slate-500">Tenant</span>
          <select
            className="h-9 rounded border border-slate-300 px-2 text-sm"
            value={tenantFilter}
            onChange={(e) => setTenantFilter(e.target.value)}
          >
            <option value="">— any —</option>
            {(tenants.data ?? []).map((t) => (
              <option key={t.id} value={t.id}>{t.code}</option>
            ))}
          </select>
        </label>
        <label className="text-xs">
          <span className="mb-1 block text-slate-500">Action</span>
          <Input
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            placeholder="platform:tenant.create"
          />
        </label>
        <label className="text-xs">
          <span className="mb-1 block text-slate-500">Decision</span>
          <select
            className="h-9 rounded border border-slate-300 px-2 text-sm"
            value={decisionFilter}
            onChange={(e) => setDecisionFilter(e.target.value)}
          >
            <option value="">— any —</option>
            <option value="Allow">Allow</option>
            <option value="ExplicitDeny">ExplicitDeny</option>
            <option value="ImplicitDeny">ImplicitDeny</option>
            <option value="Error">Error</option>
          </select>
        </label>
        <Button
          size="sm"
          onClick={() =>
            setApplied({
              tenant_id: tenantFilter,
              action: actionFilter,
              decision_type: decisionFilter,
            })
          }
        >
          Apply
        </Button>
        <Button
          size="sm" variant="outline"
          onClick={() => {
            setTenantFilter("");
            setActionFilter("");
            setDecisionFilter("");
            setApplied({});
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
              <th className="px-3 py-2">Tenant</th>
              <th className="px-3 py-2">Action</th>
              <th className="px-3 py-2">Resource</th>
              <th className="px-3 py-2">Decision</th>
              <th className="px-3 py-2 text-right">ms</th>
            </tr>
          </thead>
          <tbody>
            {audit.isLoading && (
              <tr><td colSpan={6} className="px-3 py-6 text-center text-slate-500">Loading…</td></tr>
            )}
            {audit.isError && (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-center text-rose-600">
                  {(audit.error as Error)?.message ?? "Failed to load audit"}
                </td>
              </tr>
            )}
            {(audit.data ?? []).map((row) => (
              <tr
                key={row.id}
                className="cursor-pointer border-b border-slate-100 hover:bg-slate-50"
                onClick={() => setDetail(row)}
              >
                <td className="px-3 py-1.5 text-xs text-slate-500">
                  {new Date(row.created_at).toLocaleString()}
                </td>
                <td className="px-3 py-1.5 font-mono text-xs">
                  {row.tenant_id ? tenantMap.get(row.tenant_id) ?? row.tenant_id.slice(0, 8) : "—"}
                </td>
                <td className="px-3 py-1.5 font-mono text-xs">{row.action}</td>
                <td className="px-3 py-1.5 font-mono text-xs text-slate-600">
                  {row.resource.length > 50 ? row.resource.slice(0, 50) + "…" : row.resource}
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
          <div className="font-mono text-xs">{row.evaluation_trace_id}</div>
        </div>
        <div>
          <div className="text-xs text-slate-500">Action / Resource</div>
          <div className="font-mono text-xs">{row.action}</div>
          <div className="font-mono text-xs">{row.resource}</div>
        </div>
        <div>
          <div className="text-xs text-slate-500">Matched statements</div>
          <ul className="space-y-0.5">
            {row.matched_statement_sids.map((sid) => (
              <li key={sid} className="font-mono text-xs">{sid}</li>
            ))}
            {row.matched_statement_sids.length === 0 && (
              <li className="text-xs text-slate-500">— none —</li>
            )}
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
