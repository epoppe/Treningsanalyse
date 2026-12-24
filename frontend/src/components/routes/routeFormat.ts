export function formatRouteTime(seconds?: number | null): string {
  if (seconds == null || !Number.isFinite(seconds)) return "—";
  const total = Math.round(Math.abs(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const sign = seconds < 0 ? "−" : "";
  if (hours > 0) {
    return `${sign}${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${sign}${minutes}:${String(secs).padStart(2, "0")}`;
}

export function formatKm(meters?: number | null): string {
  if (meters == null || !Number.isFinite(meters)) return "—";
  return `${(meters / 1000).toFixed(2).replace(".", ",")} km`;
}

export function formatRouteDelta(seconds?: number | null): string {
  if (seconds == null || !Number.isFinite(seconds)) return "—";
  if (seconds === 0) return "0:00";
  const formatted = formatRouteTime(Math.abs(seconds));
  return seconds > 0 ? `+${formatted}` : `−${formatted}`;
}

export function paceFromTime(durationS?: number | null, distanceM?: number | null): number | null {
  if (durationS == null || distanceM == null || durationS <= 0 || distanceM <= 0) return null;
  return durationS / (distanceM / 1000);
}

export function formatPace(secondsPerKm?: number | null): string {
  if (secondsPerKm == null || !Number.isFinite(secondsPerKm)) return "—";
  const total = Math.round(secondsPerKm);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}/km`;
}

export function directionLabel(direction?: string | null): string {
  switch (direction) {
    case "SAME_DIRECTION":
      return "Samme retning";
    case "REVERSE_DIRECTION":
      return "Motsatt retning";
    case "LOOP_SHIFTED_START":
      return "Rundløype, forskjøvet start";
    case "OUT_AND_BACK":
      return "Frem og tilbake";
    case "MULTIPLE_LAPS":
      return "Flere runder";
    default:
      return "Ukjent retning";
  }
}
