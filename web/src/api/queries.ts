/**
 * Phase 3b — TanStack Query hooks for the resources the web console
 * needs in v1. Hand-written for now; the openapi-typescript generator
 * supplies the type definitions in `./types.ts` and these hooks
 * narrow them with the runtime client.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, apiFetch } from "./client";

// ---- Auth ---------------------------------------------------------------

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  tenant_id: string;
  user_id: string;
  // Phase MMI-BIZTYPE — the tenant's selected verticals. Empty =
  // open mode (every domain visible). Persisted so the in-app
  // ?domain= picker can default to the tenant's verticals.
  business_types: string[];
}

export interface LoginRequest {
  tenant_code: string;
  email: string;
  password: string;
}

export function useLogin() {
  return useMutation<TokenResponse, Error, LoginRequest>({
    mutationFn: (body) =>
      apiFetch<TokenResponse>("/auth/token", { method: "POST", body, anonymous: true }),
  });
}

// ---- Devices ------------------------------------------------------------

export type DeviceStatus = "PENDING" | "ACTIVE" | "REVOKED" | "LOST";

export interface DeviceOut {
  id: string;
  code: string;
  name: string;
  device_uuid: string | null;
  assigned_plant_id: string | null;
  assigned_work_center_id: string | null;
  status: DeviceStatus;
  enrollment_expires_at: string | null;
  enrolled_at: string | null;
  last_attestation_at: string | null;
  app_version: string | null;
  os_version: string | null;
  model: string | null;
  preferred_locale: string;
}

export interface DeviceCreateOut extends DeviceOut {
  enrollment_payload: string;
}

export function useDevices() {
  return useQuery<DeviceOut[]>({
    queryKey: ["devices"],
    queryFn: () => apiFetch<DeviceOut[]>("/mes/devices"),
  });
}

export function useCreateDevice() {
  const qc = useQueryClient();
  return useMutation<DeviceCreateOut, Error, {
    code: string;
    name: string;
    assigned_plant_id?: string;
    assigned_work_center_id?: string;
    preferred_locale?: "en" | "ta" | "hi";
  }>({
    mutationFn: (body) => apiFetch<DeviceCreateOut>("/mes/devices", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["devices"] }),
  });
}

export function useRevokeDevice() {
  const qc = useQueryClient();
  return useMutation<DeviceOut, Error, string>({
    mutationFn: (id) => apiFetch<DeviceOut>(`/mes/devices/${id}/revoke`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["devices"] }),
  });
}

export function useRegenerateEnrollment() {
  const qc = useQueryClient();
  return useMutation<DeviceCreateOut, Error, string>({
    mutationFn: (id) =>
      apiFetch<DeviceCreateOut>(`/mes/devices/${id}/regenerate-enrollment`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["devices"] }),
  });
}

// ---- i18n ---------------------------------------------------------------

export interface LocalesPayload {
  default: string;
  supported: string[];
}

export function useLocales() {
  return useQuery<LocalesPayload>({
    queryKey: ["i18n", "locales"],
    queryFn: () => apiFetch<LocalesPayload>("/i18n/locales", { anonymous: true }),
    staleTime: Infinity,
  });
}

export interface ErrorCodes {
  codes: Record<string, string>;
}

export function useErrorCodes() {
  return useQuery<ErrorCodes>({
    queryKey: ["i18n", "error-codes"],
    queryFn: () => apiFetch<ErrorCodes>("/i18n/error-codes", { anonymous: true }),
    staleTime: Infinity,
  });
}

// ---- Master / org -------------------------------------------------------

// ---- Org units ----------------------------------------------------------

export type OrgUnitKind = "COMPANY" | "DIVISION" | "DEPARTMENT" | "COST_CENTER";

export interface OrgUnitOut {
  id: string;
  code: string;
  name: string;
  kind: OrgUnitKind;
  parent_id: string | null;
  is_active: boolean;
}

export function useOrgUnits() {
  return useQuery<OrgUnitOut[]>({
    queryKey: ["org-units"],
    queryFn: () => apiFetch<OrgUnitOut[]>("/base/org-units"),
  });
}

export interface PlantOut {
  id: string;
  code: string;
  name: string;
  org_unit_id: string | null;
  timezone?: string;
  is_active?: boolean;
}

export function usePlants() {
  return useQuery<PlantOut[]>({
    queryKey: ["plants"],
    queryFn: () => apiFetch<PlantOut[]>("/base/plants"),
  });
}

export function useCreatePlant() {
  const qc = useQueryClient();
  return useMutation<PlantOut, Error, { code: string; name: string; org_unit_id?: string; timezone?: string }>({
    mutationFn: (body) => apiFetch<PlantOut>("/base/plants", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["plants"] }),
  });
}

export function useUpdatePlant() {
  const qc = useQueryClient();
  return useMutation<PlantOut, Error, { id: string; patch: Partial<PlantOut> }>({
    mutationFn: ({ id, patch }) => apiFetch<PlantOut>(`/base/plants/${id}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["plants"] }),
  });
}

export function useDeletePlant() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiFetch<void>(`/base/plants/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["plants"] }),
  });
}

export interface WorkCenterOut {
  id: string;
  code: string;
  name: string;
  plant_id: string;
  process_family: string;
  capacity_per_hour?: string | null;
  capacity_uom?: string | null;
  is_active?: boolean;
}

export function useWorkCenters() {
  return useQuery<WorkCenterOut[]>({
    queryKey: ["work-centers"],
    queryFn: () => apiFetch<WorkCenterOut[]>("/base/work-centers"),
  });
}

export function useCreateWorkCenter() {
  const qc = useQueryClient();
  return useMutation<
    WorkCenterOut,
    Error,
    { plant_id: string; code: string; name: string; process_family: string }
  >({
    mutationFn: (body) => apiFetch<WorkCenterOut>("/base/work-centers", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["work-centers"] }),
  });
}

export function useUpdateWorkCenter() {
  const qc = useQueryClient();
  return useMutation<WorkCenterOut, Error, { id: string; patch: Partial<WorkCenterOut> }>({
    mutationFn: ({ id, patch }) =>
      apiFetch<WorkCenterOut>(`/base/work-centers/${id}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["work-centers"] }),
  });
}

export function useDeleteWorkCenter() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiFetch<void>(`/base/work-centers/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["work-centers"] }),
  });
}

export interface UomOut {
  id: string;
  code: string;
  name: string;
  dimension: string;
  is_base: boolean;
}

export function useUoms() {
  return useQuery<UomOut[]>({
    queryKey: ["uoms"],
    queryFn: () => apiFetch<UomOut[]>("/base/uoms"),
  });
}

export function useCreateUom() {
  const qc = useQueryClient();
  return useMutation<UomOut, Error, { code: string; name: string; dimension: string; is_base?: boolean }>({
    mutationFn: (body) => apiFetch<UomOut>("/base/uoms", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["uoms"] }),
  });
}

// ---- Composite / pack UoM conversions (MMI-PACKUOM) ---------------------
// One row means "1 from_uom = factor to_uom" (e.g. 1 BAG = 25 KG).
export interface UomConversionOut {
  id: string;
  from_uom_id: string;
  to_uom_id: string;
  factor: string;
  product_variant_id: string | null;
}

export function useUomConversions() {
  return useQuery<UomConversionOut[]>({
    queryKey: ["uom-conversions"],
    queryFn: () => apiFetch<UomConversionOut[]>("/base/uom-conversions"),
  });
}

export function useCreateUomConversion() {
  const qc = useQueryClient();
  return useMutation<
    UomConversionOut,
    Error,
    { from_uom_id: string; to_uom_id: string; factor: string; product_variant_id?: string | null }
  >({
    mutationFn: (body) =>
      apiFetch<UomConversionOut>("/base/uom-conversions", { method: "POST", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["uom-conversions"] });
      qc.invalidateQueries({ queryKey: ["inventory", "balances", "by-item"] });
    },
  });
}

export function useDeleteUomConversion() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiFetch<void>(`/base/uom-conversions/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["uom-conversions"] });
      qc.invalidateQueries({ queryKey: ["inventory", "balances", "by-item"] });
    },
  });
}

// ---- Cost centres (finance.cost_centre) ---------------------------------
export interface CostCentreOut {
  id: string;
  code: string;
  name: string;
  cost_category_id: string | null;
  parent_cost_centre_id: string | null;
  is_active: boolean;
}
export interface CostCentreIn {
  code: string;
  name: string;
  is_active?: boolean;
}

export function useCostCentres() {
  return useQuery<CostCentreOut[]>({
    queryKey: ["cost-centres"],
    queryFn: () => apiFetch<CostCentreOut[]>("/finance/cost-centres"),
  });
}
export function useCreateCostCentre() {
  const qc = useQueryClient();
  return useMutation<CostCentreOut, ApiError, CostCentreIn>({
    mutationFn: (body) => apiFetch<CostCentreOut>("/finance/cost-centres", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cost-centres"] }),
  });
}
export function useUpdateCostCentre() {
  const qc = useQueryClient();
  return useMutation<CostCentreOut, ApiError, { id: string; body: Partial<CostCentreIn> }>({
    mutationFn: ({ id, body }) =>
      apiFetch<CostCentreOut>(`/finance/cost-centres/${id}`, { method: "PATCH", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cost-centres"] }),
  });
}
export function useDeleteCostCentre() {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (id) => apiFetch<void>(`/finance/cost-centres/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cost-centres"] }),
  });
}

// ---- Products -----------------------------------------------------------

export type ProductType =
  | "RAW" | "YARN" | "FABRIC" | "ACCESSORY" | "CHEMICAL" | "FG" | "GARMENT"
  // Phase MMI-BIZTYPE — fishnet + kitchen verticals.
  | "TWINE" | "NETTING" | "ROPE"
  | "INGREDIENT" | "DISH" | "BEVERAGE";

export type BusinessDomain = "textile" | "fishnet" | "kitchen" | "common";

export interface BusinessTypesCatalog {
  selectable: { code: string; label: string }[];
  domains: BusinessDomain[];
  tenant_business_types: string[];
  open_mode: boolean;
}

export function useBusinessTypes() {
  return useQuery<BusinessTypesCatalog>({
    queryKey: ["master", "business-types"],
    queryFn: () => apiFetch<BusinessTypesCatalog>("/master/business-types"),
  });
}

export interface ProductOut {
  id: string;
  code: string;
  name: string;
  type: ProductType;
  base_uom_id: string;
  // Phase "Items" — classification flags. The same item can be
  // both sellable and consumable (e.g. Twine).
  usable_as_sales: boolean;
  usable_as_raw_material: boolean;
  usable_as_wastage: boolean;
  // Phase MMI-BIZTYPE — links to an item category; its
  // industry_domain is what the ?domain= filter matches.
  category_id?: string | null;
}

export interface ProductsFilter {
  usable_as_sales?: boolean;
  usable_as_raw_material?: boolean;
  usable_as_wastage?: boolean;
  // Phase MMI-BIZTYPE — comma-joined domains (textile,fishnet,…).
  domain?: string;
}

function _productsQuery(filter?: ProductsFilter) {
  const params = new URLSearchParams();
  if (filter?.usable_as_sales !== undefined) params.set("usable_as_sales", String(filter.usable_as_sales));
  if (filter?.usable_as_raw_material !== undefined) params.set("usable_as_raw_material", String(filter.usable_as_raw_material));
  if (filter?.usable_as_wastage !== undefined) params.set("usable_as_wastage", String(filter.usable_as_wastage));
  if (filter?.domain) params.set("domain", filter.domain);
  const qs = params.toString();
  return qs ? `/master/products?${qs}` : "/master/products";
}

export function useProducts(filter?: ProductsFilter) {
  return useQuery<ProductOut[]>({
    queryKey: ["products", filter ?? {}],
    queryFn: () => apiFetch<ProductOut[]>(_productsQuery(filter)),
  });
}

export function useCreateProduct() {
  const qc = useQueryClient();
  return useMutation<
    ProductOut,
    Error,
    {
      code: string;
      name: string;
      type: ProductType;
      base_uom_id: string;
      usable_as_sales?: boolean;
      usable_as_raw_material?: boolean;
      usable_as_wastage?: boolean;
      category_id?: string | null;
    }
  >({
    mutationFn: (body) => apiFetch<ProductOut>("/master/products", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["products"] }),
  });
}

export function useUpdateProduct() {
  const qc = useQueryClient();
  return useMutation<ProductOut, Error, { id: string; patch: Partial<ProductOut> }>({
    mutationFn: ({ id, patch }) =>
      apiFetch<ProductOut>(`/master/products/${id}`, { method: "PATCH", body: patch }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["products"] });
      // A base-unit change cascades to variants + restates stock display.
      qc.invalidateQueries({ queryKey: ["product-variants"] });
      qc.invalidateQueries({ queryKey: ["inventory", "balances", "by-item"] });
    },
  });
}

export function useDeleteProduct() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiFetch<void>(`/master/products/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["products"] }),
  });
}

// ---- Partners (customers, suppliers) -----------------------------------

export interface PartnerOut {
  id: string;
  code: string;
  name: string;
  tax_id: string | null;
  is_active: boolean;
  // Tally-lite Phase 0 — GSTIN + state code (NULL for non-Indian tenants).
  gstin?: string | null;
  state_code?: string | null;
}

export function useCustomers() {
  return useQuery<PartnerOut[]>({
    queryKey: ["partners", "customers"],
    queryFn: () => apiFetch<PartnerOut[]>("/partners/customers"),
  });
}

export function useCreateCustomer() {
  const qc = useQueryClient();
  return useMutation<PartnerOut, Error, { code: string; name: string; tax_id?: string }>({
    mutationFn: (body) => apiFetch<PartnerOut>("/partners/customers", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["partners", "customers"] }),
  });
}

export function useUpdateCustomer() {
  const qc = useQueryClient();
  return useMutation<PartnerOut, Error, { id: string; patch: Partial<PartnerOut> }>({
    mutationFn: ({ id, patch }) =>
      apiFetch<PartnerOut>(`/partners/customers/${id}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["partners", "customers"] }),
  });
}

export function useDeleteCustomer() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiFetch<void>(`/partners/customers/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["partners", "customers"] }),
  });
}

export function useSuppliers() {
  return useQuery<PartnerOut[]>({
    queryKey: ["partners", "suppliers"],
    queryFn: () => apiFetch<PartnerOut[]>("/partners/suppliers"),
  });
}

export function useCreateSupplier() {
  const qc = useQueryClient();
  return useMutation<PartnerOut, Error, { code: string; name: string; tax_id?: string }>({
    mutationFn: (body) => apiFetch<PartnerOut>("/partners/suppliers", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["partners", "suppliers"] }),
  });
}

export function useUpdateSupplier() {
  const qc = useQueryClient();
  return useMutation<PartnerOut, Error, { id: string; patch: Partial<PartnerOut> }>({
    mutationFn: ({ id, patch }) =>
      apiFetch<PartnerOut>(`/partners/suppliers/${id}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["partners", "suppliers"] }),
  });
}

export function useDeleteSupplier() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiFetch<void>(`/partners/suppliers/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["partners", "suppliers"] }),
  });
}

// ---- Planning · PSM (Production Scheduling Management) -----------------

export type PsmScenarioStatus = "DRAFT" | "ACTIVE" | "COMMITTED" | "ARCHIVED";

export interface PsmScenarioOut {
  id: string;
  code: string;
  name: string;
  status: PsmScenarioStatus;
  is_main?: boolean;
  notes?: string | null;
  kpis?: Record<string, string>;
}

export function usePsmScenarios() {
  return useQuery<PsmScenarioOut[]>({
    queryKey: ["psm", "scenarios"],
    queryFn: () => apiFetch<PsmScenarioOut[]>("/planning/psm/scenarios"),
  });
}

export interface PsmMachineOut {
  id: string;
  code: string;
  name: string;
  work_center_id: string;
  eligible_process_families: string[];
  available_minutes_per_day: string;
}

export function usePsmMachines() {
  return useQuery<PsmMachineOut[]>({
    queryKey: ["psm", "machines"],
    queryFn: () => apiFetch<PsmMachineOut[]>("/planning/psm/machines"),
  });
}

export interface PsmJobOut {
  id: string;
  code: string;
  process_family: string;
  required_minutes: string;
  eligible_machine_ids: string[];
  due_date: string | null;
  priority: number;
  status: string;
}

export function usePsmJobs() {
  return useQuery<PsmJobOut[]>({
    queryKey: ["psm", "jobs"],
    queryFn: () => apiFetch<PsmJobOut[]>("/planning/psm/jobs"),
  });
}

export interface PsmAssignmentOut {
  id: string;
  scenario_id: string;
  psm_job_id: string;
  psm_machine_id: string;
  sequence_in_machine: number;
  planned_start: string | null;
  planned_end: string | null;
  changeover_minutes: string;
  is_late: boolean;
  is_locked: boolean;
}

export function usePsmAssignments(scenarioId: string | undefined) {
  return useQuery<PsmAssignmentOut[]>({
    queryKey: ["psm", "assignments", scenarioId],
    queryFn: () =>
      apiFetch<PsmAssignmentOut[]>(`/planning/psm/scenarios/${scenarioId!}/assignments`),
    enabled: Boolean(scenarioId),
    refetchInterval: 15_000,
  });
}

export function usePatchAssignment() {
  const qc = useQueryClient();
  return useMutation<
    PsmAssignmentOut,
    Error,
    {
      id: string;
      patch: { planned_start?: string; psm_machine_id?: string; is_locked?: boolean };
    }
  >({
    mutationFn: ({ id, patch }) =>
      apiFetch<PsmAssignmentOut>(`/planning/psm/assignments/${id}`, {
        method: "PATCH",
        body: patch,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["psm", "assignments"] }),
  });
}

export function useOptimizeHeuristic() {
  const qc = useQueryClient();
  return useMutation<
    { scenario_id: string; assignments_created: number; kpis: Record<string, string> },
    Error,
    string
  >({
    mutationFn: (scenarioId) =>
      apiFetch("/planning/psm/optimize", { method: "POST", body: { scenario_id: scenarioId } }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["psm", "assignments"] });
      void qc.invalidateQueries({ queryKey: ["psm", "scenarios"] });
    },
  });
}

export function useOptimizeCpSat() {
  const qc = useQueryClient();
  return useMutation<
    {
      scenario_id: string;
      assignments_created: number;
      kpis: Record<string, string>;
      solver_status: string;
    },
    Error,
    { scenarioId: string; timeBudgetSeconds?: number }
  >({
    mutationFn: ({ scenarioId, timeBudgetSeconds }) =>
      apiFetch("/planning/psm/optimize-cp-sat", {
        method: "POST",
        body: { scenario_id: scenarioId, time_budget_seconds: timeBudgetSeconds ?? 10 },
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["psm", "assignments"] });
      void qc.invalidateQueries({ queryKey: ["psm", "scenarios"] });
    },
  });
}

export interface PsmNarrateOut {
  scenario_id: string;
  summary: string;
  highlights: string[];
}

export interface PsmCriticalPathStep {
  job_code: string;
  machine_code: string;
  duration_minutes: string;
  slack_minutes: string;
  assignment_id: string | null;
}

export interface PsmCriticalPathOut {
  scenario_id: string;
  makespan_minutes: string;
  path: PsmCriticalPathStep[];
}

export function usePsmCriticalPath(scenarioId: string | undefined) {
  return useQuery<PsmCriticalPathOut>({
    queryKey: ["psm", "critical-path", scenarioId],
    queryFn: () =>
      apiFetch<PsmCriticalPathOut>(`/planning/psm/scenarios/${scenarioId!}/critical-path`),
    enabled: Boolean(scenarioId),
    refetchInterval: 30_000,
  });
}

export interface RouteCriticalPathStepOut {
  production_operation_id: string;
  sequence: number;
  code: string;
  name: string;
  process_family: string | null;
  work_center_id: string | null;
  duration_minutes: string;
  slack_minutes: string;
  qty_planned: string;
  qty_good: string;
  status: string;
  qc_required: boolean;
  // Phase 3l.5 — actuals from prod_op_log. ``actual_minutes`` is null
  // until the op has at least an OP_END (or an in-progress estimate).
  actual_minutes: string | null;
  variance_minutes: string | null;
  is_actual: boolean;
}

export interface PsmLoadByFamilyBucket {
  process_family: string;
  bucket_start: string;
  minutes: string;
}

export interface PsmLoadByFamilyOut {
  scenario_id: string;
  bucket_minutes: number;
  horizon_start: string | null;
  horizon_end: string | null;
  families: string[];
  buckets: PsmLoadByFamilyBucket[];
}

export function usePsmLoadByFamily(scenarioId: string | undefined, bucketMinutes = 60) {
  return useQuery<PsmLoadByFamilyOut>({
    queryKey: ["psm", "load-by-family", scenarioId, bucketMinutes],
    queryFn: () =>
      apiFetch<PsmLoadByFamilyOut>(
        `/planning/psm/scenarios/${scenarioId!}/load-by-family?bucket_minutes=${bucketMinutes}`,
      ),
    enabled: Boolean(scenarioId),
    refetchInterval: 30_000,
  });
}

export interface RouteCriticalPathOut {
  production_order_id: string;
  number: string;
  total_minutes: string;
  planned_start: string | null;
  planned_end: string | null;
  steps: RouteCriticalPathStepOut[];
}

export function useRouteCriticalPath(poId: string | undefined) {
  return useQuery<RouteCriticalPathOut>({
    queryKey: ["production", "route-cp", poId],
    queryFn: () =>
      apiFetch<RouteCriticalPathOut>(`/production/orders/${poId!}/route-critical-path`),
    enabled: Boolean(poId),
  });
}

// ---- Material flow + lot lineage (Phase 3l.4) -------------------------

export interface MaterialFlowNode {
  id: string;
  kind: "input" | "step" | "output";
  label: string;
  sublabel: string | null;
}

export interface MaterialFlowEdge {
  source: string;
  target: string;
  qty: string;
  uom_code: string;
  // Phase 3l.5 adds "recipe" for chemicals/dyes from master.recipe_step.
  kind: "issued" | "planned" | "recipe" | "output" | "transition";
  lot_id: string | null;
}

export interface MaterialFlowOut {
  production_order_id: string;
  number: string;
  nodes: MaterialFlowNode[];
  edges: MaterialFlowEdge[];
}

export function useMaterialFlow(poId: string | undefined) {
  return useQuery<MaterialFlowOut>({
    queryKey: ["production", "material-flow", poId],
    queryFn: () =>
      apiFetch<MaterialFlowOut>(`/production/orders/${poId!}/material-flow`),
    enabled: Boolean(poId),
    refetchInterval: 15_000,
  });
}

export interface TraceabilityNode {
  lot_id: string;
  code: string;
  relation: string | null;
  depth: number;
  // Phase 3l.5 — sum of inventory_balance.qty_primary across every
  // location for this lot. Null when the lot has no balance row.
  qty_on_hand: string | null;
  uom_code: string | null;
}

export interface TraceabilityEdge {
  from_lot_id: string;
  to_lot_id: string;
  relation: string | null;
}

export interface TraceabilityGraph {
  root_lot_id: string;
  direction: "BACKWARD" | "FORWARD";
  nodes: TraceabilityNode[];
  edges: TraceabilityEdge[];
}

export function useTraceability(
  lotId: string | undefined,
  direction: "BACKWARD" | "FORWARD" = "BACKWARD",
) {
  return useQuery<TraceabilityGraph>({
    queryKey: ["inventory", "traceability", lotId, direction],
    queryFn: () =>
      apiFetch<TraceabilityGraph>(
        `/inventory/traceability/${lotId!}?direction=${direction}`,
      ),
    enabled: Boolean(lotId),
  });
}

export function usePsmNarrate(scenarioId: string | undefined) {
  return useQuery<PsmNarrateOut>({
    queryKey: ["psm", "narrate", scenarioId],
    queryFn: () => apiFetch<PsmNarrateOut>(`/planning/psm/scenarios/${scenarioId!}/narrate`),
    enabled: Boolean(scenarioId),
  });
}

// ---- Phase 3g: bulk patch + scenario lifecycle + heatmap drill ---------

export function usePatchAssignmentsBulk() {
  const qc = useQueryClient();
  return useMutation<
    { updated: PsmAssignmentOut[] },
    Error,
    {
      items: Array<{
        id: string;
        planned_start?: string;
        psm_machine_id?: string;
        is_locked?: boolean;
      }>;
    }
  >({
    mutationFn: (body) =>
      apiFetch("/planning/psm/assignments-bulk", { method: "PATCH", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["psm", "assignments"] }),
  });
}

export function useCloneScenario() {
  const qc = useQueryClient();
  return useMutation<
    PsmScenarioOut,
    Error,
    { code: string; name: string; notes?: string }
  >({
    mutationFn: (body) =>
      apiFetch<PsmScenarioOut>("/planning/psm/scenarios/clone-from-main", {
        method: "POST",
        body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["psm", "scenarios"] }),
  });
}

export function useCommitScenario() {
  const qc = useQueryClient();
  return useMutation<
    { scenario_id: string; main_scenario_id: string; assignments_replaced: number },
    Error,
    string
  >({
    mutationFn: (scenarioId) =>
      apiFetch(`/planning/psm/scenarios/${scenarioId}/commit`, { method: "POST" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["psm", "scenarios"] });
      void qc.invalidateQueries({ queryKey: ["psm", "assignments"] });
    },
  });
}

export interface PsmCompareOut {
  scenario_a_id: string;
  scenario_b_id: string;
  a_code?: string | null;
  b_code?: string | null;
  a_kpis: Record<string, string>;
  b_kpis: Record<string, string>;
  deltas: Array<{
    psm_job_id: string;
    job_code: string;
    a_machine_id: string | null;
    a_machine_code: string | null;
    b_machine_id: string | null;
    b_machine_code: string | null;
    a_start: string | null;
    b_start: string | null;
    changed: boolean;
  }>;
}

export function useCompareScenarios() {
  return useMutation<
    PsmCompareOut,
    Error,
    { scenario_a_id: string; scenario_b_id: string }
  >({
    mutationFn: (body) =>
      apiFetch<PsmCompareOut>("/planning/psm/scenarios/compare", { method: "POST", body }),
  });
}

export interface PsmCompareNarrateOut {
  scenario_a_id: string;
  scenario_b_id: string;
  summary: string;
  highlights: string[];
}

export function useCompareNarrate() {
  return useMutation<
    PsmCompareNarrateOut,
    Error,
    { scenario_a_id: string; scenario_b_id: string }
  >({
    mutationFn: (body) =>
      apiFetch<PsmCompareNarrateOut>("/planning/psm/scenarios/compare-narrate", {
        method: "POST",
        body,
      }),
  });
}

export interface HeatmapContributorsOut {
  work_center_id: string;
  period_start: string;
  assignment_ids: string[];
}

export function fetchHeatmapContributors(
  scenarioId: string,
  workCenterId: string,
  periodStart: string,
): Promise<HeatmapContributorsOut> {
  return apiFetch<HeatmapContributorsOut>(
    `/planning/psm/scenarios/${scenarioId}/heatmap-contributors?work_center_id=${workCenterId}&period_start=${periodStart}`,
  );
}

// ---- Planning · PCM (Production Capacity Planning) ---------------------

export interface PcmHeatmapCell {
  period_start: string;
  available_minutes: string;
  committed_minutes: string;
  planned_minutes: string;
  utilization_pct: string;
  overload_minutes: string;
}

export interface PcmHeatmapRow {
  work_center_id: string;
  work_center_code: string;
  plant_id: string | null;
  mode: string;
  cells: PcmHeatmapCell[];
}

export interface PcmHeatmapOut {
  plant_id: string | null;
  days_ahead: number;
  rows: PcmHeatmapRow[];
}

export function usePcmHeatmap(daysAhead = 14) {
  return useQuery<PcmHeatmapOut>({
    queryKey: ["pcm", "heatmap", daysAhead],
    queryFn: () => apiFetch<PcmHeatmapOut>(`/planning/pcm/heatmap?days_ahead=${daysAhead}`),
    refetchInterval: 30_000,
  });
}

// ---- Production ---------------------------------------------------------

export type MoStatus = "DRAFT" | "RELEASED" | "IN_PROCESS" | "COMPLETED" | "CLOSED" | "CANCELLED";
export type OperationStatus = "PENDING" | "IN_PROGRESS" | "COMPLETED" | "BLOCKED";

export interface ProductionOrderOut {
  id: string;
  number: string;
  demand_id: string | null;
  product_variant_id: string;
  qty_planned: string;
  qty_produced: string;
  uom_id: string;
  bom_id: string | null;
  routing_id: string | null;
  plant_id: string | null;
  planned_start: string | null;
  planned_end: string | null;
  status: MoStatus;
}

export interface ProductionOperationOut {
  id: string;
  production_order_id: string;
  routing_operation_id: string | null;
  sequence: number;
  code: string;
  name: string;
  work_center_id: string | null;
  qty_planned: string;
  qty_good: string;
  qty_scrap: string;
  status: OperationStatus;
  qc_required: boolean;
}

const PRODUCTION_REFRESH_MS = 8_000;

/**
 * Production board polls every 8 s. Real-time WebSocket / SSE feed
 * lands in a follow-up phase; polling is good enough for the v1
 * supervisor dashboard and avoids server-side fan-out plumbing today.
 */
