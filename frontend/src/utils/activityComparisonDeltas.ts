/** Differanser langs registrert distanse. Tid er forløpt tid fra aktivitetsstart. */

import {
  DISTANCE_LOOKUP_TOLERANCE_METERS,
  LARGE_GAP_SECONDS,
  SMALL_DISTANCE_REGRESSION_METERS,
  type PreparedPoint,
} from "./activityComparison";
import { comparisonTimeGain } from "./comparisonTime";

export const HR_TOLERANCE_BPM = 2;
export const PACE_TOLERANCE_SECONDS = 3;
export const DEFAULT_SMOOTHING_METERS = 100;
export const MIN_PACE_WINDOW_METERS = 100;
export const MIN_VALID_SPEED_MPS = 1;
export const MIN_HEART_RATE = 40;
export const MAX_HEART_RATE = 220;
export const MIN_PACE_SECONDS = 120;
export const MAX_PACE_SECONDS = 1200;
export const SMOOTHING_OPTIONS = [0, 50, 100, 250, 500] as const;

export interface DistanceTrackPoint {
  distanceM: number;
  elapsed: number;
  heartRate: number | null;
  speedMps: number | null;
  altitudeM: number | null;
  breakBefore: boolean;
}

export interface AlignedSample {
  distanceM: number;
  referenceTime: number | null;
  comparisonTime: number | null;
  timeGain: number | null;
  referenceHr: number | null;
  comparisonHr: number | null;
  hrDelta: number | null;
  referencePace: number | null;
  comparisonPace: number | null;
  paceDelta: number | null;
  referenceEfficiency: number | null;
  comparisonEfficiency: number | null;
  efficiencyDeltaPct: number | null;
  referenceAltitude: number | null;
  comparisonAltitude: number | null;
}

export interface PairDeltaResult {
  referenceId: string;
  comparisonId: string;
  commonDistanceM: number;
  samples: AlignedSample[];
  timeGainSeries: SeriesPoints;
  hrDeltaSeries: SeriesPoints;
  paceDeltaSeries: SeriesPoints;
  efficiencyDeltaSeries: SeriesPoints;
  maxGain: { distanceM: number; value: number } | null;
  maxLoss: { distanceM: number; value: number } | null;
  endGain: number | null;
}

export interface SeriesPoints {
  x: number[];
  y: Array<number | null>;
}

export function buildDistanceTrack(points: PreparedPoint[]): DistanceTrackPoint[] {
  const track: DistanceTrackPoint[] = [];
  let acceptedDistance: number | null = null;
  let previousElapsed: number | null = null;
  let missingSinceAccepted = false;

  for (const point of points) {
    if (point.distanceM === null) {
      if (track.length > 0) missingSinceAccepted = true;
      continue;
    }
    if (acceptedDistance !== null) {
      const regression = acceptedDistance - point.distanceM;
      if (regression > SMALL_DISTANCE_REGRESSION_METERS) break;
      if (point.distanceM <= acceptedDistance) continue;
    }
    const gap = previousElapsed === null ? 0 : point.elapsed - previousElapsed;
    track.push({
      distanceM: point.distanceM,
      elapsed: point.elapsed,
      heartRate: validHeartRate(point.heartRate),
      speedMps: point.speedKmh === null ? null : point.speedKmh / 3.6,
      altitudeM: point.altitudeM,
      breakBefore: track.length > 0 && (gap > LARGE_GAP_SECONDS || missingSinceAccepted),
    });
    acceptedDistance = point.distanceM;
    previousElapsed = point.elapsed;
    missingSinceAccepted = false;
  }
  return track;
}

export function trackEndDistance(track: DistanceTrackPoint[]): number | null {
  if (track.length < 2) return null;
  const end = track[track.length - 1].distanceM;
  return end > track[0].distanceM ? end : null;
}

export function commonDistanceMeters(left: DistanceTrackPoint[], right: DistanceTrackPoint[]): number | null {
  const leftEnd = trackEndDistance(left);
  const rightEnd = trackEndDistance(right);
  if (leftEnd === null || rightEnd === null) return null;
  return Math.min(leftEnd, rightEnd);
}

