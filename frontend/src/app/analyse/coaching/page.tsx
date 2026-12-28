"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { AnalysisSkeleton } from "@/components/analysis/ui";

const CoachingEvidencePanel = dynamic(
  () => import("@/components/analysis/CoachingEvidencePanel").then((m) => m.CoachingEvidencePanel),
  { loading: () => <AnalysisSkeleton className="h-72" /> },
);

export default function CoachingPage() {
  return (
    <div className="space-y-4">
      <header className="space-y-1">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Analyse</p>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Coaching-evidens</h1>
        <p className="text-sm text-slate-600">
          Grunnlaget bak anbefalingene. Selve planen og rådene ligger under Plan.
        </p>
      </header>
      <CoachingEvidencePanel />
      <Link href="/plan" className="text-sm underline">Åpne plan, mål og råd</Link>
    </div>
  );
}
