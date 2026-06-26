/**
 * Phase 7 — /inventory page.
 *
 * Tabbed surface across the read-mostly inventory data:
 *   • **Balances** — qty-on-hand pivoted by (variant × location). The
 *     primary tab; opens to the same answer the production / sales
 *     teams need most ("how much do we have?").
 *   • **Lots**     — every lot with quarantine flag, click → lineage drawer.
 *   • **Locations**— bin/zone tree under every warehouse.
 *
 * Plus a single **+ Post movement** action that wraps
 * ``POST /inventory/movements`` so an admin can adjust / receive /
 * transfer without having to drop to the API. The whole page polls
 * every 30 s via ``useBalances`` so the FG/RM movements landing from
 * the production capture path show up without manual refresh.
 */

import { Fragment, useMemo, useState } from "react";

import {
  InventoryLocationOut,
  InventoryMovementKind,
  LotOut,
  PostMovementIn,
  ProductVariantOut,
  UomOut,
  WarehouseOut,
  useBalances,
  useBalancesByItem,
  type InventoryBalanceByItemOut,
  useCreateLocation,
  useCreateLot,
  useDeleteLocation,
  useDeleteLot,
  useLocations,
  useLots,
  usePostMovement,
  useProductVariants,
  useUoms,
  useUpdateLocation,
  useUpdateLot,
  useWarehouses,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toaster";
import { LotLineageDrawer } from "@/pages/production/LotLineageDrawer";

type TabKey = "balances" | "lots" | "locations";

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "balances", label: "Balances" },
  { key: "lots", label: "Lots" },
  { key: "locations", label: "Locations" },
];

export function InventoryPage() {
  const [tab, setTab] = useState<TabKey>("balances");
  const [postMovementOpen, setPostMovementOpen] = useState(false);
  const [lineageLot, setLineageLot] = useState<LotOut | null>(null);
  // MMI-UX1: create-row dialogs for the Lots / Locations tabs.
  const [newLotOpen, setNewLotOpen] = useState(false);
  const [newLocationOpen, setNewLocationOpen] = useState(false);

  const balances = useBalances();
  const balancesByItem = useBalancesByItem();
  const lots = useLots();
  const locations = useLocations();
  const warehouses = useWarehouses();
  const variants = useProductVariants();
  const uoms = useUoms();

  const variantById = useMemo(
    () => new Map((variants.data ?? []).map((v) => [v.id, v])),
    [variants.data],
  );
  const warehouseById = useMemo(
    () => new Map((warehouses.data ?? []).map((w) => [w.id, w])),
    [warehouses.data],
  );

  const tiles = useMemo(() => {
    const balRows = balances.data ?? [];
    const nonZero = balRows.filter((b) => Number(b.qty_primary) > 0);
    const quarantined = (lots.data ?? []).filter((l) => l.is_quarantined).length;
    return {
      locations: (locations.data ?? []).length,
      lots: (lots.data ?? []).length,
      quarantined,
      balanceRows: nonZero.length,
    };
  }, [balances.data, lots.data, locations.data]);

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Inventory</h1>
          <p className="mt-1 text-sm text-slate-500">
            Locations, lots, and qty-on-hand balances. Read-mostly — issues
            and outputs land via the production board; this page is the
            tenant-wide view.
          </p>
        </div>
        <div className="flex gap-2">
          {tab === "lots" && (
            <Button variant="outline" onClick={() => setNewLotOpen(true)}>+ New lot</Button>
          )}
          {tab === "locations" && (
            <Button variant="outline" onClick={() => setNewLocationOpen(true)}>+ New location</Button>
          )}
          <Button onClick={() => setPostMovementOpen(true)}>+ Post movement</Button>
        </div>
      </header>

      <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Locations" value={String(tiles.locations)} />
        <Tile label="Lots" value={String(tiles.lots)} />
        <Tile
          label="Lots in quarantine"
          value={String(tiles.quarantined)}
          tone={tiles.quarantined > 0 ? "warn" : undefined}
        />
        <Tile label="Balance rows (non-zero)" value={String(tiles.balanceRows)} />
      </div>

      <div className="mt-6 flex items-center gap-1 border-b border-slate-200">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={
              tab === t.key
                ? "rounded-t-md border border-slate-200 border-b-white bg-white px-4 py-2 text-sm font-medium text-brand-700"
                : "px-4 py-2 text-sm text-slate-600 hover:text-brand-700"
            }
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="rounded-b-lg rounded-tr-lg border border-t-0 border-slate-200 bg-white shadow-sm">
        {tab === "balances" && (
          <BalancesTable rows={balancesByItem.data ?? []} />
        )}
        {tab === "lots" && (
          <LotsTable
            rows={lots.data ?? []}
            variantById={variantById}
            onOpenLineage={setLineageLot}
          />
        )}
        {tab === "locations" && (
          <LocationsTable
            rows={locations.data ?? []}
            warehouseById={warehouseById}
          />
        )}
      </div>

      <PostMovementModal
        open={postMovementOpen}
        onClose={() => setPostMovementOpen(false)}
        variants={variants.data ?? []}
        locations={locations.data ?? []}
        lots={lots.data ?? []}
        uoms={uoms.data ?? []}
      />

      {lineageLot && (
        <LotLineageDrawer
          lotId={lineageLot.id}
          lotCode={lineageLot.code}
          open={Boolean(lineageLot)}
          onClose={() => setLineageLot(null)}
        />
      )}

      {newLotOpen && (
        <NewLotModal
          variants={variants.data ?? []}
          onClose={() => setNewLotOpen(false)}
        />
      )}
      {newLocationOpen && (
        <NewLocationModal
          warehouses={warehouses.data ?? []}
          onClose={() => setNewLocationOpen(false)}
        />
      )}
    </section>
  );
}


