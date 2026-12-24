/** Deterministisk oppsummering av differanser. Terskler er visningsgrenser, ikke statistisk signifikans. */

import { formatDecimal } from "./activityComparison";
import {
  HR_TOLERANCE_BPM,
  PACE_TOLERANCE_SECONDS,
  formatSignedClock,
  formatSignedPacePerKm,
  timeAtDistance,
  type DistanceTrackPoint,
  type PairDeltaResult,
} from "./activityComparisonDeltas";
import type { ComparisonSegment } from "./activityComparisonSegments";

export type ComparisonClass =
  | "faster_lower_hr"
  | "faster_same_hr"
  | "faster_higher_hr"
  | "same_pace_lower_hr"
  | "same_pace_higher_hr"
  | "slower_lower_hr"
  | "slower_same_hr"
  | "slower_higher_hr"
  | "no_clear_difference"
  | "insufficient_data";

export const COMPARISON_CLASS_LABELS: Record<ComparisonClass, string> = {
  faster_lower_hr: "Raskere med lavere puls",
  faster_same_hr: "Raskere med omtrent samme puls",
  faster_higher_hr: "Raskere med høyere puls",
  same_pace_lower_hr: "Omtrent samme tempo med lavere puls",
  same_pace_higher_hr: "Omtrent samme tempo med høyere puls",
  slower_lower_hr: "Langsommere med lavere puls",
  slower_same_hr: "Langsommere med omtrent samme puls",
  slower_higher_hr: "Langsommere med høyere puls",
  no_clear_difference: "Ingen tydelig forskjell",
  insufficient_data: "Utilstrekkelig datagrunnlag",
};

export interface HalfSplit {
  distanceM: number;
  timeGain: number | null;
  hrDelta: number | null;
  paceDelta: number | null;
  efficiencyDeltaPct: number | null;
}

export interface PairSummary {
  classification: ComparisonClass;
  classificationLabel: string;
  text: string;
  commonDistanceM: number;
  timeGain: number | null;
  timeGainPct: number | null;
  hrDelta: number | null;
  paceDelta: number | null;
  efficiencyDeltaPct: number | null;
  bestSegment: ComparisonSegment | null;
  weakestSegment: ComparisonSegment | null;
  firstHalf: HalfSplit;
  secondHalf: HalfSplit;
  observations: string[];
  explanations: string[];
}

function mean(values: Array<number | null>): number | null {
  let sum = 0;
  let count = 0;
  for (const value of values) {
    if (value === null || !Number.isFinite(value)) continue;
    sum += value;
    count += 1;
  }
  if (count === 0) return null;
  return sum / count;
}

function meanField(samples: PairDeltaResult["samples"], key: "hrDelta" | "paceDelta" | "efficiencyDeltaPct" | "referenceHr" | "comparisonHr" | "referencePace" | "comparisonPace", startM?: number, endM?: number): number | null {
  let sum = 0;
  let count = 0;
  for (const sample of samples) {
    if (startM !== undefined && sample.distanceM < startM) continue;
    if (endM !== undefined && sample.distanceM > endM) continue;
    const value = sample[key];
    if (value === null || !Number.isFinite(value)) continue;
    sum += value;
    count += 1;
  }
  return count === 0 ? null : sum / count;
}

function paceSide(paceDelta: number | null): "faster" | "same" | "slower" | null {
  if (paceDelta === null) return null;
  if (paceDelta < -PACE_TOLERANCE_SECONDS) return "faster";
  if (paceDelta > PACE_TOLERANCE_SECONDS) return "slower";
  return "same";
}

function hrSide(hrDelta: number | null): "lower" | "same" | "higher" | null {
  if (hrDelta === null) return null;
  if (hrDelta < -HR_TOLERANCE_BPM) return "lower";
  if (hrDelta > HR_TOLERANCE_BPM) return "higher";
  return "same";
}

