/** Sammenligning av løpeturer. FIT-fart og snittfart er lagret i m/s. Tempo er sek/km. */

export const CURRENT_COLOR = "#2563eb";
export const PREVIOUS_COLOR = "#ea580c";
export const MAX_COMPARISON_ACTIVITIES = 5;
export const COMPARISON_PAGE_SIZE = 25;

export interface ComparisonSeriesStyle {
  color: string;
  dash: string;
  marker: string;
}

export const COMPARISON_SERIES_STYLES: ComparisonSeriesStyle[] = [
  { color: CURRENT_COLOR, dash: "solid", marker: "━" },
  { color: PREVIOUS_COLOR, dash: "dash", marker: "┅" },
  { color: "#15803d", dash: "dot", marker: "┈" },
  { color: "#7e22ce", dash: "dashdot", marker: "┉" },
  { color: "#be185d", dash: "longdash", marker: "╌" },
];

export type ComparisonSource = "suggested" | "manual";

export interface ComparisonSelection {
  activityId: string;
  source: ComparisonSource;
  colorIndex: number;
}

export function comparisonStyle(colorIndex: number): ComparisonSeriesStyle {
  return COMPARISON_SERIES_STYLES[colorIndex] ?? COMPARISON_SERIES_STYLES[0];
}

export function addComparisonSelection(
  current: ComparisonSelection[],
  activityId: string,
  referenceId: string,
  source: ComparisonSource,
): ComparisonSelection[] {
  if (!activityId || activityId === referenceId) return current;
  if (current.some((item) => item.activityId === activityId)) return current;
  if (current.length >= MAX_COMPARISON_ACTIVITIES - 1) return current;
  const used = new Set(current.map((item) => item.colorIndex));
  const colorIndex = [1, 2, 3, 4].find((slot) => !used.has(slot)) ?? 1;
  return [...current, { activityId, source, colorIndex }];
}

export function removeComparisonSelection(
  current: ComparisonSelection[],
  activityId: string,
): ComparisonSelection[] {
  return current.filter((item) => item.activityId !== activityId);
}
export const FIT_SPEED_MPS_TO_KMH = 3.6;
/** Samme gap-terskel som FIT-intervallstrukturen: større hopp tegnes ikke som sammenhengende linje. */
export const LARGE_GAP_SECONDS = 5;
export const MISSING_VALUE = "—";

export type FitRecord = Record<string, unknown>;

export interface ComparisonSeries {
  x: number[];
  y: Array<number | null>;
  hover: string[];
}

export interface SeriesBuildResult {
  series: ComparisonSeries | null;
  missingTimestamps: boolean;
  missingValues: boolean;
  missingStart: boolean;
}

const NB = "nb-NO";

export function finiteNumber(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

/** Naive tidsstempler fra API og Parquet er UTC. */
export function parseUtcMs(value: unknown): number | null {
  if (value instanceof Date) {
    const ms = value.getTime();
    return Number.isFinite(ms) ? ms : null;
  }
  if (typeof value !== "string" || value.trim() === "") return null;
  const trimmed = value.trim();
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(trimmed);
  const normalized = hasZone ? trimmed : `${trimmed.replace(" ", "T")}Z`;
  const ms = Date.parse(normalized);
  return Number.isFinite(ms) ? ms : null;
}

export function speedMpsToKmh(speedMps: number | null): number | null {
  if (speedMps === null) return null;
  return speedMps * FIT_SPEED_MPS_TO_KMH;
}

export function paceLabelFromKmh(speedKmh: number | null): string {
  if (speedKmh === null || speedKmh <= 0) return "Tempo utilgjengelig";
  return `${formatPaceSeconds(3600 / speedKmh)} min/km`;
}

export function formatPaceSeconds(secondsPerKm: number): string {
  const rounded = Math.round(secondsPerKm);
  const sign = rounded < 0 ? "−" : "";
  const absolute = Math.abs(rounded);
  const minutes = Math.floor(absolute / 60);
  const seconds = absolute % 60;
  return `${sign}${minutes}:${seconds.toString().padStart(2, "0")}`;
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null) return MISSING_VALUE;
  const rounded = Math.round(seconds);
  const sign = rounded < 0 ? "−" : "";
  const absolute = Math.abs(rounded);
  const hours = Math.floor(absolute / 3600);
  const minutes = Math.floor((absolute % 3600) / 60);
  const secs = absolute % 60;
  if (hours > 0) {
    return `${sign}${hours}:${minutes.toString().padStart(2, "0")}:${secs.toString().padStart(2, "0")}`;
  }
  return `${sign}${minutes}:${secs.toString().padStart(2, "0")}`;
}

