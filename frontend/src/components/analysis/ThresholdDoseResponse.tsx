"use client";

import { useState } from "react";
import { formatNbNumber, formatSignedPercent } from "@/components/analysis/trainingResponseScatterUtils";
import IndividualFrequencyRanges from "@/components/analysis/IndividualFrequencyRanges";
import type {
  IndividualFrequencyRangesPayload,
  SpeedResponseAssociation,
  ThresholdDoseGroupId,
  ThresholdDoseResponseGroup,
  ThresholdDoseResponsePayload,
} from "@/types/analysis";

const GROUP_LABELS: Record<ThresholdDoseGroupId, string> = {
  ZERO: "Ingen identifiserte terskeløkter",
  ONE_TO_TWO: "1–2 økter",
  THREE_TO_FOUR: "3–4 økter",
  FIVE_TO_SIX: "5–6 økter",
  SEVEN_TO_EIGHT: "7–8 økter",
  NINE_OR_MORE: "9 eller flere økter",
};

const QUALITY_LABELS: Record<string, string> = {
  SINGLE_OBSERVATION: "Én enkelt periode",
  VERY_LIMITED: "Svært begrenset grunnlag",
  LIMITED: "Begrenset grunnlag",
  UNSTABLE_GROUP_MEDIAN: "Medianen endrer fortegn når én periode fjernes",
  ZERO_THRESHOLD_WITH_UNKNOWN_ACTIVITIES: "Ingen identifiserte terskeløkter, og deler av treningen mangler klassifisering",
  HIGH_LOAD_CONFOUNDING_RISK: "Sterk samvariasjon med samlet treningsbelastning",
  INSUFFICIENT_BLOCKS: "For få godkjente analyseperioder",
  NO_COMPARABLE_ADJACENT_GROUPS: "Ingen tilgrensende grupper med minst tre perioder hver",
};

const METHOD_TEXT = [
  "Periodene er gruppert etter antall identifiserte terskeløkter i løpet av fire uker.",
  "Fremgangen viser median endring i observert løpsfart ved samme puls.",
  "Flere terskeløkter kan også innebære høyere samlet treningsbelastning. Analysen kan derfor ikke isolere effekten av terskeltreningen.",
  "Antall terskeløkter sier ikke hvor lenge hver økt varte eller hvor mye tid du faktisk tilbrakte ved terskelintensitet.",
];

const LIMITED_TEXT = "Det er foreløpig få sammenlignbare perioder. Enkeltøkter og enkeltperioder kan påvirke resultatet betydelig.";

interface ThresholdDoseResponseProps {
  doseResponse?: ThresholdDoseResponsePayload | null;
  loadConfounding?: SpeedResponseAssociation | null;
  analysisBasis?: string;
  individualFrequencyRanges?: IndividualFrequencyRangesPayload | null;
}

function groupLabel(groupId: string) {
  return GROUP_LABELS[groupId as ThresholdDoseGroupId] || groupId;
}

function formatTss(value: number | null) {
  if (value == null) return "—";
  return formatNbNumber(value, 0);
}

