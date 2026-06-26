/**
 * Phase 3j — inspection lots list + create + close.
 *
 * Inspection lots are the v1 unit of QC — one row per
 * (lot, qc_plan, kind). The status flow is
 * PLANNED → IN_PROGRESS → PASSED / FAILED. Closing with verdict=PASSED
 * releases the underlying lot from quarantine; FAILED keeps it
 * quarantined and is the entry point for an NC.
 */

import { useMemo, useState } from "react";

import {
  InspectionLotOut,
  QcInspectionKind,
  useCloseInspection,
  useCreateInspectionLot,
  useInspectionLots,
  useLots,
  useProductVariants,
  useQcPlans,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { MeasurementDrawer } from "./MeasurementDrawer";

const STATUS_VARIANT: Record<string, "default" | "active" | "pending" | "revoked"> = {
  PLANNED: "pending",
  IN_PROGRESS: "active",
  PASSED: "active",
  FAILED: "revoked",
  CANCELLED: "default",
};

const KINDS: QcInspectionKind[] = ["INCOMING", "IN_PROCESS", "FINAL", "PERIODIC"];

export function InspectionsPage() {
  const toast = useToast();
  const list = useInspectionLots();
  const plans = useQcPlans();
  const lots = useLots();
  const variants = useProductVariants();
  const create = useCreateInspectionLot();
  const close = useCloseInspection();

  const planByCode = useMemo(() => {
    const m = new Map<string, string>();
    plans.data?.forEach((p) => m.set(p.id, p.code));
    return m;
  }, [plans.data]);
  const lotByCode = useMemo(() => {
    const m = new Map<string, string>();
    lots.data?.forEach((l) => m.set(l.id, l.code));
    return m;
  }, [lots.data]);

  const [open, setOpen] = useState(false);
  const [closing, setClosing] = useState<{ lot: InspectionLotOut; verdict: "PASSED" | "FAILED" } | null>(null);
  const [closingNotes, setClosingNotes] = useState("");

  const [number, setNumber] = useState("");
  const [kind, setKind] = useState<QcInspectionKind>("INCOMING");
  const [planId, setPlanId] = useState("");
  const [lotId, setLotId] = useState("");
  const [variantId, setVariantId] = useState("");
  const [measuring, setMeasuring] = useState<InspectionLotOut | null>(null);

  function reset() {
    setNumber("");
    setKind("INCOMING");
    setPlanId("");
    setLotId("");
    setVariantId("");
  }

  async function submitCreate() {
    try {
      await create.mutateAsync({
        number,
        kind,
        qc_plan_id: planId || undefined,
        lot_id: lotId || undefined,
        product_variant_id: variantId || undefined,
      });
      toast.success("Inspection planned.");
      setOpen(false);
      reset();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function submitClose() {
    if (!closing) return;
    try {
      await close.mutateAsync({
        inspection_lot_id: closing.lot.id,
        verdict: closing.verdict,
        notes: closingNotes || undefined,
      });
      toast.success(`Closed ${closing.verdict}.`);
      setClosing(null);
      setClosingNotes("");
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h2 className="text-lg font-semibold">Inspection lots</h2>
          <p className="mt-1 text-xs text-slate-500">
            Per-lot QC verdicts. Close PASSED to release quarantined lots.
            Polling every 15 s.
          </p>
        </div>
        <Button onClick={() => setOpen(true)}>New inspection</Button>
      </header>

      <div className="mt-4 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Number</Th>
              <Th>Kind</Th>
              <Th>QC plan</Th>
              <Th>Lot</Th>
              <Th>Status</Th>
              <Th>Date</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((row) => (
              <tr key={row.id}>
                <Td className="font-medium">{row.number}</Td>
                <Td>{row.kind}</Td>
                <Td>{row.qc_plan_id ? planByCode.get(row.qc_plan_id) ?? "—" : "—"}</Td>
                <Td>{row.lot_id ? lotByCode.get(row.lot_id) ?? "—" : "—"}</Td>
                <Td>
                  <Badge variant={STATUS_VARIANT[row.status] ?? "default"}>{row.status}</Badge>
                </Td>
                <Td>{row.inspected_date ?? "—"}</Td>
                <Td className="space-x-1 text-right">
                  <Button size="sm" variant="outline" onClick={() => setMeasuring(row)}>
                    Measure
                  </Button>
                  {(row.status === "PLANNED" || row.status === "IN_PROGRESS") && (
                    <>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setClosing({ lot: row, verdict: "PASSED" })}
                      >
                        Pass
                      </Button>
                      <Button
                        size="sm"
                        variant="destructive"
                        onClick={() => setClosing({ lot: row, verdict: "FAILED" })}
                      >
                        Fail
                      </Button>
                    </>
                  )}
                </Td>
              </tr>
            ))}
            {(list.data?.length ?? 0) === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-slate-500">
                  No inspection lots yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={open}
        title="New inspection lot"
        onClose={() => {
          setOpen(false);
          reset();
        }}
        primaryLabel={create.isPending ? "Saving…" : "Create"}
        primaryDisabled={!number || create.isPending}
        onPrimary={submitCreate}
      >
        <Field label="Number">
          <Input value={number} onChange={(e) => setNumber(e.target.value)} />
        </Field>
        <Field label="Kind">
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as QcInspectionKind)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </Field>
        <Field label="QC plan (optional)">
          <select
            value={planId}
            onChange={(e) => setPlanId(e.target.value)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            <option value="">—</option>
            {plans.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.code} · {p.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Lot (optional)">
          <select
            value={lotId}
            onChange={(e) => setLotId(e.target.value)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            <option value="">—</option>
            {lots.data?.map((l) => (
              <option key={l.id} value={l.id}>
                {l.code}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Variant (optional)">
          <select
            value={variantId}
            onChange={(e) => setVariantId(e.target.value)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            <option value="">—</option>
            {variants.data?.map((v) => (
              <option key={v.id} value={v.id}>
                {v.code}
              </option>
            ))}
          </select>
        </Field>
      </Modal>

      <Modal
        open={Boolean(closing)}
        title={`Close inspection — ${closing?.verdict ?? ""}`}
        onClose={() => {
          setClosing(null);
          setClosingNotes("");
        }}
        primaryLabel={close.isPending ? "Saving…" : closing?.verdict ?? "Close"}
        primaryDisabled={close.isPending}
        onPrimary={submitClose}
      >
        <p className="text-sm text-slate-600">
          {closing?.verdict === "PASSED"
            ? "Marks the lot inspection as PASSED. Releases the underlying lot from quarantine."
            : "Marks the lot inspection as FAILED. The underlying lot stays quarantined; raise an NC."}
        </p>
        <Field label="Notes (optional)">
          <Input value={closingNotes} onChange={(e) => setClosingNotes(e.target.value)} />
        </Field>
      </Modal>

      <MeasurementDrawer
        inspection={measuring}
        open={Boolean(measuring)}
        onClose={() => setMeasuring(null)}
      />
    </section>
  );
}

function Th({ children }: { children: React.ReactNode }) {
  return (
    <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
      {children}
    </th>
  );
}

function Td({ children, className }: { children: React.ReactNode; className?: string }) {
  return <td className={`px-4 py-2 align-middle ${className ?? ""}`}>{children}</td>;
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}