export function sharedCommonDistanceMeters(tracks: DistanceTrackPoint[][]): number | null {
  let shared: number | null = null;
  for (const track of tracks) {
    const end = trackEndDistance(track);
    if (end === null) return null;
    shared = shared === null ? end : Math.min(shared, end);
  }
  return shared;
}

function validHeartRate(value: number | null): number | null {
  if (value === null || value < MIN_HEART_RATE || value > MAX_HEART_RATE) return null;
  return value;
}

function findIndex(track: DistanceTrackPoint[], distanceM: number): number {
  let low = 0;
  let high = track.length - 1;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (track[mid].distanceM < distanceM) low = mid + 1;
    else high = mid;
  }
  return low;
}

export function timeAtDistance(track: DistanceTrackPoint[], distanceM: number): number | null {
  if (track.length === 0 || !Number.isFinite(distanceM)) return null;
  if (distanceM < track[0].distanceM - DISTANCE_LOOKUP_TOLERANCE_METERS) return null;
  if (distanceM > track[track.length - 1].distanceM + DISTANCE_LOOKUP_TOLERANCE_METERS) return null;
  const index = findIndex(track, distanceM);
  const current = track[index];
  if (Math.abs(current.distanceM - distanceM) <= 1e-6) return current.elapsed;
  const previous = track[index - 1];
  if (!previous) {
    return Math.abs(current.distanceM - distanceM) <= DISTANCE_LOOKUP_TOLERANCE_METERS ? current.elapsed : null;
  }
  if (current.breakBefore) {
    if (Math.abs(current.distanceM - distanceM) <= 1) return current.elapsed;
    if (Math.abs(previous.distanceM - distanceM) <= 1) return previous.elapsed;
    return null;
  }
  const span = current.distanceM - previous.distanceM;
  if (span <= 0) return previous.elapsed;
  const ratio = (distanceM - previous.distanceM) / span;
  if (ratio < 0 || ratio > 1) return null;
  return previous.elapsed + (current.elapsed - previous.elapsed) * ratio;
}

function insideBreak(track: DistanceTrackPoint[], distanceM: number): boolean {
  if (track.length === 0) return false;
  const index = findIndex(track, distanceM);
  const current = track[index];
  const previous = track[index - 1];
  if (current && Math.abs(current.distanceM - distanceM) <= 1) return false;
  if (previous && Math.abs(previous.distanceM - distanceM) <= 1) return false;
  return Boolean(current?.breakBefore && previous && distanceM > previous.distanceM && distanceM < current.distanceM);
}

export function valueAtDistance(
  track: DistanceTrackPoint[],
  distanceM: number,
  key: "heartRate" | "altitudeM",
): number | null {
  if (track.length === 0 || insideBreak(track, distanceM)) return null;
  const index = findIndex(track, distanceM);
  const candidates = [track[index], track[index - 1]].filter((point): point is DistanceTrackPoint => Boolean(point));
  let best: DistanceTrackPoint | null = null;
  let bestDelta = Number.POSITIVE_INFINITY;
  for (const candidate of candidates) {
    const delta = Math.abs(candidate.distanceM - distanceM);
    if (delta < bestDelta) {
      best = candidate;
      bestDelta = delta;
    }
  }
  if (!best || bestDelta > DISTANCE_LOOKUP_TOLERANCE_METERS) return null;
  if (best.breakBefore && bestDelta > 1) return null;
  return best[key];
}

export function paceAtDistance(
  track: DistanceTrackPoint[],
  distanceM: number,
  windowM: number,
): number | null {
  const window = Math.max(windowM, MIN_PACE_WINDOW_METERS);
  const start = distanceM - window;
  if (start < track[0]?.distanceM) return null;
  const startTime = timeAtDistance(track, start);
  const endTime = timeAtDistance(track, distanceM);
  if (startTime === null || endTime === null) return null;
  const elapsed = endTime - startTime;
  if (!(elapsed > 0) || !Number.isFinite(elapsed)) return null;
  const pace = elapsed / (window / 1000);
  if (pace < MIN_PACE_SECONDS || pace > MAX_PACE_SECONDS) return null;
  const speedMps = window / elapsed;
  if (speedMps < MIN_VALID_SPEED_MPS) return null;
  return pace;
}

