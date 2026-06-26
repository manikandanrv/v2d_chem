/**
 * V2D-AID · Loom-state QA — LS4 web surface.
 *
 * Two-pane layout:
 *   left  — roll list (filterable by grade/status) + "+ New roll" CTA
 *   right — selected roll: meta · defect log · add-defect inline form
 *           · live points + grade preview · finalize button
 *
 * Backed by the LS3 endpoints in app.modules.quality.router.
 */

import { useMemo, useState } from "react";

import {
  computeDefectPointsClient,
  rollAreaSqYd,
  useAddFabricDefects,
  useDefectCatalog,
  useFabricDefectsByInspection,
  useFinalizeLoomState,
  useLoomStateInspections,
  useLots,
  useStartLoomStateInspection,
  type LoomStateInspection,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { Suite } from "@/features/branding";

const GRADE_FILTERS: Array<"" | "A" | "B" | "C" | "REJECT"> = [
  "",
  "A",
  "B",
  "C",
  "REJECT",
];

// Common textile defect codes (used as the dropdown when the catalog
// table is empty). Tenants can extend via POST /quality/defect-catalog.
const FALLBACK_DEFECT_CODES: string[] = [
  "SLUB",
  "BROKEN_END",
  "BROKEN_PICK",
  "OIL_STAIN",
  "KNOT",
  "HOLE",
  "MISSING_PICK",
  "SHADE_BAR",
  "BIRDSEYE",
  "SLOUGH_OFF",
];

export function LoomStatePage() {
  const toast = useToast();

  const [filterGrade, setFilterGrade] = useState<"" | "A" | "B" | "C" | "REJECT">("");
  const [filterStatus, setFilterStatus] = useState<"" | "IN_PROGRESS" | "PASSED" | "FAILED">("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showStart, setShowStart] = useState(false);

  const inspections = useLoomStateInspections({
    grade: filterGrade || undefined,
    status: filterStatus || undefined,
  });

  const selected = useMemo<LoomStateInspection | null>(
    () => inspections.data?.find((i) => i.id === selectedId) ?? null,
    [inspections.data, selectedId],
  );

  return (
    <section className="space-y-4">
      <header className="flex items-end justify-between">
        <div>
          <div className="flex items-center gap-2">
            <span className="rounded bg-brand-50 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-brand-700">
              {Suite.AID}
            </span>
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
              Loom-state QA · 4-point grading
            </h1>
          </div>
          <p className="mt-1 text-sm text-slate-500">
            Per-roll fabric inspection. Add defects, the system computes the
            penalty, normalises by area (per 100 sq.yd), and emits a grade
            (A · B · C · REJECT) that tags the inventory lot.
          </p>
        </div>
        <Button onClick={() => setShowStart(true)}>+ New roll</Button>
      </header>

      <div className="flex gap-2 text-sm">
        <FilterPill
          label="Grade"
          value={filterGrade}
          options={GRADE_FILTERS}
          onChange={(v) => setFilterGrade(v as typeof filterGrade)}
        />
        <FilterPill
          label="Status"
          value={filterStatus}
          options={["", "IN_PROGRESS", "PASSED", "FAILED"]}
          onChange={(v) => setFilterStatus(v as typeof filterStatus)}
        />
      </div>

      <div className="grid grid-cols-12 gap-4">
        <aside className="col-span-12 lg:col-span-4">
          <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
            <div className="border-b border-slate-200 px-3 py-2 text-xs uppercase tracking-wider text-slate-500">
              {inspections.data?.length ?? 0} rolls
            </div>
            <ul className="max-h-[60vh] overflow-y-auto">
              {inspections.isLoading && (
                <li className="px-3 py-3 text-sm text-slate-400">Loading…</li>
              )}
              {inspections.data?.length === 0 && (
                <li className="px-3 py-3 text-sm text-slate-400">
                  No rolls match the current filters.
                </li>
              )}
              {inspections.data?.map((row) => (
                <li
                  key={row.id}
                  className={`cursor-pointer border-b border-slate-100 px-3 py-2 text-sm transition-colors ${
                    selectedId === row.id ? "bg-brand-50" : "hover:bg-slate-50"
                  }`}
                  onClick={() => setSelectedId(row.id)}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-slate-900">
                      {row.roll_number ?? row.number}
                    </span>
                    <GradePill grade={row.final_grade} status={row.status} />
                  </div>
                  <div className="mt-0.5 flex items-center gap-2 text-[11px] text-slate-500">
                    <span>{row.length_m ?? "?"}m × {row.width_cm ?? "?"}cm</span>
                    {row.total_points !== null && (
                      <span>· {row.total_points} pts</span>
                    )}
                    {row.points_per_100sqyd !== null && (
                      <span>· {row.points_per_100sqyd}/100 sq.yd</span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </aside>

        <div className="col-span-12 lg:col-span-8">
          {!selected ? (
            <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50/50 p-8 text-center text-sm text-slate-500">
              Select a roll on the left, or click <strong>+ New roll</strong> to start an inspection.
            </div>
          ) : (
            <RollDetail key={selected.id} insp={selected} />
          )}
        </div>
      </div>

      {showStart && (
        <StartRollModal
          onClose={() => setShowStart(false)}
          onCreated={(id) => {
            setSelectedId(id);
            setShowStart(false);
            toast.success("Inspection opened");
          }}
        />
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------

function GradePill({
  grade,
  status,
}: {
  grade: LoomStateInspection["final_grade"];
  status: LoomStateInspection["status"];
}) {
  if (!grade) {
    const tone =
      status === "IN_PROGRESS"
        ? "bg-amber-100 text-amber-700"
        : status === "CANCELLED"
          ? "bg-slate-100 text-slate-500"
          : "bg-slate-100 text-slate-500";
    return (
      <span className={`rounded px-1.5 py-0.5 text-[10px] font-mono uppercase ${tone}`}>
        {status}
      </span>
    );
  }
  const palette: Record<string, string> = {
    A: "bg-emerald-100 text-emerald-700 ring-1 ring-emerald-200",
    B: "bg-lime-100 text-lime-700 ring-1 ring-lime-200",
    C: "bg-amber-100 text-amber-700 ring-1 ring-amber-200",
    REJECT: "bg-rose-100 text-rose-700 ring-1 ring-rose-200",
  };
  return (
    <span className={`rounded px-1.5 py-0.5 text-[11px] font-bold uppercase ${palette[grade]}`}>
      {grade}
    </span>
  );
}

function FilterPill({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: readonly string[];
  onChange: (v: string) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-xs text-slate-600">
      <span className="uppercase tracking-wider text-slate-400">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-7 rounded-md border border-slate-300 bg-white px-2 text-sm"
      >
        {options.map((o) => (
          <option key={o || "any"} value={o}>
            {o || "any"}
          </option>
        ))}
      </select>
    </label>
  );
}

// ---------------------------------------------------------------------------

function RollDetail({ insp }: { insp: LoomStateInspection }) {
  const toast = useToast();
  const defects = useFabricDefectsByInspection(insp.id);
  const addDefects = useAddFabricDefects();
  const finalize = useFinalizeLoomState();
  const catalog = useDefectCatalog();

  const [defectType, setDefectType] = useState<string>("SLUB");
  const [lengthIn, setLengthIn] = useState<string>("");
  const [positionM, setPositionM] = useState<string>("");
  const [isHole, setIsHole] = useState(false);

  const previewPoints = useMemo(() => {
    const L = lengthIn ? parseFloat(lengthIn) : null;
    return computeDefectPointsClient(L, isHole);
  }, [lengthIn, isHole]);

  const liveTotal = useMemo(() => {
    const existing = (defects.data ?? []).filter(
      (d) => d.inspection_lot_id === insp.id,
    );
    return existing.reduce((s, d) => s + (d.points ?? 0), 0);
  }, [defects.data, insp.id]);

  const livePer100SqYd = useMemo(() => {
    if (!insp.length_m || !insp.width_cm) return null;
    const area = rollAreaSqYd(parseFloat(insp.length_m), parseFloat(insp.width_cm));
    if (area <= 0) return null;
    return (liveTotal * 100) / area;
  }, [insp.length_m, insp.width_cm, liveTotal]);

  const livePreviewGrade = useMemo<"A" | "B" | "C" | "REJECT" | null>(() => {
    if (livePer100SqYd === null) return null;
    if (livePer100SqYd <= 20) return "A";
    if (livePer100SqYd <= 40) return "B";
    if (livePer100SqYd <= 60) return "C";
    return "REJECT";
  }, [livePer100SqYd]);

  const codes = catalog.data?.length
    ? catalog.data.filter((c) => c.is_active).map((c) => c.code)
    : FALLBACK_DEFECT_CODES;

  const isFinalised = insp.final_grade !== null;
  const filteredDefects =
    (defects.data ?? []).filter((d) => d.inspection_lot_id === insp.id);

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <div className="text-xs uppercase tracking-wider text-slate-400">
              {insp.number}
            </div>
            <div className="mt-1 text-xl font-semibold text-slate-900">
              Roll {insp.roll_number}
            </div>
          </div>
          <GradePill grade={insp.final_grade} status={insp.status} />
        </div>
        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-sm md:grid-cols-4">
          <Meta label="Length" value={`${insp.length_m ?? "?"} m`} />
          <Meta label="Width" value={`${insp.width_cm ?? "?"} cm`} />
          <Meta label="GSM" value={insp.gsm ?? "—"} />
          <Meta
            label="Area"
            value={
              insp.length_m && insp.width_cm
                ? `${rollAreaSqYd(parseFloat(insp.length_m), parseFloat(insp.width_cm)).toFixed(2)} sq.yd`
                : "—"
            }
          />
          <Meta label="Total points" value={String(insp.total_points ?? liveTotal)} />
          <Meta
            label="Points / 100 sq.yd"
            value={
              insp.points_per_100sqyd ??
              (livePer100SqYd !== null ? livePer100SqYd.toFixed(2) : "—")
            }
          />
          <Meta label="Final grade" value={insp.final_grade ?? "—"} />
          <Meta label="Inspected" value={insp.inspected_date ?? "—"} />
        </dl>
        <div className="mt-3 text-xs text-slate-500">
          Live preview reflects defects you haven't yet committed; the recorded
          values stamp on <strong>Finalize</strong>.
        </div>
      </div>

      {!isFinalised && (
        <form
          className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await addDefects.mutateAsync({
                inspectionLotId: insp.id,
                defects: [
                  {
                    defect_type: defectType,
                    length_in: lengthIn || undefined,
                    position_m: positionM || undefined,
                    is_hole: isHole,
                  },
                ],
              });
              setLengthIn("");
              setPositionM("");
              setIsHole(false);
              toast.success(`Logged ${defectType} (= ${previewPoints} pt)`);
            } catch (err: unknown) {
              const msg = err instanceof Error ? err.message : "Failed to add defect";
              toast.error(msg);
            }
          }}
        >
          <div className="text-sm font-semibold text-slate-900">Add a defect</div>
          <div className="mt-2 grid grid-cols-1 gap-3 md:grid-cols-5">
            <Field label="Type">
              <select
                value={defectType}
                onChange={(e) => setDefectType(e.target.value)}
                className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
              >
                {codes.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Position (m)">
              <Input
                value={positionM}
                onChange={(e) => setPositionM(e.target.value)}
                placeholder="e.g. 12.5"
                inputMode="decimal"
              />
            </Field>
            <Field label="Length (in)">
              <Input
                value={lengthIn}
                onChange={(e) => setLengthIn(e.target.value)}
                placeholder="e.g. 4.5"
                inputMode="decimal"
                disabled={isHole}
              />
            </Field>
            <Field label="Hole?">
              <label className="flex h-9 items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={isHole}
                  onChange={(e) => setIsHole(e.target.checked)}
                />
                <span>force 4 pt</span>
              </label>
            </Field>
            <Field label="Live points">
              <div className="flex h-9 items-center gap-2">
                <span
                  className={`rounded px-2 py-0.5 text-sm font-bold ${
                    previewPoints === 1
                      ? "bg-emerald-100 text-emerald-700"
                      : previewPoints === 2
                        ? "bg-lime-100 text-lime-700"
                        : previewPoints === 3
                          ? "bg-amber-100 text-amber-700"
                          : "bg-rose-100 text-rose-700"
                  }`}
                >
                  = {previewPoints} pt
                </span>
                <Button type="submit" disabled={addDefects.isPending}>
                  {addDefects.isPending ? "Adding…" : "Add"}
                </Button>
              </div>
            </Field>
          </div>
        </form>
      )}

      <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-200 px-3 py-2">
          <div className="text-xs uppercase tracking-wider text-slate-500">
            {filteredDefects.length} defects logged
          </div>
          {livePreviewGrade && !isFinalised && (
            <div className="flex items-center gap-2 text-xs">
              <span className="text-slate-500">Live grade preview:</span>
              <GradePill grade={livePreviewGrade} status="IN_PROGRESS" />
            </div>
          )}
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-100 text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-3 py-2 text-left">Type</th>
                <th className="px-3 py-2 text-right">Position (m)</th>
                <th className="px-3 py-2 text-right">Length (in)</th>
                <th className="px-3 py-2 text-center">Hole</th>
                <th className="px-3 py-2 text-right">Points</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredDefects.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-3 py-6 text-center text-sm text-slate-400">
                    No defects yet — add some above.
                  </td>
                </tr>
              )}
              {filteredDefects.map((d) => (
                <tr key={d.id}>
                  <td className="px-3 py-2 font-mono text-xs text-slate-700">{d.defect_type}</td>
                  <td className="px-3 py-2 text-right text-slate-700">{d.position_m ?? "—"}</td>
                  <td className="px-3 py-2 text-right text-slate-700">
                    {d.is_hole ? "—" : (d.length_in ?? "—")}
                  </td>
                  <td className="px-3 py-2 text-center">
                    {d.is_hole ? <span className="text-rose-600">●</span> : "—"}
                  </td>
                  <td className="px-3 py-2 text-right font-semibold text-slate-900">{d.points}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {!isFinalised && (
        <div className="flex justify-end">
          <Button
            onClick={async () => {
              try {
                const res = await finalize.mutateAsync(insp.id);
                const msg = `Finalised → grade ${res.final_grade} (${res.points_per_100sqyd}/100 sq.yd)`;
                if (res.final_grade === "REJECT") toast.error(msg);
                else toast.success(msg);
              } catch (err: unknown) {
                const msg = err instanceof Error ? err.message : "Finalize failed";
                toast.error(msg);
              }
            }}
            disabled={finalize.isPending}
          >
            {finalize.isPending ? "Finalising…" : "Finalize roll"}
          </Button>
        </div>
      )}
    </div>
  );
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt className="text-xs uppercase tracking-wider text-slate-400">{label}</dt>
      <dd className="text-sm text-slate-900">{value}</dd>
    </>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="text-xs uppercase tracking-wider text-slate-500">{label}</span>
      {children}
    </label>
  );
}

// ---------------------------------------------------------------------------

function StartRollModal({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (id: string) => void;
}) {
  const lots = useLots();
  const start = useStartLoomStateInspection();
  const [lotId, setLotId] = useState<string>("");
  const [rollNumber, setRollNumber] = useState<string>("");
  const [lengthM, setLengthM] = useState<string>("");
  const [widthCm, setWidthCm] = useState<string>("152.4"); // common 60" default
  const [gsm, setGsm] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  return (
    <Modal
      open
      title="Start loom-state inspection"
      onClose={onClose}
      primaryLabel={start.isPending ? "Starting…" : "Start"}
      primaryDisabled={
        start.isPending || !lotId || !rollNumber || !lengthM || !widthCm
      }
      onPrimary={async () => {
        setError(null);
        try {
          const res = await start.mutateAsync({
            lot_id: lotId,
            roll_number: rollNumber,
            length_m: lengthM,
            width_cm: widthCm,
            gsm: gsm || undefined,
          });
          onCreated(res.inspection_lot_id);
        } catch (err: unknown) {
          setError(err instanceof Error ? err.message : "Could not start inspection");
        }
      }}
    >
      <div className="space-y-3">
        <Field label="Fabric lot">
          <select
            value={lotId}
            onChange={(e) => setLotId(e.target.value)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
          >
            <option value="">— pick a lot —</option>
            {lots.data?.map((l) => (
              <option key={l.id} value={l.id}>
                {l.code}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Roll number">
          <Input
            value={rollNumber}
            onChange={(e) => setRollNumber(e.target.value)}
            placeholder="e.g. R-1042"
          />
        </Field>
        <div className="grid grid-cols-3 gap-3">
          <Field label="Length (m)">
            <Input
              value={lengthM}
              onChange={(e) => setLengthM(e.target.value)}
              inputMode="decimal"
              placeholder="60"
            />
          </Field>
          <Field label="Width (cm)">
            <Input
              value={widthCm}
              onChange={(e) => setWidthCm(e.target.value)}
              inputMode="decimal"
            />
          </Field>
          <Field label="GSM (optional)">
            <Input
              value={gsm}
              onChange={(e) => setGsm(e.target.value)}
              inputMode="decimal"
            />
          </Field>
        </div>
        {error && (
          <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}
      </div>
    </Modal>
  );
}
