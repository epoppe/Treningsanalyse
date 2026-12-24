export function formatDistance(meters?: number | null): string {
  if (meters == null || !Number.isFinite(meters)) return "–";
  if (meters >= 1000) return `${(meters / 1000).toFixed(2).replace(".", ",")} km`;
  return `${Math.round(meters)} m`;
}

export function formatDuration(seconds?: number | null): string {
  if (seconds == null || !Number.isFinite(seconds)) return "–";
  const whole = Math.round(seconds);
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export function formatPace(secondsPerKm?: number | null): string {
  if (secondsPerKm == null || !Number.isFinite(secondsPerKm)) return "–";
  return `${formatDuration(secondsPerKm)} /km`;
}

export function formatGrade(grade?: number | null): string {
  if (grade == null || !Number.isFinite(grade)) return "–";
  return `${(grade * 100).toFixed(1).replace(".", ",")} %`;
}
