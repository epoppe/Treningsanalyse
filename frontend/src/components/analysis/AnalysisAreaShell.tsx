"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { ANALYSIS_AREAS, areaById, parseAreaView, viewHref, type AnalysisAreaId } from "@/content/analysisAreas";
import { areaSwitchHref } from "@/content/analysisFilters";
import { cn } from "@/lib/utils";

export function AnalysisAreaShell({
  areaId,
  children,
}: {
  areaId: AnalysisAreaId;
  children: React.ReactNode;
}) {
  const area = areaById(areaId)!;
  const pathname = usePathname() || area.href;
  const searchParams = useSearchParams();
  const view = parseAreaView(area, searchParams.get("visning"));

  return (
    <div className="mx-auto max-w-6xl min-w-0 space-y-4">
      <nav aria-label="Analyseområder" className="flex max-w-full gap-1 overflow-x-auto">
        {ANALYSIS_AREAS.map((item) => {
          const active = item.id === areaId;
          return (
            <Link
              key={item.id}
              href={areaSwitchHref(item.id, searchParams.toString())}
              aria-current={active ? "page" : undefined}
              className={cn(
                "whitespace-nowrap rounded-lg px-3 py-2 text-sm font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900",
                active ? "bg-slate-900 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200",
              )}
            >
              {item.label}
            </Link>
          );
        })}
      </nav>

      <header className="space-y-1">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Analyse · {area.label}</p>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{area.question}</h1>
        <p className="max-w-2xl text-sm text-slate-600">{area.description}</p>
      </header>

      <nav aria-label={`${area.label}-visninger`} className="flex max-w-full gap-1 overflow-x-auto border-b border-slate-200">
        {area.views.map((item) => {
          const href = viewHref(pathname, item.id, searchParams.toString());
          const active = view === item.id;
          return (
            <Link
              key={item.id}
              href={href}
              aria-current={active ? "page" : undefined}
              className={cn(
                "-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900",
                active ? "border-slate-900 text-slate-900" : "border-transparent text-slate-500 hover:text-slate-800",
              )}
            >
              {item.label}
            </Link>
          );
        })}
      </nav>

      {children}

      <details className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
        <summary className="cursor-pointer text-sm font-medium text-slate-900">Metode og datagrunnlag</summary>
        <p className="mt-2 text-sm text-slate-600">
          Visningene gjenbruker eksisterende beregninger. Garmin-målinger, Garmin-estimater og appens egne tall holdes adskilt der forskjellen påvirker tolkningen.
          Sammenhenger er observasjonelle og beskriver ikke årsak. Manglende grunnlag vises i den enkelte analysen.
        </p>
      </details>
    </div>
  );
}
