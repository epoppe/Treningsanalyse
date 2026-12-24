"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { useComparisonDeltas, type DeltaActivityInput } from "@/hooks/useComparisonDeltas";
import {
  MISSING_VALUE,
  comparisonStyle,
  formatDecimal,
  formatDuration,
  formatSignedDecimal,
  sameAxisRange,
  sharedAxisEnd,
  type ComparisonSeries,
} from "@/utils/activityComparison";
import {
  DEFAULT_SMOOTHING_METERS,
  SMOOTHING_OPTIONS,
  formatSignedClock,
  formatSignedPacePerKm,
  type PairDeltaResult,
} from "@/utils/activityComparisonDeltas";
import {
  DEFAULT_SEGMENT_METERS,
  SEGMENT_LENGTHS_METERS,
} from "@/utils/activityComparisonSegments";
import { formatHalfValue } from "@/utils/activityComparisonSummary";

const ActivityComparisonChart = dynamic(
  () => import("../ActivityComparisonChart").then((module) => module.ActivityComparisonChart),
  { ssr: false, loading: () => <p className="text-sm text-slate-600" role="status">Laster graf…</p> },
);

function seriesFrom(
  pair: PairDeltaResult,
  key: "timeGainSeries" | "hrDeltaSeries" | "paceDeltaSeries" | "efficiencyDeltaSeries",
  label: string,
): ComparisonSeries {
  const source = pair[key];
  return {
    x: source.x,
    y: source.y,
    hover: source.x.map((distanceKm, index) => {
      const value = source.y[index];
      if (value === null) return "";
      const sample = sampleAt(pair.samples, distanceKm * 1000);
      if (key === "timeGainSeries") {
        const previous = sampleAt(pair.samples, distanceKm * 1000 - 1000);
        const lastKm = sample?.timeGain !== null && sample?.timeGain !== undefined && previous?.timeGain !== null && previous?.timeGain !== undefined
          ? sample.timeGain - previous.timeGain
          : null;
        return [
          `Distanse ${formatDecimal(distanceKm, 2)} km`,
          `Referanse ${formatDuration(sample?.referenceTime ?? null)}`,
          `${label} ${formatDuration(sample?.comparisonTime ?? null)}`,
          `Tidsgevinst ${formatSignedClock(value)}`,
          `Siste kilometer ${formatSignedClock(lastKm)}`,
        ].join("<br>");
      }
      if (key === "hrDeltaSeries") {
        return [
          `Distanse ${formatDecimal(distanceKm, 2)} km`,
          `Referansepuls ${sample?.referenceHr === null || sample?.referenceHr === undefined ? MISSING_VALUE : `${Math.round(sample.referenceHr)} bpm`}`,
          `${label} ${sample?.comparisonHr === null || sample?.comparisonHr === undefined ? MISSING_VALUE : `${Math.round(sample.comparisonHr)} bpm`}`,
          `Forskjell ${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(Math.round(value))} bpm`,
          "Lavere puls kan bare tolkes som bedre effektivitet når arbeidsbelastning og øvrige forhold er tilstrekkelig sammenlignbare.",
        ].join("<br>");
      }
      if (key === "paceDeltaSeries") {
        return [
          `Distanse ${formatDecimal(distanceKm, 2)} km`,
          `Referansetempo ${sample?.referencePace == null ? MISSING_VALUE : `${formatDuration(sample.referencePace)}/km`}`,
          `${label} ${sample?.comparisonPace == null ? MISSING_VALUE : `${formatDuration(sample.comparisonPace)}/km`}`,
          `Tempoforskjell ${formatSignedPacePerKm(value)}`,
        ].join("<br>");
      }
      return [
        `Distanse ${formatDecimal(distanceKm, 2)} km`,
        `Referanse ${sample?.referenceEfficiency == null ? MISSING_VALUE : `${formatDecimal(sample.referenceEfficiency, 2)} m/slag`}`,
        `${label} ${sample?.comparisonEfficiency == null ? MISSING_VALUE : `${formatDecimal(sample.comparisonEfficiency, 2)} m/slag`}`,
        `Forskjell ${formatSignedDecimal(value, 1, " %")}`,
        "Viser hvor mange meter du tilbakelegger per hjerteslag. Høyere verdi kan indikere bedre aerob effektivitet. Terreng, temperatur, pulsens responstid og intensitet påvirker resultatet.",
      ].join("<br>");
    }),
  };
}

