"use client";

import dynamic from "next/dynamic";
import { DeepDive } from "@/components/analysis/DeepDive";
import { AnalysisSkeleton } from "@/components/analysis/ui";
import { GarminPersonalPanel } from "@/components/garmin/GarminPersonalPanel";

const DataQualityWorkspace = dynamic(
  () => import("@/components/quality/DataQualityWorkspace").then((m) => m.DataQualityWorkspace),
  { loading: () => <AnalysisSkeleton className="h-72" /> },
);
const SessionClassificationQuality = dynamic(() => import("@/components/analysis/SessionClassificationQuality"));

export default function DataQualityPage() {
  return (
    <div className="space-y-4">
      <header className="space-y-1">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Data</p>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Datakvalitet</h1>
        <p className="text-sm text-slate-600">Hvor pålitelig datagrunnlaget er, og hva som mangler.</p>
      </header>
      <DataQualityWorkspace />
      <GarminPersonalPanel />
      <DeepDive title="Hvor godt kjenner appen treningen din?">
        <SessionClassificationQuality />
      </DeepDive>
    </div>
  );
}
