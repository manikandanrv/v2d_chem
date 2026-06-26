/**
 * Reusable "module not yet wired" placeholder. Each domain gets its
 * own page in a future phase; we keep the route reachable now so the
 * nav doesn't 404 and so deep links work as soon as the real page
 * lands.
 */

import { useTranslation } from "react-i18next";

export function StubPage({ titleKey, copy }: { titleKey: string; copy?: string }) {
  const { t } = useTranslation();
  return (
    <section className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center text-slate-500">
      <h1 className="text-xl font-semibold text-slate-900">{t(titleKey)}</h1>
      <p className="mt-2 text-sm">
        {copy ?? "Wired in a follow-up phase. Backend endpoints already exist; the UI surface lands soon."}
      </p>
    </section>
  );
}
