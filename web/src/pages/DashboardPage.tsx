/**
 * Phase 3n landing page.
 *
 * Three live tiles fed by ``GET /production/dashboard-summary`` plus
 * a quick-link strip into the modules the user touches most. The
 * tile source is one round-trip; the page polls every 15 s so the
 * "Today's captures" tile keeps creeping up while shop-floor MES
 * activity lands.
 */

import { Link } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { useDashboardSummary } from "@/api/queries";
import { Suite } from "@/features/branding";

interface SuiteTile {
  code: keyof typeof Suite;
  href: string;
  available: boolean;
}

const SUITE_TILES: SuiteTile[] = [
  { code: "PPQ", href: "/production", available: true },
  { code: "MMI", href: "/inventory", available: true },
  { code: "ANC", href: "/finance", available: true },
  { code: "SNM", href: "/sales", available: true },
  { code: "AAI", href: "/analytics", available: true },
  { code: "HRM", href: "#", available: false },
  { code: "AID", href: "/aid/loom-state", available: true },
];

export function DashboardPage() {
  const { t } = useTranslation();
  const { data, isLoading, isError } = useDashboardSummary();
  const fmt = (n: number | undefined) =>
    isLoading ? "…" : isError ? "—" : Number(n ?? 0).toLocaleString();

  return (
    <section className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">{t("nav.dashboard")}</h1>
        <p className="mt-1 text-sm text-slate-500">{t("app.tagline")}</p>
      </header>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <Card
          title="Open MOs"
          value={fmt(data?.open_mos)}
          subtitle={
            data
              ? `${data.draft_mos} draft · ${data.released_mos} released · ${data.in_progress_mos} in process`
              : undefined
          }
          href="/production"
        />
        <Card
          title="Today's captures"
          value={fmt(data?.today_captures)}
          subtitle="Voice / QR / vision events since 00:00 UTC"
          href="/production"
        />
        <Card
          title="Active devices"
          value={fmt(data?.active_devices)}
          subtitle={data ? `${data.enrolled_devices} enrolled in fleet` : undefined}
          href="/devices"
        />
      </div>

      <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <h2 className="text-base font-semibold text-slate-900">Quick links</h2>
        <p className="mt-1 text-xs text-slate-500">Jump into the workflow you need.</p>
        <div className="mt-3 grid grid-cols-2 gap-2 text-sm md:grid-cols-4">
          <QuickLink to="/production" label="Production board" hint="Release MOs · complete ops" />
          <QuickLink to="/planning"  label="Planning"          hint="MRP · PSM · PCM heatmap" />
          <QuickLink to="/quality"   label="Quality"           hint="QC plans · inspections · NCs" />
          <QuickLink to="/analytics" label="Analytics"         hint="OTIF · FPY · margin" />
        </div>
      </section>

      <section>
        <h2 className="text-base font-semibold text-slate-900">V2D suites</h2>
        <p className="mt-1 text-xs text-slate-500">Each tile is a licensed product line under the V2D-ERP umbrella.</p>
        <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {SUITE_TILES.map((tile) => (
            <SuiteTileCard key={tile.code} {...tile} />
          ))}
        </div>
      </section>
    </section>
  );
}

function SuiteTileCard({ code, href, available }: SuiteTile) {
  const { t } = useTranslation();
  const sku = Suite[code];
  const inner = (
    <div
      className={`rounded-lg border p-4 shadow-sm transition-colors ${
        available
          ? "border-slate-200 bg-white hover:border-brand-200 hover:bg-brand-50"
          : "border-dashed border-slate-200 bg-slate-50/50 text-slate-400"
      }`}
    >
      <div className="flex items-center justify-between">
        <span
          className={`rounded px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider ${
            available ? "bg-brand-50 text-brand-700" : "bg-slate-100 text-slate-400"
          }`}
        >
          {sku}
        </span>
        {!available && (
          <span className="text-[10px] uppercase tracking-wider text-slate-400">
            {t("nav.comingSoon")}
          </span>
        )}
      </div>
      <div className="mt-2 text-sm font-semibold">{t(`suites.${code}.short`)}</div>
      <div className="mt-1 text-[11px] leading-snug text-slate-500">{t(`suites.${code}.summary`)}</div>
    </div>
  );
  return available ? (
    <Link to={href} className="block">
      {inner}
    </Link>
  ) : (
    inner
  );
}

function Card({
  title,
  value,
  subtitle,
  href,
}: {
  title: string;
  value: string;
  subtitle?: string;
  href?: string;
}) {
  const inner = (
    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm transition-colors hover:bg-slate-50">
      <div className="text-xs uppercase tracking-wide text-slate-500">{title}</div>
      <div className="mt-2 text-3xl font-semibold tabular-nums text-slate-900">{value}</div>
      {subtitle && <div className="mt-1 text-[11px] text-slate-500">{subtitle}</div>}
    </div>
  );
  return href ? (
    <Link to={href} className="block">
      {inner}
    </Link>
  ) : (
    inner
  );
}

function QuickLink({ to, label, hint }: { to: string; label: string; hint: string }) {
  return (
    <Link
      to={to}
      className="rounded-md border border-slate-200 bg-white px-3 py-2 text-left transition-colors hover:bg-slate-50"
    >
      <div className="text-sm font-medium text-slate-900">{label}</div>
      <div className="text-[11px] text-slate-500">{hint}</div>
    </Link>
  );
}
