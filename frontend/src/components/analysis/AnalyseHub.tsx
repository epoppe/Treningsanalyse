"use client";

import Link from "next/link";
import { ANALYSIS_AREAS } from "@/content/analysisAreas";

export function AnalyseHub() {
  return (
    <div className="mx-auto max-w-6xl min-w-0 space-y-4">
      <header className="space-y-1">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Analyse</p>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Hva vil du vite?</h1>
        <p className="max-w-2xl text-sm text-slate-600">
          Velg spørsmålet du vil undersøke. Hver visning åpner bare de analysene som hører til.
        </p>
      </header>
      <div className="grid gap-3 md:grid-cols-2">
        {ANALYSIS_AREAS.map((area) => (
          <Link
            key={area.id}
            href={area.href}
            className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900"
          >
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">{area.label}</p>
            <h2 className="mt-1 text-lg font-semibold text-slate-900">{area.question}</h2>
            <p className="mt-1 text-sm text-slate-600">{area.description}</p>
          </Link>
        ))}
      </div>
      <p className="text-sm text-slate-600">
        Datagrunnlaget sjekkes under{" "}
        <Link href="/data" className="underline">Data og innstillinger</Link>
        . Coaching-evidens ligger under{" "}
        <Link href="/analyse/coaching" className="underline">Coaching</Link>.
      </p>
    </div>
  );
}
