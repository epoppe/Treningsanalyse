import { format, startOfYear, subDays, subMonths } from "date-fns";

export const MONTH_PERIODS = ["3m", "6m", "ytd", "12m", "3y", "all"] as const;
export type MonthPeriod = (typeof MONTH_PERIODS)[number];

export const DAY_PERIODS = ["7d", "30d", "90d", "180d", "12m", "all"] as const;
export type DayPeriod = (typeof DAY_PERIODS)[number];

const ANALYSIS_PERIODS = ["28d", "90d", "6m", "1y", "2y", "all"] as const;

export function isoDate(value: Date): string {
  return format(value, "yyyy-MM-dd");
}

export function monthPeriodRange(period: string, today = new Date(), minDate = "2020-01-01"): { start: string; end: string } {
  const end = isoDate(today);
  let startDate: Date;
  switch (period) {
    case "3m":
      startDate = subMonths(today, 3);
      break;
    case "6m":
      startDate = subMonths(today, 6);
      break;
    case "ytd":
      startDate = startOfYear(today);
      break;
    case "12m":
      startDate = subMonths(today, 12);
      break;
    case "3y":
      startDate = subMonths(today, 36);
      break;
    case "all":
      startDate = new Date(`${minDate}T12:00:00`);
      break;
    default:
      startDate = subMonths(today, 3);
  }
  const start = isoDate(startDate);
  return { start: start < minDate ? minDate : start, end };
}

export function dayPeriodRange(period: string, today = new Date()): { start: string; end: string } {
  const end = isoDate(today);
  if (period === "7d") return { start: isoDate(subDays(today, 7)), end };
  if (period === "90d") return { start: isoDate(subDays(today, 90)), end };
  if (period === "180d") return { start: isoDate(subDays(today, 180)), end };
  if (period === "12m") return { start: isoDate(subMonths(today, 12)), end };
  if (period === "all") return { start: isoDate(subMonths(today, 12)), end };
  return { start: isoDate(subDays(today, 30)), end };
}

export function translatePeriod(period: string | null, vocabulary: "month" | "day" | "analysis"): string | null {
  if (!period) return null;
  if (vocabulary === "month") {
    if ((MONTH_PERIODS as readonly string[]).includes(period)) return period;
    if (period === "28d" || period === "90d" || period === "30d" || period === "7d") return "3m";
    if (period === "1y") return "12m";
    if (period === "2y") return "3y";
    return null;
  }
  if (vocabulary === "day") {
    if ((DAY_PERIODS as readonly string[]).includes(period)) return period;
    if (period === "3m" || period === "28d") return "90d";
    if (period === "6m") return "90d";
    if (period === "1y") return "12m";
    return null;
  }
  if ((ANALYSIS_PERIODS as readonly string[]).includes(period)) return period;
  if (period === "3m" || period === "30d") return "90d";
  if (period === "12m") return "1y";
  if (period === "3y") return "2y";
  if (period === "ytd" || period === "7d") return "28d";
  return null;
}
