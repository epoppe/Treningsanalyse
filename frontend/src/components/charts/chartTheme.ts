/** Shared chart design tokens — cockpit, analyse, and legacy metric pages. */

/** Semantic series colors. Identity is the metric, not series order. */
export const SERIES_COLORS = {
  heartRate: "#dc2626",
  heartRateAlt: "#991b1b",
  heartRateSoft: "#f87171",
  restingHeartRate: "#b91c1c",
  pace: "#2563eb",
  paceAlt: "#1d4ed8",
  speed: "#2563eb",
  speedAlt: "#1e40af",
  hrv: "#7c3aed",
  hrvAlt: "#5b21b6",
  bodyBattery: "#0d9488",
  bodyBatteryHigh: "#0f766e",
  bodyBatteryLow: "#14b8a6",
  bodyBatteryCharged: "#0d9488",
  bodyBatteryDrained: "#5eead4",
  stress: "#ea580c",
  stressAlt: "#c2410c",
  elevation: "#94a3b8",
  elevationFill: "rgba(148, 163, 184, 0.35)",
  cadence: "#0f766e",
  power: "#a16207",
  sleepScore: "#4338ca",
  sleepDeep: "#1e3a8a",
  sleepLight: "#60a5fa",
  sleepRem: "#7c3aed",
  sleepAwake: "#d97706",
  ctl: "#2563eb",
  atl: "#ea580c",
  tss: "#16a34a",
  tsb: "#7c3aed",
  form: "#7c3aed",
  vo2: "#0f766e",
  trend: "#334155",
  movingAverage: "#7c3aed",
  baseline: "#64748b",
  economy: "#0369a1",
} as const;

/** Status colors are separate from measurement identity. */
export const STATUS_COLORS = {
  ok: "#059669",
  warn: "#d97706",
  bad: "#be123c",
  info: "#0369a1",
} as const;

export const SERIES_DASH = ["", "6 4", "2 3", "8 3 2 3", "1 3"] as const;

/** Fallback palette for unknown or comparison-only series. Prefer seriesColor(). */
export const CHART_COLORS = [
  SERIES_COLORS.pace,
  SERIES_COLORS.stress,
  SERIES_COLORS.hrv,
  SERIES_COLORS.bodyBattery,
  SERIES_COLORS.cadence,
  SERIES_COLORS.heartRate,
] as const;

/** @deprecated Use CHART_COLORS — kept for analyse imports during migration */
export const ANALYSIS_CHART_COLORS = CHART_COLORS;

export const CHART_GRID = {
  strokeDasharray: "3 3",
  stroke: "#e2e8f0",
  vertical: false,
} as const;

/** @deprecated Use CHART_GRID */
export const ANALYSIS_CHART_GRID = CHART_GRID;

export const CHART_AXIS = {
  tick: { fontSize: 11, fill: "#475569" },
  stroke: "#cbd5e1",
} as const;

/** @deprecated Use CHART_AXIS */
export const ANALYSIS_CHART_AXIS = CHART_AXIS;

export const CHART_TOOLTIP = {
  contentStyle: {
    fontSize: 12,
    borderRadius: 8,
    borderColor: "#e2e8f0",
    boxShadow: "0 4px 12px rgba(15, 23, 42, 0.08)",
    maxWidth: 280,
  },
  labelStyle: { color: "#0f172a", fontWeight: 600 },
  itemStyle: { color: "#475569" },
} as const;

/** @deprecated Use CHART_TOOLTIP */
export const ANALYSIS_CHART_TOOLTIP = CHART_TOOLTIP;

export const CHART_LEGEND = {
  wrapperStyle: { fontSize: 12, color: "#475569" },
} as const;

export const CHART_PRIMARY = SERIES_COLORS.pace;

/** @deprecated Use CHART_PRIMARY */
export const ANALYSIS_CHART_PRIMARY = CHART_PRIMARY;

export const CHART_MARGIN = {
  compact: { top: 8, right: 8, left: 4, bottom: 0 },
  default: { top: 8, right: 12, left: 8, bottom: 0 },
  labeled: { top: 8, right: 16, left: 44, bottom: 4 },
  legacy: { top: 8, right: 16, left: 40, bottom: 4 },
} as const;

export const CHART_LINE = {
  strokeWidth: 2,
  dot: false as const,
  activeDot: { r: 4 },
} as const;

export const CHART_BAR = {
  radius: [4, 4, 0, 0] as [number, number, number, number],
} as const;

export const CHART_HEIGHT = {
  primary: "h-[260px] md:h-[360px]",
  secondary: "h-[220px] md:h-[280px]",
  compact: "h-[200px] md:h-[240px]",
} as const;

/** Semantic series colors used by legacy health/training charts */
export const LEGACY_SERIES_COLORS = {
  ctl: SERIES_COLORS.ctl,
  atl: SERIES_COLORS.atl,
  tss: SERIES_COLORS.tss,
  form: SERIES_COLORS.tsb,
  vo2: SERIES_COLORS.vo2,
  trend: SERIES_COLORS.trend,
  movingAverage: SERIES_COLORS.movingAverage,
  bodyBatteryHigh: SERIES_COLORS.bodyBatteryHigh,
  bodyBatteryLow: SERIES_COLORS.bodyBatteryLow,
  bodyBatteryCharged: SERIES_COLORS.bodyBatteryCharged,
  bodyBatteryDrained: SERIES_COLORS.bodyBatteryDrained,
  cadence: SERIES_COLORS.cadence,
  hrvLine: SERIES_COLORS.hrv,
  heartRate: SERIES_COLORS.heartRate,
  pace: SERIES_COLORS.pace,
  stress: SERIES_COLORS.stress,
  elevation: SERIES_COLORS.elevation,
  sleepScore: SERIES_COLORS.sleepScore,
} as const;

