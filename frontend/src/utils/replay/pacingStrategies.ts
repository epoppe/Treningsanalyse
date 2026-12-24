import type { ReplaySample } from "@/types/replay";
import { constantPacerSamples, targetFromTime, type PaceTarget } from "./virtualPacer";

export type PacingStrategy = "EVEN_SPLIT" | "NEGATIVE_SPLIT" | "POSITIVE_SPLIT" | "CUSTOM_SPLITS" | "HISTORICAL_PACING";

export interface SplitInterval {
  distanceMeters: number;
  timeSeconds: number;
}

export function halfSplitTimes(targetTimeSeconds: number, secondHalfAdvantageSeconds: number): { first: number; second: number } | null {
  const half = targetTimeSeconds / 2;
  const shift = secondHalfAdvantageSeconds / 2;
  const first = half + shift;
  const second = half - shift;
  if (first <= 0 || second <= 0) return null;
  return { first, second };
}

export function splitStrategySamples(
  distanceMeters: number,
  targetTimeSeconds: number,
  strategy: "EVEN_SPLIT" | "NEGATIVE_SPLIT" | "POSITIVE_SPLIT",
  secondHalfAdvantageSeconds = 0,
): ReplaySample[] | null {
  const target = targetFromTime(distanceMeters, targetTimeSeconds);
  if (!target) return null;
  if (strategy === "EVEN_SPLIT") return constantPacerSamples(target);
  const advantage = strategy === "NEGATIVE_SPLIT" ? Math.abs(secondHalfAdvantageSeconds) : -Math.abs(secondHalfAdvantageSeconds);
  const halves = halfSplitTimes(targetTimeSeconds, advantage);
  if (!halves) return null;
  const mid = distanceMeters / 2;
  const firstSpeed = mid / halves.first;
  const secondSpeed = mid / halves.second;
  return [
    sampleAt(0, 0, firstSpeed),
    sampleAt(halves.first, mid, firstSpeed),
    sampleAt(targetTimeSeconds, distanceMeters, secondSpeed),
  ];
}

export function customSplitSamples(intervals: SplitInterval[], expectedDistance: number, expectedTime: number): { samples: ReplaySample[] | null; error: string | null } {
  if (intervals.length === 0) return { samples: null, error: "Ingen intervaller er angitt." };
  const distance = intervals.reduce((sum, item) => sum + item.distanceMeters, 0);
  const time = intervals.reduce((sum, item) => sum + item.timeSeconds, 0);
  if (Math.abs(distance - expectedDistance) > 0.5) return { samples: null, error: "Intervallene summerer ikke til måldistansen." };
  if (Math.abs(time - expectedTime) > 0.05) return { samples: null, error: "Intervallene summerer ikke til måltiden." };
  if (intervals.some((item) => item.distanceMeters <= 0 || item.timeSeconds <= 0)) {
    return { samples: null, error: "Hvert intervall må ha positiv distanse og tid." };
  }
  const samples: ReplaySample[] = [sampleAt(0, 0, intervals[0].distanceMeters / intervals[0].timeSeconds)];
  let elapsed = 0;
  let covered = 0;
  for (const interval of intervals) {
    elapsed += interval.timeSeconds;
    covered += interval.distanceMeters;
    samples.push(sampleAt(elapsed, covered, interval.distanceMeters / interval.timeSeconds));
  }
  return { samples, error: null };
}

export function historicalPacingSamples(source: ReplaySample[], targetTimeSeconds: number): ReplaySample[] | null {
  if (source.length < 2 || !(targetTimeSeconds > 0)) return null;
  const duration = source[source.length - 1].elapsedSeconds;
  if (!(duration > 0)) return null;
  const scale = targetTimeSeconds / duration;
  return source.map((sample) => ({
    ...sample,
    elapsedSeconds: sample.elapsedSeconds * scale,
    movingSeconds: sample.movingSeconds === null ? null : sample.movingSeconds * scale,
    speedMps: sample.speedMps === null ? null : sample.speedMps / scale,
    heartRate: null,
    cadence: null,
    power: null,
    qualityFlags: ["VIRTUAL", "HISTORICAL_PACING"],
  }));
}

export function evenHundredMeterSplits(target: PaceTarget): SplitInterval[] {
  const count = Math.round(target.distanceMeters / 100);
  const time = target.targetTimeSeconds / count;
  return Array.from({ length: count }, () => ({ distanceMeters: 100, timeSeconds: time }));
}

function sampleAt(elapsedSeconds: number, distanceMeters: number, speedMps: number): ReplaySample {
  return {
    elapsedSeconds,
    movingSeconds: elapsedSeconds,
    distanceMeters,
    latitude: null,
    longitude: null,
    elevation: null,
    speedMps,
    heartRate: null,
    cadence: null,
    power: null,
    qualityFlags: ["VIRTUAL"],
  };
}
