"use client";

import { useState } from "react";
import HrvSpeedResponse from "@/components/analysis/HrvSpeedResponse";
import QualitySessionSpacing from "@/components/analysis/QualitySessionSpacing";
import RecoveryAnalysisCoverage from "@/components/analysis/RecoveryAnalysisCoverage";
import RestingHrSpeedResponse from "@/components/analysis/RestingHrSpeedResponse";
import SleepSpeedResponse from "@/components/analysis/SleepSpeedResponse";
import LoadDoseResponse from "@/components/analysis/LoadDoseResponse";
import ThresholdDoseResponse from "@/components/analysis/ThresholdDoseResponse";
import ThresholdTimeDoseResponse from "@/components/analysis/ThresholdTimeDoseResponse";
import Vo2DoseResponse from "@/components/analysis/Vo2DoseResponse";
import Vo2WorkDurationResponse from "@/components/analysis/Vo2WorkDurationResponse";
import TrainingResponseScatter from "@/components/analysis/TrainingResponseScatter";
import TrainingResponseEvidence from "@/components/analysis/TrainingResponseEvidence";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import {
  useEasyVolumeSpeedResponse,
  useLoadSpeedResponse,
  useThresholdSpeedResponse,
  useThresholdTimeResponse,
  useVo2SpeedResponse,
} from "@/hooks/useAnalysisWorkspace";
import type { ClassificationBasis } from "@/analysis/analysisApi";
import {
  basisLabel,
  compareBlockSets,
  correlationDelta,
  groupFitSummaries,
  groupManualSummaries,
  blocksFor,
  includedBlockIds,
  loadBlockIds,
  sensitivityNotes,
  validityFor,
} from "@/components/analysis/trainingResponseBasis";
import type {
  EasyVolumeSpeedResponsePayload,
  LoadSpeedResponsePayload,
  SpeedResponseAssociation,
  SpeedResponseBlock,
  SpeedResponseCorrelation,
  ThresholdSpeedResponsePayload,
  ThresholdTimeResponsePayload,
  Vo2SpeedResponsePayload,
} from "@/types/analysis";

const HEART_RATES = [120, 130, 140, 150, 160, 170] as const;
const MONTH_OPTIONS = [24, 36] as const;
const MIN_BLOCKS = 8;

export type TrainingResponseId = "load" | "threshold" | "thresholdTime" | "vo2" | "easy" | "long";

export interface ConfoundingWarning {
  id: string;
  text: string;
}

export interface TrainingResponseVariable {
  id: TrainingResponseId;
  title: string;
  description: string;
  unit: string;
  status: string | null;
  spearmanRho: number | null;
  validBlockCount: number | null;
  possibleBlockCount: number | null;
  excludedBlockCount: number | null;
  leaveOneOutMinRho: number | null;
  leaveOneOutMaxRho: number | null;
  directionStable: boolean | null;
  qualityReasons: string[];
  confoundingWarnings: ConfoundingWarning[];
  loadState: "loading" | "error" | "ready" | "idle";
  errorMessage?: string;
}

const REASON_LABELS: Record<string, string> = {
  INSUFFICIENT_BLOCKS: "For få godkjente analyseblokker",
  INSUFFICIENT_LOAD_LEVELS: "For liten variasjon i treningsmengde",
  INSUFFICIENT_THRESHOLD_LEVELS: "For liten variasjon i antall terskeløkter",
  INSUFFICIENT_VO2_LEVELS: "For liten variasjon i antall VO2-økter",
  INSUFFICIENT_EXPOSURE_LEVELS: "For liten variasjon i høyintensiv arbeidstid",
  MISSING_WORK_DURATION: "Manglende dokumentert arbeidstid",
  PARTIAL_WORK_DURATION: "Ufullstendig arbeidstid",
  MISSING_INTENSITY_EVIDENCE: "Manglende dokumentasjon av intensitet",
  UNCERTAIN_ZERO_WITH_UNKNOWN_ACTIVITIES: "Ingen identifiserte VO2-økter, og deler av treningen mangler klassifisering",
  UNRESOLVED_HIGH_INTENSITY_MEASUREMENT: "Uavklart måling som kan innebære høyintensiv arbeidstid",
  VO2_BLOCK_EXCLUDED: "Blokken er ikke godkjent i VO2-frekvensanalysen",
  HIGH_FREQUENCY_WORK_TIME_ASSOCIATION: "Sterk samvariasjon mellom antall VO2-økter og samlet arbeidstid",
  INSUFFICIENT_EASY_VOLUME_LEVELS: "For liten variasjon i rolig løpsvolum",
  INSUFFICIENT_LONG_AEROBIC_LEVELS: "For liten variasjon i langturer",
  INSUFFICIENT_THRESHOLD_TIME_LEVELS: "For liten variasjon i tid nær terskelpuls",
  INSUFFICIENT_ACTIVITY_COVERAGE: "For lav aktivitetsdekning for tid nær terskelpuls",
  INSUFFICIENT_DURATION_COVERAGE: "For lav varighetsdekning for tid nær terskelpuls",
  INSUFFICIENT_HR_COVERAGE: "For lav samlet pulsdekning",
  MISSING_ACTIVITY_DURATION: "Manglende aktivitetsvarighet",
  MISSING_FIT_TIMESERIES: "Manglende FIT-tidsserie",
  MISSING_HISTORICAL_LT2: "Manglende historisk terskelpuls",
  ZERO_OBSERVED_WITH_INCOMPLETE_COVERAGE: "Null observerte minutter med ufullstendig dekning er ikke dokumentert fravær av trening nær terskelpuls",
  NO_SPEED_CHANGE_VARIATION: "For liten variasjon i løpsfremgang",
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
  MISSING_HISTORICAL_THRESHOLDS: "Manglende historiske terskelverdier",
  HISTORICAL_CLASSIFICATION_UNDOCUMENTED: "Manglende historiske terskelverdier",
  HISTORICAL_CLASSIFICATION_UNCERTAIN: "Usikkert historisk klassifiseringsgrunnlag",
  MISSING_CLASSIFICATION: "Manglende klassifisering",
  INSUFFICIENT_CLASSIFICATION_COVERAGE: "Utilstrekkelig klassifiseringsdekning",
  INSUFFICIENT_CLASSIFIED_DURATION_COVERAGE: "Utilstrekkelig dekning av klassifisert løpstid",
  INVALID_OR_MISSING_DURATION: "Manglende eller ugyldig varighet",
  NO_RUNNING_ACTIVITIES: "Ingen løpeaktiviteter i belastningsperioden",
  INCOMPLETE_LOAD: "Ufullstendig belastningsgrunnlag",
  INSUFFICIENT_REFERENCE_ACTIVITIES: "For få aktiviteter i referanseperioden",
  INSUFFICIENT_FOLLOW_UP_ACTIVITIES: "For få aktiviteter i oppfølgingsperioden",
  LOAD_SPEED_BLOCK_EXCLUDED: "Blokken ble ekskludert av belastningsanalysen",
  NO_SEGMENTS_AT_HR: "Manglende segmentgrunnlag ved valgt puls",
  INSUFFICIENT_TEMPERATURE_DATA: "Manglende temperaturgrunnlag",
  TEMPERATURE_DIFFERENCE: "Temperaturforskjell mellom periodene",
  TEMPERATURE_SOURCE_UNCERTAIN: "Usikker temperaturkilde",
  TEMPERATURE_SOURCE_MISMATCH: "Ulik temperaturkilde mellom periodene",
  SYSTEMATIC_GRADE_DIFFERENCE: "Systematisk stigningsforskjell",
  SYSTEMATIC_SPEED_DIFFERENCE: "Systematisk fartsforskjell",
  HIGH_HR_SPREAD: "Stor spredning i puls",
  HIGH_LOAD_CONFOUNDING_RISK: "Sterk samvariasjon med samlet treningsbelastning",
  HIGH_THRESHOLD_CONFOUNDING_RISK: "Sterk samvariasjon med terskeløkter",
  HIGH_VO2_CONFOUNDING_RISK: "Sterk samvariasjon med VO2-økter",
  HIGH_TOTAL_VOLUME_ASSOCIATION: "Sterk samvariasjon med samlet løpsvolum",
  EASY_VOLUME_MAY_BE_UNDERESTIMATED: "Rolig volum kan være undervurdert ved delvis klassifisering",
  NO_EXPOSURE_VARIATION: "For liten variasjon i treningsvariabelen",
  NO_OUTCOME_VARIATION: "For liten variasjon i sammenligningsgrunnlaget",
};

