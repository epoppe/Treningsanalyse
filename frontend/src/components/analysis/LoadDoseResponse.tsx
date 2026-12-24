"use client";

import { useState } from "react";
import { formatNbNumber, formatSignedPercent } from "@/components/analysis/trainingResponseScatterUtils";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import type {
  IndividualLoadRangeGroup,
  IndividualLoadRangeHalfSummary,
  IndividualLoadRangesPayload,
  LoadDoseResponsePayload,
  LoadMarginalPattern,
} from "@/types/analysis";

const GROUP_LABELS: Record<string, string> = {
  LOWER_LOAD: "Lavere belastning",
  MIDDLE_LOAD: "Middels belastning",
  HIGHER_LOAD: "Høyere belastning",
};

const REASON_LABELS: Record<string, string> = {
  INSUFFICIENT_BLOCKS: "For få godkjente analyseperioder",
  INSUFFICIENT_DISTINCT_LOAD_LEVELS: "For få ulike belastningsnivåer",
  INSUFFICIENT_BLOCKS_PER_GROUP: "Belastningsverdiene kan ikke deles i tre grupper med minst tre perioder hver",
  LIMITED_LOAD_VARIATION: "Variasjonen i ukentlig TSS er svært begrenset",
  SMALL_GROUP_SIZE: "Minst én belastningsgruppe har bare tre analyseperioder",
  UNSTABLE_GROUP_MEDIAN: "Medianen i minst én gruppe endrer fortegn når én periode fjernes",
  INSUFFICIENT_TSS_SEPARATION: "Forskjellen mellom gruppenes medianbelastning er for liten til å beregne stigningstall",
  UNSTABLE_DOSE_RESPONSE_PATTERN: "Mønsteret endres når enkeltperioder fjernes",
  INCOMPLETE_SENSITIVITY_ANALYSIS: "For få gyldige sensitivitetsberegninger til å vurdere stabiliteten",
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
  INSUFFICIENT_DOSE_RESPONSE: "Dose-responsen har ikke tilstrekkelig datagrunnlag",
  INSUFFICIENT_GROUP_BLOCKS: "Gruppen har for få godkjente analyseperioder",
  INSUFFICIENT_TEMPORAL_COVERAGE: "Gruppen mangler perioder i både tidlig og sen del av historikken",
  NONPOSITIVE_GROUP_MEDIAN: "Median fartsendring for hele gruppen er ikke positiv",
  NONPOSITIVE_EARLY_MEDIAN: "Median fartsendring i tidlig periode er ikke positiv",
  NONPOSITIVE_LATE_MEDIAN: "Median fartsendring i sen periode er ikke positiv",
  MAJORITY_NOT_IMPROVED: "Ikke mer enn halvparten av periodene har positiv fartsendring",
  NONPOSITIVE_LEAVE_ONE_OUT: "Medianen er ikke positiv når én periode utelates",
  NO_QUALIFIED_RANGE: "Ingen belastningsgruppe oppfyller kravene til gjentatt historisk fremgang",
};

const RANGE_STATUS_LABELS: Record<string, string> = {
  REPEATED_POSITIVE_HISTORY: "Gjentatt historisk fremgang",
  NO_CLEAR_REPEATED_POSITIVE_HISTORY: "Ingen tydelig gjentatt historisk fremgang",
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
};

const INSUFFICIENT_RANGE_TEXT = "Datagrunnlaget er foreløpig ikke tilstrekkelig til å identifisere et belastningsområde med gjentatt historisk fremgang.";

const PATTERN_TEXT: Record<LoadMarginalPattern, string> = {
  POSSIBLE_DIMINISHING_RETURNS: "Periodene med høyere belastning viste fortsatt større fremgang, men forskjellen var mindre per ekstra belastningsenhet.",
  POSSIBLE_PLATEAU: "Det var liten forskjell i fremgang mellom middels og høyere belastning.",
  POSSIBLE_REVERSAL: "Periodene med høyest belastning hadde lavere median fremgang enn periodene med middels belastning.",
  CONTINUED_POSITIVE_ASSOCIATION: "Høyere belastning var forbundet med større fremgang gjennom de observerte nivåene.",
  NO_CLEAR_PATTERN: "Det er ikke noe tydelig mønster i hvordan fremgangen varierer mellom belastningsnivåene.",
  INSUFFICIENT_DATA: "Det er ikke tilstrekkelig grunnlag til å vurdere utbyttet ved økende belastning.",
};

