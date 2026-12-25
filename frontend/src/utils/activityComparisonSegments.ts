/** Segmentanalyse langs felles distanse. */

import {
  computeTrackMetrics,
  timeAtDistance,
  valueAtDistance,
  type DistanceTrackPoint,
  type TrackMetrics,
} from "./activityComparisonDeltas";
import { comparisonTimeGain } from "./comparisonTime";

export const SEGMENT_LENGTHS_METERS = [250, 500, 1000, 2000, 5000] as const;
export const DEFAULT_SEGMENT_METERS = 1000;

export interface ComparisonSegment {
  index: number;
  startM: number;
  endM: number;
  lengthM: number;
  incomplete: boolean;
  referenceTime: number | null;
  comparisonTime: number | null;
  timeGain: number | null;
  accumulatedGain: number | null;
  referenceHr: number | null;
  comparisonHr: number | null;
  hrDelta: number | null;
  paceDelta: number | null;
  efficiencyDeltaPct: number | null;
  elevationDeltaM: number | null;
}

function mean(values: Array<number | null>): number | null {
  const present = values.filter((value): value is number => value !== null && Number.isFinite(value));
  if (present.length === 0) return null;
  return present.reduce((sum, value) => sum + value, 0) / present.length;
}

function segmentAverageHr(
  track: DistanceTrackPoint[],
  metrics: TrackMetrics,
  startM: number,
  endM: number,
): number | null {
  const values: Array<number | null> = [];
  for (let index = 0; index < track.length; index += 1) {
    const point = track[index];
    if (point.distanceM < startM) continue;
    if (point.distanceM > endM) break;
    values.push(metrics.heartRate[index] ?? null);
  }
  return mean(values);
}

function elevationChange(track: DistanceTrackPoint[], startM: number, endM: number): number | null {
  const start = valueAtDistance(track, startM, "altitudeM");
  const end = valueAtDistance(track, endM, "altitudeM");
  if (start === null || end === null) return null;
  return end - start;
}

export function buildSegments(
  reference: DistanceTrackPoint[],
  comparison: DistanceTrackPoint[],
  commonDistanceM: number,
  segmentLengthM: number,
  smoothingM: number,
  metrics?: { reference: TrackMetrics; comparison: TrackMetrics },
): ComparisonSegment[] {
  if (!(commonDistanceM > 0) || !(segmentLengthM > 0) || reference.length === 0) return [];
  const referenceMetrics = metrics?.reference ?? computeTrackMetrics(reference, smoothingM);
  const comparisonMetrics = metrics?.comparison ?? computeTrackMetrics(comparison, smoothingM);
  const startM = reference[0].distanceM;
  const segments: ComparisonSegment[] = [];
  let cursor = startM;
  let index = 0;

  while (cursor < commonDistanceM - 1e-6) {
    const endM = Math.min(cursor + segmentLengthM, commonDistanceM);
    const lengthM = endM - cursor;
    const incomplete = lengthM < segmentLengthM - 1e-6;
    const referenceStart = timeAtDistance(reference, cursor);
    const referenceEnd = timeAtDistance(reference, endM);
    const comparisonStart = timeAtDistance(comparison, cursor);
    const comparisonEnd = timeAtDistance(comparison, endM);
    const referenceTime = referenceStart === null || referenceEnd === null ? null : referenceEnd - referenceStart;
    const comparisonTime = comparisonStart === null || comparisonEnd === null ? null : comparisonEnd - comparisonStart;
    const timeGain = comparisonTimeGain(referenceTime, comparisonTime);
    const referenceHr = segmentAverageHr(reference, referenceMetrics, cursor, endM);
    const comparisonHr = segmentAverageHr(comparison, comparisonMetrics, cursor, endM);
    const referencePace = lengthM > 0 && referenceTime !== null && referenceTime > 0
      ? referenceTime / (lengthM / 1000)
      : null;
    const comparisonPace = lengthM > 0 && comparisonTime !== null && comparisonTime > 0
      ? comparisonTime / (lengthM / 1000)
      : null;
    const referenceEfficiency = metricNear(reference, referenceMetrics.efficiency, endM);
    const comparisonEfficiency = metricNear(comparison, comparisonMetrics.efficiency, endM);
    const referenceElevation = elevationChange(reference, cursor, endM);
    const comparisonElevation = elevationChange(comparison, cursor, endM);

    segments.push({
      index,
      startM: cursor,
      endM,
      lengthM,
      incomplete,
      referenceTime: finiteOrNull(referenceTime),
      comparisonTime: finiteOrNull(comparisonTime),
      timeGain: finiteOrNull(timeGain),
      accumulatedGain: referenceEnd === null || comparisonEnd === null ? null : finiteOrNull(referenceEnd - comparisonEnd),
      referenceHr,
      comparisonHr,
      hrDelta: referenceHr === null || comparisonHr === null ? null : comparisonHr - referenceHr,
      paceDelta: referencePace === null || comparisonPace === null ? null : comparisonPace - referencePace,
      efficiencyDeltaPct: referenceEfficiency === null || comparisonEfficiency === null || referenceEfficiency === 0
        ? null
        : 100 * (comparisonEfficiency / referenceEfficiency - 1),
      elevationDeltaM: referenceElevation === null || comparisonElevation === null
        ? null
        : comparisonElevation - referenceElevation,
    });
    cursor = endM;
    index += 1;
  }
  return segments;
}

function metricNear(track: DistanceTrackPoint[], values: Array<number | null>, distanceM: number): number | null {
  if (track.length === 0) return null;
  let low = 0;
  let high = track.length - 1;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (track[mid].distanceM < distanceM) low = mid + 1;
    else high = mid;
  }
  const candidates = [low, low - 1].filter((index) => index >= 0);
  let best = candidates[0];
  let bestDelta = Number.POSITIVE_INFINITY;
  for (const index of candidates) {
    const delta = Math.abs(track[index].distanceM - distanceM);
    if (delta < bestDelta) {
      best = index;
      bestDelta = delta;
    }
  }
  if (bestDelta > 25) return null;
  const value = values[best];
  return value !== null && value !== undefined && Number.isFinite(value) ? value : null;
}

function finiteOrNull(value: number | null): number | null {
  return value !== null && Number.isFinite(value) ? value : null;
}

export function segmentGainSum(segments: ComparisonSegment[]): number | null {
  if (segments.length === 0 || segments.some((segment) => segment.timeGain === null)) return null;
  return segments.reduce((sum, segment) => sum + (segment.timeGain as number), 0);
}
