"use client";

import { InfoTooltip } from "@/components/ui/InfoTooltip";
import type { RouteStatistics as RouteStatisticsPayload } from "@/hooks/useRouteMatches";
import { formatPace, formatRouteDelta, formatRouteTime } from "./routeFormat";

export function RouteStatistics({ stats }: { stats?: RouteStatisticsPayload | null }) {
  if (!stats || stats.status !== "ok") return null;
  const basis = stats.timeBasis === "elapsed" ? "forløpt tid" : stats.timeBasis === "duration" ? "registrert tid" : "blandet tidsgrunnlag";
  return (
    <dl className="mt-3 grid grid-cols-2 gap-2 text-sm text-slate-700 sm:grid-cols-3">
      <div>
        <dt className="text-xs text-slate-500">Beste tid</dt>
        <dd>{formatRouteTime(stats.bestTimeS)}</dd>
      </div>
      <div>
        <dt className="text-xs text-slate-500">Gjennomsnitt</dt>
        <dd>{formatRouteTime(stats.averageTimeS)}</dd>
      </div>
      <div>
        <dt className="text-xs text-slate-500">Median</dt>
        <dd>{formatRouteTime(stats.medianTimeS)}</dd>
      </div>
      <div>
        <dt className="text-xs text-slate-500">
          Plassering
          <InfoTooltip metric="route_placement" label="Plassering" />
        </dt>
        <dd>{stats.placement ?? "—"}{stats.rankedCount ? ` av ${stats.rankedCount}` : ""}</dd>
      </div>
      <div>
        <dt className="text-xs text-slate-500">Fra beste</dt>
        <dd>{formatRouteDelta(stats.deltaBestS)}</dd>
      </div>
      <div>
        <dt className="text-xs text-slate-500">Beste tempo</dt>
        <dd>{formatPace(stats.bestPaceSPerKm)}</dd>
      </div>
      <div>
        <dt className="text-xs text-slate-500">Gjennomsnittspuls</dt>
        <dd>{stats.averageHeartRate == null ? "—" : Math.round(stats.averageHeartRate)}</dd>
      </div>
      <div>
        <dt className="text-xs text-slate-500">Beste siste 12 måneder</dt>
        <dd>{formatRouteTime(stats.bestLast12MonthsTimeS)}</dd>
      </div>
      <div>
        <dt className="text-xs text-slate-500">Tidsgrunnlag</dt>
        <dd>{basis}{stats.rankedCount ? ` · ${stats.rankedCount} i rangeringen` : ""}</dd>
      </div>
    </dl>
  );
}