export function classifyComparison(paceDelta: number | null, hrDelta: number | null, timeGain: number | null): ComparisonClass {
  if (timeGain === null || paceDelta === null) return "insufficient_data";
  const pace = paceSide(paceDelta);
  const hr = hrSide(hrDelta);
  if (pace === null) return "insufficient_data";
  if (pace === "same" && (hr === null || hr === "same")) return "no_clear_difference";
  if (hr === null) return "insufficient_data";
  if (pace === "faster" && hr === "lower") return "faster_lower_hr";
  if (pace === "faster" && hr === "same") return "faster_same_hr";
  if (pace === "faster" && hr === "higher") return "faster_higher_hr";
  if (pace === "same" && hr === "lower") return "same_pace_lower_hr";
  if (pace === "same" && hr === "higher") return "same_pace_higher_hr";
  if (pace === "slower" && hr === "lower") return "slower_lower_hr";
  if (pace === "slower" && hr === "same") return "slower_same_hr";
  return "slower_higher_hr";
}

function halfMetrics(
  result: PairDeltaResult,
  startM: number,
  endM: number,
): HalfSplit {
  let start: PairDeltaResult["samples"][number] | null = null;
  let end: PairDeltaResult["samples"][number] | null = null;
  for (const sample of result.samples) {
    if (sample.distanceM < startM || sample.distanceM > endM) continue;
    if (!start) start = sample;
    if (sample.timeGain !== null) end = sample;
  }
  const startGain = start?.timeGain ?? (startM <= (result.samples[0]?.distanceM ?? 0) ? 0 : null);
  return {
    distanceM: endM - startM,
    timeGain: end?.timeGain === null || end?.timeGain === undefined || startGain === null
      ? null
      : end.timeGain - startGain,
    hrDelta: meanField(result.samples, "hrDelta", startM, endM),
    paceDelta: meanField(result.samples, "paceDelta", startM, endM),
    efficiencyDeltaPct: meanField(result.samples, "efficiencyDeltaPct", startM, endM),
  };
}

function extremeSegment(segments: ComparisonSegment[], mode: "best" | "weakest"): ComparisonSegment | null {
  const complete = segments.filter((segment) => !segment.incomplete && segment.timeGain !== null);
  if (complete.length === 0) return null;
  return complete.reduce((best, segment) => (
    mode === "best"
      ? ((segment.timeGain as number) > (best.timeGain as number) ? segment : best)
      : ((segment.timeGain as number) < (best.timeGain as number) ? segment : best)
  ));
}

function kmLabel(meters: number): string {
  return `${formatDecimal(meters / 1000, meters % 1000 === 0 ? 0 : 2)} km`;
}

