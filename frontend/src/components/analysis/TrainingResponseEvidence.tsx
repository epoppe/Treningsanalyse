"use client";

import { useEffect, useState } from "react";
import type { ClassificationBasis } from "@/analysis/analysisApi";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { useRecoveryAnalysisCoverage, useTrainingResponseEvidence } from "@/hooks/useAnalysisWorkspace";
import type { TrainingResponseEvidenceAnalysis, TrainingResponseEvidencePayload } from "@/types/analysis";

const ANALYSIS_LABELS: Record<string, string> = {
  WEEKLY_TSS: "Ukentlig TSS",
  THRESHOLD_FREQUENCY: "Terskelfrekvens",
  VO2_FREQUENCY: "VO2-frekvens",
};

const STATUS_LABELS: Record<string, string> = {
  REPEATED_POSITIVE_HISTORY: "Gjentatt historisk fremgang",
  NO_CLEAR_REPEATED_POSITIVE_HISTORY: "Ingen tydelig gjentatt positiv historikk",
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
  UNAVAILABLE: "Analyse ikke tilgjengelig",
  ERROR: "Beregningsfeil",
  COMPLETE: "Fullstendig vurdering",
  PARTIAL: "Delvis tilgjengelig vurdering",
  NO_EVIDENCE: "Ingen kvalifiserte grupper",
  INCOMPATIBLE: "Inkompatible data",
};

const GROUP_LABELS: Record<string, string> = {
  LOWER_LOAD: "Lavere belastning",
  MIDDLE_LOAD: "Midtre belastning",
  HIGHER_LOAD: "Høyere belastning",
  ZERO: "0 økter",
  ONE_TO_TWO: "1–2 økter",
  THREE_TO_FOUR: "3–4 økter",
  FIVE_OR_MORE: "5 eller flere økter",
  ONE_OR_MORE: "1 eller flere økter",
};

const RECOVERY_LABELS: Record<string, string> = {
  SLEEP_DURATION: "Søvnvarighet",
  CUMULATIVE_SLEEP_DEVIATION: "Samlet søvnavvik",
  NIGHTLY_HRV: "Nattlig HRV",
  RESTING_HR_DEVIATION: "Hvilepulsavvik",
  QUALITY_SESSION_SPACING: "Tid mellom kvalitetsøkter",
};

function countText(value: number | null | undefined) {
  return value == null ? "ukjent" : String(value);
}

function rangeText(analysis: TrainingResponseEvidenceAnalysis) {
  if (!analysis.qualified_groups.length) return "ingen kvalifiserte områder";
  return analysis.qualified_groups
    .map((group) => {
      const name = GROUP_LABELS[group.group_id || ""] || group.group_id || "gruppe";
      if (analysis.analysis_id === "WEEKLY_TSS") {
        return `${name}: ${group.observed_min_weekly_tss ?? "ukjent"}–${group.observed_max_weekly_tss ?? "ukjent"} TSS/uke, ${group.block_count} blokker`;
      }
      return `${name}: ${group.observed_min_session_count ?? "ukjent"}–${group.observed_max_session_count ?? "ukjent"} økter, ${group.block_count} blokker`;
    })
    .join("; ");
}

