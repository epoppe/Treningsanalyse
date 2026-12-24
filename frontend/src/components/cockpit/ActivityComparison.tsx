"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { ComparisonAdjustmentCard } from "@/components/adjustments/ComparisonAdjustmentCard";
import { useComparisonAggregates, useComparisonDetailsList } from "@/hooks/useActivityComparison";
import type { Activity } from "@/types";
import type { AsyncLoadState } from "@/utils/metricState";
import {
  MISSING_VALUE,
  buildComparisonSeries,
  buildDistanceSeries,
  comparisonStyle,
  difference,
  distanceLookupPoints,
  formatAxisValue,
  lookupKeyedPoint,
  prepareComparisonPoints,
  sameAxisRange,
  type ComparisonAxisMode,
  type ComparisonSelection,
  type PreparedPoint,
  finiteNumber,
  formatDecimal,
  formatDuration,
  formatPaceSeconds,
  formatSignedDecimal,
  formatSignedDuration,
  formatSignedInteger,
  formatSignedPace,
  sharedAxisEnd,
  speedMpsToKmh,
  type FitRecord,
} from "@/utils/activityComparison";

const ActivityComparisonChart = dynamic(
  () => import("./ActivityComparisonChart").then((module) => module.ActivityComparisonChart),
  {
    ssr: false,
    loading: () => <p className="text-sm text-slate-600" role="status">Laster graf…</p>,
  },
);

const ComparisonDeltaView = dynamic(
  () => import("./comparison/ComparisonDeltaView").then((module) => module.ComparisonDeltaView),
  {
    ssr: false,
    loading: () => <p className="text-sm text-slate-600" role="status">Laster differanser…</p>,
  },
);

const METHOD_NOTE =
  "Forskjeller i fart og puls kan påvirkes av blant annet terreng, temperatur, pauser og intensitet. Øktene sammenlignes her etter forløpt tid.";
const DISTANCE_METHOD_NOTE =
  "Samme tilbakelagte distanse betyr ikke nødvendigvis samme geografiske posisjon. Ulike startpunkter, ruter og GPS-avvik kan påvirke sammenligningen.";
const MANUAL_NOTE =
  "Manuelt valgte økter kan ha ulik rute, intensitet og treningsformål. Forskjellene bør tolkes i lys av dette.";
const DISTANCE_FALLBACK =
  "Distansebasert sammenligning krever registrerte distansemålinger fra referanseøkten og minst én synlig sammenligningsøkt.";

interface ComparedActivity {
  id: string;
  role: string;
  colorIndex: number;
  source: "reference" | ComparisonSelection["source"];
  activity: Activity | null;
  details: FitRecord[];
  detailsState: "loading" | "ready" | "missing" | "error";
  retry?: () => void;
}

function formatDate(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString("nb-NO");
}

function shortDate(activity: Activity | null, fallbackId: string): string {
  return activity?.startTimeLocal ? formatDate(activity.startTimeLocal) : fallbackId;
}

function activityLabel(item: ComparedActivity): string {
  const name = item.activity?.activityName || `Aktivitet ${item.id}`;
  const date = item.activity?.startTimeLocal ? formatDate(item.activity.startTimeLocal) : "ukjent dato";
  return `${date} · ${name}`;
}

function distanceKm(activity: Activity | null): number | null {
  const meters = finiteNumber(activity?.distance);
  return meters === null ? null : meters / 1000;
}

function selectionSafe(items: ComparedActivity[], detailsTokens: Map<string, { details: FitRecord[]; token: number }>): string {
  return items.map((item) => {
    const previous = detailsTokens.get(item.id);
    if (!previous || previous.details !== item.details) {
      detailsTokens.set(item.id, { details: item.details, token: (previous?.token ?? 0) + 1 });
    }
    const token = detailsTokens.get(item.id)?.token ?? 0;
    return `${item.id}:${item.detailsState}:${item.activity?.startTimeLocal ?? ""}:${token}`;
  }).join("|");
}