export function efficiencyAtDistance(
  track: DistanceTrackPoint[],
  distanceM: number,
  windowM: number,
): number | null {
  const pace = paceAtDistance(track, distanceM, windowM);
  const heartRate = smoothedHeartRate(track, distanceM, windowM);
  if (pace === null || heartRate === null || heartRate <= 0) return null;
  const speedMps = 1000 / pace;
  if (speedMps < MIN_VALID_SPEED_MPS) return null;
  const metersPerBeat = (speedMps * 60) / heartRate;
  return Number.isFinite(metersPerBeat) ? metersPerBeat : null;
}

export interface TrackMetrics {
  heartRate: Array<number | null>;
  pace: Array<number | null>;
  efficiency: Array<number | null>;
  altitude: Array<number | null>;
}

function segmentIds(track: DistanceTrackPoint[]): number[] {
  const ids: number[] = [];
  let segment = 0;
  for (const point of track) {
    if (point.breakBefore) segment += 1;
    ids.push(segment);
  }
  return ids;
}

function timeCursor(track: DistanceTrackPoint[]) {
  let index = 0;
  return (distanceM: number): number | null => {
    if (track.length === 0 || !Number.isFinite(distanceM)) return null;
    if (distanceM < track[0].distanceM - DISTANCE_LOOKUP_TOLERANCE_METERS) return null;
    if (distanceM > track[track.length - 1].distanceM + DISTANCE_LOOKUP_TOLERANCE_METERS) return null;
    while (index < track.length - 1 && track[index].distanceM < distanceM) index += 1;
    while (index > 0 && track[index - 1].distanceM >= distanceM) index -= 1;
    const current = track[index];
    if (Math.abs(current.distanceM - distanceM) <= 1e-6) return current.elapsed;
    const previous = track[index - 1];
    if (!previous) {
      return Math.abs(current.distanceM - distanceM) <= DISTANCE_LOOKUP_TOLERANCE_METERS ? current.elapsed : null;
    }
    if (current.breakBefore) {
      if (Math.abs(current.distanceM - distanceM) <= 1) return current.elapsed;
      if (Math.abs(previous.distanceM - distanceM) <= 1) return previous.elapsed;
      return null;
    }
    const span = current.distanceM - previous.distanceM;
    if (span <= 0) return previous.elapsed;
    const ratio = (distanceM - previous.distanceM) / span;
    if (ratio < 0 || ratio > 1) return null;
    return previous.elapsed + (current.elapsed - previous.elapsed) * ratio;
  };
}

