/**
 * Phase 3j — CAPA list + create + advance status (OPEN →
 * IMPLEMENTED → VERIFIED → CLOSED).
 */

import { useState } from "react";

import {
  CapaOut,
  useCapas,
  useCreateCapa,
  useNonConformances,
  useUpdateCapa,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

const STATUS_VARIANT: Record<string, "default" | "active" | "pending" | "revoked"> = {
  OPEN: "pending",
  IMPLEMENTED: "active",
  VERIFIED: "active",
  CLOSED: "default",
};

export function CapasPage() {
  const toast = useToast();
  const list = useCapas();
  const ncs = useNonConformances();
  const create = useCreateCapa();
  const update = useUpdateCapa();

  const [open, setOpen] = useState(false);
  const [number, setNumber] = useState("");
  const [description, setDescription] = useState("");
  const [ncId, setNcId] = useState("");
  const [target, setTarget] = useState("");

  function reset() {
    setNumber("");
    setDescription("");
    setNcId("");
    setTarget("");
  }

  async function submit() {
    try {
      await create.mutateAsync({
        number,
        description: description || undefined,
        non_conformance_id: ncId || undefined,
        target_date: target || undefined,
      });
      toast.success("CAPA opened.");
      setOpen(false);
      reset();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function moveStatus(row: CapaOut, status: CapaOut["status"]) {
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
          <h2 className="text-lg font-semibold">CAPAs</h2>
          <p className="mt-1 text-xs text-slate-500">
            Corrective + preventive actions; tied to NCs when available.
          </p>
        </div>
        <Button onClick={() => setOpen(true)}>Open CAPA</Button>
      </header>

      <div className="mt-4 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Number</Th>
              <Th>Description</Th>
              <Th>Target</Th>
              <Th>Status</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((row) => (
              <tr key={row.id}>
                <Td className="font-medium">{row.number}</Td>
                <Td className="text-slate-600">{row.description ?? "—"}</Td>
                <Td>{row.target_date ?? "—"}</Td>
                <Td>
                  <Badge variant={STATUS_VARIANT[row.status] ?? "default"}>{row.status}</Badge>
                </Td>
                <Td className="space-x-1 text-right">
                  {row.status === "OPEN" && (
                    <Button size="sm" variant="outline" onClick={() => moveStatus(row, "IMPLEMENTED")}>
                      Implement
                    </Button>
                  )}
                  {row.status === "IMPLEMENTED" && (
                    <Button size="sm" variant="outline" onClick={() => moveStatus(row, "VERIFIED")}>
                      Verify
                    </Button>
                  )}
                  {row.status === "VERIFIED" && (
                    <Button size="sm" variant="outline" onClick={() => moveStatus(row, "CLOSED")}>
                      Close
                    </Button>
                  )}
                </Td>
              </tr>
            ))}
            {(list.data?.length ?? 0) === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                  No CAPAs yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={open}
        title="Open CAPA"
        onClose={() => {
          setOpen(false);
          reset();
        }}
        primaryLabel={create.isPending ? "Saving…" : "Open"}
        primaryDisabled={!number || create.isPending}
        onPrimary={submit}
      >
        <Field label="Number">
          <Input value={number} onChange={(e) => setNumber(e.target.value)} />
        </Field>
        <Field label="Description">
          <Input value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field label="Non-conformance (optional)">
          <select
            value={ncId}
            onChange={(e) => setNcId(e.target.value)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            <option value="">—</option>
            {ncs.data?.map((n) => (
              <option key={n.id} value={n.id}>
                {n.number} · {n.severity}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Target date (optional)">
          <Input type="date" value={target} onChange={(e) => setTarget(e.target.value)} />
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
