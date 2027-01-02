export type TimelinePoint = { date: string; value: number | null };

export type TimelineSeriesMeta = {
  unit?: string;
  temporal_semantics?: string;
  native_cadence_days?: number;
  show_gaps?: boolean;
};

export function groupSeriesByUnit(
  keys: string[],
  meta: Record<string, TimelineSeriesMeta>,
): string[][] {
  const groups: string[][] = [];
  const index = new Map<string, number>();
  keys.forEach((key) => {
    const unit = meta[key]?.unit || "ukjent";
    const existing = index.get(unit);
    if (existing == null) {
      index.set(unit, groups.length);
      groups.push([key]);
      return;
    }
    groups[existing].push(key);
  });
  return groups;
}

export function sharesRawAxis(groups: string[][]): boolean {
  return groups.length <= 1;
}

export function seriesShowsGaps(meta?: TimelineSeriesMeta): boolean {
  if (!meta) return false;
  if (typeof meta.show_gaps === "boolean") return meta.show_gaps;
  const semantics = meta.temporal_semantics;
  if (semantics === "snapshot" || semantics === "rolling_best" || semantics === "derived_state") {
    return false;
  }
  return (meta.native_cadence_days ?? 1) <= 1;
}

function addDays(iso: string, days: number): string {
  const [year, month, day] = iso.split("-").map(Number);
  const next = new Date(year, month - 1, day + days);
  const mm = String(next.getMonth() + 1).padStart(2, "0");
  const dd = String(next.getDate()).padStart(2, "0");
  return `${next.getFullYear()}-${mm}-${dd}`;
}

export type TimelineRow = Record<string, string | number | null>;

/** Felles datoakse slik at samme hover-strek treffer samme dag i alle paneler. */
export function alignTimelineRows(
  series: Record<string, TimelinePoint[]>,
): TimelineRow[] {
  const dates = new Set<string>();
  const byKey = new Map<string, Map<string, number | null>>();
  Object.entries(series).forEach(([key, points]) => {
    const values = new Map<string, number | null>();
    points.forEach((point) => {
      dates.add(point.date);
      values.set(point.date, point.value);
    });
    byKey.set(key, values);
  });
  return Array.from(dates)
    .sort((a, b) => a.localeCompare(b))
    .map((date) => {
      const row: TimelineRow = { date };
      byKey.forEach((values, key) => {
        row[key] = values.has(date) ? values.get(date) ?? null : null;
      });
      return row;
    });
}

export type YDomain = [number, number];

export function timelineNumericValues(
  rows: TimelineRow[],
  keys: string[],
): number[] {
  const values: number[] = [];
  rows.forEach((row) => {
    keys.forEach((key) => {
      const value = row[key];
      if (typeof value === "number" && Number.isFinite(value)) values.push(value);
    });
  });
  return values;
}

/** Tilpasset linjeskala med padding, uten å overdrive små endringer. */
export function autoTimelineYDomain(values: number[]): YDomain | null {
  if (values.length === 0) return null;
  const dataMin = Math.min(...values);
  const dataMax = Math.max(...values);
  const span = dataMax - dataMin;
  if (span === 0) {
    const pad = Math.abs(dataMin) * 0.08 || 1;
    return [dataMin - pad, dataMax + pad];
  }
  const pad = Math.max(span * 0.14, Math.abs((dataMin + dataMax) / 2) * 0.04);
  let min = dataMin - pad;
  let max = dataMax + pad;
  const minSpan = Math.max(span * 1.45, Math.abs((dataMin + dataMax) / 2) * 0.18, 1);
  if (max - min < minSpan) {
    const mid = (dataMin + dataMax) / 2;
    min = mid - minSpan / 2;
    max = mid + minSpan / 2;
  }
  if (dataMin < 0 && dataMax > 0) {
    min = Math.min(min, 0);
    max = Math.max(max, 0);
  } else if (dataMin >= 0 && min < 0) {
    min = 0;
  }
  return [min, max];
}

export function zoomTimelineYDomain(
  domain: YDomain,
  deltaY: number,
  anchorRatio: number,
  baseSpan: number,
  dataRange?: YDomain,
): YDomain {
  const [min, max] = domain;
  const span = Math.max(max - min, Number.EPSILON);
  const factor = deltaY < 0 ? 0.82 : 1.22;
  const minSpan = Math.max(baseSpan * 0.02, 1e-6);
  const maxSpan = Math.max(baseSpan * 8, span);
  const nextSpan = Math.min(maxSpan, Math.max(minSpan, span * factor));
  const ratio = Math.min(1, Math.max(0, anchorRatio));
  const anchor = min + span * ratio;
  let nextMin = anchor - nextSpan * ratio;
  let nextMax = nextMin + nextSpan;
  if (dataRange) {
    const [dataMin, dataMax] = dataRange;
    if (nextMax < dataMin) {
      nextMax = dataMin + nextSpan * 0.15;
      nextMin = nextMax - nextSpan;
    } else if (nextMin > dataMax) {
      nextMin = dataMax - nextSpan * 0.15;
      nextMax = nextMin + nextSpan;
    }
  }
  return [nextMin, nextMax];
}

export function formatTimelineYTick(value: number, unit?: string): string {
  if (!Number.isFinite(value)) return "";
  const normalized = (unit || "").toLowerCase();
  if (normalized.includes("min/km") || normalized.includes("s/km") || normalized.includes("sek/km") || normalized.endsWith("/km")) {
    const seconds = normalized.includes("min") && value < 20 ? value * 60 : value;
    const rounded = Math.round(seconds);
    const minutes = Math.floor(rounded / 60);
    const rest = rounded % 60;
    return `${minutes}:${String(rest).padStart(2, "0")}`;
  }
  const abs = Math.abs(value);
  const digits = abs >= 100 ? 0 : abs >= 10 ? 1 : 2;
  return value
    .toFixed(digits)
    .replace(/\.0+$/, "")
    .replace(/(\.\d*[1-9])0+$/, "$1");
}

export function insertGapNulls(
  points: Array<{ date: string; value: number }>,
  showGaps: boolean,
): TimelinePoint[] {
  if (!showGaps || points.length < 2) {
    return points.map((point) => ({ date: point.date, value: point.value }));
  }
  const byDate = new Map(points.map((point) => [point.date, point.value]));
  const ordered = [...points].sort((a, b) => a.date.localeCompare(b.date));
  const rows: TimelinePoint[] = [];
  let cursor = ordered[0].date;
  const end = ordered[ordered.length - 1].date;
  while (cursor <= end) {
    rows.push({
      date: cursor,
      value: byDate.has(cursor) ? (byDate.get(cursor) as number) : null,
    });
    cursor = addDays(cursor, 1);
  }
  return rows;
}