export function useProductionOrders() {
  return useQuery<ProductionOrderOut[]>({
    queryKey: ["production", "orders"],
    queryFn: () => apiFetch<ProductionOrderOut[]>("/production/orders"),
    refetchInterval: PRODUCTION_REFRESH_MS,
  });
}

export function useProductionOperations(orderId: string | undefined) {
  return useQuery<ProductionOperationOut[]>({
    queryKey: ["production", "operations", orderId],
    queryFn: () => apiFetch<ProductionOperationOut[]>(`/production/orders/${orderId!}/operations`),
    enabled: Boolean(orderId),
    refetchInterval: PRODUCTION_REFRESH_MS,
  });
}

export function useReleaseOrder() {
  const qc = useQueryClient();
  return useMutation<{ production_order_id: string; status: string }, Error, string>({
    mutationFn: (id) =>
      apiFetch(`/production/orders/${id}/release`, { method: "POST" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["production"] });
    },
  });
}

export interface ProductionOrderCreateIn {
  number: string;
  product_variant_id: string;
  qty_planned: string;
  uom_id: string;
  bom_id?: string;
  routing_id?: string;
  plant_id?: string;
  planned_start?: string;
  planned_end?: string;
  demand_id?: string;
}

export function useCreateOrder() {
  const qc = useQueryClient();
  return useMutation<ProductionOrderOut, Error, ProductionOrderCreateIn>({
    mutationFn: (body) =>
      apiFetch<ProductionOrderOut>("/production/orders", { method: "POST", body }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["production"] });
    },
  });
}

export interface DashboardSummary {
  open_mos: number;
  draft_mos: number;
  released_mos: number;
  in_progress_mos: number;
  today_captures: number;
  active_devices: number;
  enrolled_devices: number;
}

export function useDashboardSummary() {
  return useQuery<DashboardSummary>({
    queryKey: ["production", "dashboard-summary"],
    queryFn: () => apiFetch<DashboardSummary>("/production/dashboard-summary"),
    refetchInterval: 15_000,
  });
}

// ---- Finance · AR sub-ledger (Phase 4b) -----------------------------

export type InvoiceStatus =
  | "DRAFT"
  | "POSTED"
  | "PARTIALLY_PAID"
  | "PAID"
  | "VOIDED"
  | "CANCELLED";

export interface CustomerInvoiceLineIn {
  sequence?: number;
  product_variant_id?: string;
  description?: string;
  qty: string;
  uom_id?: string;
  unit_price: string;
  tax_rate?: string;
}

export interface CustomerInvoiceCreateIn {
  number: string;
  customer_id: string;
  sales_order_id?: string;
  shipment_id?: string;
  plant_id?: string;
  invoice_date?: string;
  due_date?: string;
  payment_terms_days?: number;
  currency?: string;
  notes?: string;
  lines: CustomerInvoiceLineIn[];
}

export interface CustomerInvoiceOut {
  id: string;
  number: string;
  customer_id: string;
  sales_order_id: string | null;
  shipment_id: string | null;
  plant_id: string | null;
  invoice_date: string;
  due_date: string;
  payment_terms_days: number;
  currency: string;
  subtotal: string;
  tax_total: string;
  total: string;
  paid_total: string;
  balance: string;
  status: InvoiceStatus;
  posted_journal_id: string | null;
  notes: string | null;
}

export function useInvoices() {
  return useQuery<CustomerInvoiceOut[]>({
    queryKey: ["finance", "invoices"],
    queryFn: () => apiFetch<CustomerInvoiceOut[]>("/finance/invoices"),
    refetchInterval: 15_000,
  });
}

