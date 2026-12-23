"use client";

import { useState } from "react";
import type { ClassificationBasis } from "@/analysis/analysisApi";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { useQualitySessionSpacing } from "@/hooks/useAnalysisWorkspace";
import type { QualitySessionSpacingGroup, QualitySessionSpacingPayload } from "@/types/analysis";

const GROUP_LABELS: Record<string, string> = {
  SHORT: "12–36 timer",
  AROUND_48H: "Omtrent 48 timer",
  AROUND_72H: "Omtrent 72 timer",
  AROUND_96H: "Omtrent 96 timer",
  LONG: "108–168 timer",
};

const SESSION_TYPE_LABELS: Record<string, string> = {
  threshold: "terskel",
  vo2_intervals: "VO2-intervaller",
};

const REASON_LABELS: Record<string, string> = {
  SYSTEMATIC_HR_DIFFERENCE: "Gruppene har systematisk ulik faktisk puls.",
  TEMPERATURE_DIFFERENCE: "Gruppene har ulik temperatur.",
  SESSION_TYPE_MIX_DIFFERENCE: "Gruppene har ulik fordeling av terskel- og VO2-økter.",
  INTERVENING_LOAD_DIFFERENCE: "Gruppene har ulik mengde mellomliggende løping.",
  TEMPORAL_DISTRIBUTION_DIFFERENCE: "Gruppene ligger ulikt i tid.",
  MISSING_TEMPERATURE: "Temperatur mangler for noen øktpar.",
  MISSING_INTERVENING_DURATION: "Varighet mangler for noen mellomliggende løpeturer.",
};

