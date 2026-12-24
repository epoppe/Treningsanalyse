"use client";

import { useMemo, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import type { RouteMatch } from "@/hooks/useRouteMatches";
import { directionLabel, formatKm, formatPace, formatRouteTime, paceFromTime } from "./routeFormat";
import type { RouteFilters } from "./RouteSelector";

function withinPeriod(startTime: string | null | undefined, period: RouteFilters["period"]): boolean {
  if (!startTime || period === "all") return true;
  const start = new Date(startTime).getTime();
  const now = Date.now();
  const days = period === "3m" ? 90 : period === "6m" ? 180 : period === "12m" ? 365 : 365 * 3;
  return now - start <= days * 24 * 60 * 60 * 1000;
}

export function RouteMatchTable({
  matches,
  filters,
  referenceTemperature,
  selectedIds,
  onToggle,
}: {
  matches: RouteMatch[];
  filters: RouteFilters;
  referenceTemperature?: number | null;
  selectedIds: string[];
  onToggle: (activityId: string) => void;
}) {
  const [sortKey, setSortKey] = useState<"date" | "similarity" | "time">("date");
  const rows = useMemo(() => {
    const filtered = matches.filter((match) => {
      if (!withinPeriod(match.startTime, filters.period)) return false;
      if (filters.sameDirection && match.direction === "REVERSE_DIRECTION") return false;
      if ((match.similarity ?? 0) < filters.minSimilarity) return false;
      if (filters.sportType !== "all" && match.sportType && match.sportType !== filters.sportType) return false;
      if (filters.similarTemperature) {
        if (referenceTemperature == null || match.temperature == null) return false;
        if (Math.abs(match.temperature - referenceTemperature) > 3) return false;
      }
      return true;
    });
    return filtered.sort((left, right) => {
      if (sortKey === "similarity") return (right.similarity ?? 0) - (left.similarity ?? 0);
      if (sortKey === "time") return (left.elapsedDurationS ?? left.durationS ?? 0) - (right.elapsedDurationS ?? right.durationS ?? 0);
      return (right.startTime || "").localeCompare(left.startTime || "");
    });
  }, [matches, filters, referenceTemperature, sortKey]);

  return (
    <div className="mt-3 overflow-x-auto">
      <div className="mb-2 flex flex-wrap gap-2">
        <button type="button" className="min-h-11 rounded-md border border-slate-300 px-3 text-sm" onClick={() => setSortKey("date")}>Sorter etter dato</button>
        <button type="button" className="min-h-11 rounded-md border border-slate-300 px-3 text-sm" onClick={() => setSortKey("similarity")}>Sorter etter rutelikhet</button>
        <button type="button" className="min-h-11 rounded-md border border-slate-300 px-3 text-sm" onClick={() => setSortKey("time")}>Sorter etter tid</button>
      </div>
      <table className="min-w-full text-left text-sm">
        <thead>
          <tr className="border-b border-slate-200 text-xs text-slate-500">
            <th className="py-2 pr-2">Velg</th>
            <th className="py-2 pr-2">Dato</th>
            <th className="py-2 pr-2">Distanse</th>
            <th className="py-2 pr-2">Tid</th>
            <th className="py-2 pr-2">Tempo</th>
            <th className="py-2 pr-2">Puls</th>
            <th className="py-2 pr-2">Makspuls</th>
            <th className="py-2 pr-2">Temperatur</th>
            <th className="py-2 pr-2">Høydemeter</th>
            <th className="py-2 pr-2">
              Rutelikhet
              <InfoTooltip metric="route_similarity" label="Rutelikhet" />
            </th>
            <th className="py-2 pr-2">
              Dekning
              <InfoTooltip metric="route_coverage" label="Geografisk dekning" />
            </th>
            <th className="py-2 pr-2">
              Medianavstand
              <InfoTooltip metric="route_median_distance" label="Median GPS-avstand" />
            </th>
            <th className="py-2 pr-2">Retning</th>
            <th className="py-2 pr-2">
              GPS-kvalitet
              <InfoTooltip metric="route_gps_quality" label="GPS-kvalitet" />
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((match) => {
            const checked = selectedIds.includes(match.activityId);
            const disabled = !checked && selectedIds.length >= 4;
            return (
              <tr key={match.activityId} className="border-b border-slate-100">
                <td className="py-2 pr-2">
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={disabled}
                    aria-label={`Velg ${match.activityId}`}
                    onChange={() => onToggle(match.activityId)}
                  />
                </td>
                <td className="py-2 pr-2">{match.startTime ? match.startTime.slice(0, 10) : "—"}</td>
                <td className="py-2 pr-2">{formatKm(match.distanceM)}</td>
                <td className="py-2 pr-2">{formatRouteTime(match.elapsedDurationS ?? match.durationS)}</td>
                <td className="py-2 pr-2">{formatPace(match.averagePace ?? paceFromTime(match.elapsedDurationS ?? match.durationS, match.distanceM))}</td>
                <td className="py-2 pr-2">{match.averageHeartRate ?? "—"}</td>
                <td className="py-2 pr-2">{match.maxHeartRate ?? "—"}</td>
                <td className="py-2 pr-2">{match.temperature == null ? "—" : `${match.temperature} °C`}</td>
                <td className="py-2 pr-2">{match.elevationGainM ?? "—"}</td>
                <td className="py-2 pr-2">{match.similarity == null ? "—" : match.similarity.toFixed(1).replace(".", ",")}</td>
                <td className="py-2 pr-2">{match.coverage == null ? "—" : `${Math.round(match.coverage * 100)} %`}</td>
                <td className="py-2 pr-2">{match.medianDistanceM == null ? "—" : `${match.medianDistanceM.toFixed(1).replace(".", ",")} m`}</td>
                <td className="py-2 pr-2">{directionLabel(match.direction)}</td>
                <td className="py-2 pr-2">{match.gpsQuality ?? "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.length === 0 ? <p className="mt-2 text-sm text-slate-600">Ingen gjennomføringer passer filtrene.</p> : null}
    </div>
  );
}
