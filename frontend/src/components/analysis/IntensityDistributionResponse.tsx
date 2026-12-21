"use client";

import IntensityPatternComparison from "@/components/analysis/IntensityPatternComparison";
import { formatNbNumber } from "@/components/analysis/trainingResponseScatterUtils";
import type { IntensityDistributionResponse, IntensityPatternResponse, Lt1SensitivityResponse, SpeedResponseCorrelation } from "@/types/analysis";

export const LT1_LIMITATION = "Grensen mellom lav og moderat intensitet er estimert fra historisk terskelpuls.";
export const INSUFFICIENT_INTENSITY_TEXT =
  "For få perioder med tilstrekkelige pulsmålinger til å vurdere sammenhengen mellom intensitetsfordeling og løpsfremgang.";

function formatShare(value: number | null | undefined) {
  if (value == null) return "—";
  return `${formatNbNumber(value, 1)} %`;
}

function formatRho(rho: number) {
  const signed = `${rho > 0 ? "+" : rho < 0 ? "−" : ""}${formatNbNumber(Math.abs(rho), 2)}`;
  return signed;
}

function associationText(correlation: SpeedResponseCorrelation) {
  if (correlation.status !== "VALID" || correlation.spearman_rho == null) {
    return INSUFFICIENT_INTENSITY_TEXT;
  }
  const rho = correlation.spearman_rho;
  if (rho > 0) {
    return `Perioder med høyere andel lav intensitet har også hatt større senere fartsendring (${formatRho(rho)}). Dette er historisk samvariasjon og dokumenterer ikke at intensitetsfordelingen er årsaken.`;
  }
  if (rho < 0) {
    return `Perioder med høyere andel lav intensitet har også hatt mindre senere fartsendring (${formatRho(rho)}). Dette er historisk samvariasjon og dokumenterer ikke at intensitetsfordelingen er årsaken.`;
  }
  return `Andelen lav intensitet og senere fartsendring har ikke vist en retning i den historiske samvariasjonen (${formatRho(rho)}). Dette dokumenterer ikke en årsak.`;
}

function stabilityText(correlation: SpeedResponseCorrelation) {
  if (correlation.status !== "VALID" || correlation.direction_stable == null) {
    return "Stabiliteten i sammenhengen kunne ikke vurderes.";
  }
  if (correlation.direction_stable) {
    return "Retningen i sammenhengen var den samme når én analyseperiode ble utelatt om gangen.";
  }
  return "Retningen i sammenhengen endret seg når én analyseperiode ble utelatt. Grunnlaget er ustabilt.";
}

export default function IntensityDistributionResponseView({
  response,
  patternResponse,
  sensitivity,
}: {
  response?: IntensityDistributionResponse | null;
  patternResponse?: IntensityPatternResponse | null;
  sensitivity?: Lt1SensitivityResponse | null;
}) {
  return (
    <section className="mt-3 rounded-md border border-slate-200 bg-white px-3 py-3" data-testid="intensity-distribution-response">
      <h3 className="text-sm font-medium text-slate-900">Intensitetsfordeling og løpsfremgang</h3>
      {!response ? (
        <p className="mt-2 text-xs text-slate-700">Intensitetsfordelingen er ikke tilgjengelig i denne analyseresponsen.</p>
      ) : (
        <>
          <dl className="mt-2 grid gap-1 text-xs text-slate-700 sm:grid-cols-2">
            <div>
              <dt className="text-slate-500">Median andel lav intensitet</dt>
              <dd className="tabular-nums">{formatShare(response.median_low_intensity_pct)}</dd>
            </div>
            <div>
              <dt className="text-slate-500">Median andel moderat intensitet</dt>
              <dd className="tabular-nums">{formatShare(response.median_moderate_intensity_pct)}</dd>
            </div>
            <div>
              <dt className="text-slate-500">Median andel høy intensitet</dt>
              <dd className="tabular-nums">{formatShare(response.median_high_intensity_pct)}</dd>
            </div>
            <div>
              <dt className="text-slate-500">Antall gyldige analyseperioder</dt>
              <dd className="tabular-nums">{response.valid_block_count}</dd>
            </div>
          </dl>
          <p className="mt-2 text-xs text-slate-700">
            Sammenheng mellom lav intensitet og senere løpsfremgang: {associationText(response.correlation)}
          </p>
          <p className="mt-1 text-xs text-slate-700">Stabilitet i sammenhengen: {stabilityText(response.correlation)}</p>
          <p className="mt-2 text-xs text-slate-500">
            Medianene er beregnet hver for seg over gyldige analyseperioder og summerer ikke nødvendigvis til 100 %.
            Intensitetsandelene summerer til 100 % og er derfor innbyrdes avhengige. Treningsmengde og andre treningsforhold kan påvirke sammenhengen.
          </p>
        </>
      )}
      <p className="mt-2 text-xs text-slate-600">{LT1_LIMITATION}</p>
      <IntensityPatternComparison response={patternResponse} sensitivity={sensitivity} />
    </section>
  );
}