const METHOD_TEXT = [
  "Treningsperiodene er delt i tre grupper etter din historiske treningsbelastning. Hver gruppe viser median endring i løpsfart ved samme puls.",
  "Belastningsgrensene er beregnet fra dine egne aktiviteter og kan endres når du velger en annen historikk eller målpuls.",
  "Resultatene kan påvirkes av blant annet treningsinnhold, tidligere formnivå, restitusjon, sesong og tilfeldige variasjoner.",
  "Analysen dokumenterer ikke hvilken treningsbelastning som er optimal for deg.",
];

export function translateDoseReason(reason: string) {
  return REASON_LABELS[reason] || reason;
}

function formatTssInterval(min: number, max: number) {
  if (min === max) return `${formatNbNumber(min, 0)} TSS`;
  return `${formatNbNumber(min, 0)}–${formatNbNumber(max, 0)} TSS`;
}

function formatRange(min: number | null | undefined, max: number | null | undefined) {
  if (min == null || max == null) return "Ikke vurdert";
  return `${formatSignedPercent(min)} til ${formatSignedPercent(max)}`;
}

interface LoadDoseResponseProps {
  doseResponse?: LoadDoseResponsePayload | null;
  validBlockCount?: number | null;
  individualLoadRanges?: IndividualLoadRangesPayload | null;
}