function NewLotModal({
  variants,
  onClose,
}: {
  variants: ProductVariantOut[];
  onClose: () => void;
}) {
  const toast = useToast();
  const create = useCreateLot();
  const [code, setCode] = useState(`LOT-${Date.now().toString(36).toUpperCase()}`);
  const [variantId, setVariantId] = useState("");
  const [supplierBatch, setSupplierBatch] = useState("");
  const [shade, setShade] = useState("");
  const [quarantine, setQuarantine] = useState(false);

  async function onSave() {
    try {
      await create.mutateAsync({
        code, product_variant_id: variantId,
        supplier_batch: supplierBatch || undefined,
        shade: shade || undefined,
        is_quarantined: quarantine,
      });
      toast.success("Lot created.");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title="New lot"
      onClose={onClose}
      primaryLabel={create.isPending ? "Saving…" : "Create lot"}
      primaryDisabled={!code || !variantId || create.isPending}
      onPrimary={onSave}
      secondaryLabel="Don't create"
    >
      <Field label="Lot code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} />
      </Field>
      <Field label="Product variant">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={variantId}
          onChange={(e) => setVariantId(e.target.value)}
        >
          <option value="">— select —</option>
          {variants.map((v) => (
            <option key={v.id} value={v.id}>{v.code} · {v.name}</option>
          ))}
        </select>
      </Field>
      <Field label="Supplier batch (optional)">
        <Input value={supplierBatch} onChange={(e) => setSupplierBatch(e.target.value)} />
      </Field>
      <Field label="Shade (optional)">
        <Input value={shade} onChange={(e) => setShade(e.target.value)} />
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={quarantine} onChange={(e) => setQuarantine(e.target.checked)} />
        <span>Start in quarantine</span>
      </label>
    </Modal>
  );
}


function NewLocationModal({
  warehouses,
  onClose,
}: {
  warehouses: WarehouseOut[];
  onClose: () => void;
}) {
  const toast = useToast();
  const create = useCreateLocation();
  const [warehouseId, setWarehouseId] = useState("");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"BIN" | "STAGING" | "QC_HOLD" | "ZONE" | "AISLE" | "RACK" | "DISPATCH">("BIN");

  async function onSave() {
    try {
      await create.mutateAsync({ warehouse_id: warehouseId, code, name, kind });
      toast.success("Location created.");
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open
      title="New location"
      onClose={onClose}
      primaryLabel={create.isPending ? "Saving…" : "Create location"}
      primaryDisabled={!warehouseId || !code || !name || create.isPending}
      onPrimary={onSave}
      secondaryLabel="Don't create"
    >
      <Field label="Warehouse">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={warehouseId}
          onChange={(e) => setWarehouseId(e.target.value)}
        >
          <option value="">— select —</option>
          {warehouses.map((w) => (
            <option key={w.id} value={w.id}>{w.code}</option>
          ))}
        </select>
      </Field>
      <Field label="Code">
        <Input value={code} onChange={(e) => setCode(e.target.value)} />
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Kind">
        <select
          className="w-full rounded border border-slate-300 px-2 py-1"
          value={kind}
          onChange={(e) => setKind(e.target.value as typeof kind)}
        >
          {(["BIN", "STAGING", "QC_HOLD", "ZONE", "AISLE", "RACK", "DISPATCH"] as const).map((k) => (
            <option key={k} value={k}>{k}</option>
          ))}
        </select>
      </Field>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Tile + tab tables
// ---------------------------------------------------------------------------

function Tile({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "warn";
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-xs uppercase tracking-wide text-slate-500">{label}</div>
      <div
        className={
          tone === "warn"
            ? "mt-1 text-2xl font-semibold text-amber-700"
            : "mt-1 text-2xl font-semibold text-slate-900"
        }
      >
        {value}
      </div>
    </div>
  );
}

function BalancesTable({ rows }: { rows: InventoryBalanceByItemOut[] }) {
  const [filter, setFilter] = useState("");
  const [hideZero, setHideZero] = useState(true);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const groupKey = (g: InventoryBalanceByItemOut) =>
    `${g.product_variant_id}@${g.location_id}`;

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return rows
      .filter((g) => !hideZero || Number(g.qty_primary) !== 0)
      .filter((g) => {
        if (!q) return true;
        return [
          g.variant_code,
          g.variant_name,
          g.location_code,
          g.location_name,
          g.warehouse_code,
          ...g.lots.map((l) => l.lot_code),
        ]
          .filter(Boolean)
          .some((s) => (s as string).toLowerCase().includes(q));
      })
      .sort((a, b) => Number(b.qty_primary) - Number(a.qty_primary));
  }, [rows, filter, hideZero]);

  const toggle = (key: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      next.has(key) ? next.delete(key) : next.add(key);
      return next;
    });

  return (
    <>
      <div className="flex items-center gap-3 border-b border-slate-100 px-4 py-3">
        <Input
          placeholder="Filter by item / lot / location…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          className="max-w-xs"
        />
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input
            type="checkbox"
            checked={hideZero}
            onChange={(e) => setHideZero(e.target.checked)}
          />
          Hide zero-qty rows
        </label>
        <span className="ml-auto text-xs text-slate-500">
          {filtered.length} / {rows.length} items
        </span>
      </div>
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50">
          <tr>
            <Th>Item</Th>
            <Th>Warehouse · location</Th>
            <Th align="right">On hand</Th>
            <Th align="right">Reserved</Th>
            <Th align="right">Available</Th>
            <Th align="right">Lots</Th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {filtered.length === 0 ? (
            <tr>
              <td colSpan={6} className="px-4 py-8 text-center text-sm text-slate-500">
                No balances match.
              </td>
            </tr>
          ) : (
            filtered.map((g) => {
              const key = groupKey(g);
              const isOpen = expanded.has(key);
              // A single lot-less bucket isn't worth an accordion.
              const multiLot =
                g.lots.length > 1 ||
                (g.lots.length === 1 && g.lots[0].lot_id !== null);
              return (
                <Fragment key={key}>
                  <tr
                    className={multiLot ? "cursor-pointer hover:bg-slate-50" : ""}
                    onClick={multiLot ? () => toggle(key) : undefined}
                  >
                    <Td>
                      <div className="flex items-center gap-1.5">
                        {multiLot ? (
                          <span className="text-slate-400">{isOpen ? "▾" : "▸"}</span>
                        ) : (
                          <span className="w-3" />
                        )}
                        <div>
                          <div className="font-mono text-[12px] text-slate-900">
                            {g.variant_code ?? g.product_variant_id.slice(0, 8)}
                          </div>
                          {g.variant_name && (
                            <div className="text-xs text-slate-500">{g.variant_name}</div>
                          )}
                        </div>
                      </div>
                    </Td>
                    <Td>
                      <div className="text-slate-900">
                        {g.warehouse_code ?? "—"}{" "}
                        <span className="text-slate-400">·</span>{" "}
                        {g.location_code ?? g.location_id.slice(0, 8)}
                      </div>
                      {g.location_name && (
                        <div className="text-xs text-slate-500">{g.location_name}</div>
                      )}
                    </Td>
                    <td className="px-4 py-2 text-right">
                      {g.pack_uom_code && g.pack_count != null ? (
                        // Composite units → "N BAG26 (M KG)" (+ loose if a
                        // partial pack remains).
                        <div className="font-medium tabular-nums text-slate-900">
                          {g.pack_count} {g.pack_uom_code}
                          {Number(g.loose_qty) > 0
                            ? ` + ${_num(g.loose_qty)} ${g.loose_uom_code ?? ""}`
                            : ""}
                          <span className="ml-1 text-xs font-normal text-slate-400">
                            ({_num(g.simple_qty)} {g.loose_uom_code})
                          </span>
                        </div>
                      ) : (
                        <div className="font-medium tabular-nums text-slate-900">
                          {_num(g.qty_primary)}
                          {g.uom_code ? (
                            <span className="ml-1 text-xs text-slate-400">{g.uom_code}</span>
                          ) : null}
                        </div>
                      )}
                    </td>
                    <NumTd value={g.reserved_qty} suffix={g.uom_code ?? undefined} />
                    <NumTd value={g.available_qty} suffix={g.uom_code ?? undefined} />
                    <Td align="right">
                      <span className="text-xs text-slate-500">
                        {multiLot ? `${g.lots.length} lot(s)` : "—"}
                      </span>
                    </Td>
                  </tr>
                  {isOpen &&
                    g.lots.map((lot, i) => (
                      <tr key={`${key}:${lot.lot_id ?? "null"}`} className="bg-slate-50/60">
                        <Td>
                          <div className="flex items-center gap-1.5 pl-5">
                            <span className="text-[10px] text-slate-400">
                              #{i + 1}
                            </span>
                            {lot.lot_code ? (
                              <span className="font-mono text-[11px] text-slate-700">
                                {lot.lot_code}
                              </span>
                            ) : (
                              <span className="text-xs text-slate-400">no lot</span>
                            )}
                            {i === 0 && multiLot && (
                              <span className="rounded bg-emerald-100 px-1 text-[10px] text-emerald-700">
                                FIFO next
                              </span>
                            )}
                          </div>
                        </Td>
                        <Td>
                          <span className="text-xs text-slate-400">— same location —</span>
                        </Td>
                        <NumTd value={lot.qty_primary} suffix={g.uom_code ?? undefined} />
                        <NumTd value={lot.reserved_qty} suffix={g.uom_code ?? undefined} />
                        <NumTd value={lot.available_qty} suffix={g.uom_code ?? undefined} />
                        <Td align="right">{null}</Td>
                      </tr>
                    ))}
                </Fragment>
              );
            })
          )}
        </tbody>
      </table>
    </>
  );
}

function LotsTable({
  rows,
  variantById,
  onOpenLineage,
}: {
  rows: LotOut[];
  variantById: Map<string, ProductVariantOut>;
  onOpenLineage: (lot: LotOut) => void;
}) {
  const [filter, setFilter] = useState("");
  const [onlyQuarantine, setOnlyQuarantine] = useState(false);
  const [gradeFilter, setGradeFilter] = useState<"" | "A" | "B" | "C" | "REJECT">("");

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return rows
      .filter((l) => !onlyQuarantine || l.is_quarantined)
      .filter((l) => !gradeFilter || l.loom_state_grade === gradeFilter)
      .filter((l) => {
        if (!q) return true;
        const v = variantById.get(l.product_variant_id);
        return [l.code, l.supplier_batch, l.shade, v?.code, v?.name]
          .filter(Boolean)
          .some((s) => (s as string).toLowerCase().includes(q));
      });
  }, [rows, filter, onlyQuarantine, gradeFilter, variantById]);

  return (
    <>
      <div className="flex items-center gap-3 border-b border-slate-100 px-4 py-3">
        <Input
          placeholder="Filter by lot / variant / shade…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          className="max-w-xs"
        />
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input
            type="checkbox"
            checked={onlyQuarantine}
            onChange={(e) => setOnlyQuarantine(e.target.checked)}
          />
          Only quarantined
        </label>
        <label className="flex items-center gap-2 text-xs text-slate-600">
          <span className="uppercase tracking-wider text-slate-400">Grade</span>
          <select
            value={gradeFilter}
            onChange={(e) => setGradeFilter(e.target.value as typeof gradeFilter)}
            className="h-7 rounded-md border border-slate-300 bg-white px-2 text-sm"
          >
            <option value="">any</option>
            <option value="A">A</option>
            <option value="B">B</option>
            <option value="C">C</option>
            <option value="REJECT">REJECT</option>
          </select>
        </label>
        <span className="ml-auto text-xs text-slate-500">
          {filtered.length} / {rows.length} lots
        </span>
      </div>
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50">
          <tr>
            <Th>Lot code</Th>
            <Th>Variant</Th>
            <Th>Supplier batch</Th>
            <Th>Shade</Th>
            <Th>Grade</Th>
            <Th>Status</Th>
            <Th align="right">Lineage</Th>
            <Th align="right">Actions</Th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {filtered.length === 0 ? (
            <tr>
              <td colSpan={8} className="px-4 py-8 text-center text-sm text-slate-500">
                No lots match.
              </td>
            </tr>
          ) : (
            filtered.map((l) => {
              const v = variantById.get(l.product_variant_id);
              return (
                <tr key={l.id}>
                  <Td>
                    <span className="font-mono text-[12px] text-slate-900">{l.code}</span>
                  </Td>
                  <Td>
                    <div className="font-mono text-[12px] text-slate-900">
                      {v?.code ?? l.product_variant_id.slice(0, 8)}
                    </div>
                    {v?.name && <div className="text-xs text-slate-500">{v.name}</div>}
                  </Td>
                  <Td>
                    {l.supplier_batch ?? <span className="text-slate-400">—</span>}
                  </Td>
                  <Td>{l.shade ?? <span className="text-slate-400">—</span>}</Td>
                  <Td>
                    <GradeChip grade={l.loom_state_grade} />
                  </Td>
                  <Td>
                    {l.is_quarantined ? (
                      <Badge variant="pending">QUARANTINED</Badge>
                    ) : (
                      <Badge variant="active">CLEARED</Badge>
                    )}
                  </Td>
                  <Td align="right">
                    <Button size="sm" variant="outline" onClick={() => onOpenLineage(l)}>
                      View
                    </Button>
                  </Td>
                  <Td align="right">
                    <LotRowActions lot={l} />
                  </Td>
                </tr>
              );
            })
          )}
        </tbody>
      </table>
    </>
  );
}

