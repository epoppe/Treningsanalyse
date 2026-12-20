"use client";

import { useState } from "react";
import { AnalysisEmpty, AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { useSegmentHrTrend } from "@/hooks/useAnalysisWorkspace";
import type { SegmentHrQuality, SegmentHrTrendSpeed } from "@/types/analysis";

const WINDOWS = [28, 42, 90, 180] as const;

const QUALITY_LABELS: Record<SegmentHrQuality, string> = {
  GOOD: "Godt",
  MODERATE: "Moderat",
  LOW: "Begrenset",
  INSUFFICIENT_DATA: "Utilstrekkelig",
};

const REASON_LABELS: Record<string, string> = {
  NO_SEGMENTS_AT_SPEED: "Ingen segmenter ved denne farten.",
  INSUFFICIENT_DATA: "For få økter i den svakeste perioden.",
  SYSTEMATIC_SPEED_DIFFERENCE: "Faktisk medianfart avviker mer enn 0,2 km/t mellom periodene.",
  SYSTEMATIC_GRADE_DIFFERENCE: "Gjennomsnittsstigningen skiller periodene.",
  HIGH_HR_SPREAD: "Pulsen spriker mye innenfor perioden.",
  TEMPERATURE_DIFFERENCE: "Temperaturen skiller periodene.",
  INSUFFICIENT_TEMPERATURE_DATA: "For få temperaturmålinger til å vurdere om temperaturforholdene var sammenlignbare.",
  TEMPERATURE_SOURCE_MISMATCH: "Temperaturkildene er ikke like i de to periodene.",
  TEMPERATURE_SOURCE_UNCERTAIN: "Registrert temperatur kan avvike fra lufttemperaturen.",
};

const TEMPERATURE_QUALITY_LABELS: Record<string, string> = {
  GOOD: "Godt",
  MODERATE: "Moderat",
  LOW: "Begrenset",
  MISSING: "Mangler",
};

const TEMPERATURE_SOURCE_LABELS: Record<string, string> = {
  FIT_RECORDED: "Registrert FIT-temperatur",
  ACTIVITY_REPORTED: "Temperatur rapportert på aktiviteten",
  EXTERNAL_WEATHER: "Lufttemperatur fra Frost/MET",
  UNKNOWN: "Ukjent temperaturkilde",
  MISSING: "Mangler",
};

function dominantSource(counts?: Record<string, number>) {
  if (!counts) return null;
  const known = Object.entries(counts).filter(([source, count]) => source !== "MISSING" && count > 0);
  if (known.length === 0) return null;
  known.sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0]));
  return known[0][0];
}

function TemperaturePeriod({
  label,
  median,
  covered,
  total,
  quality,
  sources,
}: {
  label: string;
  median?: number | null;
  covered?: number;
  total: number;
  quality?: string;
  sources?: Record<string, number>;
}) {
  const source = dominantSource(sources);
  return (
    <div className="space-y-0.5">
      <p>{label}</p>
      {median != null && <p>Median temperatur: {formatNumber(median, 0)} °C</p>}
      <p>
        Temperaturdekning: {covered ?? 0} av {total} løpeturer
      </p>
      {quality && <p>Temperaturgrunnlag: {TEMPERATURE_QUALITY_LABELS[quality] || quality}</p>}
      {source && <p>Kilde: {TEMPERATURE_SOURCE_LABELS[source] || source}</p>}
    </div>
  );
}

function formatNumber(value: number, digits = 0) {
  return new Intl.NumberFormat("nb-NO", { maximumFractionDigits: digits }).format(value);
}

function formatHr(value?: number | null) {
  if (value == null) return "—";
  return formatNumber(Math.round(value));
}

function formatDelta(value?: number | null) {
  if (value == null) return "—";
  const rounded = Math.round(value);
  if (rounded > 0) return `+${rounded} bpm`;
  if (rounded < 0) return `−${Math.abs(rounded)} bpm`;
  return "0 bpm";
}