function metricText(point: PreparedPoint | null, metric: "heart_rate" | "speed" | "pace" | "elapsed" | "distance"): string {
  if (!point) return MISSING_VALUE;
  if (metric === "heart_rate") return point.heartRate === null ? MISSING_VALUE : `${Math.round(point.heartRate)} bpm`;
  if (metric === "speed") return point.speedKmh === null ? MISSING_VALUE : `${formatDecimal(point.speedKmh, 1)} km/t`;
  if (metric === "pace") {
    if (point.speedKmh === null || point.speedKmh <= 0) return MISSING_VALUE;
    return `${formatPaceSeconds(3600 / point.speedKmh)} min/km`;
  }
  if (metric === "elapsed") return formatDuration(point.elapsed);
  return point.distanceM === null ? MISSING_VALUE : `${formatDecimal(point.distanceM / 1000, 2)} km`;
}

function metricValues(activity: Activity | null): Record<string, { text: string; number: number | null }> {
  const distance = distanceKm(activity);
  const duration = finiteNumber(activity?.duration);
  const speed = speedMpsToKmh(finiteNumber(activity?.averageSpeed));
  const pace = finiteNumber(activity?.averagePace);
  const hr = finiteNumber(activity?.averageHR);
  const maxHr = finiteNumber(activity?.maxHR);
  const ascent = finiteNumber(activity?.totalAscent);
  const cadence = finiteNumber(activity?.averageRunningCadenceInStepsPerMinute);
  const aerobic = finiteNumber(activity?.totalTrainingEffect);
  const anaerobic = finiteNumber(activity?.totalAnaerobicTrainingEffect);
  const temperature = finiteNumber(activity?.temperature);
  return {
    Distanse: { text: formatDecimal(distance, 2, " km"), number: distance },
    Varighet: { text: formatDuration(duration), number: duration },
    Gjennomsnittsfart: { text: formatDecimal(speed, 1, " km/t"), number: speed },
    Gjennomsnittstempo: {
      text: pace === null ? MISSING_VALUE : `${formatPaceSeconds(pace)} min/km`,
      number: pace,
    },
    Gjennomsnittspuls: { text: hr === null ? MISSING_VALUE : `${Math.round(hr)} bpm`, number: hr },
    "Maksimal puls": { text: maxHr === null ? MISSING_VALUE : `${Math.round(maxHr)} bpm`, number: maxHr },
    Høydemeter: { text: formatDecimal(ascent, 0, " m"), number: ascent },
    "Gjennomsnittlig stegfrekvens": {
      text: cadence === null ? MISSING_VALUE : `${Math.round(cadence)} spm`,
      number: cadence,
    },
    "Aerob Training Effect": { text: formatDecimal(aerobic, 1), number: aerobic },
    "Anaerob Training Effect": { text: formatDecimal(anaerobic, 1), number: anaerobic },
    "Registrert temperatur": { text: formatDecimal(temperature, 1, " °C"), number: temperature },
  };
}

const METRIC_LABELS = [
  "Distanse",
  "Varighet",
  "Gjennomsnittsfart",
  "Gjennomsnittstempo",
  "Gjennomsnittspuls",
  "Maksimal puls",
  "Høydemeter",
  "Gjennomsnittlig stegfrekvens",
  "Aerob Training Effect",
  "Anaerob Training Effect",
  "Registrert temperatur",
];

function deltaText(label: string, current: number | null, previous: number | null): string {
  const delta = difference(current, previous);
  if (label === "Distanse") return formatSignedDecimal(delta, 2, " km");
  if (label === "Varighet") return formatSignedDuration(delta);
  if (label === "Gjennomsnittsfart") return formatSignedDecimal(delta, 1, " km/t");
  if (label === "Gjennomsnittstempo") return formatSignedPace(delta);
  if (label === "Gjennomsnittspuls" || label === "Maksimal puls") return formatSignedInteger(delta, " bpm");
  if (label === "Høydemeter") return formatSignedDecimal(delta, 0, " m");
  if (label === "Gjennomsnittlig stegfrekvens") return formatSignedInteger(delta, " spm");
  if (label === "Registrert temperatur") return formatSignedDecimal(delta, 1, " °C");
  return formatSignedDecimal(delta, 1);
}

