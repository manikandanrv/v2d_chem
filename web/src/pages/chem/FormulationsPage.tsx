/**
 * V2D-CHM · FML — Formulation lifecycle.
 *
 * Master list + a revision drawer showing the component grid and the
 * four-function approval workflow (R&D / QA / Manufacturing / Regulatory).
 * Approving all four promotes the revision to APPROVED, which is what
 * authorises a batch order.
 */

import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  useCreateFormulaMaster,
  useFormulaMasters,
  useFormulaRevisions,
  useCreateRevision,
  useRevisionDetail,
  useSubmitRevision,
  useRecordApproval,
  type FormulaMaster,
} from "@/api/chemQueries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

const APPROVAL_ROLES = ["RND", "QA", "MANUFACTURING", "REGULATORY"];

export function FormulationsPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const masters = useFormulaMasters();
  const create = useCreateFormulaMaster();

  const [showCreate, setShowCreate] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [openMaster, setOpenMaster] = useState<FormulaMaster | null>(null);

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">{t("nav.formulations")}</h1>
          <p className="text-sm text-slate-500">Formula masters, revisions & approval workflow.</p>
        </div>
        <Button onClick={() => setShowCreate(true)}>New formula</Button>
      </header>

      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-2">Code</th>
              <th className="px-4 py-2">Name</th>
              <th className="px-4 py-2">Segment</th>
              <th className="px-4 py-2">Status</th>
              <th className="px-4 py-2"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {masters.data?.map((m) => (
              <tr key={m.id}>
                <td className="px-4 py-2 font-medium">{m.code}</td>
                <td className="px-4 py-2">{m.name}</td>
                <td className="px-4 py-2">{m.market_segment ?? "—"}</td>
                <td className="px-4 py-2">{m.status}</td>
                <td className="px-4 py-2 text-right">
                  <Button variant="ghost" size="sm" onClick={() => setOpenMaster(m)}>
                    Revisions
                  </Button>
                </td>
              </tr>
            ))}
            {masters.data?.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                  No formulas yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={showCreate}
        title="New formula master"
        onClose={() => setShowCreate(false)}
        primaryLabel="Create"
        primaryDisabled={!code || !name || create.isPending}
        onPrimary={async () => {
          try {
            await create.mutateAsync({ code, name });
            toast.success("Formula created");
            setShowCreate(false);
            setCode("");
            setName("");
          } catch (err) {
            toast.errorFromApi(err);
          }
        }}
      >
        <label className="block text-sm">
          <span className="text-slate-600">Code</span>
          <Input value={code} onChange={(e) => setCode(e.target.value)} placeholder="FML-LUBE" />
        </label>
        <label className="block text-sm">
          <span className="text-slate-600">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Fiber Lubricant" />
        </label>
      </Modal>

      {openMaster && (
        <RevisionsDrawer master={openMaster} onClose={() => setOpenMaster(null)} />
      )}
    </section>
  );
}