function LotRowActions({ lot }: { lot: LotOut }) {
  const updateLot = useUpdateLot();
  const deleteLot = useDeleteLot();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  return (
    <>
      <div className="inline-flex gap-1">
        <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
          Edit
        </Button>
        <Button
          size="sm"
          variant="destructive"
          disabled={deleteLot.isPending}
          onClick={async () => {
            if (!window.confirm(
              `Delete lot "${lot.code}"? Fails if any inventory movement or traceability link references it.`,
            )) return;
            try {
              await deleteLot.mutateAsync(lot.id);
              toast.success(`Deleted ${lot.code}`);
            } catch (e) {
              toast.errorFromApi(e);
            }
          }}
        >
          Delete
        </Button>
      </div>
      {editing && (
        <EditLotModal
          lot={lot}
          busy={updateLot.isPending}
          onClose={() => setEditing(false)}
          onSave={async (body) => {
            try {
              await updateLot.mutateAsync({ id: lot.id, body });
              toast.success(`Updated ${lot.code}`);
              setEditing(false);
            } catch (e) {
              toast.errorFromApi(e);
            }
          }}
        />
      )}
    </>
  );
}

function EditLotModal({
  lot,
  busy,
  onClose,
  onSave,
}: {
  lot: LotOut;
  busy: boolean;
  onClose: () => void;
  onSave: (body: Record<string, unknown>) => void;
}) {
  const [supplierBatch, setSupplierBatch] = useState(lot.supplier_batch ?? "");
  const [shade, setShade] = useState(lot.shade ?? "");
  const [isQuarantined, setIsQuarantined] = useState(lot.is_quarantined);
  return (
    <Modal
      open
      title={`Edit lot ${lot.code}`}
      onClose={onClose}
      primaryLabel={busy ? "Saving…" : "Save"}
      primaryDisabled={busy}
      onPrimary={() =>
        onSave({
          supplier_batch: supplierBatch || null,
          shade: shade || null,
          is_quarantined: isQuarantined,
        })
      }
    >
      <div className="space-y-3 text-sm">
        <label className="block">
          <span className="mb-1 block font-medium text-slate-700">Supplier batch</span>
          <Input
            value={supplierBatch}
            onChange={(e) => setSupplierBatch(e.target.value)}
            placeholder="(optional)"
          />
        </label>
        <label className="block">
          <span className="mb-1 block font-medium text-slate-700">Shade</span>
          <Input
            value={shade}
            onChange={(e) => setShade(e.target.value)}
            placeholder="(optional)"
          />
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={isQuarantined}
            onChange={(e) => setIsQuarantined(e.target.checked)}
          />
          Quarantined (block downstream issues until cleared)
        </label>
      </div>
    </Modal>
  );
}