export function formatRho(value: number) {
  const formatted = new Intl.NumberFormat("nb-NO", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Math.abs(value));
  if (value > 0) return `+${formatted}`;
  if (value < 0) return `−${formatted}`;
  return formatted;
}

export function translateReason(reason: string) {
  return REASON_LABELS[reason] || reason;
}

export function stabilityLabel(value: boolean | null | undefined) {
  if (value === true) return "Stabil retning";
  if (value === false) return "Ustabil retning";
  return "Ikke vurdert";
}

function associationRisk(association?: SpeedResponseAssociation | null) {
  if (!association) return false;
  return Boolean(
    association.high_load_confounding_risk || association.confounding_risk || association.association_risk,
  );
}

function confoundingText(
  kind: "load" | "threshold" | "vo2" | "volume",
  variable: string,
  rho: number | null,
) {
  if (kind === "volume") {
    return "Rolig løpsvolum utgjør en del av samlet løpsvolum. En sterk sammenheng mellom disse er derfor forventet.";
  }
  if (rho == null) {
    return "Samvariasjon med andre treningsvariabler kunne ikke vurderes.";
  }
  if (kind === "load") {
    if (rho > 0) {
      return `Perioder med flere ${variable} hadde også høyere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse.`;
    }
    if (rho < 0) {
      return `Perioder med flere ${variable} hadde også lavere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse.`;
    }
    return `Perioder med flere ${variable} hadde ikke en klar samvariasjon med samlet treningsbelastning.`;
  }
  if (rho > 0) {
    return `Antall ${variable} varierte mye sammen med den andre treningsvariabelen.`;
  }
  if (rho < 0) {
    return `Antall ${variable} varierte mye, men i motsatt retning av den andre treningsvariabelen.`;
  }
  return `Antall ${variable} og den andre treningsvariabelen viste liten samvariasjon.`;
}

function warningsFromAssociation(
  id: string,
  association: SpeedResponseAssociation | null | undefined,
  textForRho: (rho: number) => string,
): ConfoundingWarning[] {
  if (!association || association.status !== "VALID" || association.spearman_rho == null) {
    return [];
  }
  if (!associationRisk(association)) return [];
  return [{ id, text: textForRho(association.spearman_rho) }];
}

function associationUnavailable(association?: SpeedResponseAssociation | null) {
  return !association || association.status !== "VALID" || association.spearman_rho == null;
}

function fromCorrelation(
  id: TrainingResponseId,
  title: string,
  description: string,
  unit: string,
  payload: Omit<LoadSpeedResponsePayload, "dose_response"> | null | undefined,
  correlation: SpeedResponseCorrelation | null | undefined,
  warnings: ConfoundingWarning[],
  extraReasons: string[] = [],
): TrainingResponseVariable {
  const validBlockCount = payload?.valid_block_count ?? correlation?.valid_block_count ?? null;
  const excludedBlockCount = payload?.excluded_block_count ?? correlation?.excluded_block_count ?? null;
  const reasons = [
    ...(correlation?.quality_reasons || []),
    ...extraReasons,
    ...Object.keys(payload?.exclusion_counts || {}),
  ].filter((reason, index, all) => all.indexOf(reason) === index);
  return {
    id,
    title,
    description,
    unit,
    status: correlation?.status ?? null,
    spearmanRho: correlation?.spearman_rho ?? null,
    validBlockCount,
    possibleBlockCount: payload?.possible_block_count ?? null,
    excludedBlockCount,
    leaveOneOutMinRho: correlation?.leave_one_out_min_rho ?? null,
    leaveOneOutMaxRho: correlation?.leave_one_out_max_rho ?? null,
    directionStable: correlation?.direction_stable ?? null,
    qualityReasons: reasons,
    confoundingWarnings: warnings,
    loadState: "ready",
  };
}

