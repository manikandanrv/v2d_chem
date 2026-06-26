/**
 * Phase 3j — quality certificates list + create. Issuing a
 * certificate marks the lot as customer-shippable; revoke is a
 * Phase 3j+ enhancement (PATCH lands when the customer disputes
 * a fabric roll later).
 */

import { useState } from "react";

import {
  CertificateOut,
  downloadCertificate,
  useCertificates,
  useCreateCertificate,
  useInspectionLots,
  useLots,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

export function CertificatesPage() {
  const toast = useToast();
  const list = useCertificates();
  const lots = useLots();
  const inspections = useInspectionLots();
  const create = useCreateCertificate();

  const [open, setOpen] = useState(false);
  const [number, setNumber] = useState("");
  const [lotId, setLotId] = useState("");
  const [inspectionLotId, setInspectionLotId] = useState("");
  const [issuedTo, setIssuedTo] = useState("");
  const [issuedDate, setIssuedDate] = useState("");
  const [notes, setNotes] = useState("");

  function reset() {
    setNumber("");
    setLotId("");
    setInspectionLotId("");
    setIssuedTo("");
    setIssuedDate("");
    setNotes("");
  }

  async function submit() {
    try {
      await create.mutateAsync({
        number,
        lot_id: lotId || undefined,
        inspection_lot_id: inspectionLotId || undefined,
        issued_to: issuedTo || undefined,
        issued_date: issuedDate || undefined,
        notes: notes || undefined,
      });
      toast.success("Certificate issued.");
      setOpen(false);
      reset();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h2 className="text-lg font-semibold">Quality certificates</h2>
          <p className="mt-1 text-xs text-slate-500">
            Issued certificates per lot. PDF export lives in Phase 3j+.
          </p>
        </div>
        <Button onClick={() => setOpen(true)}>Issue certificate</Button>
      </header>

      <div className="mt-4 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>Number</Th>
              <Th>Issued to</Th>
              <Th>Issued date</Th>
              <Th>Status</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((row: CertificateOut) => (
              <tr key={row.id}>
                <Td className="font-medium">{row.number}</Td>
                <Td>{row.issued_to ?? "—"}</Td>
                <Td>{row.issued_date ?? "—"}</Td>
                <Td>
                  <Badge variant={row.status === "ISSUED" ? "active" : "revoked"}>{row.status}</Badge>
                </Td>
                <Td className="text-right">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={async () => {
                      try {
                        await downloadCertificate(row.id, row.number);
                      } catch (err) {
                        toast.errorFromApi(err);
                      }
                    }}
                  >
                    Download PDF
                  </Button>
                </Td>
              </tr>
            ))}
            {(list.data?.length ?? 0) === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                  No certificates yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={open}
        title="Issue certificate"
        onClose={() => {
          setOpen(false);
          reset();
        }}
        primaryLabel={create.isPending ? "Saving…" : "Issue"}
        primaryDisabled={!number || create.isPending}
        onPrimary={submit}
      >
        <Field label="Number">
          <Input value={number} onChange={(e) => setNumber(e.target.value)} />
        </Field>
        <Field label="Issued to">
          <Input value={issuedTo} onChange={(e) => setIssuedTo(e.target.value)} />
        </Field>
        <Field label="Issued date">
          <Input type="date" value={issuedDate} onChange={(e) => setIssuedDate(e.target.value)} />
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
        <Field label="Inspection lot (optional)">
          <select
            value={inspectionLotId}
            onChange={(e) => setInspectionLotId(e.target.value)}
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
          >
            <option value="">—</option>
            {inspections.data?.map((i) => (
              <option key={i.id} value={i.id}>
                {i.number}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Notes (optional)">
          <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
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