function formatSignedPp(value: number) {
  const formatted = new Intl.NumberFormat("nb-NO", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(Math.abs(value));
  if (value > 0) return `+${formatted}`;
  if (value < 0) return `−${formatted}`;
  return formatted;
}

function observationNote(group: ThresholdDoseResponseGroup) {
  if (group.data_quality === "SINGLE_OBSERVATION") return "Én enkelt periode";
  if (group.data_quality === "VERY_LIMITED") return "Svært begrenset grunnlag";
  if (group.data_quality === "LIMITED") return "Få observasjoner";
  return null;
}

function confoundingText(association: SpeedResponseAssociation) {
  const rho = association.spearman_rho;
  if (rho == null) return "Samvariasjon med samlet treningsbelastning kunne ikke vurderes.";
  if (rho > 0) {
    return "Perioder med flere terskeløkter hadde også høyere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse.";
  }
  if (rho < 0) {
    return "Perioder med flere terskeløkter hadde også lavere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse.";
  }
  return "Perioder med flere terskeløkter hadde ikke en klar samvariasjon med samlet treningsbelastning.";
}

export default function ThresholdDoseResponse({
  doseResponse,
  loadConfounding,
  analysisBasis,
  individualFrequencyRanges,
}: ThresholdDoseResponseProps) {
  const [open, setOpen] = useState(false);
  const populated = (doseResponse?.groups || []).filter((group) => group.block_count > 0);
  const limited = !doseResponse || doseResponse.status !== "COMPARABLE_GROUPS";
  const confoundingRisk = Boolean(loadConfounding?.high_load_confounding_risk)
    || Boolean(doseResponse?.quality_flags.includes("HIGH_LOAD_CONFOUNDING_RISK"));

  return (
    <section
      className="mt-3 rounded-md border border-slate-200 bg-slate-50 px-3 py-3"
      data-testid="threshold-dose-response"
      data-analysis-basis={analysisBasis || ""}
    >
      <h3 className="text-sm font-medium text-slate-900">Fremgang ved ulik terskelfrekvens</h3>
      {METHOD_TEXT.map((text) => (
        <p key={text} className="mt-1 text-xs text-slate-600">
          {text}
        </p>
      ))}
      {analysisBasis ? <p className="mt-1 text-xs text-slate-500">{analysisBasis}</p> : null}

      {!doseResponse ? (
        <p className="mt-2 text-xs text-slate-600">
          Grupperingen av terskelfrekvens finnes ikke i denne analyseresponsen. Korrelasjonen og spredningsdiagrammet vises likevel.
        </p>
      ) : null}

      {doseResponse && populated.length === 0 ? (
        <p className="mt-2 text-xs text-slate-700">Ingen godkjente analyseperioder kan grupperes etter terskelfrekvens.</p>
      ) : null}

      {doseResponse && populated.length > 0 ? (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[32rem] border-collapse text-left text-xs text-slate-700">
            <caption className="sr-only">Median endring i løpsfart ved ulik terskelfrekvens</caption>
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-1 pr-2 font-medium">Terskeløkter per 28 dager</th>
                <th className="py-1 pr-2 font-medium">Antall analyseperioder</th>
                <th className="py-1 pr-2 font-medium">Median ukentlig TSS</th>
                <th className="py-1 pr-2 font-medium">Median endring i løpsfart</th>
                <th className="py-1 font-medium">Perioder med fremgang</th>
              </tr>
            </thead>
            <tbody>
              {populated.map((group) => (
                <tr key={group.group_id} className="border-b border-slate-100">
                  <td className="py-1 pr-2">
                    {groupLabel(group.group_id)}
                    {observationNote(group) ? (
                      <span className="mt-0.5 block text-slate-500">{observationNote(group)}</span>
                    ) : null}
                  </td>
                  <td className="py-1 pr-2 tabular-nums">{group.block_count}</td>
                  <td className="py-1 pr-2 tabular-nums">{formatTss(group.median_weekly_tss)}</td>
                  <td className="py-1 pr-2 tabular-nums">
                    {group.median_speed_change_pct == null ? "—" : formatSignedPercent(group.median_speed_change_pct)}
                  </td>
                  <td className="py-1 tabular-nums">
                    {group.improved_block_count} av {group.block_count}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {limited && doseResponse ? <p className="mt-2 text-xs text-slate-600">{LIMITED_TEXT}</p> : null}

      {doseResponse?.quality_flags.includes("ZERO_THRESHOLD_WITH_UNKNOWN_ACTIVITIES") ? (
        <p className="mt-2 text-xs text-slate-700">
          Ingen identifiserte terskeløkter betyr ikke sikkert fravær av terskeltrening når deler av treningen mangler klassifisering.
        </p>
      ) : null}

      {confoundingRisk && loadConfounding ? (
        <p className="mt-2 text-xs text-slate-700">{confoundingText(loadConfounding)}</p>
      ) : null}

      {doseResponse && doseResponse.comparisons.length === 0 && populated.length > 0 ? (
        <p className="mt-2 text-xs text-slate-600">Ingen tilgjengelige gruppeforskjeller.</p>
      ) : null}

      {doseResponse && populated.some((group) => group.block_count >= 2) ? (
        <>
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
              {populated.map((group) => (
                <div key={group.group_id}>
                  <p className="font-medium">{groupLabel(group.group_id)}</p>
                  {group.data_quality === "SINGLE_OBSERVATION" ? (
                    <p>Én enkelt periode. Spredning og sensitivitet beregnes ikke.</p>
                  ) : (
                    <>
                      <p>
                        Kvartiler:{" "}
                        {group.q1_speed_change_pct == null || group.q3_speed_change_pct == null
                          ? "Ikke beregnet"
                          : `${formatSignedPercent(group.q1_speed_change_pct)} til ${formatSignedPercent(group.q3_speed_change_pct)}`}
                        . Min–maks:{" "}
                        {group.min_speed_change_pct == null || group.max_speed_change_pct == null
                          ? "Ikke beregnet"
                          : `${formatSignedPercent(group.min_speed_change_pct)} til ${formatSignedPercent(group.max_speed_change_pct)}`}
                        .
                      </p>
                      {group.block_count >= 3 ? (
                        <p>
                          Median når én periode fjernes:{" "}
                          {group.leave_one_out_median_min_pct == null || group.leave_one_out_median_max_pct == null
                            ? "Ikke vurdert"
                            : `${formatSignedPercent(group.leave_one_out_median_min_pct)} til ${formatSignedPercent(group.leave_one_out_median_max_pct)}`}
                          .{" "}
                          {group.median_direction_stable ? "Fortegnet er stabilt." : "Fortegnet er ustabilt."}
                        </p>
                      ) : (
                        <p>Svært begrenset grunnlag. Sensitivitet beregnes ikke.</p>
                      )}
                    </>
                  )}
                  <p>Ukjente løpeaktiviteter: {group.unknown_running_activity_count}</p>
                </div>
              ))}
              {doseResponse.comparisons.length > 0 ? (
                doseResponse.comparisons.map((comparison) => (
                  <p key={`${comparison.from_group}-${comparison.to_group}`}>
                    {groupLabel(comparison.from_group)} til {groupLabel(comparison.to_group)}:{" "}
                    {comparison.median_speed_change_difference_pp == null
                      ? "Ikke beregnet"
                      : `${formatSignedPp(comparison.median_speed_change_difference_pp)} prosentpoeng`}
                    {comparison.median_weekly_tss_difference == null
                      ? ""
                      : `, median ukentlig TSS ${formatSignedPp(comparison.median_weekly_tss_difference)}`}
                    .
                  </p>
                ))
              ) : (
                <p>Ingen tilgjengelige gruppeforskjeller.</p>
              )}
              <p className="text-slate-500">
                Sensitiviteten viser hvor mye medianen endres når én analyseperiode fjernes. Intervallet er ikke et statistisk konfidensintervall.
              </p>
            </div>
          ) : null}
        </>
      ) : null}

      {doseResponse && doseResponse.quality_flags.length > 0 ? (
        <ul className="mt-2 list-disc pl-4 text-xs text-slate-600">
          {doseResponse.quality_flags.map((flag) => (
            <li key={flag}>{QUALITY_LABELS[flag] || flag}</li>
          ))}
        </ul>
      ) : null}

      <IndividualFrequencyRanges ranges={individualFrequencyRanges} groupLabels={GROUP_LABELS} />
    </section>
  );
}
