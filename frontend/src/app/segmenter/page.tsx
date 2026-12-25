"use client";

import Link from "next/link";
import { Suspense, useMemo, useState } from "react";
import { parseEnum, useUrlState } from "@/hooks/useUrlState";
import { LoadingState } from "@/components/ui/PagePrimitives";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { SegmentMap } from "@/components/segments/SegmentMap";
import { SegmentQualityBadge } from "@/components/segments/SegmentQualityBadge";
import { formatDistance, formatDuration, formatGrade } from "@/components/segments/segmentFormat";
import { useSegmentGeometry, useSegmentLibrary } from "@/hooks/useSegmentLibrary";

const FILTERS = [
  ["all", "Alle segmenter"],
  ["favorite", "Favoritter"],
  ["UPHILL", "Motbakker"],
  ["DOWNHILL", "Nedoverbakker"],
  ["FLAT", "Flate segmenter"],
  ["STANDARD_DISTANCE", "Standarddistanser"],
  ["USER_DEFINED", "Brukerdefinerte"],
] as const;

function SegmentLibraryInner() {
  const { get, replaceParams } = useUrlState();
  const filter = parseEnum(get("tab") || get("filter"), FILTERS.map(([id]) => id), "all");
  const [view, setView] = useState<"table" | "map">("table");
  const sort = get("sort") === "frequent" ? "frequent" : "recent";
  const query = get("q") || "";
  const minQuality = get("quality") || "";
  const params = useMemo(() => {
    const search = new URLSearchParams({ limit: "50", offset: "0", sort });
    if (filter === "favorite") search.set("favorite", "true");
    else if (filter === "UPHILL" || filter === "DOWNHILL" || filter === "FLAT") search.set("topography", filter);
    else if (filter === "STANDARD_DISTANCE" || filter === "USER_DEFINED") search.set("source", filter);
    if (query.trim()) search.set("q", query.trim());
    return search.toString();
  }, [filter, sort, query]);
  const library = useSegmentLibrary(params);
  const firstId = library.data?.segments[0]?.segmentId || "";
  const geometry = useSegmentGeometry(view === "map" ? firstId : "");

  const discover = async () => {
    await fetch("/api/segments/discover", { method: "POST" });
    void library.refetch();
  };

  return (
    <main className="mx-auto max-w-7xl space-y-4 p-4 md:p-10">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Mer</p>
          <h1 className="text-2xl font-semibold text-slate-900">Mine segmenter</h1>
          <p className="mt-1 text-sm text-slate-600">
            Geografiske delstrekninger som går igjen på tvers av løpeturer.
            <InfoTooltip metric="gps_segment" />
          </p>
        </div>
        <div className="flex gap-2">
          <Link href="/segmenter/validering" className="rounded-md border border-slate-300 px-3 py-2 text-sm">Validering</Link>
          <button type="button" className="rounded-md bg-slate-900 px-3 py-2 text-sm text-white" onClick={() => void discover()}>
            Oppdater bibliotek
          </button>
        </div>
      </header>

      {library.data ? (
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <div><dt className="text-xs text-slate-500">Segmenter</dt><dd className="text-lg font-semibold">{library.data.summary.segmentCount}</dd></div>
          <div><dt className="text-xs text-slate-500">Favoritter</dt><dd className="text-lg font-semibold">{library.data.summary.favoriteCount}</dd></div>
          <div><dt className="text-xs text-slate-500">Motbakker</dt><dd className="text-lg font-semibold">{library.data.summary.climbCount}</dd></div>
          <div><dt className="text-xs text-slate-500">Flate</dt><dd className="text-lg font-semibold">{library.data.summary.flatCount}</dd></div>
          <div><dt className="text-xs text-slate-500">Passeringer</dt><dd className="text-lg font-semibold">{library.data.summary.effortCount}</dd></div>
        </dl>
      ) : null}

      <div className="flex flex-wrap gap-2">
        {FILTERS.map(([value, label]) => (
          <button key={value} type="button" className={`rounded-md border px-3 py-1 text-sm ${filter === value ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300"}`} onClick={() => replaceParams({ filter: value === "all" ? null : value })}>
            {label}
          </button>
        ))}
        <button type="button" className="rounded-md border border-slate-300 px-3 py-1 text-sm" onClick={() => replaceParams({ sort: sort === "frequent" ? null : "frequent" })}>
          {sort === "frequent" ? "Sist gjennomført" : "Hyppigst gjennomført"}
        </button>
        <button type="button" className="rounded-md border border-slate-300 px-3 py-1 text-sm" onClick={() => setView(view === "table" ? "map" : "table")}>
          {view === "table" ? "Kart" : "Tabell"}
        </button>
        <label className="text-sm">
          Navn
          <input className="ml-2 rounded border border-slate-300 px-2 py-1" value={query} onChange={(event) => replaceParams({ q: event.target.value || null })} />
        </label>
        <label className="text-sm">
          Minimum datakvalitet
          <select className="ml-2 rounded border border-slate-300 px-2 py-1" value={minQuality} onChange={(event) => replaceParams({ quality: event.target.value || null })}>
            <option value="">Alle</option>
            <option value="HIGH">Høy</option>
            <option value="MEDIUM">Middels</option>
            <option value="LOW">Lav</option>
          </select>
        </label>
      </div>

      {library.isLoading ? <p role="status">Henter segmenter…</p> : null}
      {library.isError ? <p role="alert">Kunne ikke hente segmentbiblioteket.</p> : null}

      {view === "map" ? <SegmentMap points={geometry.data?.points || []} /> : null}

      {view === "table" && library.data ? (
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-slate-600">
                <th className="py-2 pr-3">Navn</th>
                <th className="py-2 pr-3">Lengde</th>
                <th className="py-2 pr-3">Stigning</th>
                <th className="py-2 pr-3">Høydegevinst</th>
                <th className="py-2 pr-3">Aktiviteter</th>
                <th className="py-2 pr-3">Passeringer</th>
                <th className="py-2 pr-3">Beste tid</th>
                <th className="py-2 pr-3">Median</th>
                <th className="py-2 pr-3">Siste tid</th>
                <th className="py-2 pr-3">Siste dato</th>
                <th className="py-2">Datakvalitet</th>
              </tr>
            </thead>
            <tbody>
              {library.data.segments
                .filter((segment) => {
                  if (!minQuality) return true;
                  const rank: Record<string, number> = { HIGH: 3, MEDIUM: 2, LOW: 1, INSUFFICIENT: 0 };
                  return (rank[segment.quality || ""] ?? -1) >= (rank[minQuality] ?? 0);
                })
                .map((segment) => (
                <tr key={segment.segmentId} className="border-b border-slate-100">
                  <td className="py-2 pr-3">
                    <Link href={`/segmenter/${segment.segmentId}`} className="underline">{segment.name}</Link>
                    {segment.favorite ? <span className="ml-2 text-xs text-amber-700">Favoritt</span> : null}
                  </td>
                  <td className="py-2 pr-3">{formatDistance(segment.distanceM)}</td>
                  <td className="py-2 pr-3">{formatGrade(segment.averageGrade)}</td>
                  <td className="py-2 pr-3">{segment.elevationGainM == null ? "–" : `${Math.round(segment.elevationGainM)} m`}</td>
                  <td className="py-2 pr-3">{segment.activityCount ?? "–"}</td>
                  <td className="py-2 pr-3">{segment.effortCount ?? "–"}</td>
                  <td className="py-2 pr-3">{formatDuration(segment.bestElapsedSeconds)}</td>
                  <td className="py-2 pr-3">{formatDuration(segment.medianElapsedSeconds)}</td>
                  <td className="py-2 pr-3">{formatDuration(segment.lastElapsedSeconds)}</td>
                  <td className="py-2 pr-3">{segment.lastEffortAt ? segment.lastEffortAt.slice(0, 10) : "–"}</td>
                  <td className="py-2"><SegmentQualityBadge quality={segment.quality} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          {library.data.segments.length === 0 ? <p className="mt-3 text-sm text-slate-600">Biblioteket er tomt. Kjør oppdagelse når GPS-spor finnes.</p> : null}
        </div>
      ) : null}
    </main>
  );
}

export default function SegmentLibraryPage() {
  return (
    <Suspense fallback={<LoadingState label="Laster segmenter…" />}>
      <SegmentLibraryInner />
    </Suspense>
  );
}
