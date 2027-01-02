"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip } from "recharts";
import { AnalysisEmpty, AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { ChartShell } from "@/components/charts/ChartShell";
import { SERIES_COLORS } from "@/components/charts/chartTheme";
import { ThemedXAxis, ThemedYAxis } from "@/components/charts/ThemedRecharts";
import { formatChartAxisDate, formatChartNumber, formatChartTooltipDate } from "@/lib/chartFormatters";
import { formatNumber } from "@/components/performance/performanceFormat";

interface RollingPoint {
  date: string;
  rollingMeanKmh: number | null;
  activities: number;
  segments?: number;
}

interface ComparableSegment {
  segmentId: string;
  name: string;
  distanceM?: number | null;
  referenceSpeedKmh: number;
  currentSpeedKmh: number;
  changePct: number | null;
  referenceObservations: number;
  currentObservations: number;
}

export interface ProgressAtHrPayload {
  targetHr: number;
  hrToleranceBpm: number;
  years: number;
  rollingDays: number;
  asOf: string;
  from: string;
  summary: string;
  method: string;
  sameSegment: {
    referenceSpeedKmh: number | null;
    repeatedSegments: number;
    points: RollingPoint[];
    latest?: RollingPoint | null;
    yearAgo?: RollingPoint | null;
  };
  flatSpeed: {
    points: RollingPoint[];
    latest?: RollingPoint | null;
    yearAgo?: RollingPoint | null;
  };
  comparableSegments: {
    currentFrom: string;
    currentTo: string;
    referenceFrom: string;
    referenceTo: string;
    sharedCount: number;
    medianChangePct: number | null;
    segments: ComparableSegment[];
  };
}

async function readProgress(targetHr: string, asOf: string): Promise<ProgressAtHrPayload> {
  const params = new URLSearchParams({ target_hr: targetHr || "140", years: "10" });
  if (asOf) params.set("as_of", asOf);
  const response = await fetch(`/api/analysis/performance/progress-at-hr?${params.toString()}`, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Kunne ikke hente fremgang ved fast puls (${response.status})`);
  }
  return response.json() as Promise<ProgressAtHrPayload>;
}

function changeLabel(current?: number | null, previous?: number | null): string {
  if (current == null || previous == null || previous === 0) return "–";
  const change = ((current - previous) / previous) * 100;
  const sign = change > 0 ? "+" : "";
  return `${sign}${formatNumber(change)} %`;
}

const HR_CHOICES = ["120", "130", "140", "145", "150", "155", "160", "165", "170"];

export default function ProgressAtHrPanel({ asOf }: { asOf: string }) {
  const [targetHr, setTargetHr] = useState("140");
  const query = useQuery({
    queryKey: ["performance-history", "progress-at-hr", targetHr, asOf],
    queryFn: () => readProgress(targetHr, asOf),
    staleTime: 60_000,
  });

  if (query.isLoading) return <AnalysisSkeleton className="h-72" />;
  if (query.isError) {
    return <AnalysisError title="Fremgang ved fast puls feilet" onRetry={() => query.refetch()} />;
  }
  const data = query.data;
  if (!data) return <AnalysisEmpty title="Ingen fremgangsdata" />;

  const flatByDate = new Map(data.flatSpeed.points.map((point) => [point.date, point]));
  const chart = data.sameSegment.points.map((point) => {
    const flat = flatByDate.get(point.date);
    return {
      date: point.date,
      sameSegment: point.rollingMeanKmh,
      flatSpeed: flat?.rollingMeanKmh ?? null,
      sameActivities: point.activities,
      sameSegments: point.segments ?? 0,
      flatActivities: flat?.activities ?? 0,
    };
  });
  const hasSeries = chart.some((row) => row.sameSegment != null || row.flatSpeed != null);
  const latestSame = data.sameSegment.latest;
  const latestFlat = data.flatSpeed.latest;

  return (
    <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Fremgang siste {data.years} år</h2>
          <p className="mt-1 text-sm text-slate-700">{data.summary}</p>
          <p className="mt-1 text-xs text-slate-500">
            Puls {formatNumber(data.targetHr, 0)} ± {formatNumber(data.hrToleranceBpm, 0)} slag. Glidende snitt dekker siste 3 måneder.
            Sammenlignede segmenter varer minst 10 minutter. Flat fart finnes når stabile løpssegmenter er beregnet.
          </p>
        </div>
        <label className="text-xs text-slate-600">Puls
          <select className="mt-1 block rounded border px-2 py-1 text-sm" value={targetHr} onChange={(event) => setTargetHr(event.target.value)}>
            {HR_CHOICES.map((value) => <option key={value} value={value}>{value} slag</option>)}
          </select>
        </label>
      </div>

      <div className="grid gap-2 sm:grid-cols-2">
        <p className="rounded border border-slate-100 bg-slate-50 px-3 py-2 text-sm">
          Samme segment {latestSame ? `${formatNumber(latestSame.rollingMeanKmh)} km/t (${latestSame.date}, ${latestSame.activities} aktiviteter)` : "–"}
          {" · "}mot {data.sameSegment.yearAgo ? `${data.sameSegment.yearAgo.date}: ${changeLabel(latestSame?.rollingMeanKmh, data.sameSegment.yearAgo.rollingMeanKmh)}` : "for ett år siden –"}
        </p>
        <p className="rounded border border-slate-100 bg-slate-50 px-3 py-2 text-sm">
          Flat fart {latestFlat ? `${formatNumber(latestFlat.rollingMeanKmh)} km/t (${latestFlat.date}, ${latestFlat.activities} aktiviteter)` : "–"}
          {" · "}mot {data.flatSpeed.yearAgo ? `${data.flatSpeed.yearAgo.date}: ${changeLabel(latestFlat?.rollingMeanKmh, data.flatSpeed.yearAgo.rollingMeanKmh)}` : "for ett år siden –"}
        </p>
      </div>

      {hasSeries ? (
        <ChartShell title={`Glidende snitt ved ${formatNumber(data.targetHr, 0)} slag`} heightClassName="h-80">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={chart}>
              <CartesianGrid />
              <ThemedXAxis dataKey="date" tickFormatter={(value) => formatChartAxisDate(String(value), "monthYear")} minTickGap={36} />
              <ThemedYAxis width={64} unit=" km/t" domain={["auto", "auto"]} />
              <Tooltip
                labelFormatter={(value) => formatChartTooltipDate(String(value))}
                formatter={(value, name) => [
                  typeof value === "number" ? `${formatChartNumber(value)} km/t` : "–",
                  name === "sameSegment" ? "Samme segment" : "Flat fart",
                ]}
              />
              <Legend formatter={(value) => (value === "sameSegment" ? "Samme segment, 3 mnd" : "Flat fart, 3 mnd")} />
              <Line type="monotone" dataKey="sameSegment" name="sameSegment" stroke={SERIES_COLORS.speed} strokeWidth={2} dot={false} connectNulls={false} />
              <Line type="monotone" dataKey="flatSpeed" name="flatSpeed" stroke={SERIES_COLORS.trend} strokeWidth={2} dot={false} connectNulls={false} />
            </ComposedChart>
          </ResponsiveContainer>
        </ChartShell>
      ) : (
        <AnalysisEmpty title="Fremgang siste 10 år" description="For få passeringer ved denne pulsen til å tegne et glidende snitt." />
      )}

      <div>
        <h3 className="text-sm font-medium text-slate-900">Sammenlignbare segmenter</h3>
        <p className="text-xs text-slate-500">
          {data.comparableSegments.currentFrom}–{data.comparableSegments.currentTo} mot {data.comparableSegments.referenceFrom}–{data.comparableSegments.referenceTo}.
          {data.comparableSegments.sharedCount
            ? ` ${data.comparableSegments.sharedCount} ${data.comparableSegments.sharedCount === 1 ? "felles segment" : "felles segmenter"}, median endring ${formatNumber(data.comparableSegments.medianChangePct)} %.`
            : " Ingen felles segmenter på minst 10 minutter i de to siste årene."}
        </p>
        {data.comparableSegments.segments.length ? (
          <div className="mt-2 overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead>
                <tr className="border-b text-xs text-slate-500">
                  <th className="py-2 pr-3">Segment</th>
                  <th className="py-2 pr-3">Forrige år</th>
                  <th className="py-2 pr-3">Siste år</th>
                  <th className="py-2">Endring</th>
                </tr>
              </thead>
              <tbody>
                {data.comparableSegments.segments.map((segment) => (
                  <tr key={segment.segmentId} className="border-b border-slate-100">
                    <td className="py-2 pr-3">{segment.name}</td>
                    <td className="py-2 pr-3">{formatNumber(segment.referenceSpeedKmh)} km/t</td>
                    <td className="py-2 pr-3">{formatNumber(segment.currentSpeedKmh)} km/t</td>
                    <td className="py-2">{segment.changePct == null ? "–" : `${formatNumber(segment.changePct)} %`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
      <p className="text-xs text-slate-500">{data.method}</p>
    </section>
  );
}
