/**
 * V2D-SNM — Customers master.
 *
 * Moved from the legacy combined ``/masters/partners`` view because
 * customers live in the Sales & Merchandising flow (orders, pricing,
 * credit limits, GSTIN). The supplier half lives at
 * ``/inventory/suppliers`` under V2D-MMI.
 */

import {
  useCreateCustomer,
  useCustomers,
  useDeleteCustomer,
  useUpdateCustomer,
} from "@/api/queries";

import { PartnerSurface } from "../partners/PartnerSurface";


export function CustomersPage() {
  const list = useCustomers();
  const create = useCreateCustomer();
  const update = useUpdateCustomer();
  const remove = useDeleteCustomer();

  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Customers</h1>
        <p className="text-sm text-slate-500">
          The sales-side party master. Customers carry GSTIN, state code,
          credit limit, payment terms, and feed into SOs, pricing, and
          shipment workflows.
        </p>
      </header>

      <PartnerSurface
        kind="Customer"
        data={list.data ?? []}
        onCreate={(b) => create.mutateAsync(b)}
        onUpdate={(id, patch) => update.mutateAsync({ id, patch })}
        onDelete={(id) => remove.mutateAsync(id)}
        isPending={create.isPending || update.isPending || remove.isPending}
      />
    </section>
  );
}
