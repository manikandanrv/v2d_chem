/**
 * V2D-MMI · MMI-E — BoM / Recipe explosion page.
 *
 * Operator picks a top-level variant + qty + location, fires an
 * explosion run, and sees the multi-level component tree with
 * gross / available / shortage per node. Tree rendering uses
 * the ``depth`` column for indentation.
 */

import { useMemo, useState } from "react";

import { ApiError } from "@/api/client";
import {
  BomExplosionLineOut,
  BomExplosionRunOut,
  useBomExplosionRuns,
  useCreateBomExplosion,
  useExecuteBomExplosion,
  useLocations,
  useProductVariants,
  useUoms,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";


export function BomExplosionPage() {
  const list = useBomExplosionRuns();
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<BomExplosionRunOut | null>(null);

  return (
    <section className="space-y-4">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">BoM / Recipe explosion</h1>
          <p className="text-sm text-slate-500">
            Multi-level walk of <code>master.bom</code> rooted at a
            top-level variant × qty. Shortage = required − available
            at the selected location.
          </p>
        </div>
        <Button onClick={() => setCreating(true)}>New explosion</Button>
      </header>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <Th>Number</Th>
              <Th>Top variant</Th>
              <Th>Top qty</Th>
              <Th>Mode</Th>
              <Th>Status</Th>
              <Th>Ran</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.data?.map((r) => (
              <tr key={r.id}>
                <Td className="font-medium">{r.number}</Td>
                <Td>{r.top_variant_id.slice(0, 8)}…</Td>
                <Td>{r.top_qty}</Td>
                <Td>{r.run_mode}</Td>
                <Td>{r.status}</Td>
                <Td>{r.ran_at ? new Date(r.ran_at).toLocaleString() : "—"}</Td>
                <Td>
                  <Button variant="outline" size="sm" onClick={() => setSelected(r)}>
                    Open
                  </Button>
                </Td>
              </tr>
            ))}
            {list.data?.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-slate-500">
                  No explosion runs yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {creating && <NewExplosionDialog onClose={() => setCreating(false)} />}
      {selected && (
        <ExplosionResultDrawer run={selected} onClose={() => setSelected(null)} />
      )}
    </section>
  );
}


function NewExplosionDialog({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const variants = useProductVariants();
  const uoms = useUoms();
  const locations = useLocations();
  const create = useCreateBomExplosion();
  const execute = useExecuteBomExplosion();

  const [number, setNumber] = useState(`EXP-${Date.now().toString(36).toUpperCase()}`);
  const [variant, setVariant] = useState("");
  const [qty, setQty] = useState("");
  const [uom, setUom] = useState("");
  const [location, setLocation] = useState("");

  async function onCreate() {
    if (!number || !variant || !qty || !uom) {
      toast.error("Pick top variant, qty, and UoM.");
      return;
    }
    try {
      const run = await create.mutateAsync({
        number, top_variant_id: variant, top_qty: qty, top_uom_id: uom,
        location_id: location || undefined,
      });
      // Auto-execute so the operator sees results immediately.
      await execute.mutateAsync(run.id);
      toast.success("Explosion executed.");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title="New BoM explosion"
      onClose={onClose}
      primaryLabel={create.isPending || execute.isPending ? "Running…" : "Run"}
      primaryDisabled={!variant || !qty || !uom || create.isPending || execute.isPending}
      onPrimary={onCreate}
    >
      <Field label="Document number">
        <Input value={number} onChange={(e) => setNumber(e.target.value)} />
      </Field>
      <Field label="Top variant">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={variant}
          onChange={(e) => setVariant(e.target.value)}
        >
          <option value="">— select —</option>
          {variants.data?.map((v) => (
            <option key={v.id} value={v.id}>{v.code}</option>
          ))}
        </select>
      </Field>
      <Field label="Qty">
        <Input value={qty} onChange={(e) => setQty(e.target.value)} />
      </Field>
      <Field label="UoM">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={uom}
          onChange={(e) => setUom(e.target.value)}
        >
          <option value="">— select —</option>
          {uoms.data?.map((u) => (
            <option key={u.id} value={u.id}>{u.code}</option>
          ))}
        </select>
      </Field>
      <Field label="Check availability at (optional, omit = tenant-wide)">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={location}
          onChange={(e) => setLocation(e.target.value)}
        >
          <option value="">— tenant-wide —</option>
          {locations.data?.map((l) => (
            <option key={l.id} value={l.id}>{l.code} · {l.name}</option>
          ))}
        </select>
      </Field>
    </Modal>
  );
}


function ExplosionResultDrawer({
  run,
  onClose,
}: {
  run: BomExplosionRunOut;
  onClose: () => void;
}) {
  const variants = useProductVariants();
  const uoms = useUoms();
  const execute = useExecuteBomExplosion();
  const toast = useToast();

  const varById = useMemo(() => {
    const m = new Map<string, string>();
    variants.data?.forEach((v) => m.set(v.id, v.code));
    return m;
  }, [variants.data]);
  const uomById = useMemo(() => {
    const m = new Map<string, string>();
    uoms.data?.forEach((u) => m.set(u.id, u.code));
    return m;
  }, [uoms.data]);

  async function rerun() {
    try {
      await execute.mutateAsync(run.id);
      toast.success("Re-executed.");
    } catch (err) {
      const status = (err as ApiError).status;
      if (status === 409) toast.error((err as ApiError).message);
      else toast.errorFromApi(err);
    }
  }

  return (
    <Modal open title={`${run.number} · ${run.status}`} onClose={onClose}>
      <div className="space-y-3 text-sm">
        <div className="text-xs text-slate-500">
          Top: {varById.get(run.top_variant_id) ?? run.top_variant_id.slice(0, 6)} × {run.top_qty}
          {" "}{uomById.get(run.top_uom_id)} · mode {run.run_mode}
        </div>

        <div className="overflow-auto rounded border border-slate-200 bg-slate-50 p-3">
          <table className="w-full text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left">Path</th>
                <th className="text-right">Required</th>
                <th className="text-right">Available</th>
                <th className="text-right">Shortage</th>
              </tr>
            </thead>
            <tbody>
              {run.lines.map((ln) => (
                <ExplosionRow key={ln.id} ln={ln} varCodeById={varById} uomCodeById={uomById} />
              ))}
              {run.lines.length === 0 && (
                <tr>
                  <td colSpan={4} className="py-2 text-center text-slate-400">
                    No lines yet. Click Re-run.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <Button size="sm" onClick={rerun} disabled={execute.isPending}>
          {execute.isPending ? "Running…" : "Re-run"}
        </Button>
      </div>
    </Modal>
  );
}


function ExplosionRow({
  ln,
  varCodeById,
  uomCodeById,
}: {
  ln: BomExplosionLineOut;
  varCodeById: Map<string, string>;
  uomCodeById: Map<string, string>;
}) {
  const indent = ln.depth * 16;
  const shortageTone =
    Number(ln.shortage_qty) > 0 ? "font-medium text-rose-700" : "text-slate-500";
  return (
    <tr>
      <td>
        <span style={{ paddingLeft: indent }}>
          {ln.depth > 0 && <span className="text-slate-400">└ </span>}
          {varCodeById.get(ln.component_variant_id) ?? ln.component_variant_id.slice(0, 6)}
        </span>
      </td>
      <td className="text-right">
        {Number(ln.net_required_qty).toFixed(4)} {uomCodeById.get(ln.primary_uom_id)}
      </td>
      <td className="text-right">{Number(ln.available_qty).toFixed(4)}</td>
      <td className={`text-right ${shortageTone}`}>
        {Number(ln.shortage_qty).toFixed(4)}
      </td>
    </tr>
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