function canMarkLower(row: SegmentHrTrendSpeed) {
  return (
    row.comparable &&
    (row.quality === "MODERATE" || row.quality === "GOOD") &&
    row.delta_hr_bpm != null &&
    row.delta_hr_bpm <= -2
  );
}

function SpeedDetails({ row }: { row: SegmentHrTrendSpeed }) {
  const reasons = row.quality_reasons.map((reason) => REASON_LABELS[reason] || reason);
  return (
    <details className="mt-2 text-xs text-slate-600">
      <summary className="cursor-pointer text-slate-700">Detaljer</summary>
      <div className="mt-1 space-y-1">
        {row.previous_actual_speed_kmh != null && (
          <p>Tidligere medianfart: {formatNumber(row.previous_actual_speed_kmh, 1)} km/t</p>
        )}
        {row.recent_actual_speed_kmh != null && (
          <p>Ny medianfart: {formatNumber(row.recent_actual_speed_kmh, 1)} km/t</p>
        )}
        {row.previous_median_grade_pct != null && (
          <p>Tidligere medianstigning: {formatNumber(row.previous_median_grade_pct, 1)} %</p>
        )}
        {row.recent_median_grade_pct != null && (
          <p>Ny medianstigning: {formatNumber(row.recent_median_grade_pct, 1)} %</p>
        )}
        {row.previous_temperature_quality && (
          <TemperaturePeriod
            label="Tidligere periode"
            median={row.previous_median_temperature_c}
            covered={row.previous_temperature_activity_count}
            total={row.previous_activity_count}
            quality={row.previous_temperature_quality}
            sources={row.previous_temperature_source_counts}
          />
        )}
        {row.recent_temperature_quality && (
          <TemperaturePeriod
            label="Siste periode"
            median={row.recent_median_temperature_c}
            covered={row.recent_temperature_activity_count}
            total={row.recent_activity_count}
            quality={row.recent_temperature_quality}
            sources={row.recent_temperature_source_counts}
          />
        )}
        {row.quality_reasons.includes("TEMPERATURE_DIFFERENCE") && row.temperature_delta_c != null && (
          <p>
            Den siste perioden var {formatNumber(Math.abs(Math.round(row.temperature_delta_c)))} °C{" "}
            {row.temperature_delta_c > 0 ? "varmere" : "kaldere"}. Dette kan ha påvirket pulssammenligningen.
          </p>
        )}
        {reasons.map((reason) => (
          <p key={reason}>{reason}</p>
        ))}
        {row.interpretation && <p>{row.interpretation}</p>}
        {!row.interpretation && row.quality !== "INSUFFICIENT_DATA" && (
          <p>Datagrunnlaget gir ingen sikker konklusjon.</p>
        )}
      </div>
    </details>
  );
}

