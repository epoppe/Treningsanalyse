/** Felles tidsdefinisjoner for sammenligning og avspilling.

reference_time_lead = competitorTime - referenceTime
Positiv verdi betyr at referansen er foran konkurrenten.

comparison_time_gain = referenceTime - comparisonTime
Positiv verdi betyr at sammenligningsaktiviteten er raskere enn referansen.

reference_distance_lead = referenceDistance - competitorDistance
Positiv verdi betyr at referansen har løpt lenger.
*/

export function comparisonTimeGain(referenceTime: number | null, comparisonTime: number | null): number | null {
  if (referenceTime === null || comparisonTime === null) return null;
  if (!Number.isFinite(referenceTime) || !Number.isFinite(comparisonTime)) return null;
  return referenceTime - comparisonTime;
}

export function referenceTimeLead(referenceTime: number | null, competitorTime: number | null): number | null {
  if (referenceTime === null || competitorTime === null) return null;
  if (!Number.isFinite(referenceTime) || !Number.isFinite(competitorTime)) return null;
  return competitorTime - referenceTime;
}

export function referenceDistanceLead(referenceDistance: number | null, competitorDistance: number | null): number | null {
  if (referenceDistance === null || competitorDistance === null) return null;
  if (!Number.isFinite(referenceDistance) || !Number.isFinite(competitorDistance)) return null;
  return referenceDistance - competitorDistance;
}

export function sameConclusion(referenceTime: number, comparisonTime: number): "reference_ahead" | "comparison_ahead" | "even" {
  const gain = comparisonTimeGain(referenceTime, comparisonTime);
  if (gain === null || Math.abs(gain) < 1e-9) return "even";
  return gain > 0 ? "comparison_ahead" : "reference_ahead";
}
