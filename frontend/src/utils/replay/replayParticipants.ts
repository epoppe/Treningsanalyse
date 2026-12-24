import type { FitRecord } from "@/utils/activityComparison";
import { finiteNumber } from "@/utils/activityComparison";
import {
  REPLAY_COLORS,
  type ReplayParticipant,
  type ReplaySample,
  type ReplayTimeBasis,
} from "@/types/replay";
import { prepareSamples } from "./replayInterpolation";
import { constantPacerSamples, type PaceTarget } from "./virtualPacer";

function recordTime(record: FitRecord, startMs: number): number | null {
  const raw = record.timestamp ?? record.time;
  if (typeof raw === "number" && Number.isFinite(raw)) return raw > 1e12 ? (raw - startMs) / 1000 : raw;
  if (typeof raw === "string") {
    const parsed = Date.parse(raw);
    if (Number.isFinite(parsed)) return (parsed - startMs) / 1000;
  }
  return finiteNumber(record.elapsed_seconds) ?? finiteNumber(record.elapsedSeconds);
}

export function samplesFromFit(records: FitRecord[]): ReplaySample[] {
  if (records.length === 0) return [];
  const firstStamp = records[0]?.timestamp ?? records[0]?.time;
  const startMs = typeof firstStamp === "string" ? Date.parse(firstStamp) : typeof firstStamp === "number" ? firstStamp : 0;
  const samples: ReplaySample[] = [];
  let moving = 0;
  let previousElapsed: number | null = null;
  let previousDistance: number | null = null;
  for (const record of records) {
    const elapsed = recordTime(record, startMs);
    const distance = finiteNumber(record.distance);
    if (elapsed === null || distance === null || distance < 0) continue;
    const speed = finiteNumber(record.speed);
    if (previousElapsed !== null && previousDistance !== null) {
      const dt = elapsed - previousElapsed;
      const moved = distance - previousDistance;
      if (dt > 0 && moved > 0.5) moving += dt;
    }
    const flags: string[] = [];
    const latitude = finiteNumber(record.latitude);
    const longitude = finiteNumber(record.longitude);
    if (latitude === null || longitude === null) flags.push("MISSING_GPS");
    samples.push({
      elapsedSeconds: Math.max(0, elapsed),
      movingSeconds: moving,
      distanceMeters: distance,
      latitude,
      longitude,
      elevation: finiteNumber(record.altitude) ?? finiteNumber(record.elevation),
      speedMps: speed,
      heartRate: finiteNumber(record.heart_rate),
      cadence: finiteNumber(record.cadence),
      power: finiteNumber(record.power),
      qualityFlags: flags,
    });
    previousElapsed = elapsed;
    previousDistance = distance;
  }
  return prepareSamples(samples);
}

export function recordedParticipant(
  activityId: string,
  label: string,
  records: FitRecord[],
  options: { reference?: boolean; color?: string; type?: ReplayParticipant["type"] } = {},
): ReplayParticipant {
  const samples = samplesFromFit(records);
  const last = samples[samples.length - 1];
  return {
    id: activityId,
    type: options.type ?? (options.reference ? "HISTORICAL_REFERENCE" : "RECORDED_ACTIVITY"),
    label,
    color: options.color ?? (options.reference ? REPLAY_COLORS.reference : REPLAY_COLORS.other),
    activityId,
    effortId: null,
    routeId: null,
    segmentId: null,
    startTimestamp: null,
    durationSeconds: last?.elapsedSeconds ?? 0,
    distanceMeters: last?.distanceMeters ?? 0,
    geometryVersion: null,
    samples,
    quality: samples.some((sample) => sample.latitude !== null) ? "gps" : "no_gps",
    alignment: samples.some((sample) => sample.latitude !== null) ? "gps" : "distance",
    isReference: Boolean(options.reference),
    finished: false,
  };
}

export function virtualParticipant(id: string, label: string, target: PaceTarget, samples?: ReplaySample[]): ReplayParticipant {
  const series = samples ?? constantPacerSamples(target);
  const last = series[series.length - 1];
  return {
    id,
    type: samples ? "CUSTOM_PACER" : "CONSTANT_PACER",
    label,
    color: REPLAY_COLORS.virtual,
    activityId: null,
    effortId: null,
    routeId: null,
    segmentId: null,
    startTimestamp: null,
    durationSeconds: last?.elapsedSeconds ?? target.targetTimeSeconds,
    distanceMeters: target.distanceMeters,
    geometryVersion: null,
    samples: series,
    quality: "virtual",
    alignment: "distance",
    isReference: false,
    finished: false,
  };
}

export function samplesForBasis(samples: ReplaySample[], basis: ReplayTimeBasis): ReplaySample[] {
  if (basis === "elapsed") return samples;
  return prepareSamples(samples.map((sample) => ({
    ...sample,
    elapsedSeconds: sample.movingSeconds ?? sample.elapsedSeconds,
  })));
}

export function sliceSamples(samples: ReplaySample[], startDistance: number, endDistance: number): ReplaySample[] {
  const sliced = samples.filter((sample) => sample.distanceMeters >= startDistance - 1 && sample.distanceMeters <= endDistance + 1);
  if (sliced.length === 0) return [];
  const originTime = sliced[0].elapsedSeconds;
  const originDistance = sliced[0].distanceMeters;
  const originMoving = sliced[0].movingSeconds ?? 0;
  return sliced.map((sample) => ({
    ...sample,
    elapsedSeconds: sample.elapsedSeconds - originTime,
    movingSeconds: sample.movingSeconds === null ? null : sample.movingSeconds - originMoving,
    distanceMeters: Math.max(0, sample.distanceMeters - originDistance),
  }));
}

export function placeOnRoute(samples: ReplaySample[], route: Array<{ lat: number; lon: number; distanceMeters: number }>): ReplaySample[] {
  if (route.length < 2) return samples;
  return samples.map((sample) => {
    const point = routePointAt(route, sample.distanceMeters);
    return { ...sample, latitude: point.lat, longitude: point.lon };
  });
}

function routePointAt(route: Array<{ lat: number; lon: number; distanceMeters: number }>, distanceMeters: number) {
  if (distanceMeters <= route[0].distanceMeters) return route[0];
  const last = route[route.length - 1];
  if (distanceMeters >= last.distanceMeters) return last;
  for (let index = 1; index < route.length; index += 1) {
    const previous = route[index - 1];
    const current = route[index];
    if (current.distanceMeters >= distanceMeters) {
      const span = current.distanceMeters - previous.distanceMeters;
      const share = span <= 0 ? 0 : (distanceMeters - previous.distanceMeters) / span;
      return {
        lat: previous.lat + (current.lat - previous.lat) * share,
        lon: previous.lon + (current.lon - previous.lon) * share,
        distanceMeters,
      };
    }
  }
  return last;
}

export function routeFromPoints(points: number[][]): Array<{ lat: number; lon: number; distanceMeters: number }> {
  const route: Array<{ lat: number; lon: number; distanceMeters: number }> = [];
  let distance = 0;
  for (let index = 0; index < points.length; index += 1) {
    const [lat, lon] = points[index];
    if (index > 0) distance += haversine(points[index - 1][0], points[index - 1][1], lat, lon);
    route.push({ lat, lon, distanceMeters: distance });
  }
  return route;
}

function haversine(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const toRad = (value: number) => (value * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 6371000 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}
