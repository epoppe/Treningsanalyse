import { HALF_MARATHON_METERS, type ReplaySample } from "@/types/replay";

export interface PaceTarget {
  distanceMeters: number;
  targetTimeSeconds: number;
  speedMps: number;
  paceSecondsPerKm: number;
}

export function paceFromSpeed(speedMps: number): number | null {
  if (!(speedMps > 0)) return null;
  return 1000 / speedMps;
}

export function speedFromPace(paceSecondsPerKm: number): number | null {
  if (!(paceSecondsPerKm > 0)) return null;
  return 1000 / paceSecondsPerKm;
}

export function targetFromTime(distanceMeters: number, targetTimeSeconds: number): PaceTarget | null {
  if (!(distanceMeters > 0) || !(targetTimeSeconds > 0)) return null;
  const speedMps = distanceMeters / targetTimeSeconds;
  const paceSecondsPerKm = paceFromSpeed(speedMps);
  if (paceSecondsPerKm === null) return null;
  return { distanceMeters, targetTimeSeconds, speedMps, paceSecondsPerKm };
}

export function targetFromPace(distanceMeters: number, paceSecondsPerKm: number): PaceTarget | null {
  const speedMps = speedFromPace(paceSecondsPerKm);
  if (speedMps === null || !(distanceMeters > 0)) return null;
  return targetFromTime(distanceMeters, distanceMeters / speedMps);
}

export function targetFromSpeedKmh(distanceMeters: number, speedKmh: number): PaceTarget | null {
  if (!(speedKmh > 0)) return null;
  return targetFromTime(distanceMeters, distanceMeters / (speedKmh / 3.6));
}

export function constantPacerSamples(target: PaceTarget, stepSeconds = 1): ReplaySample[] {
  const samples: ReplaySample[] = [];
  const steps = Math.max(1, Math.ceil(target.targetTimeSeconds / stepSeconds));
  for (let index = 0; index <= steps; index += 1) {
    const elapsed = Math.min(target.targetTimeSeconds, index * stepSeconds);
    samples.push({
      elapsedSeconds: elapsed,
      movingSeconds: elapsed,
      distanceMeters: Math.min(target.speedMps * elapsed, target.distanceMeters),
      latitude: null,
      longitude: null,
      elevation: null,
      speedMps: target.speedMps,
      heartRate: null,
      cadence: null,
      power: null,
      qualityFlags: ["VIRTUAL"],
    });
  }
  return samples;
}

export const PRESET_TARGETS: Array<{ id: string; label: string; distanceMeters: number; timeSeconds: number }> = [
  { id: "600-2:00", label: "600 m på 2:00", distanceMeters: 600, timeSeconds: 120 },
  { id: "600-2:06", label: "600 m på 2:06", distanceMeters: 600, timeSeconds: 126 },
  { id: "1000-3:30", label: "1000 m på 3:30", distanceMeters: 1000, timeSeconds: 210 },
  { id: "1000-3:40", label: "1000 m på 3:40", distanceMeters: 1000, timeSeconds: 220 },
  { id: "3000-12:00", label: "3000 m på 12:00", distanceMeters: 3000, timeSeconds: 720 },
  { id: "5000-22:30", label: "5000 m på 22:30", distanceMeters: 5000, timeSeconds: 1350 },
  { id: "5000-25:00", label: "5000 m på 25:00", distanceMeters: 5000, timeSeconds: 1500 },
  { id: "10000-45:00", label: "10000 m på 45:00", distanceMeters: 10000, timeSeconds: 2700 },
  { id: "10000-47:30", label: "10000 m på 47:30", distanceMeters: 10000, timeSeconds: 2850 },
  { id: "10000-50:00", label: "10000 m på 50:00", distanceMeters: 10000, timeSeconds: 3000 },
  { id: "half-1:40", label: "Halvmaraton på 1:40:00", distanceMeters: HALF_MARATHON_METERS, timeSeconds: 6000 },
  { id: "half-1:45", label: "Halvmaraton på 1:45:00", distanceMeters: HALF_MARATHON_METERS, timeSeconds: 6300 },
  { id: "half-1:50", label: "Halvmaraton på 1:50:00", distanceMeters: HALF_MARATHON_METERS, timeSeconds: 6600 },
];

export function parseClock(value: string): number | null {
  const parts = value.trim().split(":").map((part) => Number(part));
  if (parts.some((part) => !Number.isFinite(part) || part < 0)) return null;
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  return null;
}
