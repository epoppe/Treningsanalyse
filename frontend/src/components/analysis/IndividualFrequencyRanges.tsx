"use client";

import { formatNbNumber, formatSignedPercent } from "@/components/analysis/trainingResponseScatterUtils";
import type {
  IndividualFrequencyGroup,
  IndividualFrequencyHalfSummary,
  IndividualFrequencyRangesPayload,
} from "@/types/analysis";

const STATUS_LABELS: Record<string, string> = {
  REPEATED_POSITIVE_HISTORY: "Gjentatt historisk fremgang",
  NO_CLEAR_REPEATED_POSITIVE_HISTORY: "Ingen tydelig gjentatt historisk fremgang",
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
};

const REASON_LABELS: Record<string, string> = {
  INSUFFICIENT_BLOCKS: "For få godkjente analyseperioder",
  INSUFFICIENT_THRESHOLD_LEVELS: "For liten variasjon i antall terskeløkter",
  INSUFFICIENT_VO2_LEVELS: "For liten variasjon i antall VO2-økter",
  NO_SPEED_CHANGE_VARIATION: "For liten variasjon i løpsfremgang",
  INSUFFICIENT_DOSE_RESPONSE: "Frekvensgrupperingen har for få perioder",
  INVALID_BLOCK: "Blokken er ikke godkjent",
  INVALID_SESSION_COUNT: "Ugyldig øktantall",
  INVALID_THRESHOLD_SESSION_COUNT: "Ugyldig antall terskeløkter",
  GROUP_MISMATCH: "Blokken hører ikke til den opprinnelige gruppen",
  INVALID_DATES: "Ugyldige datoer",
  INCOMPLETE_LOAD_OR_OUTCOME: "Ufullstendig belastning eller fartsendring",
  INSUFFICIENT_GROUP_BLOCKS: "For få fullt klassifiserte perioder i gruppen",
  INSUFFICIENT_TEMPORAL_COVERAGE: "For få perioder i tidlig eller sen halvdel",
  NONPOSITIVE_GROUP_MEDIAN: "Median fartsendring er ikke positiv",
  NONPOSITIVE_EARLY_MEDIAN: "Median fartsendring i tidlig periode er ikke positiv",
  NONPOSITIVE_LATE_MEDIAN: "Median fartsendring i sen periode er ikke positiv",
  MAJORITY_NOT_IMPROVED: "Ikke mer enn halvparten av periodene har fremgang",
  NONPOSITIVE_LEAVE_ONE_OUT: "Medianen er ikke positiv når én periode fjernes",
  NO_QUALIFIED_FREQUENCY: "Ingen frekvensgruppe oppfyller kravene",
  HIGH_LOAD_CONFOUNDING_RISK: "Sterk samvariasjon med samlet treningsbelastning",
  HIGH_THRESHOLD_CONFOUNDING_RISK: "Sterk samvariasjon med antall terskeløkter",
  HISTORICAL_CLASSIFICATION_UNCERTAIN: "Historisk klassifisering er usikker",
  ZERO_THRESHOLD_WITH_UNKNOWN_ACTIVITIES: "Ingen identifiserte terskeløkter, og deler av treningen mangler klassifisering",
  ZERO_VO2_WITH_UNKNOWN_ACTIVITIES: "Ingen identifiserte VO2-økter, og deler av treningen mangler klassifisering",
  INCOMPLETE_CLASSIFICATION: "Ufullstendig klassifisering",
  MISSING_CLASSIFICATION_COVERAGE: "Manglende klassifiseringsdekning",
  CONFLICTING_CLASSIFICATION_COVERAGE: "Motstridende klassifiseringsdekning",
  MISSING_BLOCK_IDENTITY: "Manglende blokkidentitet",
  UNKNOWN_BLOCK_IDENTITY: "Ukjent blokkidentitet",
  DUPLICATE_BLOCK_IDENTITY: "Duplisert blokkidentitet",
};

const INSUFFICIENT_TEXT =
  "Datagrunnlaget er foreløpig ikke tilstrekkelig til å identifisere en øktfrekvens med gjentatt historisk fremgang.";

function reasonLabel(reason: string) {
  return REASON_LABELS[reason] || reason;
}

function formatOptionalPercent(value: number | null | undefined) {
  if (value == null) return "Ikke beregnet";
  return formatSignedPercent(value);
}

function formatSessionRange(min: number | null, max: number | null) {
  if (min == null || max == null) return "Ikke observert";
  if (min === max) return `${min} økter per fire uker`;
  return `${min}–${max} økter per fire uker`;
}

function formatHalf(summary: IndividualFrequencyHalfSummary, showThreshold: boolean) {
  const dates = summary.first_load_date && summary.last_load_date
    ? `${summary.first_load_date}–${summary.last_load_date}`
    : "ingen belastningsdato";
  const countLabel = summary.block_count === 1 ? "1 blokk" : `${summary.block_count} blokker`;
  const sessions = formatSessionRange(summary.observed_min_session_count, summary.observed_max_session_count);
  const threshold = showThreshold
    ? `, median terskeløkter ${summary.median_threshold_session_count == null ? "ikke beregnet" : formatNbNumber(summary.median_threshold_session_count, 1)}`
    : "";
  const tss = summary.median_weekly_tss == null ? "ikke beregnet" : formatNbNumber(summary.median_weekly_tss, 0);
  return `${countLabel}, ${sessions}, ${dates}, median ukentlig TSS ${tss}, median ${formatOptionalPercent(summary.median_speed_change_pct)}, ${summary.improved_block_count} positive, ${summary.unchanged_block_count} uendrede, ${summary.declined_block_count} negative${threshold}`;
}

