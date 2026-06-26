/**
 * Phase 3i — material issues history + create dialog.
 *
 * Issuing material is a one-shot mutation: it creates a
 * ``prod_material_issue`` row + an ``inventory_txn`` debit against
 * the source location. The list polls every 15 s so the floor team
 * sees their issues land in real time.
 */

import { useMemo, useState } from "react";

import {
  IssueMaterialOut,
  useIssueMaterial,
  useLocations,
  useLots,
  useMaterialIssues,
  useProductionOrders,
  useProductVariants,
  useUoms,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";

export function MaterialIssuesPage() {
  const toast = useToast();
  const issues = useMaterialIssues();
  const orders = useProductionOrders();
  const variants = useProductVariants();
  const locations = useLocations();
  const uoms = useUoms();
  const lots = useLots();
  const issue = useIssueMaterial();

  const variantByCode = useMemo(() => {
    const m = new Map<string, string>();
    variants.data?.forEach((v) => m.set(v.id, v.code));
    return m;
  }, [variants.data]);
  const locationByCode = useMemo(() => {
    const m = new Map<string, string>();
    locations.data?.forEach((l) => m.set(l.id, l.code));
    return m;
  }, [locations.data]);
  const orderByNumber = useMemo(() => {
    const m = new Map<string, string>();
    orders.data?.forEach((o) => m.set(o.id, o.number));
    return m;
  }, [orders.data]);

  const [open, setOpen] = useState(false);
  const [poId, setPoId] = useState("");
  const [variantId, setVariantId] = useState("");
  const [lotId, setLotId] = useState("");
  const [locationId, setLocationId] = useState("");
  const [qty, setQty] = useState("");
  const [uomId, setUomId] = useState("");

  function reset() {
    setPoId("");
    setVariantId("");
    setLotId("");
    setLocationId("");
    setQty("");
    setUomId("");
  }

  async function submit() {
    try {
      await issue.mutateAsync({
        production_order_id: poId,
        product_variant_id: variantId,
        lot_id: lotId || undefined,
        location_id: locationId,
        qty_primary: qty,
        primary_uom_id: uomId,
      });
      toast.success("Material issued.");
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
          <h2 className="text-lg font-semibold">Material issues</h2>
          <p className="mt-1 text-xs text-slate-500">
            Outbound consumption against released MOs. Polling every 15 s.
          </p>
        </div>
        <Button onClick={() => setOpen(true)}>Issue material</Button>
      </header>

      <div className="mt-4 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>MO</Th>
              <Th>Variant</Th>
              <Th>Lot</Th>
              <Th>Qty</Th>
              <Th>Location</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {issues.data?.map((row) => (
              <Row key={row.id} row={row} variantByCode={variantByCode} locationByCode={locationByCode} orderByNumber={orderByNumber} lots={lots.data ?? []} />
            ))}
            {(issues.data?.length ?? 0) === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                  No material issues yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={open}
        title="Issue material"
        onClose={() => {
          setOpen(false);
          reset();
        }}
        primaryLabel={issue.isPending ? "Issuing…" : "Issue"}
        primaryDisabled={!poId || !variantId || !locationId || !qty || !uomId || issue.isPending}
        onPrimary={submit}
      >
        <Field label="Production order">
          <Select
            value={poId}
            onChange={setPoId}
            options={(orders.data ?? []).map((o) => ({ value: o.id, label: `${o.number} · ${o.status}` }))}
          />
        </Field>
        <Field label="Variant">
          <Select
            value={variantId}
            onChange={setVariantId}
            options={(variants.data ?? []).map((v) => ({ value: v.id, label: `${v.code} · ${v.name}` }))}
          />
        </Field>
        <Field label="Lot (optional)">
          <Select
            value={lotId}
            onChange={setLotId}
            options={[
              { value: "", label: "— no lot —" },
              ...(lots.data ?? [])
                .filter((l) => !variantId || l.product_variant_id === variantId)
                .map((l) => ({ value: l.id, label: l.code })),
            ]}
          />
        </Field>
        <Field label="Source location">
          <Select
            value={locationId}
            onChange={setLocationId}
            options={(locations.data ?? []).map((l) => ({ value: l.id, label: `${l.code} · ${l.kind}` }))}
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Qty">
            <Input inputMode="decimal" value={qty} onChange={(e) => setQty(e.target.value)} />
          </Field>
          <Field label="UoM">
            <Select
              value={uomId}
              onChange={setUomId}
              options={(uoms.data ?? []).map((u) => ({ value: u.id, label: u.code }))}
            />
          </Field>
        </div>
      </Modal>
    </section>
  );
}

function Row({
  row,
  variantByCode,
  locationByCode,
  orderByNumber,
  lots,
}: {
  row: IssueMaterialOut;
  variantByCode: Map<string, string>;
  locationByCode: Map<string, string>;
  orderByNumber: Map<string, string>;
  lots: Array<{ id: string; code: string }>;
}) {
  const lotCode = row.lot_id ? lots.find((l) => l.id === row.lot_id)?.code : null;
  return (
    <tr>
      <Td className="font-medium">{orderByNumber.get(row.production_order_id) ?? row.production_order_id.slice(0, 8)}</Td>
      <Td>{variantByCode.get(row.product_variant_id) ?? row.product_variant_id.slice(0, 8)}</Td>
      <Td className="text-slate-600">{lotCode ?? "—"}</Td>
      <Td className="tabular-nums">{Number(row.qty_primary).toLocaleString()}</Td>
      <Td>{locationByCode.get(row.location_id) ?? row.location_id.slice(0, 8)}</Td>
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

function Select({
  value,
  onChange,
  options,
}: {
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
}) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
    >
      <option value="">—</option>
      {options.map((o) => (
        <option key={o.value || "__empty"} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}