export default function LoadDoseResponse({ doseResponse, validBlockCount, individualLoadRanges }: LoadDoseResponseProps) {
  const [open, setOpen] = useState(false);
  const observedCount = doseResponse?.valid_block_count ?? validBlockCount ?? 0;

  return (
    <section className="mt-3 rounded-md border border-slate-200 bg-slate-50 px-3 py-3" data-testid="load-dose-response">
      <h3 className="text-sm font-medium text-slate-900">Fremgang ved ulike belastningsnivåer</h3>
      {METHOD_TEXT.map((text) => (
        <p key={text} className="mt-1 text-xs text-slate-600">
          {text}
        </p>
      ))}

      {!doseResponse ? (
        <p className="mt-2 text-xs text-slate-600">
          Grupperingen av belastningsnivåer finnes ikke i denne analyseresponsen. Korrelasjonen og spredningsdiagrammet vises likevel.
        </p>
      ) : null}

      {doseResponse && doseResponse.status !== "VALID" ? (
        <div className="mt-2 text-xs text-slate-700">
          <p>Vi trenger minst 9 godkjente analyseperioder for å sammenligne tre belastningsnivåer.</p>
          <p className="mt-1">Godkjente analyseperioder: {observedCount}</p>
          {doseResponse.quality_reasons.length > 0 ? (
            <ul className="mt-1 list-disc pl-4">
              {doseResponse.quality_reasons.map((reason) => (
                <li key={reason}>{translateDoseReason(reason)}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      {doseResponse?.status === "VALID" ? (
        <>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[32rem] border-collapse text-left text-xs text-slate-700">
              <caption className="sr-only">Median endring i løpsfart ved tre historiske belastningsnivåer</caption>
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-1 pr-2 font-medium">Belastningsnivå</th>
                  <th className="py-1 pr-2 font-medium">Observert ukentlig TSS-intervall</th>
                  <th className="py-1 pr-2 font-medium">Median endring i løpsfart</th>
                  <th className="py-1 pr-2 font-medium">Perioder med fremgang</th>
                  <th className="py-1 font-medium">Antall analyseperioder</th>
                </tr>
              </thead>
              <tbody>
                {doseResponse.groups.map((group) => (
                  <tr key={group.group_id} className="border-b border-slate-100">
                    <td className="py-1 pr-2">{GROUP_LABELS[group.group_id] || group.group_id}</td>
                    <td className="py-1 pr-2 tabular-nums">{formatTssInterval(group.min_weekly_tss, group.max_weekly_tss)}</td>
                    <td className="py-1 pr-2 tabular-nums">{formatSignedPercent(group.median_speed_change_pct)}</td>
                    <td className="py-1 pr-2 tabular-nums">
                      {group.improved_block_count} av {group.block_count}
                    </td>
                    <td className="py-1 tabular-nums">{group.block_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-slate-500">
            Positiv endring betyr høyere observert fart ved samme puls. Det er ikke automatisk praktisk eller statistisk betydningsfull fremgang.
          </p>
          <MarginalResponseSection doseResponse={doseResponse} />
          <button
            type="button"
            className="mt-2 text-xs font-medium text-slate-700 underline"
            aria-expanded={open}
            onClick={() => setOpen((current) => !current)}
          >
            {open ? "Skjul spredning og sensitivitet" : "Vis spredning og sensitivitet"}
          </button>
          {open ? (
            <div className="mt-2 space-y-2 text-xs text-slate-700">
              {doseResponse.groups.map((group) => (
                <div key={group.group_id}>
                  <p className="font-medium">{GROUP_LABELS[group.group_id] || group.group_id}</p>
                  <p>
                    Kvartiler: {formatSignedPercent(group.q1_speed_change_pct)} til {formatSignedPercent(group.q3_speed_change_pct)}.
                    <InfoTooltip metric="iqr" />
                    {" "}
                    Min–maks: {formatRange(group.min_speed_change_pct, group.max_speed_change_pct)}.
                  </p>
                  <p>
                    Median når én periode fjernes: {formatRange(group.leave_one_out_median_min_pct, group.leave_one_out_median_max_pct)}.
                    {" "}
                    {group.median_direction_stable ? "Fortegnet er stabilt." : "Fortegnet er ustabilt."}
                  </p>
                </div>
              ))}
              <p>
                Forskjell i median, middels minus lavere:{" "}
                {doseResponse.comparisons.middle_minus_lower_pp == null
                  ? "Ikke beregnet"
                  : `${formatSignedNumberPp(doseResponse.comparisons.middle_minus_lower_pp)} prosentpoeng`}
              </p>
              <p>
                Forskjell i median, høyere minus middels:{" "}
                {doseResponse.comparisons.higher_minus_middle_pp == null
                  ? "Ikke beregnet"
                  : `${formatSignedNumberPp(doseResponse.comparisons.higher_minus_middle_pp)} prosentpoeng`}
              </p>
              <p>
                Forskjell i median, høyere minus lavere:{" "}
                {doseResponse.comparisons.higher_minus_lower_pp == null
                  ? "Ikke beregnet"
                  : `${formatSignedNumberPp(doseResponse.comparisons.higher_minus_lower_pp)} prosentpoeng`}
              </p>
              <p className="text-slate-500">
                Sensitiviteten viser hvor mye medianen endres når én analyseperiode fjernes. Intervallet er ikke et statistisk konfidensintervall.
              </p>
              {doseResponse.marginal_response?.status === "VALID" ? (
                <>
                  <p>
                    Stigning fra lavere til middels belastning:{" "}
                    {doseResponse.marginal_response.lower_to_middle_pp_per_100_tss == null
                      ? "Ikke beregnet"
                      : `${formatSignedNumberPp(doseResponse.marginal_response.lower_to_middle_pp_per_100_tss)} prosentpoeng per 100 ukentlige TSS`}
                  </p>
                  <p>
                    Stigning fra middels til høyere belastning:{" "}
                    {doseResponse.marginal_response.middle_to_higher_pp_per_100_tss == null
                      ? "Ikke beregnet"
                      : `${formatSignedNumberPp(doseResponse.marginal_response.middle_to_higher_pp_per_100_tss)} prosentpoeng per 100 ukentlige TSS`}
                  </p>
                  <p className="text-slate-500">
                    Stigningstallene er deskriptive forskjeller mellom gruppemedianer. De er ikke en forventet effekt av å øke treningen med 100 TSS.
                  </p>
                </>
              ) : null}
            </div>
          ) : null}
        </>
      ) : null}

      {doseResponse && doseResponse.quality_flags.length > 0 ? (
        <DoseQualityFlags doseResponse={doseResponse} />
      ) : null}

      <IndividualLoadRangesSection ranges={individualLoadRanges} />
    </section>
  );
}

function formatOptionalPercent(value: number | null | undefined) {
  if (value == null) return "Ikke beregnet";
  return formatSignedPercent(value);
}

function formatHalf(summary: IndividualLoadRangeHalfSummary) {
  const dates = summary.first_load_date && summary.last_load_date
    ? `${summary.first_load_date}–${summary.last_load_date}`
    : "ingen belastningsdato";
  const countLabel = summary.block_count === 1 ? "1 blokk" : `${summary.block_count} blokker`;
  return `${countLabel}, ${dates}, median ${formatOptionalPercent(summary.median_speed_change_pct)}, ${summary.improved_block_count} positive, ${summary.unchanged_block_count} uendrede, ${summary.declined_block_count} negative`;
}

function formatObservedTss(group: IndividualLoadRangeGroup) {
  if (group.min_weekly_tss == null || group.max_weekly_tss == null) return "Ikke observert";
  return formatTssInterval(group.min_weekly_tss, group.max_weekly_tss);
}

function IndividualLoadRangesSection({ ranges }: { ranges?: IndividualLoadRangesPayload | null }) {
  const insufficient = !ranges
    || ranges.qualified_range_count === 0 && ranges.status === "INSUFFICIENT_DATA";

  return (
    <div className="mt-3 border-t border-slate-200 pt-3" data-testid="individual-load-ranges">
      <h4 className="text-sm font-medium text-slate-900">Historisk underbygde belastningsområder</h4>
      <p className="mt-1 text-xs text-slate-600">
        Undersøkelsen viser hvilke observerte ukentlige TSS-intervaller som har hatt gjentatt historisk fremgang i løpsfart ved samme puls.
        Et slikt intervall er ikke optimal belastning, trygg øvre grense eller anbefalt ukentlig TSS.
      </p>
      <p className="mt-1 text-xs text-slate-600">
        Tidlig og sen periode er en retrospektiv konsistenskontroll, ikke uavhengig prediktiv validering.
        Treningsinnhold, formnivå, temperatur, sesong, sykdom og restitusjon kan påvirke resultatene.
        Restitusjonsdekningen vises separat og brukes ikke som dokumentasjon på effekt i en bestemt TSS-gruppe.
      </p>

      {insufficient ? (
        <p className="mt-2 text-xs text-slate-700">{INSUFFICIENT_RANGE_TEXT}</p>
      ) : null}

      {ranges && ranges.groups.length > 0 ? (
        <div className="mt-2 space-y-2 text-xs text-slate-700">
          {ranges.qualified_range_count === 0 && ranges.status !== "INSUFFICIENT_DATA" ? (
            <p>Ingen belastningsgruppe oppfyller kravene til gjentatt historisk fremgang.</p>
          ) : null}
          {ranges.groups.map((group) => (
            <div key={group.group_id}>
              <p className="font-medium">{GROUP_LABELS[group.group_id] || group.group_id}</p>
              <p>Observert TSS-intervall: {formatObservedTss(group)}. Dette er de faktisk observerte ytterpunktene, ikke et testet kontinuerlig intervall.</p>
              <p>Gyldige blokker: {group.block_count}. Median fartsendring: {formatOptionalPercent(group.median_speed_change_pct)}.</p>
              <p>Tidlig periode: {formatHalf(group.early_period_summary)}.</p>
              <p>Sen periode: {formatHalf(group.late_period_summary)}.</p>
              <p>Laveste median når én blokk utelates: {formatOptionalPercent(group.leave_one_out_median_min_pct)}.</p>
              <p>Status: {RANGE_STATUS_LABELS[group.status] || group.status}.</p>
              {group.quality_reasons.length > 0 ? (
                <p>Viktigste forbehold: {translateDoseReason(group.quality_reasons[0])}.</p>
              ) : (
                <p>Viktigste forbehold: Historisk gjentakelse dokumenterer ikke at belastningen er optimal eller trygg.</p>
              )}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function DoseQualityFlags({ doseResponse }: { doseResponse: LoadDoseResponsePayload }) {
  const shown = new Set(
    doseResponse.status === "VALID" && doseResponse.marginal_response
      ? [...doseResponse.marginal_response.quality_reasons, ...doseResponse.marginal_response.quality_flags]
      : [],
  );
  const flags = doseResponse.quality_flags.filter((flag) => !shown.has(flag));
  if (flags.length === 0) return null;
  return (
    <ul className="mt-2 list-disc pl-4 text-xs text-slate-600">
      {flags.map((flag) => (
        <li key={flag}>{translateDoseReason(flag)}</li>
      ))}
    </ul>
  );
}

function formatSignedTss(value: number) {
  const formatted = formatNbNumber(Math.abs(value), 1);
  if (value > 0) return `+${formatted}`;
  if (value < 0) return `−${formatted}`;
  return formatted;
}

function MarginalResponseSection({ doseResponse }: { doseResponse: LoadDoseResponsePayload }) {
  const marginal = doseResponse.marginal_response;
  if (!marginal) {
    return (
      <div className="mt-3 text-xs text-slate-600">
        <h4 className="text-sm font-medium text-slate-900">Utbytte ved økende treningsbelastning</h4>
        <p className="mt-1">Vurderingen av utbytte ved økende belastning finnes ikke i denne analyseresponsen. Tabellen over vises likevel.</p>
      </div>
    );
  }

  const lowerDelta = marginal.lower_to_middle_tss_delta;
  const higherDelta = marginal.middle_to_higher_tss_delta;
  const lowerProgress = doseResponse.comparisons.middle_minus_lower_pp;
  const higherProgress = doseResponse.comparisons.higher_minus_middle_pp;
  const canCompare = marginal.status === "VALID"
    && lowerDelta != null
    && higherDelta != null
    && lowerProgress != null
    && higherProgress != null;
  const sensitivity = marginal.sensitivity;

  return (
    <div className="mt-3 text-xs text-slate-700" data-testid="load-marginal-response">
      <h4 className="text-sm font-medium text-slate-900">Utbytte ved økende treningsbelastning</h4>
      {canCompare ? (
        <div className="mt-2 space-y-2">
          <div>
            <p className="font-medium">Lavere → middels belastning</p>
            <p>{formatSignedTss(lowerDelta)} ukentlige TSS</p>
            <p>{formatSignedNumberPp(lowerProgress)} prosentpoeng i median fremgang</p>
          </div>
          <div>
            <p className="font-medium">Middels → høyere belastning</p>
            <p>{formatSignedTss(higherDelta)} ukentlige TSS</p>
            <p>{formatSignedNumberPp(higherProgress)} prosentpoeng i median fremgang</p>
          </div>
        </div>
      ) : (
        <p className="mt-1">Det er ikke tilstrekkelig grunnlag til å sammenligne utbyttet mellom belastningsnivåene.</p>
      )}
      {marginal.interpretation_available ? (
        <p className="mt-2">{PATTERN_TEXT[marginal.observed_pattern]}</p>
      ) : (
        <p className="mt-2">Grunnlaget er for begrenset til å fremheve et mønster i hvordan fremgangen varierer mellom belastningsnivåene.</p>
      )}
      {marginal.pattern_stability === "UNSTABLE" ? (
        <p className="mt-1">Mønsteret endres når enkeltperioder fjernes. Resultatet bør derfor tolkes med stor forsiktighet.</p>
      ) : null}
      {sensitivity.leave_one_out_valid_count > 0 ? (
        <p className="mt-1">
          Samme mønster i {sensitivity.same_pattern_count} av {sensitivity.leave_one_out_valid_count} beregninger når én periode ble fjernet.
        </p>
      ) : null}
      {marginal.quality_reasons.length > 0 || marginal.quality_flags.length > 0 ? (
        <ul className="mt-1 list-disc pl-4 text-slate-600">
          {[...marginal.quality_reasons, ...marginal.quality_flags].filter((item, index, items) => items.indexOf(item) === index).map((reason) => (
            <li key={reason}>{translateDoseReason(reason)}</li>
          ))}
        </ul>
      ) : null}
      <p className="mt-2 text-slate-500">
        Sammenligningen er observasjonell og beskriver bare de observerte belastningsnivåene. Den sier ikke hva som skjer hvis treningen endres.
      </p>
    </div>
  );
}

function formatSignedNumberPp(value: number) {
  const formatted = new Intl.NumberFormat("nb-NO", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(Math.abs(value));
  if (value > 0) return `+${formatted}`;
  if (value < 0) return `−${formatted}`;
  return formatted;
}
