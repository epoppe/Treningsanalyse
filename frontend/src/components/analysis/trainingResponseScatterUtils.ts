import { format, parseISO } from "date-fns";
import { nb } from "date-fns/locale";
import { formatPace, paceSecondsFromKmh } from "@/components/analysis/SegmentSpeedAtHr";
import {
  blockIdentity,
  validityFor,
  type TrainingResponseVariableId,
  type BlockValidity,
} from "@/components/analysis/trainingResponseBasis";
import type { SpeedResponseBlock } from "@/types/analysis";

export interface ScatterExposure {
  key: "average_weekly_tss" | "threshold_session_count" | "vo2_session_count" | "easy_session_minutes_per_week" | "long_aerobic_minutes" | "near_lt2_minutes_per_week" | "high_intensity_work_minutes_per_week";
  axisTitle: string;
  valueLabel: string;
  integer: boolean;
}

export interface TrainingResponseScatterPoint {
  id: string;
  blockIndex: number | null;
  startDate: string;
  endDate: string;
  referenceStart: string | null;
  referenceEnd: string | null;
  loadStart: string | null;
  loadEnd: string | null;
  followStart: string | null;
  followEnd: string | null;
  x: number;
  y: number;
  exposureLabel: string;
  averageWeeklyTss: number | null;
  speedBeforeKmh: number | null;
  speedAfterKmh: number | null;
  speedChangeKmh: number | null;
  speedChangePct: number;
  paceBeforeSeconds: number | null;
  paceAfterSeconds: number | null;
  quality: string | null;
  qualityReasons: string[];
  coincidentCount: number;
}

export const SCATTER_EXPOSURE: Record<TrainingResponseVariableId, ScatterExposure> = {
  load: { key: "average_weekly_tss", axisTitle: "Ukentlig TSS", valueLabel: "Ukentlig TSS", integer: false },
  threshold: { key: "threshold_session_count", axisTitle: "Terskeløkter på 28 dager", valueLabel: "Terskeløkter", integer: true },
  vo2: { key: "vo2_session_count", axisTitle: "VO2-økter på 28 dager", valueLabel: "VO2-økter", integer: true },
  easy: { key: "easy_session_minutes_per_week", axisTitle: "Rolig løping, minutter per uke", valueLabel: "Rolig løping", integer: false },
  long: { key: "long_aerobic_minutes", axisTitle: "Langturer, minutter på 28 dager", valueLabel: "Langturer", integer: false },
  thresholdTime: { key: "near_lt2_minutes_per_week", axisTitle: "Minutter nær LT2 per uke", valueLabel: "Minutter nær LT2", integer: false },
};

export function finiteNumber(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  return value;
}

export function paceSecondsForDisplay(speedKmh: number | null, paceSeconds: number | null) {
  const stored = finiteNumber(paceSeconds);
  if (stored != null && stored > 0) return stored;
  const speed = finiteNumber(speedKmh);
  if (speed == null || speed <= 0) return null;
  return paceSecondsFromKmh(speed);
}

export function formatPaceLabel(seconds: number | null) {
  if (seconds == null) return null;
  return `${formatPace(seconds)} min/km`;
}

export function formatNbNumber(value: number, digits = 1) {
  return new Intl.NumberFormat("nb-NO", {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  }).format(value);
}

export function formatSignedPercent(value: number) {
  const formatted = new Intl.NumberFormat("nb-NO", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Math.abs(value));
  if (value > 0) return `+${formatted} %`;
  if (value < 0) return `−${formatted} %`;
  return `${formatted} %`;
}

export function formatSignedNumber(value: number, digits = 2) {
  const formatted = formatNbNumber(Math.abs(value), digits);
  if (value > 0) return `+${formatted}`;
  if (value < 0) return `−${formatted}`;
  return formatted;
}

function formatDay(value: string) {
  return format(parseISO(value.slice(0, 10)), "d. MMMM yyyy", { locale: nb });
}

export function formatPeriodRange(start: string, end: string) {
  const startDate = parseISO(start.slice(0, 10));
  const endDate = parseISO(end.slice(0, 10));
  if (startDate.getFullYear() === endDate.getFullYear()) {
    return `${format(startDate, "d. MMMM", { locale: nb })} – ${format(endDate, "d. MMMM yyyy", { locale: nb })}`;
  }
  return `${formatDay(start)} – ${formatDay(end)}`;
}

