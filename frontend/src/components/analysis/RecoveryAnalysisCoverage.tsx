"use client";

import { useState } from "react";
import type { ClassificationBasis } from "@/analysis/analysisApi";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { useRecoveryAnalysisCoverage } from "@/hooks/useAnalysisWorkspace";
import type { RecoveryAnalysisCoverageRow, RecoveryCoverageMetric } from "@/types/analysis";

const ANALYSIS_LABELS: Record<string, string> = {
  SLEEP_DURATION: "Søvnvarighet",
  CUMULATIVE_SLEEP_DEVIATION: "Samlet søvnavvik",
  NIGHTLY_HRV: "Nattlig HRV",
  RESTING_HR_DEVIATION: "Hvilepulsavvik",
  QUALITY_SESSION_SPACING: "Tid mellom kvalitetsøkter",
};

const STATUS_LABELS: Record<string, string> = {
  VALID: "Metodekrav oppfylt",
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
  UNAVAILABLE: "Analyse ikke tilgjengelig",
  ERROR: "Beregningsfeil",
  PARTIAL: "Delvis beregnet",
};

const UNIT_LABELS: Record<string, string> = {
  runs: "løpeturer",
  run_days: "løpedager",
  nights: "netter",
  session_pairs: "øktpar",
  eligible_activities: "kvalifiserte løpeturer",
  eligible_run_days: "kvalifiserte løpedager",
  selected_nights: "valgte netter",
  candidate_pairs: "kandidatpar",
};

const STAGE_LABELS: Record<string, string> = {
  SPEED: "løpssegmenter ved målpuls",
  SOURCE: "kilderegistreringer",
  TIME_LINK: "tidskobling",
  BASELINE: "referansehistorikk",
  METHOD: "metodekrav",
  OTHER: "øvrig",
};

const METRIC_LABELS: Record<string, string> = {
  sleep_coverage_pct: "Søvndekning",
  matched_sleep_share_pct: "Koblet søvn",
  matched_last_night_share_pct: "Koblet søvn siste natt",
  three_night_coverage_pct: "Komplette trenettersvinduer",
  analysis_coverage_pct: "Analysedekning",
  hrv_coverage_pct: "HRV-dekning",
  baseline_coverage_pct: "Referansedekning",
  resting_hr_coverage_pct: "Hvilepulsdekning",
  pair_coverage_pct: "Pardekning",
};

const REQUIREMENT_LABELS: Record<string, string> = {
  minimum_observations: "observasjoner",
  minimum_pairs: "øktpar",
  minimum_span_days: "dagers tidsspenn",
  minimum_sleep_iqr_hours: "søvnvariasjon i timer",
  minimum_deviation_iqr_hours: "avviksvariasjon i timer",
  minimum_deviation_iqr_pct: "HRV-variasjon i prosent",
  minimum_deviation_iqr_bpm: "hvilepulsvariasjon i slag",
  minimum_interval_iqr_hours: "intervallvariasjon i timer",
  minimum_baseline_nights: "netter i referansen",
  minimum_baseline_days: "dager i referansen",
};

