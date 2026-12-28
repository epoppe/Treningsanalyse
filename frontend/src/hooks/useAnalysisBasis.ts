"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/utils/api";

export interface AnalysisBasisAction {
  kind: "fetch" | "recalculate" | "retry" | "explain";
  label: string;
  repair: Record<string, unknown> | null;
}

export interface AnalysisBasisItem {
  id: string;
  label: string;
  status: string;
  available: number | null;
  expected: number | null;
  optional: boolean;
  detail: string;
  denominator_rule: string;
}

export interface AnalysisBasis {
  analysis: string;
  read_only: boolean;
  garmin_calls: number;
  period: { start: string; end: string };
  denominator_rule: string;
  source_status: string;
  calculation_status: string;
  evidence_status: string;
  headline: string;
  meaning: string;
  checked_at: string;
  active_job_id: string | null;
  items: AnalysisBasisItem[];
  action: AnalysisBasisAction | null;
  details_href: string;
  links?: Array<{ label: string; href: string }>;
}

export const analysisBasisKeys = {
  one: (analysis: string, start: string, end: string, date: string) =>
    ["data-quality", "analysis-basis", analysis, start, end, date] as const,
};

export function useAnalysisBasis(
  analysis: string,
  options: { startDate?: string; endDate?: string; date?: string; enabled?: boolean },
) {
  const start = options.startDate || "";
  const end = options.endDate || "";
  const date = options.date || "";
  return useQuery({
    queryKey: analysisBasisKeys.one(analysis, start, end, date),
    queryFn: ({ signal }) =>
      api.getAnalysisBasis(
        {
          analysis,
          ...(start ? { start_date: start } : {}),
          ...(end ? { end_date: end } : {}),
          ...(date ? { date } : {}),
        },
        signal,
      ) as Promise<AnalysisBasis>,
    enabled: options.enabled !== false && Boolean(analysis) && Boolean(date || end || (start && end)),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}
