"use client";

import { useMemo, useState } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip } from "recharts";
import { AnalysisEmpty, AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { ChartShell } from "@/components/charts/ChartShell";
import { CHART_COLORS } from "@/components/charts/chartTheme";
import { ThemedXAxis, ThemedYAxis } from "@/components/charts/ThemedRecharts";
import { ChartHoverGuide, useChartHover } from "@/components/charts/ChartHoverLabel";
import { useSegmentHrHistory } from "@/hooks/useAnalysisWorkspace";
import type { SegmentHrHistoryPoint, SegmentHrHistorySeries, SegmentHrQuality } from "@/types/analysis";

const MONTH_OPTIONS = [3, 6, 12, 24, 36] as const;
const MAX_SPEEDS = 4;

const QUALITY_LABELS: Record<SegmentHrQuality, string> = {
  GOOD: "Godt",
  MODERATE: "Moderat",
  LOW: "Begrenset",
  INSUFFICIENT_DATA: "Utilstrekkelig",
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

function dominantTemperatureSource(counts?: Record<string, number>) {
  if (!counts) return null;
  const known = Object.entries(counts).filter(([source, count]) => source !== "MISSING" && count > 0);
  if (known.length === 0) return null;
  known.sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0]));
  return known[0][0];
}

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

function formatNumber(value: number, digits = 0) {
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

function plottedHr(point?: SegmentHrHistoryPoint) {
  if (!point || point.quality === "INSUFFICIENT_DATA" || point.median_hr == null) return null;
  return point.median_hr;
}

function speedColor(speed: number) {
  const index = Math.max(0, Math.round(speed) - 9);
  return CHART_COLORS[index % CHART_COLORS.length];
}

function yDomain(values: number[]) {
  if (values.length === 0) return [120, 180] as [number, number];
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(20, max - min + 12);
  const mid = (min + max) / 2;
  return [Math.floor(mid - span / 2), Math.ceil(mid + span / 2)] as [number, number];
}

function formatSigned(value: number) {
  const rounded = Math.round(value);
  if (rounded > 0) return `+${formatNumber(rounded)}`;
  if (rounded < 0) return `−${formatNumber(Math.abs(rounded))}`;
  return "0";
}

function seriesDot(valueKey: string, color: string, radius = 3) {
  function SeriesDot(props: { cx?: number; cy?: number; index?: number; payload?: Record<string, unknown> }) {
    if (props.payload?.[valueKey] == null || props.cx == null || props.cy == null) {
      return <g key={`empty-${valueKey}-${props.index}`} />;
    }
    return (
      <circle
        key={`dot-${valueKey}-${props.index}`}
        cx={props.cx}
        cy={props.cy}
        r={radius}
        fill="#fff"
        stroke={color}
        strokeWidth={1.5}
      />
    );
  }
  SeriesDot.displayName = "SeriesDot";
  return SeriesDot;
}

export function SegmentHrHistoryTooltip({
  active,
  label,
  series,
  showAdjustment = false,
  showCombined = false,
}: {
  active?: boolean;
  label?: string;
  series: SegmentHrHistorySeries[];
  showAdjustment?: boolean;
  showCombined?: boolean;
}) {
  if (!active || !label) return null;
  const rows = series
    .map((item) => ({ series: item, point: item.points.find((point) => point.month === label) }))
    .filter((item) => item.point && plottedHr(item.point) != null);
  if (rows.length === 0) return null;
  return (
    <div
      className={`max-w-xs rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700 shadow-sm ${
        series.length > 1 ? "max-h-56 overflow-y-auto" : ""
      }`}
    >
      <p className="font-semibold capitalize text-slate-900">{monthLabel(label)}</p>
      {rows.map(({ series: item, point }) => (
        <div key={item.target_speed_kmh} className="mt-2 space-y-0.5">
          <p>
            {formatNumber(item.target_speed_kmh)} km/t
            {item.pace_min_per_km ? ` (${item.pace_min_per_km} min/km)` : ""}
          </p>
          {point?.median_hr != null && <p>{showAdjustment || showCombined ? "Observert puls" : "Medianpuls"}: {formatNumber(Math.round(point.median_hr))} bpm</p>}
          {showCombined && point?.combined_adjusted_median_hr != null && (
            <>
              {point.matched_observed_median_hr != null && (
                <p>Observert puls for sammenlignbare løpeturer: {formatNumber(Math.round(point.matched_observed_median_hr))} bpm</p>
              )}
              <p>Justert puls: {formatNumber(Math.round(point.combined_adjusted_median_hr))} bpm</p>
              {point.median_temperature_effect_bpm != null && (
                <p>Temperaturbidrag: {formatSigned(point.median_temperature_effect_bpm)} bpm</p>
              )}
              {point.median_grade_effect_bpm != null && (
                <p>Stigningsbidrag: {formatSigned(point.median_grade_effect_bpm)} bpm</p>
              )}
              {point.median_temperature != null && <p>Median temperatur: {formatNumber(point.median_temperature, 0)} °C</p>}
              {point.median_grade_pct != null && (
                <p>
                  Median stigning: {point.median_grade_pct > 0 ? "+" : point.median_grade_pct < 0 ? "−" : ""}
                  {formatNumber(Math.abs(point.median_grade_pct), 1)} %
                </p>
              )}
              <p>
                Kvalifiserte aktiviteter: {point.adjusted_activity_count ?? 0} av {point.eligible_activity_count ?? point.activity_count}
              </p>
              <p>
                Kvalifiserte segmenter: {point.adjusted_segment_count ?? 0} av {point.eligible_segment_count ?? point.segment_count}
              </p>
              {point.model_quality && <p>Modellkvalitet: {QUALITY_LABELS[point.model_quality as SegmentHrQuality] || point.model_quality}</p>}
              <p>Separate medianbidrag summeres ikke nødvendigvis til forskjellen mellom medianene, fordi månedstallene er medianer.</p>
              <p>Justert puls er et retrospektivt modellestimat.</p>
            </>
          )}
          {showCombined && point?.combined_adjusted_median_hr == null && point?.adjustment_message && <p>{point.adjustment_message}</p>}
          {showAdjustment && point?.adjusted_median_hr != null && (
            <>
              {point.matched_observed_median_hr != null &&
                point.median_hr != null &&
                Math.round(point.matched_observed_median_hr) !== Math.round(point.median_hr) && (
                  <p>Observert puls for justerte løpeturer: {formatNumber(Math.round(point.matched_observed_median_hr))} bpm</p>
                )}
              <p>Temperaturjustert puls: {formatNumber(Math.round(point.adjusted_median_hr))} bpm</p>
              {point.matched_observed_median_hr != null && (
                <p>Beregnet forskjell: {formatSigned(point.adjusted_median_hr - point.matched_observed_median_hr)} bpm</p>
              )}
              {point.median_temperature != null && <p>Median temperatur: {formatNumber(point.median_temperature, 0)} °C</p>}
              <p>Referansetemperatur: {formatNumber(point.reference_temperature_c ?? 10, 0)} °C</p>
              {point.model_coefficient_bpm_per_c != null && (
                <p>Temperaturkoeffisient: {formatNumber(point.model_coefficient_bpm_per_c, 2)} bpm/°C</p>
              )}
              <p>
                Justerte løpeturer: {point.adjustment_applied_activity_count ?? 0} av {point.adjustment_eligible_activity_count ?? point.activity_count}
              </p>
              {item.temperature_adjustment?.model_pair_count != null && (
                <p>Modellgrunnlag: {item.temperature_adjustment.model_pair_count} aktivitetspar</p>
              )}
              {point.model_quality && <p>Datakvalitet: {QUALITY_LABELS[point.model_quality as SegmentHrQuality] || point.model_quality}</p>}
              <p>Justert puls er en modellberegning.</p>
            </>
          )}
          {showAdjustment && point?.adjusted_median_hr == null && point?.adjustment_message && <p>{point.adjustment_message}</p>}
          {point?.actual_median_speed_kmh != null && (
            <p>Faktisk medianfart: {formatNumber(point.actual_median_speed_kmh, 2)} km/t</p>
          )}
          {point?.hr_p25 != null && point.hr_p75 != null && (
            <p>
              Spredning P25–P75: {formatNumber(Math.round(point.hr_p25))}–{formatNumber(Math.round(point.hr_p75))} bpm
            </p>
          )}
          {point && <p>Antall løpeturer: {point.activity_count}</p>}
          {point && <p>Antall segmenter: {point.segment_count}</p>}
          {point && <p>Samlet segmenttid: {formatDuration(point.total_duration_seconds)}</p>}
          {point?.median_grade_pct != null && !showCombined && <p>Median stigning: {formatNumber(point.median_grade_pct, 1)} %</p>}
          {point?.median_temperature != null && !(showAdjustment && point?.adjusted_median_hr != null) && !showCombined && (
            <p>Median temperatur: {formatNumber(point.median_temperature, 0)} °C</p>
          )}
          {point?.temperature_quality && (
            <>
              <p>
                Temperaturdekning: {point.temperature_activity_count ?? 0} av {point.activity_count} løpeturer
              </p>
              <p>Temperaturgrunnlag: {TEMPERATURE_QUALITY_LABELS[point.temperature_quality] || point.temperature_quality}</p>
              {dominantTemperatureSource(point.temperature_source_counts) && (
                <p>
                  Kilde:{" "}
                  {TEMPERATURE_SOURCE_LABELS[dominantTemperatureSource(point.temperature_source_counts) || ""] ||
                    dominantTemperatureSource(point.temperature_source_counts)}
                </p>
              )}
              {point.temperature_quality_reasons?.includes("TEMPERATURE_SOURCE_UNCERTAIN") && (
                <p>Registrert temperatur kan avvike fra lufttemperaturen.</p>
              )}
              {(point.temperature_quality === "MISSING" || point.temperature_quality === "LOW") && (
                <p>For få temperaturmålinger til å vurdere om temperaturforholdene var sammenlignbare.</p>
              )}
            </>
          )}
          {point && <p>Datagrunnlag: {QUALITY_LABELS[point.quality]}</p>}
        </div>
      ))}
    </div>
  );
}

export default function SegmentHrHistory() {
  const [months, setMonths] = useState<(typeof MONTH_OPTIONS)[number]>(12);
  const [selected, setSelected] = useState<number[]>([12]);
  const [showBand, setShowBand] = useState(true);
  const [adjustmentMode, setAdjustmentMode] = useState<"none" | "temperature" | "combined">("none");
  const { hoverKey, clearHover, onMouseMove } = useChartHover();
  const adjustmentActive = adjustmentMode === "temperature" && selected.length === 1;
  const combinedActive = adjustmentMode === "combined" && selected.length === 1;
  const query = useSegmentHrHistory(months, adjustmentActive ? "temperature" : combinedActive ? "combined" : "none");
  const combinedQualified =
    combinedActive &&
    Boolean(query.data?.series.find((item) => item.target_speed_kmh === selected[0])?.combined_adjustment?.qualified);

  const chart = useMemo(() => {
    const payload = query.data;
    if (!payload) return [];
    const monthsInView = payload.series[0]?.points.map((point) => point.month) ?? [];
    return monthsInView.map((month) => {
      const row: Record<string, string | number | null | [number, number]> = {
        month,
        label: shortMonth(month),
      };
      for (const speed of selected) {
        const series = payload.series.find((item) => item.target_speed_kmh === speed);
        const point = series?.points.find((item) => item.month === month);
        row[`hr_${speed}`] =
          combinedQualified && speed === selected[0]
            ? point?.combined_adjusted_median_hr != null
              ? point?.matched_observed_median_hr ?? null
              : null
            : plottedHr(point);
        row[`quality_${speed}`] = point?.quality ?? "INSUFFICIENT_DATA";
        if (adjustmentActive && speed === selected[0]) {
          const matched = point?.matched_observed_median_hr;
          const observed = plottedHr(point);
          row.adjusted = point?.adjusted_median_hr ?? null;
          row.matched = matched != null && observed != null && Math.round(matched) !== Math.round(observed) ? matched : null;
        }
        if (combinedActive && speed === selected[0]) {
          row.adjusted = point?.combined_adjusted_median_hr ?? null;
        }
        if (
          selected.length === 1 &&
          showBand &&
          point &&
          plottedHr(point) != null &&
          point.hr_p25 != null &&
          point.hr_p75 != null
        ) {
          row.band = [point.hr_p25, point.hr_p75];
        }
      }
      return row;
    });
  }, [query.data, selected, showBand, adjustmentActive, combinedActive, combinedQualified]);

  if (query.isLoading) return <AnalysisSkeleton className="h-64" />;
  if (query.isError) {
    return <AnalysisError title="Kunne ikke hente aerob utvikling over tid" onRetry={() => query.refetch()} />;
  }

  const data = query.data;
  if (!data || data.status === "NO_HISTORICAL_SEGMENTS") {
    return (
      <AnalysisEmpty
        title="Aerob utvikling over tid"
        description="Historiske stabile løpssegmenter er ennå ikke beregnet. Grafen vises når lagrede segmenter finnes."
      />
    );
  }

  const selectedSeries = data.series.filter((item) => selected.includes(item.target_speed_kmh));
  const defaultSeries = data.series.find((item) => item.target_speed_kmh === 12);
  const suggestion =
    selected.includes(12) &&
    defaultSeries &&
    defaultSeries.usable_month_count === 0 &&
    data.suggested_speed_kmh &&
    data.suggested_speed_kmh !== 12
      ? data.suggested_speed_kmh
      : null;
  const plottedValues = chart.flatMap((row) =>
    selected.flatMap((speed) => {
      const value = row[`hr_${speed}`];
      const band = row.band;
      const extras = Array.isArray(band) ? band : [];
      const adjusted = typeof row.adjusted === "number" ? [row.adjusted] : [];
      const matched = typeof row.matched === "number" ? [row.matched] : [];
      return typeof value === "number" ? [value, ...extras, ...adjusted, ...matched] : [...extras, ...adjusted, ...matched];
    }),
  );
  const summaryBlock = selected.length === 1 ? selectedSeries[0]?.summary : null;
  const summary = summaryBlock?.summary ?? null;
  const temperatureCaveats = summaryBlock?.caveats ?? [];

  function toggleSpeed(speed: number) {
    setSelected((current) => {
      if (current.includes(speed)) {
        return current.length === 1 ? current : current.filter((item) => item !== speed);
      }
      if (current.length >= MAX_SPEEDS) return current;
      return [...current, speed].sort((a, b) => a - b);
    });
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">Aerob utvikling over tid</h2>
      <p className="mt-1 text-xs text-slate-500">Medianpuls ved samme løpsfart på tilnærmet flatt terreng.</p>
      <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Historikklengde">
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
      <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label="Løpshastighet">
        {data.series.map((item) => {
          const active = selected.includes(item.target_speed_kmh);
          const missing = item.usable_month_count === 0;
          return (
            <button
              key={item.target_speed_kmh}
              type="button"
              onClick={() => toggleSpeed(item.target_speed_kmh)}
              aria-pressed={active}
              className={`rounded-md px-2 py-1 text-xs ${
                active ? "bg-slate-900 text-white" : missing ? "bg-amber-50 text-amber-900" : "bg-slate-100 text-slate-700"
              }`}
            >
              {formatNumber(item.target_speed_kmh)} km/t
              {item.pace_min_per_km ? ` – ${item.pace_min_per_km} min/km` : ""}
              {missing ? " · mangler data" : ""}
            </button>
          );
        })}
      </div>
      <p className="mt-2 text-xs text-slate-500">
        Fullførte måneder {data.start_date}–{data.end_date}. Referansedagen {data.reference_day} og inneværende måned inngår ikke.
      </p>
      {suggestion != null && (
        <p className="mt-2 text-sm text-slate-700">
          12 km/t mangler tilstrekkelige data.{" "}
          <button type="button" className="underline" onClick={() => setSelected([suggestion])}>
            Vis {formatNumber(suggestion)} km/t
          </button>
          , som har best datadekning.
        </p>
      )}
      {summary && <p className="mt-3 text-sm text-slate-800">{summary}</p>}
      {temperatureCaveats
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
      {selected.length === 1 ? (
        <label className="mt-2 flex items-center gap-2 text-xs text-slate-600">
          Visning
          <select
            aria-label="Pulsvisning"
            className="rounded-md border border-slate-200 bg-white px-2 py-1"
            value={adjustmentMode}
            onChange={(event) => setAdjustmentMode(event.target.value as "none" | "temperature" | "combined")}
          >
            <option value="none">Observert puls</option>
            <option value="temperature">Temperaturjustert</option>
            <option value="combined">Temperatur- og stigningsjustert</option>
          </select>
        </label>
      ) : (
        <p className="mt-2 text-xs text-slate-600">Justert puls vises når én hastighet er valgt.</p>
      )}
      {adjustmentActive && selectedSeries[0]?.temperature_adjustment?.qualified && (
        <p className="mt-2 text-sm text-slate-800">
          Temperaturjustert til {formatNumber(data.temperature_adjustment?.reference_temperature_c ?? 10, 0)} °C basert på
          din individuelle temperaturmodell. Dette er en retrospektiv modellberegning.
        </p>
      )}
      {adjustmentActive && selectedSeries[0]?.temperature_adjustment && !selectedSeries[0].temperature_adjustment.qualified && (
        <p className="mt-2 text-sm text-slate-700">{selectedSeries[0].temperature_adjustment.message}</p>
      )}
      {combinedActive && selectedSeries[0]?.combined_adjustment?.qualified && (
        <p className="mt-2 text-sm text-slate-800">
          Standardisert til 10 °C og 0 % stigning basert på dine egne treningsdata. Justert puls er et retrospektivt modellestimat.
        </p>
      )}
      {combinedActive && selectedSeries[0]?.combined_adjustment && !selectedSeries[0].combined_adjustment.qualified && (
        <p className="mt-2 text-sm text-slate-700">{selectedSeries[0].combined_adjustment.message}</p>
      )}
      {adjustmentMode === "combined" && selected.length !== 1 && (
        <p className="mt-2 text-sm text-slate-700">Kombinert visning er bare tilgjengelig når én hastighet er valgt.</p>
      )}
      {adjustmentActive && selectedSeries[0]?.points.some((point) => point.matched_observed_median_hr != null && point.median_hr != null && Math.round(point.matched_observed_median_hr) !== Math.round(point.median_hr)) && (
        <p className="mt-2 text-xs text-slate-600">
          Den stiplede kurven sammenlignes med observert puls for de samme løpeturene som inngår i justeringen. Den kan avvike fra den heltrukne kurven når aktivitetsutvalget er ulikt.
        </p>
      )}
      <div className="mt-3" onMouseLeave={clearHover}>
        <ChartShell
          isEmpty={plottedValues.length === 0}
          emptyMessage="Ingen måneder med tilstrekkelig datagrunnlag for valgt hastighet."
          heightClassName="h-72"
        >
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={chart} margin={{ top: 8, right: 12, left: 0, bottom: 0 }} onMouseMove={onMouseMove}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <ThemedXAxis dataKey="month" tickFormatter={shortMonth} />
              <ThemedYAxis domain={yDomain(plottedValues.filter((value) => typeof value === "number"))} unit=" bpm" />
              <Tooltip
                wrapperStyle={{ zIndex: 30 }}
                content={({ active, label }) => (
                  <SegmentHrHistoryTooltip
                    active={active}
                    label={typeof label === "string" ? label : undefined}
                    series={selectedSeries}
                    showAdjustment={adjustmentActive}
                    showCombined={combinedActive}
                  />
                )}
              />
              {selected.length === 1 && showBand && (
                <Area
                  dataKey="band"
                  stroke="none"
                  fill={speedColor(selected[0])}
                  fillOpacity={0.12}
                  connectNulls={false}
                  isAnimationActive={false}
                  name="Spredning P25–P75"
                />
              )}
              {(adjustmentActive || combinedActive) && (
                <Line
                  type="linear"
                  dataKey="adjusted"
                  name={combinedActive ? "Temperatur- og stigningsjustert puls" : "Temperaturjustert puls"}
                  stroke={speedColor(selected[0])}
                  strokeWidth={1.75}
                  strokeDasharray="6 4"
                  connectNulls={false}
                  dot={seriesDot("adjusted", speedColor(selected[0]))}
                  isAnimationActive={false}
                />
              )}
              {adjustmentActive && (
                <Line
                  type="linear"
                  dataKey="matched"
                  name="Observert puls for justerte løpeturer"
                  stroke="#64748b"
                  strokeWidth={1.25}
                  strokeDasharray="2 3"
                  connectNulls={false}
                  dot={seriesDot("matched", "#64748b", 2.5)}
                  isAnimationActive={false}
                />
              )}
              {selected.map((speed) => (
                <Line
                  key={speed}
                  type="linear"
                  dataKey={`hr_${speed}`}
                  name={adjustmentActive || combinedActive ? "Observert puls" : `${formatNumber(speed)} km/t`}
                  stroke={speedColor(speed)}
                  strokeWidth={1.75}
                  connectNulls={false}
                  dot={(props) => {
                    const quality = props.payload?.[`quality_${speed}`];
                    if (props.payload?.[`hr_${speed}`] == null || props.cx == null || props.cy == null) {
                      return <g key={`empty-${speed}-${props.index}`} />;
                    }
                    const low = quality === "LOW";
                    return (
                      <circle
                        key={`dot-${speed}-${props.index}`}
                        cx={props.cx}
                        cy={props.cy}
                        r={low ? 4 : 3}
                        fill={low ? "#fff" : speedColor(speed)}
                        stroke={speedColor(speed)}
                        strokeWidth={low ? 2 : 1}
                      />
                    );
                  }}
                  isAnimationActive={false}
                />
              ))}
              <ChartHoverGuide
                hoverKey={hoverKey}
                plotLeft={48}
                lines={(() => {
                  const row = chart.find((item) => item.month === hoverKey);
                  if (!row) return [];
                  const lines = [{ text: monthLabel(String(row.month)), color: "#0f172a" }];
                  selected.forEach((speed) => {
                    const value = row[`hr_${speed}`];
                    if (typeof value === "number") {
                      lines.push({ text: `${formatNumber(speed, 1)} km/t: ${formatNumber(value)} bpm`, color: speedColor(speed) });
                    }
                  });
                  if (typeof row.adjusted === "number") {
                    lines.push({ text: `Justert: ${formatNumber(row.adjusted)} bpm`, color: speedColor(selected[0]) });
                  }
                  if (typeof row.matched === "number") {
                    lines.push({ text: `Observert samme utvalg: ${formatNumber(row.matched)} bpm`, color: speedColor(selected[0]) });
                  }
                  return lines;
                })()}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </ChartShell>
      </div>
      {(adjustmentActive || combinedActive) && (
        <div className="mt-2 space-y-1 text-xs text-slate-600">
          <p>
            Heltrukket linje er observert puls. Stiplet linje er {combinedActive ? "temperatur- og stigningsjustert puls" : "temperaturjustert puls"}.
            {combinedActive ? " Referanse 10 °C og 0 % stigning." : ` Referansetemperatur ${formatNumber(data.temperature_adjustment?.reference_temperature_c ?? 10, 0)} °C.`}
          </p>
          <p className="flex flex-wrap gap-4">
            <span className="inline-flex items-center gap-2">
              <span className="inline-block h-0.5 w-6" style={{ backgroundColor: speedColor(selected[0]) }} />
              Observert puls
            </span>
            <span className="inline-flex items-center gap-2">
              <span
                className="inline-block h-0.5 w-6 border-t-2 border-dashed"
                style={{ borderColor: speedColor(selected[0]) }}
              />
              {combinedActive ? "Temperatur- og stigningsjustert puls" : "Temperaturjustert puls"}
            </span>
          </p>
        </div>
      )}
      <p className="mt-3 text-xs text-slate-500">
        {combinedActive && data.combined_adjustment
          ? data.combined_adjustment.limitations
          : adjustmentActive && data.temperature_adjustment
            ? data.temperature_adjustment.limitations
            : data.limitations}
      </p>
    </section>
  );
}