function LocationsTable({
  rows,
  warehouseById,
}: {
  rows: InventoryLocationOut[];
  warehouseById: Map<string, WarehouseOut>;
}) {
  const [filter, setFilter] = useState("");
  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return rows
      .filter((l) => {
        if (!q) return true;
        const wh = warehouseById.get(l.warehouse_id);
        return [l.code, l.name, l.kind, wh?.code, wh?.name]
          .filter(Boolean)
          .some((s) => (s as string).toLowerCase().includes(q));
      })
      .sort((a, b) => a.code.localeCompare(b.code));
  }, [rows, filter, warehouseById]);

  return (
    <>
      <div className="flex items-center gap-3 border-b border-slate-100 px-4 py-3">
        <Input
          placeholder="Filter by location / warehouse / kind…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          className="max-w-xs"
        />
        <span className="ml-auto text-xs text-slate-500">
          {filtered.length} / {rows.length} locations
        </span>
      </div>
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50">
          <tr>
            <Th>Warehouse</Th>
            <Th>Code</Th>
            <Th>Name</Th>
            <Th>Kind</Th>
            <Th>Active</Th>
            <Th align="right">Actions</Th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {filtered.length === 0 ? (
            <tr>
              <td colSpan={6} className="px-4 py-8 text-center text-sm text-slate-500">
                No locations match.
              </td>
            </tr>
          ) : (
            filtered.map((l) => {
              const wh = warehouseById.get(l.warehouse_id);
              return (
                <tr key={l.id}>
                  <Td>
                    <div className="font-mono text-[12px] text-slate-900">
                      {wh?.code ?? l.warehouse_id.slice(0, 8)}
                    </div>
                    {wh?.name && <div className="text-xs text-slate-500">{wh.name}</div>}
                  </Td>
                  <Td>
                    <span className="font-mono text-[12px]">{l.code}</span>
                  </Td>
                  <Td>{l.name}</Td>
                  <Td>
                    <Badge variant={l.kind === "QC_HOLD" ? "pending" : "default"}>
                      {l.kind}
                    </Badge>
                  </Td>
                  <Td>
                    {l.is_active ? (
                      <Badge variant="active">ACTIVE</Badge>
                    ) : (
                      <Badge variant="revoked">INACTIVE</Badge>
                    )}
                  </Td>
                  <Td align="right">
                    <LocationRowActions location={l} />
                  </Td>
                </tr>
              );
            })
          )}
        </tbody>
      </table>
    </>
  );
}

