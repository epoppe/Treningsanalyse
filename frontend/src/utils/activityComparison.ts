/** Sammenligning av to løpeturer. FIT-fart og snittfart er lagret i m/s. Tempo er sek/km. */

export const CURRENT_COLOR = "#2563eb";
export const PREVIOUS_COLOR = "#ea580c";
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
