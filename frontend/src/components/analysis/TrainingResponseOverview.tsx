"use client";

import { useState } from "react";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import {
  useEasyVolumeSpeedResponse,
  useLoadSpeedResponse,
  useThresholdSpeedResponse,
  useVo2SpeedResponse,
} from "@/hooks/useAnalysisWorkspace";
import type {
  EasyVolumeSpeedResponsePayload,
  LoadSpeedResponsePayload,
  SpeedResponseAssociation,
  SpeedResponseCorrelation,
  ThresholdSpeedResponsePayload,
  Vo2SpeedResponsePayload,
} from "@/types/analysis";

const HEART_RATES = [120, 130, 140, 150, 160, 170] as const;
const MONTH_OPTIONS = [24, 36] as const;
const MIN_BLOCKS = 8;

export type TrainingResponseId = "load" | "threshold" | "vo2" | "easy" | "long";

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
  loadState: "loading" | "error" | "ready";
  errorMessage?: string;
}

const REASON_LABELS: Record<string, string> = {
  INSUFFICIENT_BLOCKS: "For få godkjente analyseblokker",
  INSUFFICIENT_LOAD_LEVELS: "For liten variasjon i treningsmengde",
  INSUFFICIENT_THRESHOLD_LEVELS: "For liten variasjon i antall terskeløkter",
  INSUFFICIENT_VO2_LEVELS: "For liten variasjon i antall VO2-økter",
  INSUFFICIENT_EASY_VOLUME_LEVELS: "For liten variasjon i rolig løpsvolum",
  INSUFFICIENT_LONG_AEROBIC_LEVELS: "For liten variasjon i langturer",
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
  payload: LoadSpeedResponsePayload | null | undefined,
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
  if (variable.validBlockCount != null && variable.validBlockCount < MIN_BLOCKS) {
    return `${variable.validBlockCount} av ${MIN_BLOCKS} nødvendige analyseperioder`;
  }
  return "For lite datagrunnlag";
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

export default function TrainingResponseOverview() {
  const [targetHr, setTargetHr] = useState<(typeof HEART_RATES)[number]>(150);
  const [months, setMonths] = useState<(typeof MONTH_OPTIONS)[number]>(36);
  const [openId, setOpenId] = useState<TrainingResponseId | null>(null);
  const [methodOpen, setMethodOpen] = useState(false);

  const loadQuery = useLoadSpeedResponse(targetHr, months);
  const thresholdQuery = useThresholdSpeedResponse(targetHr, months);
  const vo2Query = useVo2SpeedResponse(targetHr, months);
  const easyQuery = useEasyVolumeSpeedResponse(targetHr, months);

  const rows = normalizeTrainingResponses({
    load: loadQuery.data,
    threshold: thresholdQuery.data,
    vo2: vo2Query.data,
    easy: easyQuery.data,
    loadLoading: loadQuery.isLoading,
    thresholdLoading: thresholdQuery.isLoading,
    vo2Loading: vo2Query.isLoading,
    easyLoading: easyQuery.isLoading,
    loadError: loadQuery.isError ? (loadQuery.error instanceof Error ? loadQuery.error.message : "API-feil") : undefined,
    thresholdError: thresholdQuery.isError
      ? thresholdQuery.error instanceof Error
        ? thresholdQuery.error.message
        : "API-feil"
      : undefined,
    vo2Error: vo2Query.isError ? (vo2Query.error instanceof Error ? vo2Query.error.message : "API-feil") : undefined,
    easyError: easyQuery.isError ? (easyQuery.error instanceof Error ? easyQuery.error.message : "API-feil") : undefined,
  });

  const allLoading = rows.every((row) => row.loadState === "loading");
  if (allLoading) return <AnalysisSkeleton className="h-72" />;

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">Hva henger sammen med din løpsfremgang?</h2>
      <p className="mt-1 text-xs text-slate-500">
        Se hvordan treningsmengde og forskjellige typer trening har samvariert med senere endringer i løpsfart
        ved samme puls.
      </p>
      <p className="mt-2 text-xs text-slate-500">
        Analysen bruker automatisk klassifisering uten valgfri FIT-reservekilde. Valg av alternative
        klassifiseringsgrunnlag kommer senere.
      </p>

      <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Målpuls for treningsrespons">
        {HEART_RATES.map((hr) => (
          <button
            key={hr}
            type="button"
            aria-pressed={targetHr === hr}
            onClick={() => setTargetHr(hr)}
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
            onClick={() => setMonths(option)}
            className={`rounded-md px-2 py-1 text-xs ${months === option ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
          >
            {option} mnd
          </button>
        ))}
      </div>

      <div className="mt-3 space-y-1 text-xs text-slate-600">
        <p>Positive verdier betyr at perioder med mer av denne treningsformen oftere har vært forbundet med større fremgang i løpsfart.</p>
        <p>Negative verdier betyr at perioder med mer av denne treningsformen har vært forbundet med mindre fremgang eller større tilbakegang.</p>
        <p>Verdier nær null viser liten monoton sammenheng i det tilgjengelige datagrunnlaget.</p>
        <p>Koeffisienten er Spearmans rangkorrelasjon. +0,60 betyr ikke 60 prosent bedre resultat.</p>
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

              {row.loadState === "error" ? (
                <AnalysisError
                  title={`Kunne ikke hente ${row.title.toLowerCase()}`}
                  description={row.errorMessage}
                  onRetry={() => {
                    if (row.id === "load") loadQuery.refetch();
                    if (row.id === "threshold") thresholdQuery.refetch();
                    if (row.id === "vo2") vo2Query.refetch();
                    if (row.id === "easy" || row.id === "long") easyQuery.refetch();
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
                      <p>Hva som måles: {row.description}</p>
                      <p>Måleenhet: {row.unit}</p>
                      <p>Mulige analyseblokker: {row.possibleBlockCount ?? "—"}</p>
                      <p>Gyldige analyseblokker: {row.validBlockCount ?? "—"}</p>
                      <p>Ekskluderte analyseblokker: {row.excludedBlockCount ?? "—"}</p>
                      <p>Spearman-korrelasjon: {valid ? formatRho(row.spearmanRho as number) : "Ikke beregnet"}</p>
                      <p>
                        Sensitivitetsintervall:{" "}
                        {row.leaveOneOutMinRho != null && row.leaveOneOutMaxRho != null
                          ? `Korrelasjonen varierte fra ${formatRho(row.leaveOneOutMinRho)} til ${formatRho(row.leaveOneOutMaxRho)}.`
                          : "Ikke vurdert"}
                      </p>
                      <p title="Vi har undersøkt om sammenhengen beholder samme retning når én analyseperiode om gangen fjernes.">
                        Stabilitet: {stabilityLabel(row.directionStable)}
                      </p>
                      <p className="text-slate-500">
                        Vi har undersøkt om sammenhengen beholder samme retning når én analyseperiode om gangen fjernes.
                        Intervallet er ikke et statistisk konfidensintervall.
                      </p>
                      {row.qualityReasons.length > 0 ? (
                        <ul className="list-disc pl-4">
                          {row.qualityReasons.map((reason) => (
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
                    </div>
                  ) : null}
                </>
              ) : null}
            </li>
          );
        })}
      </ul>

      <button
        type="button"
        className="mt-4 text-xs font-medium text-slate-700 underline"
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
    </section>
  );
}