const REASON_LABELS: Record<string, string> = {
  INSUFFICIENT_OBSERVATIONS: "For få gyldige observasjoner.",
  INSUFFICIENT_PAIRS: "For få gyldige øktpar.",
  INSUFFICIENT_DATE_SPAN: "For kort tidsrom mellom første og siste observasjon.",
  INSUFFICIENT_SLEEP_VARIATION: "For liten variasjon i søvnvarighet.",
  INSUFFICIENT_DEVIATION_VARIATION: "For liten variasjon i søvnavvik.",
  INSUFFICIENT_HRV_VARIATION: "For liten variasjon i HRV-avvik.",
  INSUFFICIENT_RESTING_HR_VARIATION: "For liten variasjon i hvilepulsavvik.",
  INSUFFICIENT_INTERVAL_VARIATION: "For liten variasjon i tid mellom kvalitetsøkter.",
  NO_SPEED_VARIATION: "Løpsfarten varierer ikke.",
  INSUFFICIENT_DATA: "Datagrunnlaget er utilstrekkelig.",
  MISSING_SLEEP_DATA: "Søvnregistrering mangler.",
  MISSING_LAST_NIGHT_SLEEP: "Søvn siste natt mangler.",
  MISSING_EARLIER_NIGHTS: "Søvn for tidligere netter mangler.",
  MISSING_HRV: "HRV-registrering mangler.",
  MISSING_RESTING_HR: "Hvilepulsregistrering mangler.",
  MISSING_SPEED_OBSERVATION: "Fart ved målpulsen mangler.",
  MISSING_PREVIOUS_QUALITY_SESSION: "Foregående kvalitetsøkt mangler.",
  MISSING_TIMESTAMP: "Tidspunkt mangler.",
  INCOMPLETE_ACTIVITY: "Aktiviteten er ufullstendig.",
  INVALID_ACTIVITY_START: "Starttidspunktet er ugyldig.",
  OVERLAPPING_ACTIVITIES: "Aktivitetene overlapper.",
  INVALID_INTERVAL: "Intervallet er ugyldig.",
  INTERVAL_OUTSIDE_BOUNDS: "Intervallet ligger utenfor metodegrensene.",
  UNCERTAIN_CLASSIFICATION: "Øktklassifiseringen er usikker.",
  INTERVENING_HARD_SESSION: "En hard økt ligger mellom kvalitetsøktene.",
  MULTIPLE_ACTIVITIES_AFTER_SAME_SLEEP: "Flere løpeturer er koblet til samme søvn.",
  MULTIPLE_ACTIVITIES_ON_SAME_WAKE_DATE: "Flere løpeturer har samme oppvåkningsdato.",
  MULTIPLE_ACTIVITIES_AFTER_SAME_NIGHT: "Flere løpeturer er koblet til samme natt.",
  MULTIPLE_ACTIVITIES_SAME_DAY: "Flere løpeturer er registrert samme dag.",
  WAKE_AFTER_ACTIVITY_START: "Oppvåkningen er etter løpets start.",
  SLEEP_MATCH_OUTSIDE_24H: "Søvnkoblingen ligger utenfor 24 timer.",
  DATE_ONLY_SLEEP_MATCH: "Søvn kan bare kobles på dato.",
  UNCERTAIN_TIME_MATCH: "Tidskoblingen er usikker.",
  UNCERTAIN_DATE_MATCH: "Datokoblingen er usikker.",
  INSUFFICIENT_BASELINE_HISTORY: "Personlig referansehistorikk er utilstrekkelig.",
  CALCULATION_ERROR: "Beregningen feilet.",
  ANALYSIS_UNAVAILABLE: "Analysen er ikke tilgjengelig.",
  MISSING_TEMPERATURE: "Temperatur mangler for noen observasjoner.",
  SYSTEMATIC_HR_DIFFERENCE: "Gruppene skiller seg i faktisk puls.",
  TEMPERATURE_DIFFERENCE: "Gruppene skiller seg i temperatur.",
  TEMPORAL_DISTRIBUTION_DIFFERENCE: "Observasjonene er ulikt fordelt i tid.",
};

function formatPercent(value: number | null) {
  if (value == null) return "ikke beregnet";
  return `${new Intl.NumberFormat("nb-NO", { maximumFractionDigits: 1 }).format(value)} %`;
}

function formatMetric(metric: RecoveryCoverageMetric | null) {
  if (!metric || metric.numerator == null || metric.denominator == null) return "ikke beregnet";
  const unit = UNIT_LABELS[metric.denominator_unit] || metric.denominator_unit;
  return `${metric.numerator} av ${metric.denominator} ${unit} (${formatPercent(metric.percentage)})`;
}

function reasonLabel(reason: string | null) {
  if (!reason) return "Ingen sperregrunn.";
  return REASON_LABELS[reason] || reason;
}

function observationText(row: RecoveryAnalysisCoverageRow) {
  if (row.valid_observation_count == null) return "ikke beregnet";
  const unit = UNIT_LABELS[row.observation_unit] || row.observation_unit;
  return `${row.valid_observation_count} ${unit}`;
}

function RowDetails({ row }: { row: RecoveryAnalysisCoverageRow }) {
  return (
    <div className="space-y-1">
      {row.coverage_metrics.map((metric) => (
        <p key={metric.name}>
          {METRIC_LABELS[metric.name] || metric.name}: {formatMetric(metric)}
        </p>
      ))}
      <p>
        Minimumskrav:{" "}
        {Object.entries(row.minimum_requirements)
          .filter(([, value]) => value != null)
          .map(([key, value]) => `${value} ${REQUIREMENT_LABELS[key] || key}`)
          .join(", ") || "ikke oppgitt"}
      </p>
      <p>Første gyldige observasjon: {row.first_observation_date || "ingen"}</p>
      <p>Siste gyldige observasjon: {row.last_observation_date || "ingen"}</p>
      <p>
        Sperregrunner:{" "}
        {row.correlation_quality_reasons.length
          ? row.correlation_quality_reasons.map((reason) => reasonLabel(reason)).join(" ")
          : "ingen"}
      </p>
      <p>
        Kvalitetsadvarsler:{" "}
        {row.quality_reasons.filter((reason) => !row.correlation_quality_reasons.includes(reason)).length
          ? row.quality_reasons
            .filter((reason) => !row.correlation_quality_reasons.includes(reason))
            .map((reason) => reasonLabel(reason))
            .join(" ")
          : "ingen"}
      </p>
      <p>
        Eksklusjoner, ikke summert:{" "}
        {row.bottlenecks.length
          ? row.bottlenecks
            .map((item) => `${reasonLabel(item.reason)} ${item.count} (${STAGE_LABELS[item.stage] || item.stage})`)
            .join(" ")
          : "ingen"}
      </p>
      {row.error_message ? <p>{row.error_message}</p> : null}
    </div>
  );
}