function LocationRowActions({ location }: { location: InventoryLocationOut }) {
  const updateLocation = useUpdateLocation();
  const deleteLocation = useDeleteLocation();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  return (
    <>
      <div className="inline-flex gap-1">
        <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
          Edit
        </Button>
        <Button
          size="sm"
          variant="destructive"
          disabled={deleteLocation.isPending}
          onClick={async () => {
            if (!window.confirm(
              `Delete location "${location.code}"? Fails if any inventory movement, balance, or shipment references it.`,
            )) return;
            try {
              await deleteLocation.mutateAsync(location.id);
              toast.success(`Deleted ${location.code}`);
            } catch (e) {
              toast.errorFromApi(e);
            }
          }}
        >
          Delete
        </Button>
      </div>
      {editing && (
        <EditLocationModal
          location={location}
          busy={updateLocation.isPending}
          onClose={() => setEditing(false)}
          onSave={async (body) => {
            try {
              await updateLocation.mutateAsync({ id: location.id, body });
              toast.success(`Updated ${location.code}`);
              setEditing(false);
            } catch (e) {
              toast.errorFromApi(e);
            }
          }}
        />
      )}
    </>
  );
}

function EditLocationModal({
  location,
  busy,
  onClose,
  onSave,
}: {
  location: InventoryLocationOut;
  busy: boolean;
  onClose: () => void;
  onSave: (body: Record<string, unknown>) => void;
}) {
  const [name, setName] = useState(location.name);
  const [isActive, setIsActive] = useState(location.is_active);
  return (
    <Modal
      open
      title={`Edit location ${location.code}`}
      onClose={onClose}
      primaryLabel={busy ? "Saving…" : "Save"}
      primaryDisabled={busy || !name.trim()}
      onPrimary={() => onSave({ name: name.trim(), is_active: isActive })}
    >
      <div className="space-y-3 text-sm">
        <label className="block">
          <span className="mb-1 block font-medium text-slate-700">Name</span>
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(e) => setIsActive(e.target.checked)}
          />
          Active
        </label>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Post-movement modal
// ---------------------------------------------------------------------------

const MOVEMENT_KINDS: InventoryMovementKind[] = [
  "RECEIPT",
  "ISSUE",
  "TRANSFER",
  "ADJUST",
];

function PostMovementModal({
  open,
  onClose,
  variants,
  locations,
  lots,
  uoms,
}: {
  open: boolean;
  onClose: () => void;
  variants: ProductVariantOut[];
  locations: InventoryLocationOut[];
  lots: LotOut[];
  uoms: UomOut[];
}) {
  const post = usePostMovement();
  const toast = useToast();
  const [form, setForm] = useState<PostMovementIn>({
    kind: "RECEIPT",
    product_variant_id: "",
    location_id: "",
    qty_primary: "",
    primary_uom_id: "",
  });

  const lotsForVariant = useMemo(
    () => lots.filter((l) => l.product_variant_id === form.product_variant_id),
    [lots, form.product_variant_id],
  );

  const isTransfer = form.kind === "TRANSFER";

  const valid =
    form.kind &&
    form.product_variant_id &&
    form.location_id &&
    form.qty_primary &&
    Number(form.qty_primary) !== 0 &&
    form.primary_uom_id &&
    (!isTransfer || Boolean(form.counterparty_location_id));

  function reset() {
    setForm({
      kind: "RECEIPT",
      product_variant_id: "",
      location_id: "",
      qty_primary: "",
      primary_uom_id: "",
    });
  }

  async function onSubmit() {
    try {
      await post.mutateAsync(form);
      toast.success(`${form.kind} posted`);
      reset();
      onClose();
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => {
        reset();
        onClose();
      }}
      title="Post inventory movement"
      primaryLabel="Post"
      primaryDisabled={!valid || post.isPending}
      onPrimary={onSubmit}
    >
      <Field label="Kind">
        <select
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
          value={form.kind}
          onChange={(e) =>
            setForm({ ...form, kind: e.target.value as InventoryMovementKind })
          }
        >
          {MOVEMENT_KINDS.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Product variant">
        <select
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
          value={form.product_variant_id}
          onChange={(e) =>
            setForm({ ...form, product_variant_id: e.target.value, lot_id: undefined })
          }
        >
          <option value="">— pick a variant —</option>
          {variants.map((v) => (
            <option key={v.id} value={v.id}>
              {v.code} · {v.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label={isTransfer ? "From location" : "Location"}>
        <select
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
          value={form.location_id}
          onChange={(e) => setForm({ ...form, location_id: e.target.value })}
        >
          <option value="">— pick a location —</option>
          {locations.map((l) => (
            <option key={l.id} value={l.id}>
              {l.code} · {l.kind}
            </option>
          ))}
        </select>
      </Field>
      {isTransfer && (
        <Field label="To location">
          <select
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
            value={form.counterparty_location_id ?? ""}
            onChange={(e) =>
              setForm({ ...form, counterparty_location_id: e.target.value || undefined })
            }
          >
            <option value="">— pick destination —</option>
            {locations.map((l) => (
              <option key={l.id} value={l.id}>
                {l.code} · {l.kind}
              </option>
            ))}
          </select>
        </Field>
      )}
      <Field label="Lot (optional)">
        <select
          className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
          value={form.lot_id ?? ""}
          onChange={(e) => setForm({ ...form, lot_id: e.target.value || undefined })}
          disabled={!form.product_variant_id}
        >
          <option value="">— no lot —</option>
          {lotsForVariant.map((l) => (
            <option key={l.id} value={l.id}>
              {l.code}
            </option>
          ))}
        </select>
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Qty">
          <Input
            type="number"
            step="0.001"
            value={form.qty_primary}
            onChange={(e) => setForm({ ...form, qty_primary: e.target.value })}
          />
        </Field>
        <Field label="UoM">
          <select
            className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm"
            value={form.primary_uom_id}
            onChange={(e) => setForm({ ...form, primary_uom_id: e.target.value })}
          >
            <option value="">— pick UoM —</option>
            {uoms.map((u) => (
              <option key={u.id} value={u.id}>
                {u.code}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <Field label="Note (optional)">
        <Input
          value={form.note ?? ""}
          onChange={(e) => setForm({ ...form, note: e.target.value || undefined })}
        />
      </Field>
    </Modal>
  );
}

function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="text-xs font-medium text-slate-600">{label}</span>
      <div className="mt-1">{children}</div>
    </label>
  );
}

function GradeChip({ grade }: { grade: LotOut["loom_state_grade"] }) {
  if (!grade) return <span className="text-slate-400">—</span>;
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


function Th({ children, align }: { children: React.ReactNode; align?: "right" }) {
  return (
    <th
      className={
        align === "right"
          ? "px-4 py-2 text-right text-[11px] font-medium uppercase tracking-wide text-slate-500"
          : "px-4 py-2 text-left text-[11px] font-medium uppercase tracking-wide text-slate-500"
      }
    >
      {children}
    </th>
  );
}

function Td({
  children,
  align,
}: {
  children: React.ReactNode;
  align?: "right";
}) {
  return (
    <td
      className={
        align === "right"
          ? "px-4 py-2 text-right align-top"
          : "px-4 py-2 align-top"
      }
    >
      {children}
    </td>
  );
}

// Format a numeric string (up to 3 fraction digits, trailing zeros dropped).
function _num(v: string | null | undefined): string {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? n.toLocaleString(undefined, { maximumFractionDigits: 3 }) : String(v ?? "");
}

function NumTd({
  value,
  bold,
  suffix,
}: {
  value: string;
  bold?: boolean;
  suffix?: string;
}) {
  const n = Number(value);
  if (!Number.isFinite(n) || n === 0) {
    return (
      <td className="px-4 py-2 text-right text-slate-400">—</td>
    );
  }
  return (
    <td
      className={
        bold
          ? "px-4 py-2 text-right font-medium text-slate-900 tabular-nums"
          : "px-4 py-2 text-right text-slate-700 tabular-nums"
      }
    >
      {n.toLocaleString(undefined, { maximumFractionDigits: 3 })}
      {suffix ? <span className="ml-1 text-xs text-slate-400">{suffix}</span> : null}
    </td>
  );
}