export default function SegmentHrTrend() {
  const [windowDays, setWindowDays] = useState<(typeof WINDOWS)[number]>(42);
  const query = useSegmentHrTrend(windowDays);

  if (query.isLoading) return <AnalysisSkeleton className="h-40" />;
  if (query.isError) {
    return <AnalysisError title="Kunne ikke hente puls ved samme løpsfart" onRetry={() => query.refetch()} />;
  }

  const data = query.data;
  if (!data || data.status === "NO_HISTORICAL_SEGMENTS") {
    return (
      <AnalysisEmpty
        title="Puls ved samme løpsfart"
        description="Historiske stabile løpssegmenter er ennå ikke beregnet. Sammenligningen starter når lagrede segmenter finnes."
      />
    );
  }

  const visibleRows = data.speeds.filter(
    (row) => row.previous_activity_count > 0 || row.recent_activity_count > 0,
  );

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">Puls ved samme løpsfart</h2>
      <p className="mt-1 text-xs text-slate-500">
        Sammenligning av stabile løpssegmenter på tilnærmet flatt terreng.
      </p>
      <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Sammenligningsperiode">
        {WINDOWS.map((days) => (
          <button
            key={days}
            type="button"
            onClick={() => setWindowDays(days)}
            className={`rounded-md px-2 py-1 text-xs ${
              windowDays === days ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"
            }`}
          >
            {days} dager
          </button>
        ))}
      </div>
      <p className="mt-2 text-xs text-slate-500">
        Tidligere periode {data.previous_period.start}–{data.previous_period.end}. Siste periode{" "}
        {data.recent_period.start}–{data.recent_period.end}. Referansedagen {data.reference_day} inngår ikke.
      </p>
      {data.status === "STALE_SEGMENT_RESULTS" && (
        <p className="mt-3 text-sm text-slate-700">
          Lagrede segmentresultater er foreldet og brukes ikke i sammenligningen.
        </p>
      )}
      {data.status === "NO_SEGMENTS_AT_SPEED" && (
        <p className="mt-3 text-sm text-slate-700">
          Det finnes ingen brukbare segmenter ved de standardiserte løpshastighetene i disse periodene.
        </p>
      )}
      {visibleRows.length === 0 ? (
        <p className="mt-3 text-sm text-slate-600">Ingen sammenlignbare hastigheter å vise.</p>
      ) : (
        <>
          <div className="mt-3 hidden overflow-x-auto md:block">
            <table className="min-w-full text-left text-sm">
              <thead className="text-xs text-slate-500">
                <tr>
                  <th className="py-1 pr-3 font-medium">Fart</th>
                  <th className="py-1 pr-3 font-medium">Tempo</th>
                  <th className="py-1 pr-3 font-medium">Tidligere puls</th>
                  <th className="py-1 pr-3 font-medium">Ny puls</th>
                  <th className="py-1 pr-3 font-medium">Endring</th>
                  <th className="py-1 pr-3 font-medium">Antall økter før/nå</th>
                  <th className="py-1 font-medium">Datagrunnlag</th>
                </tr>
              </thead>
              <tbody>
                {visibleRows.map((row) => (
                  <tr key={row.target_speed_kmh} className="border-t border-slate-100 align-top">
                    <td className="py-2 pr-3">{formatNumber(row.target_speed_kmh, 0)} km/t</td>
                    <td className="py-2 pr-3">{row.pace_min_per_km}</td>
                    <td className="py-2 pr-3">{formatHr(row.previous_median_hr)}</td>
                    <td className="py-2 pr-3">{formatHr(row.recent_median_hr)}</td>
                    <td className={`py-2 pr-3 ${canMarkLower(row) ? "text-emerald-700" : "text-slate-900"}`}>
                      {row.comparable ? formatDelta(row.delta_hr_bpm) : "—"}
                    </td>
                    <td className="py-2 pr-3">
                      {row.previous_activity_count} / {row.recent_activity_count}
                    </td>
                    <td className="py-2">
                      {QUALITY_LABELS[row.quality]}
                      <SpeedDetails row={row} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 space-y-2 md:hidden">
            {visibleRows.map((row) => (
              <article key={row.target_speed_kmh} className="rounded-lg bg-slate-50 px-3 py-2">
                <p className="text-sm font-medium text-slate-900">
                  {formatNumber(row.target_speed_kmh, 0)} km/t · {row.pace_min_per_km}
                </p>
                <p className="text-xs text-slate-600">
                  Tidligere {formatHr(row.previous_median_hr)} · Ny {formatHr(row.recent_median_hr)} ·{" "}
                  <span className={canMarkLower(row) ? "text-emerald-700" : undefined}>
                    {row.comparable ? formatDelta(row.delta_hr_bpm) : "—"}
                  </span>
                </p>
                <p className="text-xs text-slate-600">
                  {row.previous_activity_count} / {row.recent_activity_count} økter · {QUALITY_LABELS[row.quality]}
                </p>
                <SpeedDetails row={row} />
              </article>
            ))}
          </div>
        </>
      )}
      <p className="mt-3 text-xs text-slate-500">{data.limitations}</p>
    </section>
  );
}
