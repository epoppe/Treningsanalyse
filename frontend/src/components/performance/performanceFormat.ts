export function formatNumber(value?: number | null, digits = 1): string {
  if (value == null || !Number.isFinite(value)) return "–";
  return value.toFixed(digits).replace(".", ",");
}

export function formatPaceFromSpeed(speedKmh?: number | null): string {
  if (speedKmh == null || !Number.isFinite(speedKmh) || speedKmh <= 0) return "–";
  const seconds = Math.round(3600 / speedKmh);
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return `${minutes}:${String(rest).padStart(2, "0")} /km`;
}

export function formatSeconds(value?: number | null): string {
  if (value == null || !Number.isFinite(value)) return "–";
  const whole = Math.round(value);
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export const WARNING_LABELS: Record<string, string> = {
  TEMPERATURE_GAP: "Temperaturforskjell mellom periodene",
  INTENSITY_GAP: "Ulik intensitet mellom periodene",
  LOW_GEOGRAPHIC_OVERLAP: "Lite geografisk overlapp mellom periodene",
};

export const CLASSIFICATION_LABELS: Record<string, string> = {
  CLEAR_IMPROVEMENT: "Klar forbedring",
  POSSIBLE_IMPROVEMENT: "Mulig forbedring",
  STABLE: "Stabil",
  POSSIBLE_DECLINE: "Mulig nedgang",
  CLEAR_DECLINE: "Klar nedgang",
  UNCERTAIN: "Usikker",
  INSUFFICIENT_DATA: "Utilstrekkelig grunnlag",
};

export const CONFIDENCE_LABELS: Record<string, string> = {
  HIGH: "Høy",
  MODERATE: "Moderat",
  LOW: "Lav",
  INSUFFICIENT: "Utilstrekkelig",
};
