"use client";

import { useState } from "react";
import { formatNbNumber, formatSignedPercent } from "@/components/analysis/trainingResponseScatterUtils";
import type { LoadDoseResponsePayload } from "@/types/analysis";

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
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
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
}

export default function LoadDoseResponse({ doseResponse, validBlockCount }: LoadDoseResponseProps) {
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
            </div>
          ) : null}
        </>
      ) : null}

      {doseResponse && doseResponse.quality_flags.length > 0 ? (
        <ul className="mt-2 list-disc pl-4 text-xs text-slate-600">
          {doseResponse.quality_flags.map((flag) => (
            <li key={flag}>{translateDoseReason(flag)}</li>
          ))}
        </ul>
      ) : null}
    </section>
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