export function useCreateInvoice() {
  const qc = useQueryClient();
  return useMutation<CustomerInvoiceOut, Error, CustomerInvoiceCreateIn>({
    mutationFn: (body) =>
      apiFetch<CustomerInvoiceOut>("/finance/invoices", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export function usePostInvoice() {
  const qc = useQueryClient();
  return useMutation<CustomerInvoiceOut, Error, string>({
    mutationFn: (id) =>
      apiFetch<CustomerInvoiceOut>(`/finance/invoices/${id}/post`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export interface PaymentApplicationIn {
  invoice_id: string;
  applied_amount: string;
}

export interface CustomerPaymentCreateIn {
  number: string;
  customer_id: string;
  payment_date?: string;
  amount: string;
  currency?: string;
  method?: "BANK" | "NEFT" | "RTGS" | "UPI" | "CARD" | "CHEQUE" | "CASH" | "OTHER";
  bank_gl_account_id?: string;
  reference?: string;
  notes?: string;
  applications?: PaymentApplicationIn[];
}

export interface CustomerPaymentOut {
  id: string;
  number: string;
  customer_id: string;
  payment_date: string;
  amount: string;
  applied_total: string;
  currency: string;
  method: string;
  bank_gl_account_id: string | null;
  reference: string | null;
  status: "DRAFT" | "POSTED" | "VOIDED";
  posted_journal_id: string | null;
  notes: string | null;
}

export function usePayments() {
  return useQuery<CustomerPaymentOut[]>({
    queryKey: ["finance", "payments"],
    queryFn: () => apiFetch<CustomerPaymentOut[]>("/finance/payments"),
    refetchInterval: 15_000,
  });
}

export function useCreatePayment() {
  const qc = useQueryClient();
  return useMutation<CustomerPaymentOut, Error, CustomerPaymentCreateIn>({
    mutationFn: (body) =>
      apiFetch<CustomerPaymentOut>("/finance/payments", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export function usePostPayment() {
  const qc = useQueryClient();
  return useMutation<CustomerPaymentOut, Error, string>({
    mutationFn: (id) =>
      apiFetch<CustomerPaymentOut>(`/finance/payments/${id}/post`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export interface ArAgingRow {
  customer_id: string;
  customer_code: string;
  current: string;
  d1_30: string;
  d31_60: string;
  d61_90: string;
  d90_plus: string;
  total: string;
  invoice_count: number;
}

export interface ArAgingOut {
  as_of: string;
  total_outstanding: string;
  buckets: {
    CURRENT: string;
    D1_30: string;
    D31_60: string;
    D61_90: string;
    D90_PLUS: string;
  };
  rows: ArAgingRow[];
}

export function useArAging() {
  return useQuery<ArAgingOut>({
    queryKey: ["finance", "ar-aging"],
    queryFn: () => apiFetch<ArAgingOut>("/finance/ar-aging"),
    refetchInterval: 30_000,
  });
}

export interface LatePaymentRiskOut {
  customer_id: string;
  score: string;
  mean_days_late: string;
  paid_invoice_count: number;
  overdue_open_count: number;
  explanation: string;
}

export function useLatePaymentRisk(customerId: string | undefined) {
  return useQuery<LatePaymentRiskOut>({
    enabled: Boolean(customerId),
    queryKey: ["finance", "ar-risk", customerId],
    queryFn: () =>
      apiFetch<LatePaymentRiskOut>(`/finance/ar/late-payment-risk/${customerId!}`),
  });
}

// ---- Finance · AP sub-ledger (Phase 4c) -----------------------------

export type VendorInvoiceStatus =
  | "DRAFT"
  | "MATCHED"
  | "ON_HOLD"
  | "POSTED"
  | "PARTIALLY_PAID"
  | "PAID"
  | "VOIDED"
  | "CANCELLED";

export interface VendorInvoiceLineIn {
  sequence?: number;
  po_line_id?: string;
  product_variant_id?: string;
  description?: string;
  qty: string;
  uom_id?: string;
  unit_price: string;
  tax_rate?: string;
}

export interface VendorInvoiceCreateIn {
  number: string;
  supplier_id: string;
  purchase_order_id?: string;
  grn_id?: string;
  plant_id?: string;
  invoice_date?: string;
  due_date?: string;
  payment_terms_days?: number;
  currency?: string;
  notes?: string;
  ocr_source_ref?: string;
  ocr_confidence?: string;
  lines: VendorInvoiceLineIn[];
}

export interface VendorInvoiceOut {
  id: string;
  number: string;
  supplier_id: string;
  purchase_order_id: string | null;
  grn_id: string | null;
  plant_id: string | null;
  invoice_date: string;
  due_date: string;
  payment_terms_days: number;
  currency: string;
  subtotal: string;
  tax_total: string;
  total: string;
  paid_total: string;
  balance: string;
  status: VendorInvoiceStatus;
  match_summary: {
    qty_tol_pct?: string;
    price_tol_pct?: string;
    lines: Array<{
      sequence: number;
      match_status: string;
      discrepancy: Record<string, string>;
    }>;
  };
  posted_journal_id: string | null;
  ocr_source_ref: string | null;
  ocr_confidence: string | null;
  notes: string | null;
}

export function useVendorInvoices() {
  return useQuery<VendorInvoiceOut[]>({
    queryKey: ["finance", "vendor-invoices"],
    queryFn: () => apiFetch<VendorInvoiceOut[]>("/finance/vendor-invoices"),
    refetchInterval: 15_000,
  });
}

export function useCreateVendorInvoice() {
  const qc = useQueryClient();
  return useMutation<VendorInvoiceOut, Error, VendorInvoiceCreateIn>({
    mutationFn: (body) =>
      apiFetch<VendorInvoiceOut>("/finance/vendor-invoices", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export function usePostVendorInvoice() {
  const qc = useQueryClient();
  return useMutation<VendorInvoiceOut, Error, string>({
    mutationFn: (id) =>
      apiFetch<VendorInvoiceOut>(`/finance/vendor-invoices/${id}/post`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export interface VendorPaymentApplicationIn {
  invoice_id: string;
  applied_amount: string;
}

export interface VendorPaymentCreateIn {
  number: string;
  supplier_id: string;
  payment_date?: string;
  amount: string;
  currency?: string;
  method?: "BANK" | "NEFT" | "RTGS" | "UPI" | "CARD" | "CHEQUE" | "CASH" | "OTHER";
  bank_gl_account_id?: string;
  reference?: string;
  notes?: string;
  applications?: VendorPaymentApplicationIn[];
}

export interface VendorPaymentOut {
  id: string;
  number: string;
  supplier_id: string;
  payment_date: string;
  amount: string;
  applied_total: string;
  currency: string;
  method: string;
  bank_gl_account_id: string | null;
  reference: string | null;
  status: "DRAFT" | "POSTED" | "VOIDED";
  posted_journal_id: string | null;
  notes: string | null;
}

export function useVendorPayments() {
  return useQuery<VendorPaymentOut[]>({
    queryKey: ["finance", "vendor-payments"],
    queryFn: () => apiFetch<VendorPaymentOut[]>("/finance/vendor-payments"),
    refetchInterval: 15_000,
  });
}

export function useCreateVendorPayment() {
  const qc = useQueryClient();
  return useMutation<VendorPaymentOut, Error, VendorPaymentCreateIn>({
    mutationFn: (body) =>
      apiFetch<VendorPaymentOut>("/finance/vendor-payments", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export function usePostVendorPayment() {
  const qc = useQueryClient();
  return useMutation<VendorPaymentOut, Error, string>({
    mutationFn: (id) =>
      apiFetch<VendorPaymentOut>(`/finance/vendor-payments/${id}/post`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export interface ApAgingRow {
  supplier_id: string;
  supplier_code: string;
  current: string;
  d1_30: string;
  d31_60: string;
  d61_90: string;
  d90_plus: string;
  total: string;
  invoice_count: number;
}

export interface ApAgingOut {
  as_of: string;
  total_outstanding: string;
  buckets: {
    CURRENT: string;
    D1_30: string;
    D31_60: string;
    D61_90: string;
    D90_PLUS: string;
  };
  rows: ApAgingRow[];
}

export function useApAging() {
  return useQuery<ApAgingOut>({
    queryKey: ["finance", "ap-aging"],
    queryFn: () => apiFetch<ApAgingOut>("/finance/ap-aging"),
    refetchInterval: 30_000,
  });
}

export interface ApDueBucket {
  bucket_start: string;
  bucket_end: string;
  due_amount: string;
  invoice_count: number;
}
export interface ApDueForecastOut {
  horizon_days: number;
  as_of: string;
  total_due: string;
  buckets: ApDueBucket[];
}
export function useApPaymentDue() {
  return useQuery<ApDueForecastOut>({
    queryKey: ["finance", "ap-due"],
    queryFn: () => apiFetch<ApDueForecastOut>("/finance/ap/payment-due-forecast?horizon_days=60"),
    refetchInterval: 60_000,
  });
}

export interface ExtractedInvoiceOut {
  number: string;
  confidence: string;
  extracted_total: string | null;
  lines: Array<{
    sequence: number;
    description?: string;
    qty: string;
    unit_price: string;
    tax_rate: string;
  }>;
}

export function useOcrExtractInvoice() {
  return useMutation<ExtractedInvoiceOut, Error, { raw_text?: string; image_ref?: string; pdf_ref?: string }>({
    mutationFn: (body) =>
      apiFetch<ExtractedInvoiceOut>("/finance/vendor-invoices/extract", {
        method: "POST",
        body,
      }),
  });
}

// ---- Sales (Phase 5a.1) ----------------------------------------------

export type SalesOrderStatus =
  | "DRAFT"
  | "CONFIRMED"
  | "IN_PRODUCTION"
  | "PARTIALLY_SHIPPED"
  | "SHIPPED"
  | "INVOICED"
  | "CLOSED"
  | "CANCELLED";

export interface SalesOrderOut {
  id: string;
  number: string;
  customer_id: string;
  quote_id: string | null;
  plant_id: string | null;
  currency: string;
  requested_delivery: string | null;
  promised_delivery: string | null;
  total_amount: string;
  status: SalesOrderStatus;
  notes: string | null;
}

export interface SalesOrderCreateIn {
  number: string;
  customer_id: string;
  plant_id?: string;
  currency?: string;
  requested_delivery?: string;
  promised_delivery?: string;
  status?: SalesOrderStatus;
  notes?: string;
}

export function useSalesOrders() {
  return useQuery<SalesOrderOut[]>({
    queryKey: ["sales", "orders"],
    queryFn: () => apiFetch<SalesOrderOut[]>("/sales/orders"),
    refetchInterval: 15_000,
  });
}

export function useCreateSalesOrder() {
  const qc = useQueryClient();
  return useMutation<SalesOrderOut, Error, SalesOrderCreateIn>({
    mutationFn: (body) =>
      apiFetch<SalesOrderOut>("/sales/orders", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sales"] }),
  });
}

export interface SalesOrderLineOut {
  id: string;
  sales_order_id: string;
  sequence: number;
  customer_article: string | null;
  product_variant_id: string;
  qty_ordered: string;
  qty_shipped: string;
  uom_id: string;
  unit_price: string;
  line_total: string;
}

export interface SalesOrderLineCreateIn {
  sales_order_id: string;
  sequence: number;
  customer_article?: string;
  product_variant_id?: string;
  qty_ordered: string;
  uom_id: string;
  unit_price: string;
  line_total: string;
}

export function useSalesOrderLines(salesOrderId: string | undefined) {
  return useQuery<SalesOrderLineOut[]>({
    queryKey: ["sales", "lines", salesOrderId],
    enabled: Boolean(salesOrderId),
    // The backend exposes /sales/order-lines as a flat list; the
    // page filters client-side. ~thousands of lines per tenant is
    // fine; once we hit C1 (pagination) this becomes a server-side
    // filter.
    queryFn: async () => {
      const all = await apiFetch<SalesOrderLineOut[]>("/sales/order-lines");
      return all.filter((ln) => ln.sales_order_id === salesOrderId);
    },
  });
}

export function useCreateSalesOrderLine() {
  const qc = useQueryClient();
  return useMutation<SalesOrderLineOut, Error, SalesOrderLineCreateIn>({
    mutationFn: (body) =>
      apiFetch<SalesOrderLineOut>("/sales/order-lines", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sales"] }),
  });
}

export interface ShipmentOut {
  id: string;
  number: string;
  sales_order_id: string;
  customer_id: string;
  dispatch_location_id: string;
  carrier_id: string | null;
  shipped_date: string | null;
  status: "DRAFT" | "PICKED" | "SHIPPED" | "DELIVERED" | "CANCELLED";
  notes: string | null;
}

export function useShipments() {
  return useQuery<ShipmentOut[]>({
    queryKey: ["sales", "shipments"],
    queryFn: () => apiFetch<ShipmentOut[]>("/sales/shipments"),
    refetchInterval: 15_000,
  });
}

export function useShipShipment() {
  const qc = useQueryClient();
  return useMutation<{ shipment_id: string; status: string }, Error, string>({
    mutationFn: (id) =>
      apiFetch(`/sales/shipments/${id}/ship`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sales"] }),
  });
}

// ---- Sales credit (Phase 5a.3) ---------------------------------------

export interface CreditExposureOut {
  customer_id: string;
  customer_code: string;
  credit_limit: string | null;
  open_ar: string;
  open_so: string;
  exposure: string;
  available: string | null;
}

export function useCreditExposure(customerId: string | undefined) {
  return useQuery<CreditExposureOut>({
    queryKey: ["sales", "credit-exposure", customerId],
    enabled: Boolean(customerId),
    queryFn: () =>
      apiFetch<CreditExposureOut>(
        `/sales/customers/${customerId!}/credit-exposure`,
      ),
    refetchInterval: 30_000,
  });
}

export interface ConfirmSalesOrderOut {
  sales_order_id: string;
  status: string;
  so_total: string;
  exposure_before: CreditExposureOut;
  credit_override_used: boolean;
}

export function useConfirmSalesOrder() {
  const qc = useQueryClient();
  return useMutation<
    ConfirmSalesOrderOut,
    Error,
    { id: string; override_credit: boolean }
  >({
    mutationFn: ({ id, override_credit }) =>
      apiFetch<ConfirmSalesOrderOut>(`/sales/orders/${id}/confirm`, {
        method: "POST",
        body: { override_credit },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sales"] }),
  });
}

// ---- Sales pricing (Sprint 3 / 5a.2) ---------------------------------

export interface PriceListOut {
  id: string;
  code: string;
  name: string;
  customer_id: string | null;
  currency: string;
  valid_from: string | null;
  valid_to: string | null;
  is_default: boolean;
  status: "DRAFT" | "ACTIVE" | "ARCHIVED";
  notes: string | null;
}

export interface PriceListCreateIn {
  code: string;
  name: string;
  customer_id?: string;
  currency?: string;
  valid_from?: string;
  valid_to?: string;
  is_default?: boolean;
  status?: "DRAFT" | "ACTIVE" | "ARCHIVED";
  notes?: string;
}

export function usePriceLists() {
  return useQuery<PriceListOut[]>({
    queryKey: ["sales", "price-lists"],
    queryFn: () => apiFetch<PriceListOut[]>("/sales/price-lists"),
  });
}

export function useCreatePriceList() {
  const qc = useQueryClient();
  return useMutation<PriceListOut, Error, PriceListCreateIn>({
    mutationFn: (body) =>
      apiFetch<PriceListOut>("/sales/price-lists", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sales", "price-lists"] }),
  });
}

export interface PriceListEntryOut {
  id: string;
  price_list_id: string;
  product_variant_id: string | null;
  min_qty: string;
  unit_price: string;
  discount_pct: string;
  valid_from: string | null;
  valid_to: string | null;
  notes: string | null;
}

export interface PriceListEntryCreateIn {
  price_list_id: string;
  product_variant_id?: string;
  min_qty?: string;
  unit_price: string;
  discount_pct?: string;
  valid_from?: string;
  valid_to?: string;
  notes?: string;
}

export function usePriceListEntries(priceListId: string | undefined) {
  return useQuery<PriceListEntryOut[]>({
    queryKey: ["sales", "price-list-entries", priceListId],
    enabled: Boolean(priceListId),
    queryFn: async () => {
      const all = await apiFetch<PriceListEntryOut[]>("/sales/price-list-entries");
      return all.filter((e) => e.price_list_id === priceListId);
    },
  });
}

export function useCreatePriceListEntry() {
  const qc = useQueryClient();
  return useMutation<PriceListEntryOut, Error, PriceListEntryCreateIn>({
    mutationFn: (body) =>
      apiFetch<PriceListEntryOut>("/sales/price-list-entries", {
        method: "POST",
        body,
      }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["sales", "price-list-entries"] }),
  });
}

export interface ResolvePriceOut {
  unit_price: string | null;
  discount_pct: string | null;
  effective_unit_price: string | null;
  currency: string | null;
  price_list_id: string | null;
  price_list_code: string | null;
  entry_id: string | null;
  source: "customer_list" | "default_list" | "no_match";
  min_qty_tier: string | null;
}

export function useResolvePrice() {
  return useMutation<
    ResolvePriceOut,
    Error,
    {
      customer_id: string;
      product_variant_id: string;
      qty?: string;
      as_of?: string;
      currency?: string;
    }
  >({
    mutationFn: (body) =>
      apiFetch<ResolvePriceOut>("/sales/resolve-price", {
        method: "POST",
        body,
      }),
  });
}

// ---- BOM (Sprint 2 / B1) ---------------------------------------------

export interface BomOut {
  id: string;
  code: string;
  name: string;
  product_id: string;
  product_variant_id: string | null;
  selector: Record<string, unknown>;
  output_qty: string;
  is_default: boolean;
  is_active: boolean;
}

export interface BomCreateIn {
  code: string;
  name: string;
  product_id: string;
  product_variant_id?: string;
  selector?: Record<string, unknown>;
  output_qty?: string;
  is_default?: boolean;
}

export function useBoms() {
  return useQuery<BomOut[]>({
    queryKey: ["master", "boms"],
    queryFn: () => apiFetch<BomOut[]>("/master/boms"),
  });
}

export function useCreateBom() {
  const qc = useQueryClient();
  return useMutation<BomOut, Error, BomCreateIn>({
    mutationFn: (body) => apiFetch<BomOut>("/master/boms", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["master", "boms"] }),
  });
}

export interface BomLineOut {
  id: string;
  bom_id: string;
  sequence: number;
  component_variant_id: string;
  qty: string;
  uom_id: string;
  scrap_pct: string;
  operation_sequence: number | null;
}

export interface BomLineCreateIn {
  bom_id: string;
  sequence: number;
  component_variant_id: string;
  qty: string;
  uom_id: string;
  scrap_pct?: string;
  operation_sequence?: number;
}

export function useBomLines(bomId: string | undefined) {
  return useQuery<BomLineOut[]>({
    queryKey: ["master", "bom-lines", bomId],
    enabled: Boolean(bomId),
    queryFn: async () => {
      const all = await apiFetch<BomLineOut[]>("/master/bom-lines");
      return all.filter((ln) => ln.bom_id === bomId);
    },
  });
}

export function useCreateBomLine() {
  const qc = useQueryClient();
  return useMutation<BomLineOut, Error, BomLineCreateIn>({
    mutationFn: (body) =>
      apiFetch<BomLineOut>("/master/bom-lines", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["master", "bom-lines"] }),
  });
}

export function useDeleteBomLine() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) =>
      apiFetch(`/master/bom-lines/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["master", "bom-lines"] }),
  });
}

export interface BomExplodeNode {
  bom_id: string;
  code: string;
  name: string;
  product_variant_id: string | null;
  output_qty: string;
  requested_qty: string;
  depth: number;
  lines: Array<{
    sequence: number;
    component_variant_id: string;
    variant_code: string | null;
    variant_name: string | null;
    qty: string;
    qty_extended: string;
    uom_id: string;
    uom_code: string | null;
    scrap_pct: string;
    operation_sequence: number | null;
    sub_bom: BomExplodeNode | null;
  }>;
}

export function useExplodeBom() {
  return useMutation<
    BomExplodeNode,
    Error,
    { bom_id: string; qty?: string; max_depth?: number }
  >({
    mutationFn: ({ bom_id, qty, max_depth }) =>
      apiFetch<BomExplodeNode>(`/master/boms/${bom_id}/explode`, {
        method: "POST",
        body: { qty: qty ?? "1", max_depth: max_depth ?? 6 },
      }),
  });
}

export interface BomWhereUsedRow {
  bom_id: string;
  bom_code: string;
  bom_name: string;
  product_variant_id: string | null;
  parent_variant_code: string | null;
  parent_variant_name: string | null;
  is_default: boolean;
  is_active: boolean;
  line_id: string;
  sequence: number;
  qty: string;
  uom_id: string;
  scrap_pct: string;
  operation_sequence: number | null;
}

export function useBomWhereUsed(componentVariantId: string | undefined) {
  return useQuery<{ component_variant_id: string; row_count: number; rows: BomWhereUsedRow[] }>({
    queryKey: ["master", "bom-where-used", componentVariantId],
    enabled: Boolean(componentVariantId),
    queryFn: () =>
      apiFetch(
        `/master/bom-where-used?component_variant_id=${componentVariantId!}`,
      ),
  });
}

// ---- Style master (Sprint 2 / M1) ------------------------------------

export interface StyleOut {
  id: string;
  style_number: string;
  name: string;
  product_id: string;
  season: string | null;
  brand: string | null;
  garment_type: string | null;
  fabric_type: string | null;
  gender: string | null;
  age_group: string | null;
  fit: string | null;
  collection: string | null;
  customer_id: string | null;
  lifecycle: string;
  notes: string | null;
  planning_strategy_override: string | null;
}

export interface StyleCreateIn {
  style_number: string;
  name: string;
  product_id?: string;
  season?: string;
  brand?: string;
  garment_type?: string;
  fabric_type?: string;
  gender?: string;
  age_group?: string;
  fit?: string;
  collection?: string;
  customer_id?: string;
  lifecycle?: string;
  notes?: string;
  base_uom_code?: string;
  planning_strategy_override?: string;
}

export function useStyles() {
  return useQuery<StyleOut[]>({
    queryKey: ["master", "styles"],
    queryFn: () => apiFetch<StyleOut[]>("/master/styles"),
  });
}

export function useCreateStyle() {
  const qc = useQueryClient();
  return useMutation<StyleOut, Error, StyleCreateIn>({
    mutationFn: (body) => apiFetch<StyleOut>("/master/styles", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["master", "styles"] }),
  });
}

export interface StyleAxisOut {
  id: string;
  style_id: string;
  kind: "COLOR" | "SIZE" | "FIT" | "LENGTH" | "CUSTOM";
  code: string;
  name: string;
  sequence: number;
}

export function useStyleAxes(styleId: string | undefined) {
  return useQuery<StyleAxisOut[]>({
    queryKey: ["master", "style-axes", styleId],
    enabled: Boolean(styleId),
    queryFn: async () => {
      const all = await apiFetch<StyleAxisOut[]>("/master/style-axes");
      return all.filter((a) => a.style_id === styleId);
    },
  });
}

export function useCreateStyleAxis() {
  const qc = useQueryClient();
  return useMutation<
    StyleAxisOut,
    Error,
    {
      style_id: string;
      kind: StyleAxisOut["kind"];
      code: string;
      name: string;
      sequence?: number;
    }
  >({
    mutationFn: (body) =>
      apiFetch<StyleAxisOut>("/master/style-axes", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["master", "style-axes"] }),
  });
}

export interface StyleAxisValueOut {
  id: string;
  style_axis_id: string;
  code: string;
  name: string;
  sequence: number;
  extra: Record<string, unknown>;
}

export function useStyleAxisValues() {
  return useQuery<StyleAxisValueOut[]>({
    queryKey: ["master", "style-axis-values"],
    queryFn: () => apiFetch<StyleAxisValueOut[]>("/master/style-axis-values"),
  });
}

export function useCreateStyleAxisValue() {
  const qc = useQueryClient();
  return useMutation<
    StyleAxisValueOut,
    Error,
    {
      style_axis_id: string;
      code: string;
      name: string;
      sequence?: number;
      extra?: Record<string, unknown>;
    }
  >({
    mutationFn: (body) =>
      apiFetch<StyleAxisValueOut>("/master/style-axis-values", {
        method: "POST",
        body,
      }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["master", "style-axis-values"] }),
  });
}

export interface StyleSkuOut {
  id: string;
  style_id: string;
  product_variant_id: string;
  axis_values: Record<string, string>;
  axis_values_key: string;
}

export function useStyleSkus(styleId: string | undefined) {
  return useQuery<StyleSkuOut[]>({
    queryKey: ["master", "style-skus", styleId],
    enabled: Boolean(styleId),
    queryFn: () => apiFetch<StyleSkuOut[]>(`/master/styles/${styleId!}/skus`),
  });
}

export function useExplodeStyle() {
  const qc = useQueryClient();
  return useMutation<
    { style_id: string; created_variants: number; created_skus: number; sku_ids: string[] },
    Error,
    string
  >({
    mutationFn: (styleId) =>
      apiFetch(`/master/styles/${styleId}/explode`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["master"] }),
  });
}

export interface ConsumptionRuleOut {
  id: string;
  style_id: string;
  component_variant_id: string;
  axis_predicate: Record<string, string>;
  qty_per_garment: string;
  uom_id: string;
  scrap_pct: string;
  notes: string | null;
}

export function useConsumptionRules(styleId: string | undefined) {
  return useQuery<ConsumptionRuleOut[]>({
    queryKey: ["master", "consumption-rules", styleId],
    enabled: Boolean(styleId),
    queryFn: async () => {
      const all = await apiFetch<ConsumptionRuleOut[]>("/master/consumption-rules");
      return all.filter((r) => r.style_id === styleId);
    },
  });
}

export function useGenerateBomFromStyle() {
  const qc = useQueryClient();
  return useMutation<
    { bom_id: string; code: string; line_count: number },
    Error,
    {
      style_id: string;
      axis_values: Record<string, string>;
      code: string;
      name: string;
      is_default?: boolean;
    }
  >({
    mutationFn: ({ style_id, ...body }) =>
      apiFetch(`/master/styles/${style_id}/generate-bom`, {
        method: "POST",
        body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["master"] }),
  });
}

// ---- Finance · GL (Phase 4d) ---------------------------------------

export interface PostingPeriodOut {
  id: string;
  year_month: string;
  status: "OPEN" | "SOFT_CLOSED" | "HARD_CLOSED";
  notes: string | null;
}

export function usePostingPeriods() {
  return useQuery<PostingPeriodOut[]>({
    queryKey: ["finance", "posting-periods"],
    queryFn: () => apiFetch<PostingPeriodOut[]>("/finance/posting-periods"),
    refetchInterval: 60_000,
  });
}

export function useSoftClosePeriod() {
  const qc = useQueryClient();
  return useMutation<PostingPeriodOut, Error, { year_month: string; notes?: string }>({
    mutationFn: (body) =>
      apiFetch<PostingPeriodOut>("/finance/posting-periods/soft-close", {
        method: "POST",
        body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export function useHardClosePeriod() {
  const qc = useQueryClient();
  return useMutation<PostingPeriodOut, Error, { year_month: string; notes?: string }>({
    mutationFn: (body) =>
      apiFetch<PostingPeriodOut>("/finance/posting-periods/hard-close", {
        method: "POST",
        body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export function useReopenPeriod() {
  const qc = useQueryClient();
  return useMutation<PostingPeriodOut, Error, { year_month: string }>({
    mutationFn: (body) =>
      apiFetch<PostingPeriodOut>("/finance/posting-periods/reopen", {
        method: "POST",
        body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export interface TrialBalanceRow {
  gl_account_id: string;
  code: string;
  name: string;
  type: string;
  debit: string;
  credit: string;
  net: string;
}

export interface TrialBalanceOut {
  as_of: string;
  from_date: string | null;
  tag_filters: Record<string, string>;
  rows: TrialBalanceRow[];
  total_debit: string;
  total_credit: string;
  is_balanced: boolean;
}

export function useTrialBalance(body: {
  as_of?: string;
  from_date?: string;
  tag_filters?: Record<string, string>;
}) {
  const key = JSON.stringify(body);
  return useQuery<TrialBalanceOut>({
    queryKey: ["finance", "trial-balance", key],
    queryFn: () =>
      apiFetch<TrialBalanceOut>("/finance/trial-balance", {
        method: "POST",
        body,
      }),
    refetchInterval: 60_000,
  });
}

export interface AllocationRuleOut {
  id: string;
  code: string;
  name: string;
  description: string | null;
  source_account_tag: string;
  source_filter_tags: Record<string, string>;
  target_account_tag: string | null;
  targets: Array<{ tags: Record<string, string>; weight: string }>;
  priority: number;
  status: "DRAFT" | "ACTIVE" | "ARCHIVED";
}

export function useAllocationRules() {
  return useQuery<AllocationRuleOut[]>({
    queryKey: ["finance", "allocation-rules"],
    queryFn: () => apiFetch<AllocationRuleOut[]>("/finance/allocation-rules"),
  });
}

export function useCreateAllocationRule() {
  const qc = useQueryClient();
  return useMutation<
    AllocationRuleOut,
    Error,
    {
      code: string;
      name: string;
      description?: string;
      source_account_tag: string;
      source_filter_tags?: Record<string, string>;
      target_account_tag?: string;
      targets: Array<{ tags?: Record<string, string>; weight: string }>;
      priority?: number;
      status?: "DRAFT" | "ACTIVE" | "ARCHIVED";
    }
  >({
    mutationFn: (body) =>
      apiFetch<AllocationRuleOut>("/finance/allocation-rules", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export interface AllocationRunOut {
  rule_id: string;
  year_month: string;
  source_total: string;
  lines: Array<{
    sequence: number;
    tag: string;
    debit_amount: string;
    credit_amount: string;
    tags: Record<string, string>;
  }>;
  balanced: boolean;
  journal_entry_id: string | null;
  executed: boolean;
  note?: string;
}

export function usePreviewAllocation() {
  return useMutation<AllocationRunOut, Error, { rule_id: string; year_month: string }>({
    mutationFn: ({ rule_id, year_month }) =>
      apiFetch<AllocationRunOut>(`/finance/allocation-rules/${rule_id}/preview`, {
        method: "POST",
        body: { year_month },
      }),
  });
}

export function useRunAllocation() {
  const qc = useQueryClient();
  return useMutation<AllocationRunOut, Error, { rule_id: string; year_month: string }>({
    mutationFn: ({ rule_id, year_month }) =>
      apiFetch<AllocationRunOut>(`/finance/allocation-rules/${rule_id}/run`, {
        method: "POST",
        body: { year_month },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}


export function useCompleteOperation() {
  const qc = useQueryClient();
  return useMutation<
    { production_operation_id: string; status: string; qty_good: string; qty_scrap: string },
    Error,
    { production_operation_id: string; qty_good: string; qty_scrap?: string; note?: string }
  >({
    mutationFn: (body) =>
      apiFetch("/production/operations/complete", { method: "POST", body }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["production"] });
    },
  });
}

// ---- Production · material issues, outputs, subcontract (Phase 3i) ----

export interface ProductVariantOut {
  id: string;
  product_id: string;
  code: string;
  name: string;
  base_uom_id: string;
  pack_uom_id?: string | null;
}

export function useUpdateProductVariant() {
  const qc = useQueryClient();
  return useMutation<ProductVariantOut, Error, { id: string; body: Partial<ProductVariantOut> }>({
    mutationFn: ({ id, body }) =>
      apiFetch<ProductVariantOut>(`/master/product-variants/${id}`, { method: "PATCH", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["product-variants"] });
      qc.invalidateQueries({ queryKey: ["inventory", "balances", "by-item"] });
    },
  });
}

export function useProductVariants() {
  return useQuery<ProductVariantOut[]>({
    queryKey: ["product-variants"],
    queryFn: () => apiFetch<ProductVariantOut[]>("/master/product-variants"),
  });
}

export interface InventoryLocationOut {
  id: string;
  warehouse_id: string;
  parent_id: string | null;
  location_type_id: string | null;
  code: string;
  name: string;
  kind: string;
  is_active: boolean;
}

export function useLocations() {
  return useQuery<InventoryLocationOut[]>({
    queryKey: ["inventory", "locations"],
    queryFn: () => apiFetch<InventoryLocationOut[]>("/inventory/locations"),
  });
}

export interface LocationCreateBody {
  warehouse_id: string;
  code: string;
  name: string;
  kind?: "ZONE" | "AISLE" | "RACK" | "BIN" | "STAGING" | "QC_HOLD" | "DISPATCH";
  parent_id?: string;
  location_type_id?: string;
}

export function useCreateLocation() {
  const qc = useQueryClient();
  return useMutation<InventoryLocationOut, ApiError, LocationCreateBody>({
    mutationFn: (body) =>
      apiFetch<InventoryLocationOut>("/inventory/locations", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inventory", "locations"] }),
  });
}

export interface WarehouseOut {
  id: string;
  plant_id: string;
  code: string;
  name: string;
  kind: string;
  is_active: boolean;
}

export interface WarehouseIn {
  plant_id: string;
  code: string;
  name: string;
  kind?: string;
}

export function useWarehouses() {
  return useQuery<WarehouseOut[]>({
    queryKey: ["base", "warehouses"],
    queryFn: () => apiFetch<WarehouseOut[]>("/base/warehouses"),
  });
}

export function useCreateWarehouse() {
  const qc = useQueryClient();
  return useMutation<WarehouseOut, Error, WarehouseIn>({
    mutationFn: (body) =>
      apiFetch<WarehouseOut>("/base/warehouses", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["base", "warehouses"] }),
  });
}

export function useUpdateWarehouse() {
  const qc = useQueryClient();
  return useMutation<WarehouseOut, Error, { id: string; patch: Partial<WarehouseIn> }>({
    mutationFn: ({ id, patch }) =>
      apiFetch<WarehouseOut>(`/base/warehouses/${id}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["base", "warehouses"] }),
  });
}

export function useDeleteWarehouse() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiFetch<void>(`/base/warehouses/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["base", "warehouses"] }),
  });
}

export interface LotOut {
  id: string;
  code: string;
  product_variant_id: string;
  supplier_id: string | null;
  supplier_batch: string | null;
  shade: string | null;
  is_quarantined: boolean;
  attributes: Record<string, unknown>;
  // LS5 — derived on the backend from attributes.loom_state_grade
  loom_state_grade: "A" | "B" | "C" | "REJECT" | null;
}

export function useLots() {
  return useQuery<LotOut[]>({
    queryKey: ["inventory", "lots"],
    queryFn: () => apiFetch<LotOut[]>("/inventory/lots"),
  });
}

export interface LotCreateBody {
  code: string;
  product_variant_id: string;
  supplier_id?: string;
  supplier_batch?: string;
  shade?: string;
  is_quarantined?: boolean;
}

export function useCreateLot() {
  const qc = useQueryClient();
  return useMutation<LotOut, ApiError, LotCreateBody>({
    mutationFn: (body) =>
      apiFetch<LotOut>("/inventory/lots", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inventory", "lots"] }),
  });
}

export interface InventoryBalanceOut {
  id: string;
  product_variant_id: string;
  lot_id: string | null;
  location_id: string;
  qty_primary: string;
  qty_weight_kg: string;
  qty_length_m: string;
  qty_pieces: string;
  // Phase MMI-E — derived fields. ``reserved_qty`` is the
  // outstanding reservation hold at the key; ``available_qty``
  // = ``qty_primary - reserved_qty``. Both default to "0".
  reserved_qty?: string;
  available_qty?: string;
}

export function useBalances() {
  return useQuery<InventoryBalanceOut[]>({
    queryKey: ["inventory", "balances"],
    queryFn: () => apiFetch<InventoryBalanceOut[]>("/inventory/balances"),
    refetchInterval: 30_000,
  });
}

// Phase MMI — balances consolidated to ONE row per (item, location),
// summed across lots, with a FIFO-ordered per-lot breakup (oldest
// first — the order an issue consumes them). Enriched with codes.
export interface InventoryLotBalanceOut {
  lot_id: string | null;
  lot_code: string | null;
  qty_primary: string;
  reserved_qty: string;
  available_qty: string;
}

export interface InventoryBalanceByItemOut {
  product_variant_id: string;
  variant_code: string | null;
  variant_name: string | null;
  uom_code: string | null;
  location_id: string;
  location_code: string | null;
  location_name: string | null;
  warehouse_code: string | null;
  qty_primary: string;
  reserved_qty: string;
  available_qty: string;
  // MMI-PACKUOM — composite decomposition (null when the item has no
  // pack UoM): qty_primary = pack_count packs + loose_qty base units.
  pack_uom_code: string | null;
  pack_factor: string | null;
  pack_count: number | null;
  loose_qty: string | null;
  loose_uom_code: string | null;
  simple_qty: string | null; // on-hand expressed entirely in the simple unit
  lots: InventoryLotBalanceOut[];
}

export function useBalancesByItem() {
  return useQuery<InventoryBalanceByItemOut[]>({
    queryKey: ["inventory", "balances", "by-item"],
    queryFn: () => apiFetch<InventoryBalanceByItemOut[]>("/inventory/balances/by-item"),
    refetchInterval: 30_000,
  });
}

// ---- Daily stock report (movements + opening/closing balances) ----------
export interface DailyStockBalanceRow {
  variant_code: string;
  item_name: string | null;
  uom_code: string | null;
  opening: string;
  receipts: string;
  issues: string;
  adjustments: string;
  closing: string;
}
export interface DailyStockMovementRow {
  time: string | null;
  kind: string;
  variant_code: string | null;
  item_name: string | null;
  qty: string;
  uom_code: string | null;
  location_code: string | null;
  counterparty_code: string | null;
  cost_centre: string | null;
  reference: string | null;
  by: string | null;
}
export interface DailyStockReport {
  date: string;
  tz: string;
  summary: { items: number; movements: number; total_receipts: string; total_issues: string };
  balances: DailyStockBalanceRow[];
  movements: DailyStockMovementRow[];
}

export function useDailyStockReport(date: string) {
  return useQuery<DailyStockReport>({
    queryKey: ["inventory", "daily-stock", date],
    queryFn: () => apiFetch<DailyStockReport>(`/inventory/reports/daily-stock?date=${date}`),
  });
}

/** Fetch the report .xlsx (with auth) and trigger a browser download. */
export async function downloadStockReportXlsx(date: string): Promise<void> {
  const base =
    (import.meta as unknown as { env: { VITE_API_BASE?: string } }).env.VITE_API_BASE ?? "/api/v1";
  const session = sessionStorage.getItem("v2d.session_token");
  const headers: Record<string, string> = {};
  if (session) headers["Authorization"] = `Bearer ${session}`;
  const res = await fetch(`${base}/inventory/reports/daily-stock.xlsx?date=${date}`, { headers });
  if (!res.ok) {
    let code = "unknown.error";
    let message = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: { error_code?: string; message?: string } };
      if (body.detail?.error_code) code = body.detail.error_code;
      if (body.detail?.message) message = body.detail.message;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, code, message);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `stock-report-${date}.xlsx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export type InventoryMovementKind =
  | "RECEIPT"
  | "ISSUE"
  | "TRANSFER"
  | "ADJUST"
  | "PRODUCE"
  | "CONSUME"
  | "PACK"
  | "UNPACK";

export interface PostMovementIn {
  kind: InventoryMovementKind;
  product_variant_id: string;
  lot_id?: string;
  location_id: string;
  counterparty_location_id?: string;
  qty_primary: string;
  primary_uom_id: string;
  qty_weight_kg?: string;
  qty_length_m?: string;
  qty_pieces?: string;
  reference_type?: string;
  reference_id?: string;
  note?: string;
}

export interface PostMovementOut {
  txn_id: string;
  balance_id: string | null;
}

export function usePostMovement() {
  const qc = useQueryClient();
  return useMutation<PostMovementOut, Error, PostMovementIn>({
    mutationFn: (body) =>
      apiFetch<PostMovementOut>("/inventory/movements", { method: "POST", body }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["inventory"] });
    },
  });
}

export interface IssueMaterialOut {
  id: string;
  production_order_id: string;
  production_operation_id: string | null;
  product_variant_id: string;
  lot_id: string | null;
  location_id: string;
  qty_primary: string;
  primary_uom_id: string;
  qty_weight_kg: string | null;
  qty_length_m: string | null;
  inventory_txn_id: string | null;
}

export function useMaterialIssues() {
  return useQuery<IssueMaterialOut[]>({
    queryKey: ["production", "material-issues"],
    queryFn: () => apiFetch<IssueMaterialOut[]>("/production/material-issues"),
    refetchInterval: 15_000,
  });
}

export function useIssueMaterial() {
  const qc = useQueryClient();
  return useMutation<
    IssueMaterialOut,
    Error,
    {
      production_order_id: string;
      production_operation_id?: string;
      product_variant_id: string;
      lot_id?: string;
      location_id: string;
      qty_primary: string;
      primary_uom_id: string;
    }
  >({
    mutationFn: (body) =>
      apiFetch("/production/material-issues", { method: "POST", body }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["production", "material-issues"] });
      void qc.invalidateQueries({ queryKey: ["production"] });
    },
  });
}

export interface DeclareOutputOut {
  id: string;
  production_order_id: string;
  production_operation_id: string | null;
  product_variant_id: string;
  lot_id: string;
  location_id: string;
  qty_primary: string;
  inventory_txn_id: string | null;
}

export function useOutputs() {
  return useQuery<DeclareOutputOut[]>({
    queryKey: ["production", "outputs"],
    queryFn: () => apiFetch<DeclareOutputOut[]>("/production/outputs"),
    refetchInterval: 15_000,
  });
}

export function useDeclareOutput() {
  const qc = useQueryClient();
  return useMutation<
    DeclareOutputOut,
    Error,
    {
      production_order_id: string;
      production_operation_id?: string;
      product_variant_id: string;
      location_id: string;
      qty_primary: string;
      primary_uom_id: string;
      output_lot_code?: string;
      lot_id?: string;
    }
  >({
    mutationFn: (body) =>
      apiFetch("/production/outputs", { method: "POST", body }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["production", "outputs"] });
      void qc.invalidateQueries({ queryKey: ["production"] });
    },
  });
}

// Subcontract -------------------------------------------------------------

export type SubcontractStatus =
  | "PLANNED"
  | "DISPATCHED"
  | "RETURNED"
  | "CLOSED"
  | "CANCELLED";

export interface SubcontractJobOut {
  id: string;
  number: string;
  production_order_id: string;
  production_operation_id: string | null;
  supplier_id: string;
  dispatch_qty: string;
  return_qty: string;
  status: SubcontractStatus;
  notes: string | null;
  product_variant_id: string | null;
  lot_id: string | null;
  primary_uom_id: string | null;
  dispatch_location_id: string | null;
  subcontract_location_id: string | null;
}

export function useSubcontractJobs() {
  return useQuery<SubcontractJobOut[]>({
    queryKey: ["production", "subcontract"],
    queryFn: () => apiFetch<SubcontractJobOut[]>("/production/subcontract-jobs"),
    refetchInterval: 15_000,
  });
}

export function useCreateSubcontractJob() {
  const qc = useQueryClient();
  return useMutation<
    SubcontractJobOut,
    Error,
    {
      number: string;
      production_order_id: string;
      production_operation_id?: string;
      supplier_id: string;
      dispatch_qty: string;
      notes?: string;
      product_variant_id?: string;
      primary_uom_id?: string;
      dispatch_location_id?: string;
      subcontract_location_id?: string;
    }
  >({
    mutationFn: (body) =>
      apiFetch("/production/subcontract-jobs", { method: "POST", body }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["production", "subcontract"] }),
  });
}

export function useDispatchSubcontract() {
  const qc = useQueryClient();
  return useMutation<
    { subcontract_id: string; status: string; txn_id: string },
    Error,
    string
  >({
    mutationFn: (id) =>
      apiFetch(`/production/subcontract-jobs/${id}/dispatch`, { method: "POST" }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["production", "subcontract"] }),
  });
}

// ---- Routings (Phase 3l.1) ---------------------------------------------

export interface RoutingOut {
  id: string;
  code: string;
  name: string;
  product_id: string;
  product_variant_id: string | null;
  is_default: boolean;
}

export function useRoutings() {
  return useQuery<RoutingOut[]>({
    queryKey: ["routings"],
    queryFn: () => apiFetch<RoutingOut[]>("/master/routings"),
  });
}

export interface RoutingOperationOut {
  id: string;
  routing_id: string;
  sequence: number;
  code: string;
  name: string;
  work_center_id: string | null;
  process_family: string;
  setup_minutes: string;
  run_minutes_per_uom: string;
  qc_required: boolean;
}

export function useRoutingOperations(routingId: string | undefined) {
  return useQuery<RoutingOperationOut[]>({
    queryKey: ["routing-operations", routingId],
    queryFn: () =>
      apiFetch<RoutingOperationOut[]>(`/master/routings/${routingId!}/operations`),
    enabled: Boolean(routingId),
  });
}

export function useCreateRoutingOperation() {
  const qc = useQueryClient();
  return useMutation<
    RoutingOperationOut,
    Error,
    {
      routing_id: string;
      sequence: number;
      code: string;
      name: string;
      work_center_id?: string;
      process_family: string;
      setup_minutes?: string;
      run_minutes_per_uom?: string;
      qc_required?: boolean;
    }
  >({
    mutationFn: (body) =>
      apiFetch<RoutingOperationOut>("/master/routing-operations", { method: "POST", body }),
    onSuccess: (_, vars) =>
      qc.invalidateQueries({ queryKey: ["routing-operations", vars.routing_id] }),
  });
}

export function useUpdateRoutingOperation() {
  const qc = useQueryClient();
  return useMutation<
    RoutingOperationOut,
    Error,
    { id: string; routingId: string; patch: Partial<RoutingOperationOut> }
  >({
    mutationFn: ({ id, patch }) =>
      apiFetch<RoutingOperationOut>(`/master/routing-operations/${id}`, {
        method: "PATCH",
        body: patch,
      }),
    onSuccess: (_, vars) =>
      qc.invalidateQueries({ queryKey: ["routing-operations", vars.routingId] }),
  });
}

export function useDeleteRoutingOperation() {
  const qc = useQueryClient();
  return useMutation<void, Error, { id: string; routingId: string }>({
    mutationFn: ({ id }) =>
      apiFetch<void>(`/master/routing-operations/${id}`, { method: "DELETE" }),
    onSuccess: (_, vars) =>
      qc.invalidateQueries({ queryKey: ["routing-operations", vars.routingId] }),
  });
}

export interface RoutingTemplateOut {
  id: string;
  code: string;
  name: string;
  garment_type: string | null;
  notes: string | null;
  is_active: boolean;
}

export function useRoutingTemplates() {
  return useQuery<RoutingTemplateOut[]>({
    queryKey: ["routing-templates"],
    queryFn: () => apiFetch<RoutingTemplateOut[]>("/master/routing-templates"),
  });
}

export interface RoutingTemplateStepOut {
  id: string;
  routing_template_id: string;
  sequence: number;
  code: string;
  name: string;
  process_family: string;
  default_setup_minutes: string;
  default_run_minutes_per_uom: string;
  qc_required: boolean;
  notes: string | null;
}

export function useRoutingTemplateSteps(templateId: string | undefined) {
  return useQuery<RoutingTemplateStepOut[]>({
    queryKey: ["routing-template-steps", templateId],
    queryFn: () =>
      apiFetch<RoutingTemplateStepOut[]>(
        `/master/routing-templates/${templateId!}/steps`,
      ),
    enabled: Boolean(templateId),
  });
}

export function useCloneRoutingFromTemplate() {
  const qc = useQueryClient();
  return useMutation<
    {
      routing_id: string;
      routing_code: string;
      operations_created: number;
      unmatched_process_families: string[];
    },
    Error,
    {
      template_id: string;
      product_id: string;
      product_variant_id?: string;
      code: string;
      name: string;
      is_default?: boolean;
    }
  >({
    mutationFn: (body) =>
      apiFetch("/master/routings/from-template", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["routings"] }),
  });
}

// ---- Quality (Phase 3j) -------------------------------------------------

export type QcInspectionKind = "INCOMING" | "IN_PROCESS" | "FINAL" | "PERIODIC";
export type InspectionStatus = "PLANNED" | "IN_PROGRESS" | "PASSED" | "FAILED" | "CANCELLED";
export type NcStatus = "OPEN" | "INVESTIGATING" | "RESOLVED" | "REJECTED";
export type CapaStatus = "OPEN" | "IMPLEMENTED" | "VERIFIED" | "CLOSED";
export type CertStatus = "ISSUED" | "REVOKED";

export interface QcPlanOut {
  id: string;
  code: string;
  name: string;
  product_variant_id: string | null;
  process_family: string | null;
  inspection_kind: QcInspectionKind;
  sampling_rule: string | null;
  status: "ACTIVE" | "ARCHIVED";
}

export function useQcPlans() {
  return useQuery<QcPlanOut[]>({
    queryKey: ["quality", "qc-plans"],
    queryFn: () => apiFetch<QcPlanOut[]>("/quality/qc-plans"),
  });
}

export function useCreateQcPlan() {
  const qc = useQueryClient();
  return useMutation<
    QcPlanOut,
    Error,
    {
      code: string;
      name: string;
      inspection_kind: QcInspectionKind;
      product_variant_id?: string;
      process_family?: string;
      sampling_rule?: string;
    }
  >({
    mutationFn: (body) => apiFetch<QcPlanOut>("/quality/qc-plans", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "qc-plans"] }),
  });
}

export function useUpdateQcPlan() {
  const qc = useQueryClient();
  return useMutation<QcPlanOut, Error, { id: string; patch: Partial<QcPlanOut> }>({
    mutationFn: ({ id, patch }) =>
      apiFetch<QcPlanOut>(`/quality/qc-plans/${id}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "qc-plans"] }),
  });
}

export function useDeleteQcPlan() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiFetch<void>(`/quality/qc-plans/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "qc-plans"] }),
  });
}

// QC parameters (Phase 3k) ------------------------------------------------

export type QcParamDataType = "NUMBER" | "BOOL" | "ENUM" | "STRING";

export interface QcParameterOut {
  id: string;
  qc_plan_id: string;
  sequence: number;
  code: string;
  name: string;
  data_type: QcParamDataType;
  target_value: string | null;
  lower_limit: string | null;
  upper_limit: string | null;
  is_critical: boolean;
}

export function useQcParameters(planId: string | undefined) {
  return useQuery<QcParameterOut[]>({
    queryKey: ["quality", "qc-parameters", planId],
    queryFn: () => apiFetch<QcParameterOut[]>(`/quality/qc-plans/${planId!}/parameters`),
    enabled: Boolean(planId),
  });
}

export function useCreateQcParameter() {
  const qc = useQueryClient();
  return useMutation<
    QcParameterOut,
    Error,
    {
      qc_plan_id: string;
      sequence: number;
      code: string;
      name: string;
      data_type: QcParamDataType;
      target_value?: string;
      lower_limit?: string;
      upper_limit?: string;
      is_critical?: boolean;
    }
  >({
    mutationFn: (body) =>
      apiFetch<QcParameterOut>("/quality/qc-parameters", { method: "POST", body }),
    onSuccess: (_, vars) =>
      qc.invalidateQueries({ queryKey: ["quality", "qc-parameters", vars.qc_plan_id] }),
  });
}

export function useUpdateQcParameter() {
  const qc = useQueryClient();
  return useMutation<QcParameterOut, Error, { id: string; planId: string; patch: Partial<QcParameterOut> }>({
    mutationFn: ({ id, patch }) =>
      apiFetch<QcParameterOut>(`/quality/qc-parameters/${id}`, { method: "PATCH", body: patch }),
    onSuccess: (_, vars) =>
      qc.invalidateQueries({ queryKey: ["quality", "qc-parameters", vars.planId] }),
  });
}

export function useDeleteQcParameter() {
  const qc = useQueryClient();
  return useMutation<void, Error, { id: string; planId: string }>({
    mutationFn: ({ id }) => apiFetch<void>(`/quality/qc-parameters/${id}`, { method: "DELETE" }),
    onSuccess: (_, vars) =>
      qc.invalidateQueries({ queryKey: ["quality", "qc-parameters", vars.planId] }),
  });
}

// Inspection results / measurement upsert (Phase 3k) ----------------------

export interface InspectionResultOut {
  id: string;
  inspection_lot_id: string;
  qc_parameter_id: string | null;
  parameter_code: string;
  measured_text: string | null;
  measured_number: string | null;
  measured_bool: boolean | null;
  verdict: "OK" | "NOT_OK" | "NOT_APPLICABLE";
  notes: string | null;
}

export function useInspectionResults(inspectionLotId: string | undefined) {
  return useQuery<InspectionResultOut[]>({
    queryKey: ["quality", "inspection-results", inspectionLotId],
    queryFn: () =>
      apiFetch<InspectionResultOut[]>(`/quality/inspection-lots/${inspectionLotId!}/results`),
    enabled: Boolean(inspectionLotId),
  });
}

export function useUpsertInspectionResults() {
  const qc = useQueryClient();
  return useMutation<
    InspectionResultOut[],
    Error,
    {
      inspectionLotId: string;
      items: Array<{
        id?: string;
        qc_parameter_id: string;
        parameter_code?: string;
        measured_text?: string;
        measured_number?: string;
        measured_bool?: boolean;
        verdict?: "OK" | "NOT_OK" | "NOT_APPLICABLE";
        notes?: string;
      }>;
    }
  >({
    mutationFn: ({ inspectionLotId, items }) =>
      apiFetch(`/quality/inspection-lots/${inspectionLotId}/results/upsert`, {
        method: "POST",
        body: { items },
      }),
    onSuccess: (_, vars) =>
      qc.invalidateQueries({ queryKey: ["quality", "inspection-results", vars.inspectionLotId] }),
  });
}

/** Phase 3k — fetch the certificate PDF/HTML through the auth'd
 *  client and trigger a browser download. The endpoint negotiates
 *  content-type so the same call works whether ``reportlab`` is
 *  installed (PDF) or not (deterministic HTML fallback). Falls back
 *  to a typed ``ApiError`` on non-2xx so the caller can route the
 *  error through ``toast.errorFromApi``.
 */
export async function downloadCertificate(certId: string, certNumber: string): Promise<void> {
  const base =
    (import.meta as unknown as { env: { VITE_API_BASE?: string } }).env.VITE_API_BASE ?? "/api/v1";
  const session = sessionStorage.getItem("v2d.session_token");
  const headers: Record<string, string> = {};
  if (session) headers["Authorization"] = `Bearer ${session}`;

  const res = await fetch(`${base}/quality/certificates/${certId}/pdf`, { headers });
  if (!res.ok) {
    let code = "unknown.error";
    let message = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: { error_code?: string; message?: string } };
      if (body.detail?.error_code) code = body.detail.error_code;
      if (body.detail?.message) message = body.detail.message;
    } catch {
      // body wasn't JSON
    }
    throw new ApiError(res.status, code, message);
  }
  const blob = await res.blob();
  const ext = blob.type.startsWith("application/pdf") ? "pdf" : "html";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `cert-${certNumber}.${ext}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  // Defer revoke until after the click handler returns so Safari
  // doesn't drop the reference mid-download.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export interface InspectionLotOut {
  id: string;
  number: string;
  qc_plan_id: string | null;
  kind: QcInspectionKind;
  lot_id: string | null;
  grn_line_id: string | null;
  production_operation_id: string | null;
  product_variant_id: string | null;
  status: InspectionStatus;
  inspected_date: string | null;
  inspector_user_id: string | null;
  notes: string | null;
}

export function useInspectionLots() {
  return useQuery<InspectionLotOut[]>({
    queryKey: ["quality", "inspection-lots"],
    queryFn: () => apiFetch<InspectionLotOut[]>("/quality/inspection-lots"),
    refetchInterval: 15_000,
  });
}

export function useCreateInspectionLot() {
  const qc = useQueryClient();
  return useMutation<
    InspectionLotOut,
    Error,
    {
      number: string;
      kind: QcInspectionKind;
      qc_plan_id?: string;
      lot_id?: string;
      product_variant_id?: string;
      notes?: string;
    }
  >({
    mutationFn: (body) =>
      apiFetch<InspectionLotOut>("/quality/inspection-lots", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "inspection-lots"] }),
  });
}

export function useCloseInspection() {
  const qc = useQueryClient();
  return useMutation<
    { inspection_lot_id: string; status: string; lot_released: boolean },
    Error,
    { inspection_lot_id: string; verdict: "PASSED" | "FAILED"; notes?: string }
  >({
    mutationFn: (body) =>
      apiFetch("/quality/inspection-lots/close", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "inspection-lots"] }),
  });
}

export interface NonConformanceOut {
  id: string;
  number: string;
  inspection_lot_id: string | null;
  lot_id: string | null;
  severity: string;
  description: string | null;
  status: NcStatus;
}

export function useNonConformances() {
  return useQuery<NonConformanceOut[]>({
    queryKey: ["quality", "non-conformances"],
    queryFn: () => apiFetch<NonConformanceOut[]>("/quality/non-conformances"),
    refetchInterval: 15_000,
  });
}

export function useCreateNonConformance() {
  const qc = useQueryClient();
  return useMutation<
    NonConformanceOut,
    Error,
    {
      number: string;
      severity: string;
      description?: string;
      inspection_lot_id?: string;
      lot_id?: string;
    }
  >({
    mutationFn: (body) =>
      apiFetch<NonConformanceOut>("/quality/non-conformances", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "non-conformances"] }),
  });
}

export function useUpdateNonConformance() {
  const qc = useQueryClient();
  return useMutation<NonConformanceOut, Error, { id: string; patch: Partial<NonConformanceOut> }>({
    mutationFn: ({ id, patch }) =>
      apiFetch<NonConformanceOut>(`/quality/non-conformances/${id}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "non-conformances"] }),
  });
}

export interface CapaOut {
  id: string;
  number: string;
  non_conformance_id: string | null;
  description: string | null;
  owner_user_id: string | null;
  target_date: string | null;
  status: CapaStatus;
}

export function useCapas() {
  return useQuery<CapaOut[]>({
    queryKey: ["quality", "capas"],
    queryFn: () => apiFetch<CapaOut[]>("/quality/capas"),
  });
}

export function useCreateCapa() {
  const qc = useQueryClient();
  return useMutation<
    CapaOut,
    Error,
    {
      number: string;
      description?: string;
      non_conformance_id?: string;
      target_date?: string;
    }
  >({
    mutationFn: (body) => apiFetch<CapaOut>("/quality/capas", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "capas"] }),
  });
}

export function useUpdateCapa() {
  const qc = useQueryClient();
  return useMutation<CapaOut, Error, { id: string; patch: Partial<CapaOut> }>({
    mutationFn: ({ id, patch }) =>
      apiFetch<CapaOut>(`/quality/capas/${id}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "capas"] }),
  });
}

export interface CertificateOut {
  id: string;
  number: string;
  lot_id: string | null;
  inspection_lot_id: string | null;
  issued_date: string | null;
  issued_to: string | null;
  notes: string | null;
  status: CertStatus;
}

export function useCertificates() {
  return useQuery<CertificateOut[]>({
    queryKey: ["quality", "certificates"],
    queryFn: () => apiFetch<CertificateOut[]>("/quality/certificates"),
  });
}

export function useCreateCertificate() {
  const qc = useQueryClient();
  return useMutation<
    CertificateOut,
    Error,
    {
      number: string;
      lot_id?: string;
      inspection_lot_id?: string;
      issued_date?: string;
      issued_to?: string;
      notes?: string;
    }
  >({
    mutationFn: (body) => apiFetch<CertificateOut>("/quality/certificates", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", "certificates"] }),
  });
}

export function useReturnSubcontract() {
  const qc = useQueryClient();
  return useMutation<
    { subcontract_id: string; status: string; return_qty_total: string; txn_id: string },
    Error,
    { id: string; return_qty: string }
  >({
    mutationFn: ({ id, return_qty }) =>
      apiFetch(`/production/subcontract-jobs/${id}/return`, {
        method: "POST",
        body: { return_qty },
      }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["production", "subcontract"] }),
  });
}

// ---- Analytics (Phase 2i headline KPIs + Phase 3m trends/drills) -----

export interface AnalyticsRefreshOut {
  dim_dates: number;
  dim_customers: number;
  dim_articles: number;
  dim_plants: number;
  dim_machines: number;
  dim_suppliers: number;
  fact_sales: number;
  fact_production: number;
  fact_quality: number;
  fact_maintenance: number;
}

export function useAnalyticsRefresh() {
  const qc = useQueryClient();
  return useMutation<AnalyticsRefreshOut, Error, void>({
    mutationFn: () =>
      apiFetch<AnalyticsRefreshOut>("/analytics/refresh", {
        method: "POST",
        body: { horizon_days_past: 365, horizon_days_future: 30 },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["analytics"] }),
  });
}

export interface KpiPeriod {
  from: string;
  to: string;
}

export interface OtifKpi {
  period_from: string;
  period_to: string;
  rows_evaluated: number;
  on_time_pct: string;
  in_full_pct: string;
  otif_pct: string;
}
export function useKpiOtif(p: KpiPeriod) {
  return useQuery<OtifKpi>({
    queryKey: ["analytics", "kpi", "otif", p.from, p.to],
    queryFn: () =>
      apiFetch<OtifKpi>("/analytics/kpi/otif", {
        method: "POST",
        body: { from_date: p.from, to_date: p.to },
      }),
  });
}

export interface FpyKpi {
  period_from: string;
  period_to: string;
  operations_evaluated: number;
  qty_good: string;
  qty_scrap: string;
  first_pass_yield_pct: string;
}
export function useKpiFpy(p: KpiPeriod) {
  return useQuery<FpyKpi>({
    queryKey: ["analytics", "kpi", "fpy", p.from, p.to],
    queryFn: () =>
      apiFetch<FpyKpi>("/analytics/kpi/first-pass-yield", {
        method: "POST",
        body: { from_date: p.from, to_date: p.to },
      }),
  });
}

export interface DefectsKpi {
  period_from: string;
  period_to: string;
  inspections_evaluated: number;
  total_defects: number;
  total_qty_inspected_m: string;
  defects_per_100m: string;
}
export function useKpiDefects(p: KpiPeriod) {
  return useQuery<DefectsKpi>({
    queryKey: ["analytics", "kpi", "defects", p.from, p.to],
    queryFn: () =>
      apiFetch<DefectsKpi>("/analytics/kpi/defects-per-100m", {
        method: "POST",
        body: { from_date: p.from, to_date: p.to },
      }),
  });
}

export interface PlanAdherenceKpi {
  period_from: string;
  period_to: string;
  operations_evaluated: number;
  qty_planned: string;
  qty_completed: string;
  plan_adherence_pct: string;
}
export function useKpiPlanAdherence(p: KpiPeriod) {
  return useQuery<PlanAdherenceKpi>({
    queryKey: ["analytics", "kpi", "plan-adherence", p.from, p.to],
    queryFn: () =>
      apiFetch<PlanAdherenceKpi>("/analytics/kpi/plan-adherence", {
        method: "POST",
        body: { from_date: p.from, to_date: p.to },
      }),
  });
}

export interface MachineUtilKpiRow {
  psm_machine_id: string;
  machine_code: string;
  planned_minutes: string;
  actual_minutes: string;
  utilization_pct: string;
}
export interface MachineUtilKpi {
  period_from: string;
  period_to: string;
  rows: MachineUtilKpiRow[];
}
export function useKpiMachineUtil(p: KpiPeriod) {
  return useQuery<MachineUtilKpi>({
    queryKey: ["analytics", "kpi", "machine-util", p.from, p.to],
    queryFn: () =>
      apiFetch<MachineUtilKpi>("/analytics/kpi/machine-utilization", {
        method: "POST",
        body: { from_date: p.from, to_date: p.to },
      }),
  });
}

export interface MarginKpiRow {
  grouping_key: string;
  grouping_value: string;
  revenue: string;
  cogs: string;
  margin: string;
  margin_pct: string;
}
export interface MarginKpi {
  period_from: string;
  period_to: string;
  group_by: string;
  rows: MarginKpiRow[];
}
export function useKpiMargin(p: KpiPeriod, groupBy: "customer" | "article") {
  return useQuery<MarginKpi>({
    queryKey: ["analytics", "kpi", "margin", p.from, p.to, groupBy],
    queryFn: () =>
      apiFetch<MarginKpi>(
        `/analytics/kpi/margin?from_date=${p.from}&to_date=${p.to}&group_by=${groupBy}`,
      ),
  });
}

// Trends ------------------------------------------------------------------

export interface TrendBucketCommon {
  bucket_start: string;
  bucket_end: string;
}
export interface OtifTrendBucket extends TrendBucketCommon {
  rows_evaluated: number;
  on_time_pct: string;
  in_full_pct: string;
  otif_pct: string;
}
export interface FpyTrendBucket extends TrendBucketCommon {
  operations_evaluated: number;
  qty_good: string;
  qty_scrap: string;
  first_pass_yield_pct: string;
}
export interface DefectsTrendBucket extends TrendBucketCommon {
  inspections_evaluated: number;
  total_defects: number;
  total_qty_inspected_m: string;
  defects_per_100m: string;
}
export interface PlanAdherenceTrendBucket extends TrendBucketCommon {
  operations_evaluated: number;
  qty_planned: string;
  qty_completed: string;
  plan_adherence_pct: string;
}
export interface MachineUtilTrendBucket extends TrendBucketCommon {
  planned_minutes: string;
  actual_minutes: string;
  utilization_pct: string;
}
interface TrendOut<B> {
  period_from: string;
  period_to: string;
  bucket: "WEEK" | "DAY";
  buckets: B[];
}
function useTrendQuery<B>(slug: string, p: KpiPeriod, bucket: "WEEK" | "DAY") {
  return useQuery<TrendOut<B>>({
    queryKey: ["analytics", "trend", slug, p.from, p.to, bucket],
    queryFn: () =>
      apiFetch<TrendOut<B>>(`/analytics/kpi/${slug}/trend`, {
        method: "POST",
        body: { from_date: p.from, to_date: p.to, bucket },
      }),
  });
}
export const useOtifTrend = (p: KpiPeriod, bucket: "WEEK" | "DAY" = "WEEK") =>
  useTrendQuery<OtifTrendBucket>("otif", p, bucket);
export const useFpyTrend = (p: KpiPeriod, bucket: "WEEK" | "DAY" = "WEEK") =>
  useTrendQuery<FpyTrendBucket>("first-pass-yield", p, bucket);
export const useDefectsTrend = (p: KpiPeriod, bucket: "WEEK" | "DAY" = "WEEK") =>
  useTrendQuery<DefectsTrendBucket>("defects-per-100m", p, bucket);
export const usePlanAdherenceTrend = (p: KpiPeriod, bucket: "WEEK" | "DAY" = "WEEK") =>
  useTrendQuery<PlanAdherenceTrendBucket>("plan-adherence", p, bucket);
export const useMachineUtilTrend = (p: KpiPeriod, bucket: "WEEK" | "DAY" = "WEEK") =>
  useTrendQuery<MachineUtilTrendBucket>("machine-utilization", p, bucket);

// Drills ------------------------------------------------------------------

export interface DrillSalesRow {
  fact_id: string;
  shipped_date: string | null;
  requested_delivery: string | null;
  customer_code: string | null;
  article_code: string | null;
  qty_shipped: string;
  revenue: string;
  margin: string;
  is_on_time: boolean;
  is_in_full: boolean;
}
export interface DrillSalesOut {
  period_from: string;
  period_to: string;
  rows: DrillSalesRow[];
  row_count: number;
}
export function useDrillSales(p: KpiPeriod, onlyBreaches: boolean, enabled: boolean) {
  return useQuery<DrillSalesOut>({
    enabled,
    queryKey: ["analytics", "drill", "sales", p.from, p.to, onlyBreaches],
    queryFn: () =>
      apiFetch<DrillSalesOut>(
        `/analytics/drill/sales?from_date=${p.from}&to_date=${p.to}&only_breaches=${onlyBreaches}`,
      ),
  });
}

export interface DrillProductionRow {
  fact_id: string;
  completed_date: string | null;
  production_order_id: string;
  production_operation_id: string;
  article_code: string | null;
  qty_planned: string;
  qty_good: string;
  qty_scrap: string;
  first_pass_yield_pct: string;
  planned_minutes: string;
  actual_minutes: string;
}
export interface DrillProductionOut {
  period_from: string;
  period_to: string;
  rows: DrillProductionRow[];
  row_count: number;
}
export function useDrillProduction(
  p: KpiPeriod,
  onlyUnderTarget: boolean,
  targetPct: number,
  enabled: boolean,
) {
  return useQuery<DrillProductionOut>({
    enabled,
    queryKey: ["analytics", "drill", "production", p.from, p.to, onlyUnderTarget, targetPct],
    queryFn: () =>
      apiFetch<DrillProductionOut>(
        `/analytics/drill/production?from_date=${p.from}&to_date=${p.to}` +
          `&only_under_target=${onlyUnderTarget}&target_pct=${targetPct}`,
      ),
  });
}

export interface DrillQualityRow {
  fact_id: string;
  inspection_lot_id: string;
  inspected_date: string | null;
  kind: string;
  status: string;
  article_code: string | null;
  defect_count: number;
  qty_inspected_m: string;
}
export interface DrillQualityOut {
  period_from: string;
  period_to: string;
  rows: DrillQualityRow[];
  row_count: number;
}
export function useDrillQuality(p: KpiPeriod, onlyWithDefects: boolean, enabled: boolean) {
  return useQuery<DrillQualityOut>({
    enabled,
    queryKey: ["analytics", "drill", "quality", p.from, p.to, onlyWithDefects],
    queryFn: () =>
      apiFetch<DrillQualityOut>(
        `/analytics/drill/quality?from_date=${p.from}&to_date=${p.to}` +
          `&only_with_defects=${onlyWithDefects}`,
      ),
  });
}

// ---- V2D-AID · Loom-state QA (R6 LS3 backend, LS4 web) -----------------

export interface LoomStateInspection {
  id: string;
  number: string;
  lot_id: string | null;
  roll_number: string | null;
  length_m: string | null;
  width_cm: string | null;
  gsm: string | null;
  total_points: number | null;
  points_per_100sqyd: string | null;
  final_grade: "A" | "B" | "C" | "REJECT" | null;
  status: "PLANNED" | "IN_PROGRESS" | "PASSED" | "FAILED" | "CANCELLED";
  inspected_date: string | null;
}

export interface FabricDefect {
  id: string;
  inspection_lot_id: string;
  defect_type: string;
  position_m: string | null;
  width_position_cm: string | null;
  length_in: string | null;
  is_hole: boolean;
  points: number;
  photo_url: string | null;
  notes: string | null;
}

export interface FabricDefectCatalogEntry {
  id: string;
  code: string;
  name: string;
  default_severity: string;
  points_override: number | null;
  is_active: boolean;
}

export function useLoomStateInspections(
  filter: { grade?: string; status?: string } = {},
) {
  return useQuery<LoomStateInspection[]>({
    queryKey: ["loom-state", "list", filter],
    queryFn: () => {
      const q = new URLSearchParams();
      if (filter.grade) q.set("grade", filter.grade);
      if (filter.status) q.set("status", filter.status);
      const qs = q.toString();
      return apiFetch<LoomStateInspection[]>(
        `/quality/loom-state${qs ? `?${qs}` : ""}`,
      );
    },
  });
}

export function useFabricDefectsByInspection(inspectionLotId: string | null) {
  return useQuery<FabricDefect[]>({
    enabled: !!inspectionLotId,
    queryKey: ["loom-state", "defects", inspectionLotId],
    queryFn: () =>
      apiFetch<FabricDefect[]>(
        `/quality/loom-state/${inspectionLotId!}/defects`,
      ).catch(() => []),
  });
}

export function useDefectCatalog() {
  return useQuery<FabricDefectCatalogEntry[]>({
    queryKey: ["loom-state", "defect-catalog"],
    queryFn: () =>
      apiFetch<FabricDefectCatalogEntry[]>(`/quality/defect-catalog`).catch(
        () => [],
      ),
  });
}

export interface StartLoomStateBody {
  lot_id: string;
  roll_number: string;
  length_m: string;
  width_cm: string;
  gsm?: string;
  product_variant_id?: string;
  notes?: string;
}

export interface StartLoomStateResponse {
  inspection_lot_id: string;
  number: string;
  status: string;
  roll_number: string | null;
  length_m: string | null;
  width_cm: string | null;
}

export function useStartLoomStateInspection() {
  const qc = useQueryClient();
  return useMutation<StartLoomStateResponse, ApiError, StartLoomStateBody>({
    mutationFn: (body) =>
      apiFetch<StartLoomStateResponse>(`/quality/loom-state/start`, {
        method: "POST",
        body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["loom-state", "list"] }),
  });
}

export interface AddFabricDefectsBody {
  inspectionLotId: string;
  defects: Array<{
    defect_type: string;
    position_m?: string;
    width_position_cm?: string;
    length_in?: string;
    is_hole?: boolean;
    photo_url?: string;
    notes?: string;
  }>;
}

export function useAddFabricDefects() {
  const qc = useQueryClient();
  return useMutation<FabricDefect[], ApiError, AddFabricDefectsBody>({
    mutationFn: ({ inspectionLotId, defects }) =>
      apiFetch<FabricDefect[]>(
        `/quality/loom-state/${inspectionLotId}/defects`,
        { method: "POST", body: { defects } },
      ),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ["loom-state", "defects", vars.inspectionLotId] });
    },
  });
}

export interface FinalizeLoomStateResponse {
  inspection_lot_id: string;
  total_points: number;
  points_per_100sqyd: string;
  final_grade: "A" | "B" | "C" | "REJECT";
  status: "PASSED" | "FAILED";
}

export function useFinalizeLoomState() {
  const qc = useQueryClient();
  return useMutation<FinalizeLoomStateResponse, ApiError, string>({
    mutationFn: (inspectionLotId) =>
      apiFetch<FinalizeLoomStateResponse>(
        `/quality/loom-state/${inspectionLotId}/finalize`,
        { method: "POST" },
      ),
    onSuccess: (_d, inspectionLotId) => {
      qc.invalidateQueries({ queryKey: ["loom-state", "list"] });
      qc.invalidateQueries({ queryKey: ["loom-state", "defects", inspectionLotId] });
    },
  });
}

/**
 * Pure 4-point rule, mirrored from
 * ``app/modules/quality/service.py::compute_defect_points``.
 * Used by the LS4 add-defect form to show a live "= N pt" chip
 * before the operator submits.
 */
export function computeDefectPointsClient(
  lengthIn: number | null,
  isHole: boolean,
): number {
  if (isHole) return 4;
  if (lengthIn === null || Number.isNaN(lengthIn)) return 4;
  if (lengthIn <= 3) return 1;
  if (lengthIn <= 6) return 2;
  if (lengthIn <= 9) return 3;
  return 4;
}

/**
 * Convert (length_m, width_cm) to area in square yards.
 * 1 m × 1 cm = 0.011960 sq.yd.
 */
export function rollAreaSqYd(lengthM: number, widthCm: number): number {
  return lengthM * widthCm * 0.01196;
}

// ============================================================
// CRUD round-out (May 2026) — Update + Delete hooks for every
// resource exposed via the generic _crud_router. The shared
// RowActions component renders the Edit + Delete buttons; pages
// only need the hooks + a tiny "edit modal" wrapper.
// ============================================================

function _makeUpdate<TOut>(
  resource: string,
  queryKey: readonly string[],
) {
  return function useUpdate() {
    const qc = useQueryClient();
    return useMutation<
      TOut,
      ApiError,
      { id: string; body: Record<string, unknown> }
    >({
      mutationFn: ({ id, body }) =>
        apiFetch<TOut>(`/${resource}/${id}`, { method: "PATCH", body }),
      onSuccess: () => qc.invalidateQueries({ queryKey: [...queryKey] }),
    });
  };
}

function _makeDelete(resource: string, queryKey: readonly string[]) {
  return function useDelete() {
    const qc = useQueryClient();
    return useMutation<void, ApiError, string>({
      mutationFn: (id) =>
        apiFetch<void>(`/${resource}/${id}`, { method: "DELETE" }),
      onSuccess: () => qc.invalidateQueries({ queryKey: [...queryKey] }),
    });
  };
}

// --- Sales · Price lists -------------------------------------------------
export const useUpdatePriceList = _makeUpdate<PriceListOut>(
  "sales/price-lists", ["sales", "price-lists"],
);
export const useDeletePriceList = _makeDelete(
  "sales/price-lists", ["sales", "price-lists"],
);
export const useUpdatePriceListEntry = _makeUpdate<
  PriceListEntryOut>("sales/price-list-entries", ["sales", "price-list-entries"]);
export const useDeletePriceListEntry = _makeDelete(
  "sales/price-list-entries", ["sales", "price-list-entries"],
);

// --- Sales · Orders + Lines ---------------------------------------------
export const useUpdateSalesOrder = _makeUpdate<SalesOrderOut>(
  "sales/orders", ["sales", "orders"],
);
export const useDeleteSalesOrder = _makeDelete(
  "sales/orders", ["sales", "orders"],
);
export const useUpdateSalesOrderLine = _makeUpdate<
  SalesOrderLineOut>("sales/order-lines", ["sales", "order-lines"]);
export const useDeleteSalesOrderLine = _makeDelete(
  "sales/order-lines", ["sales", "order-lines"],
);

// --- Master · BOMs ------------------------------------------------------
export const useUpdateBom = _makeUpdate<BomOut>(
  "master/boms", ["master", "boms"],
);
export const useDeleteBom = _makeDelete("master/boms", ["master", "boms"]);
export const useUpdateBomLine = _makeUpdate<BomLineOut>(
  "master/bom-lines", ["master", "bom-lines"],
);

// --- Master · Styles + axes + values + consumption rules ----------------
export const useUpdateStyle = _makeUpdate<StyleOut>(
  "master/styles", ["master", "styles"],
);
export const useDeleteStyle = _makeDelete(
  "master/styles", ["master", "styles"],
);
export const useUpdateStyleAxis = _makeUpdate<StyleAxisOut>(
  "master/style-axes", ["master", "style-axes"],
);
export const useDeleteStyleAxis = _makeDelete(
  "master/style-axes", ["master", "style-axes"],
);
export const useUpdateStyleAxisValue = _makeUpdate<
  StyleAxisValueOut>("master/style-axis-values", ["master", "style-axis-values"]);
export const useDeleteStyleAxisValue = _makeDelete(
  "master/style-axis-values", ["master", "style-axis-values"],
);

// --- Production · Manufacturing Orders ----------------------------------
// Delete is allowed by the backend only on DRAFT MOs (status-aware
// guard in production.service). The UI hides the button on non-DRAFT
// rows; the backend returns 409 if called against IN_PROGRESS etc.
export const useDeleteProductionOrder = _makeDelete(
  "production/orders", ["production", "orders"],
);
export const useUpdateProductionOrder = _makeUpdate<
  ProductionOrderOut>("production/orders", ["production", "orders"]);

// --- Inventory · Lots + Locations ---------------------------------------
export const useUpdateLot = _makeUpdate<LotOut>(
  "inventory/lots", ["inventory", "lots"],
);
export const useDeleteLot = _makeDelete(
  "inventory/lots", ["inventory", "lots"],
);
export const useUpdateLocation = _makeUpdate<InventoryLocationOut>(
  "inventory/locations", ["inventory", "locations"],
);
export const useDeleteLocation = _makeDelete(
  "inventory/locations", ["inventory", "locations"],
);

// --- Finance · DRAFT delete + edit hooks -------------------------------
// Custom endpoints (not the generic _crud_router) — the backend gates
// each one to DRAFT (or DRAFT/MATCHED/ON_HOLD for vendor invoices) so
// the journal stays untouched. POSTed records must be reversed via the
// reverse_journal action, not deleted or edited.
export const useDeleteCustomerInvoice = _makeDelete(
  "finance/invoices", ["finance", "ar-invoices"],
);
export const useDeleteCustomerPayment = _makeDelete(
  "finance/payments", ["finance", "ar-payments"],
);
export const useDeleteVendorInvoice = _makeDelete(
  "finance/vendor-invoices", ["finance", "ap-invoices"],
);
export const useDeleteVendorPayment = _makeDelete(
  "finance/vendor-payments", ["finance", "ap-payments"],
);
export const useUpdateCustomerInvoice = _makeUpdate<CustomerInvoiceOut>(
  "finance/invoices", ["finance"],
);
export const useUpdateCustomerPayment = _makeUpdate<CustomerPaymentOut>(
  "finance/payments", ["finance"],
);
export const useUpdateVendorInvoice = _makeUpdate<VendorInvoiceOut>(
  "finance/vendor-invoices", ["finance"],
);
export const useUpdateVendorPayment = _makeUpdate<VendorPaymentOut>(
  "finance/vendor-payments", ["finance"],
);

// --- Quality · Defect catalog (loom-state v1) --------------------------
export const useUpdateDefectCatalog = _makeUpdate<
  FabricDefectCatalogEntry
>("quality/defect-catalog", ["loom-state", "defect-catalog"]);
export const useDeleteDefectCatalog = _makeDelete(
  "quality/defect-catalog", ["loom-state", "defect-catalog"],
);

// ============================================================
// Tally-lite Phase 1 — voucher entry + masters (V2D-ANC)
// ============================================================

export interface VoucherTypeOut {
  id: string;
  code: string;
  name: string;
  nature: "ACCOUNTING" | "INVENTORY" | "BOTH";
  numbering_prefix: string | null;
  is_system: boolean;
  is_active: boolean;
}

export function useVoucherTypes() {
  return useQuery<VoucherTypeOut[]>({
    queryKey: ["finance", "voucher-types"],
    queryFn: () => apiFetch<VoucherTypeOut[]>("/finance/voucher-types"),
  });
}

export interface GstTaxRateOut {
  id: string;
  code: string;
  name: string;
  cgst_pct: string;
  sgst_pct: string;
  igst_pct: string;
  cess_pct: string;
  valid_from: string;
  valid_to: string | null;
  is_active: boolean;
}

export function useGstTaxRates() {
  return useQuery<GstTaxRateOut[]>({
    queryKey: ["finance", "gst-tax-rates"],
    queryFn: () => apiFetch<GstTaxRateOut[]>("/finance/gst-tax-rates"),
  });
}

export interface VoucherLineIn {
  taxable?: string;
  gst_rate_id?: string;
  narration?: string;
  sequence?: number;
  tag?: string;
  gl_account_id?: string;
  debit_amount?: string;
  credit_amount?: string;
  description?: string;
}

export interface VoucherCreateIn {
  voucher_type_id: string;
  entry_date?: string;
  currency?: string;
  narration?: string;
  party_id?: string;
  party_state_code?: string;
  cash?: boolean;
  via_bank?: boolean;
  amount?: string;
  direction?: "CASH_TO_BANK" | "BANK_TO_CASH";
  lines?: VoucherLineIn[];
}

export interface VoucherOut {
  id: string;
  number: string;
  entry_date: string;
  description: string | null;
  source_event: string | null;
  currency: string;
  status: string;
  voucher_type_id: string | null;
}

export function useVouchers() {
  return useQuery<VoucherOut[]>({
    queryKey: ["finance", "vouchers"],
    queryFn: () => apiFetch<VoucherOut[]>("/finance/vouchers"),
    refetchInterval: 15_000,
  });
}

export function useCreateVoucher() {
  const qc = useQueryClient();
  return useMutation<VoucherOut, Error, VoucherCreateIn>({
    mutationFn: (body) =>
      apiFetch<VoucherOut>("/finance/vouchers", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["finance"] }),
  });
}

export interface GstSplitOut {
  taxable: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
  total_tax: string;
  grand_total: string;
  intra_state: boolean;
}

export function usePreviewGstSplit() {
  return useMutation<
    GstSplitOut,
    Error,
    { taxable: string; gst_rate_id: string; party_state_code?: string }
  >({
    mutationFn: (body) =>
      apiFetch<GstSplitOut>("/finance/vouchers/preview-gst-split", {
        method: "POST",
        body,
      }),
  });
}

export interface VoucherLineOut {
  id: string;
  sequence: number;
  gl_account_id: string;
  debit_amount: string;
  credit_amount: string;
  description: string | null;
}

export function useVoucherLines(voucherId: string | null) {
  return useQuery<VoucherLineOut[]>({
    queryKey: ["finance", "vouchers", voucherId, "lines"],
    queryFn: () =>
      apiFetch<VoucherLineOut[]>(`/finance/vouchers/${voucherId}/lines`),
    enabled: voucherId != null,
  });
}

// ============================================================
// IAM-1 / IAM-2 / IAM-3 — admin + platform endpoints
// ============================================================

// --- Action catalog (IAM-1) ------------------------------------------------

export interface IamActionOut {
  action: string;
  category: string;
  mfa: boolean;
  description: string;
}

export interface IamActionsListOut {
  services: string[];
  actions: IamActionOut[];
}

export function useIamActions() {
  return useQuery<IamActionsListOut>({
    queryKey: ["iam", "actions"],
    queryFn: () => apiFetch<IamActionsListOut>("/iam/actions"),
    staleTime: 5 * 60_000,
  });
}

// --- Self-description (whoami) — used by the shell to hide nav ----------

export interface IamWhoamiOut {
  user_id: string;
  tenant_id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  role_codes: string[];
  is_platform_admin: boolean;
  is_tenant_admin: boolean;
}

export function useIamWhoami() {
  return useQuery<IamWhoamiOut>({
    queryKey: ["iam", "whoami"],
    queryFn: () => apiFetch<IamWhoamiOut>("/iam/whoami"),
    staleTime: 60_000,
  });
}

// --- Authorize / simulate (IAM-1) -----------------------------------------

export interface IamMatchedStatement {
  policy_id: string;
  policy_name: string;
  sid: string | null;
  effect: string;
  failed_conditions: string[];
}

export interface IamDecisionOut {
  allowed: boolean;
  decision: string;
  reason: string;
  matchedStatements: IamMatchedStatement[];
  evaluationTraceId: string;
  latencyMs: number;
  context?: Record<string, unknown>;
}

export interface IamSimulateIn {
  action: string;
  resource: string;
  resourceAttributes?: Record<string, unknown>;
  context?: Record<string, unknown>;
  principalType?: "user" | "service" | "support" | "break-glass";
}

export function useIamSimulate() {
  return useMutation<IamDecisionOut, ApiError, IamSimulateIn>({
    mutationFn: (body) =>
      apiFetch<IamDecisionOut>("/iam/simulate", { method: "POST", body }),
  });
}

export function useIamAuthorize() {
  return useMutation<IamDecisionOut, ApiError, IamSimulateIn>({
    mutationFn: (body) =>
      apiFetch<IamDecisionOut>("/iam/authorize", { method: "POST", body }),
  });
}

// --- Policies (IAM-1 read + IAM-2 write) ----------------------------------

export interface IamPolicyOut {
  id: string;
  tenant_id: string | null;
  name: string;
  description: string | null;
  policy_type: string;
  status: string;
  current_version_id: string | null;
  is_system: boolean;
  created_at: string;
  updated_at: string;
}

export interface IamPolicyVersionOut {
  id: string;
  policy_id: string;
  version_label: string;
  document_json: Record<string, unknown>;
  checksum: string;
  published_at: string | null;
  created_at: string;
}

export function useIamPolicies() {
  return useQuery<IamPolicyOut[]>({
    queryKey: ["iam", "policies"],
    queryFn: () => apiFetch<IamPolicyOut[]>("/iam/policies"),
  });
}

export function useIamPolicyVersions(policyId: string | null) {
  return useQuery<IamPolicyVersionOut[]>({
    queryKey: ["iam", "policies", policyId, "versions"],
    queryFn: () =>
      apiFetch<IamPolicyVersionOut[]>(`/iam/policies/${policyId}/versions`),
    enabled: policyId != null,
  });
}

export interface IamValidatePolicyIn {
  document: Record<string, unknown>;
  tenant_id?: string;
  is_platform?: boolean;
}

export interface IamValidatePolicyOut {
  valid: boolean;
  error: string | null;
  statementCount: number | null;
}

export function useIamValidatePolicy() {
  return useMutation<IamValidatePolicyOut, ApiError, IamValidatePolicyIn>({
    mutationFn: (body) =>
      apiFetch<IamValidatePolicyOut>("/iam/policies/validate", {
        method: "POST", body,
      }),
  });
}

export interface IamCreatePolicyIn {
  name: string;
  description?: string;
  policy_type: "managed" | "inline" | "boundary";
  document: Record<string, unknown>;
}

export function useIamCreatePolicy() {
  const qc = useQueryClient();
  return useMutation<IamPolicyOut, ApiError, IamCreatePolicyIn>({
    mutationFn: (body) =>
      apiFetch<IamPolicyOut>("/iam/policies", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "policies"] }),
  });
}

export function useIamPublishPolicyVersion(policyId: string) {
  const qc = useQueryClient();
  return useMutation<
    IamPolicyVersionOut, ApiError,
    { document: Record<string, unknown>; version_label?: string }
  >({
    mutationFn: (body) =>
      apiFetch<IamPolicyVersionOut>(`/iam/policies/${policyId}/versions`, {
        method: "POST", body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "policies"] }),
  });
}

export function useIamDeletePolicy() {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (id) =>
      apiFetch<void>(`/iam/policies/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "policies"] }),
  });
}

// --- Users (IAM-2) --------------------------------------------------------

export interface IamUserOut {
  id: string;
  tenant_id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  is_superuser: boolean;
  preferred_locale: string;
  has_pin?: boolean; // whether a mobile-login PIN is set
}

export interface IamCreateUserIn {
  email: string;
  full_name: string;
  password: string;
  is_active?: boolean;
  is_superuser?: boolean;
  initial_role_codes?: string[];
}

export function useIamUsers() {
  return useQuery<IamUserOut[]>({
    queryKey: ["iam", "users"],
    queryFn: () => apiFetch<IamUserOut[]>("/iam/users"),
  });
}

export function useIamCreateUser() {
  const qc = useQueryClient();
  return useMutation<IamUserOut, ApiError, IamCreateUserIn>({
    mutationFn: (body) =>
      apiFetch<IamUserOut>("/iam/users", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "users"] }),
  });
}

export function useIamUpdateUser() {
  const qc = useQueryClient();
  return useMutation<
    IamUserOut, ApiError,
    { id: string; body: Partial<IamUserOut> }
  >({
    mutationFn: ({ id, body }) =>
      apiFetch<IamUserOut>(`/iam/users/${id}`, { method: "PATCH", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "users"] }),
  });
}

export function useIamDisableUser() {
  const qc = useQueryClient();
  return useMutation<IamUserOut, ApiError, string>({
    mutationFn: (id) =>
      apiFetch<IamUserOut>(`/iam/users/${id}/disable`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "users"] }),
  });
}

export function useIamResetPassword() {
  return useMutation<
    { rotated: boolean }, ApiError,
    { id: string; new_password: string }
  >({
    mutationFn: ({ id, new_password }) =>
      apiFetch<{ rotated: boolean }>(`/iam/users/${id}/reset-password`, {
        method: "POST", body: { new_password },
      }),
  });
}

// Set or clear a user's mobile-login PIN. `pin: null` clears it.
export function useIamSetPin() {
  const qc = useQueryClient();
  return useMutation<
    { pin_set: boolean }, ApiError,
    { id: string; pin: string | null }
  >({
    mutationFn: ({ id, pin }) =>
      apiFetch<{ pin_set: boolean }>(`/iam/users/${id}/set-pin`, {
        method: "POST", body: { pin },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "users"] }),
  });
}

export function useIamAssignRoleToUser() {
  const qc = useQueryClient();
  return useMutation<
    { assigned: boolean }, ApiError,
    { user_id: string; role_id: string }
  >({
    mutationFn: ({ user_id, role_id }) =>
      apiFetch<{ assigned: boolean }>(`/iam/users/${user_id}/assign-role`, {
        method: "POST", body: { role_id },
      }),
    onSuccess: (_d, { user_id }) =>
      qc.invalidateQueries({ queryKey: ["iam", "users", user_id, "roles"] }),
  });
}

export function useIamRevokeRoleFromUser() {
  const qc = useQueryClient();
  return useMutation<
    void, ApiError,
    { user_id: string; role_id: string }
  >({
    mutationFn: ({ user_id, role_id }) =>
      apiFetch<void>(`/iam/users/${user_id}/roles/${role_id}`, {
        method: "DELETE",
      }),
    onSuccess: (_d, { user_id }) =>
      qc.invalidateQueries({ queryKey: ["iam", "users", user_id, "roles"] }),
  });
}

export function useIamUserRoles(userId: string | null) {
  return useQuery<IamRoleOut[]>({
    queryKey: ["iam", "users", userId, "roles"],
    queryFn: () => apiFetch<IamRoleOut[]>(`/iam/users/${userId}/roles`),
    enabled: userId != null,
  });
}

// --- Groups (IAM-2) -------------------------------------------------------

export interface IamGroupOut {
  id: string;
  tenant_id: string;
  name: string;
  description: string | null;
  is_active: boolean;
}

export function useIamGroups() {
  return useQuery<IamGroupOut[]>({
    queryKey: ["iam", "groups"],
    queryFn: () => apiFetch<IamGroupOut[]>("/iam/groups"),
  });
}

export function useIamCreateGroup() {
  const qc = useQueryClient();
  return useMutation<
    IamGroupOut, ApiError,
    { name: string; description?: string }
  >({
    mutationFn: (body) =>
      apiFetch<IamGroupOut>("/iam/groups", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "groups"] }),
  });
}