export function normalizeTrainingResponses(input: {
  load?: LoadSpeedResponsePayload | null;
  threshold?: ThresholdSpeedResponsePayload | null;
  vo2?: Vo2SpeedResponsePayload | null;
  easy?: EasyVolumeSpeedResponsePayload | null;
  loadError?: string;
  thresholdError?: string;
  vo2Error?: string;
  easyError?: string;
  loadLoading?: boolean;
  thresholdLoading?: boolean;
  vo2Loading?: boolean;
  easyLoading?: boolean;
}): TrainingResponseVariable[] {
  const pending = (
    id: TrainingResponseId,
    title: string,
    description: string,
    unit: string,
    state: "loading" | "error",
    errorMessage?: string,
  ): TrainingResponseVariable => ({
    id,
    title,
    description,
    unit,
    status: null,
    spearmanRho: null,
    validBlockCount: null,
    possibleBlockCount: null,
    excludedBlockCount: null,
    leaveOneOutMinRho: null,
    leaveOneOutMaxRho: null,
    directionStable: null,
    qualityReasons: [],
    confoundingWarnings: [],
    loadState: state,
    errorMessage,
  });

  const loadRow = input.loadLoading
    ? pending("load", "Samlet treningsbelastning", "Gjennomsnittlig ukentlig TSS.", "TSS per uke", "loading")
    : input.loadError
      ? pending("load", "Samlet treningsbelastning", "Gjennomsnittlig ukentlig TSS.", "TSS per uke", "error", input.loadError)
      : fromCorrelation(
          "load",
          "Samlet treningsbelastning",
          "Gjennomsnittlig ukentlig TSS.",
          "TSS per uke",
          input.load,
          input.load?.correlation,
          [],
        );

  const thresholdWarnings = [
    ...warningsFromAssociation("threshold-load", input.threshold?.load_confounding, (rho) =>
      confoundingText("load", "terskeløkter", rho),
    ),
    ...(input.threshold && associationUnavailable(input.threshold.load_confounding)
      ? [{ id: "threshold-load-missing", text: "Samvariasjon med andre treningsvariabler kunne ikke vurderes." }]
      : []),
  ];
  const thresholdRow = input.thresholdLoading
    ? pending("threshold", "Terskeltrening", "Antall terskeløkter i belastningsperioden.", "økter", "loading")
    : input.thresholdError
      ? pending("threshold", "Terskeltrening", "Antall terskeløkter i belastningsperioden.", "økter", "error", input.thresholdError)
      : fromCorrelation(
          "threshold",
          "Terskeltrening",
          "Antall terskeløkter i belastningsperioden.",
          "økter",
          input.threshold,
          input.threshold?.correlation,
          thresholdWarnings,
          input.threshold?.quality_reasons.filter((reason) => reason.startsWith("HIGH_") || reason.includes("CLASSIFICATION")) || [],
        );

  const vo2Warnings = [
    ...warningsFromAssociation("vo2-load", input.vo2?.load_confounding, (rho) =>
      confoundingText("load", "VO2-økter", rho),
    ),
    ...warningsFromAssociation("vo2-threshold", input.vo2?.threshold_confounding, (rho) =>
      rho > 0
        ? "Antall VO2-intervaller og terskeløkter varierte mye sammen."
        : "Antall VO2-intervaller og terskeløkter varierte mye, men i motsatt retning.",
    ),
    ...(input.vo2 &&
    (associationUnavailable(input.vo2.load_confounding) || associationUnavailable(input.vo2.threshold_confounding))
      ? [{ id: "vo2-missing", text: "Samvariasjon med andre treningsvariabler kunne ikke vurderes." }]
      : []),
  ];
  const vo2Row = input.vo2Loading
    ? pending("vo2", "VO2-intervaller", "Antall VO2-økter i belastningsperioden.", "økter", "loading")
    : input.vo2Error
      ? pending("vo2", "VO2-intervaller", "Antall VO2-økter i belastningsperioden.", "økter", "error", input.vo2Error)
      : fromCorrelation(
          "vo2",
          "VO2-intervaller",
          "Antall VO2-økter i belastningsperioden.",
          "økter",
          input.vo2,
          input.vo2?.correlation,
          vo2Warnings,
          input.vo2?.quality_reasons.filter((reason) => reason.startsWith("HIGH_") || reason.includes("CLASSIFICATION")) || [],
        );

  const easyWarnings = input.easy
    ? [
        ...warningsFromAssociation("easy-load", input.easy.associations?.average_weekly_tss, (rho) =>
          rho > 0
            ? "Perioder med mer rolig løpsvolum hadde også høyere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse."
            : "Perioder med mer rolig løpsvolum hadde også lavere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse.",
        ),
        ...warningsFromAssociation("easy-volume", input.easy.associations?.total_running_minutes, () =>
          confoundingText("volume", "rolig volum", 1),
        ),
        ...warningsFromAssociation("easy-threshold", input.easy.associations?.threshold_session_count, (rho) =>
          rho > 0
            ? "Rolig løpsvolum og antall terskeløkter varierte mye sammen."
            : "Rolig løpsvolum og antall terskeløkter varierte mye, men i motsatt retning.",
        ),
        ...warningsFromAssociation("easy-vo2", input.easy.associations?.vo2_session_count, (rho) =>
          rho > 0
            ? "Rolig løpsvolum og antall VO2-økter varierte mye sammen."
            : "Rolig løpsvolum og antall VO2-økter varierte mye, men i motsatt retning.",
        ),
        ...(Object.values(input.easy.associations || {}).some((association) => associationUnavailable(association))
          ? [{ id: "easy-missing", text: "Samvariasjon med andre treningsvariabler kunne ikke vurderes." }]
          : []),
      ]
    : [];
  const easyRow = input.easyLoading
    ? pending(
        "easy",
        "Rolig løpsvolum",
        "Gjennomsnittlig ukentlig varighet i klassifiserte rolige løpeøkter.",
        "minutter per uke",
        "loading",
      )
    : input.easyError
      ? pending(
          "easy",
          "Rolig løpsvolum",
          "Gjennomsnittlig ukentlig varighet i klassifiserte rolige løpeøkter.",
          "minutter per uke",
          "error",
          input.easyError,
        )
      : fromCorrelation(
          "easy",
          "Rolig løpsvolum",
          "Gjennomsnittlig ukentlig varighet i klassifiserte rolige løpeøkter.",
          "minutter per uke",
          input.easy,
          input.easy?.correlation,
          easyWarnings,
          input.easy?.quality_reasons.filter(
            (reason) => reason.startsWith("HIGH_") || reason.includes("CLASSIFICATION") || reason.includes("UNDERESTIMATED"),
          ) || [],
        );

  const longRow = input.easyLoading
    ? pending("long", "Langturer", "Samlet antall minutter i klassifiserte langturer i belastningsperioden.", "minutter", "loading")
    : input.easyError
      ? pending(
          "long",
          "Langturer",
          "Samlet antall minutter i klassifiserte langturer i belastningsperioden.",
          "minutter",
          "error",
          input.easyError,
        )
      : fromCorrelation(
          "long",
          "Langturer",
          "Samlet antall minutter i klassifiserte langturer i belastningsperioden.",
          "minutter",
          input.easy,
          input.easy?.long_aerobic_correlation,
          [],
        );

  return [loadRow, thresholdRow, vo2Row, easyRow, longRow];
}

export function insufficientSummary(variable: TrainingResponseVariable) {
  if (variable.loadState === "idle") return "Ikke beregnet";
  if (variable.validBlockCount != null && variable.validBlockCount < MIN_BLOCKS) {
    return `${variable.validBlockCount} av ${MIN_BLOCKS} nødvendige analyseperioder`;
  }
  return "For lite datagrunnlag";
}