function formatNumber(value: number | null, digits = 1) {
  if (value == null) return "ikke beregnet";
  return new Intl.NumberFormat("nb-NO", { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(value);
}

function formatCoverage(value: number | null) {
  if (value == null) return "ikke beregnet";
  return `${new Intl.NumberFormat("nb-NO", { maximumFractionDigits: 1 }).format(value)} %`;
}

function formatPace(seconds: number | null) {
  if (seconds == null) return "ikke beregnet";
  const whole = Math.round(seconds);
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function associationText(payload: QualitySessionSpacingPayload) {
  const rho = payload.correlation.spearman_rho;
  if (rho == null) {
    return "Det finnes foreløpig for få sammenlignbare kvalitetsøkter til å vurdere sammenhengen.";
  }
  if (rho > 0) {
    return "Du har historisk hatt høyere løpsfart ved samme puls når det har gått lengre tid mellom kvalitetsøktene.";
  }
  if (rho < 0) {
    return "Du har historisk hatt lavere løpsfart ved samme puls når det har gått lengre tid mellom kvalitetsøktene.";
  }
  return "Tid mellom kvalitetsøkter og løpsfart ved samme puls har ikke vist en tydelig historisk sammenheng.";
}

function groupLabel(group: QualitySessionSpacingGroup) {
  return GROUP_LABELS[group.group] || group.group;
}

function sessionTypeText(counts: Record<string, number>) {
  const entries = Object.entries(counts);
  if (entries.length === 0) return "ikke beregnet";
  return entries
    .map(([sessionType, count]) => `${SESSION_TYPE_LABELS[sessionType] || sessionType} ${count}`)
    .join(", ");
}

function comparisonReasons(payload: QualitySessionSpacingPayload) {
  return payload.quality_reasons.filter((reason) => reason in REASON_LABELS);
}

export default function QualitySessionSpacing({
  targetHrBpm,
  basis,
}: {
  targetHrBpm: number;
  basis?: ClassificationBasis;
}) {
  const [activated, setActivated] = useState(false);
  const query = useQualitySessionSpacing(targetHrBpm, 36, undefined, activated, basis);
  const payload = query.data;
  const reasons = payload ? comparisonReasons(payload) : [];

  return (
    <section className="mt-4 rounded-lg border border-slate-200 p-3" data-testid="quality-session-spacing">
      <h3 className="text-sm font-semibold text-slate-900">
        Tid mellom kvalitetsøkter
        <InfoTooltip metric="observations_session_pairs" />
      </h3>
      <p className="mt-1 text-xs text-slate-500">
        Historisk sammenheng mellom tid siden forrige terskel- eller VO2-intervalløkt og observert løpsfart ved {targetHrBpm} slag under neste kvalitetsøkt.
      </p>
      {!activated ? (
        <button
          type="button"
          className="mt-2 rounded-md bg-slate-900 px-2 py-1 text-xs font-medium text-white"
          onClick={() => setActivated(true)}
        >
          Beregn tid mellom kvalitetsøkter
        </button>
      ) : null}
      {activated && query.isLoading ? <AnalysisSkeleton className="mt-3 h-24" /> : null}
      {activated && query.isError ? (
        <div className="mt-3">
          <AnalysisError
            title="Kunne ikke hente tid mellom kvalitetsøkter"
            description={query.error instanceof Error ? query.error.message : undefined}
            onRetry={() => query.refetch()}
          />
        </div>
      ) : null}
      {activated && payload ? (
        <div className="mt-3 space-y-2 text-xs text-slate-700">
          <p>Identifiserte kvalitetsøkter: {payload.coverage.quality_session_count}</p>
          <p>Gyldige øktpar: {payload.coverage.valid_pair_count}</p>
          <p>Datadekning: {formatCoverage(payload.coverage.pair_coverage_pct)}</p>
          <p>
            Sammenheng med fart ved {payload.target_hr_bpm} bpm:{" "}
            {payload.correlation.spearman_rho == null
              ? "ikke beregnet"
              : new Intl.NumberFormat("nb-NO", { maximumFractionDigits: 2, minimumFractionDigits: 2 }).format(payload.correlation.spearman_rho)}
          </p>
          <p>{associationText(payload)}</p>
          {reasons.length > 0 ? (
            <ul className="list-disc space-y-1 pl-4" data-testid="quality-session-spacing-reasons">
              {reasons.map((reason) => (
                <li key={reason}>{REASON_LABELS[reason]}</li>
              ))}
            </ul>
          ) : null}
          {payload.correlation.spearman_rho == null ? (
            <p>
              Gyldige øktpar: {payload.coverage.valid_pair_count}. Minimumskrav: {payload.correlation.minimum_pairs} øktpar,{" "}
              {payload.correlation.minimum_span_days} dager og minst {payload.correlation.minimum_interval_iqr_hours} timers variasjon i tidsintervall.
            </p>
          ) : null}
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[32rem] text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">Tid siden forrige kvalitetsøkt</th>
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">Antall øktpar</th>
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">Median km/t</th>
                  <th className="whitespace-nowrap py-1 font-medium">Median min/km</th>
                </tr>
              </thead>
              <tbody>
                {payload.interval_groups.map((group) => (
                  <tr key={group.group} className="border-b border-slate-100">
                    <td className="whitespace-nowrap py-1 pr-3">{groupLabel(group)}</td>
                    <td className="whitespace-nowrap py-1 pr-3">{group.session_pair_count}</td>
                    <td className="whitespace-nowrap py-1 pr-3">{formatNumber(group.median_speed_kmh)}</td>
                    <td className="whitespace-nowrap py-1">{formatPace(group.median_pace_seconds_per_km)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[40rem] text-left text-xs" data-testid="quality-session-spacing-diagnostics">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">Tid siden forrige kvalitetsøkt</th>
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">Median puls</th>
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">Median temperatur</th>
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">Median mellomliggende minutter</th>
                  <th className="whitespace-nowrap py-1 font-medium">Økttype i påfølgende økt</th>
                </tr>
              </thead>
              <tbody>
                {payload.interval_groups.map((group) => (
                  <tr key={`diagnostics-${group.group}`} className="border-b border-slate-100">
                    <td className="whitespace-nowrap py-1 pr-3">{groupLabel(group)}</td>
                    <td className="whitespace-nowrap py-1 pr-3">{formatNumber(group.median_actual_hr)}</td>
                    <td className="whitespace-nowrap py-1 pr-3">{formatNumber(group.median_temperature_c)}</td>
                    <td className="whitespace-nowrap py-1 pr-3">{formatNumber(group.median_intervening_running_minutes)}</td>
                    <td className="whitespace-nowrap py-1">{sessionTypeText(group.current_session_type_counts)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-slate-500">Gruppene er operative analysegrenser. De rangeres ikke.</p>
          <p className="text-slate-500">Tid mellom kvalitetsøkter sier ikke nødvendigvis hvor godt restituert du var.</p>
          <p className="text-slate-500">{payload.limitations}</p>
        </div>
      ) : null}
    </section>
  );
}
