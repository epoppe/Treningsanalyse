"use client";

import Link from "next/link";
import type { TodayDashboardPayload } from "@/types/today";
import { EvidenceBadge } from "@/components/analysis/ui";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import {
  evidenceBand,
  formatHrRange,
  formatPaceRange,
  formatRpeRange,
  mainSetSummary,
  workoutTypeLabel,
} from "./cockpitUtils";
import { cn } from "@/lib/utils";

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

function derivedMetricsIncomplete(data: TodayDashboardPayload): boolean {
  const raw = data.freshness?.derived_activity_metrics;
  if (!raw || typeof raw !== "object") return false;
  const entry = raw as { status?: string; freshness?: string };
  return (entry.status || entry.freshness) === "incomplete";
}

function AlternativeCard({ option, index }: { option: Record<string, unknown>; index: number }) {
  const type = String(option.workout_type || option.type);
  const prescription = (option.prescription || option.workout_prescription) as
    | Record<string, unknown>
    | undefined;
  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        Alternativ {String.fromCharCode(65 + index)}
      </p>
      <p className="mt-1 text-sm font-semibold text-slate-900">{workoutTypeLabel(type)}</p>
      {prescription?.total_duration_min ? (
        <p className="text-xs text-slate-600">~{String(prescription.total_duration_min)} min</p>
      ) : null}
      {option.rationale ? (
        <p className="mt-1 text-xs text-slate-600">{String(option.rationale)}</p>
      ) : null}
    </div>
  );
}

export function NextWorkoutCard({ data }: { data: TodayDashboardPayload }) {
  const rec = data.recommendation;
  const advice = data.decision_explanation?.advice;
  const status = rec?.decision_status;
  const prescription = rec?.prescription;
  const main = prescription?.main_set;
  const workoutType = prescription?.workout_type || rec?.workout_type || rec?.workout?.type;
  const title = workoutType ? workoutTypeLabel(workoutType) : prescription?.title;
  const mainSummary = mainSetSummary(prescription);
  const duration = prescription?.total_duration_min ?? rec?.workout?.duration_min;
  const hr = formatHrRange(main?.target_hr ?? prescription?.target_hr ?? rec?.workout?.target_hr);
  const source = main?.intensity_source || prescription?.intensity?.source || prescription?.intensity_source;
  const omitPace = main?.pace_omitted_reason || main?.target_pace_sec_km === null ||
    prescription?.pace_certainty === "low" || prescription?.limitations?.includes("prefer_hr_or_rpe") ||
    prescription?.intensity?.limitations?.includes("missing_pace_data");
  const pace = omitPace ? null : formatPaceRange(
    main?.target_pace_sec_km ?? main?.target_pace ?? prescription?.target_pace ?? rec?.workout?.target_pace,
  );
  const rpe = formatRpeRange(prescription?.target_rpe || main?.target_rpe);
  const isAbstain = !title || status === "abstain" || status === "insufficient_data";
  const isRest = workoutType === "rest";
  // Rangerte kandidater kan være utelukket. Bare vis eksplisitte alternativer.
  const alternatives = (rec?.safe_alternatives || []).filter((option) => {
    const type = option.workout_type || option.type;
    return type && option.eligible !== false && (isAbstain || type !== workoutType);
  }).slice(0, 2);

  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-100 bg-slate-900 px-4 py-3 text-white">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-300">
          Neste økt{!isAbstain && advice ? ` · ${advice.assessment}` : ""}
        </p>
        {!isAbstain ? (
          <>
            <h2 className="mt-1 text-xl font-semibold tracking-tight">{title}</h2>
            <InfoTooltip metric="next_workout" />
            {!isRest && mainSummary ? (
              <pre className="mt-2 whitespace-pre-wrap font-sans text-sm text-slate-200">{mainSummary}</pre>
            ) : null}
            {!isRest && duration ? (
              <p className="mt-2 text-sm text-slate-300">
                Totalt ca. {Array.isArray(duration) ? duration.join("–") : duration} min
              </p>
            ) : null}
          </>
        ) : (
          <>
            <h2 className="mt-1 text-xl font-semibold tracking-tight">
              {advice?.assessment || "Ingen entydig anbefaling"}
            </h2>
          </>
        )}
      </div>

      <div className="space-y-3 px-4 py-4">
        {advice?.limitations.length || (!advice && derivedMetricsIncomplete(data)) ? (
          <p className="rounded-md bg-amber-50 px-2.5 py-2 text-xs text-amber-900">
            {advice?.limitations[0] || "Avledede beregninger mangler. Rådet er mer usikkert."}
          </p>
        ) : null}
        {!isAbstain && !isRest ? (
          <>
            <div className="space-y-1.5">
              <TargetRow label="Puls" value={hr} metric="activity_hr" />
              <TargetRow label="Tempo" value={pace} metric="activity_pace" />
              <TargetRow label="Anstrengelse" value={rpe} metric="rpe" />
            </div>
            {prescription && !pace ? (
              <p className="rounded-md bg-amber-50 px-2.5 py-2 text-xs text-amber-900">
                Usikkert tempomål. Styr etter {hr ? "puls og " : ""}opplevd anstrengelse.
              </p>
            ) : null}
            {source && INTENSITY_LABELS[source] && (pace || source === "rpe_fallback") ? (
              <p className="text-xs text-slate-500">
                Intensitet basert på {INTENSITY_LABELS[source]}.
              </p>
            ) : null}
          </>
        ) : null}
        {rec?.evidence_strength != null || advice?.confidence_reduced ? (
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            {rec?.evidence_strength != null ? <EvidenceBadge evidence={evidenceBand(rec.evidence_strength)} /> : null}
            <InfoTooltip metric="decision_confidence" />
            {advice?.confidence_reduced ? "Redusert sikkerhet i rådet" : null}
          </div>
        ) : null}
        {alternatives.length > 0 && (isAbstain || status === "weak_preference") ? (
          <div className="grid gap-2 sm:grid-cols-2">
            {alternatives.map((option, index) => (
              <AlternativeCard key={index} option={option} index={index} />
            ))}
          </div>
        ) : null}
        {advice?.adjustment ? <p className="text-sm text-slate-700">{advice.adjustment}</p> : null}

        <Link
          href="/plan"
          className={cn(
            "inline-flex w-full items-center justify-center rounded-lg bg-slate-900 px-4 py-2.5",
            "text-sm font-medium text-white transition hover:bg-slate-800",
          )}
        >
          Se ukeplan
        </Link>
      </div>
    </section>
  );
}