export function formatOptionalRange(start: string | null, end: string | null) {
  if (!start || !end) return null;
  return formatPeriodRange(start, end);
}

function qualityReasonsFor(block: SpeedResponseBlock, variable: TrainingResponseVariableId) {
  if (variable === "threshold") return block.threshold_exclusion_reasons || block.quality_reasons || [];
  if (variable === "vo2") return block.vo2_exclusion_reasons || block.quality_reasons || [];
  if (variable === "easy" || variable === "long") return block.easy_volume_exclusion_reasons || block.quality_reasons || [];
  if (variable === "thresholdTime") return block.threshold_time_exclusion_reasons || block.quality_reasons || [];
  return block.exclusion_reasons || block.quality_reasons || [];
}

export function buildTrainingResponseScatterPoints(
  blocks: SpeedResponseBlock[] | undefined,
  variable: TrainingResponseVariableId,
  options?: { exposure?: ScatterExposure; validity?: BlockValidity },
): TrainingResponseScatterPoint[] {
  const exposure = options?.exposure || SCATTER_EXPOSURE[variable];
  const validity = options?.validity || validityFor(variable);
  const points = (blocks || [])
    .filter((block) => block[validity] === true)
    .flatMap((block) => {
      const x = finiteNumber(block[exposure.key]);
      const y = finiteNumber(block.speed_change_pct);
      if (x == null || y == null) return [];
      const speedBefore = finiteNumber(block.speed_before_kmh);
      const speedAfter = finiteNumber(block.speed_after_kmh);
      return [{
        id: blockIdentity(block),
        blockIndex: block.block_index ?? null,
        startDate: block.start_date,
        endDate: block.end_date,
        referenceStart: block.reference_start || null,
        referenceEnd: block.reference_end || null,
        loadStart: block.load_start || null,
        loadEnd: block.load_end || null,
        followStart: block.follow_start || null,
        followEnd: block.follow_end || null,
        x,
        y,
        exposureLabel: exposure.valueLabel,
        averageWeeklyTss: finiteNumber(block.average_weekly_tss),
        speedBeforeKmh: speedBefore,
        speedAfterKmh: speedAfter,
        speedChangeKmh: finiteNumber(block.speed_change_kmh),
        speedChangePct: y,
        paceBeforeSeconds: paceSecondsForDisplay(speedBefore, finiteNumber(block.pace_before_seconds_per_km)),
        paceAfterSeconds: paceSecondsForDisplay(speedAfter, finiteNumber(block.pace_after_seconds_per_km)),
        quality: block.quality || null,
        qualityReasons: qualityReasonsFor(block, variable),
        coincidentCount: 1,
      }];
    })
    .sort((left, right) => left.startDate.localeCompare(right.startDate) || left.id.localeCompare(right.id));

  const counts = new Map<string, number>();
  for (const point of points) {
    const key = `${point.x}|${point.y}`;
    counts.set(key, (counts.get(key) || 0) + 1);
  }
  return points.map((point) => ({
    ...point,
    coincidentCount: counts.get(`${point.x}|${point.y}`) || 1,
  }));
}

export function scatterDomain(
  values: number[],
  includeZero: boolean,
  integer: boolean,
  floorAtZero = false,
): [number, number] {
  const finite = values.filter((value) => Number.isFinite(value));
  let min = finite.length > 0 ? Math.min(...finite) : 0;
  let max = finite.length > 0 ? Math.max(...finite) : 1;
  if (includeZero) {
    min = Math.min(min, 0);
    max = Math.max(max, 0);
  }
  if (min === max) {
    const pad = integer ? 1 : Math.max(Math.abs(min) * 0.1, 1);
    min -= pad;
    max += pad;
  } else {
    const pad = (max - min) * 0.08;
    min -= pad;
    max += pad;
  }
  if (includeZero) {
    min = Math.min(min, 0);
    max = Math.max(max, 0);
  }
  if (floorAtZero && finite.every((value) => value >= 0)) {
    min = Math.max(min, 0);
  }
  if (integer) {
    min = Math.floor(min);
    max = Math.ceil(max);
    if (min === max) max += 1;
  }
  return [min, max];
}

export function coincidentPoints(points: TrainingResponseScatterPoint[], selected: TrainingResponseScatterPoint) {
  return points.filter((point) => point.x === selected.x && point.y === selected.y);
}