export default function RecoveryAnalysisCoverage({
  targetHrBpm,
  basis,
}: {
  targetHrBpm: number;
  basis?: ClassificationBasis;
}) {
  const [activated, setActivated] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const query = useRecoveryAnalysisCoverage(targetHrBpm, undefined, activated, basis);
  const payload = query.data;

  return (
    <section className="mt-4 rounded-lg border border-slate-200 p-3" data-testid="recovery-analysis-coverage">
      <h3 className="text-sm font-semibold text-slate-900">Datagrunnlag for restitusjonsanalyser</h3>
      <p className="mt-1 text-xs text-slate-500">
        Samlet kontroll av kildedekning, tidskobling, referansehistorikk og metodekrav for de eksisterende analysene.
        Ulike analyseperioder er ikke direkte sammenlignbare.
      </p>
      {!activated ? (
        <button
          type="button"
          className="mt-2 rounded-md bg-slate-900 px-2 py-1 text-xs font-medium text-white"
          onClick={() => setActivated(true)}
        >
          Kontroller datagrunnlaget
        </button>
      ) : null}
      {activated && query.isLoading ? <AnalysisSkeleton className="mt-3 h-24" /> : null}
      {activated && query.isError ? (
        <div className="mt-3">
          <AnalysisError
            title="Kunne ikke kontrollere datagrunnlaget"
            description={query.error instanceof Error ? query.error.message : undefined}
            onRetry={() => {
              void query.refetch();
            }}
          />
        </div>
      ) : null}
      {activated && payload ? (
        <div className="mt-3">
          <p className="text-xs text-slate-500">
            Referansedato {payload.as_of_date}. Målpuls {payload.target_hr_bpm} slag.
            {" "}
            {payload.classification_basis.use_manual_session_reviews || payload.classification_basis.use_fit_interval_fallback
              ? "Valgt klassifiseringsgrunnlag brukes bare for tid mellom kvalitetsøkter."
              : "Automatisk klassifisering. FIT-reservekilde er ikke slått på."}
          </p>
          <div className="mt-2 hidden grid-cols-5 gap-2 border-b border-slate-200 pb-1 text-xs text-slate-500 md:grid">
            <p>Analyse og periode</p>
            <p>Gyldige observasjoner</p>
            <p>Kildedekning</p>
            <p>Analysestatus</p>
            <p>Viktigste grunn</p>
          </div>
          <div className="divide-y divide-slate-100">
            {payload.analyses.map((row) => (
              <article key={row.analysis_id} className="py-2 text-xs text-slate-700">
                <div className="grid gap-1 md:grid-cols-5 md:gap-2">
                  <div>
                    <button
                      type="button"
                      className="text-left font-medium text-slate-900 underline"
                      aria-expanded={openId === row.analysis_id}
                      onClick={() => setOpenId((current) => (current === row.analysis_id ? null : row.analysis_id))}
                    >
                      {ANALYSIS_LABELS[row.analysis_id] || row.analysis_id}
                    </button>
                    <p className="text-slate-500">
                      {row.analysis_period.start}–{row.analysis_period.end} · {row.analysis_period.months} måneder
                    </p>
                  </div>
                  <p>
                    <span className="md:hidden">Gyldige observasjoner: </span>
                    <span>{observationText(row)}</span>
                  </p>
                  <p>
                    <span className="md:hidden">Kildedekning: </span>
                    <span>{formatMetric(row.source_coverage)}</span>
                  </p>
                  <p>
                    <span className="md:hidden">Analysestatus: </span>
                    <span>{STATUS_LABELS[row.status] || row.status}</span>
                  </p>
                  <p>
                    <span className="md:hidden">Viktigste grunn: </span>
                    <span>{reasonLabel(row.primary_reason)}</span>
                  </p>
                </div>
                {openId === row.analysis_id ? (
                  <div className="mt-2 text-slate-600">
                    <RowDetails row={row} />
                  </div>
                ) : null}
              </article>
            ))}
          </div>
          <p className="mt-2 text-xs text-slate-500">{payload.limitations}</p>
        </div>
      ) : null}
    </section>
  );
}
