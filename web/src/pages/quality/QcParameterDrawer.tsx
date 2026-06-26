/**
 * Phase 3k — QC parameter editor drawer.
 *
 * One row per parameter with inline edits committed on blur. Add /
 * delete via the +Add button + per-row × button. Ordering follows
 * ``sequence`` ascending; the inspector can renumber by editing the
 * Seq column.
 */

import { useEffect, useState } from "react";

import {
  QcParameterOut,
  QcParamDataType,
  useCreateQcParameter,
  useDeleteQcParameter,
  useQcParameters,
  useUpdateQcParameter,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";

const DATA_TYPES: QcParamDataType[] = ["NUMBER", "BOOL", "ENUM", "STRING"];

export function QcParameterDrawer({
  planId,
  planCode,
  open,
  onClose,
}: {
  planId: string | undefined;
  planCode: string;
  open: boolean;
  onClose: () => void;
}) {
  const params = useQcParameters(planId);
  const create = useCreateQcParameter();
  const update = useUpdateQcParameter();
  const remove = useDeleteQcParameter();
  const toast = useToast();

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={`Parameters · ${planCode}`}
      subtitle="Set targets, limits, and which parameters are critical for the plan's verdict."
    >
      <table className="min-w-full text-sm">
        <thead>
          <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
            <th className="px-2 py-2">Seq</th>
            <th className="px-2 py-2">Code</th>
            <th className="px-2 py-2">Name</th>
            <th className="px-2 py-2">Type</th>
            <th className="px-2 py-2">Target</th>
            <th className="px-2 py-2">Lower</th>
            <th className="px-2 py-2">Upper</th>
            <th className="px-2 py-2">Critical</th>
            <th className="px-2 py-2">{""}</th>
          </tr>
        </thead>
        <tbody>
          {params.data?.map((p) => (
            <ParameterRow
              key={p.id}
              row={p}
              onPatch={async (patch) => {
                try {
                  await update.mutateAsync({ id: p.id, planId: p.qc_plan_id, patch });
                } catch (err) {
                  toast.errorFromApi(err);
                }
              }}
              onDelete={async () => {
                try {
                  await remove.mutateAsync({ id: p.id, planId: p.qc_plan_id });
                  toast.success("Removed.");
                } catch (err) {
                  toast.errorFromApi(err);
                }
              }}
            />
          ))}
          {(params.data?.length ?? 0) === 0 && (
            <tr>
              <td colSpan={9} className="px-2 py-6 text-center text-slate-400">
                No parameters on this plan.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      <div className="mt-4 border-t border-slate-100 pt-4">
        <NewParameterRow
          planId={planId!}
          existingMaxSeq={Math.max(0, ...(params.data ?? []).map((p) => p.sequence))}
          onCreate={async (body) => {
            try {
              await create.mutateAsync(body);
              toast.success("Added.");
            } catch (err) {
              toast.errorFromApi(err);
            }
          }}
        />
      </div>
    </Drawer>
  );
}

function ParameterRow({
  row,
  onPatch,
  onDelete,
}: {
  row: QcParameterOut;
  onPatch: (patch: Partial<QcParameterOut>) => Promise<void>;
  onDelete: () => Promise<void>;
}) {
  const [draft, setDraft] = useState(row);
  // Re-sync when the upstream row changes (e.g. after another window
  // edited the same row and a poll brought in fresh data).
  useEffect(() => setDraft(row), [row]);

  function commit<K extends keyof QcParameterOut>(field: K, value: QcParameterOut[K]) {
    if (draft[field] === value) return;
    void onPatch({ [field]: value } as Partial<QcParameterOut>);
  }

  return (
    <tr className="border-t border-slate-100">
      <td className="px-2 py-1 w-16">
        <Input
          inputMode="numeric"
          value={String(draft.sequence)}
          onChange={(e) => setDraft({ ...draft, sequence: Number(e.target.value) || 0 })}
          onBlur={() => commit("sequence", draft.sequence)}
          className="h-8"
        />
      </td>
      <td className="px-2 py-1">
        <span className="text-xs text-slate-400">{draft.code}</span>
      </td>
      <td className="px-2 py-1">
        <Input
          value={draft.name}
          onChange={(e) => setDraft({ ...draft, name: e.target.value })}
          onBlur={() => commit("name", draft.name)}
          className="h-8"
        />
      </td>
      <td className="px-2 py-1">
        <select
          value={draft.data_type}
          onChange={(e) => {
            const v = e.target.value as QcParamDataType;
            setDraft({ ...draft, data_type: v });
            void onPatch({ data_type: v });
          }}
          className="h-8 rounded-md border border-slate-300 bg-white px-2 text-sm"
        >
          {DATA_TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
      </td>
      <td className="px-2 py-1">
        <Input
          value={draft.target_value ?? ""}
          onChange={(e) => setDraft({ ...draft, target_value: e.target.value })}
          onBlur={() => commit("target_value", draft.target_value || null)}
          className="h-8"
        />
      </td>
      <td className="px-2 py-1 w-24">
        <Input
          inputMode="decimal"
          value={draft.lower_limit ?? ""}
          onChange={(e) => setDraft({ ...draft, lower_limit: e.target.value })}
          onBlur={() => commit("lower_limit", draft.lower_limit || null)}
          className="h-8"
        />
      </td>
      <td className="px-2 py-1 w-24">
        <Input
          inputMode="decimal"
          value={draft.upper_limit ?? ""}
          onChange={(e) => setDraft({ ...draft, upper_limit: e.target.value })}
          onBlur={() => commit("upper_limit", draft.upper_limit || null)}
          className="h-8"
        />
      </td>
      <td className="px-2 py-1 text-center">
        <input
          type="checkbox"
          checked={draft.is_critical}
          onChange={(e) => {
            setDraft({ ...draft, is_critical: e.target.checked });
            void onPatch({ is_critical: e.target.checked });
          }}
        />
      </td>
      <td className="px-2 py-1 text-right">
        <Button size="sm" variant="ghost" onClick={onDelete}>
          ✕
        </Button>
      </td>
    </tr>
  );
}

function NewParameterRow({
  planId,
  existingMaxSeq,
  onCreate,
}: {
  planId: string;
  existingMaxSeq: number;
  onCreate: (body: {
    qc_plan_id: string;
    sequence: number;
    code: string;
    name: string;
    data_type: QcParamDataType;
    target_value?: string;
    lower_limit?: string;
    upper_limit?: string;
    is_critical?: boolean;
  }) => Promise<void>;
}) {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [dataType, setDataType] = useState<QcParamDataType>("NUMBER");

  async function submit() {
    if (!code || !name) return;
    await onCreate({
      qc_plan_id: planId,
      sequence: existingMaxSeq + 10,
      code,
      name,
      data_type: dataType,
    });
    setCode("");
    setName("");
  }

  return (
    <div className="flex items-end gap-2">
      <label className="block flex-1 text-xs">
        <span className="mb-1 block text-slate-500">Code</span>
        <Input value={code} onChange={(e) => setCode(e.target.value)} className="h-8" />
      </label>
      <label className="block flex-[2] text-xs">
        <span className="mb-1 block text-slate-500">Name</span>
        <Input value={name} onChange={(e) => setName(e.target.value)} className="h-8" />
      </label>
      <label className="block w-32 text-xs">
        <span className="mb-1 block text-slate-500">Type</span>
        <select
          value={dataType}
          onChange={(e) => setDataType(e.target.value as QcParamDataType)}
          className="h-8 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
        >
          {DATA_TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
      </label>
      <Button size="sm" onClick={submit} disabled={!code || !name}>
        Add
      </Button>
    </div>
  );
}