function GroupBlock({
  group,
  label,
  showThreshold,
}: {
  group: IndividualFrequencyGroup;
  label: string;
  showThreshold: boolean;
}) {
  const caveat = group.quality_reasons[0]
    ? reasonLabel(group.quality_reasons[0])
    : group.quality_flags[0]
      ? reasonLabel(group.quality_flags[0])
      : "Historisk gjentakelse dokumenterer ikke at øktfrekvensen ga fremgangen";
  return (
    <div>
      <p className="font-medium">{label}</p>
      <p>
        Observert antall: {formatSessionRange(group.observed_min_session_count, group.observed_max_session_count)}.
        Dette er de faktisk observerte ytterpunktene.
      </p>
      <p>
        Fullt klassifiserte blokker: {group.qualified_input_block_count} av {group.original_block_count} i den opprinnelige gruppen.
        Median fartsendring: {formatOptionalPercent(group.median_speed_change_pct)}.
      </p>
      <p>
        Median økter per uke: {group.median_sessions_per_week == null ? "Ikke beregnet" : formatNbNumber(group.median_sessions_per_week, 2)}.
        Dette er observert antall delt på fire.
      </p>
      {showThreshold ? (
        <p>
          Median antall terskeløkter: {group.median_threshold_session_count == null ? "Ikke beregnet" : formatNbNumber(group.median_threshold_session_count, 1)}.
        </p>
      ) : null}
      <p>
        Median ukentlig TSS: {group.median_weekly_tss == null ? "Ikke beregnet" : formatNbNumber(group.median_weekly_tss, 0)}.
      </p>
      <p>Tidlig periode: {formatHalf(group.early_period_summary, showThreshold)}.</p>
      <p>Sen periode: {formatHalf(group.late_period_summary, showThreshold)}.</p>
      <p>Laveste median når én blokk utelates: {formatOptionalPercent(group.leave_one_out_median_min_pct)}.</p>
      <p>Status: {STATUS_LABELS[group.status] || group.status}.</p>
      <p>Viktigste forbehold: {caveat}.</p>
      {group.quality_flags.length > 0 ? (
        <p>Samvariasjon og kvalitet: {group.quality_flags.map(reasonLabel).join(". ")}.</p>
      ) : null}
    </div>
  );
}

export default function IndividualFrequencyRanges({
  ranges,
  groupLabels,
  showThresholdContext = false,
}: {
  ranges?: IndividualFrequencyRangesPayload | null;
  groupLabels: Record<string, string>;
  showThresholdContext?: boolean;
}) {
  const missing = !ranges;
  const insufficient = missing || (ranges.qualified_range_count === 0 && ranges.status === "INSUFFICIENT_DATA");
  const exclusions = ranges ? Object.entries(ranges.exclusion_counts) : [];

  return (
    <div className="mt-3 border-t border-slate-200 pt-3" data-testid="individual-frequency-ranges">
      <h4 className="text-sm font-medium text-slate-900">Historisk underbygde øktfrekvenser</h4>
      <p className="mt-1 text-xs text-slate-600">
        Undersøkelsen viser hvilke observerte øktfrekvenser som har hatt gjentatt historisk fremgang i løpsfart ved samme puls.
        En slik frekvens er et historisk observasjonsfunn. Per uke betyr bare observert antall delt på fire.
      </p>
      <p className="mt-1 text-xs text-slate-600">
        Bare blokker med dokumentert full klassifisering inngår. Tidlig og sen periode er en retrospektiv konsistenskontroll.
        Samlet treningsbelastning og annen trening kan påvirke resultatene. Fravær av et samvariasjonsflagg er ikke dokumentasjon på en isolert effekt.
      </p>

      {missing ? (
        <p className="mt-2 text-xs text-slate-700">
          Vurderingen av historisk underbygde øktfrekvenser finnes ikke i denne analyseresponsen. Dose-responsen vises likevel.
        </p>
      ) : null}

      {insufficient ? <p className="mt-2 text-xs text-slate-700">{INSUFFICIENT_TEXT}</p> : null}

      {ranges ? (
        <div className="mt-2 space-y-2 text-xs text-slate-700">
          <p>
            Gyldige blokker: {ranges.valid_block_count}. Fullt klassifiserte blokker: {ranges.fully_classified_block_count}.
            Utelatt fra konsistenskontrollen: {ranges.excluded_block_count}.
          </p>
          {exclusions.length > 0 ? (
            <p>
              Eksklusjonsårsaker: {exclusions.map(([reason, count]) => `${reasonLabel(reason)} (${count})`).join(", ")}.
            </p>
          ) : null}
          {ranges.qualified_range_count === 0 && ranges.status !== "INSUFFICIENT_DATA" ? (
            <p>Ingen frekvensgruppe oppfyller kravene til gjentatt historisk fremgang.</p>
          ) : null}
          {ranges.quality_reasons.length > 0 && ranges.qualified_range_count === 0 ? (
            <p>Grunnlag: {ranges.quality_reasons.map(reasonLabel).join(". ")}.</p>
          ) : null}
          {ranges.groups
            .filter((group) => group.original_block_count > 0 || group.qualified_input_block_count > 0)
            .map((group) => (
              <GroupBlock
                key={group.group_id}
                group={group}
                label={groupLabels[group.group_id] || group.group_id}
                showThreshold={showThresholdContext}
              />
            ))}
        </div>
      ) : null}
    </div>
  );
}
