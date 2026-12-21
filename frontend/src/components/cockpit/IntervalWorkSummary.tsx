"use client";

import { useState } from "react";
import { formatPace, paceSecondsFromKmh } from "@/components/analysis/SegmentSpeedAtHr";
import { formatDuration } from "@/components/cockpit/ThresholdTimeSection";
import { SESSION_SOURCE_LABELS } from "@/types/sessionClassification";
import type { IntervalWorkBout, IntervalWorkSummary as IntervalWorkSummaryPayload } from "@/types/sessionClassification";

const INTENSITY_LABELS: Record<string, string> = {
  HIGH_INTENSITY: "Høy intensitet",
  THRESHOLD_LIKE: "Terskelliknende",
  BELOW_THRESHOLD: "Under terskel",
  AMBIGUOUS: "Tvetydig",
  UNKNOWN: "Ikke tilgjengelig",
};

function nb(value: number, digits = 1): string {
  return new Intl.NumberFormat("nb-NO", {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  }).format(value);
}

export function formatClock(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "Ikke tilgjengelig";
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export function speedKmh(speedMps: number | null): number | null {
  if (speedMps === null || !Number.isFinite(speedMps) || speedMps <= 0) return null;
  return speedMps * 3.6;
}

export function paceLabel(speedMps: number | null): string {
  const kmh = speedKmh(speedMps);
  if (kmh === null) return "Ikke tilgjengelig";
  return formatPace(paceSecondsFromKmh(kmh));
}

function boutCountLabel(count: number): string {
  return count === 1 ? "1 arbeidsdrag" : `${count} arbeidsdrag`;
}

function durationText(summary: IntervalWorkSummaryPayload): string {
  if (summary.work_duration_complete && summary.work_duration_seconds !== null) {
    return `${formatDuration(summary.work_duration_seconds)} samlet arbeidstid`;
  }
  if (summary.work_duration_quality === "PARTIAL" && summary.partial_work_duration_seconds !== null) {
    return `Delvis registrert arbeidstid: ${formatDuration(summary.partial_work_duration_seconds)}`;
  }
  if (summary.work_duration_flags.includes("NO_IDENTIFIED_WORK_BOUTS")) {
    return "Ingen identifiserte arbeidsdrag";
  }
  if (summary.work_duration_flags.includes("INSUFFICIENT_INTERVAL_STRUCTURE")) {
    return "Utilstrekkelig intervallstruktur til å oppgi samlet arbeidstid";
  }
  return "Arbeidstiden kan ikke oppgis med tilgjengelig grunnlag";
}

function aboveLt2Text(summary: IntervalWorkSummaryPayload): string | null {
  if (summary.valid_hr_work_bout_count <= 0 || summary.work_bouts_above_lt2 === null) {
    return null;
  }
  return `${summary.work_bouts_above_lt2} av ${summary.valid_hr_work_bout_count} drag over terskelpuls`;
}

function BoutCells({ bout }: { bout: IntervalWorkBout }) {
  const kmh = speedKmh(bout.average_speed_mps);
  return (
    <>
      <td className="px-2 py-1">{bout.work_bout_index}</td>
      <td className="px-2 py-1">{formatClock(bout.duration_seconds)}</td>
      <td className="px-2 py-1">{kmh === null ? "Ikke tilgjengelig" : nb(kmh)}</td>
      <td className="px-2 py-1">{paceLabel(bout.average_speed_mps)}</td>
      <td className="px-2 py-1">
        {bout.average_hr_bpm === null ? "Ikke tilgjengelig" : `${Math.round(bout.average_hr_bpm)}`}
      </td>
      <td className="px-2 py-1">
        {bout.hr_relative_to_lt2_pct === null ? "Ikke tilgjengelig" : `${Math.round(bout.hr_relative_to_lt2_pct)} %`}
      </td>
    </>
  );
}

export function IntervalWorkSummary({ summary }: { summary: IntervalWorkSummaryPayload }) {
  const [open, setOpen] = useState(false);
  const source = summary.interval_structure_source
    ? SESSION_SOURCE_LABELS[summary.interval_structure_source] || summary.interval_structure_source
    : "Ikke tilgjengelig";
  const intensity = summary.interval_intensity_class
    ? INTENSITY_LABELS[summary.interval_intensity_class] || summary.interval_intensity_class
    : "Ikke tilgjengelig";
  const above = aboveLt2Text(summary);
  const showBouts = summary.work_bouts.length > 0;

  return (
    <section aria-labelledby="interval-work-heading" className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-3">
      <h3 id="interval-work-heading" className="text-sm font-semibold text-slate-900">
        Arbeidsdrag og intensitet
      </h3>
      <div className="mt-2 space-y-1 text-sm text-slate-700">
        {summary.valid_work_bout_count > 0 ? <p>{boutCountLabel(summary.valid_work_bout_count)}</p> : null}
        <p>{durationText(summary)}</p>
        {summary.work_duration_quality === "PARTIAL" ? (
          <p>Ett eller flere arbeidsdrag mangler varighet. Manglende drag er ikke fylt inn.</p>
        ) : null}
        {summary.work_duration_complete && summary.mean_work_bout_duration_seconds !== null ? (
          <p>{formatDuration(summary.mean_work_bout_duration_seconds)} gjennomsnittlig drag</p>
        ) : null}
        {summary.valid_work_bout_count > 0 && summary.weighted_mean_work_hr_bpm !== null ? (
          <p>{Math.round(summary.weighted_mean_work_hr_bpm)} bpm gjennomsnittspuls</p>
        ) : null}
        {summary.valid_work_bout_count > 0 && summary.weighted_mean_work_hr_bpm === null ? (
          <p>Gjennomsnittspuls under arbeid er ikke tilgjengelig</p>
        ) : null}
        {above ? <p>{above}</p> : null}
        {summary.valid_work_bout_count > 0 && !above ? (
          <p>Pulsgrunnlag mangler for å telle drag over terskelpuls</p>
        ) : null}
        {summary.valid_work_bout_count > 0 && summary.work_hr_coverage_pct !== null ? (
          <p>{Math.round(summary.work_hr_coverage_pct)} % pulsdekning</p>
        ) : null}
        {summary.valid_work_bout_count > 0 && summary.work_hr_coverage_pct === null ? (
          <p>Pulsdekning er ikke tilgjengelig</p>
        ) : null}
        <p>Intensitetsklassifisering: {intensity}</p>
        <p>Datakilde: {source}</p>
        {summary.high_intensity_work_duration_seconds !== null ? (
          <p>
            Høyintensiv arbeidstid: {formatDuration(summary.high_intensity_work_duration_seconds)}
          </p>
        ) : null}
        <p className="text-xs text-slate-600">
          Arbeidstiden er summen av identifiserte arbeidsdrag, uten oppvarming, pauser og nedjogging.
        </p>
        <p className="text-xs text-slate-600">
          Puls reagerer med forsinkelse. Arbeidstiden kan derfor være lengre enn registrert tid med puls over terskel.
        </p>
        <p className="text-xs text-slate-600">
          Intensiteten er estimert fra tilgjengelige målinger og historisk terskelpuls.
        </p>
        {summary.interval_intensity_class === "HIGH_INTENSITY" ? (
          <p className="text-xs text-slate-600">
            Høy intensitet betyr at arbeidsdragene samlet tilfredsstiller appens kriterier for høyintensiv intervalltrening.
          </p>
        ) : null}
        <p className="text-xs text-slate-600">
          Arbeidstid, tid nær terskelpuls og tid over terskelpuls kan overlappe og skal ikke summeres.
        </p>
      </div>
      {showBouts ? (
        <div className="mt-2">
          <button
            type="button"
            className="text-xs font-medium underline"
            onClick={() => setOpen((value) => !value)}
          >
            {open ? "Skjul arbeidsdrag" : "Vis arbeidsdrag"}
          </button>
          {open ? (
            <div className="mt-2">
              <ul className="space-y-2 sm:hidden">
                {summary.work_bouts.map((bout) => {
                  const kmh = speedKmh(bout.average_speed_mps);
                  return (
                    <li key={bout.work_bout_index} className="rounded-md bg-white px-2 py-2 text-xs text-slate-700">
                      <p>Drag {bout.work_bout_index}</p>
                      <p>Varighet: {formatClock(bout.duration_seconds)}</p>
                      <p>Hastighet: {kmh === null ? "Ikke tilgjengelig" : `${nb(kmh)} km/t`}</p>
                      <p>Tempo: {paceLabel(bout.average_speed_mps) === "Ikke tilgjengelig" ? "Ikke tilgjengelig" : `${paceLabel(bout.average_speed_mps)} min/km`}</p>
                      <p>
                        Gjennomsnittspuls:{" "}
                        {bout.average_hr_bpm === null ? "Ikke tilgjengelig" : `${Math.round(bout.average_hr_bpm)} bpm`}
                      </p>
                      <p>
                        Andel av LT2:{" "}
                        {bout.hr_relative_to_lt2_pct === null
                          ? "Ikke tilgjengelig"
                          : `${Math.round(bout.hr_relative_to_lt2_pct)} %`}
                      </p>
                    </li>
                  );
                })}
              </ul>
              <div className="hidden overflow-x-auto sm:block">
                <table className="min-w-full text-left text-xs text-slate-700">
                  <thead>
                    <tr>
                      <th className="px-2 py-1">Drag</th>
                      <th className="px-2 py-1">Varighet</th>
                      <th className="px-2 py-1">Hastighet i km/t</th>
                      <th className="px-2 py-1">Tempo i min/km</th>
                      <th className="px-2 py-1">Gjennomsnittspuls</th>
                      <th className="px-2 py-1">Prosent av LT2</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.work_bouts.map((bout) => (
                      <tr key={bout.work_bout_index}>
                        <BoutCells bout={bout} />
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