function EvidenceResult({ payload }: { payload: TrainingResponseEvidencePayload }) {
  const overlap = payload.evidence_overlap;
  return (
    <div className="mt-3 space-y-3 text-sm text-slate-700">
      <p>
        Vurderingsstatus: {STATUS_LABELS[payload.status] || payload.status}. Periode{" "}
        {payload.analysis_context.start_date || "ukjent"}–{payload.analysis_context.end_date || "ukjent"}, målpuls{" "}
        {payload.analysis_context.target_hr_bpm}, historikk {payload.analysis_context.months} måneder.
      </p>
      {payload.status === "NO_EVIDENCE" ? (
        <p>Ingen av analysene har kvalifiserte grupper med gjentatt historisk fremgang.</p>
      ) : null}
      <ul className="space-y-2">
        {payload.analyses.map((analysis) => (
          <li key={analysis.analysis_id}>
            <p className="font-medium">{ANALYSIS_LABELS[analysis.analysis_id] || analysis.analysis_id}</p>
            <p>Status: {STATUS_LABELS[analysis.status] || analysis.status}</p>
            <p>
              Mulige blokker: {countText(analysis.possible_block_count)}. Gyldige blokker:{" "}
              {countText(analysis.valid_block_count)}. Blokker i konsistenskontrollen:{" "}
              {countText(analysis.consistency_block_count)}.
            </p>
            <p>
              Kvalifiserte grupper: {countText(analysis.qualified_group_count)}. {rangeText(analysis)}
            </p>
          </li>
        ))}
      </ul>
      {overlap.known ? (
        <div className="space-y-1">
          <p>Unike kvalifiserte blokker: {overlap.unique_block_count}</p>
          <p>Sum av blokkmedlemskap på tvers av analysene: {overlap.membership_sum}</p>
          <p>
            TSS og terskel: {overlap.pairwise_shared_counts?.WEEKLY_TSS__THRESHOLD_FREQUENCY ?? "ukjent"}. TSS og VO2:{" "}
            {overlap.pairwise_shared_counts?.WEEKLY_TSS__VO2_FREQUENCY ?? "ukjent"}. Terskel og VO2:{" "}
            {overlap.pairwise_shared_counts?.THRESHOLD_FREQUENCY__VO2_FREQUENCY ?? "ukjent"}.
          </p>
          <p>Blokker som støtter alle tre analysene: {overlap.shared_by_all_three}</p>
          <p>
            Blokker i nøyaktig én analyse: {overlap.blocks_in_exactly_one}. I nøyaktig to:{" "}
            {overlap.blocks_in_exactly_two}. I alle tre: {overlap.blocks_in_exactly_three}.
          </p>
        </div>
      ) : (
        <p>Overlapp mellom analysene er ukjent fordi blokkidentitet eller analysegrunnlag mangler eller er inkompatibelt.</p>
      )}
      {payload.observed_co_occurrences == null ? (
        <p>Samtidige observerte områder kan ikke vises uten sporbare blokker.</p>
      ) : payload.observed_co_occurrences.length === 0 ? (
        <p>Ingen kvalifiserte områder forekom samtidig i de samme blokkene.</p>
      ) : (
        <ul className="space-y-1">
          {payload.observed_co_occurrences.map((item) => (
            <li key={JSON.stringify(item.observed_together)}>
              {item.block_count} felles blokker:{" "}
              {Object.entries(item.observed_together)
                .map(([analysisId, groups]) => `${ANALYSIS_LABELS[analysisId] || analysisId} ${groups.map((group) => GROUP_LABELS[group] || group).join(", ")}`)
                .join("; ")}
            </li>
          ))}
        </ul>
      )}
      <p>
        Samtidig forekomst er ikke dokumentasjon på selvstendig effekt av hver treningskomponent, og resultatet er ingen
        treningsanbefaling.
      </p>
      {payload.quality_flags.length ? <p>Kvalitetsflagg: {payload.quality_flags.join(", ")}</p> : null}
      <p>{payload.limitations}</p>
    </div>
  );
}

export default function TrainingResponseEvidence({
  targetHrBpm,
  months,
  basis,
}: {
  targetHrBpm: number;
  months: number;
  basis: ClassificationBasis;
}) {
  const [activated, setActivated] = useState(false);
  useEffect(() => {
    setActivated(false);
  }, [targetHrBpm, months, basis.useFitIntervalFallback, basis.useManualSessionReviews]);

  const query = useTrainingResponseEvidence(targetHrBpm, months, undefined, activated, basis);
  const coverage = useRecoveryAnalysisCoverage(targetHrBpm, undefined, false, basis);

  return (
    <section className="mt-4 rounded-lg border border-slate-200 p-3" data-testid="training-response-evidence">
      <h3 className="text-sm font-semibold text-slate-900">Samlet historisk evidens for treningsrespons</h3>
      <p className="mt-1 text-sm text-slate-600">
        Flere analyser kan bygge på de samme treningsperiodene. Derfor teller vi unike blokker i tillegg til antall
        analyser.
      </p>
      <button
        type="button"
        className="mt-3 rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white"
        onClick={() => setActivated(true)}
      >
        Vurder samlet evidens
      </button>
      {activated && query.isLoading ? <AnalysisSkeleton /> : null}
      {activated && query.isError ? (
        <AnalysisError
          title="Samlet evidens kunne ikke hentes"
          description={query.error instanceof Error ? query.error.message : undefined}
        />
      ) : null}
      {activated && query.data ? <EvidenceResult payload={query.data} /> : null}
      <div className="mt-3 text-sm text-slate-600">
        {coverage.data ? (
          <div className="space-y-1">
            <p>Restitusjonsdekning er kontrollert separat. Enhetene slås ikke sammen med treningsblokkene.</p>
            {coverage.data.analyses.map((row) => (
              <p key={row.analysis_id}>
                {RECOVERY_LABELS[row.analysis_id] || row.analysis_id}: {row.status},{" "}
                {row.valid_observation_count == null ? "ikke beregnet" : `${row.valid_observation_count} ${row.observation_unit}`}
                .
              </p>
            ))}
          </div>
        ) : (
          <p>Restitusjonsdekning: Ikke kontrollert. Manglende kontroll er ikke utilstrekkelig restitusjon.</p>
        )}
      </div>
    </section>
  );
}
