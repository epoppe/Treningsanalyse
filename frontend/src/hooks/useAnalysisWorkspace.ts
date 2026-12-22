"use client";

import { useQuery } from "@tanstack/react-query";
import { analysisApi, recoveryCoverageQueryKey, speedResponseQueryKey, type AnalysisRangeOpts, type ClassificationBasis } from "@/analysis/analysisApi";

export function useAnalysisCatalog() {
  return useQuery({
    queryKey: ["analysis", "catalog"],
    queryFn: () => analysisApi.catalog(),
    staleTime: 300_000,
    retry: 1,
  });
}

export function useDevelopment(
  period: string,
  multiHorizon = true,
  range?: AnalysisRangeOpts,
) {
  return useQuery({
    queryKey: ["analysis", "development", period, multiHorizon, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.development(period, multiHorizon, range),
    staleTime: 60_000,
    retry: 1,
  });
}

export function useTimeseries(period: string, metrics: string[], range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "timeseries", period, metrics.join(","), range?.startDate, range?.endDate],
    queryFn: () => analysisApi.timeseries(period, metrics, range),
    enabled: metrics.length > 0,
    staleTime: 60_000,
    retry: 1,
  });
}

export function useRelationships(period: string, range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "relationships", period, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.relationships(period, range),
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
  });
}

export function useIntensityDistribution(period: string, enabled = true, range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "intensity-distribution", period, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.intensityDistribution(period, range),
    enabled,
    staleTime: 60_000,
    retry: 1,
  });
}

export function useDurationCurveHistory(period: string, enabled = true, range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "duration-curve", period, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.durationCurveHistory(period, range),
    enabled,
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
  });
}

export function useHistory(period: string) {
  return useQuery({
    queryKey: ["analysis", "history", period],
    queryFn: () => analysisApi.history(period),
    staleTime: 60_000,
    retry: 1,
  });
}

export function usePeriodComparison(period: string, enabled = true, range?: AnalysisRangeOpts) {
  return useQuery({
    queryKey: ["analysis", "period-comparison", period, range?.startDate, range?.endDate],
    queryFn: () => analysisApi.periodComparison(period, range),
    enabled,
    staleTime: 60_000,
    retry: 1,
  });
}

export function useWeekExplorer(weekDate?: string) {
  return useQuery({
    queryKey: ["analysis", "week", weekDate],
    queryFn: () => analysisApi.week(weekDate!),
    enabled: Boolean(weekDate),
    staleTime: 60_000,
    retry: 1,
  });
}

export function useHighlights(period = "1y") {
  return useQuery({
    queryKey: ["analysis", "highlights", period],
    queryFn: () => analysisApi.highlights(period),
    staleTime: 120_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
  });
}

export function useHistoryYoy(months = 12, enabled = true) {
  return useQuery({
    queryKey: ["analysis", "history-yoy", months],
    queryFn: () => analysisApi.historyYoy(months),
    enabled,
    staleTime: 120_000,
    retry: 1,
  });
}

export function useHistoryPerformanceRecovery(months = 12, enabled = true) {
  return useQuery({
    queryKey: ["analysis", "history-performance", months],
    queryFn: () => analysisApi.historyPerformanceRecovery(months),
    enabled,
    staleTime: 120_000,
    retry: 1,
  });
}

export function usePersonalBaselines() {
  return useQuery({
    queryKey: ["analysis", "personal-baselines"],
    queryFn: () => analysisApi.personalBaselines(),
    staleTime: 60_000,
    retry: 1,
  });
}

export function useSegmentHrTrend(windowDays: number) {
  return useQuery({
    queryKey: ["analysis", "segment-hr-trend", windowDays],
    queryFn: () => analysisApi.segmentHrTrend(windowDays),
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
  });
}

export function useLoadSpeedResponse(targetHrBpm: number, months: number, day?: string, enabled = true) {
  return useQuery({
    queryKey: ["analysis", "load-speed-response", targetHrBpm, months, day ?? null],
    queryFn: () => analysisApi.loadSpeedResponse(targetHrBpm, months, day),
    enabled,
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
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
    staleTime: 60_000,
    retry: 1,
  });
}

export function useSessionClassificationQuality(months: number, day?: string) {
  return useQuery({
    queryKey: ["analysis", "session-classification-quality", months, day ?? null],
    queryFn: () => analysisApi.sessionClassificationQuality(months, day),
    staleTime: 0,
    refetchOnMount: "always",
    retry: 1,
  });
}

export function usePersonalGoals() {
  return useQuery({
    queryKey: ["analysis", "personal-goals"],
    queryFn: () => analysisApi.personalGoals(),
    staleTime: 60_000,
    retry: 1,
  });
}

export function usePersonalAdvice() {
  return useQuery({
    queryKey: ["analysis", "personal-advice"],
    queryFn: () => analysisApi.personalAdvice(),
    staleTime: 60_000,
    retry: 1,
  });
}

export function useHistoryAnnotations(limit = 24, enabled = true) {
  return useQuery({
    queryKey: ["analysis", "history-annotations", limit],
    queryFn: () => analysisApi.historyAnnotations(limit),
    enabled,
    staleTime: 120_000,
    retry: 1,
  });
}