export function summarizePair(
  result: PairDeltaResult,
  segments: ComparisonSegment[],
  reference: DistanceTrackPoint[],
  comparison: DistanceTrackPoint[],
): PairSummary {
  const startM = result.samples[0]?.distanceM ?? 0;
  const midM = startM + (result.commonDistanceM - startM) / 2;
  const timeGain = result.endGain;
  const referenceEnd = timeAtDistance(reference, result.commonDistanceM);
  const comparisonEnd = timeAtDistance(comparison, result.commonDistanceM);
  const timeGainPct = referenceEnd && referenceEnd > 0 && timeGain !== null
    ? (timeGain / referenceEnd) * 100
    : null;
  const hrDelta = meanField(result.samples, "hrDelta");
  const paceDelta = meanField(result.samples, "paceDelta");
  const efficiencyDeltaPct = meanField(result.samples, "efficiencyDeltaPct");
  const classification = classifyComparison(paceDelta, hrDelta, timeGain);
  const firstHalf = halfMetrics(result, startM, midM);
  const secondHalf = halfMetrics(result, midM, result.commonDistanceM);
  const bestSegment = extremeSegment(segments, "best");
  const weakestSegment = extremeSegment(segments, "weakest");

  const observations: string[] = [];
  if (firstHalf.timeGain !== null && secondHalf.timeGain !== null) {
    if (secondHalf.timeGain > firstHalf.timeGain + 3) observations.push("Mer tid ble vunnet i andre halvdel enn i første.");
    else if (firstHalf.timeGain > secondHalf.timeGain + 3) observations.push("Mer tid ble vunnet i første halvdel enn i andre.");
    else observations.push("Tidsgevinsten var omtrent lik i første og andre halvdel.");
    if (secondHalf.timeGain < -3) observations.push("Det ble tapt tid i andre halvdel.");
  }
  if (firstHalf.paceDelta !== null && secondHalf.paceDelta !== null) {
    const first = Math.abs(firstHalf.paceDelta);
    const second = Math.abs(secondHalf.paceDelta);
    if (second + 2 < first) observations.push("Tempoforskjellen var jevnere i andre halvdel.");
    else if (first + 2 < second) observations.push("Tempoforskjellen var større i andre halvdel.");
  }
  if (firstHalf.hrDelta !== null && secondHalf.hrDelta !== null) {
    const rise = secondHalf.hrDelta - firstHalf.hrDelta;
    if (rise > HR_TOLERANCE_BPM) observations.push("Pulsforskjellen økte fra første til andre halvdel.");
    else if (rise < -HR_TOLERANCE_BPM) observations.push("Pulsforskjellen minket fra første til andre halvdel.");
  }
  const referenceRise = halfHeartRateRise(result, "referenceHr");
  const comparisonRise = halfHeartRateRise(result, "comparisonHr");
  if (referenceRise !== null && comparisonRise !== null) {
    if (comparisonRise + HR_TOLERANCE_BPM < referenceRise) {
      observations.push("Sammenligningsøkten hadde mindre pulsøkning fra første til andre halvdel.");
    } else if (comparisonRise > referenceRise + HR_TOLERANCE_BPM) {
      observations.push("Sammenligningsøkten hadde større pulsøkning fra første til andre halvdel.");
    }
  }
  const referencePaceSpread = halfPaceSpread(result, "referencePace");
  const comparisonPaceSpread = halfPaceSpread(result, "comparisonPace");
  if (referencePaceSpread !== null && comparisonPaceSpread !== null) {
    if (comparisonPaceSpread + PACE_TOLERANCE_SECONDS < referencePaceSpread) {
      observations.push("Sammenligningsøkten holdt et jevnere tempo mellom halvdelene.");
    } else if (referencePaceSpread + PACE_TOLERANCE_SECONDS < comparisonPaceSpread) {
      observations.push("Referanseøkten holdt et jevnere tempo mellom halvdelene.");
    }
  }

  const explanations = [
    "Dette er observasjoner fra de valgte øktene, ikke en vurdering av fysisk form.",
    "Høyere fart mot slutten er ikke det samme som redusert cardiac drift.",
    "Eksisterende decoupling beregnes per økt og brukes ikke som bevis for forskjellen mellom øktene.",
  ];

  const text = buildSummaryText({
    timeGain,
    commonDistanceM: result.commonDistanceM,
    hrDelta,
    secondHalfGain: secondHalf.timeGain,
    bestSegment,
    classification,
  });

  return {
    classification,
    classificationLabel: COMPARISON_CLASS_LABELS[classification],
    text,
    commonDistanceM: result.commonDistanceM,
    timeGain,
    timeGainPct: timeGainPct !== null && Number.isFinite(timeGainPct) ? timeGainPct : null,
    hrDelta,
    paceDelta,
    efficiencyDeltaPct,
    bestSegment,
    weakestSegment,
    firstHalf,
    secondHalf,
    observations,
    explanations,
  };
}