export function formatDecimal(value: number | null, digits: number, unit = ""): string {
  if (value === null) return MISSING_VALUE;
  const formatted = value.toLocaleString(NB, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  return unit ? `${formatted}${unit}` : formatted;
}

export function formatSignedDecimal(value: number | null, digits: number, unit = ""): string {
  if (value === null) return MISSING_VALUE;
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  const formatted = Math.abs(value).toLocaleString(NB, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  return `${sign}${formatted}${unit}`;
}

export function formatSignedInteger(value: number | null, unit = ""): string {
  if (value === null) return MISSING_VALUE;
  const rounded = Math.round(value);
  const sign = rounded > 0 ? "+" : rounded < 0 ? "−" : "";
  return `${sign}${Math.abs(rounded)}${unit}`;
}

export function difference(current: number | null, previous: number | null): number | null {
  if (current === null || previous === null) return null;
  return current - previous;
}

export function formatSignedDuration(seconds: number | null): string {
  if (seconds === null) return MISSING_VALUE;
  if (seconds === 0) return "0:00";
  const sign = seconds > 0 ? "+" : "−";
  return `${sign}${formatDuration(Math.abs(seconds))}`;
}

export function formatSignedPace(seconds: number | null): string {
  if (seconds === null) return MISSING_VALUE;
  if (Math.round(seconds) === 0) return "0:00 min/km";
  const sign = seconds > 0 ? "+" : "−";
  return `${sign}${formatPaceSeconds(Math.abs(seconds))} min/km`;
}

export function formatElapsed(seconds: number): string {
  return formatDuration(seconds);
}

interface PreparedSample {
  elapsed: number;
  value: number | null;
}

export function buildComparisonSeries(
  records: FitRecord[] | null | undefined,
  activityStart: unknown,
  valueKey: "heart_rate" | "speed",
  options?: { convertSpeedToKmh?: boolean },
): SeriesBuildResult {
  const startMs = parseUtcMs(activityStart);
  if (startMs === null) {
    return { series: null, missingTimestamps: false, missingValues: false, missingStart: true };
  }
  if (!records || records.length === 0) {
    return { series: null, missingTimestamps: false, missingValues: true, missingStart: false };
  }

  let missingTimestamps = false;
  const prepared: PreparedSample[] = [];
  for (const record of records) {
    const timestampMs = parseUtcMs(record.timestamp);
    if (timestampMs === null) {
      missingTimestamps = true;
      continue;
    }
    const raw = finiteNumber(record[valueKey]);
    const value = valueKey === "speed" && options?.convertSpeedToKmh
      ? speedMpsToKmh(raw)
      : raw;
    prepared.push({
      elapsed: (timestampMs - startMs) / 1000,
      value,
    });
  }

  prepared.sort((left, right) => left.elapsed - right.elapsed);

  const deduped: PreparedSample[] = [];
  for (const sample of prepared) {
    const previous = deduped[deduped.length - 1];
    if (previous && previous.elapsed === sample.elapsed) continue;
    deduped.push(sample);
  }

  if (deduped.length === 0) {
    return { series: null, missingTimestamps: true, missingValues: true, missingStart: false };
  }

  const x: number[] = [];
  const y: Array<number | null> = [];
  const hover: string[] = [];
  let validCount = 0;

  deduped.forEach((sample, index) => {
    if (index > 0) {
      const gap = sample.elapsed - deduped[index - 1].elapsed;
      if (gap > LARGE_GAP_SECONDS) {
        x.push(deduped[index - 1].elapsed + gap / 2);
        y.push(null);
        hover.push("");
      }
    }
    x.push(sample.elapsed);
    y.push(sample.value);
    if (sample.value === null) {
      hover.push("Mangler måling");
    } else if (valueKey === "speed") {
      validCount += 1;
      hover.push(`${formatDecimal(sample.value, 1)} km/t<br>${paceLabelFromKmh(sample.value)}`);
    } else {
      validCount += 1;
      hover.push(`${Math.round(sample.value)} bpm`);
    }
  });

  if (validCount === 0) {
    return { series: null, missingTimestamps, missingValues: true, missingStart: false };
  }

  return {
    series: { x, y, hover },
    missingTimestamps,
    missingValues: false,
    missingStart: false,
  };
}

export function sharedAxisEnd(seriesList: Array<ComparisonSeries | null>): number | null {
  let end: number | null = null;
  for (const series of seriesList) {
    if (!series || series.x.length === 0) continue;
    const last = series.x[series.x.length - 1];
    if (end === null || last > end) end = last;
  }
  return end;
}

/** Lagret FIT-distanse er kumulativ og oppgitt i meter. */
export const DISTANCE_METERS_TO_KM = 0.001;
/** Tilbakegang på høyst 5 meter regnes som målestøy og flytter ikke den plottede distansen bakover. */
export const SMALL_DISTANCE_REGRESSION_METERS = 5;
export const TIME_LOOKUP_TOLERANCE_SECONDS = 2;
export const DISTANCE_LOOKUP_TOLERANCE_METERS = 25;

export type ComparisonAxisMode = "time" | "distance";

export interface PreparedPoint {
  elapsed: number;
  distanceM: number | null;
  heartRate: number | null;
  speedKmh: number | null;
  altitudeM: number | null;
}

export interface DistanceSeriesResult {
  series: ComparisonSeries | null;
  usable: boolean;
  truncated: boolean;
  missingDistance: boolean;
}

export function prepareComparisonPoints(
  records: FitRecord[] | null | undefined,
  activityStart: unknown,
): PreparedPoint[] {
  const startMs = parseUtcMs(activityStart);
  if (startMs === null || !records || records.length === 0) return [];

  const points: PreparedPoint[] = [];
  for (const record of records) {
    const timestampMs = parseUtcMs(record.timestamp);
    if (timestampMs === null) continue;
    const distance = finiteNumber(record.distance);
    points.push({
      elapsed: (timestampMs - startMs) / 1000,
      distanceM: distance !== null && distance >= 0 ? distance : null,
      heartRate: finiteNumber(record.heart_rate),
      speedKmh: speedMpsToKmh(finiteNumber(record.speed)),
      altitudeM: finiteNumber(record.altitude),
    });
  }
  points.sort((left, right) => left.elapsed - right.elapsed);

  const deduped: PreparedPoint[] = [];
  for (const point of points) {
    const previous = deduped[deduped.length - 1];
    if (previous && previous.elapsed === point.elapsed) continue;
    deduped.push(point);
  }
  return deduped;
}

function metricValue(point: PreparedPoint, metric: "heart_rate" | "speed"): number | null {
  return metric === "heart_rate" ? point.heartRate : point.speedKmh;
}

function hoverFor(metric: "heart_rate" | "speed", value: number | null): string {
  if (value === null) return "Mangler måling";
  if (metric === "speed") return `${formatDecimal(value, 1)} km/t<br>${paceLabelFromKmh(value)}`;
  return `${Math.round(value)} bpm`;
}

export function buildDistanceSeries(
  points: PreparedPoint[],
  metric: "heart_rate" | "speed",
): DistanceSeriesResult {
  if (points.length === 0) {
    return { series: null, usable: false, truncated: false, missingDistance: true };
  }

  const x: number[] = [];
  const y: Array<number | null> = [];
  const hover: string[] = [];
  let acceptedDistance: number | null = null;
  let previousElapsed: number | null = null;
  let skippedSincePlot = false;
  let truncated = false;
  let missingDistance = false;
  let validCount = 0;
  let progressed = false;

  for (const point of points) {
    if (point.distanceM === null) {
      missingDistance = true;
      skippedSincePlot = true;
      continue;
    }

    let plotted = point.distanceM;
    if (acceptedDistance !== null) {
      const regression = acceptedDistance - point.distanceM;
      if (regression > SMALL_DISTANCE_REGRESSION_METERS) {
        truncated = true;
        break;
      }
      if (regression > 0) plotted = acceptedDistance;
      if (point.distanceM === acceptedDistance || plotted === acceptedDistance) {
        skippedSincePlot = true;
        continue;
      }
    }

    if (previousElapsed !== null) {
      const gap = point.elapsed - previousElapsed;
      if (skippedSincePlot || gap > LARGE_GAP_SECONDS) {
        x.push((acceptedDistance ?? plotted) * DISTANCE_METERS_TO_KM);
        y.push(null);
        hover.push("");
      }
    }

    const value = metricValue(point, metric);
    const distanceKm = plotted * DISTANCE_METERS_TO_KM;
    x.push(distanceKm);
    y.push(value);
    hover.push(`${formatDecimal(distanceKm, 2)} km<br>${hoverFor(metric, value)}`);
    if (value !== null) validCount += 1;
    if (acceptedDistance !== null && plotted > acceptedDistance) progressed = true;
    acceptedDistance = plotted;
    previousElapsed = point.elapsed;
    skippedSincePlot = false;
  }

  const usable = progressed && acceptedDistance !== null;
  if (!usable || validCount === 0) {
    return {
      series: null,
      usable,
      truncated,
      missingDistance: missingDistance || acceptedDistance === null,
    };
  }
  return {
    series: { x, y, hover },
    usable: true,
    truncated,
    missingDistance,
  };
}

/** Første måling ved hver akseptert distanse, i kronologisk rekkefølge. */
export function distanceLookupPoints(points: PreparedPoint[]): PreparedPoint[] {
  const accepted: PreparedPoint[] = [];
  let acceptedDistance: number | null = null;
  for (const point of points) {
    if (point.distanceM === null) continue;
    if (acceptedDistance !== null) {
      const regression = acceptedDistance - point.distanceM;
      if (regression > SMALL_DISTANCE_REGRESSION_METERS) break;
      if (point.distanceM <= acceptedDistance) continue;
    }
    accepted.push(point);
    acceptedDistance = point.distanceM;
  }
  return accepted;
}

export function lookupKeyedPoint(
  keyed: PreparedPoint[],
  mode: ComparisonAxisMode,
  target: number,
): PreparedPoint | null {
  if (keyed.length === 0) return null;

  const valueAt = (point: PreparedPoint) => (mode === "time" ? point.elapsed : (point.distanceM as number));
  let low = 0;
  let high = keyed.length - 1;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (valueAt(keyed[mid]) < target) low = mid + 1;
    else high = mid;
  }
  const candidates = [keyed[low], keyed[low - 1]].filter((point): point is PreparedPoint => Boolean(point));
  let best: PreparedPoint | null = null;
  let bestDelta = Number.POSITIVE_INFINITY;
  for (const candidate of candidates) {
    const delta = Math.abs(valueAt(candidate) - target);
    if (delta < bestDelta) {
      best = candidate;
      bestDelta = delta;
    }
  }
  const tolerance = mode === "time" ? TIME_LOOKUP_TOLERANCE_SECONDS : DISTANCE_LOOKUP_TOLERANCE_METERS;
  if (!best || bestDelta > tolerance) return null;
  return best;
}

export function lookupPreparedPoint(
  points: PreparedPoint[],
  mode: ComparisonAxisMode,
  target: number,
): PreparedPoint | null {
  const keyed = mode === "time" ? points : distanceLookupPoints(points);
  return lookupKeyedPoint(keyed, mode, target);
}

export function sameAxisRange(
  left: [number, number] | null,
  right: [number, number] | null,
): boolean {
  if (left === null || right === null) return left === right;
  return Math.abs(left[0] - right[0]) < 1e-6 && Math.abs(left[1] - right[1]) < 1e-6;
}

export function formatAxisValue(mode: ComparisonAxisMode, value: number): string {
  if (mode === "time") return formatElapsed(value);
  return `${formatDecimal(value, 2)} km`;
}