const HEART_RATE_KEYS = [
  "heart_rate",
  "heartrate",
  "hr",
  "pulse",
  "puls",
  "avg_hr",
  "averagehr",
  "rhr",
  "resting",
  "hvilepuls",
  "cardio.rhr",
];

const PACE_KEYS = ["pace", "tempo", "min/km", "sek/km"];
const SPEED_KEYS = ["speed", "fart", "km/t", "km/h", "critical_speed", "velocity"];
const HRV_KEYS = ["hrv", "rmssd"];
const BODY_BATTERY_KEYS = ["body_battery", "bodybattery", "body battery"];
const STRESS_KEYS = ["stress"];
const ELEVATION_KEYS = ["altitude", "elevation", "hoyde", "høyde", "ascent"];
const SLEEP_KEYS = ["sleep", "sovn", "søvn"];
const CTL_KEYS = ["ctl", "fitness.ctl", "chronic"];
const ATL_KEYS = ["atl", "fitness.atl", "acute"];
const TSB_KEYS = ["tsb", "fitness.tsb", "form", "balanse"];
const CADENCE_KEYS = ["cadence", "kadens"];
const POWER_KEYS = ["power", "watt"];
const VO2_KEYS = ["vo2"];

function normalizeKey(key: string): string {
  return key.trim().toLowerCase().replace(/\s+/g, "_");
}

function matchesAny(value: string, tokens: string[]): boolean {
  return tokens.some((token) => value.includes(token));
}

export function seriesKind(key: string): keyof typeof SERIES_COLORS | "unknown" {
  const value = normalizeKey(key);
  if (matchesAny(value, CTL_KEYS) && !value.includes("atl")) return "ctl";
  if (matchesAny(value, ATL_KEYS)) return "atl";
  if (matchesAny(value, TSB_KEYS)) return "tsb";
  if (matchesAny(value, HRV_KEYS)) return "hrv";
  if (matchesAny(value, BODY_BATTERY_KEYS)) return "bodyBattery";
  if (matchesAny(value, STRESS_KEYS)) return "stress";
  if (matchesAny(value, ELEVATION_KEYS)) return "elevation";
  if (matchesAny(value, SLEEP_KEYS)) return "sleepScore";
  if (matchesAny(value, HEART_RATE_KEYS) || value.includes("heart")) return "heartRate";
  if (matchesAny(value, PACE_KEYS)) return "pace";
  if (matchesAny(value, SPEED_KEYS)) return "speed";
  if (matchesAny(value, CADENCE_KEYS)) return "cadence";
  if (matchesAny(value, POWER_KEYS)) return "power";
  if (matchesAny(value, VO2_KEYS)) return "vo2";
  if (value.includes("tss") || value.includes("load")) return "tss";
  return "unknown";
}

export function seriesColor(key: string, shadeIndex = 0): string {
  const kind = seriesKind(key);
  if (kind === "unknown") return CHART_COLORS[Math.abs(shadeIndex) % CHART_COLORS.length];
  if (shadeIndex <= 0) return SERIES_COLORS[kind];
  return seriesShade(SERIES_COLORS[kind], shadeIndex);
}

const SERIES_SHADE_BY_COLOR: Record<string, string[]> = {
  [SERIES_COLORS.heartRate]: [SERIES_COLORS.heartRate, SERIES_COLORS.heartRateAlt, SERIES_COLORS.heartRateSoft, "#7f1d1d"],
  [SERIES_COLORS.pace]: [SERIES_COLORS.pace, SERIES_COLORS.paceAlt, "#60a5fa", "#1e3a8a"],
  [SERIES_COLORS.hrv]: [SERIES_COLORS.hrv, SERIES_COLORS.hrvAlt, "#a78bfa", "#4c1d95"],
  [SERIES_COLORS.bodyBattery]: [SERIES_COLORS.bodyBattery, SERIES_COLORS.bodyBatteryHigh, SERIES_COLORS.bodyBatteryLow, "#115e59"],
  [SERIES_COLORS.stress]: [SERIES_COLORS.stress, SERIES_COLORS.stressAlt, "#fb923c", "#9a3412"],
};

export function seriesShade(base: string, index: number): string {
  const palette = SERIES_SHADE_BY_COLOR[base] || [base, "#64748b", "#94a3b8"];
  return palette[Math.abs(index) % palette.length];
}

export function seriesDash(index: number): string {
  return SERIES_DASH[Math.abs(index) % SERIES_DASH.length];
}

export function chartColor(index: number): string {
  return CHART_COLORS[index % CHART_COLORS.length];
}

/** Year series use distinct hues. Shades of one blue are too close to tell apart. */
export const YEAR_COMPARISON_COLORS = [
  SERIES_COLORS.pace,
  SERIES_COLORS.stress,
  SERIES_COLORS.hrv,
  SERIES_COLORS.bodyBattery,
  SERIES_COLORS.power,
  SERIES_COLORS.trend,
] as const;

export function yearComparisonColors(count: number): string[] {
  return Array.from(
    { length: count },
    (_, index) => YEAR_COMPARISON_COLORS[index % YEAR_COMPARISON_COLORS.length],
  );
}

export function plotlyTraceColor(yKey: string, index = 0): string {
  return seriesColor(yKey, index);
}