function buildSummaryText({
  timeGain,
  commonDistanceM,
  hrDelta,
  secondHalfGain,
  bestSegment,
  classification,
}: {
  timeGain: number | null;
  commonDistanceM: number;
  hrDelta: number | null;
  secondHalfGain: number | null;
  bestSegment: ComparisonSegment | null;
  classification: ComparisonClass;
}): string {
  if (classification === "insufficient_data" || timeGain === null) {
    return "Datagrunnlaget er ikke tilstrekkelig til en differanseoppsummering på felles distanse.";
  }
  const clock = formatSignedClock(Math.abs(timeGain)).replace(/^[+−]/, "");
  const direction = timeGain > 0 ? "raskere" : timeGain < 0 ? "langsommere" : "like rask";
  const parts = [
    timeGain === 0
      ? `Sammenligningsøkten var like rask over ${kmLabel(commonDistanceM)}.`
      : `Sammenligningsøkten var ${clock} ${direction} over ${kmLabel(commonDistanceM)}.`,
  ];
  if (hrDelta !== null) {
    const hrText = Math.abs(hrDelta) < 0.5
      ? "omtrent samme gjennomsnittspuls"
      : `${Math.abs(Math.round(hrDelta))} bpm ${hrDelta < 0 ? "lavere" : "høyere"} gjennomsnittspuls`;
    parts[0] = parts[0].replace(/\.$/, ` med ${hrText}.`);
  }
  if (secondHalfGain !== null && timeGain !== null && Math.abs(timeGain) >= 1) {
    parts.push(`I andre halvdel var tidsgevinsten ${formatSignedClock(secondHalfGain)}.`);
  }
  if (bestSegment && bestSegment.timeGain !== null) {
    parts.push(`Størst tidsgevinst blant hele segmenter var mellom ${kmLabel(bestSegment.startM)} og ${kmLabel(bestSegment.endM)}.`);
  }
  parts.push(`${COMPARISON_CLASS_LABELS[classification]}.`);
  return parts.join(" ");
}

function halfHeartRateRise(result: PairDeltaResult, key: "referenceHr" | "comparisonHr"): number | null {
  const startM = result.samples[0]?.distanceM ?? 0;
  const midM = startM + (result.commonDistanceM - startM) / 2;
  const first = meanField(result.samples, key, undefined, midM);
  const second = meanField(result.samples, key, midM, undefined);
  if (first === null || second === null) return null;
  return second - first;
}

function halfPaceSpread(result: PairDeltaResult, key: "referencePace" | "comparisonPace"): number | null {
  const startM = result.samples[0]?.distanceM ?? 0;
  const midM = startM + (result.commonDistanceM - startM) / 2;
  const first = meanField(result.samples, key, undefined, midM);
  const second = meanField(result.samples, key, midM, undefined);
  if (first === null || second === null) return null;
  return Math.abs(second - first);
}

export interface QualityInput {
  id: string;
  label: string;
  distanceM: number | null;
  temperatureC: number | null;
  ascentM: number | null;
  activityType: string | null;
  track: DistanceTrackPoint[];
  pointsMissingHrShare: number | null;
  pauseSeconds: number | null;
}

export interface QualityReport {
  commonDistanceM: number | null;
  rows: Array<{
    id: string;
    label: string;
    comparedShare: number | null;
    hrCoverage: number | null;
    pauseSeconds: number | null;
    activityType: string | null;
    temperatureC: number | null;
    ascentM: number | null;
    temperatureDeltaC: number | null;
    ascentDeltaM: number | null;
    altitudeProfileDeltaM: number | null;
  }>;
  warnings: string[];
  routeNote: string;
}

function comparedHeartRateCoverage(track: DistanceTrackPoint[], commonDistanceM: number | null): number | null {
  let total = 0;
  let present = 0;
  for (const point of track) {
    if (commonDistanceM !== null && point.distanceM > commonDistanceM + 1) break;
    total += 1;
    if (point.heartRate !== null) present += 1;
  }
  if (total === 0) return null;
  return present / total;
}

function altitudeProfileDelta(
  reference: DistanceTrackPoint[],
  comparison: DistanceTrackPoint[],
  commonDistanceM: number | null,
): number | null {
  if (commonDistanceM === null) return null;
  let sum = 0;
  let count = 0;
  let cursor = 0;
  for (const point of reference) {
    if (point.distanceM > commonDistanceM) break;
    if (point.altitudeM === null) continue;
    while (cursor < comparison.length - 1 && comparison[cursor].distanceM < point.distanceM) cursor += 1;
    const current = comparison[cursor];
    const previous = comparison[cursor - 1];
    const candidates = [current, previous].filter((item): item is DistanceTrackPoint => Boolean(item));
    let best: DistanceTrackPoint | null = null;
    let bestDelta = Number.POSITIVE_INFINITY;
    for (const candidate of candidates) {
      const delta = Math.abs(candidate.distanceM - point.distanceM);
      if (delta < bestDelta) {
        best = candidate;
        bestDelta = delta;
      }
    }
    if (!best || best.altitudeM === null || bestDelta > 25) continue;
    if (best.breakBefore && bestDelta > 1) continue;
    sum += Math.abs(best.altitudeM - point.altitudeM);
    count += 1;
  }
  if (count < 3) return null;
  return sum / count;
}