export function useIamUpdateGroup() {
  const qc = useQueryClient();
  return useMutation<
    IamGroupOut, ApiError,
    { id: string; body: Partial<IamGroupOut> }
  >({
    mutationFn: ({ id, body }) =>
      apiFetch<IamGroupOut>(`/iam/groups/${id}`, { method: "PATCH", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "groups"] }),
  });
}

export function useIamDeleteGroup() {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (id) =>
      apiFetch<void>(`/iam/groups/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "groups"] }),
  });
}

export function useIamAddGroupMember() {
  return useMutation<
    { added: boolean }, ApiError,
    { group_id: string; user_id: string }
  >({
    mutationFn: ({ group_id, user_id }) =>
      apiFetch<{ added: boolean }>(`/iam/groups/${group_id}/members`, {
        method: "POST", body: { user_id },
      }),
  });
}

export function useIamRemoveGroupMember() {
  return useMutation<
    void, ApiError,
    { group_id: string; user_id: string }
  >({
    mutationFn: ({ group_id, user_id }) =>
      apiFetch<void>(`/iam/groups/${group_id}/members/${user_id}`, {
        method: "DELETE",
      }),
  });
}

export function useIamAssignRoleToGroup() {
  return useMutation<
    { assigned: boolean }, ApiError,
    { group_id: string; role_id: string }
  >({
    mutationFn: ({ group_id, role_id }) =>
      apiFetch<{ assigned: boolean }>(`/iam/groups/${group_id}/assign-role`, {
        method: "POST", body: { role_id },
      }),
  });
}

// --- Roles (IAM-2) --------------------------------------------------------

export interface IamRoleOut {
  id: string;
  tenant_id: string;
  code: string;
  name: string;
  permissions: string[];
  is_system: boolean;
  boundary_policy_id: string | null;
}

export function useIamRoles() {
  return useQuery<IamRoleOut[]>({
    queryKey: ["iam", "roles"],
    queryFn: () => apiFetch<IamRoleOut[]>("/iam/roles"),
  });
}

export function useIamCreateRole() {
  const qc = useQueryClient();
  return useMutation<
    IamRoleOut, ApiError,
    { code: string; name: string; description?: string;
      boundary_policy_id?: string }
  >({
    mutationFn: (body) =>
      apiFetch<IamRoleOut>("/iam/roles", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "roles"] }),
  });
}

export function useIamUpdateRole() {
  const qc = useQueryClient();
  return useMutation<
    IamRoleOut, ApiError,
    { id: string; body: Partial<IamRoleOut> }
  >({
    mutationFn: ({ id, body }) =>
      apiFetch<IamRoleOut>(`/iam/roles/${id}`, { method: "PATCH", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "roles"] }),
  });
}

export function useIamDeleteRole() {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (id) =>
      apiFetch<void>(`/iam/roles/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["iam", "roles"] }),
  });
}

