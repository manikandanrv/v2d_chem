/**
 * Phase 3j Quality dashboard.
 *
 * Five tabs sharing the page header:
 *   QC plans · Inspections · NCs · CAPAs · Certificates
 *
 * Each tab is a thin list+create surface; status workflows
 * (close inspection, advance NC, advance CAPA) live inline on the
 * row actions so the QC manager doesn't have to drill in for the
 * common case.
 */

import { useState } from "react";

import { cn } from "@/lib/utils";
import { CapasPage } from "./quality/CapasPage";
import { CertificatesPage } from "./quality/CertificatesPage";
import { InspectionsPage } from "./quality/InspectionsPage";
import { NonConformancesPage } from "./quality/NonConformancesPage";
import { QcPlansPage } from "./quality/QcPlansPage";

type QualityTab = "plans" | "inspections" | "ncs" | "capas" | "certificates";

export function QualityPage() {
  const [tab, setTab] = useState<QualityTab>("plans");

  return (
    <section>
      <header>
        <h1 className="text-2xl font-semibold">Quality</h1>
        <p className="mt-1 text-sm text-slate-500">
          QC plans, inspection lots, non-conformances, CAPAs and certificates.
        </p>
      </header>

      <div className="mt-4 flex gap-2 border-b border-slate-200">
        <TabButton active={tab === "plans"} onClick={() => setTab("plans")}>
          QC Plans
        </TabButton>
        <TabButton active={tab === "inspections"} onClick={() => setTab("inspections")}>
          Inspections
        </TabButton>
        <TabButton active={tab === "ncs"} onClick={() => setTab("ncs")}>
          NCs
        </TabButton>
        <TabButton active={tab === "capas"} onClick={() => setTab("capas")}>
          CAPAs
        </TabButton>
        <TabButton active={tab === "certificates"} onClick={() => setTab("certificates")}>
          Certificates
        </TabButton>
      </div>

      <div className="mt-4">
        {tab === "plans" && <QcPlansPage />}
        {tab === "inspections" && <InspectionsPage />}
        {tab === "ncs" && <NonConformancesPage />}
        {tab === "capas" && <CapasPage />}
        {tab === "certificates" && <CertificatesPage />}
      </div>
    </section>
  );
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className={cn(
        "border-b-2 px-3 py-2 text-sm font-medium",
        active ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-700",
      )}
    >
      {children}
    </button>
  );
}
