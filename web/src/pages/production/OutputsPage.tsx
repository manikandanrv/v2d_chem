/**
 * Phase 3i — declared outputs history + create dialog.
 *
 * Declaring output is the inverse of issuing material: it creates an
 * inventory_txn credit + an output lot (or binds to an existing lot
 * via ``lot_id``). The "output_lot_code" field auto-creates a new
 * lot when the operator types a code that doesn't exist yet — same
 * behaviour as the Phase 1f service.
 */

import { useMemo, useState } from "react";

import {
  DeclareOutputOut,
  useDeclareOutput,
  useLocations,
  useOutputs,
  useProductionOrders,
  useProductVariants,
  useUoms,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { LotLineageDrawer } from "./LotLineageDrawer";

export function OutputsPage() {
  const toast = useToast();
  const outputs = useOutputs();
  const orders = useProductionOrders();
  const variants = useProductVariants();
  const locations = useLocations();
  const uoms = useUoms();
  const declare = useDeclareOutput();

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
  const [lineage, setLineage] = useState<{ lotId: string; lotLabel: string } | null>(null);
  const [poId, setPoId] = useState("");
  const [variantId, setVariantId] = useState("");
  const [locationId, setLocationId] = useState("");
  const [qty, setQty] = useState("");
  const [uomId, setUomId] = useState("");
  const [outputLotCode, setOutputLotCode] = useState("");

  function reset() {
    setPoId("");
    setVariantId("");
    setLocationId("");
    setQty("");
    setUomId("");
    setOutputLotCode("");
  }

  async function submit() {
    try {
      await declare.mutateAsync({
        production_order_id: poId,
        product_variant_id: variantId,
        location_id: locationId,
        qty_primary: qty,
        primary_uom_id: uomId,
        output_lot_code: outputLotCode || undefined,
      });
      toast.success("Output declared.");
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
          <h2 className="text-lg font-semibold">Declared outputs</h2>
          <p className="mt-1 text-xs text-slate-500">
            Inbound credits against released MOs. Polling every 15 s.
          </p>
        </div>
        <Button onClick={() => setOpen(true)}>Declare output</Button>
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
            {outputs.data?.map((row) => (
              <Row
                key={row.id}
                row={row}
                variantByCode={variantByCode}
                locationByCode={locationByCode}
                orderByNumber={orderByNumber}
                onLineage={(lotId, lotLabel) => setLineage({ lotId, lotLabel })}
              />
            ))}
            {(outputs.data?.length ?? 0) === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                  No outputs yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={open}
        title="Declare output"
        onClose={() => {
          setOpen(false);
          reset();
        }}
        primaryLabel={declare.isPending ? "Declaring…" : "Declare"}
        primaryDisabled={!poId || !variantId || !locationId || !qty || !uomId || declare.isPending}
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
        <Field label="Destination location">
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
        <Field label="Output lot code (optional)">
          <Input
            value={outputLotCode}
            onChange={(e) => setOutputLotCode(e.target.value)}
            placeholder="auto-creates a new lot when set"
          />
        </Field>
      </Modal>

      <LotLineageDrawer
        lotId={lineage?.lotId}
        lotCode={lineage?.lotLabel ?? ""}
        open={Boolean(lineage)}
        onClose={() => setLineage(null)}
      />
    </section>
  );
}

function Row({
  row,
  variantByCode,
  locationByCode,
  orderByNumber,
  onLineage,
}: {
  row: DeclareOutputOut;
  variantByCode: Map<string, string>;
  locationByCode: Map<string, string>;
  orderByNumber: Map<string, string>;
  onLineage: (lotId: string, lotLabel: string) => void;
}) {
  const lotShort = row.lot_id?.slice(0, 8) ?? "—";
  return (
    <tr>
      <Td className="font-medium">{orderByNumber.get(row.production_order_id) ?? row.production_order_id.slice(0, 8)}</Td>
      <Td>{variantByCode.get(row.product_variant_id) ?? row.product_variant_id.slice(0, 8)}</Td>
      <Td className="text-slate-600">
        {row.lot_id ? (
          <button
            type="button"
            onClick={() => onLineage(row.lot_id!, lotShort)}
            className="rounded px-1 py-0.5 font-mono text-xs text-brand-700 hover:bg-brand-50 hover:underline"
            title="Show lot lineage"
          >
            {lotShort} ↗
          </button>
        ) : (
          "—"
        )}
      </Td>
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
