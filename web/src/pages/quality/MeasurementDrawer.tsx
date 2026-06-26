/**
 * Phase 3k — measurement entry drawer.
 *
 * Loads the inspection's bound QC plan, lists its parameters (in
 * ``sequence`` order), and pre-fills any prior measurements. The
 * inspector edits one or more rows + clicks Save → bulk upsert
 * lands them in a single transaction with auto-verdicts applied
 * server-side.
 *
 * The verdict column shows the inspector's chosen value; when they
 * leave it on "auto" the server fills it in from limits. Critical
 * parameters get a small red dot so the inspector knows which rows
 * gate the lot.
 */

import { useEffect, useMemo, useState } from "react";

import {
  InspectionLotOut,
  QcParameterOut,
  useInspectionResults,
  useQcParameters,
  useUpsertInspectionResults,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";

interface DraftRow {
  qc_parameter_id: string;
  parameter_code: string;
  data_type: QcParameterOut["data_type"];
  measured_text?: string;
  measured_number?: string;
  measured_bool?: boolean;
  /** "auto" → no verdict sent, server picks from limits. */
  verdict: "auto" | "OK" | "NOT_OK" | "NOT_APPLICABLE";
  notes?: string;
  is_critical: boolean;
  target_value: string | null;
  lower_limit: string | null;
  upper_limit: string | null;
  existingId?: string;
}

const VERDICT_VARIANT: Record<string, "default" | "active" | "pending" | "revoked"> = {
  OK: "active",
  NOT_OK: "revoked",
  NOT_APPLICABLE: "pending",
  auto: "default",
};

export function MeasurementDrawer({
  inspection,
  open,
  onClose,
}: {
  inspection: InspectionLotOut | null;
  open: boolean;
  onClose: () => void;
}) {
  const planId = inspection?.qc_plan_id ?? undefined;
  const params = useQcParameters(planId);
  const results = useInspectionResults(open ? inspection?.id : undefined);
  const upsert = useUpsertInspectionResults();
  const toast = useToast();

  const [draft, setDraft] = useState<DraftRow[]>([]);

  // Sync the draft from server data each time the drawer opens or
  // the underlying parameter / result lists change.
  useEffect(() => {
    if (!open || !inspection) return;
    const byParam = new Map(results.data?.map((r) => [r.qc_parameter_id, r]) ?? []);
    const rows: DraftRow[] = (params.data ?? []).map((p) => {
      const existing = byParam.get(p.id);
      return {
        qc_parameter_id: p.id,
        parameter_code: p.code,
        data_type: p.data_type,
        measured_text: existing?.measured_text ?? undefined,
        measured_number: existing?.measured_number ?? undefined,
        measured_bool: existing?.measured_bool ?? undefined,
        verdict: (existing?.verdict as DraftRow["verdict"]) ?? "auto",
        notes: existing?.notes ?? undefined,
        is_critical: p.is_critical,
        target_value: p.target_value,
        lower_limit: p.lower_limit,
        upper_limit: p.upper_limit,
        existingId: existing?.id,
      };
    });
    setDraft(rows);
  }, [open, inspection, params.data, results.data]);

  const summary = useMemo(() => {
    let ok = 0;
    let notOk = 0;
    for (const r of draft) {
      if (r.verdict === "OK") ok += 1;
      if (r.verdict === "NOT_OK") notOk += 1;
    }
    return { ok, notOk, total: draft.length };
  }, [draft]);

  function update(idx: number, patch: Partial<DraftRow>) {
    setDraft((rows) => rows.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  }

  async function save() {
    if (!inspection) return;
    const items = draft
      .filter(
        (r) =>
          r.measured_text !== undefined ||
          r.measured_number !== undefined ||
          r.measured_bool !== undefined ||
          r.verdict !== "auto" ||
          r.notes,
      )
      .map((r) => ({
        id: r.existingId,
        qc_parameter_id: r.qc_parameter_id,
        parameter_code: r.parameter_code,
        measured_text: r.measured_text,
        measured_number: r.measured_number,
        measured_bool: r.measured_bool,
        verdict: r.verdict === "auto" ? undefined : r.verdict,
        notes: r.notes,
      }));
    try {
      await upsert.mutateAsync({ inspectionLotId: inspection.id, items });
      toast.success(`Saved ${items.length} measurements.`);
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={`Measurements · ${inspection?.number ?? ""}`}
      subtitle={
        inspection?.qc_plan_id
          ? `Bound to plan; auto-verdict fills in OK / NOT_OK from limits when verdict is left on "auto".`
          : "No QC plan bound to this inspection — bind one to load parameters."
      }
      footer={
        <div className="flex items-center justify-between">
          <div className="text-xs text-slate-500">
            {summary.ok} OK · {summary.notOk} NOT_OK · {summary.total - summary.ok - summary.notOk} other
          </div>
          <div className="flex gap-2">
            <Button variant="outline" onClick={onClose}>
              Close
            </Button>
            <Button onClick={save} disabled={upsert.isPending || !inspection?.qc_plan_id}>
              {upsert.isPending ? "Saving…" : "Save measurements"}
            </Button>
          </div>
        </div>
      }
    >
      {!inspection?.qc_plan_id ? (
        <p className="text-sm text-slate-500">No bound QC plan.</p>
      ) : (params.data?.length ?? 0) === 0 ? (
        <p className="text-sm text-slate-500">
          The bound plan has no parameters yet. Edit the plan to add some, then come back.
        </p>
      ) : (
        <table className="min-w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-2 py-2">Parameter</th>
              <th className="px-2 py-2">Limits</th>
              <th className="px-2 py-2">Measurement</th>
              <th className="px-2 py-2">Verdict</th>
            </tr>
          </thead>
          <tbody>
            {draft.map((r, i) => (
              <tr key={r.qc_parameter_id} className="border-t border-slate-100">
                <td className="px-2 py-2">
                  <div className="flex items-center gap-1">
                    {r.is_critical && (
                      <span
                        className="inline-block h-2 w-2 rounded-full bg-rose-500"
                        title="Critical parameter"
                      />
                    )}
                    <span className="font-medium">{r.parameter_code}</span>
                  </div>
                  <div className="text-[11px] text-slate-400">{r.data_type}</div>
                </td>
                <td className="px-2 py-2 text-xs text-slate-500">
                  {r.target_value ? <>target {r.target_value}</> : null}
                  {r.lower_limit && (
                    <>
                      {r.target_value ? " · " : ""}
                      ≥ {r.lower_limit}
                    </>
                  )}
                  {r.upper_limit && (
                    <>
                      {(r.target_value || r.lower_limit) ? " · " : ""}
                      ≤ {r.upper_limit}
                    </>
                  )}
                </td>
                <td className="px-2 py-2">
                  <MeasureInput row={r} onChange={(patch) => update(i, patch)} />
                </td>
                <td className="px-2 py-2">
                  <div className="flex items-center gap-2">
                    <select
                      value={r.verdict}
                      onChange={(e) => update(i, { verdict: e.target.value as DraftRow["verdict"] })}
                      className="h-8 rounded-md border border-slate-300 bg-white px-2 text-xs"
                    >
                      <option value="auto">auto</option>
                      <option value="OK">OK</option>
                      <option value="NOT_OK">NOT_OK</option>
                      <option value="NOT_APPLICABLE">N/A</option>
                    </select>
                    {r.verdict !== "auto" && (
                      <Badge variant={VERDICT_VARIANT[r.verdict]}>{r.verdict}</Badge>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Drawer>
  );
}

function MeasureInput({
  row,
  onChange,
}: {
  row: DraftRow;
  onChange: (patch: Partial<DraftRow>) => void;
}) {
  if (row.data_type === "BOOL") {
    return (
      <select
        value={row.measured_bool === undefined ? "" : row.measured_bool ? "true" : "false"}
        onChange={(e) =>
          onChange({
            measured_bool:
              e.target.value === "" ? undefined : e.target.value === "true",
          })
        }
        className="h-8 rounded-md border border-slate-300 bg-white px-2 text-xs"
      >
        <option value="">—</option>
        <option value="true">true</option>
        <option value="false">false</option>
      </select>
    );
  }
  if (row.data_type === "NUMBER") {
    return (
      <Input
        inputMode="decimal"
        value={row.measured_number ?? ""}
        onChange={(e) =>
          onChange({ measured_number: e.target.value === "" ? undefined : e.target.value })
        }
        className="h-8 w-32"
      />
    );
  }
  return (
    <Input
      value={row.measured_text ?? ""}
      onChange={(e) =>
        onChange({ measured_text: e.target.value === "" ? undefined : e.target.value })
      }
      className="h-8"
    />
  );
}
