/**
 * Phase M1 — axis + axis-value editor for a Style.
 *
 * Each axis carries a list of values; the size matrix on the
 * detail page is the cartesian product of these values.
 *
 * The editor is intentionally compact: one row per axis + a
 * comma-separated list of value codes. Add an axis with kind
 * (COLOR / SIZE / FIT / LENGTH / CUSTOM) and the bulk-add value
 * input creates one StyleAxisValue per token.
 */

import { useMemo, useState } from "react";

import {
  StyleAxisOut,
  useCreateStyleAxis,
  useCreateStyleAxisValue,
  useStyleAxes,
  useStyleAxisValues,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";

interface Props {
  styleId: string;
}

const AXIS_KINDS = ["SIZE", "COLOR", "FIT", "LENGTH", "CUSTOM"] as const;

export function StyleAxisEditor({ styleId }: Props) {
  const axes = useStyleAxes(styleId);
  const allValues = useStyleAxisValues();
  const createAxis = useCreateStyleAxis();
  const createValue = useCreateStyleAxisValue();
  const toast = useToast();

  const [newKind, setNewKind] = useState<(typeof AXIS_KINDS)[number]>("SIZE");
  const [newCode, setNewCode] = useState("SIZE");
  const [newName, setNewName] = useState("Size");

  const valuesByAxisId = useMemo(() => {
    const m = new Map<string, typeof allValues.data>();
    for (const v of allValues.data ?? []) {
      const arr = m.get(v.style_axis_id) ?? [];
      arr.push(v);
      m.set(v.style_axis_id, arr);
    }
    return m;
  }, [allValues.data]);

  async function addAxis() {
    if (!newCode || !newName) return;
    try {
      await createAxis.mutateAsync({
        style_id: styleId,
        kind: newKind,
        code: newCode,
        name: newName,
        sequence: (axes.data?.length ?? 0) * 10 + 10,
      });
      toast.success(`Axis ${newCode} added.`);
      setNewCode(newKind === "SIZE" ? "SIZE" : "");
      setNewName(newKind === "SIZE" ? "Size" : "");
    } catch (e) {
      toast.errorFromApi(e);
    }
  }

  async function bulkAddValues(axis: StyleAxisOut, csv: string) {
    const tokens = csv
      .split(/[,;\s]+/)
      .map((t) => t.trim())
      .filter(Boolean);
    if (tokens.length === 0) return;
    const existingCodes = new Set(
      (valuesByAxisId.get(axis.id) ?? []).map((v) => v.code),
    );
    let added = 0;
    for (const tok of tokens) {
      if (existingCodes.has(tok)) continue;
      try {
        await createValue.mutateAsync({
          style_axis_id: axis.id,
          code: tok,
          name: tok,
          sequence: ((valuesByAxisId.get(axis.id) ?? []).length + added) * 10 + 10,
        });
        added += 1;
      } catch {
        // skip failures (duplicates etc.); next iteration continues
      }
    }
    toast.success(`Added ${added} value(s) to axis ${axis.code}.`);
  }

  const sortedAxes = [...(axes.data ?? [])].sort((a, b) => a.sequence - b.sequence);

  return (
    <div className="space-y-3">
      <div className="rounded-md border border-slate-200 bg-slate-50 p-2">
        <div className="text-xs font-medium text-slate-600">Add axis</div>
        <div className="mt-1 flex flex-wrap gap-2">
          <select
            value={newKind}
            onChange={(e) => {
              const v = e.target.value as (typeof AXIS_KINDS)[number];
              setNewKind(v);
              setNewCode(v);
              setNewName(v.charAt(0) + v.slice(1).toLowerCase());
            }}
            className="h-8 rounded-md border border-slate-300 bg-white px-2 text-xs"
          >
            {AXIS_KINDS.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
          <Input
            value={newCode}
            onChange={(e) => setNewCode(e.target.value)}
            placeholder="code"
            className="h-8 w-32"
          />
          <Input
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="name"
            className="h-8 w-40"
          />
          <Button
            size="sm"
            disabled={createAxis.isPending}
            onClick={addAxis}
          >
            + Add axis
          </Button>
        </div>
      </div>

      {sortedAxes.length === 0 ? (
        <p className="rounded-md border border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
          No axes yet. Add an axis (e.g. SIZE) above, then bulk-add its values
          to build the matrix.
        </p>
      ) : (
        <ul className="space-y-2">
          {sortedAxes.map((axis) => (
            <AxisRow
              key={axis.id}
              axis={axis}
              values={(valuesByAxisId.get(axis.id) ?? []).slice().sort((a, b) => a.sequence - b.sequence)}
              onBulkAdd={(csv) => bulkAddValues(axis, csv)}
            />
          ))}
        </ul>
      )}
    </div>
  );
}

function AxisRow({
  axis,
  values,
  onBulkAdd,
}: {
  axis: StyleAxisOut;
  values: { id: string; code: string; name: string }[];
  onBulkAdd: (csv: string) => void;
}) {
  const [csv, setCsv] = useState("");
  return (
    <li className="rounded-md border border-slate-200 bg-white p-2 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <span className="rounded-sm bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
            {axis.kind}
          </span>{" "}
          <strong className="font-mono">{axis.code}</strong>{" "}
          <span className="text-slate-500">· {axis.name}</span>
        </div>
        <div className="text-slate-500">
          {values.length} value{values.length === 1 ? "" : "s"}
        </div>
      </div>
      {values.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1">
          {values.map((v) => (
            <span
              key={v.id}
              className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px]"
            >
              {v.code}
            </span>
          ))}
        </div>
      )}
      <div className="mt-2 flex gap-2">
        <Input
          value={csv}
          onChange={(e) => setCsv(e.target.value)}
          placeholder="Add values, comma-separated (e.g. S, M, L, XL)"
          className="h-8 flex-1"
        />
        <Button
          size="sm"
          variant="outline"
          disabled={!csv.trim()}
          onClick={() => {
            onBulkAdd(csv);
            setCsv("");
          }}
        >
          Add values
        </Button>
      </div>
    </li>
  );
}