export function useIamAttachPolicyToRole() {
  const qc = useQueryClient();
  return useMutation<
    { attached: boolean }, ApiError,
    { role_id: string; policy_id: string }
  >({
    mutationFn: ({ role_id, policy_id }) =>
      apiFetch<{ attached: boolean }>(`/iam/roles/${role_id}/attach-policy`, {
        method: "POST", body: { policy_id },
      }),
    onSuccess: (_d, { role_id }) =>
      qc.invalidateQueries({ queryKey: ["iam", "roles", role_id, "policies"] }),
  });
}

export function useIamDetachPolicyFromRole() {
  const qc = useQueryClient();
  return useMutation<
    void, ApiError,
    { role_id: string; policy_id: string }
  >({
    mutationFn: ({ role_id, policy_id }) =>
      apiFetch<void>(`/iam/roles/${role_id}/policies/${policy_id}`, {
        method: "DELETE",
      }),
    onSuccess: (_d, { role_id }) =>
      qc.invalidateQueries({ queryKey: ["iam", "roles", role_id, "policies"] }),
  });
}

export function useIamRolePolicies(roleId: string | null) {
  return useQuery<IamPolicyOut[]>({
    queryKey: ["iam", "roles", roleId, "policies"],
    queryFn: () => apiFetch<IamPolicyOut[]>(`/iam/roles/${roleId}/policies`),
    enabled: roleId != null,
  });
}

