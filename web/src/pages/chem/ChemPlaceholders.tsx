/**
 * V2D-CHM — Phase C2/C3 list surfaces (Regulatory, Technical Service, Lab,
 * Chemical Analytics). Thin read views over the backend; richer drawers can
 * be layered on incrementally.
 */

import { useTranslation } from "react-i18next";

import {
  useControlledDocuments,
  useComplaints,
  useComplaintSummary,
  useLabProjects,
  useExperimentRuns,
  useSpecialtyAnalytics,
} from "@/api/chemQueries";

function Th({ children }: { children: React.ReactNode }) {
  return <th className="px-4 py-2 text-left text-xs uppercase text-slate-500">{children}</th>;
}

function Empty({ cols, text }: { cols: number; text: string }) {
  return (
    <tr>
      <td colSpan={cols} className="px-4 py-8 text-center text-slate-400">{text}</td>
    </tr>
  );
}

export function RegulatoryPage() {
  const { t } = useTranslation();
  const docs = useControlledDocuments();
  return (
    <section>
      <h1 className="text-2xl font-semibold text-slate-900">{t("nav.regulatory")}</h1>
      <p className="text-sm text-slate-500">Controlled documents — SDS / TDS / labels / declarations.</p>
      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50"><tr><Th>Code</Th><Th>Type</Th><Th>Title</Th><Th>Status</Th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {docs.data?.map((d) => (
              <tr key={d.id}><td className="px-4 py-2 font-medium">{d.code}</td><td className="px-4 py-2">{d.doc_type}</td><td className="px-4 py-2">{d.title}</td><td className="px-4 py-2">{d.status}</td></tr>
            ))}
            {docs.data?.length === 0 && <Empty cols={4} text="No controlled documents yet." />}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function TechServicePage() {
  const { t } = useTranslation();
  const complaints = useComplaints();
  return (
    <section>
      <h1 className="text-2xl font-semibold text-slate-900">{t("nav.techService")}</h1>
      <p className="text-sm text-slate-500">Customer complaints with lot-genealogy root-cause linkage.</p>
      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50"><tr><Th>Number</Th><Th>Issue</Th><Th>Severity</Th><Th>Status</Th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {complaints.data?.map((c) => (
              <tr key={c.id}><td className="px-4 py-2 font-medium">{c.number}</td><td className="px-4 py-2">{c.issue_type}</td><td className="px-4 py-2">{c.severity}</td><td className="px-4 py-2">{c.status}</td></tr>
            ))}
            {complaints.data?.length === 0 && <Empty cols={4} text="No complaints logged." />}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function LabPage() {
  const { t } = useTranslation();
  const projects = useLabProjects();
  const runs = useExperimentRuns();
  return (
    <section>
      <h1 className="text-2xl font-semibold text-slate-900">{t("nav.lab")}</h1>
      <p className="text-sm text-slate-500">Development projects and experiment runs (the experimentation workbench).</p>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-100 px-4 py-2 text-xs font-semibold uppercase text-slate-500">Projects</div>
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50"><tr><Th>Code</Th><Th>Name</Th><Th>Status</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {projects.data?.map((p) => (
                <tr key={p.id}><td className="px-4 py-2 font-medium">{p.code}</td><td className="px-4 py-2">{p.name}</td><td className="px-4 py-2">{p.status}</td></tr>
              ))}
              {projects.data?.length === 0 && <Empty cols={3} text="No projects." />}
            </tbody>
          </table>
        </div>
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-100 px-4 py-2 text-xs font-semibold uppercase text-slate-500">Experiment runs</div>
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50"><tr><Th>Number</Th><Th>Hypothesis</Th><Th>Status</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {runs.data?.map((r) => (
                <tr key={r.id}><td className="px-4 py-2 font-medium">{r.number}</td><td className="px-4 py-2">{r.hypothesis ?? "—"}</td><td className="px-4 py-2">{r.status}</td></tr>
              ))}
              {runs.data?.length === 0 && <Empty cols={3} text="No experiment runs." />}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

export function ChemAnalyticsPage() {
  const { t } = useTranslation();
  const summary = useComplaintSummary();
  const analytics = useSpecialtyAnalytics();
  const s = summary.data;
  const a = analytics.data;
  const fmt = (v: number | null | undefined, suffix = "") => (v === null || v === undefined ? "—" : `${v}${suffix}`);
  return (
    <section>
      <h1 className="text-2xl font-semibold text-slate-900">{t("nav.chemAnalytics")}</h1>
      <p className="text-sm text-slate-500">Specialty-chemical KPIs — quality, yield, shelf-life and R&D conversion.</p>

      <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Tile label="First-pass QA rate" value={fmt(a?.first_pass_qa.first_pass_rate_pct, "%")} />
        <Tile label="COA turnaround (h)" value={fmt(a?.coa_turnaround.avg_turnaround_hours)} />
        <Tile label="Retest due" value={fmt(a?.retest_exposure.retest_due)} />
        <Tile label="Expired lots" value={fmt(a?.retest_exposure.expired)} />
        <Tile label="Trial → commercial" value={fmt(a?.trial_to_commercial.conversion_pct, "%")} />
        <Tile label="Total complaints" value={s ? String(s.total) : "—"} />
        <Tile label="Open complaints" value={s ? String(s.by_status?.OPEN ?? 0) : "—"} />
        <Tile label="Critical complaints" value={s ? String(s.by_severity?.CRITICAL ?? 0) : "—"} />
      </div>

      <h2 className="mt-8 text-sm font-semibold uppercase text-slate-500">Batch yield by formula family</h2>
      <div className="mt-2 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50"><tr><Th>Family</Th><Th>Batches</Th><Th>Avg yield %</Th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {a?.batch_yield_by_family.map((row) => (
              <tr key={row.family}><td className="px-4 py-2 font-medium">{row.family}</td><td className="px-4 py-2">{row.batches}</td><td className="px-4 py-2">{row.avg_yield_pct}</td></tr>
            ))}
            {(!a || a.batch_yield_by_family.length === 0) && <Empty cols={3} text="No closed batches yet." />}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-xs uppercase text-slate-500">{label}</div>
      <div className="mt-1 text-3xl font-semibold text-slate-900">{value}</div>
    </div>
  );
}