function RevisionsDrawer({ master, onClose }: { master: FormulaMaster; onClose: () => void }) {
  const toast = useToast();
  const revisions = useFormulaRevisions(master.id);
  const createRev = useCreateRevision(master.id);
  const [openRev, setOpenRev] = useState<string | null>(null);

  return (
    <Modal open title={`${master.code} — revisions`} onClose={onClose} hideFooter size="xl">
      <div className="flex justify-end">
        <Button
          size="sm"
          onClick={async () => {
            try {
              await createRev.mutateAsync({ base_qty: "100" });
              toast.success("Revision created");
            } catch (err) {
              toast.errorFromApi(err);
            }
          }}
        >
          New revision
        </Button>
      </div>
      <table className="mt-3 min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
          <tr>
            <th className="px-3 py-2">Rev</th>
            <th className="px-3 py-2">Status</th>
            <th className="px-3 py-2">Confidentiality</th>
            <th className="px-3 py-2">Effective</th>
            <th className="px-3 py-2"></th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {revisions.data?.map((r) => (
            <tr key={r.id}>
              <td className="px-3 py-2 font-medium">#{r.rev_no}</td>
              <td className="px-3 py-2">
                <StatusBadge status={r.status} />
              </td>
              <td className="px-3 py-2">{r.confidentiality}</td>
              <td className="px-3 py-2">{r.effective_from ?? "—"}</td>
              <td className="px-3 py-2 text-right">
                <Button variant="ghost" size="sm" onClick={() => setOpenRev(r.id)}>
                  Open
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {openRev && <RevisionDetail revId={openRev} onClose={() => setOpenRev(null)} />}
    </Modal>
  );
}

function RevisionDetail({ revId, onClose }: { revId: string; onClose: () => void }) {
  const toast = useToast();
  const detail = useRevisionDetail(revId);
  const submit = useSubmitRevision();
  const approve = useRecordApproval();

  const rev = detail.data?.revision;

  return (
    <Modal open title={rev ? `Revision #${rev.rev_no} — ${rev.status}` : "Revision"} onClose={onClose} hideFooter size="lg">
      {detail.isLoading && <p className="text-slate-400">Loading…</p>}
      {detail.data && (
        <div className="space-y-4">
          <section>
            <h3 className="text-xs font-semibold uppercase text-slate-500">Components</h3>
            <table className="mt-1 min-w-full text-sm">
              <thead className="text-left text-xs text-slate-400">
                <tr>
                  <th className="py-1">#</th>
                  <th className="py-1">Variant</th>
                  <th className="py-1">%</th>
                  <th className="py-1">Active</th>
                </tr>
              </thead>
              <tbody>
                {detail.data.components.map((c) => (
                  <tr key={c.id} className="border-t border-slate-100">
                    <td className="py-1">{c.sequence}</td>
                    <td className="py-1 font-mono text-xs">{c.component_variant_id.slice(0, 8)}</td>
                    <td className="py-1">{c.percent}</td>
                    <td className="py-1">{c.is_active_ingredient ? "✓" : ""}</td>
                  </tr>
                ))}
                {detail.data.components.length === 0 && (
                  <tr>
                    <td colSpan={4} className="py-2 text-slate-400">
                      No components.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </section>

          <section>
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase text-slate-500">Approvals</h3>
              {rev?.status === "DRAFT" && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={async () => {
                    try {
                      await submit.mutateAsync(revId);
                      toast.success("Submitted for review");
                    } catch (err) {
                      toast.errorFromApi(err);
                    }
                  }}
                >
                  Submit for review
                </Button>
              )}
            </div>
            <div className="mt-2 grid grid-cols-2 gap-2">
              {APPROVAL_ROLES.map((role) => {
                const a = detail.data!.approvals.find((x) => x.role === role);
                const decided = a && a.decision !== "PENDING";
                return (
                  <div key={role} className="rounded border border-slate-200 p-2">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium">{role}</span>
                      <StatusBadge status={a?.decision ?? "PENDING"} />
                    </div>
                    {!decided && rev?.status === "UNDER_REVIEW" && (
                      <div className="mt-2 flex gap-2">
                        <Button
                          size="sm"
                          onClick={() => approve.mutate({ revId, role, decision: "APPROVED" })}
                        >
                          Approve
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => approve.mutate({ revId, role, decision: "REJECTED" })}
                        >
                          Reject
                        </Button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        </div>
      )}
    </Modal>
  );
}

function StatusBadge({ status }: { status: string }) {
  const color =
    status === "APPROVED"
      ? "bg-emerald-100 text-emerald-700"
      : status === "REJECTED"
        ? "bg-rose-100 text-rose-700"
        : status === "UNDER_REVIEW"
          ? "bg-amber-100 text-amber-700"
          : "bg-slate-100 text-slate-600";
  return <span className={`rounded px-2 py-0.5 text-xs font-medium ${color}`}>{status}</span>;
}