// --- Audit (IAM-2) --------------------------------------------------------

export interface IamAuditOut {
  id: string;
  evaluation_trace_id: string;
  tenant_id: string | null;
  principal_id: string | null;
  principal_type: string;
  action: string;
  resource: string;
  allowed: boolean;
  decision_type: string;
  matched_policy_ids: string[];
  matched_statement_sids: string[];
  failed_conditions: Array<{ sid: string | null; failed: string[] }>;
  boundary_id: string | null;
  context_json: Record<string, unknown>;
  latency_ms: number | null;
  created_at: string;
}

export function useIamAudit(filters: {
  principal_id?: string;
  action?: string;
  decision_type?: string;
  limit?: number;
}) {
  const q = new URLSearchParams();
  if (filters.principal_id) q.set("principal_id", filters.principal_id);
  if (filters.action) q.set("action", filters.action);
  if (filters.decision_type) q.set("decision_type", filters.decision_type);
  if (filters.limit) q.set("limit", String(filters.limit));
  const qs = q.toString();
  return useQuery<IamAuditOut[]>({
    queryKey: ["iam", "audit", qs],
    queryFn: () => apiFetch<IamAuditOut[]>(`/iam/audit/decisions${qs ? "?" + qs : ""}`),
  });
}

// --- Platform (IAM-3) -----------------------------------------------------

export interface PlatformTenantOut {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
  settings: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export function usePlatformTenants() {
  return useQuery<PlatformTenantOut[]>({
    queryKey: ["platform", "tenants"],
    queryFn: () => apiFetch<PlatformTenantOut[]>("/platform/tenants"),
  });
}

export function usePlatformCreateTenant() {
  const qc = useQueryClient();
  return useMutation<
    PlatformTenantOut, ApiError,
    {
      code: string; name: string;
      settings?: Record<string, unknown>;
      // Phase MMI-BIZTYPE — subset of textile/fishnet/kitchen.
      business_types?: string[];
      // Phase MMI-BIZTYPE — opt-in opinionated sample data.
      demo_catalogs?: string[];
    }
  >({
    mutationFn: (body) =>
      apiFetch<PlatformTenantOut>("/platform/tenants", { method: "POST", body }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["platform", "tenants"] }),
  });
}

export interface DemoCatalogMeta {
  name: string;
  label: string;
  description: string;
  required_business_type: string;
}

export interface TenantUserOut {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  roles: string[];
  created_at: string;
}

export function usePlatformTenantUsers(tenantId: string | null) {
  return useQuery<TenantUserOut[]>({
    enabled: !!tenantId,
    queryKey: ["platform", "tenants", tenantId, "users"],
    queryFn: () =>
      apiFetch<TenantUserOut[]>(`/platform/tenants/${tenantId}/users`),
  });
}

export function usePlatformDemoCatalogs() {
  return useQuery<{ catalogs: DemoCatalogMeta[] }>({
    queryKey: ["platform", "demo-catalogs"],
    queryFn: () => apiFetch<{ catalogs: DemoCatalogMeta[] }>("/platform/demo-catalogs"),
  });
}

export function usePlatformSeedDemoCatalog() {
  const qc = useQueryClient();
  return useMutation<
    { tenant_id: string; catalog: string; result: Record<string, unknown> },
    ApiError,
    { tenant_id: string; catalog: string }
  >({
    mutationFn: ({ tenant_id, catalog }) =>
      apiFetch(`/platform/tenants/${tenant_id}/seed-demo-catalog`, {
        method: "POST", body: { catalog },
      }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["platform", "tenants"] }),
  });
}

export function usePlatformUpdateTenant() {
  const qc = useQueryClient();
  return useMutation<
    PlatformTenantOut, ApiError,
    {
      id: string;
      body: {
        name?: string; is_active?: boolean;
        // Phase MMI-BIZTYPE — null/omit = leave; [] = clear.
        business_types?: string[] | null;
      };
    }
  >({
    mutationFn: ({ id, body }) =>
      apiFetch<PlatformTenantOut>(`/platform/tenants/${id}`, {
        method: "PATCH", body,
      }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["platform", "tenants"] }),
  });
}

export function usePlatformDisableTenant() {
  const qc = useQueryClient();
  return useMutation<PlatformTenantOut, ApiError, string>({
    mutationFn: (id) =>
      apiFetch<PlatformTenantOut>(`/platform/tenants/${id}/disable`, {
        method: "POST",
      }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["platform", "tenants"] }),
  });
}

export interface BootstrapAdminOut {
  user_id: string;
  email: string;
  created: boolean;
}

export function usePlatformBootstrapAdmin() {
  const qc = useQueryClient();
  return useMutation<
    BootstrapAdminOut, ApiError,
    { tenant_id: string; email: string; full_name: string; password: string }
  >({
    mutationFn: ({ tenant_id, ...body }) =>
      apiFetch<BootstrapAdminOut>(
        `/platform/tenants/${tenant_id}/bootstrap-admin`,
        { method: "POST", body },
      ),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({
        queryKey: ["platform", "tenants", vars.tenant_id, "users"],
      });
    },
  });
}

export interface ModuleLicenseEntry {
  enabled: boolean;
  expires_on: string | null;
}

export interface PlatformLicensingOut {
  licensed_modules: Record<string, ModuleLicenseEntry>;
}

export function usePlatformLicensing(tenantId: string | null) {
  return useQuery<PlatformLicensingOut>({
    queryKey: ["platform", "licensing", tenantId],
    queryFn: () =>
      apiFetch<PlatformLicensingOut>(
        `/platform/tenants/${tenantId}/licensing`,
      ),
    enabled: tenantId != null,
  });
}

export function usePlatformUpdateLicensing() {
  const qc = useQueryClient();
  return useMutation<
    PlatformLicensingOut, ApiError,
    { tenant_id: string; licensed_modules: Record<string, ModuleLicenseEntry> }
  >({
    mutationFn: ({ tenant_id, licensed_modules }) =>
      apiFetch<PlatformLicensingOut>(
        `/platform/tenants/${tenant_id}/licensing`,
        { method: "PATCH", body: { licensed_modules } },
      ),
    onSuccess: (_d, { tenant_id }) =>
      qc.invalidateQueries({
        queryKey: ["platform", "licensing", tenant_id],
      }),
  });
}

// ============================================================
// V2D-MMI · MI-1 — Machines + Material-Suppliers
// ============================================================

export interface MachineOut {
  id: string;
  plant_id: string;
  work_center_id: string;
  code: string;
  name: string;
  machine_type: string | null;
  status: "ACTIVE" | "MAINTENANCE" | "DECOMMISSIONED";
  capacity_per_hour: string | null;
  capacity_uom: string | null;
  asset_id: string | null;
  notes: string | null;
  is_active: boolean;
}

export interface MachineIn {
  plant_id: string;
  work_center_id: string;
  code: string;
  name: string;
  machine_type?: string;
  status?: "ACTIVE" | "MAINTENANCE" | "DECOMMISSIONED";
  capacity_per_hour?: string;
  capacity_uom?: string;
  asset_id?: string;
  notes?: string;
  is_active?: boolean;
}

export function useMachines() {
  return useQuery<MachineOut[]>({
    queryKey: ["base", "machines"],
    queryFn: () => apiFetch<MachineOut[]>("/base/machines"),
  });
}

export function useCreateMachine() {
  const qc = useQueryClient();
  return useMutation<MachineOut, ApiError, MachineIn>({
    mutationFn: (body) =>
      apiFetch<MachineOut>("/base/machines", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["base", "machines"] }),
  });
}

export const useUpdateMachine = _makeUpdate<MachineOut>(
  "base/machines", ["base", "machines"],
);
export const useDeleteMachine = _makeDelete(
  "base/machines", ["base", "machines"],
);

export interface MaterialSupplierOut {
  id: string;
  product_variant_id: string;
  supplier_id: string;
  supplier_part_number: string | null;
  last_unit_price: string | null;
  currency: string;
  lead_time_days: number | null;
  is_preferred: boolean;
  notes: string | null;
}

export interface MaterialSupplierIn {
  product_variant_id: string;
  supplier_id: string;
  supplier_part_number?: string;
  last_unit_price?: string;
  currency?: string;
  lead_time_days?: number;
  is_preferred?: boolean;
  notes?: string;
}

