/**
 * TanStack Router declaration. The shell route guards against
 * unauthenticated access; the login route is its sibling.
 */

import {
  createRootRouteWithContext,
  createRoute,
  createRouter,
  redirect,
  RouterProvider,
} from "@tanstack/react-router";

import { isSessionValid } from "@/api/client";
import { AppShell } from "@/components/AppShell";
import { AuditPage as AdminAuditPage } from "@/pages/admin/AuditPage";
import { GroupsPage } from "@/pages/admin/GroupsPage";
import { PoliciesPage } from "@/pages/admin/PoliciesPage";
import { RolesPage } from "@/pages/admin/RolesPage";
import { UsersPage } from "@/pages/admin/UsersPage";
import { PlatformAuditPage } from "@/pages/platform/AuditPage";
import { TenantDetailPage } from "@/pages/platform/TenantDetailPage";
import { TenantsPage } from "@/pages/platform/TenantsPage";
import { LoomStatePage } from "@/pages/aid/LoomStatePage";
import { FormulationsPage } from "@/pages/chem/FormulationsPage";
import { BatchOrdersPage } from "@/pages/chem/BatchOrdersPage";
import { QaReleasePage } from "@/pages/chem/QaReleasePage";
import { AiInboxPage } from "@/pages/chem/AiInboxPage";
import {
  RegulatoryPage,
  TechServicePage,
  LabPage,
  ChemAnalyticsPage,
} from "@/pages/chem/ChemPlaceholders";
import { AnalyticsPage } from "@/pages/AnalyticsPage";
import { BomsPage } from "@/pages/BomsPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { DevicesPage } from "@/pages/DevicesPage";
import { FinancePage } from "@/pages/FinancePage";
import { InventoryPage } from "@/pages/InventoryPage";
import { LoginPage } from "@/pages/LoginPage";
import { CustomersPage } from "@/pages/sales/CustomersPage";
import { AdjustmentsPage, WastagePage } from "@/pages/inventory/AdjustmentDocSurface";
import { BomExplosionPage } from "@/pages/inventory/BomExplosionPage";
import { GateEntriesPage } from "@/pages/inventory/GateEntriesPage";
import { GoodsReceiptsPage } from "@/pages/inventory/GoodsReceiptsPage";
import { ItemCategoriesPage } from "@/pages/inventory/ItemCategoriesPage";
import { MaterialRequestsPage } from "@/pages/inventory/MaterialRequestsPage";
import { PurchaseOrdersPage } from "@/pages/inventory/PurchaseOrdersPage";
import { ReorderPoliciesPage } from "@/pages/inventory/ReorderPoliciesPage";
import { ReplenishmentPage } from "@/pages/inventory/ReplenishmentPage";
import { ReservationsPage } from "@/pages/inventory/ReservationsPage";
import { ScanPage } from "@/pages/inventory/ScanPage";
import { StockCountsPage } from "@/pages/inventory/StockCountsPage";
import { StockTransfersPage } from "@/pages/inventory/StockTransfersPage";
import { StoreIssuesPage } from "@/pages/inventory/StoreIssuesPage";
import { SuppliersPage } from "@/pages/inventory/SuppliersPage";
import { TraceabilityPage } from "@/pages/inventory/TraceabilityPage";
import { ValuationLayersPage } from "@/pages/inventory/ValuationLayersPage";
import { CompositeUomPage } from "@/pages/inventory/CompositeUomPage";
import { StockReportPage } from "@/pages/inventory/StockReportPage";
import { CostCentresPage } from "@/pages/inventory/CostCentresPage";
import { PlanningPage } from "@/pages/PlanningPage";
import { PlantsPage } from "@/pages/PlantsPage";
import { WarehousesPage } from "@/pages/WarehousesPage";
import { PriceListsPage } from "@/pages/PriceListsPage";
import { ProductionPage } from "@/pages/ProductionPage";
import { ProductsPage } from "@/pages/ProductsPage";
import { QualityPage } from "@/pages/QualityPage";
import { RoutingsPage } from "@/pages/RoutingsPage";
import { SalesPage } from "@/pages/SalesPage";
import { StylesPage } from "@/pages/StylesPage";
import { WorkCentersPage } from "@/pages/WorkCentersPage";

interface AppContext {
  isAuthenticated: () => boolean;
}

const rootRoute = createRootRouteWithContext<AppContext>()({});

const requireAuth = ({ context, location }: { context: AppContext; location: { href: string } }) => {
  if (!context.isAuthenticated()) {
    throw redirect({ to: "/login", search: { redirect: location.href } });
  }
};

const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  component: LoginPage,
});

const shellRoute = createRoute({
  getParentRoute: () => rootRoute,
  id: "_shell",
  beforeLoad: requireAuth,
  component: AppShell,
});

const dashboardRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/",
  component: DashboardPage,
});
const devicesRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/devices",
  component: DevicesPage,
});
const plantsRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/masters/plants",
  component: PlantsPage,
});
const warehousesRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/masters/warehouses",
  component: WarehousesPage,
});
const workCentersRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/masters/work-centers",
  component: WorkCentersPage,
});
const productsRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/masters/products",
  component: ProductsPage,
});
// SNM customer master (was part of /masters/partners until the
// partner split — see ``CustomersPage`` docstring).
const customersRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/sales/customers",
  component: CustomersPage,
});
// MMI supplier master.
const suppliersRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/inventory/suppliers",
  component: SuppliersPage,
});

const itemCategoriesRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/item-categories",
  component: ItemCategoriesPage,
});
const reorderPoliciesRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/reorder-policies",
  component: ReorderPoliciesPage,
});
const stockCountsRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/stock-counts",
  component: StockCountsPage,
});
const compositeUomRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/composite-uom",
  component: CompositeUomPage,
});
const stockReportRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/stock-report",
  component: StockReportPage,
});
const costCentresRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/cost-centres",
  component: CostCentresPage,
});
const adjustmentsRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/adjustments",
  component: AdjustmentsPage,
});
const wastageRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/wastage",
  component: WastagePage,
});
const materialRequestsRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/material-requests",
  component: MaterialRequestsPage,
});
const storeIssuesRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/issues",
  component: StoreIssuesPage,
});
const stockTransfersRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/transfers",
  component: StockTransfersPage,
});
const traceabilityRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/traceability",
  component: TraceabilityPage,
});
const reservationsRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/reservations",
  component: ReservationsPage,
});
const bomExplosionRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/bom-explosion",
  component: BomExplosionPage,
});
const valuationLayersRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/valuation-layers",
  component: ValuationLayersPage,
});
const scanRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/scan",
  component: ScanPage,
});
const purchaseOrdersRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/purchase-orders",
  component: PurchaseOrdersPage,
});
const gateEntriesRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/gate-entries",
  component: GateEntriesPage,
});
const goodsReceiptsRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/goods-receipts",
  component: GoodsReceiptsPage,
});
const replenishmentRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/inventory/replenishment",
  component: ReplenishmentPage,
});
const routingsRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/masters/routings",
  component: RoutingsPage,
});
const bomsRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/masters/boms",
  component: BomsPage,
});
const stylesRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/merchandising/styles",
  component: StylesPage,
});
const productionRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/production",
  component: ProductionPage,
});
const salesRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/sales",
  component: SalesPage,
});
const priceListsRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/sales/price-lists",
  component: PriceListsPage,
});
const planningRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/planning",
  component: PlanningPage,
});
const qualityRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/quality",
  component: QualityPage,
});
const analyticsRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/analytics",
  component: AnalyticsPage,
});
const financeRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/finance",
  component: FinancePage,
});
const inventoryRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/inventory",
  component: InventoryPage,
});
const loomStateRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/aid/loom-state",
  component: LoomStatePage,
});

// V2D-CHM — Specialty Chemicals edition (Goulston).
const chemFormulationsRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/chem/formulations", component: FormulationsPage,
});
const chemBatchOrdersRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/chem/batch-orders", component: BatchOrdersPage,
});
const chemQaReleaseRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/chem/qa-release", component: QaReleasePage,
});
const chemRegulatoryRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/chem/regulatory", component: RegulatoryPage,
});
const chemTechServiceRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/chem/tech-service", component: TechServicePage,
});
const chemLabRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/chem/lab", component: LabPage,
});
const chemAnalyticsRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/chem/analytics", component: ChemAnalyticsPage,
});
const chemAiInboxRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/chem/ai-inbox", component: AiInboxPage,
});

// IAM-4 — Tenant admin pages.
const adminUsersRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/admin/users", component: UsersPage,
});
const adminGroupsRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/admin/groups", component: GroupsPage,
});
const adminRolesRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/admin/roles", component: RolesPage,
});
const adminPoliciesRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/admin/policies", component: PoliciesPage,
});
const adminAuditRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/admin/audit", component: AdminAuditPage,
});
// IAM-5 — Platform admin pages.
const platformTenantsRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/platform/tenants", component: TenantsPage,
});
const platformTenantDetailRoute = createRoute({
  getParentRoute: () => shellRoute,
  path: "/platform/tenants/$tenantId",
  component: TenantDetailPage,
});
const platformAuditRoute = createRoute({
  getParentRoute: () => shellRoute, path: "/platform/audit", component: PlatformAuditPage,
});

const routeTree = rootRoute.addChildren([
  loginRoute,
  shellRoute.addChildren([
    dashboardRoute,
    devicesRoute,
    plantsRoute,
    warehousesRoute,
    workCentersRoute,
    productsRoute,
    customersRoute,
    suppliersRoute,
    itemCategoriesRoute,
    reorderPoliciesRoute,
    stockCountsRoute,
    compositeUomRoute,
    stockReportRoute,
    costCentresRoute,
    adjustmentsRoute,
    wastageRoute,
    materialRequestsRoute,
    storeIssuesRoute,
    stockTransfersRoute,
    reservationsRoute,
    bomExplosionRoute,
    valuationLayersRoute,
    traceabilityRoute,
    replenishmentRoute,
    scanRoute,
    purchaseOrdersRoute,
    gateEntriesRoute,
    goodsReceiptsRoute,
    routingsRoute,
    bomsRoute,
    stylesRoute,
    productionRoute,
    salesRoute,
    priceListsRoute,
    planningRoute,
    qualityRoute,
    analyticsRoute,
    financeRoute,
    inventoryRoute,
    loomStateRoute,
    chemFormulationsRoute,
    chemBatchOrdersRoute,
    chemQaReleaseRoute,
    chemRegulatoryRoute,
    chemTechServiceRoute,
    chemLabRoute,
    chemAnalyticsRoute,
    chemAiInboxRoute,
    adminUsersRoute,
    adminGroupsRoute,
    adminRolesRoute,
    adminPoliciesRoute,
    adminAuditRoute,
    platformTenantsRoute,
    platformTenantDetailRoute,
    platformAuditRoute,
  ]),
]);

export const router = createRouter({
  routeTree,
  context: { isAuthenticated: () => false },
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

export function AppRouter() {
  // Live expiry check (not just token presence) so an expired session is
  // redirected to /login on the next navigation — requireAuth already
  // attaches ?redirect=<attempted url> for the post-login return.
  return <RouterProvider router={router} context={{ isAuthenticated: () => isSessionValid() }} />;
}
