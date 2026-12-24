"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { useComparisonAggregates, useComparisonDetails } from "@/hooks/useActivityComparison";
import type { Activity } from "@/types";
import type { AsyncLoadState } from "@/utils/metricState";
import {
  CURRENT_COLOR,
  MISSING_VALUE,
  PREVIOUS_COLOR,
  buildComparisonSeries,
  buildDistanceSeries,
  difference,
  distanceLookupPoints,
  formatAxisValue,
  lookupKeyedPoint,
  prepareComparisonPoints,
  sameAxisRange,
  type ComparisonAxisMode,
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

const METHOD_NOTE =
  "Forskjeller i fart og puls kan påvirkes av blant annet terreng, temperatur, pauser og intensitet. Øktene sammenlignes her etter forløpt tid.";
const DISTANCE_METHOD_NOTE =
  "Samme tilbakelagte distanse betyr ikke nødvendigvis samme geografiske posisjon. Ulike startpunkter, ruter og GPS-avvik kan påvirke sammenligningen.";
const DISTANCE_UNAVAILABLE =
  "Distansebasert sammenligning krever registrerte distansemålinger fra begge økter.";

function activityLabel(activity: Activity | null, fallbackId: string): string {
  const name = activity?.activityName || `Aktivitet ${fallbackId}`;
  const date = activity?.startTimeLocal ? formatDate(activity.startTimeLocal) : "ukjent dato";
  return `${date} · ${name}`;
}

function formatDate(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString("nb-NO");
}

function distanceKm(activity: Activity | null): number | null {
  const meters = finiteNumber(activity?.distance);
  return meters === null ? null : meters / 1000;
}

function paceSeconds(activity: Activity | null): number | null {
  return finiteNumber(activity?.averagePace);
}

function speedKmh(activity: Activity | null): number | null {
  return speedMpsToKmh(finiteNumber(activity?.averageSpeed));
}

interface TableRow {
  label: string;
  current: string;
  previous: string;
  delta: string;
}

function buildRows(current: Activity | null, previous: Activity | null): TableRow[] {
  const currentDistance = distanceKm(current);
  const previousDistance = distanceKm(previous);
  const currentDuration = finiteNumber(current?.duration);
  const previousDuration = finiteNumber(previous?.duration);
  const currentSpeed = speedKmh(current);
  const previousSpeed = speedKmh(previous);
  const currentPace = paceSeconds(current);
  const previousPace = paceSeconds(previous);
  const currentHr = finiteNumber(current?.averageHR);
  const previousHr = finiteNumber(previous?.averageHR);
  const currentMaxHr = finiteNumber(current?.maxHR);
  const previousMaxHr = finiteNumber(previous?.maxHR);
  const currentAscent = finiteNumber(current?.totalAscent);
  const previousAscent = finiteNumber(previous?.totalAscent);
  const currentCadence = finiteNumber(current?.averageRunningCadenceInStepsPerMinute);
  const previousCadence = finiteNumber(previous?.averageRunningCadenceInStepsPerMinute);
  const currentAerobic = finiteNumber(current?.totalTrainingEffect);
  const previousAerobic = finiteNumber(previous?.totalTrainingEffect);
  const currentAnaerobic = finiteNumber(current?.totalAnaerobicTrainingEffect);
  const previousAnaerobic = finiteNumber(previous?.totalAnaerobicTrainingEffect);
  const currentTemp = finiteNumber(current?.temperature);
  const previousTemp = finiteNumber(previous?.temperature);

  return [
    {
      label: "Distanse",
      current: formatDecimal(currentDistance, 2, " km"),
      previous: formatDecimal(previousDistance, 2, " km"),
      delta: formatSignedDecimal(difference(currentDistance, previousDistance), 2, " km"),
    },
    {
      label: "Varighet",
      current: formatDuration(currentDuration),
      previous: formatDuration(previousDuration),
      delta: formatSignedDuration(difference(currentDuration, previousDuration)),
    },
    {
      label: "Gjennomsnittsfart",
      current: formatDecimal(currentSpeed, 1, " km/t"),
      previous: formatDecimal(previousSpeed, 1, " km/t"),
      delta: formatSignedDecimal(difference(currentSpeed, previousSpeed), 1, " km/t"),
    },
    {
      label: "Gjennomsnittstempo",
      current: currentPace === null ? MISSING_VALUE : `${formatPaceSeconds(currentPace)} min/km`,
      previous: previousPace === null ? MISSING_VALUE : `${formatPaceSeconds(previousPace)} min/km`,
      delta: formatSignedPace(difference(currentPace, previousPace)),
    },
    {
      label: "Gjennomsnittspuls",
      current: currentHr === null ? MISSING_VALUE : `${Math.round(currentHr)} bpm`,
      previous: previousHr === null ? MISSING_VALUE : `${Math.round(previousHr)} bpm`,
      delta: formatSignedInteger(difference(currentHr, previousHr), " bpm"),
    },
    {
      label: "Maksimal puls",
      current: currentMaxHr === null ? MISSING_VALUE : `${Math.round(currentMaxHr)} bpm`,
      previous: previousMaxHr === null ? MISSING_VALUE : `${Math.round(previousMaxHr)} bpm`,
      delta: formatSignedInteger(difference(currentMaxHr, previousMaxHr), " bpm"),
    },
    {
      label: "Høydemeter",
      current: formatDecimal(currentAscent, 0, " m"),
      previous: formatDecimal(previousAscent, 0, " m"),
      delta: formatSignedDecimal(difference(currentAscent, previousAscent), 0, " m"),
    },
    {
      label: "Gjennomsnittlig stegfrekvens",
      current: currentCadence === null ? MISSING_VALUE : `${Math.round(currentCadence)} spm`,
      previous: previousCadence === null ? MISSING_VALUE : `${Math.round(previousCadence)} spm`,
      delta: formatSignedInteger(difference(currentCadence, previousCadence), " spm"),
    },
    {
      label: "Aerob Training Effect",
      current: formatDecimal(currentAerobic, 1),
      previous: formatDecimal(previousAerobic, 1),
      delta: formatSignedDecimal(difference(currentAerobic, previousAerobic), 1),
    },
    {
      label: "Anaerob Training Effect",
      current: formatDecimal(currentAnaerobic, 1),
      previous: formatDecimal(previousAnaerobic, 1),
      delta: formatSignedDecimal(difference(currentAnaerobic, previousAnaerobic), 1),
    },
    {
      label: "Registrert temperatur",
      current: formatDecimal(currentTemp, 1, " °C"),
      previous: formatDecimal(previousTemp, 1, " °C"),
      delta: formatSignedDecimal(difference(currentTemp, previousTemp), 1, " °C"),
    },
  ];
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

function MarkerReadout({
  mode,
  markerX,
  currentLookup,
  previousLookup,
}: {
  mode: ComparisonAxisMode;
  markerX: number | null;
  currentLookup: PreparedPoint[];
  previousLookup: PreparedPoint[];
}) {
  const target = markerX === null ? null : mode === "distance" ? markerX * 1000 : markerX;
  const current = target === null ? null : lookupKeyedPoint(currentLookup, mode, target);
  const previous = target === null ? null : lookupKeyedPoint(previousLookup, mode, target);
  const rows = mode === "distance"
    ? [
        ["Puls", metricText(current, "heart_rate"), metricText(previous, "heart_rate")],
        ["Fart", metricText(current, "speed"), metricText(previous, "speed")],
        ["Tempo", metricText(current, "pace"), metricText(previous, "pace")],
        ["Forløpt tid", metricText(current, "elapsed"), metricText(previous, "elapsed")],
      ]
    : [
        ["Registrert distanse", metricText(current, "distance"), metricText(previous, "distance")],
        ["Puls", metricText(current, "heart_rate"), metricText(previous, "heart_rate")],
        ["Fart", metricText(current, "speed"), metricText(previous, "speed")],
        ["Tempo", metricText(current, "pace"), metricText(previous, "pace")],
      ];

  return (
    <div className="rounded-lg border border-slate-200 px-3 py-2 text-sm" data-testid="comparison-marker-readout">
      <p className="font-medium text-slate-900">
        {mode === "distance" ? "Distanse" : "Forløpt tid"}: {markerX === null ? MISSING_VALUE : formatAxisValue(mode, markerX)}
      </p>
      <table className="mt-2 w-full text-left text-xs">
        <thead>
          <tr className="text-slate-500">
            <th className="py-1 font-medium"> </th>
            <th className="py-1 font-medium" style={{ color: CURRENT_COLOR }}>Aktuell</th>
            <th className="py-1 font-medium" style={{ color: PREVIOUS_COLOR }}>Tidligere</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row[0]}>
              <th className="py-1 pr-2 font-normal text-slate-700">{row[0]}</th>
              <td className="py-1 pr-2 tabular-nums">{row[1]}</td>
              <td className="py-1 tabular-nums">{row[2]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Identity({
  role,
  color,
  marker,
  activity,
  fallbackId,
}: {
  role: string;
  color: string;
  marker: string;
  activity: Activity | null;
  fallbackId: string;
}) {
  return (
    <div className="min-w-0 rounded-lg border border-slate-200 px-3 py-2">
      <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide" style={{ color }}>
        <span aria-hidden="true">{marker}</span>
        {role}
      </p>
      <p className="mt-1 truncate text-sm font-medium text-slate-900">
        {activity?.activityName || `Aktivitet ${fallbackId}`}
      </p>
      <p className="text-xs text-slate-600">
        {activity?.startTimeLocal ? formatDate(activity.startTimeLocal) : MISSING_VALUE}
        {" · "}
        {formatDecimal(distanceKm(activity), 2, " km")}
        {" · "}
        {formatDuration(finiteNumber(activity?.duration))}
      </p>
    </div>
  );
}

export function ActivityComparison({
  currentActivityId,
  comparisonActivityId,
  currentDetails,
  currentDetailsState,
  onClose,
}: {
  currentActivityId: string;
  comparisonActivityId: string;
  currentDetails: FitRecord[];
  currentDetailsState: AsyncLoadState;
  onClose: () => void;
}) {
  const aggregates = useComparisonAggregates(currentActivityId, comparisonActivityId);
  const previousDetails = useComparisonDetails(comparisonActivityId);

  const current = aggregates.data?.current ?? null;
  const previous = aggregates.data?.previous ?? null;
  const rows = useMemo(() => buildRows(current, previous), [current, previous]);

  const [axisMode, setAxisMode] = useState<ComparisonAxisMode>("time");
  const [markerX, setMarkerX] = useState<number | null>(null);
  const [markerPinned, setMarkerPinned] = useState(false);
  const [xRange, setXRange] = useState<[number, number] | null>(null);
  const markerFrame = useRef<number | null>(null);
  const pendingMarker = useRef<number | null>(null);
  const markerPinnedRef = useRef(false);
  const xRangeRef = useRef<[number, number] | null>(null);
  markerPinnedRef.current = markerPinned;
  xRangeRef.current = xRange;

  const currentPoints = useMemo(
    () => prepareComparisonPoints(currentDetails, current?.startTimeLocal),
    [currentDetails, current?.startTimeLocal],
  );
  const previousPoints = useMemo(
    () => prepareComparisonPoints(previousDetails.data ?? [], previous?.startTimeLocal),
    [previousDetails.data, previous?.startTimeLocal],
  );

  const currentPulseTime = useMemo(
    () => buildComparisonSeries(currentDetails, current?.startTimeLocal, "heart_rate"),
    [currentDetails, current?.startTimeLocal],
  );
  const previousPulseTime = useMemo(
    () => buildComparisonSeries(previousDetails.data ?? [], previous?.startTimeLocal, "heart_rate"),
    [previousDetails.data, previous?.startTimeLocal],
  );
  const currentSpeedTime = useMemo(
    () => buildComparisonSeries(currentDetails, current?.startTimeLocal, "speed", { convertSpeedToKmh: true }),
    [currentDetails, current?.startTimeLocal],
  );
  const previousSpeedTime = useMemo(
    () => buildComparisonSeries(previousDetails.data ?? [], previous?.startTimeLocal, "speed", { convertSpeedToKmh: true }),
    [previousDetails.data, previous?.startTimeLocal],
  );
  const currentPulseDistance = useMemo(() => buildDistanceSeries(currentPoints, "heart_rate"), [currentPoints]);
  const previousPulseDistance = useMemo(() => buildDistanceSeries(previousPoints, "heart_rate"), [previousPoints]);
  const currentSpeedDistance = useMemo(() => buildDistanceSeries(currentPoints, "speed"), [currentPoints]);
  const previousSpeedDistance = useMemo(() => buildDistanceSeries(previousPoints, "speed"), [previousPoints]);
  const currentDistanceLookup = useMemo(() => distanceLookupPoints(currentPoints), [currentPoints]);
  const previousDistanceLookup = useMemo(() => distanceLookupPoints(previousPoints), [previousPoints]);

  const distanceAvailable = currentPulseDistance.usable || currentSpeedDistance.usable
    ? (previousPulseDistance.usable || previousSpeedDistance.usable)
    : false;
  const activeMode: ComparisonAxisMode = axisMode === "distance" && distanceAvailable ? "distance" : "time";
  const currentLookup = activeMode === "distance" ? currentDistanceLookup : currentPoints;
  const previousLookup = activeMode === "distance" ? previousDistanceLookup : previousPoints;

  const currentPulse = activeMode === "distance" ? currentPulseDistance : currentPulseTime;
  const previousPulse = activeMode === "distance" ? previousPulseDistance : previousPulseTime;
  const currentSpeed = activeMode === "distance" ? currentSpeedDistance : currentSpeedTime;
  const previousSpeed = activeMode === "distance" ? previousSpeedDistance : previousSpeedTime;

  const currentName = activityLabel(current, currentActivityId);
  const previousName = activityLabel(previous, comparisonActivityId);
  const axisEnd = sharedAxisEnd([
    currentPulse.series,
    previousPulse.series,
    currentSpeed.series,
    previousSpeed.series,
  ]);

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
    if (sameAxisRange(xRangeRef.current, range)) return;
    xRangeRef.current = range;
    setXRange(range);
  }, []);

  useEffect(() => {
    markerPinnedRef.current = false;
    setMarkerX(null);
    setMarkerPinned(false);
    updateRange(null);
  }, [comparisonActivityId, activeMode, updateRange]);

  useEffect(() => {
    if (axisMode === "distance" && !distanceAvailable && previousDetails.isSuccess) {
      setAxisMode("time");
    }
  }, [axisMode, distanceAvailable, previousDetails.isSuccess]);

  const messages: string[] = [];
  if (currentDetailsState === "missing" || currentDetailsState === "error" || currentDetails.length === 0) {
    messages.push("FIT-data mangler for den aktuelle økten. Tabellen viser lagrede aktivitetsverdier når de finnes.");
  }
  if (previousDetails.isSuccess && previousDetails.data === null) {
    messages.push("FIT-data mangler for den tidligere økten. Tabellen viser lagrede aktivitetsverdier når de finnes.");
  }
  if (previousDetails.isError) {
    messages.push("Kunne ikke hente FIT-data for den tidligere økten.");
  }
  if (aggregates.isSuccess && (currentPulseTime.missingStart || previousPulseTime.missingStart)) {
    messages.push("Aktivitetsstart mangler, så tidsseriene kan ikke plasseres på forløpt tid.");
  }
  if (currentDetails.length > 0 && currentPulseTime.missingValues) {
    messages.push("Puls mangler for den aktuelle økten.");
  }
  if (previousDetails.data && previousPulseTime.missingValues) {
    messages.push("Puls mangler for den tidligere økten.");
  }
  if (currentDetails.length > 0 && currentSpeedTime.missingValues) {
    messages.push("Fart mangler for den aktuelle økten.");
  }
  if (previousDetails.data && previousSpeedTime.missingValues) {
    messages.push("Fart mangler for den tidligere økten.");
  }
  if (currentPulseTime.missingTimestamps || previousPulseTime.missingTimestamps || currentSpeedTime.missingTimestamps || previousSpeedTime.missingTimestamps) {
    messages.push("Noen målinger mangler gyldig tidsstempel og er utelatt.");
  }
  if (currentPulseDistance.truncated || previousPulseDistance.truncated || currentSpeedDistance.truncated || previousSpeedDistance.truncated) {
    messages.push("En distanseserie har et større brudd. Målinger etter bruddet er utelatt fra distansesammenligningen.");
  }

  const showPulse = Boolean(currentPulse.series || previousPulse.series);
  const showSpeed = Boolean(currentSpeed.series || previousSpeed.series);
  const loadingCharts = currentDetailsState === "loading" || previousDetails.isLoading || aggregates.isLoading;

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
          Avslutt sammenligning
        </button>
      </div>

      {aggregates.isLoading ? (
        <p className="text-sm text-slate-600" role="status">Laster sammenligning…</p>
      ) : null}
      {aggregates.isError ? (
        <p className="text-sm text-rose-800" role="alert">Kunne ikke hente aktivitetsverdiene for sammenligningen.</p>
      ) : null}

      <div className="grid gap-2 sm:grid-cols-2">
        <Identity role="Aktuell økt" color={CURRENT_COLOR} marker="━" activity={current} fallbackId={currentActivityId} />
        <Identity role="Tidligere økt" color={PREVIOUS_COLOR} marker="┅" activity={previous} fallbackId={comparisonActivityId} />
      </div>

      <div className="overflow-x-auto">
        <table className="min-w-[36rem] w-full text-left text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-xs text-slate-600">
              <th className="py-2 pr-3 font-medium">Måleparameter</th>
              <th className="py-2 pr-3 font-medium" style={{ color: CURRENT_COLOR }}>Aktuell økt</th>
              <th className="py-2 pr-3 font-medium" style={{ color: PREVIOUS_COLOR }}>Tidligere økt</th>
              <th className="py-2 font-medium">
                Forskjell
                <InfoTooltip metric="comparison_difference" />
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.label} className="border-b border-slate-100">
                <th className="py-2 pr-3 font-normal text-slate-700">{row.label}</th>
                <td className="py-2 pr-3 tabular-nums">{row.current}</td>
                <td className="py-2 pr-3 tabular-nums">{row.previous}</td>
                <td className="py-2 tabular-nums">{row.delta}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="text-xs text-slate-600">{activeMode === "distance" ? DISTANCE_METHOD_NOTE : METHOD_NOTE}</p>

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
      {!distanceAvailable && previousDetails.isSuccess && currentDetailsState !== "loading" ? (
        <p className="text-sm text-slate-600">{DISTANCE_UNAVAILABLE}</p>
      ) : null}
      <MarkerReadout
        mode={activeMode}
        markerX={markerX}
        currentLookup={currentLookup}
        previousLookup={previousLookup}
      />

      {messages.length > 0 ? (
        <ul className="space-y-1 text-sm text-amber-800">
          {messages.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      ) : null}

      {loadingCharts ? (
        <p className="text-sm text-slate-600" role="status">Laster tidsserier…</p>
      ) : null}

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
            currentName={currentName}
            previousName={previousName}
            current={currentPulse.series}
            previous={previousPulse.series}
            axisEnd={axisEnd}
            xRange={xRange}
            markerX={markerX}
            revision={`${comparisonActivityId}-${activeMode}`}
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
            currentName={currentName}
            previousName={previousName}
            current={currentSpeed.series}
            previous={previousSpeed.series}
            axisEnd={axisEnd}
            xRange={xRange}
            markerX={markerX}
            revision={`${comparisonActivityId}-${activeMode}`}
            onMarker={scheduleMarker}
            onRange={updateRange}
          />
        </div>
      ) : null}
    </section>
  );
}