export function ActivityComparison({
  currentActivityId,
  comparisons,
  currentDetails,
  currentDetailsState,
  onRemove,
  onClose,
}: {
  currentActivityId: string;
  comparisons: ComparisonSelection[];
  currentDetails: FitRecord[];
  currentDetailsState: AsyncLoadState;
  onRemove: (activityId: string) => void;
  onClose: () => void;
}) {
  const comparisonIds = comparisons.map((item) => item.activityId);
  const aggregates = useComparisonAggregates(currentActivityId, comparisonIds);
  const detailQueries = useComparisonDetailsList(comparisonIds);
  const [axisMode, setAxisMode] = useState<ComparisonAxisMode>("time");
  const [markerX, setMarkerX] = useState<number | null>(null);
  const [markerPinned, setMarkerPinned] = useState(false);
  const [xRange, setXRange] = useState<[number, number] | null>(null);
  const [hiddenIds, setHiddenIds] = useState<string[]>([]);
  const [referenceId, setReferenceId] = useState(currentActivityId);
  const [valueMode, setValueMode] = useState<"absolute" | "delta">("absolute");
  const markerFrame = useRef<number | null>(null);
  const pendingMarker = useRef<number | null>(null);
  const markerPinnedRef = useRef(false);
  const xRangeRef = useRef<[number, number] | null>(null);
  const preparedCache = useRef(new Map<string, { start: unknown; details: FitRecord[]; points: PreparedPoint[] }>());
  const detailsTokens = useRef(new Map<string, { details: FitRecord[]; token: number }>());
  markerPinnedRef.current = markerPinned;
  xRangeRef.current = xRange;

  const compared: ComparedActivity[] = [
    {
      id: currentActivityId,
      role: "Aktuell økt",
      colorIndex: 0,
      source: "reference",
      activity: aggregates.data?.[currentActivityId] ?? null,
      details: currentDetails,
      detailsState: currentDetailsState === "loading" ? "loading" : currentDetails.length > 0 ? "ready" : currentDetailsState === "error" ? "error" : "missing",
    },
    ...comparisons.map((selection, index) => {
      const query = detailQueries[index];
      const detailsState = query?.isLoading ? "loading" : query?.isError ? "error" : query?.data ? "ready" : query?.isSuccess ? "missing" : "loading";
      return {
        id: selection.activityId,
        role: "Tidligere økt",
        colorIndex: selection.colorIndex,
        source: selection.source,
        activity: aggregates.data?.[selection.activityId] ?? null,
        details: query?.data ?? [],
        detailsState,
        retry: () => {
          void query?.refetch();
        },
      } satisfies ComparedActivity;
    }),
  ];

  const prepared = compared.map((item) => {
    const cached = preparedCache.current.get(item.id);
    if (cached && cached.start === item.activity?.startTimeLocal && cached.details === item.details) {
      return cached.points;
    }
    const points = prepareComparisonPoints(item.details, item.activity?.startTimeLocal);
    preparedCache.current.set(item.id, { start: item.activity?.startTimeLocal, details: item.details, points });
    return points;
  });

  const seriesKey = selectionSafe(compared, detailsTokens.current);
  const timeSeries = useMemo(() => compared.map((item) => ({
    pulse: buildComparisonSeries(item.details, item.activity?.startTimeLocal, "heart_rate"),
    speed: buildComparisonSeries(item.details, item.activity?.startTimeLocal, "speed", { convertSpeedToKmh: true }),
  // seriesKey changes when loaded details or activity start times change.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  })), [seriesKey]);
  const distanceSeries = useMemo(() => prepared.map((points) => ({
    pulse: buildDistanceSeries(points, "heart_rate"),
    speed: buildDistanceSeries(points, "speed"),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  })), [seriesKey]);
  const distanceUsable = distanceSeries.map((item) => item.pulse.usable || item.speed.usable);
  const visibleIndexes = compared
    .map((item, index) => (hiddenIds.includes(item.id) ? -1 : index))
    .filter((index) => index >= 0);
  const visibleDistanceCount = visibleIndexes.filter((index) => distanceUsable[index]).length;
  const distanceAvailable = Boolean(distanceUsable[0] && visibleIndexes.some((index) => index > 0 && distanceUsable[index]));
  const activeMode: ComparisonAxisMode = axisMode === "distance" && distanceAvailable && visibleDistanceCount >= 2 ? "distance" : "time";

  const chartKey = `${seriesKey}|${hiddenIds.join(",")}|${activeMode}`;
  const pulseCharts = useMemo(() => compared.map((item, index) => ({
    id: item.id,
    name: activityLabel(item),
    color: comparisonStyle(item.colorIndex).color,
    dash: comparisonStyle(item.colorIndex).dash,
    series: hiddenIds.includes(item.id) || (activeMode === "distance" && !distanceUsable[index])
      ? null
      : activeMode === "distance" ? distanceSeries[index].pulse.series : timeSeries[index].pulse.series,
  // chartKey changes only when series, visibility, or axis changes.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  })), [chartKey]);
  const speedCharts = useMemo(() => compared.map((item, index) => ({
    id: item.id,
    name: activityLabel(item),
    color: comparisonStyle(item.colorIndex).color,
    dash: comparisonStyle(item.colorIndex).dash,
    series: hiddenIds.includes(item.id) || (activeMode === "distance" && !distanceUsable[index])
      ? null
      : activeMode === "distance" ? distanceSeries[index].speed.series : timeSeries[index].speed.series,
  // eslint-disable-next-line react-hooks/exhaustive-deps
  })), [chartKey]);
  const axisEnd = sharedAxisEnd([
    ...pulseCharts.map((item) => item.series),
    ...speedCharts.map((item) => item.series),
  ]);
  const selectionKey = comparisonIds.join(",");

  const scheduleMarker = useCallback((value: number | null, pinned: boolean) => {
    if (value === null) {
      if (markerPinnedRef.current && !pinned) return;
      markerPinnedRef.current = false;
      setMarkerPinned(false);
      setMarkerX(null);
      return;
    }
    if (pinned) {
      markerPinnedRef.current = true;
      setMarkerPinned(true);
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
    const next = range ? [range[0], range[1]] as [number, number] : null;
    if (sameAxisRange(xRangeRef.current, next)) return;
    xRangeRef.current = next;
    setXRange(next);
  }, []);

  useEffect(() => {
    markerPinnedRef.current = false;
    setMarkerX(null);
    setMarkerPinned(false);
    updateRange(null);
  }, [selectionKey, activeMode, updateRange]);

  useEffect(() => {
    const ids = [currentActivityId, ...comparisonIds];
    if (!ids.includes(referenceId)) setReferenceId(currentActivityId);
  }, [comparisonIds, currentActivityId, referenceId]);

  const detailsLoading = currentDetailsState === "loading" || detailQueries.some((query) => query.isLoading);
  useEffect(() => {
    if (axisMode === "distance" && !detailsLoading && !(distanceAvailable && visibleDistanceCount >= 2)) {
      setAxisMode("time");
    }
  }, [axisMode, detailsLoading, distanceAvailable, visibleDistanceCount]);

  const lookupSets = prepared.map((points, index) => (
    activeMode === "distance" ? distanceLookupPoints(points) : points
  ));
  const markerTarget = markerX === null ? null : activeMode === "distance" ? markerX * 1000 : markerX;
  const twoActivities = compared.length === 2;
  const metricRows = METRIC_LABELS.map((label) => ({
    label,
    values: compared.map((item) => metricValues(item.activity)[label]),
  }));

  const omittedDistance = compared.filter((item, index) => activeMode === "distance" && !hiddenIds.includes(item.id) && !distanceUsable[index]);
  const truncatedDistance = compared.filter((item, index) => (
    activeMode === "distance"
    && !hiddenIds.includes(item.id)
    && distanceUsable[index]
    && (distanceSeries[index].pulse.truncated || distanceSeries[index].speed.truncated)
  ));
  const showPulse = pulseCharts.some((item) => item.series);
  const showSpeed = speedCharts.some((item) => item.series);
  const loadingCharts = compared.some((item) => item.detailsState === "loading") || aggregates.isLoading;

  return (
    <section className="mt-4 space-y-4 border-t border-slate-100 pt-4" aria-labelledby="activity-comparison-heading">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 id="activity-comparison-heading" className="text-base font-semibold text-slate-900">
          Sammenlign løpeturer
        </h3>
        <button
          type="button"
          className="min-h-11 rounded-md border border-slate-300 px-3 text-sm font-medium text-slate-800"
          onClick={onClose}
        >
          Fjern alle sammenligninger
        </button>
      </div>

      {aggregates.isLoading ? <p className="text-sm text-slate-600" role="status">Laster sammenligning…</p> : null}
      {aggregates.isError ? (
        <p className="text-sm text-rose-800" role="alert">Kunne ikke hente aktivitetsverdiene for sammenligningen.</p>
      ) : null}

      <ul className="space-y-2">
        {compared.map((item) => {
          const style = comparisonStyle(item.colorIndex);
          return (
            <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2">
              <div className="min-w-0">
                <p className="text-xs font-semibold uppercase tracking-wide" style={{ color: style.color }}>
                  <span aria-hidden="true">{style.marker}</span> {item.role}
                  {item.id === referenceId ? " · Referanse" : ""}
                </p>
                <p className="truncate text-sm font-medium text-slate-900" title={item.activity?.activityName || item.id}>
                  <span>{item.activity?.activityName || `Aktivitet ${item.id}`}</span>
                  {" · "}
                  {item.activity?.startTimeLocal ? formatDate(item.activity.startTimeLocal) : MISSING_VALUE}
                  {" · "}
                  {formatDecimal(distanceKm(item.activity), 2, " km")}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="flex min-h-11 items-center gap-2 text-sm text-slate-800">
                  <input
                    type="checkbox"
                    checked={!hiddenIds.includes(item.id)}
                    onChange={() => setHiddenIds((current) => (
                      current.includes(item.id) ? current.filter((id) => id !== item.id) : [...current, item.id]
                    ))}
                  />
                  Vis i graf
                </label>
                {item.id !== referenceId ? (
                  <button
                    type="button"
                    className="min-h-11 rounded-md border border-slate-300 px-3 text-sm"
                    onClick={() => setReferenceId(item.id)}
                  >
                    Bruk som referanse
                  </button>
                ) : null}
                {item.source !== "reference" ? (
                  <button
                    type="button"
                    className="min-h-11 min-w-11 rounded-md border border-slate-300 px-3 text-sm"
                    aria-label={`Fjern ${item.activity?.activityName || item.id}`}
                    onClick={() => onRemove(item.id)}
                  >
                    ×
                  </button>
                ) : null}
              </div>
              {item.detailsState === "error" ? (
                <p className="w-full text-sm text-rose-800" role="alert">
                  Kunne ikke hente FIT-data for {item.activity?.activityName || item.id}.
                  <button type="button" className="ml-2 underline" onClick={item.retry}>Prøv igjen</button>
                </p>
              ) : null}
              {item.detailsState === "missing" ? (
                <p className="w-full text-sm text-amber-800">
                  FIT-data mangler for {item.activity?.activityName || `aktivitet ${item.id}`}. Tabellen viser lagrede aktivitetsverdier når de finnes.
                </p>
              ) : null}
            </li>
          );
        })}
      </ul>

      {hiddenIds.length > 0 ? (
        <button type="button" className="min-h-11 rounded-md border border-slate-300 px-3 text-sm" onClick={() => setHiddenIds([])}>
          Vis alle aktiviteter
        </button>
      ) : null}

      <div className="overflow-x-auto">
        <table className="min-w-[36rem] w-full text-left text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-xs text-slate-600">
              <th className="sticky left-0 z-10 whitespace-nowrap bg-white py-2 pr-3 font-medium">Måleparameter</th>
              {compared.map((item) => (
                <th
                  key={item.id}
                  className="whitespace-nowrap py-2 pr-3 font-medium"
                  style={{ color: comparisonStyle(item.colorIndex).color }}
                  title={item.activity?.activityName || item.id}
                >
                  {twoActivities ? (item.source === "reference" ? "Aktuell økt" : "Tidligere økt") : shortDate(item.activity, item.id)}
                </th>
              ))}
              {twoActivities ? (
                <th className="whitespace-nowrap py-2 font-medium">
                  Forskjell
                  <InfoTooltip metric="comparison_difference" />
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {metricRows.map((row) => (
              <tr key={row.label} className="border-b border-slate-100">
                <th className="sticky left-0 z-10 whitespace-nowrap bg-white py-2 pr-3 font-normal text-slate-700">{row.label}</th>
                {row.values.map((value, index) => (
                  <td key={compared[index].id} className="whitespace-nowrap py-2 pr-3 tabular-nums">{value.text}</td>
                ))}
                {twoActivities ? (
                  <td className="whitespace-nowrap py-2 tabular-nums">{deltaText(row.label, row.values[0].number, row.values[1].number)}</td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="text-xs text-slate-600">{activeMode === "distance" ? DISTANCE_METHOD_NOTE : METHOD_NOTE}</p>
      {comparisons.some((item) => item.source === "manual") ? <p className="text-xs text-slate-600">{MANUAL_NOTE}</p> : null}

      <div className="inline-flex rounded-md border border-slate-300" role="group" aria-label="Verdivisning">
        <button
          type="button"
          className={`min-h-11 px-3 text-sm ${valueMode === "absolute" ? "bg-slate-900 text-white" : "bg-white text-slate-800"}`}
          aria-pressed={valueMode === "absolute"}
          onClick={() => setValueMode("absolute")}
        >
          Absolutte verdier
        </button>
        <button
          type="button"
          className={`min-h-11 px-3 text-sm ${valueMode === "delta" ? "bg-slate-900 text-white" : "bg-white text-slate-800"}`}
          aria-pressed={valueMode === "delta"}
          onClick={() => setValueMode("delta")}
        >
          Differanser
        </button>
        <a
          className="inline-flex min-h-11 items-center rounded-md border border-slate-300 px-3 text-sm font-medium text-slate-800"
          href={`/avspilling/${referenceId}?with=${compared.map((item) => item.id).filter((id) => id !== referenceId).join(",")}`}
        >
          Spill av løpetur
        </a>
      </div>
      <ComparisonAdjustmentCard activityIds={compared.map((item) => item.id)} />

      {valueMode === "delta" ? (
        <ComparisonDeltaView
          activities={compared.map((item, index) => ({
            id: item.id,
            label: activityLabel(item),
            points: prepared[index],
            distanceM: finiteNumber(item.activity?.distance),
            temperatureC: finiteNumber(item.activity?.temperature),
            ascentM: finiteNumber(item.activity?.totalAscent),
            activityType: item.activity?.activityType?.typeKey ?? null,
            date: item.activity?.startTimeLocal ?? null,
            decouplingPercent: finiteNumber(item.activity?.decouplingPercent),
          }))}
          referenceId={referenceId}
          colorById={Object.fromEntries(compared.map((item) => [item.id, item.colorIndex]))}
          hiddenIds={hiddenIds}
          onReferenceChange={setReferenceId}
        />
      ) : null}

      {valueMode === "absolute" ? (
      <>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium text-slate-800">Sammenlign etter</span>
        <div className="inline-flex rounded-md border border-slate-300" role="group" aria-label="Sammenlign etter">
          <button
            type="button"
            className={`min-h-11 px-3 text-sm ${activeMode === "time" ? "bg-slate-900 text-white" : "bg-white text-slate-800"}`}
            aria-pressed={activeMode === "time"}
            onClick={() => setAxisMode("time")}
          >
            Tid
          </button>
          <button
            type="button"
            className={`min-h-11 px-3 text-sm ${activeMode === "distance" ? "bg-slate-900 text-white" : "bg-white text-slate-800"}`}
            aria-pressed={activeMode === "distance"}
            disabled={!distanceAvailable}
            onClick={() => setAxisMode("distance")}
          >
            Distanse
          </button>
        </div>
        <InfoTooltip metric={activeMode === "time" ? "comparison_by_time" : "comparison_by_distance"} />
        <InfoTooltip metric="comparison_synced_marker" />
        <button
          type="button"
          className="min-h-11 rounded-md border border-slate-300 px-3 text-sm font-medium text-slate-800"
          onClick={() => updateRange(null)}
        >
          Nullstill zoom
        </button>
      </div>
      {!distanceAvailable && compared.every((item) => item.detailsState !== "loading") ? (
        <p className="text-sm text-slate-600">{DISTANCE_FALLBACK}</p>
      ) : null}
      {omittedDistance.map((item) => (
        <p key={item.id} className="text-sm text-slate-600">
          Økten {item.activity?.startTimeLocal ? formatDate(item.activity.startTimeLocal) : item.id} mangler tilstrekkelige distansemålinger og vises bare i tidsmodus.
        </p>
      ))}
      {truncatedDistance.map((item) => (
        <p key={`truncated-${item.id}`} className="text-sm text-slate-600">
          Økten {item.activity?.startTimeLocal ? formatDate(item.activity.startTimeLocal) : item.id} har et større brudd i distanseserien. Målinger etter bruddet er utelatt fra distansesammenligningen.
        </p>
      ))}

      <div className="overflow-x-auto rounded-lg border border-slate-200 px-3 py-2 text-sm" data-testid="comparison-marker-readout">
        <p className="font-medium text-slate-900">
          {activeMode === "distance" ? "Distanse" : "Forløpt tid"}: {markerX === null ? MISSING_VALUE : formatAxisValue(activeMode, markerX)}
        </p>
        <table className="mt-2 w-full text-left text-xs">
          <thead>
            <tr className="text-slate-500">
              <th className="sticky left-0 bg-white py-1 font-medium"> </th>
              {compared.map((item) => (
                hiddenIds.includes(item.id) ? null : (
                  <th key={item.id} className="py-1 pr-2 font-medium" style={{ color: comparisonStyle(item.colorIndex).color }}>
                    {shortDate(item.activity, item.id)}
                  </th>
                )
              ))}
            </tr>
          </thead>
          <tbody>
            {(activeMode === "distance"
              ? [["Puls", "heart_rate"], ["Fart", "speed"], ["Tempo", "pace"], ["Forløpt tid", "elapsed"]]
              : [["Registrert distanse", "distance"], ["Puls", "heart_rate"], ["Fart", "speed"], ["Tempo", "pace"]]
            ).map(([label, metric]) => (
              <tr key={label}>
                <th className="sticky left-0 bg-white py-1 pr-2 font-normal text-slate-700">{label}</th>
                {compared.map((item, index) => (
                  hiddenIds.includes(item.id) ? null : (
                    <td key={item.id} className="py-1 pr-2 tabular-nums">
                      {metricText(
                        markerTarget === null ? null : lookupKeyedPoint(lookupSets[index], activeMode, markerTarget),
                        metric as "heart_rate" | "speed" | "pace" | "elapsed" | "distance",
                      )}
                    </td>
                  )
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {loadingCharts ? <p className="text-sm text-slate-600" role="status">Laster tidsserier…</p> : null}

      {showPulse ? (
        <div>
          <h4 className="mb-1 text-sm font-semibold text-slate-900">
            {activeMode === "distance" ? "Puls etter distanse" : "Puls over tid"}
            <InfoTooltip metric="comparison_heart_rate" />
          </h4>
          <ActivityComparisonChart
            title="Puls over tid"
            yAxisTitle="Puls (bpm)"
            axisMode={activeMode}
            series={pulseCharts}
            axisEnd={axisEnd}
            xRange={xRange}
            markerX={markerX}
            revision={`${selectionKey}-${activeMode}`}
            onMarker={scheduleMarker}
            onRange={updateRange}
          />
        </div>
      ) : null}

      {showSpeed ? (
        <div>
          <h4 className="mb-1 text-sm font-semibold text-slate-900">
            {activeMode === "distance" ? "Fart etter distanse" : "Fart over tid"}
            <InfoTooltip metric="comparison_speed" />
          </h4>
          <ActivityComparisonChart
            title="Fart over tid"
            yAxisTitle="Fart (km/t)"
            axisMode={activeMode}
            series={speedCharts}
            axisEnd={axisEnd}
            xRange={xRange}
            markerX={markerX}
            revision={`${selectionKey}-${activeMode}`}
            onMarker={scheduleMarker}
            onRange={updateRange}
          />
        </div>
      ) : null}
      </>
      ) : null}
    </section>
  );
}