export function useSuppliersForMaterial(variantId: string | null) {
  return useQuery<MaterialSupplierOut[]>({
    queryKey: ["master", "material-suppliers", "by-variant", variantId],
    queryFn: () =>
      apiFetch<MaterialSupplierOut[]>(`/master/materials/${variantId}/suppliers`),
    enabled: variantId != null,
  });
}

export function useCreateMaterialSupplier() {
  const qc = useQueryClient();
  return useMutation<MaterialSupplierOut, ApiError, MaterialSupplierIn>({
    mutationFn: (body) =>
      apiFetch<MaterialSupplierOut>("/master/material-suppliers", {
        method: "POST", body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["master", "material-suppliers"] }),
  });
}

export const useDeleteMaterialSupplier = _makeDelete(
  "master/material-suppliers", ["master", "material-suppliers"],
);

export const useUpdateMaterialSupplier = _makeUpdate<MaterialSupplierOut>(
  "master/material-suppliers", ["master", "material-suppliers"],
);

export function useMaterialsForSupplier(supplierId: string | null) {
  return useQuery<MaterialSupplierOut[]>({
    queryKey: ["master", "material-suppliers", "by-supplier", supplierId],
    queryFn: () =>
      apiFetch<MaterialSupplierOut[]>(`/master/materials/by-supplier/${supplierId}`),
    enabled: supplierId != null,
  });
}


export function usePlatformAudit(filters: {
  tenant_id?: string;
  action?: string;
  decision_type?: string;
  limit?: number;
}) {
  const q = new URLSearchParams();
  if (filters.tenant_id) q.set("tenant_id", filters.tenant_id);
  if (filters.action) q.set("action", filters.action);
  if (filters.decision_type) q.set("decision_type", filters.decision_type);
  if (filters.limit) q.set("limit", String(filters.limit));
  const qs = q.toString();
  return useQuery<IamAuditOut[]>({
    queryKey: ["platform", "audit", qs],
    queryFn: () =>
      apiFetch<IamAuditOut[]>(`/platform/audit/decisions${qs ? "?" + qs : ""}`),
  });
}


// ============================================================
//  MMI-B — Material Requests workflow
// ============================================================

export type MaterialRequestStatus =
  | "DRAFT" | "SUBMITTED" | "APPROVED" | "REJECTED" | "RESERVED"
  | "PARTIALLY_ISSUED" | "ISSUED" | "CLOSED" | "CANCELLED";

export type MaterialRequestType =
  | "PRODUCTION" | "KITCHEN" | "MAINTENANCE" | "TRANSFER" | "MANUAL";

export interface MaterialRequestLineOut {
  id: string;
  material_request_id: string;
  line_no: number;
  product_variant_id: string;
  required_qty: string;
  reserved_qty: string;
  issued_qty: string;
  primary_uom_id: string;
  need_by_at: string | null;
  notes: string | null;
}

export interface MaterialRequestOut {
  id: string;
  number: string;
  request_type: MaterialRequestType;
  status: MaterialRequestStatus;
  source_doc_type: string | null;
  source_doc_id: string | null;
  request_from_location_id: string;
  supply_from_location_id: string | null;
  machine_id: string | null;
  production_order_id: string | null;
  requested_by_user_id: string | null;
  approved_by_user_id: string | null;
  requested_at: string | null;
  approved_at: string | null;
  issued_at: string | null;
  closed_at: string | null;
  notes: string | null;
  lines: MaterialRequestLineOut[];
}

export interface MaterialRequestLineCreate {
  product_variant_id: string;
  required_qty: string;
  primary_uom_id: string;
  line_no?: number;
  need_by_at?: string;
  notes?: string;
}

export interface MaterialRequestCreate {
  number: string;
  request_type?: MaterialRequestType;
  request_from_location_id: string;
  supply_from_location_id?: string;
  machine_id?: string;
  production_order_id?: string;
  notes?: string;
  lines: MaterialRequestLineCreate[];
}

export interface MaterialRequestIssueLine {
  line_id: string;
  qty: string;
  lot_id?: string;
}

const MR_KEY = ["inventory", "material-requests"] as const;

export function useMaterialRequests(status?: MaterialRequestStatus) {
  const qs = status ? `?status=${status}` : "";
  return useQuery<MaterialRequestOut[]>({
    queryKey: [...MR_KEY, status ?? "ALL"],
    queryFn: () => apiFetch<MaterialRequestOut[]>(`/inventory/material-requests${qs}`),
  });
}

export function useMaterialRequest(id: string | null) {
  return useQuery<MaterialRequestOut>({
    queryKey: [...MR_KEY, "detail", id],
    queryFn: () => apiFetch<MaterialRequestOut>(`/inventory/material-requests/${id}`),
    enabled: id != null,
  });
}

export function useCreateMaterialRequest() {
  const qc = useQueryClient();
  return useMutation<MaterialRequestOut, ApiError, MaterialRequestCreate>({
    mutationFn: (body) =>
      apiFetch<MaterialRequestOut>("/inventory/material-requests", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: MR_KEY }),
  });
}

function _mrAction(action: "submit" | "approve" | "reject" | "reserve" | "close" | "cancel") {
  return function useAction() {
    const qc = useQueryClient();
    return useMutation<MaterialRequestOut, ApiError, string>({
      mutationFn: (id) =>
        apiFetch<MaterialRequestOut>(`/inventory/material-requests/${id}/${action}`, {
          method: "POST",
        }),
      onSuccess: () => qc.invalidateQueries({ queryKey: MR_KEY }),
    });
  };
}

export const useSubmitMaterialRequest = _mrAction("submit");
export const useApproveMaterialRequest = _mrAction("approve");
export const useRejectMaterialRequest = _mrAction("reject");
export const useReserveMaterialRequest = _mrAction("reserve");
export const useCloseMaterialRequest = _mrAction("close");
export const useCancelMaterialRequest = _mrAction("cancel");

export function useIssueMaterialRequest() {
  const qc = useQueryClient();
  return useMutation<
    MaterialRequestOut,
    ApiError,
    { id: string; issues: MaterialRequestIssueLine[] }
  >({
    mutationFn: ({ id, issues }) =>
      apiFetch<MaterialRequestOut>(`/inventory/material-requests/${id}/issue`, {
        method: "POST",
        body: { issues },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: MR_KEY }),
  });
}

export function useAddMaterialRequestLine() {
  const qc = useQueryClient();
  return useMutation<
    MaterialRequestLineOut,
    ApiError,
    MaterialRequestLineCreate & { material_request_id: string }
  >({
    mutationFn: (body) =>
      apiFetch<MaterialRequestLineOut>("/inventory/material-request-lines", {
        method: "POST", body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: MR_KEY }),
  });
}

export const useDeleteMaterialRequest = _makeDelete(
  "inventory/material-requests", ["inventory", "material-requests"],
);


// ============================================================
//  MMI-X — Production Order → auto Material Request
// ============================================================

export interface RequestMaterialsBody {
  request_from_location_id: string;
  supply_from_location_id?: string;
  machine_id?: string;
  number?: string;
}

export function useRequestMaterialsFromOrder() {
  const qc = useQueryClient();
  return useMutation<
    MaterialRequestOut,
    ApiError,
    { id: string; body: RequestMaterialsBody }
  >({
    mutationFn: ({ id, body }) =>
      apiFetch<MaterialRequestOut>(
        `/production/orders/${id}/request-materials`,
        { method: "POST", body },
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: MR_KEY }),
  });
}


// ============================================================
//  MMI-C — Stock Counts workflow
// ============================================================

export type StockCountStatus =
  | "PLANNED" | "IN_COUNT" | "FROZEN" | "VARIANCE_REVIEW"
  | "APPROVED" | "POSTED" | "CLOSED" | "CANCELLED";

export type StockCountScope = "FULL" | "CYCLE" | "BLIND";

export interface StockCountOut {
  id: string;
  number: string;
  location_id: string;
  scope: StockCountScope;
  status: StockCountStatus;
  freeze_stock: boolean;
  planned_at: string | null;
  counted_at: string | null;
  posted_at: string | null;
  notes: string | null;
}

export interface StockCountLineOut {
  id: string;
  stock_count_id: string;
  product_variant_id: string;
  lot_id: string | null;
  system_qty: string;
  counted_qty: string | null;
  variance_qty: string | null;
  primary_uom_id: string;
}

export interface StockCountCreate {
  number: string;
  location_id: string;
  scope?: StockCountScope;
  notes?: string;
}

export interface StockCountLineCreate {
  stock_count_id: string;
  product_variant_id: string;
  lot_id?: string;
  system_qty: string;
  counted_qty?: string;
  primary_uom_id: string;
}

const SC_KEY = ["inventory", "stock-counts"] as const;
const SCL_KEY = ["inventory", "stock-count-lines"] as const;

export function useStockCounts() {
  return useQuery<StockCountOut[]>({
    queryKey: SC_KEY,
    queryFn: () => apiFetch<StockCountOut[]>("/inventory/stock-counts"),
  });
}

export function useStockCountLines() {
  return useQuery<StockCountLineOut[]>({
    queryKey: SCL_KEY,
    queryFn: () => apiFetch<StockCountLineOut[]>("/inventory/stock-count-lines"),
  });
}

export function useCreateStockCount() {
  const qc = useQueryClient();
  return useMutation<StockCountOut, ApiError, StockCountCreate>({
    mutationFn: (body) =>
      apiFetch<StockCountOut>("/inventory/stock-counts", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: SC_KEY }),
  });
}

export function useCreateStockCountLine() {
  const qc = useQueryClient();
  return useMutation<StockCountLineOut, ApiError, StockCountLineCreate>({
    mutationFn: (body) =>
      apiFetch<StockCountLineOut>("/inventory/stock-count-lines", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: SCL_KEY }),
  });
}

export function useUpdateStockCountLine() {
  const qc = useQueryClient();
  // MMI-UX1: patch shape widened so callers can also restamp
  // ``variance_qty`` when editing ``counted_qty`` after reopen.
  return useMutation<
    StockCountLineOut,
    ApiError,
    { id: string; patch: Partial<StockCountLineCreate> & { variance_qty?: string } }
  >({
    mutationFn: ({ id, patch }) =>
      apiFetch<StockCountLineOut>(`/inventory/stock-count-lines/${id}`, {
        method: "PATCH", body: patch,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: SCL_KEY }),
  });
}

function _scAction(action: "start" | "review" | "approve" | "post" | "close" | "cancel" | "reopen") {
  return function useAction() {
    const qc = useQueryClient();
    return useMutation<StockCountOut, ApiError, string>({
      mutationFn: (id) =>
        apiFetch<StockCountOut>(`/inventory/stock-counts/${id}/${action}`, {
          method: "POST",
        }),
      onSuccess: () => {
        qc.invalidateQueries({ queryKey: SC_KEY });
        qc.invalidateQueries({ queryKey: SCL_KEY });
      },
    });
  };
}

export const useStartStockCount = _scAction("start");
export const useReviewStockCount = _scAction("review");
export const useApproveStockCount = _scAction("approve");
export const usePostStockCount = _scAction("post");
export const useCloseStockCount = _scAction("close");
export const useCancelStockCount = _scAction("cancel");
export const useReopenStockCount = _scAction("reopen");


// ============================================================
//  MMI-A masters — Item Categories + Reorder Policies (MMI-UX1)
// ============================================================

export interface ItemCategoryOut {
  id: string;
  code: string;
  name: string;
  industry_domain: BusinessDomain;
  parent_id: string | null;
  default_issue_mode: "MANUAL" | "RESERVATION" | "BACKFLUSH";
  default_rotation_policy: "FIFO" | "FEFO" | "MANUAL";
  is_active: boolean;
}

export interface ItemCategoryIn {
  code: string;
  name: string;
  industry_domain?: BusinessDomain;
  parent_id?: string;
  default_issue_mode?: "MANUAL" | "RESERVATION" | "BACKFLUSH";
  default_rotation_policy?: "FIFO" | "FEFO" | "MANUAL";
  is_active?: boolean;
}

const IC_KEY = ["inventory", "item-categories"] as const;

export function useItemCategories() {
  return useQuery<ItemCategoryOut[]>({
    queryKey: IC_KEY,
    queryFn: () => apiFetch<ItemCategoryOut[]>("/inventory/item-categories"),
  });
}

export function useCreateItemCategory() {
  const qc = useQueryClient();
  return useMutation<ItemCategoryOut, ApiError, ItemCategoryIn>({
    mutationFn: (body) =>
      apiFetch<ItemCategoryOut>("/inventory/item-categories", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: IC_KEY }),
  });
}

export const useUpdateItemCategory = _makeUpdate<ItemCategoryOut>(
  "inventory/item-categories", ["inventory", "item-categories"],
);
export const useDeleteItemCategory = _makeDelete(
  "inventory/item-categories", ["inventory", "item-categories"],
);


export interface ReorderPolicyOut {
  id: string;
  product_variant_id: string;
  location_id: string | null;
  min_qty: string;
  max_qty: string | null;
  reorder_qty: string;
  reorder_uom_id: string | null;
  lead_time_days: number | null;
  safety_stock_qty: string;
  replenishment_type: "PURCHASE" | "TRANSFER" | "PRODUCTION";
  is_active: boolean;
}

export interface ReorderPolicyIn {
  product_variant_id: string;
  location_id?: string;
  min_qty: string;
  max_qty?: string;
  reorder_qty: string;
  reorder_uom_id?: string;
  lead_time_days?: number;
  safety_stock_qty?: string;
  replenishment_type?: "PURCHASE" | "TRANSFER" | "PRODUCTION";
  is_active?: boolean;
}

const RP_KEY = ["inventory", "reorder-policies"] as const;

export function useReorderPolicies() {
  return useQuery<ReorderPolicyOut[]>({
    queryKey: RP_KEY,
    queryFn: () => apiFetch<ReorderPolicyOut[]>("/inventory/reorder-policies"),
  });
}

export function useCreateReorderPolicy() {
  const qc = useQueryClient();
  return useMutation<ReorderPolicyOut, ApiError, ReorderPolicyIn>({
    mutationFn: (body) =>
      apiFetch<ReorderPolicyOut>("/inventory/reorder-policies", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: RP_KEY }),
  });
}

export const useUpdateReorderPolicy = _makeUpdate<ReorderPolicyOut>(
  "inventory/reorder-policies", ["inventory", "reorder-policies"],
);
export const useDeleteReorderPolicy = _makeDelete(
  "inventory/reorder-policies", ["inventory", "reorder-policies"],
);


// ============================================================
//  MMI-D — Stock Adjustment + Wastage Declaration workflow
// ============================================================

export type StockAdjustmentType =
  | "STOCK_VARIANCE" | "WASTAGE" | "EXPIRY" | "DAMAGE" | "EXCESS" | "SHORTAGE";

export type StockAdjustmentStatus =
  | "DRAFT" | "SUBMITTED" | "APPROVED" | "REJECTED" | "POSTED" | "CANCELLED";

export interface StockAdjustmentLineOut {
  id: string;
  stock_adjustment_doc_id: string;
  line_no: number;
  product_variant_id: string;
  lot_id: string | null;
  qty_delta: string;
  primary_uom_id: string;
  inventory_txn_id: string | null;
  notes: string | null;
}

export interface StockAdjustmentOut {
  id: string;
  number: string;
  adjustment_type: StockAdjustmentType;
  status: StockAdjustmentStatus;
  location_id: string;
  reason_code: string | null;
  notes: string | null;
  source_doc_type: string | null;
  source_doc_id: string | null;
  requested_by_user_id: string | null;
  approved_by_user_id: string | null;
  requested_at: string | null;
  approved_at: string | null;
  posted_at: string | null;
  lines: StockAdjustmentLineOut[];
}

export interface StockAdjustmentLineCreate {
  product_variant_id: string;
  qty_delta: string;
  primary_uom_id: string;
  lot_id?: string;
  notes?: string;
}

export interface StockAdjustmentCreate {
  number: string;
  adjustment_type?: StockAdjustmentType;
  location_id: string;
  reason_code?: string;
  notes?: string;
  lines: StockAdjustmentLineCreate[];
}

function _adjHooks(surface: "adjustments" | "wastage-declarations") {
  const key = ["inventory", surface] as const;

  const useList = () =>
    useQuery<StockAdjustmentOut[]>({
      queryKey: key,
      queryFn: () => apiFetch<StockAdjustmentOut[]>(`/inventory/${surface}`),
    });

  const useCreate = () => {
    const qc = useQueryClient();
    return useMutation<StockAdjustmentOut, ApiError, StockAdjustmentCreate>({
      mutationFn: (body) =>
        apiFetch<StockAdjustmentOut>(`/inventory/${surface}`, { method: "POST", body }),
      onSuccess: () => qc.invalidateQueries({ queryKey: key }),
    });
  };

  const makeAction = (action: "submit" | "approve" | "reject" | "post" | "cancel") =>
    function useAction() {
      const qc = useQueryClient();
      return useMutation<StockAdjustmentOut, ApiError, string>({
        mutationFn: (id) =>
          apiFetch<StockAdjustmentOut>(`/inventory/${surface}/${id}/${action}`, {
            method: "POST",
          }),
        onSuccess: () => qc.invalidateQueries({ queryKey: key }),
      });
    };

  return {
    useList,
    useCreate,
    useSubmit: makeAction("submit"),
    useApprove: makeAction("approve"),
    useReject: makeAction("reject"),
    usePost: makeAction("post"),
    useCancel: makeAction("cancel"),
  };
}

export const adjustments = _adjHooks("adjustments");
export const wastage = _adjHooks("wastage-declarations");


// ============================================================
//  MMI-E — Reservations + BoM/Recipe explosion
// ============================================================

export type ReservationStatus =
  | "ACTIVE" | "PARTIALLY_ISSUED" | "CLOSED" | "RELEASED";

export interface ReservationOut {
  id: string;
  product_variant_id: string;
  location_id: string;
  lot_id: string | null;
  reserved_qty: string;
  issued_qty: string;
  primary_uom_id: string;
  status: ReservationStatus;
  source_doc_type: string;
  source_doc_id: string;
  source_line_id: string | null;
  notes: string | null;
}

export function useReservations(params?: {
  status?: ReservationStatus;
  variant_id?: string;
  location_id?: string;
}) {
  const qp = new URLSearchParams();
  if (params?.status) qp.set("status", params.status);
  if (params?.variant_id) qp.set("variant_id", params.variant_id);
  if (params?.location_id) qp.set("location_id", params.location_id);
  const qs = qp.toString();
  return useQuery<ReservationOut[]>({
    queryKey: ["inventory", "reservations", qs],
    queryFn: () =>
      apiFetch<ReservationOut[]>(`/inventory/reservations${qs ? "?" + qs : ""}`),
  });
}

export function useReleaseReservation() {
  const qc = useQueryClient();
  return useMutation<ReservationOut, ApiError, string>({
    mutationFn: (id) =>
      apiFetch<ReservationOut>(`/inventory/reservations/${id}/release`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["inventory", "reservations"] });
      qc.invalidateQueries({ queryKey: ["inventory", "balances"] });
    },
  });
}


export type BomExplosionRunMode = "SIMULATION" | "COMMITTED";
export type BomExplosionRunStatus = "DRAFT" | "COMPLETED" | "FAILED";

export interface BomExplosionLineOut {
  id: string;
  bom_explosion_run_id: string;
  depth: number;
  parent_variant_id: string | null;
  component_variant_id: string;
  gross_required_qty: string;
  net_required_qty: string;
  available_qty: string;
  shortage_qty: string;
  primary_uom_id: string;
  explosion_path: string;
  has_own_bom: boolean;
}

export interface BomExplosionRunOut {
  id: string;
  number: string;
  source_doc_type: string | null;
  source_doc_id: string | null;
  top_variant_id: string;
  top_qty: string;
  top_uom_id: string;
  location_id: string | null;
  run_mode: BomExplosionRunMode;
  status: BomExplosionRunStatus;
  max_depth: number;
  notes: string | null;
  ran_at: string | null;
  lines: BomExplosionLineOut[];
}

export interface BomExplosionRunCreate {
  number: string;
  top_variant_id: string;
  top_qty: string;
  top_uom_id: string;
  location_id?: string;
  run_mode?: BomExplosionRunMode;
  max_depth?: number;
  notes?: string;
}

const BOM_RUN_KEY = ["inventory", "bom-explosions"] as const;

export function useBomExplosionRuns() {
  return useQuery<BomExplosionRunOut[]>({
    queryKey: BOM_RUN_KEY,
    queryFn: () => apiFetch<BomExplosionRunOut[]>("/inventory/bom-explosions"),
  });
}

export function useCreateBomExplosion() {
  const qc = useQueryClient();
  return useMutation<BomExplosionRunOut, ApiError, BomExplosionRunCreate>({
    mutationFn: (body) =>
      apiFetch<BomExplosionRunOut>("/inventory/bom-explosions", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: BOM_RUN_KEY }),
  });
}

export function useExecuteBomExplosion() {
  const qc = useQueryClient();
  return useMutation<BomExplosionRunOut, ApiError, string>({
    mutationFn: (id) =>
      apiFetch<BomExplosionRunOut>(`/inventory/bom-explosions/${id}/execute`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: BOM_RUN_KEY }),
  });
}


// ============================================================
//  MMI-F — FIFO valuation layers
// ============================================================

export type ValuationMethod = "FIFO" | "WEIGHTED_AVG" | "STANDARD";

export interface ValuationLayerOut {
  id: string;
  product_variant_id: string;
  location_id: string;
  lot_id: string | null;
  source_txn_id: string;
  receipt_qty: string;
  remaining_qty: string;
  unit_cost: string;
  currency_code: string;
  valuation_method: ValuationMethod;
  primary_uom_id: string;
}

export interface ValuationLegOut {
  id: string;
  valuation_layer_id: string;
  consuming_txn_id: string;
  qty: string;
  unit_cost: string;
  cogs_amount: string;
}

export interface CogsForTxn {
  consuming_txn_id: string;
  total_qty: string;
  total_cogs: string;
  currency_code: string;
  legs: ValuationLegOut[];
}

export function useValuationLayers(params?: {
  variant_id?: string;
  location_id?: string;
  open_only?: boolean;
}) {
  const qp = new URLSearchParams();
  if (params?.variant_id) qp.set("variant_id", params.variant_id);
  if (params?.location_id) qp.set("location_id", params.location_id);
  if (params?.open_only !== undefined) qp.set("open_only", String(params.open_only));
  const qs = qp.toString();
  return useQuery<ValuationLayerOut[]>({
    queryKey: ["inventory", "valuation", "layers", qs],
    queryFn: () =>
      apiFetch<ValuationLayerOut[]>(`/inventory/valuation/layers${qs ? "?" + qs : ""}`),
  });
}

export function useCogsForTxn(txn_id: string | null) {
  return useQuery<CogsForTxn>({
    queryKey: ["inventory", "valuation", "cogs", txn_id],
    queryFn: () => apiFetch<CogsForTxn>(`/inventory/valuation/cogs/${txn_id}`),
    enabled: txn_id != null,
  });
}


// ============================================================
//  MMI-G — Replenishment suggestions
// ============================================================

