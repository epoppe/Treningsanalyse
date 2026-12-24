"use client";

import { useMemo } from "react";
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
  difference,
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

  const currentPulse = useMemo(
    () => buildComparisonSeries(currentDetails, current?.startTimeLocal, "heart_rate"),
    [currentDetails, current?.startTimeLocal],
  );
  const previousPulse = useMemo(
    () => buildComparisonSeries(previousDetails.data ?? [], previous?.startTimeLocal, "heart_rate"),
    [previousDetails.data, previous?.startTimeLocal],
  );
  const currentSpeed = useMemo(
    () => buildComparisonSeries(currentDetails, current?.startTimeLocal, "speed", { convertSpeedToKmh: true }),
    [currentDetails, current?.startTimeLocal],
  );
  const previousSpeed = useMemo(
    () => buildComparisonSeries(previousDetails.data ?? [], previous?.startTimeLocal, "speed", { convertSpeedToKmh: true }),
    [previousDetails.data, previous?.startTimeLocal],
  );

  const currentName = activityLabel(current, currentActivityId);
  const previousName = activityLabel(previous, comparisonActivityId);
  const pulseEnd = sharedAxisEnd([currentPulse.series, previousPulse.series]);
  const speedEnd = sharedAxisEnd([currentSpeed.series, previousSpeed.series]);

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
  if (aggregates.isSuccess && (currentPulse.missingStart || previousPulse.missingStart)) {
    messages.push("Aktivitetsstart mangler, så tidsseriene kan ikke plasseres på forløpt tid.");
  }
  if (currentDetails.length > 0 && currentPulse.missingValues) {
    messages.push("Puls mangler for den aktuelle økten.");
  }
  if (previousDetails.data && previousPulse.missingValues) {
    messages.push("Puls mangler for den tidligere økten.");
  }
  if (currentDetails.length > 0 && currentSpeed.missingValues) {
    messages.push("Fart mangler for den aktuelle økten.");
  }
  if (previousDetails.data && previousSpeed.missingValues) {
    messages.push("Fart mangler for den tidligere økten.");
  }
  if (currentPulse.missingTimestamps || previousPulse.missingTimestamps || currentSpeed.missingTimestamps || previousSpeed.missingTimestamps) {
    messages.push("Noen målinger mangler gyldig tidsstempel og er utelatt.");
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

      <p className="text-xs text-slate-600">{METHOD_NOTE}</p>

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
            Puls over tid
            <InfoTooltip metric="comparison_heart_rate" />
          </h4>
          <ActivityComparisonChart
            title="Puls over tid"
            yAxisTitle="Puls (bpm)"
            currentName={currentName}
            previousName={previousName}
            current={currentPulse.series}
            previous={previousPulse.series}
            axisEnd={pulseEnd}
          />
        </div>
      ) : null}

      {showSpeed ? (
        <div>
          <h4 className="mb-1 text-sm font-semibold text-slate-900">
            Fart over tid
            <InfoTooltip metric="comparison_speed" />
          </h4>
          <ActivityComparisonChart
            title="Fart over tid"
            yAxisTitle="Fart (km/t)"
            currentName={currentName}
            previousName={previousName}
            current={currentSpeed.series}
            previous={previousSpeed.series}
            axisEnd={speedEnd}
          />
        </div>
      ) : null}
    </section>
  );
}