export function computeTrackMetrics(track: DistanceTrackPoint[], smoothingM: number): TrackMetrics {
  const heartRate: Array<number | null> = [];
  const pace: Array<number | null> = [];
  const efficiency: Array<number | null> = [];
  const segments = segmentIds(track);
  const paceWindow = Math.max(smoothingM, MIN_PACE_WINDOW_METERS);
  const timeAt = timeCursor(track);
  const half = smoothingM / 2;
  let left = 0;
  let right = 0;
  let sum = 0;
  let count = 0;
  let activeSegment = -1;

  const add = (index: number) => {
    const value = track[index]?.heartRate;
    if (value === null || value === undefined) return;
    sum += value;
    count += 1;
  };
  const remove = (index: number) => {
    const value = track[index]?.heartRate;
    if (value === null || value === undefined) return;
    sum -= value;
    count -= 1;
  };

  for (let index = 0; index < track.length; index += 1) {
    const point = track[index];
    if (smoothingM <= 0) {
      heartRate.push(point.heartRate);
    } else {
      if (segments[index] !== activeSegment) {
        left = index;
        right = index;
        sum = 0;
        count = 0;
        activeSegment = segments[index];
        add(index);
      }
      const start = point.distanceM - half;
      const end = point.distanceM + half;
      while (right + 1 < track.length && segments[right + 1] === activeSegment && track[right + 1].distanceM <= end) {
        right += 1;
        add(right);
      }
      while (left < right && track[left].distanceM < start) {
        remove(left);
        left += 1;
      }
      heartRate.push(count > 0 ? sum / count : null);
    }

    const startDistance = point.distanceM - paceWindow;
    const startTime = startDistance < (track[0]?.distanceM ?? 0) ? null : timeAt(startDistance);
    const elapsed = startTime === null ? null : point.elapsed - startTime;
    let paceValue: number | null = null;
    if (elapsed !== null && elapsed > 0) {
      const paceSeconds = elapsed / (paceWindow / 1000);
      const speedMps = paceWindow / elapsed;
      if (paceSeconds >= MIN_PACE_SECONDS && paceSeconds <= MAX_PACE_SECONDS && speedMps >= MIN_VALID_SPEED_MPS) {
        paceValue = paceSeconds;
      }
    }
    pace.push(paceValue);
    const hr = heartRate[index];
    if (paceValue === null || hr === null || hr <= 0) {
      efficiency.push(null);
    } else {
      const metersPerBeat = ((1000 / paceValue) * 60) / hr;
      efficiency.push(Number.isFinite(metersPerBeat) ? metersPerBeat : null);
    }
  }

  return { heartRate, pace, efficiency, altitude: track.map((point) => point.altitudeM) };
}

function metricAtDistance(
  track: DistanceTrackPoint[],
  values: Array<number | null>,
  distanceM: number,
  cursor: { index: number },
): number | null {
  if (track.length === 0) return null;
  while (cursor.index < track.length - 1 && track[cursor.index].distanceM < distanceM) cursor.index += 1;
  const current = track[cursor.index];
  const previous = track[cursor.index - 1];
  if (current && Math.abs(current.distanceM - distanceM) <= 1e-6) return values[cursor.index] ?? null;
  if (current?.breakBefore && previous && distanceM > previous.distanceM + 1 && distanceM < current.distanceM - 1) return null;
  let best = -1;
  let bestDelta = Number.POSITIVE_INFINITY;
  if (current) {
    best = cursor.index;
    bestDelta = Math.abs(current.distanceM - distanceM);
  }
  if (previous) {
    const delta = Math.abs(previous.distanceM - distanceM);
    if (delta < bestDelta) {
      best = cursor.index - 1;
      bestDelta = delta;
    }
  }
  if (best < 0 || bestDelta > DISTANCE_LOOKUP_TOLERANCE_METERS) return null;
  return values[best] ?? null;
}

export function smoothedHeartRate(
  track: DistanceTrackPoint[],
  distanceM: number,
  windowM: number,
): number | null {
  if (windowM <= 0) return valueAtDistance(track, distanceM, "heartRate");
  if (insideBreak(track, distanceM)) return null;
  const half = windowM / 2;
  const start = distanceM - half;
  const end = distanceM + half;
  let sum = 0;
  let count = 0;
  const from = findIndex(track, start);
  for (let index = Math.max(0, from - 1); index < track.length; index += 1) {
    const point = track[index];
    if (point.distanceM < start) continue;
    if (point.distanceM > end) break;
    if (point.breakBefore && point.distanceM > distanceM) break;
    if (index > 0 && track[index].breakBefore && distanceM < point.distanceM && distanceM > track[index - 1].distanceM) break;
    if (point.heartRate === null) continue;
    sum += point.heartRate;
    count += 1;
  }
  if (count === 0) return null;
  return sum / count;
}

function delta(comparison: number | null, reference: number | null): number | null {
  if (comparison === null || reference === null) return null;
  const value = comparison - reference;
  return Number.isFinite(value) ? value : null;
}

