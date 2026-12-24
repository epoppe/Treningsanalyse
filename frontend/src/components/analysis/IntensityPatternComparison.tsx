"use client";

import { formatNbNumber, formatSignedPercent } from "@/components/analysis/trainingResponseScatterUtils";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import Lt1Sensitivity from "@/components/analysis/Lt1Sensitivity";
import type { IntensityPatternGroup, IntensityPatternResponse, Lt1SensitivityResponse } from "@/types/analysis";

export const PATTERN_HEADING = "Hvordan har ulike treningsfordelinger sammenfalt med løpsfremgang?";
export const INSUFFICIENT_PATTERN_TEXT =
  "Det finnes foreløpig for få perioder med begge treningsmønstrene til å sammenligne løpsfremgangen.";

const PATTERN_LABELS: Record<string, string> = {
  POLARIZED_LIKE: "Polarisert mønster",
  PYRAMIDAL_LIKE: "Pyramidalt mønster",
  LOW_INTENSITY_DOMINANT: "Hovedsakelig lav intensitet",
  MIXED: "Blandet fordeling",
};

function formatMinutes(value: number | null | undefined) {
  if (value == null) return "—";
  return `${formatNbNumber(value, 0)} min`;
}

function comparisonText(response: IntensityPatternResponse) {
  const difference = response.primary_comparison.median_difference_percentage_points;
  if (response.primary_comparison.status !== "VALID" || difference == null) {
    return INSUFFICIENT_PATTERN_TEXT;
  }
  const amount = formatNbNumber(Math.abs(difference), 1);
  if (difference > 0) {
    return `Perioder med polarisert mønster hadde historisk ${amount} prosentpoeng større median fartsfremgang enn perioder med pyramidalt mønster.`;
  }
  if (difference < 0) {
    return `Perioder med pyramidalt mønster hadde historisk ${amount} prosentpoeng større median fartsfremgang enn perioder med polarisert mønster.`;
  }
  return "Perioder med polarisert mønster og perioder med pyramidalt mønster hadde historisk samme median fartsendring.";
}

function caveatText(response: IntensityPatternResponse) {
  const notes = [
    "LT1 er estimert.",
    "Puls reagerer forsinket ved korte drag.",
    "Pulsbasert tid i soner kan avvike fra planlagt treningsintensitet.",
    "Treningsmengde og utgangsform kan variere.",
    "Historisk samvariasjon dokumenterer ikke årsakssammenheng.",
  ];
  if (response.quality_reasons.includes("TRAINING_VOLUME_MISMATCH")) {
    notes.push("Median ukentlig løpstid skilte seg vesentlig mellom de to mønstrene.");
  }
  if (response.quality_reasons.includes("TRAINING_VOLUME_UNKNOWN")) {
    notes.push("Sammenlignbart treningsvolum mangler for de to mønstrene.");
  }
  return notes.join(" ");
}

function visibleGroups(groups: IntensityPatternGroup[]) {
  return groups.filter((group) => group.block_count > 0);
}

export default function IntensityPatternComparison({
  response,
  sensitivity,
}: {
  response?: IntensityPatternResponse | null;
  sensitivity?: Lt1SensitivityResponse | null;
}) {
  return (
    <section className="mt-3 rounded-md border border-slate-200 bg-white px-3 py-3" data-testid="intensity-pattern-comparison">
      <h3 className="text-sm font-medium text-slate-900">{PATTERN_HEADING}</h3>
      {!response ? (
        <p className="mt-2 text-xs text-slate-700">Sammenligningen av treningsfordelinger er ikke tilgjengelig i denne analyseresponsen.</p>
      ) : (
        <>
          <p className="mt-2 text-xs text-slate-700">{comparisonText(response)}</p>
          <p className="mt-1 text-xs text-slate-600">
            Polarisert mønster: {response.primary_comparison.polarized_block_count} perioder.
            <InfoTooltip metric="polarized_pattern" />
            Pyramidalt mønster: {response.primary_comparison.pyramidal_block_count} perioder.
            <InfoTooltip metric="pyramidal_pattern" />
            Sammenligning krever minst {response.primary_comparison.minimum_valid_blocks} gyldige perioder
            og minst {response.primary_comparison.minimum_blocks_per_pattern} perioder i hver av de to mønstrene.
          </p>
          {visibleGroups(response.groups).length === 0 ? (
            <p className="mt-2 text-xs text-slate-700">Ingen gyldige analyseperioder kan grupperes etter intensitetsfordeling.</p>
          ) : (
            <div className="mt-2 overflow-x-auto">
              <table className="w-full min-w-[28rem] border-collapse text-left text-xs text-slate-700">
                <caption className="sr-only">Historisk løpsfremgang ved ulike intensitetsfordelinger</caption>
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-1 pr-2 font-medium">Intensitetsfordeling</th>
                    <th className="py-1 pr-2 font-medium">Antall perioder</th>
                    <th className="py-1 pr-2 font-medium">Median fartsendring <InfoTooltip metric="median" /></th>
                    <th className="py-1 font-medium">Ukentlig løpstid</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleGroups(response.groups).map((group) => (
                    <tr key={group.pattern} className="border-b border-slate-100">
                      <td className="py-1 pr-2">{PATTERN_LABELS[group.pattern] || group.pattern}</td>
                      <td className="py-1 pr-2 tabular-nums">{group.block_count}</td>
                      <td className="py-1 pr-2 tabular-nums">
                        {group.median_speed_change_pct == null ? "—" : formatSignedPercent(group.median_speed_change_pct)}
                      </td>
                      <td className="py-1 tabular-nums">{formatMinutes(group.median_running_minutes_per_week)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="mt-2 text-xs text-slate-500">{caveatText(response)}</p>
        </>
      )}
      <Lt1Sensitivity response={sensitivity} />
    </section>
  );
}
