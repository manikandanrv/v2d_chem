/**
 * Phase 3j — non-conformances list + CRUD with status workflow
 * (OPEN → INVESTIGATING → RESOLVED / REJECTED).
 */

import { useState } from "react";

import {
  NonConformanceOut,
  useCreateNonConformance,
  useInspectionLots,
  useLots,
  useNonConformances,
  useUpdateNonConformance,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

const SEVERITIES = ["MINOR", "MAJOR", "CRITICAL"];
const STATUS_VARIANT: Record<string, "default" | "active" | "pending" | "revoked"> = {
  OPEN: "pending",
  INVESTIGATING: "active",
  RESOLVED: "default",
  REJECTED: "revoked",
};

export function NonConformancesPage() {
  const toast = useToast();
  const list = useNonConformances();
  const lots = useLots();
  const inspections = useInspectionLots();
  const create = useCreateNonConformance();
  const update = useUpdateNonConformance();

  const [open, setOpen] = useState(false);
  const [number, setNumber] = useState("");
  const [severity, setSeverity] = useState("MINOR");
  const [description, setDescription] = useState("");
  const [lotId, setLotId] = useState("");
  const [inspectionLotId, setInspectionLotId] = useState("");

  function reset() {
    setNumber("");
    setSeverity("MINOR");
    setDescription("");
    setLotId("");
    setInspectionLotId("");
  }

  async function submit() {
    try {
      await create.mutateAsync({
        number,
        severity,
        description: description || undefined,
        lot_id: lotId || undefined,
        inspection_lot_id: inspectionLotId || undefined,
      });
      toast.success("NC raised.");
      setOpen(false);
      reset();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function moveStatus(row: NonConformanceOut, status: NonConformanceOut["status"]) {
    try {
      await update.mutateAsync({ id: row.id, patch: { status } });
      toast.success(`Moved to ${status}.`);
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h2 className="text-lg font-semibold">Non-conformances</h2>
          <p className="mt-1 text-xs text-slate-500">
            Raise from a failed inspection or quarantined lot. Status stages mirror
            the Phase 1h schema. Polling every 15 s.
          </p>
        </div>
        <Button onClick={() => setOpen(true)}>Raise NC</Button>
      </header>

      <div className="mt-4 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Number</Th>
              <Th>Severity</Th>
              <Th>Description</Th>
              <Th>Status</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((row) => (
              <tr key={row.id}>
                <Td className="font-medium">{row.number}</Td>
                <Td>{row.severity}</Td>
                <Td className="text-slate-600">{row.description ?? "—"}</Td>
                <Td>
                  <Badge variant={STATUS_VARIANT[row.status] ?? "default"}>{row.status}</Badge>
                </Td>
                <Td className="space-x-1 text-right">
                  {row.status === "OPEN" && (
                    <Button size="sm" variant="outline" onClick={() => moveStatus(row, "INVESTIGATING")}>
                      Investigate
                    </Button>
                  )}
                  {row.status === "INVESTIGATING" && (
                    <>
                      <Button size="sm" variant="outline" onClick={() => moveStatus(row, "RESOLVED")}>
                        Resolve
                      </Button>
                      <Button size="sm" variant="destructive" onClick={() => moveStatus(row, "REJECTED")}>
                        Reject
                      </Button>
                    </>
                  )}
                </Td>
              </tr>
            ))}
            {(list.data?.length ?? 0) === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                  No non-conformances yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={open}
        title="Raise non-conformance"
        onClose={() => {
          setOpen(false);
          reset();
        }}
        primaryLabel={create.isPending ? "Saving…" : "Raise"}
        primaryDisabled={!number || create.isPending}
        onPrimary={submit}
      >
        <Field label="Number">
          <Input value={number} onChange={(e) => setNumber(e.target.value)} />
        </Field>
        <Field label="Severity">
          <select
            value={severity}
            onChange={(e) => setSeverity(e.target.value)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            {SEVERITIES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Description">
          <Input value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field label="Inspection lot (optional)">
          <select
            value={inspectionLotId}
            onChange={(e) => setInspectionLotId(e.target.value)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            <option value="">—</option>
            {inspections.data?.map((i) => (
              <option key={i.id} value={i.id}>
                {i.number} · {i.status}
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
      </Modal>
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
