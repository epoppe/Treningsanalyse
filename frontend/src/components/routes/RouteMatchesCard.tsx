"use client";

import { useEffect, useMemo, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { useRouteGeometry, useRouteMatches } from "@/hooks/useRouteMatches";
import { useRouteStatistics } from "@/hooks/useRouteStatistics";
import { RouteMatchTable } from "./RouteMatchTable";
import { RoutePreviewMap } from "./RoutePreviewMap";
import { RouteQualityBadge } from "./RouteQualityBadge";
import { RouteSelector, type RouteFilters } from "./RouteSelector";
import { RouteStatistics } from "./RouteStatistics";
import { formatRouteDelta } from "./routeFormat";

export function RouteMatchesCard({
  activityId,
  referenceTemperature,
  onCompare,
}: {
  activityId: string;
  referenceTemperature?: number | null;
  onCompare: (activityIds: string[]) => void;
}) {
  const { query, rebuild } = useRouteMatches(activityId);
  const routeStats = useRouteStatistics(query.data?.routeId, activityId);
  const [showAll, setShowAll] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [compareId, setCompareId] = useState<string | null>(null);
  const [filters, setFilters] = useState<RouteFilters>({
    period: "all",
    sameDirection: true,
    similarTemperature: false,
    minSimilarity: 90,
    sportType: "all",
  });

  useEffect(() => {
    if (query.data?.status === "not_indexed" && !rebuild.isPending && !rebuild.isSuccess) {
      rebuild.mutate();
    }
  }, [query.data?.status, rebuild]);

  const payload = query.data;
  const geometry = useRouteGeometry(
    activityId,
    compareId || payload?.previousActivityId || payload?.statistics?.bestActivityId || null,
    payload?.status === "ok",
  );
  const matches = payload?.matches;
  const previousCount = useMemo(
    () => (matches || []).filter((match) => match.secure || match.direction === "REVERSE_DIRECTION").length,
    [matches],
  );

  if (query.isLoading) {
    return <p className="text-sm text-slate-600" role="status">Henter løperute…</p>;
  }
  if (query.isError) {
    return <p className="text-sm text-rose-700" role="alert">Kunne ikke hente rutegjenkjenning.</p>;
  }
  if (!payload) return null;

  if (payload.status === "missing_gps") {
    return (
      <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Samme løperute</h2>
        <p className="mt-2 text-sm text-slate-700">Denne aktiviteten mangler tilstrekkelige GPS-data for rutegjenkjenning.</p>
      </section>
    );
  }

  if (payload.status === "indexing" || payload.status === "not_indexed") {
    return (
      <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Samme løperute</h2>
        <p className="mt-2 text-sm text-slate-700" role="status">Historiske løperuter analyseres.</p>
      </section>
    );
  }

  const stats = routeStats.data?.status === "ok" ? routeStats.data : payload.statistics;
  const bestId = stats?.bestActivityId;
  const previousId = payload.previousActivityId || stats?.previousActivityId;

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Løperute</p>
      <h2 className="mt-1 text-lg font-semibold text-slate-900">
        Samme løperute
        <InfoTooltip metric="route_similarity" label="Rutelikhet" />
      </h2>
      <p className="mt-1 text-sm text-slate-700">{payload.routeName || "Uten rutenavn"}</p>
      <div className="mt-1">
        <RouteQualityBadge quality={payload.routeQuality} />
      </div>
      <p className="mt-2 text-sm text-slate-700">
        {previousCount > 0
          ? `${previousCount} tidligere gjennomføringer`
          : "Ingen tidligere gjennomføringer av denne ruten funnet."}
        <InfoTooltip metric="route_comparability" label="Sammenlignbarhet" />
      </p>
      {stats ? <RouteStatistics stats={stats} /> : null}
      <p className="mt-2 text-xs text-slate-500">
        Første: {stats?.firstActivityAt ? stats.firstActivityAt.slice(0, 10) : "—"}
        {" · "}
        Siste tidligere: {payload.previousActivityAt ? payload.previousActivityAt.slice(0, 10) : "—"}
        {stats?.deltaPreviousS != null ? ` · ${formatRouteDelta(stats.deltaPreviousS)} fra forrige` : ""}
      </p>
      {geometry.data?.points?.length ? (
        <div className="mt-3">
          <RoutePreviewMap
            reference={geometry.data.points}
            comparison={geometry.data.comparison?.points}
            deviations={geometry.data.comparison?.deviationsM}
          />
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          className="min-h-11 rounded-md border border-slate-300 px-3 text-sm font-medium text-slate-800 disabled:opacity-50"
          disabled={!bestId || bestId === activityId}
          onClick={() => bestId && onCompare([bestId])}
        >
          Sammenlign med beste
        </button>
        <button
          type="button"
          className="min-h-11 rounded-md border border-slate-300 px-3 text-sm font-medium text-slate-800 disabled:opacity-50"
          disabled={!previousId}
          onClick={() => previousId && onCompare([previousId])}
        >
          Sammenlign med forrige
        </button>
        <button
          type="button"
          className="min-h-11 rounded-md border border-slate-300 px-3 text-sm font-medium text-slate-800 disabled:opacity-50"
          disabled={selectedIds.length === 0}
          onClick={() => onCompare(selectedIds)}
        >
          Velg aktiviteter
        </button>
        <button
          type="button"
          className="min-h-11 rounded-md border border-slate-300 px-3 text-sm font-medium text-slate-800"
          onClick={() => setShowAll((value) => !value)}
        >
          Vis alle gjennomføringer
        </button>
        <a className="inline-flex min-h-11 items-center rounded-md border border-slate-300 px-3 text-sm font-medium text-slate-800" href={`/avspilling/${activityId}${selectedIds.length ? `?with=${selectedIds.join(",")}` : ""}`}>
          Spill av løpetur
        </a>
      </div>
      <p className="text-xs text-slate-600">Rangering bruker observerte tider. Temperaturjustert rangering vises bare når modellen er validert, og erstatter ikke personlige rekorder.</p>
      {showAll ? (
        <>
          <RouteSelector filters={filters} onChange={setFilters} />
          <RouteMatchTable
            matches={matches || []}
            filters={filters}
            referenceTemperature={referenceTemperature ?? payload.referenceTemperature}
            selectedIds={selectedIds}
            onToggle={(nextId) => {
              setSelectedIds((current) =>
                current.includes(nextId) ? current.filter((item) => item !== nextId) : current.length >= 4 ? current : [...current, nextId],
              );
              setCompareId(nextId);
            }}
          />
        </>
      ) : null}
    </section>
  );
}