export function buildQualityReport(
  activities: QualityInput[],
  referenceId: string,
  commonDistanceM: number | null,
): QualityReport {
  const reference = activities.find((item) => item.id === referenceId) ?? activities[0];
  const warnings: string[] = [];
  const rows = activities.map((item) => {
    const comparedShare = item.distanceM && item.distanceM > 0 && commonDistanceM !== null
      ? Math.min(1, commonDistanceM / item.distanceM)
      : null;
    const isReference = item.id === reference?.id;
    return {
      id: item.id,
      label: item.label,
      comparedShare,
      hrCoverage: comparedHeartRateCoverage(item.track, commonDistanceM),
      pauseSeconds: item.pauseSeconds,
      activityType: item.activityType,
      temperatureC: item.temperatureC,
      ascentM: item.ascentM,
      temperatureDeltaC: isReference || reference?.temperatureC == null || item.temperatureC == null
        ? null
        : item.temperatureC - reference.temperatureC,
      ascentDeltaM: isReference || reference?.ascentM == null || item.ascentM == null
        ? null
        : item.ascentM - reference.ascentM,
      altitudeProfileDeltaM: isReference || !reference
        ? null
        : altitudeProfileDelta(reference.track, item.track, commonDistanceM),
    };
  });

  if (commonDistanceM !== null) {
    for (const item of activities) {
      if (item.distanceM !== null && item.distanceM - commonDistanceM > 50) {
        warnings.push(`Kun de første ${formatDecimal(commonDistanceM / 1000, 2)} km sammenlignes for ${item.label}.`);
      }
    }
  }

  for (const item of activities) {
    if (item.id === reference?.id) continue;
    if (reference?.temperatureC === null || reference?.temperatureC === undefined || item.temperatureC === null) {
      warnings.push(`Temperaturforskjell mot ${item.label} er ukjent fordi temperatur mangler.`);
    } else {
      const delta = item.temperatureC - reference.temperatureC;
      if (Math.abs(delta) >= 1) {
        warnings.push(`${item.label} hadde ${formatDecimal(Math.abs(delta), 0)} °C ${delta > 0 ? "høyere" : "lavere"} temperatur.`);
      }
    }
    if (reference?.ascentM === null || reference?.ascentM === undefined || item.ascentM === null) {
      warnings.push(`Forskjell i høydemeter mot ${item.label} er ukjent fordi høydemeter mangler.`);
    } else if (Math.abs(item.ascentM - reference.ascentM) >= 30) {
      warnings.push(`Høydeprofilen mot ${item.label} skiller seg med ${formatDecimal(Math.abs(item.ascentM - reference.ascentM), 0)} høydemeter.`);
    }
    const coverage = rows.find((row) => row.id === item.id)?.hrCoverage;
    if (coverage !== null && coverage !== undefined && coverage < 0.95) {
      warnings.push(`Pulsen mangler på ${formatDecimal((1 - coverage) * 100, 0)} % av sammenligningsdistansen for ${item.label}.`);
    }
    const profile = rows.find((row) => row.id === item.id)?.altitudeProfileDeltaM;
    if (profile === null || profile === undefined) {
      warnings.push(`Høydeprofilforskjell mot ${item.label} er ukjent fordi høydedata mangler.`);
    } else if (profile >= 15) {
      warnings.push(`Rutene mot ${item.label} har vesentlig forskjellig høydeprofil.`);
    }
  }

  return {
    commonDistanceM,
    rows,
    warnings,
    routeNote: "Rutelikhet er ikke verifisert.",
  };
}

export function formatHalfValue(kind: "time" | "hr" | "pace" | "efficiency", value: number | null): string {
  if (value === null) return "—";
  if (kind === "time") return formatSignedClock(value);
  if (kind === "hr") return `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(Math.round(value))} bpm`;
  if (kind === "pace") return formatSignedPacePerKm(value);
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toLocaleString("nb-NO", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %`;
}