export type ReplenishmentStatus =
  | "NEW" | "ACKNOWLEDGED" | "CONVERTED" | "SUPPRESSED";
export type ReplenishmentUrgency = "MEDIUM" | "HIGH" | "CRITICAL";

export interface ReplenishmentSuggestionOut {
  id: string;
  reorder_policy_id: string;
  product_variant_id: string;
  location_id: string | null;
  on_hand_qty: string;
  reserved_qty: string;
  available_qty: string;
  min_qty: string;
  safety_stock_qty: string;
  trigger_qty: string;
  target_qty: string;
  suggested_qty: string;
  primary_uom_id: string;
  replenishment_type: "PURCHASE" | "TRANSFER" | "PRODUCTION";
  status: ReplenishmentStatus;
  urgency: ReplenishmentUrgency;
  computed_at: string;
  acknowledged_at: string | null;
  acknowledged_by_user_id: string | null;
  converted_at: string | null;
  converted_to_doc_type: string | null;
  converted_to_doc_id: string | null;
  notes: string | null;
}

export interface ReplenishmentRefreshOut {
  policies_evaluated: number;
  suggestions_created: number;
  suggestions_updated: number;
  suggestions_resolved: number;
}

const REPLEN_KEY = ["inventory", "replenishment"] as const;

export function useReplenishmentSuggestions(params?: {
  status?: ReplenishmentStatus;
  urgency?: ReplenishmentUrgency;
}) {
  const qp = new URLSearchParams();
  if (params?.status) qp.set("status", params.status);
  if (params?.urgency) qp.set("urgency", params.urgency);
  const qs = qp.toString();
  return useQuery<ReplenishmentSuggestionOut[]>({
    queryKey: [...REPLEN_KEY, qs],
    queryFn: () =>
      apiFetch<ReplenishmentSuggestionOut[]>(
        `/inventory/replenishment/suggestions${qs ? "?" + qs : ""}`,
      ),
  });
}

export function useRefreshReplenishment() {
  const qc = useQueryClient();
  return useMutation<ReplenishmentRefreshOut, ApiError, void>({
    mutationFn: () =>
      apiFetch<ReplenishmentRefreshOut>(`/inventory/replenishment/refresh`, {
        method: "POST",
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: REPLEN_KEY }),
  });
}

function _replenAction(
  action: "acknowledge" | "suppress",
) {
  return function useAction() {
    const qc = useQueryClient();
    return useMutation<ReplenishmentSuggestionOut, ApiError, string>({
      mutationFn: (id) =>
        apiFetch<ReplenishmentSuggestionOut>(
          `/inventory/replenishment/suggestions/${id}/${action}`,
          { method: "POST" },
        ),
      onSuccess: () => qc.invalidateQueries({ queryKey: REPLEN_KEY }),
    });
  };
}

export const useAcknowledgeReplenishment = _replenAction("acknowledge");
export const useSuppressReplenishment = _replenAction("suppress");

export function useConvertReplenishment() {
  const qc = useQueryClient();
  return useMutation<
    ReplenishmentSuggestionOut,
    ApiError,
    { id: string; converted_to_doc_type: string; converted_to_doc_id: string; notes?: string }
  >({
    mutationFn: ({ id, ...body }) =>
      apiFetch<ReplenishmentSuggestionOut>(
        `/inventory/replenishment/suggestions/${id}/convert`,
        { method: "POST", body },
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: REPLEN_KEY }),
  });
}


// ============================================================
//  MMI-H — QR scan + voice
// ============================================================

export type QrLabelKind = "LOT" | "LOCATION" | "HANDLING_UNIT" | "VARIANT";

export interface QrLabelOut {
  id: string;
  code: string;
  kind: QrLabelKind;
  lot_id: string | null;
  location_id: string | null;
  handling_unit_id: string | null;
  product_variant_id: string | null;
  label: string | null;
  is_active: boolean;
}

export interface ScanResolveOut {
  code: string;
  kind: QrLabelKind;
  entity_id: string;
  label: string | null;
  context: Record<string, unknown>;
}

export interface ScanReceiveBody {
  location_code: string;
  variant_code: string;
  qty: string;
  primary_uom_code: string;
  unit_cost?: string;
  currency_code?: string;
  lot_code?: string;
  note?: string;
}

export interface ScanIssueBody {
  material_request_number: string;
  line_no: number;
  qty: string;
  lot_code?: string;
}

export interface ScanCountBody {
  stock_count_number: string;
  location_code: string;
  variant_code: string;
  counted_qty: string;
  primary_uom_code: string;
  lot_code?: string;
}

export interface VoiceProposedAction {
  transcript: string;
  action: "receive" | "issue" | "count" | null;
  confidence: number;
  parameters: Record<string, string | number>;
  needs: string[];
  error: string | null;
}

const QR_KEY = ["inventory", "qr-labels"] as const;

export function useQrLabels(kind?: QrLabelKind) {
  const qs = kind ? `?kind=${kind}` : "";
  return useQuery<QrLabelOut[]>({
    queryKey: [...QR_KEY, kind ?? "ALL"],
    queryFn: () => apiFetch<QrLabelOut[]>(`/inventory/qr-labels${qs}`),
  });
}

export function useGenerateQrLabels() {
  const qc = useQueryClient();
  return useMutation<
    QrLabelOut[],
    ApiError,
    { kind: QrLabelKind; entity_ids: string[]; label_prefix?: string }
  >({
    mutationFn: (body) =>
      apiFetch<QrLabelOut[]>("/inventory/qr-labels/generate", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: QR_KEY }),
  });
}

export function useScanResolve() {
  return useMutation<ScanResolveOut, ApiError, { code: string }>({
    mutationFn: (body) =>
      apiFetch<ScanResolveOut>("/inventory/scan/resolve", { method: "POST", body }),
  });
}

export function useScanReceive() {
  const qc = useQueryClient();
  return useMutation<unknown, ApiError, ScanReceiveBody>({
    mutationFn: (body) =>
      apiFetch<unknown>("/inventory/scan/receive", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inventory"] }),
  });
}

export function useScanIssue() {
  const qc = useQueryClient();
  return useMutation<unknown, ApiError, ScanIssueBody>({
    mutationFn: (body) =>
      apiFetch<unknown>("/inventory/scan/issue", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inventory"] }),
  });
}

export function useScanCount() {
  const qc = useQueryClient();
  return useMutation<unknown, ApiError, ScanCountBody>({
    mutationFn: (body) =>
      apiFetch<unknown>("/inventory/scan/count", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inventory"] }),
  });
}

export function useVoiceParse() {
  return useMutation<VoiceProposedAction, ApiError, { transcript: string; locale?: string }>({
    mutationFn: (body) =>
      apiFetch<VoiceProposedAction>("/inventory/voice/parse", { method: "POST", body }),
  });
}

export function useVoiceExecute() {
  const qc = useQueryClient();
  return useMutation<
    unknown, ApiError,
    { action: "receive" | "issue" | "count"; parameters: Record<string, unknown> }
  >({
    mutationFn: (body) =>
      apiFetch<unknown>("/inventory/voice/execute", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inventory"] }),
  });
}


// ============================================================
//  MMI-I — Purchase Orders + Gemini PO OCR
// ============================================================

export type PoStatus = "DRAFT" | "CONFIRMED" | "RECEIVING" | "CLOSED" | "CANCELLED";

export interface PurchaseOrderOut {
  id: string;
  number: string;
  supplier_id: string;
  rfq_id: string | null;
  plant_id: string | null;
  currency: string;
  status: PoStatus;
  expected_delivery: string | null;
  total_amount: string;
  notes: string | null;
}

export interface PoLineOut {
  id: string;
  purchase_order_id: string;
  sequence: number;
  product_variant_id: string;
  qty_ordered: string;
  qty_received: string;
  uom_id: string;
  unit_price: string;
  line_total: string;
  incoming_qc_required: boolean;
}

const PO_KEY = ["purchasing", "purchase-orders"] as const;
const POL_KEY = ["purchasing", "po-lines"] as const;

export function usePurchaseOrders() {
  return useQuery<PurchaseOrderOut[]>({
    queryKey: PO_KEY,
    queryFn: () => apiFetch<PurchaseOrderOut[]>("/purchasing/purchase-orders"),
  });
}

export function usePoLines() {
  return useQuery<PoLineOut[]>({
    queryKey: POL_KEY,
    queryFn: () => apiFetch<PoLineOut[]>("/purchasing/po-lines"),
  });
}


// --- OCR scan ---------------------------------------------------------------

export interface PoOcrProposedLine {
  sequence: number;
  product_variant_id: string | null;
  variant_code: string | null;
  supplier_part_number: string | null;
  description: string | null;
  qty_ordered: string | null;
  uom_id: string | null;
  uom_code: string | null;
  unit_price: string | null;
  line_total: string | null;
}

export interface PoOcrProposed {
  number: string;
  supplier_id: string | null;
  supplier_code: string | null;
  supplier_name: string | null;
  currency: string;
  order_date: string | null;
  expected_delivery: string | null;
  notes: string | null;
  extracted_total: string | null;
  lines: PoOcrProposedLine[];
}

export interface PoOcrScanResult {
  proposed: PoOcrProposed;
  needs: string[];
  confidence: number;
  raw: Record<string, unknown> | null;
}

/**
 * Multipart upload — sidesteps `apiFetch` (which sets a
 * JSON content-type). Mirrors the auth + error-shape logic.
 */
async function _multipartUpload<T>(path: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  const tok = (typeof window !== "undefined")
    ? sessionStorage.getItem("v2d.session.token")
    : null;
  const base = (import.meta as unknown as { env: { VITE_API_BASE?: string } }).env
    .VITE_API_BASE ?? "/api/v1";
  const headers: Record<string, string> = {};
  if (tok) headers["Authorization"] = `Bearer ${tok}`;
  const res = await fetch(`${base}${path}`, { method: "POST", headers, body: form });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = (await res.json()) as { detail?: string | { message?: string } };
      if (typeof body.detail === "string") message = body.detail;
      else if (body.detail?.message) message = body.detail.message;
    } catch {
      /* keep default */
    }
    throw new ApiError(res.status, "po.ocr.error", message);
  }
  return (await res.json()) as T;
}

export function usePoOcrScan() {
  return useMutation<PoOcrScanResult, ApiError, File>({
    mutationFn: (file) => _multipartUpload<PoOcrScanResult>("/purchasing/po/ocr-scan", file),
  });
}

export function useCreatePoFromOcr() {
  const qc = useQueryClient();
  return useMutation<PurchaseOrderOut, ApiError, PoOcrProposed>({
    mutationFn: (body) =>
      apiFetch<PurchaseOrderOut>("/purchasing/po/from-ocr", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: PO_KEY }),
  });
}


// ============================================================
//  MMI-GRN — Gate Entry + Goods Receipt + per-line QA approve
// ============================================================

export type GateEntryReceiptType = "COURIER" | "PERSON" | "GOODS";
export type GateEntryStatus =
  | "NEW"
  | "ACKNOWLEDGED"
  | "GRN_CREATED"
  | "CLOSED"
  | "CANCELLED";

export interface GateEntryIn {
  number: string;
  receipt_type?: GateEntryReceiptType;
  plant_id?: string | null;
  supplier_id?: string | null;
  supplier_customer?: string | null;
  bill_dc_da_no?: string | null;
  bill_date?: string | null;
  vehicle_no?: string | null;
  no_of_items?: number | null;
  notes?: string | null;
}

export interface GateEntryOut extends Required<Omit<GateEntryIn, "no_of_items">> {
  id: string;
  no_of_items: number | null;
  status: GateEntryStatus;
  entry_at: string | null;
  acknowledged_at: string | null;
  acknowledged_by_user_id: string | null;
  closed_at: string | null;
}

const GATE_KEY = ["purchasing", "gate-entries"] as const;
const GRN_KEY = ["purchasing", "grns"] as const;
const GRN_LINE_KEY = ["purchasing", "grn-lines"] as const;

export function useGateEntries() {
  return useQuery<GateEntryOut[]>({
    queryKey: GATE_KEY,
    queryFn: () => apiFetch<GateEntryOut[]>("/purchasing/gate-entries"),
  });
}

export function useCreateGateEntry() {
  const qc = useQueryClient();
  return useMutation<GateEntryOut, ApiError, GateEntryIn>({
    mutationFn: (body) =>
      apiFetch<GateEntryOut>("/purchasing/gate-entries", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: GATE_KEY }),
  });
}

export function useGateTransition(
  action: "acknowledge" | "close" | "cancel",
) {
  const qc = useQueryClient();
  return useMutation<GateEntryOut, ApiError, string>({
    mutationFn: (gateId) =>
      apiFetch<GateEntryOut>(
        `/purchasing/gate-entries/${gateId}/${action}`,
        { method: "POST" },
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: GATE_KEY }),
  });
}

export type GrnStatus = "DRAFT" | "POSTED" | "CANCELLED";
export type GrnLineItemStatus = "PENDING" | "ACCEPTED" | "REJECTED";

export interface GrnIn {
  number: string;
  purchase_order_id?: string | null;
  supplier_id: string;
  received_at_location_id: string;
  received_date?: string | null;
  status?: GrnStatus;
  notes?: string | null;
  gate_entry_id?: string | null;
  supplier_reference?: string | null;
  dc_invoice_no?: string | null;
  invoice_date?: string | null;
  order_reference_no?: string | null;
}

export interface GrnOut extends Required<Omit<GrnIn, "purchase_order_id">> {
  id: string;
  purchase_order_id: string | null;
}

export interface GrnLineIn {
  grn_id: string;
  sequence: number;
  po_line_id?: string | null;
  product_variant_id: string;
  qty_primary: string;
  primary_uom_id: string;
  description?: string | null;
  supplier_batch?: string | null;
  shade?: string | null;
  needs_incoming_qc?: boolean;
}

export interface GrnLineOut extends GrnLineIn {
  id: string;
  excess_qty: string | null;
  item_status: GrnLineItemStatus;
  lot_id: string | null;
  inventory_txn_id: string | null;
}

export function useGrns() {
  return useQuery<GrnOut[]>({
    queryKey: GRN_KEY,
    queryFn: () => apiFetch<GrnOut[]>("/purchasing/grns"),
  });
}

export function useGrnLines() {
  return useQuery<GrnLineOut[]>({
    queryKey: GRN_LINE_KEY,
    queryFn: () => apiFetch<GrnLineOut[]>("/purchasing/grn-lines"),
  });
}

export function useCreateGrn() {
  const qc = useQueryClient();
  return useMutation<GrnOut, ApiError, GrnIn>({
    mutationFn: (body) =>
      apiFetch<GrnOut>("/purchasing/grns", { method: "POST", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: GRN_KEY });
      qc.invalidateQueries({ queryKey: GATE_KEY });
    },
  });
}

export function useCreateGrnLine() {
  const qc = useQueryClient();
  return useMutation<GrnLineOut, ApiError, GrnLineIn>({
    mutationFn: (body) =>
      apiFetch<GrnLineOut>("/purchasing/grn-lines", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: GRN_LINE_KEY }),
  });
}

export interface QaApproveUnit {
  package_type: string;
  quantity: string;
  uom_code: string;
  supplier_reference_code?: string | null;
  qr_code?: string | null;
}

export interface QaApproveBody {
  store_location_id: string;
  batch_code?: string | null;
  manufacture_date?: string | null;
  expiry_date?: string | null;
  shade?: string | null;
  lot_no?: string | null;
  unit_cost?: string | null;
  currency_code?: string | null;
  units?: QaApproveUnit[];
  reject_reason?: string | null;
}

export interface QaApproveResult {
  grn_id: string;
  line_id: string;
  item_status: GrnLineItemStatus;
  lot_id: string | null;
  inventory_txn_id: string | null;
  handling_unit_ids: string[];
  qr_label_codes: string[];
  grn_status_after: GrnStatus;
}

export function useQaApproveLine() {
  const qc = useQueryClient();
  return useMutation<
    QaApproveResult, ApiError,
    { grnId: string; lineId: string; body: QaApproveBody }
  >({
    mutationFn: ({ grnId, lineId, body }) =>
      apiFetch<QaApproveResult>(
        `/purchasing/grns/${grnId}/lines/${lineId}/qa-approve`,
        { method: "POST", body },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: GRN_KEY });
      qc.invalidateQueries({ queryKey: GRN_LINE_KEY });
      qc.invalidateQueries({ queryKey: GATE_KEY });
      qc.invalidateQueries({ queryKey: PO_KEY });
      qc.invalidateQueries({ queryKey: POL_KEY });
      qc.invalidateQueries({ queryKey: ["inventory"] });
    },
  });
}


// ============================================================
//  MMI-GRN-OCR — derive GRN from gate, doc upload, Gemini scan,
//  patch lines.
// ============================================================

export interface CreateGrnFromGateBody {
  number?: string | null;
  received_at_location_id: string;
  received_date?: string | null;
  supplier_reference?: string | null;
  dc_invoice_no?: string | null;
  invoice_date?: string | null;
  order_reference_no?: string | null;
  notes?: string | null;
}

export function useCreateGrnFromGate() {
  const qc = useQueryClient();
  return useMutation<
    GrnOut, ApiError,
    { gateId: string; body: CreateGrnFromGateBody }
  >({
    mutationFn: ({ gateId, body }) =>
      apiFetch<GrnOut>(
        `/purchasing/gate-entries/${gateId}/create-grn`,
        { method: "POST", body },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: GATE_KEY });
      qc.invalidateQueries({ queryKey: GRN_KEY });
    },
  });
}

export type GrnDocumentKind =
  | "INVOICE" | "PACKING_LIST" | "DELIVERY_CHALLAN"
  | "TEST_CERTIFICATE" | "OTHER";

export type GrnDocumentOcrStatus =
  | "NOT_REQUESTED" | "PENDING" | "RUNNING" | "DONE" | "FAILED";

export interface GrnDocumentOut {
  id: string;
  grn_id: string | null;
  gate_entry_id: string | null;
  kind: GrnDocumentKind;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  bucket: string;
  object_key: string;
  url: string;
  uploaded_by_user_id: string | null;
  ocr_status: GrnDocumentOcrStatus;
  ocr_confidence: string | null;
}

export function useGrnDocuments(grnId: string | null) {
  return useQuery<GrnDocumentOut[]>({
    enabled: !!grnId,
    queryKey: ["purchasing", "grns", grnId, "documents"],
    queryFn: () => apiFetch<GrnDocumentOut[]>(
      `/purchasing/grns/${grnId}/documents`,
    ),
  });
}

async function _multipartGrnUpload<T>(
  path: string,
  file: File,
  fields: Record<string, string>,
): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  for (const [k, v] of Object.entries(fields)) {
    if (v != null && v !== "") form.append(k, v);
  }
  const tok = (typeof window !== "undefined")
    ? sessionStorage.getItem("v2d.session.token")
    : null;
  const base = (import.meta as unknown as { env: { VITE_API_BASE?: string } }).env
    .VITE_API_BASE ?? "/api/v1";
  const headers: Record<string, string> = {};
  if (tok) headers["Authorization"] = `Bearer ${tok}`;
  const res = await fetch(`${base}${path}`, { method: "POST", headers, body: form });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = (await res.json()) as { detail?: string | { message?: string } };
      if (typeof body.detail === "string") message = body.detail;
      else if (body.detail?.message) message = body.detail.message;
    } catch {
      /* keep default */
    }
    throw new ApiError(res.status, "grn.ocr.error", message);
  }
  return (await res.json()) as T;
}

export function useUploadGrnDocument(grnId: string) {
  const qc = useQueryClient();
  return useMutation<
    GrnDocumentOut, ApiError,
    { file: File; kind: GrnDocumentKind }
  >({
    mutationFn: ({ file, kind }) =>
      _multipartGrnUpload<GrnDocumentOut>(
        `/purchasing/grns/${grnId}/documents`,
        file, { kind },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["purchasing", "grns", grnId, "documents"] });
    },
  });
}

export interface GrnOcrProposedLine {
  sequence: number;
  product_variant_id: string | null;
  variant_code: string | null;
  supplier_part_number: string | null;
  description: string | null;
  qty: string | null;
  uom_id: string | null;
  uom_code: string | null;
  unit_price: string | null;
  line_total: string | null;
}

export interface GrnOcrProposed {
  number: string;
  supplier_id: string | null;
  supplier_code: string | null;
  supplier_name: string | null;
  dc_invoice_no: string | null;
  invoice_date: string | null;
  received_at_location_id: string | null;
  notes: string | null;
  extracted_total: string | null;
  lines: GrnOcrProposedLine[];
}

export interface GrnOcrScanResult {
  proposed: GrnOcrProposed;
  needs: string[];
  confidence: number;
  raw: Record<string, unknown> | null;
  document_id: string | null;
}

export function useGrnOcrScan() {
  return useMutation<
    GrnOcrScanResult, ApiError,
    { file: File; kind: GrnDocumentKind; gateEntryId?: string | null }
  >({
    mutationFn: ({ file, kind, gateEntryId }) =>
      _multipartGrnUpload<GrnOcrScanResult>(
        `/purchasing/grn/ocr-scan`,
        file,
        {
          kind,
          ...(gateEntryId ? { gate_entry_id: gateEntryId } : {}),
        },
      ),
  });
}

export function useCreateGrnFromOcr() {
  const qc = useQueryClient();
  return useMutation<
    GrnOut, ApiError,
    {
      proposed: GrnOcrProposed;
      gate_entry_id?: string | null;
      source_document_id?: string | null;
    }
  >({
    mutationFn: (body) =>
      apiFetch<GrnOut>("/purchasing/grn/from-ocr", { method: "POST", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: GRN_KEY });
      qc.invalidateQueries({ queryKey: GRN_LINE_KEY });
      qc.invalidateQueries({ queryKey: GATE_KEY });
    },
  });
}

export interface GrnPatchBody {
  received_at_location_id?: string;
  received_date?: string | null;
  notes?: string | null;
  supplier_reference?: string | null;
  dc_invoice_no?: string | null;
  invoice_date?: string | null;
  order_reference_no?: string | null;
}

export function usePatchGrn() {
  const qc = useQueryClient();
  return useMutation<GrnOut, ApiError, { grnId: string; patch: GrnPatchBody }>({
    mutationFn: ({ grnId, patch }) =>
      apiFetch<GrnOut>(`/purchasing/grns/${grnId}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: GRN_KEY }),
  });
}

export interface GrnLinePatchBody {
  sequence?: number;
  product_variant_id?: string;
  qty_primary?: string;
  primary_uom_id?: string;
  description?: string | null;
  supplier_batch?: string | null;
  shade?: string | null;
  needs_incoming_qc?: boolean;
  po_line_id?: string | null;
}

export function usePatchGrnLine() {
  const qc = useQueryClient();
  return useMutation<GrnLineOut, ApiError, { lineId: string; patch: GrnLinePatchBody }>({
    mutationFn: ({ lineId, patch }) =>
      apiFetch<GrnLineOut>(`/purchasing/grn-lines/${lineId}`, { method: "PATCH", body: patch }),
    onSuccess: () => qc.invalidateQueries({ queryKey: GRN_LINE_KEY }),
  });
}

export function useDeleteGrnLine() {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (lineId) =>
      apiFetch<void>(`/purchasing/grn-lines/${lineId}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: GRN_LINE_KEY }),
  });
}
