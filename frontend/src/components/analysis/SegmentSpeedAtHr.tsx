"use client";

import { useMemo, useState } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip } from "recharts";
import { AnalysisEmpty, AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { ChartShell } from "@/components/charts/ChartShell";
import { CHART_COLORS } from "@/components/charts/chartTheme";
import { ThemedXAxis, ThemedYAxis } from "@/components/charts/ThemedRecharts";
import { ChartHoverGuide, useChartHover } from "@/components/charts/ChartHoverLabel";
import { useSegmentSpeedAtHr } from "@/hooks/useAnalysisWorkspace";
import type {
  SegmentHrQuality,
  SegmentSpeedAdjustmentMode,
  SegmentSpeedAtHrPoint,
  SegmentSpeedAtHrSeries,
  SegmentSpeedStandardizedPoint,
  SegmentSpeedStandardizedSeries,
} from "@/types/analysis";

const MONTH_OPTIONS = [3, 6, 12, 24, 36] as const;
const MAX_LEVELS = 4;
const HEART_RATES = [120, 130, 140, 150, 160, 170] as const;

const QUALITY_LABELS: Record<SegmentHrQuality, string> = {
  GOOD: "Godt",
  MODERATE: "Moderat",
  LOW: "Begrenset",
  INSUFFICIENT_DATA: "Utilstrekkelig",
};

const MONTH_NAMES = [
  "januar",
  "februar",
  "mars",
  "april",
  "mai",
  "juni",
  "juli",
  "august",
  "september",
  "oktober",
  "november",
  "desember",
];

export function formatNumber(value: number, digits = 0) {
  return new Intl.NumberFormat("nb-NO", { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(value);
}

function monthLabel(month: string) {
  const [year, mon] = month.split("-").map(Number);
  return `${MONTH_NAMES[mon - 1]} ${year}`;
}

function shortMonth(month: string) {
  const [year, mon] = month.split("-").map(Number);
  return `${MONTH_NAMES[mon - 1].slice(0, 3)} ${String(year).slice(2)}`;
}

function formatDuration(seconds: number) {
  const total = Math.round(seconds / 60);
  const hours = Math.floor(total / 60);
  const minutes = total % 60;
  if (hours <= 0) return `${minutes} min`;
  return `${hours} t ${minutes} min`;
}

export function paceSecondsFromKmh(speedKmh: number) {
  return 3600 / speedKmh;
}

export function formatPace(seconds: number) {
  const total = Math.round(seconds);
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export function paceQuartileBand(speedP25: number, speedP75: number): [number, number] {
  return [paceSecondsFromKmh(speedP75), paceSecondsFromKmh(speedP25)];
}

function plottedSpeed(point?: SegmentSpeedAtHrPoint) {
  if (!point || point.quality === "INSUFFICIENT_DATA" || point.median_speed_kmh == null) return null;
  return point.median_speed_kmh;
}

function hrColor(hr: number) {
  const index = Math.max(0, HEART_RATES.indexOf(hr as (typeof HEART_RATES)[number]));
  return CHART_COLORS[index % CHART_COLORS.length];
}

function yDomain(values: number[], pace: boolean) {
  if (values.length === 0) return pace ? ([240, 420] as [number, number]) : ([8, 16] as [number, number]);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const pad = pace ? 20 : 0.6;
  return [Math.floor(min - pad), Math.ceil(max + pad)] as [number, number];
}

function displayValue(speed: number | null, pace: boolean) {
  if (speed == null) return null;
  return pace ? paceSecondsFromKmh(speed) : speed;
}

function referenceLabel(mode: SegmentSpeedAdjustmentMode) {
  if (mode === "combined") return "10 °C og 0 % stigning";
  if (mode === "temperature") return "10 °C";
  return null;
}

export function SegmentSpeedAtHrTooltip({
  active,
  label,
  series,
  standardizedSeries,
  adjustmentMode = "observed",
}: {
  active?: boolean;
  label?: string;
  series: SegmentSpeedAtHrSeries[];
  standardizedSeries?: SegmentSpeedStandardizedSeries[];
  adjustmentMode?: SegmentSpeedAdjustmentMode;
}) {
  if (!active || !label) return null;
  if (adjustmentMode !== "observed" && standardizedSeries && standardizedSeries.length > 0) {
    const rows = standardizedSeries
      .map((item) => ({ series: item, point: item.points.find((point) => point.month === label) }))
      .filter((item) => item.point);
    if (rows.length === 0) return null;
    return (
      <div className="max-w-xs rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700 shadow-sm">
        <p className="font-semibold capitalize text-slate-900">{monthLabel(label)}</p>
        {rows.map(({ series: item, point }) => (
          <StandardizedTooltipBody key={item.target_hr_bpm} point={point} targetHr={item.target_hr_bpm} mode={adjustmentMode} />
        ))}
      </div>
    );
  }
  const rows = series
    .map((item) => ({ series: item, point: item.points.find((point) => point.month === label) }))
    .filter((item) => item.point && plottedSpeed(item.point) != null);
  if (rows.length === 0) return null;
  return (
    <div className="max-w-xs rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700 shadow-sm">
      <p className="font-semibold capitalize text-slate-900">{monthLabel(label)}</p>
      {rows.map(({ series: item, point }) => (
        <div key={item.target_hr_bpm} className="mt-2 space-y-0.5">
          <p>{formatNumber(item.target_hr_bpm)} bpm</p>
          {point?.median_speed_kmh != null && <p>Medianfart: {formatNumber(point.median_speed_kmh, 1)} km/t</p>}
          {point?.pace_min_per_km && <p>Tempo: {point.pace_min_per_km} min/km</p>}
          {point?.actual_median_hr != null && <p>Faktisk medianpuls: {formatNumber(point.actual_median_hr, 1)} bpm</p>}
          {point?.speed_p25_kmh != null && point.speed_p75_kmh != null && (
            <p>
              Spredning: {formatNumber(point.speed_p25_kmh, 1)}–{formatNumber(point.speed_p75_kmh, 1)} km/t
            </p>
          )}
          {point && <p>Antall løpeturer: {point.activity_count}</p>}
          {point && <p>Antall segmenter: {point.segment_count}</p>}
          {point && <p>Samlet segmenttid: {formatDuration(point.total_duration_seconds)}</p>}
          {point?.median_grade_pct != null && <p>Median stigning: {formatNumber(point.median_grade_pct, 1)} %</p>}
          {point?.median_temperature != null && <p>Median temperatur: {formatNumber(point.median_temperature, 0)} °C</p>}
          {point && <p>Datagrunnlag: {QUALITY_LABELS[point.quality]}</p>}
        </div>
      ))}
    </div>
  );
}

function StandardizedTooltipBody({
  point,
  targetHr,
  mode,
}: {
  point?: SegmentSpeedStandardizedPoint;
  targetHr: number;
  mode: SegmentSpeedAdjustmentMode;
}) {
  if (!point) return null;
  const pace =
    point.standardized_pace_seconds_per_km != null ? formatPace(point.standardized_pace_seconds_per_km) : point.standardized_pace_min_per_km;
  return (
    <div className="mt-2 space-y-0.5">
      <p>{formatNumber(targetHr)} bpm</p>
      {point.eligible_observed_median_speed_kmh != null && (
        <p>Observert fart: {formatNumber(point.eligible_observed_median_speed_kmh, 1)} km/t</p>
      )}
      {point.standardized_median_speed_kmh != null && (
        <p>Standardisert fart: {formatNumber(point.standardized_median_speed_kmh, 1)} km/t</p>
      )}
      {pace && point.standardized_median_speed_kmh != null && <p>Standardisert tempo: {pace} min/km</p>}
      {point.observed_median_hr != null && <p>Faktisk medianpuls: {formatNumber(point.observed_median_hr, 1)} bpm</p>}
      {point.standardized_median_hr != null && <p>Standardisert medianpuls: {formatNumber(point.standardized_median_hr, 1)} bpm</p>}
      <p>Antall løpeturer: {point.standardized_activity_count}</p>
      <p>Antall segmenter: {point.standardized_segment_count}</p>
      {point.adjustment_coverage_pct != null && <p>Modelldekning: {formatNumber(point.adjustment_coverage_pct, 0)} %</p>}
      {referenceLabel(mode) && <p>Referanse: {referenceLabel(mode)}</p>}
      <p>Observert serie er begrenset til modellkvalifiserte segmenter.</p>
      {point.standardized_median_speed_kmh == null && <p>Standardisert estimat vises ikke for dette månedspunktet.</p>}
      <p>Datagrunnlag: {QUALITY_LABELS[point.quality]}</p>
    </div>
  );
}

function cell(value: number | null | undefined, digits: number, suffix = "") {
  if (value == null) return "—";
  return `${formatNumber(value, digits)}${suffix}`;
}

function seriesDot(dataKey: string, color: string, radius = 3) {
  function SeriesDot(props: { cx?: number; cy?: number; index?: number; payload?: Record<string, unknown> }) {
    if (props.payload?.[dataKey] == null || props.cx == null || props.cy == null) {
      return <g key={`empty-${dataKey}-${props.index}`} />;
    }
    return <circle key={`dot-${dataKey}-${props.index}`} cx={props.cx} cy={props.cy} r={radius} fill={color} stroke={color} strokeWidth={1} />;
  }
  SeriesDot.displayName = "SeriesDot";
  return SeriesDot;
}

export default function SegmentSpeedAtHr() {
  const [months, setMonths] = useState<(typeof MONTH_OPTIONS)[number]>(12);
  const [selected, setSelected] = useState<number[]>([150]);
  const [unit, setUnit] = useState<"kmh" | "pace">("kmh");
  const [showBand, setShowBand] = useState(true);
  const [adjustmentMode, setAdjustmentMode] = useState<SegmentSpeedAdjustmentMode>("observed");
  const { hoverKey, clearHover, onMouseMove } = useChartHover();
  const standardizationActive = adjustmentMode !== "observed" && selected.length === 1;
  const query = useSegmentSpeedAtHr(months, standardizationActive ? adjustmentMode : "observed");
  const pace = unit === "pace";

  const chart = useMemo(() => {
    const payload = query.data;
    if (!payload) return [];
    const monthsInView = payload.series[0]?.points.map((point) => point.month) ?? [];
    return monthsInView.map((month) => {
      const row: Record<string, string | number | null | [number, number]> = {
        month,
        label: shortMonth(month),
      };
      if (standardizationActive) {
        const series = payload.standardized_series?.find((item) => item.target_hr_bpm === selected[0]);
        const point = series?.points.find((item) => item.month === month);
        row.eligible = displayValue(point?.eligible_observed_median_speed_kmh ?? null, pace);
        row.standardized = displayValue(point?.standardized_median_speed_kmh ?? null, pace);
        row.quality = point?.quality ?? "INSUFFICIENT_DATA";
        if (
          showBand &&
          point?.standardized_median_speed_kmh != null &&
          point.standardized_speed_p25 != null &&
          point.standardized_speed_p75 != null
        ) {
          row.band = pace
            ? paceQuartileBand(point.standardized_speed_p25, point.standardized_speed_p75)
            : [point.standardized_speed_p25, point.standardized_speed_p75];
        }
        return row;
      }
      for (const hr of selected) {
        const series = payload.series.find((item) => item.target_hr_bpm === hr);
        const point = series?.points.find((item) => item.month === month);
        const speed = plottedSpeed(point);
        row[`speed_${hr}`] = displayValue(speed, pace);
        row[`quality_${hr}`] = point?.quality ?? "INSUFFICIENT_DATA";
        if (
          selected.length === 1 &&
          showBand &&
          point &&
          speed != null &&
          point.speed_p25_kmh != null &&
          point.speed_p75_kmh != null
        ) {
          row.band = pace
            ? paceQuartileBand(point.speed_p25_kmh, point.speed_p75_kmh)
            : [point.speed_p25_kmh, point.speed_p75_kmh];
        }
      }
      return row;
    });
  }, [query.data, selected, showBand, pace, standardizationActive]);

  if (query.isLoading) return <AnalysisSkeleton className="h-64" />;
  if (query.isError) {
    return <AnalysisError title="Kunne ikke hente fart ved samme puls" onRetry={() => query.refetch()} />;
  }

  const data = query.data;
  if (!data || data.status === "NO_HISTORICAL_SEGMENTS") {
    return (
      <AnalysisEmpty
        title="Fart ved samme puls"
        description="Historiske stabile løpssegmenter er ennå ikke beregnet. Grafen vises når lagrede segmenter finnes."
      />
    );
  }

  const selectedSeries = data.series.filter((item) => selected.includes(item.target_hr_bpm));
  const standardizedSeries = data.standardized_series?.filter((item) => selected.includes(item.target_hr_bpm)) ?? [];
  const plottedValues = chart.flatMap((row) => {
    if (standardizationActive) {
      const extras = Array.isArray(row.band) ? row.band : [];
      return [row.eligible, row.standardized, ...extras].filter((value): value is number => typeof value === "number");
    }
    return selected.flatMap((hr) => {
      const value = row[`speed_${hr}`];
      const band = row.band;
      const extras = Array.isArray(band) ? band : [];
      return typeof value === "number" ? [value, ...extras] : extras;
    });
  });
  const summaryBlock = selected.length === 1 ? selectedSeries[0]?.comparison : null;
  const standardizedComparison = standardizationActive ? standardizedSeries[0]?.standardized_comparison : null;
  const summary = standardizationActive ? standardizedComparison?.summary ?? null : summaryBlock?.summary ?? null;
  const coverage = data.standardization?.coverage;

  function toggleHr(hr: number) {
    setSelected((current) => {
      if (current.includes(hr)) {
        return current.length === 1 ? current : current.filter((item) => item !== hr);
      }
      if (current.length >= MAX_LEVELS) return current;
      return [...current, hr].sort((a, b) => a - b);
    });
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">
        Fart ved samme puls
        <InfoTooltip metric="speed_at_standardized_hr" />
      </h2>
      <p className="mt-1 text-xs text-slate-500">Hvor raskt løper du ved samme puls over tid?</p>
      <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Historikklengde for fart">
        {MONTH_OPTIONS.map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => setMonths(option)}
            className={`rounded-md px-2 py-1 text-xs ${months === option ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
          >
            {option} mnd
          </button>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label="Pulsnivå">
        {data.series.map((item) => {
          const active = selected.includes(item.target_hr_bpm);
          const missing = item.usable_month_count === 0;
          return (
            <button
              key={item.target_hr_bpm}
              type="button"
              onClick={() => toggleHr(item.target_hr_bpm)}
              aria-pressed={active}
              className={`rounded-md px-2 py-1 text-xs ${
                active ? "bg-slate-900 text-white" : missing ? "bg-amber-50 text-amber-900" : "bg-slate-100 text-slate-700"
              }`}
            >
              {formatNumber(item.target_hr_bpm)} bpm
              {missing ? " · mangler data" : ""}
            </button>
          );
        })}
      </div>
      <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label="Enhet">
        <button
          type="button"
          aria-pressed={!pace}
          onClick={() => setUnit("kmh")}
          className={`rounded-md px-2 py-1 text-xs ${!pace ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
        >
          km/t
        </button>
        <button
          type="button"
          aria-pressed={pace}
          onClick={() => setUnit("pace")}
          className={`rounded-md px-2 py-1 text-xs ${pace ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
        >
          min/km
        </button>
      </div>
      <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label="Justeringsmodus">
        {(
          [
            ["observed", "Observert"],
            ["temperature", "Temperaturjustert"],
            ["combined", "Temperatur- og stigningsjustert"],
          ] as const
        ).map(([mode, label]) => (
          <button
            key={mode}
            type="button"
            aria-pressed={adjustmentMode === mode}
            onClick={() => setAdjustmentMode(mode)}
            className={`rounded-md px-2 py-1 text-xs ${adjustmentMode === mode ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
          >
            {label}
          </button>
        ))}
      </div>
      {adjustmentMode !== "observed" && selected.length !== 1 && (
        <p className="mt-2 text-sm text-slate-700">Standardisering vises når ett pulsnivå er valgt.</p>
      )}
      {standardizationActive && adjustmentMode === "temperature" && (
        <p className="mt-2 text-sm text-slate-800">
          Viser målt løpsfart ved puls standardisert til 10 °C. Dette er en retrospektiv modellbasert analyse, ikke en direkte måling av
          fysisk kapasitet.
        </p>
      )}
      {standardizationActive && adjustmentMode === "combined" && (
        <p className="mt-2 text-sm text-slate-800">
          Viser målt løpsfart ved puls standardisert til 10 °C og 0 % stigning. Dette er en retrospektiv modellbasert analyse, ikke en
          direkte måling av fysisk kapasitet.
        </p>
      )}
      {standardizationActive && coverage && (
        <p className="mt-2 text-xs text-slate-600">
          Modelldekning: {coverage.activity_coverage_pct == null ? "—" : `${formatNumber(coverage.activity_coverage_pct, 0)} %`} av{" "}
          {coverage.relevant_activity_count} aktiviteter og{" "}
          {coverage.segment_coverage_pct == null ? "—" : `${formatNumber(coverage.segment_coverage_pct, 0)} %`} av{" "}
          {coverage.relevant_segment_count} segmenter.
        </p>
      )}
      {standardizationActive && data.standardization?.selection.selection_bias && (
        <p className="mt-2 text-sm text-slate-700">
          De modellkvalifiserte segmentene har en annen hastighetsfordeling enn det samlede grunnlaget. Standardisert utvikling vises ikke som
          representativ.
        </p>
      )}
      <p className="mt-2 text-xs text-slate-500">
        Fullførte måneder {data.start_date}–{data.end_date}. Referansedagen {data.reference_day} og inneværende måned inngår ikke.
        Pulsintervallet er ±{formatNumber(data.hr_tolerance_bpm)} slag.
      </p>
      {summary && <p className="mt-3 text-sm text-slate-800">{summary}</p>}
      {!standardizationActive && summaryBlock && !summaryBlock.comparable && summaryBlock.quality_reasons.includes("SYSTEMATIC_HR_DIFFERENCE") && (
        <p className="mt-2 text-sm text-slate-700">
          Faktisk medianpuls skiller periodene med mer enn 1,5 slag. Endringen vises ikke som en tydelig fremgang.
        </p>
      )}
      {standardizationActive && standardizedComparison && !standardizedComparison.comparable && (
        <p className="mt-2 text-sm text-slate-700">
          Den standardiserte sammenligningen er ikke tilstrekkelig sammenlignbar. Endringen vises ikke som en tydelig fremgang.
        </p>
      )}
      {!standardizationActive &&
        (summaryBlock?.caveats ?? [])
          .filter((caveat) => !summary || !summary.includes(caveat))
          .map((caveat) => (
            <p key={caveat} className="mt-2 text-sm text-slate-700">
              {caveat}
            </p>
          ))}
      {selected.length === 1 && (
        <label className="mt-2 flex items-center gap-2 text-xs text-slate-600">
          <input type="checkbox" checked={showBand} onChange={(event) => setShowBand(event.target.checked)} />
          Vis spredning mellom aktiviteter (P25–P75)
        </label>
      )}
      <div className="mt-3" onMouseLeave={clearHover}>
        <ChartShell
          isEmpty={plottedValues.length === 0}
          emptyMessage="Ingen måneder med tilstrekkelig datagrunnlag for valgt puls."
          heightClassName="h-72"
        >
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={chart} margin={{ top: 8, right: 12, left: 0, bottom: 0 }} onMouseMove={onMouseMove}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <ThemedXAxis dataKey="month" tickFormatter={shortMonth} />
              <ThemedYAxis
                domain={yDomain(plottedValues.filter((value) => typeof value === "number"), pace)}
                reversed={pace}
                tickFormatter={pace ? (value: number) => formatPace(value) : undefined}
                unit={pace ? undefined : " km/t"}
                width={pace ? 56 : 48}
              />
              <Tooltip
                wrapperStyle={{ zIndex: 30 }}
                content={({ active, label }) => (
                  <SegmentSpeedAtHrTooltip
                    active={active}
                    label={typeof label === "string" ? label : undefined}
                    series={selectedSeries}
                    standardizedSeries={standardizationActive ? standardizedSeries : undefined}
                    adjustmentMode={standardizationActive ? adjustmentMode : "observed"}
                  />
                )}
              />
              {selected.length === 1 && showBand && (
                <Area
                  dataKey="band"
                  stroke="none"
                  fill={hrColor(selected[0])}
                  fillOpacity={0.12}
                  connectNulls={false}
                  isAnimationActive={false}
                  name="Spredning P25–P75"
                />
              )}
              {standardizationActive ? (
                <>
                  <Line
                    type="linear"
                    dataKey="eligible"
                    name="Observert fart for modellkvalifiserte segmenter"
                    stroke={hrColor(selected[0])}
                    strokeWidth={1.75}
                    connectNulls={false}
                    dot={seriesDot("eligible", hrColor(selected[0]))}
                    isAnimationActive={false}
                  />
                  <Line
                    type="linear"
                    dataKey="standardized"
                    name="Standardisert fart"
                    stroke={hrColor(selected[0])}
                    strokeWidth={1.75}
                    strokeDasharray="6 4"
                    connectNulls={false}
                    dot={seriesDot("standardized", hrColor(selected[0]))}
                    isAnimationActive={false}
                  />
                </>
              ) : (
                selected.map((hr) => (
                  <Line
                    key={hr}
                    type="linear"
                    dataKey={`speed_${hr}`}
                    name={`${formatNumber(hr)} bpm`}
                    stroke={hrColor(hr)}
                    strokeWidth={1.75}
                    connectNulls={false}
                    dot={(props) => {
                      const quality = props.payload?.[`quality_${hr}`];
                      if (props.payload?.[`speed_${hr}`] == null || props.cx == null || props.cy == null) {
                        return <g key={`empty-${hr}-${props.index}`} />;
                      }
                      const low = quality === "LOW";
                      return (
                        <circle
                          key={`dot-${hr}-${props.index}`}
                          cx={props.cx}
                          cy={props.cy}
                          r={low ? 4 : 3}
                          fill={low ? "#fff" : hrColor(hr)}
                          stroke={hrColor(hr)}
                          strokeWidth={low ? 2 : 1}
                        />
                      );
                    }}
                    isAnimationActive={false}
                  />
                ))
              )}
              <ChartHoverGuide
                hoverKey={hoverKey}
                plotLeft={pace ? 56 : 48}
                lines={(() => {
                  const row = chart.find((item) => item.month === hoverKey);
                  if (!row) return [];
                  const formatValue = (value: number) => (pace ? formatPace(value) : `${formatNumber(value, 2)} km/t`);
                  const lines = [{ text: monthLabel(String(row.month)), color: "#0f172a" }];
                  if (standardizationActive) {
                    if (typeof row.eligible === "number") lines.push({ text: `Observert: ${formatValue(row.eligible)}`, color: hrColor(selected[0]) });
                    if (typeof row.standardized === "number") lines.push({ text: `Justert: ${formatValue(row.standardized)}`, color: hrColor(selected[0]) });
                    return lines;
                  }
                  selected.forEach((hr) => {
                    const value = row[`speed_${hr}`];
                    if (typeof value === "number") {
                      lines.push({ text: `${formatNumber(hr)} bpm: ${formatValue(value)}`, color: hrColor(hr) });
                    }
                  });
                  return lines;
                })()}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </ChartShell>
      </div>
      {standardizationActive && (
        <div className="mt-2 space-y-1 text-xs text-slate-600">
          <p>
            Heltrukket linje er observert fart fra modellkvalifiserte segmenter. Stiplet linje er standardisert fart. Isolerte punkter vises
            med markør, og måneder uten tilstrekkelig grunnlag står som hull.
          </p>
          <p className="flex flex-wrap gap-4">
            <span className="inline-flex items-center gap-2">
              <span className="inline-block h-0.5 w-6" style={{ backgroundColor: hrColor(selected[0]) }} />
              Observert fart, modellkvalifisert grunnlag
            </span>
            <span className="inline-flex items-center gap-2">
              <span className="inline-block h-0.5 w-6 border-t-2 border-dashed" style={{ borderColor: hrColor(selected[0]) }} />
              Standardisert fart
            </span>
          </p>
        </div>
      )}
      {pace && (
        <p className="mt-2 text-xs text-slate-600">Tempoaksen er snudd, slik at raskere løping vises høyere i grafen.</p>
      )}
      <div className="mt-4 overflow-x-auto">
        <table className="min-w-full text-left text-xs text-slate-700">
          <thead>
            <tr className="border-b border-slate-200 text-slate-500">
              <th className="py-2 pr-3 font-medium">Puls</th>
              <th className="py-2 pr-3 font-medium">{standardizationActive ? "Tidligere standardisert fart" : "Tidligere fart"}</th>
              <th className="py-2 pr-3 font-medium">{standardizationActive ? "Ny standardisert fart" : "Nåværende fart"}</th>
              <th className="py-2 pr-3 font-medium">Endring i km/t</th>
              <th className="py-2 pr-3 font-medium">Endring i prosent</th>
              <th className="py-2 pr-3 font-medium">Sekunder raskere per km</th>
              <th className="py-2 pr-3 font-medium">Antall økter før/nå</th>
              <th className="py-2 font-medium">Datagrunnlag</th>
            </tr>
          </thead>
          <tbody>
            {standardizationActive
              ? (data.standardized_series ?? []).map((item) => {
                  const comparison = item.standardized_comparison;
                  const showChange = Boolean(comparison?.comparable);
                  return (
                    <tr key={item.target_hr_bpm} className="border-b border-slate-100">
                      <td className="py-2 pr-3">{formatNumber(item.target_hr_bpm)} bpm</td>
                      <td className="py-2 pr-3">{cell(comparison?.previous_standardized_speed_kmh, 1, " km/t")}</td>
                      <td className="py-2 pr-3">{cell(comparison?.recent_standardized_speed_kmh, 1, " km/t")}</td>
                      <td className="py-2 pr-3">{showChange ? cell(comparison?.delta_speed_kmh, 1) : "—"}</td>
                      <td className="py-2 pr-3">{showChange ? cell(comparison?.delta_speed_pct, 1, " %") : "—"}</td>
                      <td className="py-2 pr-3">{showChange ? cell(comparison?.pace_improvement_seconds_per_km, 0) : "—"}</td>
                      <td className="py-2 pr-3">
                        {comparison ? `${comparison.previous_activity_count}/${comparison.recent_activity_count}` : "—"}
                      </td>
                      <td className="py-2">{comparison ? QUALITY_LABELS[comparison.quality] : "—"}</td>
                    </tr>
                  );
                })
              : data.series.map((item) => {
                  const comparison = item.comparison;
                  return (
                    <tr key={item.target_hr_bpm} className="border-b border-slate-100">
                      <td className="py-2 pr-3">{formatNumber(item.target_hr_bpm)} bpm</td>
                      <td className="py-2 pr-3">{cell(comparison?.previous_speed_kmh, 1, " km/t")}</td>
                      <td className="py-2 pr-3">{cell(comparison?.recent_speed_kmh, 1, " km/t")}</td>
                      <td className="py-2 pr-3">{cell(comparison?.delta_speed_kmh, 1)}</td>
                      <td className="py-2 pr-3">{cell(comparison?.delta_speed_pct, 1, " %")}</td>
                      <td className="py-2 pr-3">{cell(comparison?.pace_improvement_seconds_per_km, 0)}</td>
                      <td className="py-2 pr-3">
                        {comparison ? `${comparison.previous_activity_count}/${comparison.recent_activity_count}` : "—"}
                      </td>
                      <td className="py-2">{comparison ? QUALITY_LABELS[comparison.quality] : "—"}</td>
                    </tr>
                  );
                })}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs text-slate-500">
        {standardizationActive && data.standardization ? data.standardization.limitations : data.limitations}
      </p>
    </section>
  );
}
