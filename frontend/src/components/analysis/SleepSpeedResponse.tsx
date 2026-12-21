"use client";

import { useState } from "react";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { useSleepSpeedResponse } from "@/hooks/useAnalysisWorkspace";
import type { CumulativeSleepGroup, CumulativeSleepResponse, SleepSpeedGroup, SleepSpeedResponsePayload } from "@/types/analysis";

const GROUP_LABELS: Record<string, string> = {
  SHORT: "Under 6,5 timer",
  INTERMEDIATE: "6,5 til under 7,5 timer",
  LONG: "7,5 timer eller mer",
};

const CUMULATIVE_GROUP_LABELS: Record<string, string> = {
  BELOW_USUAL: "Under vanlig søvn",
  NEAR_USUAL: "Nær vanlig søvn",
  ABOVE_USUAL: "Over vanlig søvn",
};

const CUMULATIVE_REASON_LABELS: Record<string, string> = {
  SYSTEMATIC_HR_DIFFERENCE: "Gruppene har systematisk ulik faktisk puls.",
  TEMPERATURE_DIFFERENCE: "Gruppene har ulik temperatur.",
  LAST_NIGHT_SLEEP_DIFFERENCE: "Gruppene har ulik søvn siste natt.",
  TEMPORAL_DISTRIBUTION_DIFFERENCE: "Gruppene ligger ulikt i tid.",
  MISSING_TEMPERATURE: "Temperatur mangler for noen løpeturer.",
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

function associationText(payload: SleepSpeedResponsePayload) {
  const rho = payload.correlation.spearman_rho;
  if (rho == null) {
    return "Det finnes foreløpig for få sammenlignbare løpeturer med registrert søvn til å vurdere sammenhengen.";
  }
  if (rho > 0) {
    return "Etter netter med lengre søvn har du historisk hatt høyere løpsfart ved samme puls. Andre forhold kan også ha påvirket resultatet.";
  }
  if (rho < 0) {
    return "Etter netter med lengre søvn har du historisk hatt lavere løpsfart ved samme puls. Andre forhold kan også ha påvirket resultatet.";
  }
  return "Søvnvarighet og løpsfart ved samme puls har ikke vist en tydelig historisk sammenheng. Andre forhold kan også ha påvirket resultatet.";
}

function groupLabel(group: SleepSpeedGroup) {
  return GROUP_LABELS[group.group] || group.group;
}

function cumulativeGroupLabel(group: CumulativeSleepGroup) {
  return CUMULATIVE_GROUP_LABELS[group.group] || group.group;
}

function cumulativeAssociationText(payload: CumulativeSleepResponse) {
  const rho = payload.correlation.spearman_rho;
  if (rho == null) {
    return "Det finnes foreløpig for få løpeturer med komplett søvn de siste tre nettene og tilstrekkelig historikk til å vurdere sammenhengen.";
  }
  if (rho > 0) {
    return "Når samlet søvn de siste tre nettene har ligget høyere enn din historiske søvnmedian, har du historisk hatt høyere løpsfart ved samme puls. Andre forhold kan også ha påvirket resultatet.";
  }
  if (rho < 0) {
    return "Når samlet søvn de siste tre nettene har ligget høyere enn din historiske søvnmedian, har du historisk hatt lavere løpsfart ved samme puls. Andre forhold kan også ha påvirket resultatet.";
  }
  return "Samlet søvnavvik de siste tre nettene og løpsfart ved samme puls har ikke vist en tydelig historisk sammenheng. Andre forhold kan også ha påvirket resultatet.";
}

function CumulativeSleepSection({ payload, targetHrBpm }: { payload: CumulativeSleepResponse; targetHrBpm: number }) {
  const reasons = payload.quality_reasons.filter((reason) => reason in CUMULATIVE_REASON_LABELS);
  return (
    <details className="mt-3 rounded-md border border-slate-200 p-2" data-testid="cumulative-sleep-response">
      <summary className="cursor-pointer text-sm font-semibold text-slate-900">Søvn de siste tre nettene</summary>
      <div className="mt-2 space-y-2 text-xs text-slate-700">
        <p>
          Samlet søvnavvik de siste tre nettene sammenlignes med løpsfart ved {targetHrBpm} slag. Avviket er summen av de tre nettene minus tre ganger din historiske søvnmedian.
        </p>
        <p>Personlig normalnivå er historisk søvnmengde, ikke dokumentert fysiologisk søvnbehov.</p>
        <p>Kvalifiserte løpeturer: {payload.coverage.eligible_activity_count}</p>
        <p>Løpeturer med komplett søvn de siste tre nettene: {payload.coverage.complete_three_night_count}</p>
        <p>Gyldige observasjoner: {payload.coverage.valid_observation_count}</p>
        <p>Trenettersdekning: {formatCoverage(payload.coverage.three_night_coverage_pct)}</p>
        <p>Analysedekning: {formatCoverage(payload.coverage.analysis_coverage_pct)}</p>
        <p>
          Sammenheng med fart ved {targetHrBpm} bpm:{" "}
          {payload.correlation.spearman_rho == null
            ? "ikke beregnet"
            : new Intl.NumberFormat("nb-NO", { maximumFractionDigits: 2, minimumFractionDigits: 2 }).format(payload.correlation.spearman_rho)}
        </p>
        <p>{cumulativeAssociationText(payload)}</p>
        {payload.correlation.spearman_rho == null ? (
          <p>
            Gyldige observasjoner: {payload.coverage.valid_observation_count}. Minimumskrav: {payload.correlation.minimum_observations} observasjoner,{" "}
            {payload.correlation.minimum_span_days} dager og minst {payload.correlation.minimum_deviation_iqr_hours} time variasjon i samlet søvnavvik.
          </p>
        ) : null}
        {reasons.length > 0 ? (
          <ul className="list-disc space-y-1 pl-4">
            {reasons.map((reason) => (
              <li key={reason}>{CUMULATIVE_REASON_LABELS[reason]}</li>
            ))}
          </ul>
        ) : null}
        <div className="overflow-x-auto">
          <table className="w-full min-w-[40rem] text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="whitespace-nowrap py-1 pr-3 font-medium">Søvnavvik</th>
                <th className="whitespace-nowrap py-1 pr-3 font-medium">Antall løpeturer</th>
                <th className="whitespace-nowrap py-1 pr-3 font-medium">Median søvnavvik</th>
                <th className="whitespace-nowrap py-1 pr-3 font-medium">Median søvn siste natt</th>
                <th className="whitespace-nowrap py-1 pr-3 font-medium">Median km/t</th>
                <th className="whitespace-nowrap py-1 font-medium">Median min/km</th>
              </tr>
            </thead>
            <tbody>
              {payload.sleep_groups.map((group) => (
                <tr key={group.group} className="border-b border-slate-100">
                  <td className="whitespace-nowrap py-1 pr-3">{cumulativeGroupLabel(group)}</td>
                  <td className="whitespace-nowrap py-1 pr-3">{group.activity_count}</td>
                  <td className="whitespace-nowrap py-1 pr-3">{formatNumber(group.median_sleep_deviation_3d_hours)}</td>
                  <td className="whitespace-nowrap py-1 pr-3">{formatNumber(group.median_last_night_sleep_hours)}</td>
                  <td className="whitespace-nowrap py-1 pr-3">{formatNumber(group.median_speed_kmh)}</td>
                  <td className="whitespace-nowrap py-1">{formatPace(group.median_pace_seconds_per_km)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-slate-500">Gruppene er deskriptive analyseintervaller. De rangeres ikke.</p>
        <p className="text-slate-500">Målet inkluderer søvnen siste natt og kan derfor ikke alene vise effekten av de to tidligere nettene.</p>
        <p className="text-slate-500">Overlappende trenettersvinduer kan gjøre observasjonene statistisk avhengige.</p>
        <p className="text-slate-500">{payload.baseline_method.description}</p>
        <p className="text-slate-500">{payload.limitations}</p>
      </div>
    </details>
  );
}

export default function SleepSpeedResponse({ targetHrBpm }: { targetHrBpm: number }) {
  const [activated, setActivated] = useState(false);
  const query = useSleepSpeedResponse(targetHrBpm, 12, undefined, activated);
  const payload = query.data;

  return (
    <section className="mt-6 rounded-lg border border-slate-200 p-3" data-testid="sleep-speed-response">
      <h3 className="text-sm font-semibold text-slate-900">Søvn og løpsprestasjon</h3>
      <p className="mt-1 text-xs text-slate-500">
        Historisk sammenheng mellom søvnvarighet foregående natt og observert løpsfart ved {targetHrBpm} slag. Standardperioden er 12 måneder.
      </p>
      {!activated ? (
        <button
          type="button"
          className="mt-2 rounded-md bg-slate-900 px-2 py-1 text-xs font-medium text-white"
          onClick={() => setActivated(true)}
        >
          Beregn søvn og løpsprestasjon
        </button>
      ) : null}
      {activated && query.isLoading ? <AnalysisSkeleton className="mt-3 h-24" /> : null}
      {activated && query.isError ? (
        <div className="mt-3">
          <AnalysisError
            title="Kunne ikke hente søvn og løpsprestasjon"
            description={query.error instanceof Error ? query.error.message : undefined}
            onRetry={() => query.refetch()}
          />
        </div>
      ) : null}
      {activated && payload ? (
        <div className="mt-3 space-y-2 text-xs text-slate-700">
          <p>Kvalifiserte løpeturer: {payload.coverage.eligible_activity_count}</p>
          <p>Løpeturer med gyldige søvndata: {payload.coverage.valid_observation_count}</p>
          <p>Søvndekning: {formatCoverage(payload.coverage.sleep_coverage_pct)}</p>
          <p>Median søvnvarighet: {payload.coverage.median_sleep_hours == null ? "ikke beregnet" : `${formatNumber(payload.coverage.median_sleep_hours)} timer`}</p>
          <p>
            Sammenheng med fart ved {payload.target_hr_bpm} bpm:{" "}
            {payload.correlation.spearman_rho == null
              ? "ikke beregnet"
              : new Intl.NumberFormat("nb-NO", { maximumFractionDigits: 2, minimumFractionDigits: 2 }).format(payload.correlation.spearman_rho)}
          </p>
          <p>{associationText(payload)}</p>
          {payload.correlation.spearman_rho == null ? (
            <p>
              Gyldige observasjoner: {payload.coverage.valid_observation_count}. Minimumskrav: {payload.correlation.minimum_observations} observasjoner,{" "}
              {payload.correlation.minimum_span_days} dager mellom første og siste observasjon og minst 30 minutters variasjon i søvnvarighet.
            </p>
          ) : null}
          <table className="mt-2 w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-1 pr-2 font-medium">Søvnvarighet</th>
                <th className="py-1 pr-2 font-medium">Antall løpeturer</th>
                <th className="py-1 pr-2 font-medium">Median km/t</th>
                <th className="py-1 font-medium">Median min/km</th>
              </tr>
            </thead>
            <tbody>
              {payload.sleep_groups.map((group) => (
                <tr key={group.group} className="border-b border-slate-100">
                  <td className="py-1 pr-2">{groupLabel(group)}</td>
                  <td className="py-1 pr-2">{group.activity_count}</td>
                  <td className="py-1 pr-2">{formatNumber(group.median_speed_kmh)}</td>
                  <td className="py-1">{formatPace(group.median_pace_seconds_per_km)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-slate-500">
            Søvngruppene er deskriptive analyseintervaller. De er ikke medisinske anbefalinger, og gruppene rangeres ikke.
          </p>
          <p className="text-slate-500">{payload.limitations}</p>
          {payload.cumulative_sleep_response ? (
            <CumulativeSleepSection payload={payload.cumulative_sleep_response} targetHrBpm={payload.target_hr_bpm} />
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
