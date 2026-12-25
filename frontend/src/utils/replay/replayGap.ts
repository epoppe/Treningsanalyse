/** Differanser langs sammenlignbar løpsprogresjon. Ikke luftlinje. */

import { referenceDistanceLead, referenceTimeLead } from "@/utils/comparisonTime";

export function distanceLead(referenceDistance: number | null, competitorDistance: number | null): number | null {
  return referenceDistanceLead(referenceDistance, competitorDistance);
}

/** Positiv verdi betyr at referansen er foran. Dette er reference_time_lead. */
export function timeLead(referenceTime: number | null, competitorTime: number | null): number | null {
  return referenceTimeLead(referenceTime, competitorTime);
}

export function formatDistanceLead(leadMeters: number | null): string {
  if (leadMeters === null || !Number.isFinite(leadMeters)) return "—";
  const meters = Math.round(leadMeters);
  if (Math.abs(meters) < 1) return "Lik posisjon";
  if (meters > 0) return `+${meters} m foran`;
  return `${Math.abs(meters)} m bak`;
}

export function formatTimeLead(leadSeconds: number | null): string {
  if (leadSeconds === null || !Number.isFinite(leadSeconds)) return "—";
  const seconds = Math.round(leadSeconds);
  if (seconds === 0) return "Lik passeringstid";
  const abs = Math.abs(seconds);
  const minutes = Math.floor(abs / 60);
  const rest = abs % 60;
  const clock = minutes > 0 ? `${minutes}:${String(rest).padStart(2, "0")}` : `${rest} s`;
  return seconds > 0 ? `${clock} foran` : `${clock} bak`;
}

/** Samme fortegn som reference_time_lead, men med eksplisitt referanse. */
export function formatReferenceTimeLead(leadSeconds: number | null): string {
  if (leadSeconds === null || !Number.isFinite(leadSeconds)) return "—";
  const seconds = Math.round(leadSeconds);
  if (seconds === 0) return "Lik passeringstid";
  const abs = Math.abs(seconds);
  const minutes = Math.floor(abs / 60);
  const rest = abs % 60;
  const clock = minutes > 0 ? `${minutes}:${String(rest).padStart(2, "0")}` : `${rest} s`;
  return seconds > 0 ? `Referansen ${clock} foran` : `Referansen ${clock} bak`;
}

export function requiredPace(remainingSeconds: number, remainingMeters: number): number | null {
  if (!(remainingMeters > 0) || !(remainingSeconds > 0) || !Number.isFinite(remainingSeconds)) return null;
  return (1000 * remainingSeconds) / remainingMeters;
}

export function paceLastMeters(timeAtEnd: number | null, timeAtStart: number | null, meters: number): number | null {
  if (timeAtEnd === null || timeAtStart === null || !(meters > 0) || timeAtEnd < timeAtStart) return null;
  const speed = meters / (timeAtEnd - timeAtStart);
  return speed > 0 ? speed : null;
}