function ComparisonBlock({
  title,
  baseline,
  selected,
  loadIndependent,
  baselineBlocks,
  selectedBlocks,
  blocksComparable,
  onRetryBaseline,
}: {
  title: string;
  baseline: TrainingResponseVariable;
  selected: TrainingResponseVariable;
  loadIndependent: boolean;
  baselineBlocks: string[];
  selectedBlocks: string[];
  blocksComparable: boolean;
  onRetryBaseline: () => void;
}) {
  const baselineValid = rowValid(baseline);
  const selectedValid = rowValid(selected);
  const bothReady = baseline.loadState === "ready" && selected.loadState === "ready";
  const delta = bothReady
    ? correlationDelta(baseline.spearmanRho, selected.spearmanRho, baselineValid, selectedValid)
    : null;
  const blockComparison = bothReady && blocksComparable ? compareBlockSets(baselineBlocks, selectedBlocks) : null;
  const notes = baselineValid && selectedValid
    ? sensitivityNotes({
        baselineRho: baseline.spearmanRho as number,
        selectedRho: selected.spearmanRho as number,
        baselineStable: baseline.directionStable,
        selectedStable: selected.directionStable,
        blocksIdentical: blockComparison ? blockComparison.identical : null,
      })
    : [];

  return (
    <div className="mt-2 space-y-1 text-xs text-slate-700">
      {loadIndependent ? (
        <p>Samlet treningsbelastning påvirkes ikke av klassifiseringsgrunnlaget.</p>
      ) : null}
      <div className="grid gap-2 sm:grid-cols-2">
        <div>
          <p className="font-medium">Standard</p>
          {baseline.loadState === "loading" ? <p>Laster…</p> : null}
          {baseline.loadState === "error" ? (
            <AnalysisError title={`Kunne ikke hente standard ${title.toLowerCase()}`} description={baseline.errorMessage} onRetry={onRetryBaseline} />
          ) : null}
          {baseline.loadState === "ready" ? (
            <>
              <p className="tabular-nums">{baselineValid ? formatRho(baseline.spearmanRho as number) : insufficientSummary(baseline)}</p>
              <CorrelationBar
                rho={baselineValid ? baseline.spearmanRho : null}
                label={`${title}, standard: ${baselineValid ? formatRho(baseline.spearmanRho as number) : insufficientSummary(baseline)}`}
              />
              <p>{baseline.validBlockCount ?? "—"} gyldige analyseperioder</p>
              {!baselineValid && baseline.qualityReasons[0] ? <p>{translateReason(baseline.qualityReasons[0])}</p> : null}
            </>
          ) : null}
        </div>
        <div>
          <p className="font-medium">Valgt</p>
          {selected.loadState === "loading" ? <p>Laster…</p> : null}
          {selected.loadState === "error" ? <p>API-feil</p> : null}
          {selected.loadState === "ready" ? (
            <>
              <p className="tabular-nums">{selectedValid ? formatRho(selected.spearmanRho as number) : insufficientSummary(selected)}</p>
              <CorrelationBar
                rho={selectedValid ? selected.spearmanRho : null}
                label={`${title}, valgt: ${selectedValid ? formatRho(selected.spearmanRho as number) : insufficientSummary(selected)}`}
              />
              <p>{selected.validBlockCount ?? "—"} gyldige analyseperioder</p>
              {!selectedValid && selected.qualityReasons[0] ? <p>{translateReason(selected.qualityReasons[0])}</p> : null}
            </>
          ) : null}
        </div>
      </div>
      {bothReady && delta == null ? (
        <p>Endring i ρ vises bare når begge analysene har gyldig korrelasjon.</p>
      ) : null}
      {delta != null ? <p className="tabular-nums">Endring i ρ: {formatRho(delta)}</p> : null}
      {bothReady && !baselineValid && selectedValid ? (
        <p>Standardanalysen mangler tilstrekkelig grunnlag.</p>
      ) : null}
      {bothReady && !selectedValid && baselineValid ? (
        <p>Den valgte analysen mangler tilstrekkelig grunnlag.</p>
      ) : null}
      {bothReady && !blocksComparable ? (
        <p>Blokkidentitet mangler i minst én av responsene, så periodeutvalget kan ikke sammenlignes direkte.</p>
      ) : null}
      {blockComparison ? (
        blockComparison.identical ? (
          <p>Periodene som inngår er de samme. Endringen er direkte sammenlignbar med hensyn til hvilke perioder som inngår.</p>
        ) : (
          <>
            <p>Analysene bygger på delvis forskjellige perioder. Endringen kan skyldes både klassifisering og datagrunnlag.</p>
            <p>
              Felles gyldige blokker: {blockComparison.sharedCount}. Nye gyldige blokker: {blockComparison.addedCount}.
              Bortfalte blokker: {blockComparison.removedCount}.
            </p>
          </>
        )
      ) : null}
      {notes.map((note) => (
        <p key={note}>{note}</p>
      ))}
    </div>
  );
}

function CorrelationBar({ rho, label }: { rho: number | null; label: string }) {
  const clamped = rho == null ? 0 : Math.max(-1, Math.min(1, rho));
  const width = `${Math.abs(clamped) * 50}%`;
  return (
    <div
      className="relative h-2 w-full rounded bg-slate-100"
      role="meter"
      aria-valuemin={-1}
      aria-valuemax={1}
      aria-valuenow={rho == null ? undefined : rho}
      aria-label={label}
      data-rho-side={rho == null ? "missing" : rho > 0 ? "positive" : rho < 0 ? "negative" : "zero"}
    >
      <div className="absolute left-1/2 top-0 h-2 w-px bg-slate-400" aria-hidden />
      {rho != null && rho > 0 ? (
        <div className="absolute left-1/2 top-0 h-2 rounded-r bg-slate-700" style={{ width }} data-bar="positive" />
      ) : null}
      {rho != null && rho < 0 ? (
        <div className="absolute top-0 h-2 rounded-l bg-slate-600" style={{ width, right: "50%" }} data-bar="negative" />
      ) : null}
    </div>
  );
}

function queryMessage(query: { isError: boolean; error: unknown }) {
  if (!query.isError) return undefined;
  return query.error instanceof Error ? query.error.message : "API-feil";
}

function thresholdTimeRow(
  query: { data?: ThresholdTimeResponsePayload; isLoading: boolean; isError: boolean; error: unknown },
  activated: boolean,
): TrainingResponseVariable {
  const description = "Registrert tid med puls nær historisk terskelpuls i alle relevante løpeturer.";
  const unit = "Minutter nær LT2 per uke";
  if (!activated) {
    return {
      id: "thresholdTime",
      title: "Tid nær terskelpuls",
      description,
      unit,
      status: null,
      spearmanRho: null,
      validBlockCount: null,
      possibleBlockCount: null,
      excludedBlockCount: null,
      leaveOneOutMinRho: null,
      leaveOneOutMaxRho: null,
      directionStable: null,
      qualityReasons: [],
      confoundingWarnings: [],
      loadState: "idle",
    };
  }
  if (query.isLoading) {
    return {
      id: "thresholdTime",
      title: "Tid nær terskelpuls",
      description,
      unit,
      status: null,
      spearmanRho: null,
      validBlockCount: null,
      possibleBlockCount: null,
      excludedBlockCount: null,
      leaveOneOutMinRho: null,
      leaveOneOutMaxRho: null,
      directionStable: null,
      qualityReasons: [],
      confoundingWarnings: [],
      loadState: "loading",
    };
  }
  if (query.isError) {
    return {
      id: "thresholdTime",
      title: "Tid nær terskelpuls",
      description,
      unit,
      status: null,
      spearmanRho: null,
      validBlockCount: null,
      possibleBlockCount: null,
      excludedBlockCount: null,
      leaveOneOutMinRho: null,
      leaveOneOutMaxRho: null,
      directionStable: null,
      qualityReasons: [],
      confoundingWarnings: [],
      loadState: "error",
      errorMessage: queryMessage(query),
    };
  }
  const warnings = query.data?.load_confounding?.high_load_confounding_risk
    ? [{
        id: "threshold-time-load",
        text: (query.data.load_confounding.spearman_rho ?? 0) < 0
          ? "Perioder med flere minutter nær terskelpuls hadde også lavere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse."
          : "Perioder med flere minutter nær terskelpuls hadde også høyere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse.",
      }]
    : [];
  return fromCorrelation(
    "thresholdTime",
    "Tid nær terskelpuls",
    description,
    unit,
    query.data,
    query.data?.correlation,
    warnings,
    query.data?.quality_reasons || [],
  );
}

function rowsFromQueries(
  loadQuery: { data?: LoadSpeedResponsePayload; isLoading: boolean; isError: boolean; error: unknown },
  thresholdQuery: { data?: ThresholdSpeedResponsePayload; isLoading: boolean; isError: boolean; error: unknown },
  vo2Query: { data?: Vo2SpeedResponsePayload; isLoading: boolean; isError: boolean; error: unknown },
  easyQuery: { data?: EasyVolumeSpeedResponsePayload; isLoading: boolean; isError: boolean; error: unknown },
  thresholdTimeQuery: { data?: ThresholdTimeResponsePayload; isLoading: boolean; isError: boolean; error: unknown },
  thresholdTimeActivated: boolean,
) {
  const rows = normalizeTrainingResponses({
    load: loadQuery.data,
    threshold: thresholdQuery.data,
    vo2: vo2Query.data,
    easy: easyQuery.data,
    loadLoading: loadQuery.isLoading,
    thresholdLoading: thresholdQuery.isLoading,
    vo2Loading: vo2Query.isLoading,
    easyLoading: easyQuery.isLoading,
    loadError: queryMessage(loadQuery),
    thresholdError: queryMessage(thresholdQuery),
    vo2Error: queryMessage(vo2Query),
    easyError: queryMessage(easyQuery),
  });
  const thresholdIndex = rows.findIndex((row) => row.id === "threshold");
  rows.splice(thresholdIndex + 1, 0, thresholdTimeRow(thresholdTimeQuery, thresholdTimeActivated));
  return rows;
}

