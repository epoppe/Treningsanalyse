"use client";

import { useEffect } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { analysisApi, recoveryCoverageQueryKey, speedResponseQueryKey, type AnalysisRangeOpts, type ClassificationBasis } from "@/analysis/analysisApi";

const ANALYSIS_STALE_MS = 15 * 60 * 1000;
const ANALYSIS_QUERY_DEFAULTS = {
  staleTime: ANALYSIS_STALE_MS,
  placeholderData: keepPreviousData,
  refetchOnWindowFocus: false,
  retry: (failureCount: number, error: unknown) => {
    const message = error instanceof Error ? error.message : "";
    if (/500|Internal Server Error/i.test(message)) return false;
    return failureCount < 1;
  },
} as const;

export function useAnalysisCatalog() {
  return useQuery({
    queryKey: ["analysis", "catalog"],
    queryFn: () => analysisApi.catalog(),
    staleTime: 300_000,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}

export function analysisPending(status?: string) {
  return (
    status === "REFRESHING"
    || status === "QUEUED"
    || status === "STALE"
    || status === "MISSING"
    || status === "pending"
    || status === "PENDING"
    || status === "RUNNING"
    || status === "RETRYING"
  );
}

function analysisSettled(status?: string) {
  return status === "READY" || status === "FAILED" || status === "TIMEOUT";
}

function documentVisible() {
  return typeof document === "undefined" || document.visibilityState !== "hidden";
}

export function useDevelopment(
  period: string,
  multiHorizon = true,
  range?: AnalysisRangeOpts,
  enabled = true,
) {
  const query = useQuery({
    queryKey: ["analysis", "development", period, multiHorizon, range?.startDate, range?.endDate],
    queryFn: ({ signal }) => analysisApi.development(period, multiHorizon, range, signal),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
  const pending = analysisPending(query.data?.analysis_status);
  const statusQuery = useQuery({
    queryKey: ["analysis", "development-status", period, multiHorizon, range?.startDate, range?.endDate],
    queryFn: ({ signal }) => analysisApi.developmentStatus(period, multiHorizon, range, signal),
    enabled: enabled && pending,
    staleTime: 0,
    refetchInterval: (current) => {
      if (!documentVisible()) return false;
      if (!pending) return false;
      if (analysisSettled(current.state.data?.analysis_status)) return false;
      return 2000;
    },
    refetchOnWindowFocus: false,
    retry: 1,
  });
  const refetchDevelopment = query.refetch;
  const settledStatus = statusQuery.data?.analysis_status;

  useEffect(() => {
    if (!pending) return undefined;
    if (!analysisSettled(settledStatus)) return undefined;
    void refetchDevelopment();
    const timer = window.setTimeout(() => {
      void refetchDevelopment();
    }, 4000);
    return () => window.clearTimeout(timer);
  }, [pending, refetchDevelopment, settledStatus]);

  return query;
}

export function useTimeseries(period: string, metrics: string[], range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "timeseries", period, metrics.join(","), range?.startDate, range?.endDate],
    queryFn: ({ signal }) => analysisApi.timeseries(period, metrics, range, signal),
    enabled: metrics.length > 0,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useRelationships(period: string, range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "relationships", period, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.relationships(period, range),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useRelationshipMatrix(
  period: string,
  advanced = false,
  enabled = true,
  range?: AnalysisRangeOpts,
) {
  return useQuery({
    queryKey: ["analysis", "relationship-matrix", period, advanced, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.relationshipMatrix(period, advanced, range),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useTrainingResponse(
  period: string,
  outcome: string,
  enabled = true,
  range?: AnalysisRangeOpts,
) {
  return useQuery({
    queryKey: ["analysis", "training-response", period, outcome, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.trainingResponse(period, outcome, range),
    enabled: enabled && Boolean(outcome),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useIntensityDistribution(period: string, enabled = true, range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "intensity-distribution", period, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.intensityDistribution(period, range),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useDurationCurveHistory(period: string, enabled = true, range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "duration-curve", period, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.durationCurveHistory(period, range),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useBestPeriodBacktrace(
  period: string,
  metric: string,
  enabled = true,
  range?: AnalysisRangeOpts,
) {
  return useQuery({
    queryKey: ["analysis", "best-period", period, metric, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.bestPeriodBacktrace(period, metric, range),
    enabled: enabled && Boolean(metric),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useHistory(period: string) {
  return useQuery({
    queryKey: ["analysis", "history", period],
    queryFn: () => analysisApi.history(period),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function usePeriodComparison(period: string, enabled = true, range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "period-comparison", period, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.periodComparison(period, range),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useWeekExplorer(weekDate?: string) {
  return useQuery({
    queryKey: ["analysis", "week", weekDate],
    queryFn: () => analysisApi.week(weekDate!),
    enabled: Boolean(weekDate),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useHighlights(period = "1y", enabled = true) {
  return useQuery({
    queryKey: ["analysis", "highlights", period],
    queryFn: ({ signal }) => analysisApi.highlights(period, signal),
    enabled,
    refetchInterval: (query) => {
      if (!documentVisible()) return false;
      return analysisPending(query.state.data?.analysis_status) ? 2000 : false;
    },
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useRelationshipLag(
  stimulus?: string,
  outcome?: string,
  period = "1y",
  enabled = true,
) {
  return useQuery({
    queryKey: ["analysis", "relationship-lag", stimulus, outcome, period],
    queryFn: () => analysisApi.relationshipLag(stimulus!, outcome!, period),
    enabled: enabled && Boolean(stimulus && outcome),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useHistoryYoy(months = 12, enabled = true) {
  return useQuery({
    queryKey: ["analysis", "history-yoy", months],
    queryFn: () => analysisApi.historyYoy(months),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useHistoryPerformanceRecovery(months = 12, enabled = true) {
  return useQuery({
    queryKey: ["analysis", "history-performance", months],
    queryFn: () => analysisApi.historyPerformanceRecovery(months),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function usePersonalBaselines() {
  return useQuery({
    queryKey: ["analysis", "personal-baselines"],
    queryFn: () => analysisApi.personalBaselines(),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useSegmentHrTrend(windowDays: number) {
  return useQuery({
    queryKey: ["analysis", "segment-hr-trend", windowDays],
    queryFn: () => analysisApi.segmentHrTrend(windowDays),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useSegmentSpeedAtHr(
  months: number,
  adjustmentMode: "observed" | "temperature" | "combined" = "observed",
  day?: string,
) {
  return useQuery({
    queryKey: ["analysis", "segment-speed-at-hr", months, adjustmentMode, day ?? null],
    queryFn: () => analysisApi.segmentSpeedAtHr(months, day, adjustmentMode),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useSegmentHrHistory(
  months: number,
  adjustmentMode: "none" | "temperature" | "combined" = "none",
  day?: string,
) {
  return useQuery({
    queryKey: ["analysis", "segment-hr-history", months, adjustmentMode, day ?? null],
    queryFn: () => analysisApi.segmentHrHistory(months, day, adjustmentMode),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useLoadSpeedResponse(targetHrBpm: number, months: number, day?: string, enabled = true) {
  return useQuery({
    queryKey: ["analysis", "load-speed-response", targetHrBpm, months, day ?? null],
    queryFn: () => analysisApi.loadSpeedResponse(targetHrBpm, months, day),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useThresholdSpeedResponse(
  targetHrBpm: number,
  months: number,
  day?: string,
  enabled = true,
  basis?: ClassificationBasis,
) {
  return useQuery({
    queryKey: speedResponseQueryKey("threshold-speed-response", targetHrBpm, months, day, basis),
    queryFn: () => analysisApi.thresholdSpeedResponse(targetHrBpm, months, day, basis),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useVo2SpeedResponse(
  targetHrBpm: number,
  months: number,
  day?: string,
  enabled = true,
  basis?: ClassificationBasis,
) {
  return useQuery({
    queryKey: speedResponseQueryKey("vo2-speed-response", targetHrBpm, months, day, basis),
    queryFn: () => analysisApi.vo2SpeedResponse(targetHrBpm, months, day, basis),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useTrainingResponseEvidence(
  targetHrBpm: number,
  months: number,
  day?: string,
  enabled = false,
  basis?: ClassificationBasis,
) {
  return useQuery({
    queryKey: speedResponseQueryKey("training-response-evidence", targetHrBpm, months, day, basis),
    queryFn: () => analysisApi.trainingResponseEvidence(targetHrBpm, months, day, basis),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useThresholdTimeResponse(
  targetHrBpm: number,
  months: number,
  day?: string,
  enabled = false,
) {
  return useQuery({
    queryKey: ["analysis", "threshold-time-response", targetHrBpm, months, day ?? null],
    queryFn: () => analysisApi.thresholdTimeResponse(targetHrBpm, months, day),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useHrvSpeedResponse(
  targetHrBpm: number,
  months: number,
  day?: string,
  enabled = false,
) {
  return useQuery({
    queryKey: ["analysis", "hrv-speed-response", targetHrBpm, months, day ?? null],
    queryFn: () => analysisApi.hrvSpeedResponse(targetHrBpm, months, day),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useQualitySessionSpacing(
  targetHrBpm: number,
  months: number,
  day?: string,
  enabled = false,
  basis?: ClassificationBasis,
) {
  return useQuery({
    queryKey: speedResponseQueryKey("quality-session-spacing", targetHrBpm, months, day, basis),
    queryFn: () => analysisApi.qualitySessionSpacing(targetHrBpm, months, day, basis),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useRestingHrSpeedResponse(
  targetHrBpm: number,
  months: number,
  day?: string,
  enabled = false,
) {
  return useQuery({
    queryKey: ["analysis", "resting-hr-speed-response", targetHrBpm, months, day ?? null],
    queryFn: () => analysisApi.restingHrSpeedResponse(targetHrBpm, months, day),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useRecoveryAnalysisCoverage(
  targetHrBpm: number,
  day?: string,
  enabled = false,
  basis?: ClassificationBasis,
) {
  return useQuery({
    queryKey: recoveryCoverageQueryKey(targetHrBpm, day, basis),
    queryFn: () => analysisApi.recoveryAnalysisCoverage(targetHrBpm, day, basis),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useSleepSpeedResponse(
  targetHrBpm: number,
  months: number,
  day?: string,
  enabled = false,
) {
  return useQuery({
    queryKey: ["analysis", "sleep-speed-response", targetHrBpm, months, day ?? null],
    queryFn: () => analysisApi.sleepSpeedResponse(targetHrBpm, months, day),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useEasyVolumeSpeedResponse(
  targetHrBpm: number,
  months: number,
  day?: string,
  enabled = true,
  basis?: ClassificationBasis,
) {
  return useQuery({
    queryKey: speedResponseQueryKey("easy-volume-speed-response", targetHrBpm, months, day, basis),
    queryFn: () => analysisApi.easyVolumeSpeedResponse(targetHrBpm, months, day, basis),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useSessionClassificationQuality(months: number, day?: string) {
  return useQuery({
    queryKey: ["analysis", "session-classification-quality", months, day ?? null],
    queryFn: () => analysisApi.sessionClassificationQuality(months, day),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}

export function usePersonalGoals() {
  return useQuery({
    queryKey: ["analysis", "personal-goals"],
    queryFn: () => analysisApi.personalGoals(),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function usePersonalAdvice() {
  return useQuery({
    queryKey: ["analysis", "personal-advice"],
    queryFn: () => analysisApi.personalAdvice(),
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}

export function useHistoryAnnotations(limit = 24, enabled = true) {
  return useQuery({
    queryKey: ["analysis", "history-annotations", limit],
    queryFn: () => analysisApi.historyAnnotations(limit),
    enabled,
    ...ANALYSIS_QUERY_DEFAULTS,
  });
}
