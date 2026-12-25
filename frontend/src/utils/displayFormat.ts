const NB = "nb-NO";

function missing(value: unknown): boolean {
  return value == null || (typeof value === "number" && !Number.isFinite(value));
}

export function formatNumberNb(value?: number | null, digits = 1): string {
  if (missing(value)) return "–";
  return Number(value).toLocaleString(NB, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatDuration(seconds?: number | null): string {
  if (missing(seconds) || Number(seconds) < 0) return "–";
  const total = Math.round(Number(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
  }
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export function formatPaceFromSecondsPerKm(secondsPerKm?: number | null): string {
  if (missing(secondsPerKm) || Number(secondsPerKm) <= 0) return "–";
  const rounded = Math.round(Number(secondsPerKm));
  const minutes = Math.floor(rounded / 60);
  const rest = rounded % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}/km`;
}

export function formatPaceFromSpeedKmh(speedKmh?: number | null): string {
  if (missing(speedKmh) || Number(speedKmh) <= 0) return "–";
  return formatPaceFromSecondsPerKm(3600 / Number(speedKmh));
}

export function formatPaceFromElapsed(elapsedSeconds?: number | null, distanceM?: number | null): string {
  if (missing(elapsedSeconds) || missing(distanceM) || Number(distanceM) <= 0) return "–";
  return formatPaceFromSecondsPerKm(Number(elapsedSeconds) / (Number(distanceM) / 1000));
}

export function formatSpeedKmh(speedKmh?: number | null): string {
  if (missing(speedKmh)) return "–";
  return `${formatNumberNb(speedKmh, 1)} km/t`;
}

export function formatHeartRate(bpm?: number | null): string {
  if (missing(bpm)) return "–";
  return `${Math.round(Number(bpm))} bpm`;
}

export function formatHrv(ms?: number | null): string {
  if (missing(ms)) return "–";
  return `${Math.round(Number(ms))} ms`;
}

export function formatDistance(meters?: number | null): string {
  if (missing(meters)) return "–";
  const value = Number(meters);
  if (Math.abs(value) < 1000) return `${Math.round(value)} m`;
  return `${formatNumberNb(value / 1000, 2)} km`;
}

export function formatTemperature(celsius?: number | null): string {
  if (missing(celsius)) return "–";
  return `${formatNumberNb(celsius, 0)} °C`;
}

export function formatPower(watts?: number | null): string {
  if (missing(watts)) return "–";
  return `${Math.round(Number(watts))} W`;
}

export function formatCadence(spm?: number | null): string {
  if (missing(spm)) return "–";
  return `${Math.round(Number(spm))} steg/min`;
}

export function formatGrade(percent?: number | null): string {
  if (missing(percent)) return "–";
  return `${formatNumberNb(percent, 1)} %`;
}

export function formatDateNb(value?: string | Date | null): string {
  if (!value) return "–";
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "–";
  return date.toLocaleDateString(NB);
}

export function formatDateTimeNb(value?: string | Date | null): string {
  if (!value) return "–";
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "–";
  return date.toLocaleString(NB, { dateStyle: "short", timeStyle: "short" });
}

export function isValidIsoDate(value?: string | null): boolean {
  return Boolean(value && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)));
}

export function isValidCustomPeriod(dateFrom?: string | null, dateTo?: string | null): boolean {
  if (!isValidIsoDate(dateFrom) || !isValidIsoDate(dateTo)) return false;
  return String(dateFrom) <= String(dateTo);
}