function percentDelta(comparison: number | null, reference: number | null): number | null {
  if (comparison === null || reference === null || reference === 0) return null;
  const value = 100 * (comparison / reference - 1);
  return Number.isFinite(value) ? value : null;
}

function pushSeries(series: SeriesPoints, distanceKm: number, value: number | null, broken: boolean) {
  if (broken && series.x.length > 0 && series.y[series.y.length - 1] !== null) {
    series.x.push(distanceKm);
    series.y.push(null);
  }
  series.x.push(distanceKm);
  series.y.push(value);
}

export function buildPairDeltas(
  referenceId: string,
  comparisonId: string,
  reference: DistanceTrackPoint[],
  comparison: DistanceTrackPoint[],
  smoothingM: number,
  distanceLimitM?: number | null,
  metrics?: { reference: TrackMetrics; comparison: TrackMetrics },
): PairDeltaResult | null {
  const pairCommon = commonDistanceMeters(reference, comparison);
  if (pairCommon === null) return null;
  const common = distanceLimitM == null ? pairCommon : Math.min(pairCommon, distanceLimitM);
  if (!(common > 0)) return null;

  const referenceMetrics = metrics?.reference ?? computeTrackMetrics(reference, smoothingM);
  const comparisonMetrics = metrics?.comparison ?? computeTrackMetrics(comparison, smoothingM);
  const samples: AlignedSample[] = [];
  const timeGainSeries: SeriesPoints = { x: [], y: [] };
  const hrDeltaSeries: SeriesPoints = { x: [], y: [] };
  const paceDeltaSeries: SeriesPoints = { x: [], y: [] };
  const efficiencyDeltaSeries: SeriesPoints = { x: [], y: [] };

  const timeAt = timeCursor(comparison);
  const lookup = { index: 0 };
  let referenceIndex = 0;
  for (const point of reference) {
    if (point.distanceM > common) break;
    if (point.distanceM < reference[0].distanceM) {
      referenceIndex += 1;
      continue;
    }

    const referenceTime = point.elapsed;
    const comparisonTime = timeAt(point.distanceM);
    const timeGain = comparisonTimeGain(referenceTime, comparisonTime);
    const referenceHr = referenceMetrics.heartRate[referenceIndex] ?? null;
    const comparisonHr = metricAtDistance(comparison, comparisonMetrics.heartRate, point.distanceM, lookup);
    const referencePace = referenceMetrics.pace[referenceIndex] ?? null;
    const comparisonPace = metricAtDistance(comparison, comparisonMetrics.pace, point.distanceM, lookup);
    const referenceEfficiency = referenceMetrics.efficiency[referenceIndex] ?? null;
    const comparisonEfficiency = metricAtDistance(comparison, comparisonMetrics.efficiency, point.distanceM, lookup);
    const sample: AlignedSample = {
      distanceM: point.distanceM,
      referenceTime,
      comparisonTime,
      timeGain: timeGain !== null && Number.isFinite(timeGain) ? timeGain : null,
      referenceHr,
      comparisonHr,
      hrDelta: delta(comparisonHr, referenceHr),
      referencePace,
      comparisonPace,
      paceDelta: delta(comparisonPace, referencePace),
      referenceEfficiency,
      comparisonEfficiency,
      efficiencyDeltaPct: percentDelta(comparisonEfficiency, referenceEfficiency),
      referenceAltitude: point.altitudeM,
      comparisonAltitude: metricAtDistance(comparison, comparisonMetrics.altitude, point.distanceM, lookup),
    };
    referenceIndex += 1;
    samples.push(sample);
    const distanceKm = point.distanceM / 1000;
    const broken = point.breakBefore;
    pushSeries(timeGainSeries, distanceKm, sample.timeGain, broken);
    pushSeries(hrDeltaSeries, distanceKm, sample.hrDelta, broken || sample.hrDelta === null);
    pushSeries(paceDeltaSeries, distanceKm, sample.paceDelta, broken || sample.paceDelta === null);
    pushSeries(efficiencyDeltaSeries, distanceKm, sample.efficiencyDeltaPct, broken || sample.efficiencyDeltaPct === null);
  }

  if (samples.length === 0) return null;
  let last: AlignedSample | null = null;
  for (let index = samples.length - 1; index >= 0; index -= 1) {
    if (samples[index].timeGain !== null) {
      last = samples[index];
      break;
    }
  }
  return {
    referenceId,
    comparisonId,
    commonDistanceM: common,
    samples,
    timeGainSeries,
    hrDeltaSeries,
    paceDeltaSeries,
    efficiencyDeltaSeries,
    maxGain: extremum(samples, "max"),
    maxLoss: extremum(samples, "min"),
    endGain: last?.timeGain ?? null,
  };
}

