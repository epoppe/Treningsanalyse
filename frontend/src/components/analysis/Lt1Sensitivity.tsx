"use client";

import { formatNbNumber } from "@/components/analysis/trainingResponseScatterUtils";
import type { Lt1SensitivityResponse } from "@/types/analysis";

export const LT1_SENSITIVITY_HEADING = "Hvor følsom er analysen for estimert LT1?";
export const INSUFFICIENT_LT1_TEXT = "For få sammenlignbare perioder til å vurdere hvor robust analysen er.";
export const SENSITIVE_PATTERN_TEXT = "Klassifiseringen av treningen er følsom for hvor grensen for lav intensitet settes.";
export const DIRECTION_REVERSAL_TEXT =
  "Hvilket treningsmønster som historisk hadde størst fartsfremgang, avhenger av estimatet for LT1.";
export const LT1_SCENARIO_LIMITATION = "Scenarioene fastslår ikke brukerens faktiske LT1.";

const SCENARIO_LABELS: Record<string, string> = {
  LOWER_LT1: "LT1 −3 bpm",
  BASELINE: "Estimert LT1",
  HIGHER_LT1: "LT1 +3 bpm",
};

function formatShare(value: number | null | undefined) {
  if (value == null) return "—";
  return `${formatNbNumber(value, 0)} %`;
}

function summaryText(response: Lt1SensitivityResponse) {
  if (response.status === "INSUFFICIENT_DATA" || response.comparable_block_count < 8) {
    return INSUFFICIENT_LT1_TEXT;
  }
  const unchanged = response.pattern_stability.unchanged_pattern_count;
  const total = response.comparable_block_count;
  if (response.status === "SENSITIVE") {
    return SENSITIVE_PATTERN_TEXT;
  }
  return `Treningsmønsteret var uendret i ${unchanged} av ${total} perioder da estimert LT1 ble justert med tre pulsslag i begge retninger.`;
}

export default function Lt1Sensitivity({ response }: { response?: Lt1SensitivityResponse | null }) {
  return (
    <details className="mt-3 rounded-md border border-slate-200 bg-slate-50 px-3 py-2" data-testid="lt1-sensitivity">
      <summary className="cursor-pointer text-sm font-medium text-slate-900">{LT1_SENSITIVITY_HEADING}</summary>
      {!response ? (
        <p className="mt-2 text-xs text-slate-700">Sensitivitetsanalysen er ikke tilgjengelig i denne analyseresponsen.</p>
      ) : (
        <>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[24rem] border-collapse text-left text-xs text-slate-700">
              <caption className="sr-only">Intensitetsfordeling ved tre LT1-scenarioer</caption>
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-1 pr-2 font-medium">LT1-scenario</th>
                  <th className="py-1 pr-2 font-medium">Median andel lav intensitet</th>
                  <th className="py-1 pr-2 font-medium">Antall polariserte perioder</th>
                  <th className="py-1 font-medium">Antall pyramidale perioder</th>
                </tr>
              </thead>
              <tbody>
                {response.scenarios.map((scenario) => (
                  <tr key={scenario.scenario} className="border-b border-slate-100">
                    <td className="py-1 pr-2">{SCENARIO_LABELS[scenario.scenario] || scenario.scenario}</td>
                    <td className="py-1 pr-2 tabular-nums">{formatShare(scenario.median_low_intensity_pct)}</td>
                    <td className="py-1 pr-2 tabular-nums">{scenario.polarized_block_count}</td>
                    <td className="py-1 tabular-nums">{scenario.pyramidal_block_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-slate-700">{summaryText(response)}</p>
          {response.comparison_sensitivity.direction_reversal && response.status !== "INSUFFICIENT_DATA" ? (
            <p className="mt-1 text-xs text-slate-700">{DIRECTION_REVERSAL_TEXT}</p>
          ) : null}
          <p className="mt-2 text-xs text-slate-500">
            {LT1_SCENARIO_LIMITATION} Forskyvningen på tre pulsslag er en diagnostisk heuristikk, ikke et konfidensintervall.
          </p>
        </>
      )}
    </details>
  );
}
