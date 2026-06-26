/**
 * MMI-A — placeholder page for stores functions whose backend ships
 * with the migration but whose full UX lands in later phases (MMI-B
 * → MMI-I per ``docs/mmi/02.v2d-erp-mmi-stores-inventory-architecture.md``).
 *
 * The route surfaces the function in the sidebar today so operators
 * can see the planned shape of the module; the page renders a
 * concise "coming in phase X" notice + a count of any backend rows
 * that already exist (via the supplied count hook).
 */

import { ReactNode } from "react";


export function MmiStubPage({
  title,
  description,
  phase,
  count,
}: {
  title: string;
  description: string;
  phase: string;
  count?: number | string | ReactNode;
}) {
  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">{title}</h1>
        <p className="text-sm text-slate-500">{description}</p>
      </header>

      <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">
        <div className="flex items-baseline gap-3">
          <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-semibold uppercase text-amber-800">
            {phase}
          </span>
          <p className="text-sm text-amber-900">
            Backend CRUD shipped in MMI-A. Full operator workflow lands
            in the matching phase per the rollout plan.
          </p>
        </div>
        {count !== undefined && (
          <p className="mt-3 text-xs text-amber-900">
            Current row count: <strong>{count}</strong>
          </p>
        )}
      </div>
    </section>
  );
}
