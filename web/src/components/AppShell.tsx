/**
 * Top-level chrome — left sidebar + topbar + main outlet.
 *
 * R1 + UX-refresh (2026-05-11):
 *   - Left sidebar (collapsible to icon-rail).
 *   - Suites are sections with a chevron; sub-items expand inline.
 *   - Brand mark at the sidebar top.
 *   - Topbar above the main content carries the locale picker, tenant
 *     id, and sign-out.
 *   - Routes inside the shell assume the user is authenticated; the
 *     LoginPage renders outside it.
 *
 * State persistence:
 *   - ``v2d.sidebar.collapsed`` — boolean (whole sidebar in icon mode).
 *   - ``v2d.sidebar.expanded`` — JSON list of expanded suite codes.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "@tanstack/react-router";
import {
  BarChart3,
  ChevronLeft,
  ChevronRight,
  Building2,
  Factory,
  FlaskConical,
  KeyRound,
  LayoutDashboard,
  type LucideIcon,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  Scan,
  ShieldAlert,
  ShoppingBag,
  ShieldCheck,
  Users,
  Wallet,
} from "lucide-react";
import { useTranslation } from "react-i18next";

import { useIamWhoami } from "@/api/queries";
import { setUnauthorizedHandler } from "@/api/client";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Suite } from "@/features/branding";
import { LOCALES, setLocale, type Locale } from "@/features/i18n";

interface SuiteNavItem {
  to: string;
  labelKey: string;
}

interface SuiteSection {
  code: keyof typeof Suite;
  icon: LucideIcon;
  items: SuiteNavItem[];
  available: boolean;
}

const SUITE_SECTIONS: SuiteSection[] = [
  {
    code: "PPQ",
    icon: Factory,
    available: true,
    items: [
      { to: "/production", labelKey: "nav.production" },
      { to: "/planning", labelKey: "nav.planning" },
      { to: "/quality", labelKey: "nav.quality" },
      { to: "/masters/boms", labelKey: "nav.boms" },
      { to: "/masters/routings", labelKey: "nav.routings" },
      { to: "/masters/work-centers", labelKey: "nav.workCenters" },
      { to: "/masters/plants", labelKey: "nav.plants" },
      { to: "/masters/warehouses", labelKey: "nav.warehouses" },
      { to: "/masters/products", labelKey: "nav.items" },
    ],
  },
  {
    // V2D-MMI · Stores & Inventory.
    //
    // Per the docs/mmi/02.* spec the user shared, every stores
    // function gets its own sidebar link rather than living behind
    // a single Inventory tab. Some entries route to pages that
    // exist today (Inventory, Suppliers, BOMs); others are stubs
    // until the next phases (MMI-B → MMI-I) ship the workflow.
    code: "MMI",
    icon: Package,
    available: true,
    items: [
      // Masters
      { to: "/inventory", labelKey: "nav.inventory" },
      { to: "/inventory/item-categories", labelKey: "nav.itemCategories" },
      { to: "/inventory/suppliers", labelKey: "nav.suppliers" },
      { to: "/inventory/reorder-policies", labelKey: "nav.reorderPolicies" },
      // Documents / Transactions
      { to: "/inventory/purchase-orders", labelKey: "nav.purchaseOrders" },
      { to: "/inventory/gate-entries", labelKey: "nav.gateEntries" },
      { to: "/inventory/goods-receipts", labelKey: "nav.goodsReceipts" },
      { to: "/inventory/material-requests", labelKey: "nav.materialRequests" },
      { to: "/inventory/issues", labelKey: "nav.storeIssues" },
      { to: "/inventory/transfers", labelKey: "nav.stockTransfers" },
      { to: "/inventory/stock-counts", labelKey: "nav.stockCounts" },
      { to: "/inventory/composite-uom", labelKey: "nav.compositeUom" },
      { to: "/inventory/cost-centres", labelKey: "nav.costCentres" },
      { to: "/inventory/stock-report", labelKey: "nav.stockReport" },
      { to: "/inventory/adjustments", labelKey: "nav.adjustments" },
      { to: "/inventory/wastage", labelKey: "nav.wastage" },
      // Planning & control
      { to: "/inventory/reservations", labelKey: "nav.reservations" },
      { to: "/inventory/bom-explosion", labelKey: "nav.bomExplosion" },
      { to: "/inventory/valuation-layers", labelKey: "nav.valuationLayers" },
      { to: "/inventory/traceability", labelKey: "nav.traceability" },
      { to: "/inventory/replenishment", labelKey: "nav.replenishment" },
      // Mobile / scan
      { to: "/inventory/scan", labelKey: "nav.scan" },
    ],
  },
  {
    code: "ANC",
    icon: Wallet,
    available: true,
    items: [{ to: "/finance", labelKey: "nav.finance" }],
  },
  {
    code: "SNM",
    icon: ShoppingBag,
    available: true,
    items: [
      { to: "/sales", labelKey: "nav.sales" },
      // Customers are SNM: sales orders, pricing, credit, shipments.
      { to: "/sales/customers", labelKey: "nav.customers" },
      { to: "/merchandising/styles", labelKey: "nav.styles" },
      { to: "/sales/price-lists", labelKey: "nav.priceLists" },
    ],
  },
  {
    code: "AAI",
    icon: BarChart3,
    available: true,
    items: [{ to: "/analytics", labelKey: "nav.analytics" }],
  },
  {
    code: "AID",
    icon: ShieldAlert,
    available: true,
    items: [{ to: "/aid/loom-state", labelKey: "nav.loomState" }],
  },
  {
    code: "CHM",
    icon: FlaskConical,
    available: true,
    items: [
      { to: "/chem/formulations", labelKey: "nav.formulations" },
      { to: "/chem/batch-orders", labelKey: "nav.batchOrders" },
      { to: "/chem/qa-release", labelKey: "nav.qaRelease" },
      { to: "/chem/regulatory", labelKey: "nav.regulatory" },
      { to: "/chem/tech-service", labelKey: "nav.techService" },
      { to: "/chem/lab", labelKey: "nav.lab" },
      { to: "/chem/ai-inbox", labelKey: "nav.aiInbox" },
      { to: "/chem/analytics", labelKey: "nav.chemAnalytics" },
    ],
  },
  {
    code: "HRM",
    icon: Users,
    available: false,
    items: [],
  },
];

const STORAGE_COLLAPSED = "v2d.sidebar.collapsed";
const STORAGE_EXPANDED = "v2d.sidebar.expanded";

function _readCollapsed(): boolean {
  try {
    return localStorage.getItem(STORAGE_COLLAPSED) === "1";
  } catch {
    return false;
  }
}

function _readExpanded(): Set<string> {
  try {
    const raw = localStorage.getItem(STORAGE_EXPANDED);
    if (!raw) return new Set(["PPQ"]); // PPQ open by default — most-used
    return new Set(JSON.parse(raw));
  } catch {
    return new Set(["PPQ"]);
  }
}

export function AppShell() {
  const { t, i18n } = useTranslation();
  const { signOut, tenantId } = useAuth();
  // Probe the caller's capability so we can hide nav sections the
  // server would 403 anyway. The IAM evaluator is still the ground
  // truth — this is purely cosmetic to avoid showing dead links.
  const whoami = useIamWhoami();
  const showAdminSection = whoami.data?.is_tenant_admin ?? false;
  const showPlatformSection = whoami.data?.is_platform_admin ?? false;
  const nav = useNavigate();
  const location = useLocation();

  // When an API call reports the session expired, transition smoothly to
  // /login (client-side) remembering where we were, so login can return
  // the user to the page they were on.
  useEffect(() => {
    setUnauthorizedHandler((redirectTo) => {
      signOut();
      void nav({ to: "/login", search: { redirect: redirectTo } });
    });
    return () => setUnauthorizedHandler(null);
  }, [nav, signOut]);

  const [collapsed, setCollapsed] = useState<boolean>(() => _readCollapsed());
  const [expanded, setExpanded] = useState<Set<string>>(() => _readExpanded());

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_COLLAPSED, collapsed ? "1" : "0");
    } catch {
      /* no-op */
    }
  }, [collapsed]);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_EXPANDED, JSON.stringify(Array.from(expanded)));
    } catch {
      /* no-op */
    }
  }, [expanded]);

  // Accordion: keep at most one suite expanded at a time, and on
  // route change auto-expand only the active suite (collapsing any
  // others). The user explicitly asked for "All menus except current
  // menu should contract".
  useEffect(() => {
    const activeSuite = SUITE_SECTIONS.find((s) =>
      s.items.some((it) => location.pathname.startsWith(it.to)),
    );
    if (activeSuite) {
      setExpanded((prev) => (
        prev.size === 1 && prev.has(activeSuite.code)
          ? prev
          : new Set([activeSuite.code])
      ));
    }
    // we intentionally do NOT include `expanded` in deps — we only
    // want this to fire on pathname change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname]);

  const toggleSuite = useCallback((code: string) => {
    // Accordion toggle: clicking an open suite closes it; clicking a
    // closed suite opens just that one (collapsing any other).
    setExpanded((prev) => (prev.has(code) ? new Set() : new Set([code])));
  }, []);

  // Scroll-to-top on every route change. We scroll both the document
  // (most pages) and the main element (in case a future layout pins
  // the page chrome and scrolls inside <main>).
  const mainRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (typeof window !== "undefined") {
      window.scrollTo(0, 0);
    }
    if (mainRef.current) {
      mainRef.current.scrollTop = 0;
    }
  }, [location.pathname]);

  const onSignOut = () => {
    signOut();
    void nav({ to: "/login" });
  };

  const currentPath = location.pathname;
  const sidebarWidth = collapsed ? "w-14" : "w-64";

  return (
    <div className="flex min-h-full">
      <aside
        className={`${sidebarWidth} flex shrink-0 flex-col border-r border-slate-200 bg-white transition-[width] duration-150`}
      >
        {/* Brand mark */}
        <div className="flex items-center justify-between border-b border-slate-100 px-3 py-3">
          <Link to="/" className="flex items-center gap-2 overflow-hidden">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-brand-600 text-xs font-bold text-white shadow-sm">
              V2D
            </div>
            {!collapsed && (
              <span className="truncate text-sm font-semibold tracking-tight text-slate-900">
                {t("app.name")}
              </span>
            )}
          </Link>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
        </div>

        {/* Nav */}
        <nav className="flex-1 overflow-y-auto px-2 py-3 text-sm">
          <TopLevelItem
            to="/"
            icon={LayoutDashboard}
            label={t("nav.dashboard")}
            collapsed={collapsed}
            active={currentPath === "/"}
          />
          <TopLevelItem
            to="/devices"
            icon={Scan}
            label={t("nav.devices")}
            collapsed={collapsed}
            active={currentPath.startsWith("/devices")}
          />

          <div className="mt-3 mb-1 px-2">
            {!collapsed && (
              <div className="text-[10px] uppercase tracking-wider text-slate-400">
                V2D suites
              </div>
            )}
          </div>

          {SUITE_SECTIONS.map((section) => (
            <SuiteSectionItem
              key={section.code}
              section={section}
              collapsed={collapsed}
              expanded={expanded.has(section.code)}
              onToggle={() => toggleSuite(section.code)}
              currentPath={currentPath}
              t={t}
            />
          ))}

          {/* IAM-4/5 — Administration + Platform sections.
              Visibility is gated by ``whoami`` so a tenant-only user
              never sees Platform links (and vice versa). The IAM
              evaluator is still the source of truth — these branches
              just save the user from clicking into a guaranteed 403. */}

          {showAdminSection && (
            <>
              <div className="mt-3 mb-1 px-2">
                {!collapsed && (
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">
                    Administration
                  </div>
                )}
              </div>
              <TopLevelItem
                to="/admin/users" icon={Users} label="Users"
                collapsed={collapsed}
                active={currentPath.startsWith("/admin/users")}
              />
              <TopLevelItem
                to="/admin/groups" icon={ShieldCheck} label="Groups"
                collapsed={collapsed}
                active={currentPath.startsWith("/admin/groups")}
              />
              <TopLevelItem
                to="/admin/roles" icon={KeyRound} label="Roles"
                collapsed={collapsed}
                active={currentPath.startsWith("/admin/roles")}
              />
              <TopLevelItem
                to="/admin/policies" icon={ShieldAlert} label="Policies"
                collapsed={collapsed}
                active={currentPath.startsWith("/admin/policies")}
              />
              <TopLevelItem
                to="/admin/audit" icon={Scan} label="Audit"
                collapsed={collapsed}
                active={currentPath.startsWith("/admin/audit")}
              />
            </>
          )}

          {showPlatformSection && (
            <>
              <div className="mt-3 mb-1 px-2">
                {!collapsed && (
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">
                    Platform
                  </div>
                )}
              </div>
              <TopLevelItem
                to="/platform/tenants" icon={Building2} label="Tenants"
                collapsed={collapsed}
                active={currentPath.startsWith("/platform/tenants")}
              />
              <TopLevelItem
                to="/platform/audit" icon={Scan} label="Global Audit"
                collapsed={collapsed}
                active={currentPath.startsWith("/platform/audit")}
              />
            </>
          )}
        </nav>
      </aside>

      <div className="flex min-h-full flex-1 flex-col">
        {/* Topbar */}
        <header className="flex items-center justify-end gap-3 border-b border-slate-200 bg-white px-6 py-2">
          <select
            className="h-8 rounded-md border border-slate-300 bg-white px-2 text-sm"
            value={i18n.language}
            onChange={(e) => setLocale(e.target.value as Locale)}
          >
            {LOCALES.map((loc) => (
              <option key={loc} value={loc}>
                {loc.toUpperCase()}
              </option>
            ))}
          </select>
          <span className="text-xs text-slate-500">tenant {tenantId?.slice(0, 8)}</span>
          <Button size="sm" variant="outline" onClick={onSignOut}>
            {t("nav.logout")}
          </Button>
        </header>

        <main ref={mainRef} className="flex-1 overflow-x-auto px-6 py-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------

function TopLevelItem({
  to,
  icon: Icon,
  label,
  collapsed,
  active,
}: {
  to: string;
  icon: LucideIcon;
  label: string;
  collapsed: boolean;
  active: boolean;
}) {
  return (
    <Link
      to={to}
      title={collapsed ? label : undefined}
      className={`mb-0.5 flex items-center gap-2 rounded-md px-2 py-1.5 transition-colors ${
        active
          ? "bg-brand-50 font-medium text-brand-700"
          : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
      }`}
    >
      <Icon size={16} className="shrink-0" />
      {!collapsed && <span className="truncate">{label}</span>}
    </Link>
  );
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function SuiteSectionItem({
  section,
  collapsed,
  expanded,
  onToggle,
  currentPath,
  t,
}: {
  section: SuiteSection;
  collapsed: boolean;
  expanded: boolean;
  onToggle: () => void;
  currentPath: string;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  t: any;
}) {
  const { code, icon: Icon, items, available } = section;
  const sku = Suite[code];
  const chip = sku.replace("V2D-", "");
  const anyItemActive = useMemo(
    () => items.some((it) => currentPath.startsWith(it.to)),
    [items, currentPath],
  );

  // In collapsed mode, render an icon-only popover-button that, when
  // clicked, just toggles expansion (which expands the sidebar back).
  if (collapsed) {
    return (
      <button
        type="button"
        onClick={onToggle}
        title={`${sku} · ${t(`suites.${code}.short`)}${available ? "" : ` (${t("nav.comingSoon")})`}`}
        className={`mb-0.5 flex w-full items-center justify-center rounded-md px-2 py-1.5 transition-colors ${
          available
            ? anyItemActive
              ? "bg-brand-50 text-brand-700"
              : "text-slate-500 hover:bg-slate-50 hover:text-slate-900"
            : "cursor-not-allowed text-slate-300"
        }`}
        disabled={!available}
      >
        <Icon size={16} />
      </button>
    );
  }

  return (
    <div className="mb-0.5">
      <button
        type="button"
        onClick={onToggle}
        disabled={!available}
        className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 transition-colors ${
          available
            ? anyItemActive
              ? "bg-brand-50 text-brand-700"
              : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
            : "cursor-not-allowed text-slate-300"
        }`}
      >
        <Icon size={16} className="shrink-0" />
        <span className="flex-1 truncate text-left">{t(`suites.${code}.short`)}</span>
        <span
          className={`rounded px-1 py-0.5 font-mono text-[9px] uppercase tracking-wider ${
            available ? "bg-slate-100 text-slate-500" : "bg-slate-50 text-slate-300"
          }`}
        >
          {chip}
        </span>
        {available ? (
          expanded ? (
            <ChevronLeft size={14} className="rotate-[-90deg] text-slate-400" />
          ) : (
            <ChevronRight size={14} className="text-slate-400" />
          )
        ) : (
          <span className="text-[9px] uppercase tracking-wider text-slate-300">
            {t("nav.comingSoon")}
          </span>
        )}
      </button>

      {available && expanded && (
        <ul className="ml-7 mt-0.5 mb-1 border-l border-slate-100 pl-2">
          {items.map((it) => (
            <li key={it.to}>
              <Link
                to={it.to}
                className={`block rounded px-2 py-1 text-sm transition-colors ${
                  currentPath.startsWith(it.to)
                    ? "bg-brand-50 font-medium text-brand-700"
                    : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                }`}
              >
                {t(it.labelKey)}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