function extremum(samples: AlignedSample[], mode: "max" | "min"): { distanceM: number; value: number } | null {
  let best: { distanceM: number; value: number } | null = null;
  for (const sample of samples) {
    if (sample.timeGain === null) continue;
    if (!best || (mode === "max" ? sample.timeGain > best.value : sample.timeGain < best.value)) {
      best = { distanceM: sample.distanceM, value: sample.timeGain };
    }
  }
  return best;
}

export function pauseSeconds(points: PreparedPoint[]): number | null {
  if (points.length < 2) return null;
  let pause = 0;
  let previous = points[0];
  let accepted = previous.distanceM;
  for (let index = 1; index < points.length; index += 1) {
    const point = points[index];
    const gap = point.elapsed - previous.elapsed;
    if (gap > 0 && gap <= LARGE_GAP_SECONDS) {
      const progressed = point.distanceM !== null && accepted !== null
        ? point.distanceM - accepted > SMALL_DISTANCE_REGRESSION_METERS
        : false;
      const stopped = point.speedKmh !== null && point.speedKmh < 3.6;
      if (!progressed || stopped) pause += gap;
    }
    if (point.distanceM !== null && (accepted === null || point.distanceM > accepted)) accepted = point.distanceM;
    previous = point;
  }
  return pause;
}

export function downsampleSeries(series: SeriesPoints, limit = 1500): SeriesPoints {
  if (series.x.length <= limit) return series;
  const kept = new Set<number>([0, series.x.length - 1]);
  let minIndex = -1;
  let maxIndex = -1;
  series.y.forEach((value, index) => {
    if (value === null) {
      kept.add(index);
      return;
    }
    if (minIndex < 0 || value < (series.y[minIndex] as number)) minIndex = index;
    if (maxIndex < 0 || value > (series.y[maxIndex] as number)) maxIndex = index;
  });
  if (minIndex >= 0) kept.add(minIndex);
  if (maxIndex >= 0) kept.add(maxIndex);
  const step = Math.ceil(series.x.length / limit);
  for (let index = 0; index < series.x.length; index += step) kept.add(index);
  const indexes = [...kept].sort((left, right) => left - right);
  return {
    x: indexes.map((index) => series.x[index]),
    y: indexes.map((index) => series.y[index]),
  };
}

export function formatSignedClock(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "—";
  const rounded = Math.round(seconds);
  const sign = rounded > 0 ? "+" : rounded < 0 ? "−" : "";
  const absolute = Math.abs(rounded);
  const hours = Math.floor(absolute / 3600);
  const minutes = Math.floor((absolute % 3600) / 60);
  const secs = absolute % 60;
  if (hours > 0) return `${sign}${hours}:${minutes.toString().padStart(2, "0")}:${secs.toString().padStart(2, "0")}`;
  return `${sign}${minutes.toString().padStart(2, "0")}:${secs.toString().padStart(2, "0")}`;
}

export function formatSignedPacePerKm(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "—";
  const rounded = Math.round(seconds);
  const sign = rounded > 0 ? "+" : rounded < 0 ? "−" : "";
  const absolute = Math.abs(rounded);
  const minutes = Math.floor(absolute / 60);
  const secs = absolute % 60;
  return `${sign}${minutes.toString().padStart(2, "0")}:${secs.toString().padStart(2, "0")}/km`;
}