export function ComparisonDeltaView({
  activities,
  referenceId,
  colorById,
  hiddenIds,
  onReferenceChange,
}: {
  activities: DeltaActivityInput[];
  referenceId: string;
  colorById: Record<string, number>;
  hiddenIds: string[];
  onReferenceChange: (activityId: string) => void;
}) {
  const comparisonIds = activities.map((item) => item.id).filter((id) => id !== referenceId);
  const [selectedComparisonId, setSelectedComparisonId] = useState(comparisonIds[0] ?? null);
  const [smoothingM, setSmoothingM] = useState<number>(DEFAULT_SMOOTHING_METERS);
  const [segmentLengthM, setSegmentLengthM] = useState<number>(DEFAULT_SEGMENT_METERS);
  const [selectedSegment, setSelectedSegment] = useState<number | null>(null);
  const [sortKey, setSortKey] = useState<"date" | "timeGain" | "hrDelta" | "efficiency">("date");
  const [distanceMode, setDistanceMode] = useState<"pairwise" | "shared">("pairwise");
  const [markerX, setMarkerX] = useState<number | null>(null);
  const [xRange, setXRange] = useState<[number, number] | null>(null);
  const markerFrame = useRef<number | null>(null);
  const pendingMarker = useRef<number | null>(null);
  const markerPinnedRef = useRef(false);
  const xRangeRef = useRef<[number, number] | null>(null);
  xRangeRef.current = xRange;

  const activeComparisonId = comparisonIds.includes(selectedComparisonId ?? "") ? selectedComparisonId : comparisonIds[0] ?? null;
  const model = useComparisonDeltas({
    activities,
    referenceId,
    selectedComparisonId: activeComparisonId,
    smoothingM,
    segmentLengthM,
    enabled: true,
  });

  const scheduleMarker = useCallback((value: number | null, pinned = false) => {
    if (value === null) {
      if (markerPinnedRef.current && !pinned) return;
      markerPinnedRef.current = false;
      setMarkerX(null);
      return;
    }
    if (pinned) {
      markerPinnedRef.current = true;
      setMarkerX(value);
      return;
    }
    if (markerPinnedRef.current) return;
    pendingMarker.current = value;
    if (markerFrame.current !== null) return;
    markerFrame.current = window.requestAnimationFrame(() => {
      markerFrame.current = null;
      setMarkerX(pendingMarker.current);
    });
  }, []);

  const updateRange = useCallback((range: [number, number] | null) => {
    if (sameAxisRange(xRangeRef.current, range)) return;
    xRangeRef.current = range;
    setXRange(range);
  }, []);

  const hiddenKey = hiddenIds.join(",");
  const chartSeries = useMemo(() => {
    const visiblePairs = (model?.pairs ?? []).filter((pair) => !hiddenIds.includes(pair.comparisonId));
    const build = (key: "timeGainSeries" | "hrDeltaSeries" | "paceDeltaSeries" | "efficiencyDeltaSeries") => visiblePairs.map((pair) => {
      const activity = activities.find((item) => item.id === pair.comparisonId);
      const style = comparisonStyle(colorById[pair.comparisonId] ?? 1);
      return {
        id: pair.comparisonId,
        name: activity?.label ?? pair.comparisonId,
        color: style.color,
        dash: style.dash,
        series: seriesFrom(pair, key, activity?.label ?? pair.comparisonId),
      };
    });
    return {
      time: build("timeGainSeries"),
      hr: build("hrDeltaSeries"),
      pace: build("paceDeltaSeries"),
      efficiency: build("efficiencyDeltaSeries"),
    };
  // hiddenKey is the visibility input. Hover changes marker state only.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activities, colorById, hiddenKey, model]);

  const visiblePairs = (model?.pairs ?? []).filter((pair) => !hiddenIds.includes(pair.comparisonId));
  const axisEnd = sharedAxisEnd([
    ...chartSeries.time.map((item) => item.series),
    ...chartSeries.hr.map((item) => item.series),
  ]);
  useEffect(() => {
    if (!markerPinnedRef.current || markerX === null || !model) return;
    const index = model.segments.findIndex((segment) => segmentContains(segment, markerX));
    if (index >= 0) setSelectedSegment(index);
  }, [markerX, model]);

  const highlight = selectedSegment === null || !model?.segments[selectedSegment]
    ? null
    : [model.segments[selectedSegment].startM / 1000, model.segments[selectedSegment].endM / 1000] as [number, number];

  const timeMarkers = useMemo(() => visiblePairs.flatMap((pair) => {
    const name = activities.find((item) => item.id === pair.comparisonId)?.label ?? pair.comparisonId;
    const marks = [];
    if (pair.maxGain) marks.push({ x: pair.maxGain.distanceM / 1000, y: pair.maxGain.value, label: `Største gevinst · ${name}` });
    if (pair.maxLoss && pair.maxLoss.value < 0) marks.push({ x: pair.maxLoss.distanceM / 1000, y: pair.maxLoss.value, label: `Største tap · ${name}` });
    if (pair.endGain !== null) marks.push({ x: pair.commonDistanceM / 1000, y: pair.endGain, label: `Siste felles · ${name}` });
    return marks;
  // visiblePairs changes with model and visibility, not with hover.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [activities, hiddenKey, model]);

  const leaderboard = useMemo(() => {
    if (!model) return [];
    const rows = activities.map((activity) => {
      const pair = activity.id === referenceId
        ? null
        : model.pairs.find((item) => item.comparisonId === activity.id) ?? null;
      const limit = distanceMode === "shared" ? model.sharedDistanceM : pair?.commonDistanceM ?? model.sharedDistanceM;
      const within = pair?.samples.filter((item) => limit === null || item.distanceM <= limit + 1) ?? [];
      const sample = [...within].reverse().find((item) => item.timeGain !== null) ?? null;
      const referenceSample = activity.id === referenceId ? pairTimeSample(model, distanceMode === "shared" ? model.sharedDistanceM : model.sharedDistanceM) : null;
      return {
        id: activity.id,
        label: activity.label,
        date: activity.date,
        commonDistanceM: activity.id === referenceId ? model.sharedDistanceM : (limit ?? null),
        time: activity.id === referenceId ? referenceSample?.referenceTime ?? null : sample?.comparisonTime ?? null,
        timeGain: activity.id === referenceId ? 0 : sample?.timeGain ?? null,
        pace: activity.id === referenceId
          ? mean(model.pairs[0]?.samples.map((item) => item.referencePace) ?? [])
          : mean(within.map((item) => item.comparisonPace)),
        hr: activity.id === referenceId
          ? mean(model.pairs[0]?.samples.map((item) => item.referenceHr) ?? [])
          : mean(within.map((item) => item.comparisonHr)),
        hrDelta: activity.id === referenceId ? 0 : mean(within.map((item) => item.hrDelta)),
        efficiencyDeltaPct: activity.id === referenceId ? 0 : mean(within.map((item) => item.efficiencyDeltaPct)),
        quality: model.quality.rows.find((row) => row.id === activity.id)?.hrCoverage ?? null,
      };
    });
    return rows.sort((left, right) => {
      if (sortKey === "timeGain") return (right.timeGain ?? -Infinity) - (left.timeGain ?? -Infinity);
      if (sortKey === "hrDelta") return (left.hrDelta ?? Infinity) - (right.hrDelta ?? Infinity);
      if (sortKey === "efficiency") return (right.efficiencyDeltaPct ?? -Infinity) - (left.efficiencyDeltaPct ?? -Infinity);
      return (left.date ?? "").localeCompare(right.date ?? "");
    });
  }, [activities, distanceMode, model, referenceId, sortKey]);

  if (!model || model.pairs.length === 0) {
    return <p className="text-sm text-slate-600">Differansevisningen krever registrert distanse fra referansen og minst én sammenligningsøkt.</p>;
  }

  const bestGain = Math.max(...leaderboard.map((row) => row.timeGain ?? -Infinity));
  const bestHr = Math.min(...leaderboard.filter((row) => row.id !== referenceId).map((row) => row.hrDelta ?? Infinity));
  const bestEfficiency = Math.max(...leaderboard.filter((row) => row.id !== referenceId).map((row) => row.efficiencyDeltaPct ?? -Infinity));

  return (
    <div className="space-y-4" data-testid="comparison-delta-view">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium text-slate-800">Referanse</span>
        <select
          className="min-h-11 rounded-md border border-slate-300 px-2 text-sm"
          value={referenceId}
          aria-label="Velg referanseaktivitet"
          onChange={(event) => onReferenceChange(event.target.value)}
        >
          {activities.map((activity) => (
            <option key={activity.id} value={activity.id}>{activity.label}</option>
          ))}
        </select>
        <InfoTooltip metric="comparison_reference" />
        <label className="text-sm text-slate-700">
          Glatting
          <select
            className="ml-2 min-h-11 rounded-md border border-slate-300 px-2"
            value={smoothingM}
            onChange={(event) => setSmoothingM(Number(event.target.value))}
          >
            {SMOOTHING_OPTIONS.map((value) => (
              <option key={value} value={value}>{value === 0 ? "Ingen glatting" : `${value} meter`}</option>
            ))}
          </select>
        </label>
      </div>

      <p className="text-xs text-slate-600">
        Tidsgrunnlag: forløpt tid fra hver aktivitets start. Bevegelsestid inngår ikke i tidsseriene.
        Positiv tidsgevinst betyr at sammenligningsøkten er raskere. Negativ pulsforskjell betyr lavere puls.
      </p>

      <DeltaChart
        title="Akkumulert tidsgevinst"
        metric="comparison_time_gain"
        yAxisTitle="Tidsgevinst (s)"
        series={chartSeries.time}
        axisEnd={axisEnd}
        xRange={xRange}
        markerX={markerX}
        highlight={highlight}
        markers={timeMarkers}
        bands
        onMarker={scheduleMarker}
        onRange={updateRange}
      />
      <DeltaChart title="Pulsforskjell" metric="comparison_hr_delta" yAxisTitle="Pulsforskjell (bpm)" series={chartSeries.hr} axisEnd={axisEnd} xRange={xRange} markerX={markerX} highlight={highlight} onMarker={scheduleMarker} onRange={updateRange} />
      <DeltaChart title="Tempoforskjell" metric="comparison_pace_delta" yAxisTitle="Tempoforskjell (s/km)" series={chartSeries.pace} axisEnd={axisEnd} xRange={xRange} markerX={markerX} highlight={highlight} onMarker={scheduleMarker} onRange={updateRange} />
      <DeltaChart title="Effektivitetsforskjell" metric="comparison_efficiency_delta" yAxisTitle="Effektivitetsforskjell (%)" series={chartSeries.efficiency} axisEnd={axisEnd} xRange={xRange} markerX={markerX} highlight={highlight} onMarker={scheduleMarker} onRange={updateRange} />

      <label className="block text-sm text-slate-700">
        Distanse for markør
        <input
          className="mt-1 w-full"
          type="range"
          min={0}
          max={axisEnd ?? 0}
          step={0.01}
          value={markerX ?? 0}
          aria-label="Distanse for differansemarkør"
          onChange={(event) => scheduleMarker(Number(event.target.value), true)}
        />
      </label>

      <div className="rounded-lg border border-slate-200 px-3 py-2 text-sm" data-testid="comparison-delta-readout">
        <p className="font-medium text-slate-900">Distanse: {markerX === null ? MISSING_VALUE : `${formatDecimal(markerX, 2)} km`}</p>
        <a className="mt-2 inline-block text-sm underline" href={`/avspilling/${referenceId}?with=${activities.map((item) => item.id).filter((id) => id !== referenceId).join(",")}`}>Spill av løpetur</a>
        <ul className="mt-2 space-y-1">
          {visiblePairs.map((pair) => {
            const sample = markerX === null ? null : nearestSample(pair, markerX * 1000);
            return (
              <li key={pair.comparisonId}>
                {activities.find((item) => item.id === pair.comparisonId)?.label}: tidsgevinst {formatSignedClock(sample?.timeGain ?? null)}, puls {sample?.hrDelta === null || sample?.hrDelta === undefined ? MISSING_VALUE : `${sample.hrDelta > 0 ? "+" : sample.hrDelta < 0 ? "−" : ""}${Math.abs(Math.round(sample.hrDelta))} bpm`}
              </li>
            );
          })}
        </ul>
      </div>

      {model.summary ? (
        <section className="rounded-lg border border-slate-200 px-3 py-3" aria-labelledby="comparison-summary-heading">
          <h4 id="comparison-summary-heading" className="text-sm font-semibold text-slate-900">
            Oppsummering
            <InfoTooltip metric="comparison_summary" />
          </h4>
          <p className="mt-2 text-sm text-slate-800">{model.summary.classificationLabel}</p>
          <p className="mt-1 text-sm text-slate-700">{model.summary.text}</p>
          <p className="mt-2 text-xs text-slate-600">Terskler: puls ±2 bpm og tempo ±3 sekunder/km. Dette er visningsgrenser, ikke statistisk signifikans.</p>
        </section>
      ) : null}

      {model.summary ? (
        <section className="rounded-lg border border-slate-200 px-3 py-3" aria-labelledby="comparison-half-heading">
          <h4 id="comparison-half-heading" className="text-sm font-semibold text-slate-900">
            Første og andre halvdel
            <InfoTooltip metric="comparison_halves" />
          </h4>
          <div className="mt-2 overflow-x-auto">
            <table className="min-w-[28rem] w-full text-left text-sm">
              <thead>
                <tr className="text-xs text-slate-600">
                  <th className="py-1 pr-3 font-medium"> </th>
                  <th className="py-1 pr-3 font-medium">Første halvdel</th>
                  <th className="py-1 font-medium">Andre halvdel</th>
                </tr>
              </thead>
              <tbody>
                {([
                  ["Tidsgevinst", "time", model.summary.firstHalf.timeGain, model.summary.secondHalf.timeGain],
                  ["Pulsforskjell", "hr", model.summary.firstHalf.hrDelta, model.summary.secondHalf.hrDelta],
                  ["Tempoforskjell", "pace", model.summary.firstHalf.paceDelta, model.summary.secondHalf.paceDelta],
                  ["Effektivitet", "efficiency", model.summary.firstHalf.efficiencyDeltaPct, model.summary.secondHalf.efficiencyDeltaPct],
                ] as const).map(([label, kind, first, second]) => (
                  <tr key={label}>
                    <th className="py-1 pr-3 font-normal text-slate-700">{label}</th>
                    <td className="py-1 pr-3 tabular-nums">{formatHalfValue(kind, first)}</td>
                    <td className="py-1 tabular-nums">{formatHalfValue(kind, second)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
            {model.summary.observations.map((item) => <li key={item}>{item}</li>)}
          </ul>
          <ul className="mt-2 space-y-1 text-xs text-slate-600">
            {model.summary.explanations.map((item) => <li key={item}>{item}</li>)}
          </ul>
          <ul className="mt-2 space-y-1 text-xs text-slate-600">
            {activities.map((activity) => (
              <li key={`decoupling-${activity.id}`}>
                {activity.label}: lagret decoupling {activity.decouplingPercent === null ? "ukjent" : `${formatDecimal(activity.decouplingPercent, 1, " %")}`}.
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="rounded-lg border border-slate-200 px-3 py-3" aria-labelledby="comparison-quality-heading">
        <h4 id="comparison-quality-heading" className="text-sm font-semibold text-slate-900">
          Sammenlignbarhet og datakvalitet
          <InfoTooltip metric="comparison_quality" />
        </h4>
        <p className="mt-2 text-sm text-slate-700">
          Felles distanse: {model.quality.commonDistanceM === null ? MISSING_VALUE : `${formatDecimal(model.quality.commonDistanceM / 1000, 2)} km`}
        </p>
        <p className="text-sm text-slate-700">{model.quality.routeNote}</p>
        <ul className="mt-2 space-y-1 text-sm text-slate-700">
          {model.quality.rows.map((row) => (
            <li key={row.id}>
              {row.label}: sammenlignet {row.comparedShare === null ? MISSING_VALUE : `${formatDecimal(row.comparedShare * 100, 0)} %`}
              {" · "}pulsdekning {row.hrCoverage === null ? MISSING_VALUE : `${formatDecimal(row.hrCoverage * 100, 0)} %`}
              {" · "}temperatur {row.temperatureC === null ? "ukjent" : formatDecimal(row.temperatureC, 1, " °C")}
              {row.id === referenceId ? "" : ` (${row.temperatureDeltaC === null ? "forskjell ukjent" : formatSignedDecimal(row.temperatureDeltaC, 1, " °C")})`}
              {" · "}høydemeter {row.ascentM === null ? "ukjent" : formatDecimal(row.ascentM, 0, " m")}
              {row.id === referenceId ? "" : ` (${row.ascentDeltaM === null ? "forskjell ukjent" : formatSignedDecimal(row.ascentDeltaM, 0, " m")})`}
              {" · "}høydeprofil {row.id === referenceId ? "referanse" : row.altitudeProfileDeltaM === null ? "ukjent" : `${formatDecimal(row.altitudeProfileDeltaM, 0, " m")} gjennomsnittlig avvik`}
              {" · "}pausetid {row.pauseSeconds === null ? MISSING_VALUE : formatDuration(row.pauseSeconds)}
              {" · "}{row.activityType || "ukjent aktivitetstype"}
            </li>
          ))}
        </ul>
        <ul className="mt-2 space-y-1 text-sm text-slate-700">
          {model.quality.warnings.map((warning) => <li key={warning}>{warning}</li>)}
        </ul>
      </section>

      <section className="space-y-2" aria-labelledby="comparison-segment-heading">
        <div className="flex flex-wrap items-center gap-2">
          <h4 id="comparison-segment-heading" className="text-sm font-semibold text-slate-900">
            Segmentanalyse
            <InfoTooltip metric="comparison_segments" />
          </h4>
          <label className="text-sm text-slate-700">
            Aktiv sammenligning
            <select
              className="ml-2 min-h-11 rounded-md border border-slate-300 px-2"
              value={activeComparisonId ?? ""}
              onChange={(event) => setSelectedComparisonId(event.target.value)}
            >
              {comparisonIds.map((id) => (
                <option key={id} value={id}>{activities.find((item) => item.id === id)?.label ?? id}</option>
              ))}
            </select>
          </label>
          <div className="inline-flex rounded-md border border-slate-300" role="group" aria-label="Segmentlengde">
            {SEGMENT_LENGTHS_METERS.map((length) => (
              <button
                key={length}
                type="button"
                className={`min-h-11 px-3 text-sm ${segmentLengthM === length ? "bg-slate-900 text-white" : "bg-white text-slate-800"}`}
                aria-pressed={segmentLengthM === length}
                onClick={() => {
                  setSegmentLengthM(length);
                  setSelectedSegment(null);
                }}
              >
                {length >= 1000 ? `${length / 1000} km` : `${length} m`}
              </button>
            ))}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-[52rem] w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-xs text-slate-600">
                {["Segment", "Referansetid", "Sammenligningstid", "Tidsgevinst", "Akkumulert", "Referansepuls", "Sammenligningspuls", "Pulsforskjell", "Tempoforskjell", "Effektivitet", "Høyde"].map((label) => (
                  <th key={label} className="whitespace-nowrap py-2 pr-3 font-medium">{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {model.segments.map((segment) => (
                <tr
                  key={segment.index}
                  className={`cursor-pointer border-b border-slate-100 ${selectedSegment === segment.index || segmentContains(segment, markerX) ? "bg-slate-100" : ""}`}
                >
                  <td className="whitespace-nowrap py-2 pr-3">
                    <button
                      type="button"
                      className="min-h-11 text-left"
                      aria-pressed={selectedSegment === segment.index}
                      onClick={() => {
                        setSelectedSegment(segment.index);
                        scheduleMarker(segment.startM / 1000, true);
                      }}
                    >
                      {formatDecimal(segment.startM / 1000, 2)}–{formatDecimal(segment.endM / 1000, 2)} km
                      {segment.incomplete ? ` · ufullstendig ${formatDecimal(segment.lengthM, 0)} m` : ""}
                    </button>
                  </td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{formatDuration(segment.referenceTime)}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{formatDuration(segment.comparisonTime)}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{formatSignedClock(segment.timeGain)}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{formatSignedClock(segment.accumulatedGain)}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{segment.referenceHr === null ? MISSING_VALUE : `${Math.round(segment.referenceHr)} bpm`}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{segment.comparisonHr === null ? MISSING_VALUE : `${Math.round(segment.comparisonHr)} bpm`}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{segment.hrDelta === null ? MISSING_VALUE : `${segment.hrDelta > 0 ? "+" : segment.hrDelta < 0 ? "−" : ""}${Math.abs(Math.round(segment.hrDelta))} bpm`}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{formatSignedPacePerKm(segment.paceDelta)}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{segment.efficiencyDeltaPct === null ? MISSING_VALUE : formatDecimal(segment.efficiencyDeltaPct, 1, " %")}</td>
                  <td className="whitespace-nowrap py-2 tabular-nums">{segment.elevationDeltaM === null ? MISSING_VALUE : formatDecimal(segment.elevationDeltaM, 0, " m")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="space-y-2" aria-labelledby="comparison-leaderboard-heading">
        <div className="flex flex-wrap items-center gap-2">
          <h4 id="comparison-leaderboard-heading" className="text-sm font-semibold text-slate-900">
            Resultat
            <InfoTooltip metric="comparison_leaderboard" />
          </h4>
          <div className="inline-flex rounded-md border border-slate-300" role="group" aria-label="Distansemodus">
            <button type="button" className={`min-h-11 px-3 text-sm ${distanceMode === "pairwise" ? "bg-slate-900 text-white" : ""}`} aria-pressed={distanceMode === "pairwise"} onClick={() => setDistanceMode("pairwise")}>Parvis distanse</button>
            <button type="button" className={`min-h-11 px-3 text-sm ${distanceMode === "shared" ? "bg-slate-900 text-white" : ""}`} aria-pressed={distanceMode === "shared"} onClick={() => setDistanceMode("shared")}>Samme felles distanse</button>
          </div>
          <label className="text-sm text-slate-700">
            Sorter
            <select className="ml-2 min-h-11 rounded-md border border-slate-300 px-2" value={sortKey} onChange={(event) => setSortKey(event.target.value as typeof sortKey)}>
              <option value="date">Dato</option>
              <option value="timeGain">Tidsgevinst</option>
              <option value="hrDelta">Pulsforskjell</option>
              <option value="efficiency">Effektivitetsforskjell</option>
            </select>
          </label>
        </div>
        <p className="text-xs text-slate-600">
          {distanceMode === "shared"
            ? "Rangeringen bruker samme felles distanse for alle øktene."
            : "Parvis sammenligning bruker den lengste felles distansen for hvert par."}
          {" "}Markert verdi er den høyeste eller laveste observerte verdien, ikke nødvendigvis den beste fysiologiske prestasjonen.
        </p>
        <div className="overflow-x-auto">
          <table className="min-w-[40rem] w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-xs text-slate-600">
                {["Dato", "Økt", "Felles distanse", "Tid", "Tidsgevinst", "Tempo", "Puls", "Pulsforskjell", "Effektivitet", "Datakvalitet"].map((label) => (
                  <th key={label} className="whitespace-nowrap py-2 pr-3 font-medium">{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {leaderboard.map((row) => (
                <tr key={row.id} className="border-b border-slate-100">
                  <td className="whitespace-nowrap py-2 pr-3">{row.date ? new Date(row.date).toLocaleDateString("nb-NO") : MISSING_VALUE}</td>
                  <td className="whitespace-nowrap py-2 pr-3">{row.label}{row.id === referenceId ? " · Referanse" : ""}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{row.commonDistanceM === null ? MISSING_VALUE : `${formatDecimal(row.commonDistanceM / 1000, 2)} km`}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{formatDuration(row.time)}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{formatSignedClock(row.timeGain)}{row.timeGain === bestGain && row.id !== referenceId ? " · høyeste observerte" : ""}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{row.pace === null ? MISSING_VALUE : `${formatDuration(row.pace)}/km`}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{row.hr === null ? MISSING_VALUE : `${Math.round(row.hr)} bpm`}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{row.hrDelta === null ? MISSING_VALUE : `${row.hrDelta > 0 ? "+" : row.hrDelta < 0 ? "−" : ""}${Math.abs(Math.round(row.hrDelta))} bpm`}{row.hrDelta === bestHr && row.id !== referenceId ? " · laveste observerte" : ""}</td>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{row.efficiencyDeltaPct === null ? MISSING_VALUE : formatDecimal(row.efficiencyDeltaPct, 1, " %")}{row.efficiencyDeltaPct === bestEfficiency && row.id !== referenceId ? " · høyeste observerte" : ""}</td>
                  <td className="whitespace-nowrap py-2 tabular-nums">{row.quality === null ? MISSING_VALUE : `${formatDecimal(row.quality * 100, 0)} %`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function DeltaChart({
  title,
  metric,
  yAxisTitle,
  series,
  axisEnd,
  xRange,
  markerX,
  highlight,
  markers = [],
  bands = false,
  onMarker,
  onRange,
}: {
  title: string;
  metric: string;
  yAxisTitle: string;
  series: Array<{ id: string; name: string; color: string; dash: string; series: ComparisonSeries | null }>;
  axisEnd: number | null;
  xRange: [number, number] | null;
  markerX: number | null;
  highlight: [number, number] | null;
  markers?: Array<{ x: number; y: number; label: string }>;
  bands?: boolean;
  onMarker: (value: number | null, pinned: boolean) => void;
  onRange: (range: [number, number] | null) => void;
}) {
  return (
    <div>
      <h4 className="mb-1 text-sm font-semibold text-slate-900">
        {title}
        <InfoTooltip metric={metric} />
      </h4>
      <ActivityComparisonChart
        title={title}
        yAxisTitle={yAxisTitle}
        axisMode="distance"
        series={series}
        axisEnd={axisEnd}
        xRange={xRange}
        markerX={markerX}
        revision={`delta-${title}`}
        highlightRange={highlight}
        zeroLine
        showDeltaBands={bands}
        markers={markers}
        hoverMode="x unified"
        onMarker={onMarker}
        onRange={onRange}
      />
    </div>
  );
}

function sampleAt(samples: PairDeltaResult["samples"], distanceM: number) {
  if (samples.length === 0) return null;
  let low = 0;
  let high = samples.length - 1;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (samples[mid].distanceM < distanceM) low = mid + 1;
    else high = mid;
  }
  const current = samples[low];
  const previous = samples[low - 1];
  if (!previous) return current;
  return Math.abs(current.distanceM - distanceM) < Math.abs(previous.distanceM - distanceM) ? current : previous;
}

function nearestSample(pair: PairDeltaResult, distanceM: number) {
  return sampleAt(pair.samples, distanceM);
}

function segmentContains(segment: { startM: number; endM: number }, markerKm: number | null): boolean {
  if (markerKm === null) return false;
  const distanceM = markerKm * 1000;
  return distanceM >= segment.startM - 1 && distanceM <= segment.endM + 1;
}

function mean(values: Array<number | null | undefined>): number | null {
  const present = values.filter((value): value is number => value !== null && value !== undefined && Number.isFinite(value));
  if (present.length === 0) return null;
  return present.reduce((sum, value) => sum + value, 0) / present.length;
}

function pairTimeSample(model: { pairs: PairDeltaResult[] }, limit: number | null) {
  if (!model.pairs[0] || limit === null) return null;
  return [...model.pairs[0].samples].reverse().find((item) => item.distanceM <= limit + 1) ?? null;
}
