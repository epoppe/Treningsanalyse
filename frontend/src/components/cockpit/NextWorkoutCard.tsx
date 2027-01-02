"use client";

import type { TodayDashboardPayload } from "@/types/today";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import {
  evidenceLabel,
  formatHrRange,
  formatPaceRange,
  formatRpeRange,
  mainSetSummary,
  workoutTypeLabel,
} from "./cockpitUtils";

const INTENSITY_LABELS: Record<string, string> = {
  adaptive_lt1: "aerob terskel (LT1)",
  adaptive_lt2: "anaerob terskel (LT2)",
  critical_speed: "kritisk fart",
  rpe_fallback: "opplevd anstrengelse",
};

function TargetRow({ label, value, metric }: { label: string; value: string | null; metric?: string }) {
  if (!value) return null;
  return (
    <div className="flex items-center justify-between gap-3 text-sm">
      <span className="text-slate-500">
        {label}
        {metric ? <InfoTooltip metric={metric} /> : null}
      </span>
      <span className="font-medium tabular-nums text-slate-900">{value}</span>
    </div>
  );
}

export function NextWorkoutCard({ data }: { data: TodayDashboardPayload }) {
  const rec = data.recommendation;
  const advice = data.decision_explanation?.advice;
  const prescription = rec?.prescription;
  const main = prescription?.main_set;
  const workoutType = prescription?.workout_type || rec?.workout_type || rec?.workout?.type;
  const title = workoutType ? workoutTypeLabel(workoutType) : prescription?.title;
  const mainSummary = mainSetSummary(prescription);
  const duration = prescription?.total_duration_min ?? rec?.workout?.duration_min;
  const hr = formatHrRange(main?.target_hr ?? prescription?.target_hr ?? rec?.workout?.target_hr);
  const source = main?.intensity_source || prescription?.intensity?.source || prescription?.intensity_source;
  const omitPace = Boolean(
    main?.pace_omitted_reason || main?.target_pace_sec_km === null
    || prescription?.pace_certainty === "low" || prescription?.limitations?.includes("prefer_hr_or_rpe")
    || prescription?.intensity?.limitations?.includes("missing_pace_data"),
  );
  const pace = omitPace ? null : formatPaceRange(
    main?.target_pace_sec_km ?? main?.target_pace ?? prescription?.target_pace ?? rec?.workout?.target_pace,
  );
  const rpe = formatRpeRange(prescription?.target_rpe || main?.target_rpe);
  const isRest = workoutType === "rest";
  const timing = rec?.advice_timing === "after_training"
    ? "Rådet gjelder etter trening som allerede er registrert i dag."
    : "Rådet gjelder før dagens trening.";
  const orderedReasons = [
    ...(advice?.cautions || []),
    ...(advice?.supporting || []),
  ];
  const decisive = orderedReasons.find((text) => !/\d/.test(text));
  const concrete = orderedReasons.filter((text) => /\d/.test(text));
  const reasons = [
    ...(decisive ? [decisive] : []),
    ...concrete,
    ...orderedReasons.filter((text) => text !== decisive && !concrete.includes(text)),
  ].slice(0, 3);
  const alternative = rec?.conditional_alternative;

  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-100 bg-slate-900 px-4 py-3 text-white">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-300">
          Dagens anbefaling
        </p>
        <h2 className="mt-1 text-xl font-semibold tracking-tight">
          {isRest ? "Hvile" : title || advice?.assessment || "Ingen entydig anbefaling"}
        </h2>
        <p className="mt-1 text-sm text-slate-300">{timing}</p>
        {!isRest && duration ? (
          <p className="mt-2 text-sm text-slate-200">
            {Array.isArray(duration) ? duration.join("–") : duration} min
            {prescription?.stimulus ? ` · ${prescription.stimulus}` : ""}
          </p>
        ) : null}
      </div>

      <div className="space-y-3 px-4 py-4">
        {isRest ? (
          <p className="text-sm text-slate-700">
            {advice?.adjustment || "Hvile er valgt ut fra dagens begrensninger. Vurder på nytt når nye målinger eller en dagsjekk er registrert."}
          </p>
        ) : (
          <>
            {prescription?.warmup?.duration_min ? (
              <p className="text-sm text-slate-700">Oppvarming: {prescription.warmup.duration_min} min</p>
            ) : null}
            {mainSummary ? <p className="text-sm text-slate-700">Hoveddel: {mainSummary}</p> : null}
            {prescription?.cooldown_min ? (
              <p className="text-sm text-slate-700">Avslutning: {prescription.cooldown_min} min</p>
            ) : null}
            <div className="space-y-1.5">
              <TargetRow label="Puls" value={hr} metric="activity_hr" />
              <TargetRow label="Tempo" value={pace} metric="activity_pace" />
              <TargetRow label="Anstrengelse" value={rpe || (!hr && !pace ? "Styr etter opplevd anstrengelse" : null)} metric="rpe" />
            </div>
            {!pace ? (
              <p className="text-xs text-slate-600">
                Tempo vises bare når grunnlaget støtter det. Ellers gjelder {hr ? "puls og " : ""}opplevd anstrengelse.
              </p>
            ) : null}
            {source && INTENSITY_LABELS[source] ? (
              <p className="text-xs text-slate-500">Intensitet basert på {INTENSITY_LABELS[source]}.</p>
            ) : null}
          </>
        )}

        {reasons.length ? (
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Derfor passer dette nå</h3>
            <ul className="mt-1 list-disc space-y-1 pl-4 text-sm text-slate-700">
              {reasons.map((text) => <li key={text}>{text}</li>)}
            </ul>
          </div>
        ) : null}

        {alternative?.workout_type ? (
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
            <p className="text-sm font-semibold text-slate-900">
              Alternativ: {workoutTypeLabel(alternative.workout_type)}
            </p>
            <p className="mt-1 text-sm text-slate-600">{alternative.condition}</p>
          </div>
        ) : (
          <p className="text-sm text-slate-600">Ingen annen økt er trygg under de samme begrensningene.</p>
        )}

        <p className="text-xs text-slate-500">
          {evidenceLabel(rec?.evidence_strength)}
          {advice?.confidence_reduced ? " · sikkerheten er redusert av datagrunnlaget" : ""}
          . Dette er ikke en validert sannsynlighet.
        </p>
      </div>
    </section>
  );
}
