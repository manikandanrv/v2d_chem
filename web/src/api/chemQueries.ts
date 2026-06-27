/**
 * V2D-CHM — TanStack Query hooks for the Specialty Chemicals suite
 * (formulation, batch, QA release; regulatory / CTS / lab added in C2).
 * Hand-written against the FastAPI endpoints under /api/v1/{formulation,
 * batch,qa-release,regulatory,cts,lab}.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "./client";

// ---- shared types -------------------------------------------------------
export interface FormulaMaster {
  id: string;
  code: string;
  name: string;
  market_segment: string | null;
  product_family: string | null;
  product_variant_id: string | null;
  status: string;
  description: string | null;
}

export interface FormulaRevision {
  id: string;
  formula_master_id: string;
  rev_no: number;
  status: string;
  confidentiality: string;
  effective_from: string | null;
  effective_to: string | null;
  base_qty: string;
  base_uom_id: string | null;
  target_actives_pct: string | null;
  target_ph: string | null;
  notes: string | null;
}

export interface FormulaComponent {
  id: string;
  formula_revision_id: string;
  sequence: number;
  component_variant_id: string;
  percent: string;
  tolerance_pct: string | null;
  addition_phase: string | null;
  is_active_ingredient: boolean;
}

export interface FormulaApproval {
  id: string;
  formula_revision_id: string;
  role: string;
  decision: string;
  decided_at: string | null;
  comment: string | null;
}

export interface RevisionDetail {
  revision: FormulaRevision;
  components: FormulaComponent[];
  parameters: { id: string; code: string; target: string | null; unit: string | null }[];
  approvals: FormulaApproval[];
}

export interface BatchOrder {
  id: string;
  number: string;
  formula_revision_id: string;
  product_variant_id: string | null;
  target_qty: string;
  status: string;
  output_lot_id: string | null;
  actual_yield_qty: string | null;
}

export interface QaRelease {
  id: string;
  number: string;
  batch_order_id: string | null;
  lot_id: string | null;
  specification_id: string | null;
  status: string;
  decided_at: string | null;
  notes: string | null;
}

export interface CoaDocument {
  id: string;
  number: string;
  lot_id: string | null;
  issued_to: string | null;
  issued_at: string;
  status: string;
}

// ---- Formulation --------------------------------------------------------
export function useFormulaMasters() {
  return useQuery<FormulaMaster[]>({
    queryKey: ["fml-masters"],
    queryFn: () => apiFetch<FormulaMaster[]>("/formulation/formula-masters"),
  });
}

export function useCreateFormulaMaster() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<FormulaMaster>) =>
      apiFetch<FormulaMaster>("/formulation/formula-masters", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["fml-masters"] }),
  });
}

export function useFormulaRevisions(masterId: string | null) {
  return useQuery<FormulaRevision[]>({
    queryKey: ["fml-revisions", masterId],
    enabled: !!masterId,
    queryFn: () => apiFetch<FormulaRevision[]>(`/formulation/formula-masters/${masterId}/revisions`),
  });
}

export function useRevisionDetail(revId: string | null) {
  return useQuery<RevisionDetail>({
    queryKey: ["fml-revision-detail", revId],
    enabled: !!revId,
    queryFn: () => apiFetch<RevisionDetail>(`/formulation/revisions/${revId}`),
  });
}

export function useCreateRevision(masterId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch<FormulaRevision>(`/formulation/formula-masters/${masterId}/revisions`, { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["fml-revisions", masterId] }),
  });
}

export function useSubmitRevision() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (revId: string) => apiFetch<FormulaRevision>(`/formulation/revisions/${revId}/submit`, { method: "POST" }),
    onSuccess: (_d, revId) => qc.invalidateQueries({ queryKey: ["fml-revision-detail", revId] }),
  });
}

export function useRecordApproval() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ revId, role, decision }: { revId: string; role: string; decision: string }) =>
      apiFetch<FormulaRevision>(`/formulation/revisions/${revId}/approvals`, {
        method: "POST",
        body: { role, decision },
      }),
    onSuccess: (_d, { revId }) => qc.invalidateQueries({ queryKey: ["fml-revision-detail", revId] }),
  });
}

export function useAddComponent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch<FormulaComponent>("/formulation/components", { method: "POST", body }),
    onSuccess: (_d, body) =>
      qc.invalidateQueries({ queryKey: ["fml-revision-detail", (body as { formula_revision_id: string }).formula_revision_id] }),
  });
}

// ---- Batch --------------------------------------------------------------
export function useBatchOrders() {
  return useQuery<BatchOrder[]>({
    queryKey: ["batch-orders"],
    queryFn: () => apiFetch<BatchOrder[]>("/batch/orders"),
  });
}

export function useCreateBatchFromFormula() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch<BatchOrder>("/batch/orders/from-formula", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["batch-orders"] }),
  });
}

export function useCloseBatch() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ orderId, body }: { orderId: string; body: Record<string, unknown> }) =>
      apiFetch<BatchOrder>(`/batch/orders/${orderId}/close`, { method: "POST", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["batch-orders"] });
      qc.invalidateQueries({ queryKey: ["qa-releases"] });
    },
  });
}

// ---- QA release ---------------------------------------------------------
export function useQaReleases() {
  return useQuery<QaRelease[]>({
    queryKey: ["qa-releases"],
    queryFn: () => apiFetch<QaRelease[]>("/qa-release/releases"),
  });
}

export function useStartTesting() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (relId: string) => apiFetch<QaRelease>(`/qa-release/releases/${relId}/start-testing`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["qa-releases"] }),
  });
}

export function useDecideRelease() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ relId, decision, notes }: { relId: string; decision: string; notes?: string }) =>
      apiFetch<QaRelease>(`/qa-release/releases/${relId}/decide`, { method: "POST", body: { decision, notes } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["qa-releases"] }),
  });
}

export function useGenerateCoa() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ relId, issued_to }: { relId: string; issued_to?: string }) =>
      apiFetch<CoaDocument>(`/qa-release/releases/${relId}/coa`, { method: "POST", body: { issued_to } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["qa-releases"] }),
  });
}

// ---- LAB (experimentation) ------------------------------------------------
export interface LabProject {
  id: string;
  code: string;
  name: string;
  market_segment: string | null;
  product_family: string | null;
  status: string;
}

export interface ExperimentRun {
  id: string;
  number: string;
  project_id: string | null;
  hypothesis: string | null;
  status: string;
  outcome: string | null;
}

export function useLabProjects() {
  return useQuery<LabProject[]>({
    queryKey: ["lab-projects"],
    queryFn: () => apiFetch<LabProject[]>("/lab/projects"),
  });
}

export function useExperimentRuns() {
  return useQuery<ExperimentRun[]>({
    queryKey: ["lab-runs"],
    queryFn: () => apiFetch<ExperimentRun[]>("/lab/experiment-runs"),
  });
}

// ---- REG (regulatory) -----------------------------------------------------
export interface ControlledDocument {
  id: string;
  code: string;
  title: string;
  doc_type: string;
  product_variant_id: string | null;
  status: string;
}

export function useControlledDocuments() {
  return useQuery<ControlledDocument[]>({
    queryKey: ["reg-documents"],
    queryFn: () => apiFetch<ControlledDocument[]>("/regulatory/documents"),
  });
}

// ---- CTS (technical service) ----------------------------------------------
export interface Complaint {
  id: string;
  number: string;
  customer_id: string;
  lot_id: string | null;
  issue_type: string;
  severity: string;
  status: string;
}

export interface ComplaintSummary {
  total: number;
  by_status: Record<string, number>;
  by_severity: Record<string, number>;
}

export function useComplaints() {
  return useQuery<Complaint[]>({
    queryKey: ["cts-complaints"],
    queryFn: () => apiFetch<Complaint[]>("/cts/complaints"),
  });
}

export function useComplaintSummary() {
  return useQuery<ComplaintSummary>({
    queryKey: ["cts-complaint-summary"],
    queryFn: () => apiFetch<ComplaintSummary>("/cts/analytics/complaint-summary"),
  });
}

// ---- CAI (embedded AI) ----------------------------------------------------
export interface AiRecommendation {
  id: string;
  number: string;
  source_kind: string;
  title: string;
  summary: string | null;
  payload: Record<string, unknown>;
  confidence: string | null;
  status: string;
}

export function useRecommendations(params?: { status?: string; source_kind?: string }) {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.source_kind) qs.set("source_kind", params.source_kind);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return useQuery<AiRecommendation[]>({
    queryKey: ["chem-ai-recs", params?.status ?? "", params?.source_kind ?? ""],
    queryFn: () => apiFetch<AiRecommendation[]>(`/chem-ai/recommendations${suffix}`),
  });
}

export function useDecideRecommendation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ recId, decision, note }: { recId: string; decision: string; note?: string }) =>
      apiFetch<AiRecommendation>(`/chem-ai/recommendations/${recId}/decide`, {
        method: "POST",
        body: { decision, note },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["chem-ai-recs"] }),
  });
}

// ---- Specialty analytics (Phase C4) ---------------------------------------
export interface SpecialtyAnalytics {
  batch_yield_by_family: { family: string; batches: number; avg_yield_pct: number }[];
  first_pass_qa: { approved: number; blocked: number; first_pass_rate_pct: number | null };
  coa_turnaround: { coa_count: number; avg_turnaround_hours: number | null };
  retest_exposure: { retest_due: number; expired: number };
  trial_to_commercial: { trials: number; transferred_scaleups: number; conversion_pct: number | null };
}

export function useSpecialtyAnalytics() {
  return useQuery<SpecialtyAnalytics>({
    queryKey: ["chem-specialty-analytics"],
    queryFn: () => apiFetch<SpecialtyAnalytics>("/chem-ai/analytics/specialty"),
  });
}