function hasBlocks(blocks: SpeedResponseBlock[] | undefined) {
  return Array.isArray(blocks);
}

function rowValid(row: TrainingResponseVariable) {
  return row.status === "VALID" && row.spearmanRho != null;
}

function formatCoverage(value: number | null) {
  if (value == null) return "ikke beregnet";
  return `${new Intl.NumberFormat("nb-NO", { maximumFractionDigits: 1 }).format(value)} %`;
}

export default function TrainingResponseOverview() {
  const [targetHr, setTargetHr] = useState<(typeof HEART_RATES)[number]>(150);
  const [months, setMonths] = useState<(typeof MONTH_OPTIONS)[number]>(36);
  const [openId, setOpenId] = useState<TrainingResponseId | null>(null);
  const [methodOpen, setMethodOpen] = useState(false);
  const [manualReviews, setManualReviews] = useState(false);
  const [fitFallback, setFitFallback] = useState(false);
  const [compare, setCompare] = useState(false);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const [thresholdCompareBasis, setThresholdCompareBasis] = useState<"selected" | "baseline">("selected");
  const [vo2CompareBasis, setVo2CompareBasis] = useState<"selected" | "baseline">("selected");
  const [vo2Measure, setVo2Measure] = useState<"sessions" | "work">("sessions");
  const [thresholdTimeActivated, setThresholdTimeActivated] = useState(false);

  const alternative = manualReviews || fitFallback;
  const comparing = compare && alternative;
  const selectedBasis: ClassificationBasis = {
    useFitIntervalFallback: fitFallback,
    useManualSessionReviews: manualReviews,
  };

  const loadQuery = useLoadSpeedResponse(targetHr, months);
  const baselineThreshold = useThresholdSpeedResponse(targetHr, months, undefined, !alternative || comparing);
  const baselineVo2 = useVo2SpeedResponse(targetHr, months, undefined, !alternative || comparing);
  const baselineEasy = useEasyVolumeSpeedResponse(targetHr, months, undefined, !alternative || comparing);
  const selectedThreshold = useThresholdSpeedResponse(targetHr, months, undefined, alternative, selectedBasis);
  const selectedVo2 = useVo2SpeedResponse(targetHr, months, undefined, alternative, selectedBasis);
  const selectedEasy = useEasyVolumeSpeedResponse(targetHr, months, undefined, alternative, selectedBasis);

  const thresholdQuery = alternative ? selectedThreshold : baselineThreshold;
  const thresholdDoseQuery = comparing && thresholdCompareBasis === "baseline" ? baselineThreshold : thresholdQuery;
  const thresholdDoseBasis = comparing && thresholdCompareBasis === "baseline"
    ? basisLabel(false, false)
    : basisLabel(manualReviews, fitFallback);
  const vo2Query = alternative ? selectedVo2 : baselineVo2;
  const vo2DoseQuery = comparing && vo2CompareBasis === "baseline" ? baselineVo2 : vo2Query;
  const vo2Work = vo2DoseQuery.data?.work_duration_response || null;
  const vo2WorkView = vo2Measure === "work" && Boolean(vo2Work);
  const vo2DoseBasis = comparing && vo2CompareBasis === "baseline"
    ? basisLabel(false, false)
    : basisLabel(manualReviews, fitFallback);
  const easyQuery = alternative ? selectedEasy : baselineEasy;
  const thresholdTimeQuery = useThresholdTimeResponse(targetHr, months, undefined, thresholdTimeActivated);

  const rows = rowsFromQueries(loadQuery, thresholdQuery, vo2Query, easyQuery, thresholdTimeQuery, thresholdTimeActivated);
  const baselineRows = comparing
    ? rowsFromQueries(loadQuery, baselineThreshold, baselineVo2, baselineEasy, thresholdTimeQuery, thresholdTimeActivated)
    : rows;

  const allLoading = rows.filter((row) => row.loadState !== "idle").every((row) => row.loadState === "loading");
  if (allLoading) return <AnalysisSkeleton className="h-72" />;

  const manualGroups = groupManualSummaries([
    { source: "Terskeltrening", summary: thresholdQuery.data?.manual_session_review_summary },
    { source: "VO2-intervaller", summary: vo2Query.data?.manual_session_review_summary },
    { source: "Rolig løpsvolum og langturer", summary: easyQuery.data?.manual_session_review_summary },
  ]);
  const fitGroups = groupFitSummaries([
    { source: "Terskeltrening", summary: thresholdQuery.data?.interval_source_summary },
    { source: "VO2-intervaller", summary: vo2Query.data?.interval_source_summary },
    { source: "Rolig løpsvolum og langturer", summary: easyQuery.data?.interval_source_summary },
  ]);
  const fitUsed = fitGroups.some((group) => group.summary.fit_fallback_used_count > 0);
  const fitSummaryReady = fitFallback && fitGroups.length > 0;
  const manualChanged = manualGroups.some((group) => group.summary.classification_changed_count > 0);
  const manualSummaryReady = manualReviews && manualGroups.length > 0;

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">
        Hva henger sammen med din løpsfremgang?
        <InfoTooltip metric="speed_at_standardized_hr" />
      </h2>
      <p className="mt-1 text-xs text-slate-500">
        Se hvordan treningsmengde og forskjellige typer trening har samvariert med senere endringer i løpsfart
        ved samme puls.
      </p>
      <p className="mt-2 text-xs text-slate-500">{basisLabel(manualReviews, fitFallback)}</p>
      {fitSummaryReady && !fitUsed ? (
        <p className="mt-1 text-xs text-slate-500">
          FIT-reservekilden er aktivert, men ingen aktiviteter hadde tilstrekkelig FIT-grunnlag for å erstatte rundedata.
        </p>
      ) : null}
      {manualSummaryReady && !manualChanged ? (
        <p className="mt-1 text-xs text-slate-500">
          Dine vurderinger er aktivert, men ingen aktiviteter fikk endret klassifisering.
        </p>
      ) : null}
      {alternative && (selectedThreshold.isFetching || selectedVo2.isFetching || selectedEasy.isFetching) ? (
        <p className="mt-1 text-xs text-slate-500" role="status">Beregner valgt analysegrunnlag…</p>
      ) : null}

      <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Målpuls for treningsrespons">
        {HEART_RATES.map((hr) => (
          <button
            key={hr}
            type="button"
            aria-pressed={targetHr === hr}
            onClick={() => {
              setTargetHr(hr);
              setThresholdCompareBasis("selected");
              setVo2CompareBasis("selected");
            }}
            className={`rounded-md px-2 py-1 text-xs ${targetHr === hr ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
          >
            {hr} bpm
          </button>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label="Historikklengde for treningsrespons">
        {MONTH_OPTIONS.map((option) => (
          <button
            key={option}
            type="button"
            aria-pressed={months === option}
            onClick={() => {
              setMonths(option);
              setThresholdCompareBasis("selected");
              setVo2CompareBasis("selected");
            }}
            className={`rounded-md px-2 py-1 text-xs ${months === option ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
          >
            {option} mnd
          </button>
        ))}
      </div>

      <div className="mt-3 rounded-lg border border-slate-200 p-3">
        <p className="text-xs font-medium text-slate-800">Analysegrunnlag</p>
        <label className="mt-2 flex items-start gap-2 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={manualReviews}
            onChange={(event) => {
              const next = event.target.checked;
              setManualReviews(next);
              if (!next && !fitFallback) setCompare(false);
            }}
          />
          <span>
            Bruk mine vurderinger av økttype
            <span className="mt-0.5 block text-slate-500">Bruk økttypene du selv har bekreftet eller korrigert.</span>
          </span>
        </label>
        <label className="mt-2 flex items-start gap-2 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={fitFallback}
            onChange={(event) => {
              const next = event.target.checked;
              setFitFallback(next);
              if (!next && !manualReviews) setCompare(false);
            }}
          />
          <span>
            Bruk FIT-data ved manglende intervallinformasjon
            <span className="mt-0.5 block text-slate-500">
              Undersøk hastighetsdata fra aktiviteten når registrerte runder gir utilstrekkelig informasjon om intervaller.
            </span>
          </span>
        </label>
        <label className="mt-2 flex items-start gap-2 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={comparing}
            disabled={!alternative}
            onChange={(event) => {
              setCompare(event.target.checked);
              setThresholdCompareBasis("selected");
              setVo2CompareBasis("selected");
            }}
          />
          <span>
            Sammenlign med standardanalysen
            <span className="mt-0.5 block text-slate-500">
              Se hvordan resultatet endres sammenlignet med den ordinære automatiske klassifiseringen.
            </span>
          </span>
        </label>
      </div>

      <div className="mt-3 space-y-1 text-xs text-slate-600">
        <p>Positive verdier betyr at perioder med mer av denne treningsformen oftere har vært forbundet med større fremgang i løpsfart.</p>
        <p>Negative verdier betyr at perioder med mer av denne treningsformen har vært forbundet med mindre fremgang eller større tilbakegang.</p>
        <p>Verdier nær null viser liten monoton sammenheng i det tilgjengelige datagrunnlaget.</p>
        <p>
          Koeffisienten er Spearmans rangkorrelasjon. +0,60 betyr ikke 60 prosent bedre resultat.
          <InfoTooltip metric="spearman" />
        </p>
      </div>

      <ul className="mt-4 space-y-3">
        {rows.map((row) => {
          const open = openId === row.id;
          const valid = row.status === "VALID" && row.spearmanRho != null;
          return (
            <li key={row.id} className="rounded-lg border border-slate-200 px-3 py-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="text-sm font-medium text-slate-900">{row.title}</p>
                  <p className="text-xs text-slate-500">{row.description}</p>
                </div>
                <p className="text-sm font-semibold tabular-nums text-slate-900">
                  {row.loadState === "loading"
                    ? "Laster…"
                    : row.loadState === "error"
                      ? "API-feil"
                      : valid
                        ? formatRho(row.spearmanRho as number)
                        : insufficientSummary(row)}
                </p>
              </div>

              {row.id === "thresholdTime" && !thresholdTimeActivated ? (
                <button
                  type="button"
                  className="mt-2 rounded-md bg-slate-900 px-2 py-1 text-xs font-medium text-white"
                  onClick={() => setThresholdTimeActivated(true)}
                >
                  Beregn historisk tid nær terskelpuls
                </button>
              ) : null}

              {row.loadState === "error" ? (
                <AnalysisError
                  title={`Kunne ikke hente ${row.title.toLowerCase()}`}
                  description={row.errorMessage}
                  onRetry={() => {
                    if (row.id === "load") loadQuery.refetch();
                    if (row.id === "threshold") thresholdQuery.refetch();
                    if (row.id === "vo2") vo2Query.refetch();
                    if (row.id === "easy" || row.id === "long") easyQuery.refetch();
                    if (row.id === "thresholdTime") thresholdTimeQuery.refetch();
                  }}
                />
              ) : null}

              {comparing ? (
                <ComparisonBlock
                  title={row.title}
                  baseline={baselineRows.find((item) => item.id === row.id) as TrainingResponseVariable}
                  selected={row}
                  loadIndependent={row.id === "load" || row.id === "thresholdTime"}
                  baselineBlocks={
                    row.id === "load"
                      ? loadBlockIds(loadQuery.data)
                      : includedBlockIds(
                          blocksFor(row.id, loadQuery.data, baselineThreshold.data, baselineVo2.data, baselineEasy.data, thresholdTimeQuery.data),
                          validityFor(row.id),
                        )
                  }
                  selectedBlocks={
                    row.id === "load"
                      ? loadBlockIds(loadQuery.data)
                      : includedBlockIds(
                          blocksFor(row.id, loadQuery.data, thresholdQuery.data, vo2Query.data, easyQuery.data, thresholdTimeQuery.data),
                          validityFor(row.id),
                        )
                  }
                  blocksComparable={
                    row.id === "load"
                      ? hasBlocks(loadQuery.data?.blocks)
                      : hasBlocks(blocksFor(row.id, loadQuery.data, baselineThreshold.data, baselineVo2.data, baselineEasy.data, thresholdTimeQuery.data))
                        && hasBlocks(blocksFor(row.id, loadQuery.data, thresholdQuery.data, vo2Query.data, easyQuery.data, thresholdTimeQuery.data))
                  }
                  onRetryBaseline={() => {
                    if (row.id === "threshold") baselineThreshold.refetch();
                    if (row.id === "vo2") baselineVo2.refetch();
                    if (row.id === "easy" || row.id === "long") baselineEasy.refetch();
                  }}
                />
              ) : null}

              {row.loadState === "ready" ? (
                <>
                  <div className="mt-2">
                    <CorrelationBar
                      rho={valid ? row.spearmanRho : null}
                      label={
                        valid
                          ? `${row.title}: korrelasjon ${formatRho(row.spearmanRho as number)}`
                          : `${row.title}: ${insufficientSummary(row)}`
                      }
                    />
                  </div>
                  <p className="mt-2 text-xs text-slate-600">
                    {row.validBlockCount ?? "—"} gyldige analyseperioder
                    {row.possibleBlockCount != null ? ` av ${row.possibleBlockCount} mulige` : ""}
                    {" · "}
                    {stabilityLabel(row.directionStable)}
                    <InfoTooltip metric="observations_analysis_blocks" />
                    <InfoTooltip metric="data_basis_training_response" />
                  </p>
                  {row.confoundingWarnings.find((warning) => !warning.id.endsWith("missing")) ? (
                    <p className="mt-1 text-xs text-slate-600">
                      {row.confoundingWarnings.find((warning) => !warning.id.endsWith("missing"))?.text}
                    </p>
                  ) : null}
                  {!valid && row.qualityReasons.length > 0 ? (
                    <p className="mt-1 text-xs text-slate-500">{translateReason(row.qualityReasons[0])}</p>
                  ) : null}
                  <button
                    type="button"
                    className="mt-2 text-xs font-medium text-slate-700 underline"
                    aria-expanded={open}
                    onClick={() => setOpenId(open ? null : row.id)}
                  >
                    {open ? `Skjul detaljer for ${row.title}` : `Vis detaljer for ${row.title}`}
                  </button>
                  {open ? (
                    <div className="mt-2 space-y-1 text-xs text-slate-700">
                      {row.id === "vo2" && vo2Work ? (
                        <fieldset className="mb-2">
                          <legend className="font-medium text-slate-800">Mål</legend>
                          <label className="mr-3">
                            <input
                              type="radio"
                              name="vo2-measure"
                              checked={vo2Measure === "sessions"}
                              onChange={() => setVo2Measure("sessions")}
                            />{" "}
                            Antall økter
                          </label>
                          <label>
                            <input
                              type="radio"
                              name="vo2-measure"
                              checked={vo2Measure === "work"}
                              onChange={() => setVo2Measure("work")}
                            />{" "}
                            Samlet arbeidstid
                          </label>
                        </fieldset>
                      ) : null}
                      <p>Hva som måles: {row.id === "vo2" && vo2WorkView ? "Samlet dokumentert høyintensiv arbeidstid i belastningsperioden." : row.description}</p>
                      <p>Måleenhet: {row.id === "vo2" && vo2WorkView ? "minutter per uke" : row.unit}</p>
                      <p>Mulige analyseblokker: {row.possibleBlockCount ?? "—"}</p>
                      <p>Gyldige analyseblokker: {row.id === "vo2" && vo2WorkView ? vo2Work?.valid_block_count ?? "—" : row.validBlockCount ?? "—"}</p>
                      <p>Ekskluderte analyseblokker: {row.id === "vo2" && vo2WorkView ? vo2Work?.excluded_block_count ?? "—" : row.excludedBlockCount ?? "—"}</p>
                      <p>
                        Spearman-korrelasjon:{" "}
                        {row.id === "vo2" && vo2WorkView
                          ? vo2Work?.correlation.status === "VALID" && vo2Work.correlation.spearman_rho != null
                            ? formatRho(vo2Work.correlation.spearman_rho)
                            : "Ikke beregnet"
                          : valid
                            ? formatRho(row.spearmanRho as number)
                            : "Ikke beregnet"}
                      </p>
                      <p>
                        Sensitivitetsintervall:{" "}
                        {row.id === "vo2" && vo2WorkView
                          ? vo2Work?.correlation.leave_one_out_min_rho != null && vo2Work.correlation.leave_one_out_max_rho != null
                            ? `Korrelasjonen varierte fra ${formatRho(vo2Work.correlation.leave_one_out_min_rho)} til ${formatRho(vo2Work.correlation.leave_one_out_max_rho)}.`
                            : "Ikke vurdert"
                          : row.leaveOneOutMinRho != null && row.leaveOneOutMaxRho != null
                            ? `Korrelasjonen varierte fra ${formatRho(row.leaveOneOutMinRho)} til ${formatRho(row.leaveOneOutMaxRho)}.`
                            : "Ikke vurdert"}
                      </p>
                      <p title="Vi har undersøkt om sammenhengen beholder samme retning når én analyseperiode om gangen fjernes.">
                        Stabilitet: {stabilityLabel(row.id === "vo2" && vo2WorkView ? vo2Work?.correlation.direction_stable ?? null : row.directionStable)}
                        <InfoTooltip metric="stability" />
                        <InfoTooltip metric="leave_one_out" />
                      </p>
                      <p className="text-slate-500">
                        Vi har undersøkt om sammenhengen beholder samme retning når én analyseperiode om gangen fjernes.
                        Intervallet er ikke et statistisk konfidensintervall.
                      </p>
                      {(row.id === "vo2" && vo2WorkView
                        ? [...(vo2Work?.correlation.quality_reasons || []), ...(vo2Work?.quality_flags || [])]
                        : row.qualityReasons
                      ).length > 0 ? (
                        <ul className="list-disc pl-4">
                          {(row.id === "vo2" && vo2WorkView
                            ? [...(vo2Work?.correlation.quality_reasons || []), ...(vo2Work?.quality_flags || [])]
                            : row.qualityReasons
                          ).map((reason) => (
                            <li key={reason}>{translateReason(reason)}</li>
                          ))}
                        </ul>
                      ) : (
                        <p>Ingen dokumenterte kvalitetsbegrensninger i denne responsen.</p>
                      )}
                      {row.confoundingWarnings.length > 0 ? (
                        <ul className="list-disc pl-4">
                          {row.confoundingWarnings.map((warning) => (
                            <li key={warning.id}>{warning.text}</li>
                          ))}
                        </ul>
                      ) : (
                        <p>Samvariasjon med andre treningsvariabler er ikke rapportert for denne variabelen.</p>
                      )}
                      <TrainingResponseScatter
                        key={`${row.id}-${targetHr}-${months}-${row.id === "vo2" ? vo2Measure : "default"}`}
                        variable={row.id}
                        title={row.title}
                        targetHr={targetHr}
                        exposure={
                          row.id === "vo2" && vo2WorkView
                            ? {
                                key: "high_intensity_work_minutes_per_week",
                                axisTitle: "Høyintensiv arbeidstid, minutter per uke",
                                valueLabel: "Høyintensiv arbeidstid",
                                integer: false,
                              }
                            : undefined
                        }
                        validity={row.id === "vo2" && vo2WorkView ? "high_intensity_work_valid" : undefined}
                        comparisonBasis={
                          row.id === "threshold"
                            ? thresholdCompareBasis
                            : row.id === "vo2"
                              ? vo2CompareBasis
                              : undefined
                        }
                        onComparisonBasisChange={
                          row.id === "threshold"
                            ? setThresholdCompareBasis
                            : row.id === "vo2"
                              ? setVo2CompareBasis
                              : undefined
                        }
                        selected={{
                          blocks: blocksFor(row.id, loadQuery.data, thresholdQuery.data, vo2Query.data, easyQuery.data, thresholdTimeQuery.data),
                          spearmanRho: row.id === "vo2" && vo2WorkView
                            ? vo2Query.data?.work_duration_response?.correlation.spearman_rho ?? null
                            : row.spearmanRho,
                          status: row.id === "vo2" && vo2WorkView
                            ? vo2Query.data?.work_duration_response?.correlation.status ?? null
                            : row.status,
                          validBlockCount: row.id === "vo2" && vo2WorkView
                            ? vo2Query.data?.work_duration_response?.valid_block_count ?? null
                            : row.validBlockCount,
                          qualityReasons: row.id === "vo2" && vo2WorkView
                            ? (vo2Query.data?.work_duration_response?.correlation.quality_reasons || []).map((reason) => translateReason(reason))
                            : row.qualityReasons.map((reason) => translateReason(reason)),
                        }}
                        baseline={comparing ? {
                          blocks: blocksFor(
                            row.id,
                            loadQuery.data,
                            baselineThreshold.data,
                            baselineVo2.data,
                            baselineEasy.data,
                            thresholdTimeQuery.data,
                          ),
                          spearmanRho: row.id === "vo2" && vo2WorkView
                            ? baselineVo2.data?.work_duration_response?.correlation.spearman_rho ?? null
                            : (baselineRows.find((item) => item.id === row.id) as TrainingResponseVariable).spearmanRho,
                          status: row.id === "vo2" && vo2WorkView
                            ? baselineVo2.data?.work_duration_response?.correlation.status ?? null
                            : (baselineRows.find((item) => item.id === row.id) as TrainingResponseVariable).status,
                          validBlockCount: row.id === "vo2" && vo2WorkView
                            ? baselineVo2.data?.work_duration_response?.valid_block_count ?? null
                            : (baselineRows.find((item) => item.id === row.id) as TrainingResponseVariable).validBlockCount,
                          qualityReasons: row.id === "vo2" && vo2WorkView
                            ? (baselineVo2.data?.work_duration_response?.correlation.quality_reasons || []).map((reason) => translateReason(reason))
                            : (baselineRows.find((item) => item.id === row.id) as TrainingResponseVariable).qualityReasons.map((reason) => translateReason(reason)),
                        } : undefined}
                      />
                      {row.id === "load" ? (
                        <LoadDoseResponse
                          key={`dose-${targetHr}-${months}`}
                          doseResponse={loadQuery.data?.dose_response}
                          validBlockCount={loadQuery.data?.valid_block_count}
                          individualLoadRanges={loadQuery.data?.individual_load_ranges}
                        />
                      ) : null}
                      {row.id === "threshold" ? (
                        <ThresholdDoseResponse
                          key={`threshold-dose-${targetHr}-${months}-${thresholdCompareBasis}`}
                          doseResponse={thresholdDoseQuery.data?.dose_response}
                          loadConfounding={thresholdDoseQuery.data?.load_confounding}
                          analysisBasis={thresholdDoseBasis}
                          individualFrequencyRanges={thresholdDoseQuery.data?.individual_frequency_ranges}
                        />
                      ) : null}
                      {row.id === "thresholdTime" ? (
                        <ThresholdTimeDoseResponse payload={thresholdTimeQuery.data} />
                      ) : null}
                      {row.id === "vo2" && !vo2WorkView ? (
                        <Vo2DoseResponse
                          key={`vo2-dose-${targetHr}-${months}-${vo2CompareBasis}`}
                          doseResponse={vo2DoseQuery.data?.dose_response}
                          loadConfounding={vo2DoseQuery.data?.load_confounding}
                          thresholdConfounding={vo2DoseQuery.data?.threshold_confounding}
                          analysisBasis={vo2DoseBasis}
                          individualFrequencyRanges={vo2DoseQuery.data?.individual_frequency_ranges}
                        />
                      ) : null}
                      {row.id === "vo2" ? (
                        <Vo2WorkDurationResponse payload={vo2Work} showDoseResponse={vo2WorkView} />
                      ) : null}
                    </div>
                  ) : null}
                </>
              ) : null}
            </li>
          );
        })}
      </ul>

      {comparing ? (
        <p className="mt-3 text-xs text-slate-500">
          Markeringene er operative og bygger ikke på statistisk signifikanstesting. En liten endring betyr ikke at sammenhengen er sikker.
        </p>
      ) : null}

      {alternative ? (
        <>
          <button
            type="button"
            className="mt-4 block text-xs font-medium text-slate-700 underline"
            aria-expanded={diagnosticsOpen}
            onClick={() => setDiagnosticsOpen((open) => !open)}
          >
            {diagnosticsOpen ? "Skjul hva som ble endret i datagrunnlaget" : "Hva ble endret i datagrunnlaget?"}
          </button>
          {diagnosticsOpen ? (
            <div className="mt-2 space-y-3 text-xs text-slate-700">
              <p>
                Manuelle vurderinger telles blant unike løpeaktiviteter i belastningsperiodene.
                FIT-diagnostikken telles blant evaluerte løpeaktiviteter i analysevinduet.
                Tallene summeres ikke på tvers av analysene.
              </p>
              {manualReviews ? (
                manualGroups.length > 0 ? (
                  manualGroups.map((group) => (
                    <div key={`manual-${group.source}`}>
                      <p className="font-medium">Manuelle vurderinger · {group.source}</p>
                      <p>Vurderte aktiviteter: {group.summary.reviewed_activity_count}</p>
                      <p>Bekreftede aktiviteter: {group.summary.confirmed_activity_count}</p>
                      <p>Korrigerte aktiviteter: {group.summary.corrected_activity_count}</p>
                      <p>Aktiviteter med endret klassifisering: {group.summary.classification_changed_count}</p>
                      <p>Dekning av manuelle vurderinger: {formatCoverage(group.summary.manual_review_coverage_pct)}</p>
                      <p>
                        Manuelt klassifisert uten historiske terskler:{" "}
                        {group.summary.manual_classified_without_thresholds_count}
                      </p>
                    </div>
                  ))
                ) : (
                  <p>Oppsummering av manuelle vurderinger er ikke tilgjengelig ennå.</p>
                )
              ) : null}
              {fitFallback ? (
                fitGroups.length > 0 ? (
                  fitGroups.map((group) => (
                    <div key={`fit-${group.source}`}>
                      <p className="font-medium">FIT-reservekilde · {group.source}</p>
                      <p>Evaluerte aktiviteter: {group.summary.evaluated_activity_count}</p>
                      <p>FIT-analyse forsøkt: {group.summary.fit_fallback_attempted_count}</p>
                      <p>Aktiviteter der FIT-strukturen ble valgt: {group.summary.fit_fallback_used_count}</p>
                      <p>FIT utilgjengelig: {group.summary.fit_unavailable_count}</p>
                      <p>FIT avvist på kvalitet: {group.summary.fit_quality_rejected_count}</p>
                      <p>FIT-behandlingsfeil: {group.summary.fit_processing_error_count}</p>
                      <p>Antall valgte FIT-strukturer er ikke det samme som antall endrede klassifiseringer.</p>
                    </div>
                  ))
                ) : (
                  <p>Oppsummering av FIT-reservekilden er ikke tilgjengelig ennå.</p>
                )
              ) : null}
            </div>
          ) : null}
        </>
      ) : null}

      <button
        type="button"
        className="mt-4 block text-xs font-medium text-slate-700 underline"
        aria-expanded={methodOpen}
        onClick={() => setMethodOpen((open) => !open)}
      >
        {methodOpen ? "Skjul hvordan treningsresponsen beregnes" : "Slik beregnes treningsresponsen"}
      </button>
      {methodOpen ? (
        <div className="mt-2 space-y-1 text-xs text-slate-600">
          <p>Hver analyseperiode er bygget opp av 21 dager med måling av utgangspunkt, 28 dager med registrering av trening og 21 dager med måling av etterfølgende nivå.</p>
          <p>Prestasjonen måles gjennom endring i observert løpsfart ved samme puls.</p>
          <p>
            Hvis du løper raskere ved {targetHr} i puls etter treningsperioden, registreres dette som positiv utvikling.
          </p>
          <p>Hver analyseblokk er 70 dager. Analyseblokkene overlapper ikke. Minst åtte gyldige blokker kreves.</p>
          <p>Treningsvariablene kan påvirkes av hverandre. Analysene kan bygge på forskjellige utvalg av godkjente blokker.</p>
          <p>Søvn, sykdom, restitusjon, sesong og andre forhold kan påvirke resultatene.</p>
          <p>Analysen viser historiske sammenhenger. Den kan ikke alene fastslå hvilken trening som forårsaket fremgangen.</p>
        </div>
      ) : null}

      <TrainingResponseEvidence targetHrBpm={targetHr} months={months} basis={selectedBasis} />
      <RecoveryAnalysisCoverage targetHrBpm={targetHr} basis={selectedBasis} />
      <SleepSpeedResponse targetHrBpm={targetHr} />
      <HrvSpeedResponse targetHrBpm={targetHr} />
      <RestingHrSpeedResponse targetHrBpm={targetHr} />
      <QualitySessionSpacing targetHrBpm={targetHr} basis={selectedBasis} />
    </section>
  );
}
