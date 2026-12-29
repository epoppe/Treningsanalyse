import { GPS_GAP_SECONDS, type ReplayPoint, type ReplaySample } from "@/types/replay";

export function lowerBound(values: number[], target: number): number {
  let low = 0;
  let high = values.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (values[mid] < target) low = mid + 1;
    else high = mid;
  }
  return low;
}

function lerp(a: number, b: number, share: number): number {
  return a + (b - a) * share;
}

function lerpNullable(a: number | null, b: number | null, share: number, allow: boolean): number | null {
  if (!allow || a === null || b === null) return share < 1 ? a : b;
  return lerp(a, b, share);
}

export function prepareSamples(samples: ReplaySample[]): ReplaySample[] {
  const ordered = [...samples].sort((a, b) => a.elapsedSeconds - b.elapsedSeconds || a.distanceMeters - b.distanceMeters);
  const unique: ReplaySample[] = [];
  for (const sample of ordered) {
    const previous = unique[unique.length - 1];
    if (previous && previous.elapsedSeconds === sample.elapsedSeconds) continue;
    unique.push(sample);
  }
  return unique;
}

function bracket(samples: ReplaySample[], elapsed: number): { left: ReplaySample; right: ReplaySample; share: number } | null {
  if (samples.length === 0) return null;
  if (elapsed <= samples[0].elapsedSeconds) return { left: samples[0], right: samples[0], share: 0 };
  const last = samples[samples.length - 1];
  if (elapsed >= last.elapsedSeconds) return { left: last, right: last, share: 0 };
  const times = samples.map((sample) => sample.elapsedSeconds);
  const index = lowerBound(times, elapsed);
  const right = samples[index];
  const left = samples[index - 1];
  const span = right.elapsedSeconds - left.elapsedSeconds;
  return { left, right, share: span <= 0 ? 0 : (elapsed - left.elapsedSeconds) / span };
}

export function pointAtTime(samples: ReplaySample[], elapsed: number): ReplayPoint | null {
  const found = bracket(samples, elapsed);
  if (!found) return null;
  const { left, right, share } = found;
  const gap = right.elapsedSeconds - left.elapsedSeconds;
  const gpsGap = gap > GPS_GAP_SECONDS || left.latitude === null || right.latitude === null || left.longitude === null || right.longitude === null;
  const flags = [...left.qualityFlags];
  if (gpsGap && gap > GPS_GAP_SECONDS) flags.push("GPS_GAP");
  const distanceForward = right.distanceMeters + 1e-6 >= left.distanceMeters;
  return {
    elapsedSeconds: elapsed,
    distanceMeters: distanceForward ? lerp(left.distanceMeters, right.distanceMeters, share) : left.distanceMeters,
    latitude: gpsGap ? left.latitude : lerpNullable(left.latitude, right.latitude, share, true),
    longitude: gpsGap ? left.longitude : lerpNullable(left.longitude, right.longitude, share, true),
    elevation: lerpNullable(left.elevation, right.elevation, share, gap <= GPS_GAP_SECONDS),
    speedMps: lerpNullable(left.speedMps, right.speedMps, share, gap <= GPS_GAP_SECONDS),
    heartRate: lerpNullable(left.heartRate, right.heartRate, share, gap <= GPS_GAP_SECONDS),
    cadence: lerpNullable(left.cadence, right.cadence, share, gap <= GPS_GAP_SECONDS),
    power: lerpNullable(left.power, right.power, share, gap <= GPS_GAP_SECONDS),
    gpsKnown: left.latitude !== null && left.longitude !== null && (!gpsGap || share === 0),
    qualityFlags: flags,
  };
}

function passageSamples(samples: ReplaySample[]): ReplaySample[] {
  const passage: ReplaySample[] = [];
  let best = Number.NEGATIVE_INFINITY;
  for (const sample of samples) {
    if (sample.distanceMeters + 1e-6 >= best) {
      passage.push(sample);
      best = Math.max(best, sample.distanceMeters);
    }
  }
  return passage;
}

/** Første passering av distansen. Ståstille perioder beholder ankomsttiden. */
export function timeAtDistance(samples: ReplaySample[], distanceMeters: number): number | null {
  if (samples.length === 0 || distanceMeters < samples[0].distanceMeters - 1e-6) return null;
  if (distanceMeters <= samples[0].distanceMeters) return samples[0].elapsedSeconds;
  const passage = passageSamples(samples);
  const distances = passage.map((sample) => sample.distanceMeters);
  const index = lowerBound(distances, distanceMeters);
  if (index <= 0 || index >= passage.length) {
    const last = passage[passage.length - 1];
    return last && last.distanceMeters + 1e-9 >= distanceMeters ? last.elapsedSeconds : null;
  }
  const previous = passage[index - 1];
  const current = passage[index];
  if (current.distanceMeters + 1e-9 < distanceMeters) return null;
  const span = current.distanceMeters - previous.distanceMeters;
  if (span <= 1e-9) return previous.elapsedSeconds;
  const share = (distanceMeters - previous.distanceMeters) / span;
  return lerp(previous.elapsedSeconds, current.elapsedSeconds, share);
}

export function pointAtDistance(samples: ReplaySample[], distanceMeters: number): ReplayPoint | null {
  const elapsed = timeAtDistance(samples, distanceMeters);
  if (elapsed === null) return null;
  return pointAtTime(samples, elapsed);
}

export function distanceAtTime(samples: ReplaySample[], elapsed: number): number | null {
  return pointAtTime(samples, elapsed)?.distanceMeters ?? null;
}
