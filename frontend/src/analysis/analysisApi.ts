import type {
  AnalysisCatalogPayload,
  BestPeriodBacktracePayload,
  DevelopmentPayload,
  DurationCurvePayload,
  HistoryPayload,
  IntensityDistributionPayload,
  PeriodComparisonPayload,
  RelationshipLagPayload,
  RelationshipMatrixPayload,
  RelationshipsPayload,
  HighlightsPayload,
  HistoryAnnotationsPayload,
  TimeseriesPayload,
  TrainingResponsePayload,
  WeekExplorerPayload,
  YoYPayload,
  PerformanceRecoveryPayload,
  PersonalAdvicePayload,
  PersonalBaselinesPayload,
  PersonalGoalsPayload,
  SegmentHrHistoryPayload,
  SegmentHrTrendPayload,
  SegmentSpeedAdjustmentMode,
  SegmentSpeedAtHrPayload,
  SessionClassificationQualityPayload,
  LoadSpeedResponsePayload,
  ThresholdSpeedResponsePayload,
  Vo2SpeedResponsePayload,
  EasyVolumeSpeedResponsePayload,
  ThresholdTimeResponsePayload,
  SleepSpeedResponsePayload,
  HrvSpeedResponsePayload,
  RestingHrSpeedResponsePayload,
  QualitySessionSpacingPayload,
  RecoveryAnalysisCoveragePayload,
  TrainingResponseEvidencePayload,
} from "@/types/analysis";

export type AnalysisRangeOpts = {
  endDate?: string;
  startDate?: string;
};

export type ClassificationBasis = {
  useFitIntervalFallback?: boolean;
  useManualSessionReviews?: boolean;
};

export function speedResponseParams(
  targetHrBpm: number,
  months: number,
  day?: string,
  basis?: ClassificationBasis,
) {
  const params = new URLSearchParams({
    target_hr_bpm: String(targetHrBpm),
    months: String(months),
  });
  if (day) params.set("day", day);
  if (basis?.useFitIntervalFallback) params.set("use_fit_interval_fallback", "true");
  if (basis?.useManualSessionReviews) params.set("use_manual_session_reviews", "true");
  return params;
}

export function recoveryCoverageQueryKey(
  targetHrBpm: number,
  day?: string,
  basis?: ClassificationBasis,
) {
  return [
    "analysis",
    "recovery-analysis-coverage",
    targetHrBpm,
    day ?? null,
    Boolean(basis?.useFitIntervalFallback),
    Boolean(basis?.useManualSessionReviews),
  ] as const;
}

export function speedResponseQueryKey(
  name: string,
  targetHrBpm: number,
  months: number,
  day?: string,
  basis?: ClassificationBasis,
) {
  return [
    "analysis",
    name,
    targetHrBpm,
    months,
    day ?? null,
    Boolean(basis?.useFitIntervalFallback),
    Boolean(basis?.useManualSessionReviews),
  ] as const;
}

function withRange(base: string, opts?: AnalysisRangeOpts): string {
  const url = new URL(base, "http://local");
  if (opts?.endDate) url.searchParams.set("end_date", opts.endDate);
  if (opts?.startDate) url.searchParams.set("start_date", opts.startDate);
  return `${url.pathname}${url.search}`;
}

async function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, { headers: { Accept: "application/json" }, signal });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const analysisApi = {
  catalog: () => getJson<AnalysisCatalogPayload>(`/api/analysis/catalog`),
  development: (period: string, multiHorizon = false, range?: AnalysisRangeOpts, signal?: AbortSignal) =>
    getJson<DevelopmentPayload>(
      withRange(
        `/api/analysis/development?period=${encodeURIComponent(period)}&multi_horizon=${multiHorizon ? "true" : "false"}&wait=false`,
        range,
      ),
      signal,
    ),
  developmentStatus: (period: string, multiHorizon = false, range?: AnalysisRangeOpts, signal?: AbortSignal) =>
    getJson<{ analysis_status?: string; job_id?: string | null }>(
      withRange(
        `/api/analysis/development/status?period=${encodeURIComponent(period)}&multi_horizon=${multiHorizon ? "true" : "false"}`,
        range,
      ),
      signal,
    ),
  retryDevelopment: (period: string, multiHorizon = false, range?: AnalysisRangeOpts) =>
    getJson<DevelopmentPayload>(
      withRange(
        `/api/analysis/development?period=${encodeURIComponent(period)}&multi_horizon=${multiHorizon ? "true" : "false"}&retry=true`,
        range,
      ),
    ),
  timeseries: (period: string, metrics: string[], range?: AnalysisRangeOpts, signal?: AbortSignal) =>
    getJson<TimeseriesPayload>(
      withRange(
        `/api/analysis/timeseries?period=${encodeURIComponent(period)}&metrics=${encodeURIComponent(metrics.join(","))}`,
        range,
      ),
      signal,
    ),
  relationships: (period: string, range?: AnalysisRangeOpts) =>
    getJson<RelationshipsPayload>(
      withRange(`/api/analysis/relationships?period=${encodeURIComponent(period)}`, range),
    ),
  relationshipMatrix: (period: string, advanced = false, range?: AnalysisRangeOpts) =>
    getJson<RelationshipMatrixPayload>(
      withRange(
        `/api/analysis/relationship-matrix?period=${encodeURIComponent(period)}&advanced=${advanced ? "true" : "false"}`,
        range,
      ),
    ),
  trainingResponse: (period: string, outcome: string, range?: AnalysisRangeOpts) =>
    getJson<TrainingResponsePayload>(
      withRange(
        `/api/analysis/training-response?period=${encodeURIComponent(period)}&outcome=${encodeURIComponent(outcome)}`,
        range,
      ),
    ),
  intensityDistribution: (period: string, range?: AnalysisRangeOpts) =>
    getJson<IntensityDistributionPayload>(
      withRange(
        `/api/analysis/intensity-distribution?period=${encodeURIComponent(period)}`,
        range,
      ),
    ),
  durationCurveHistory: (period: string, range?: AnalysisRangeOpts) =>
    getJson<DurationCurvePayload>(
      withRange(
        `/api/analysis/duration-curve-history?period=${encodeURIComponent(period)}`,
        range,
      ),
    ),
  bestPeriodBacktrace: (period: string, metric: string, range?: AnalysisRangeOpts) =>
    getJson<BestPeriodBacktracePayload>(
      withRange(
        `/api/analysis/best-period-backtrace?period=${encodeURIComponent(period)}&metric=${encodeURIComponent(metric)}`,
        range,
      ),
    ),
  history: (period: string) =>
    getJson<HistoryPayload>(`/api/analysis/history?period=${encodeURIComponent(period)}`),
  periodComparison: (period: string, range?: AnalysisRangeOpts) =>
    getJson<PeriodComparisonPayload>(
      withRange(`/api/analysis/period-comparison?period=${encodeURIComponent(period)}`, range),
    ),
  week: (weekDate: string) =>
    getJson<WeekExplorerPayload>(`/api/analysis/week/${encodeURIComponent(weekDate)}`),
  highlights: (period = "1y", signal?: AbortSignal) =>
    getJson<HighlightsPayload>(`/api/analysis/highlights?period=${encodeURIComponent(period)}&wait=false`, signal),
  retryHighlights: (period = "1y") =>
    getJson<HighlightsPayload>(`/api/analysis/highlights?period=${encodeURIComponent(period)}&retry=true`),
  relationshipLag: (stimulus: string, outcome: string, period: string) =>
    getJson<RelationshipLagPayload>(
      `/api/analysis/relationship-lag?stimulus=${encodeURIComponent(stimulus)}&outcome=${encodeURIComponent(outcome)}&period=${encodeURIComponent(period)}`,
    ),
  historyYoy: (months = 12) =>
    getJson<YoYPayload>(`/api/analysis/history/yoy?months=${months}`),
  historyPerformanceRecovery: (months = 12) =>
    getJson<PerformanceRecoveryPayload>(
      `/api/analysis/history/performance-recovery?months=${months}`,
    ),
  historyAnnotations: (limit = 24) =>
    getJson<HistoryAnnotationsPayload>(`/api/analysis/history/annotations?limit=${limit}`),
  personalBaselines: () => getJson<PersonalBaselinesPayload>(`/api/analysis/personal/baselines`),
  segmentHrTrend: (windowDays = 42, day?: string) => {
    const params = new URLSearchParams({ window_days: String(windowDays) });
    if (day) params.set("day", day);
    return getJson<SegmentHrTrendPayload>(`/api/analysis/personal/segment-hr-trend?${params.toString()}`);
  },
  segmentSpeedAtHr: (months = 12, day?: string, adjustmentMode: SegmentSpeedAdjustmentMode = "observed") => {
    const params = new URLSearchParams({ months: String(months) });
    if (day) params.set("day", day);
    if (adjustmentMode !== "observed") params.set("adjustment_mode", adjustmentMode);
    return getJson<SegmentSpeedAtHrPayload>(`/api/analysis/personal/segment-speed-at-hr?${params.toString()}`);
  },
  segmentHrHistory: (months = 12, day?: string, adjustmentMode: "none" | "temperature" | "combined" | boolean = "none") => {
    const params = new URLSearchParams({ months: String(months) });
    if (day) params.set("day", day);
    const mode = adjustmentMode === true ? "temperature" : adjustmentMode === false ? "none" : adjustmentMode;
    if (mode !== "none") params.set("adjustment_mode", mode);
    return getJson<SegmentHrHistoryPayload>(`/api/analysis/personal/segment-hr-history?${params.toString()}`);
  },
  loadSpeedResponse: (targetHrBpm = 150, months = 36, day?: string) => {
    const params = speedResponseParams(targetHrBpm, months, day);
    return getJson<LoadSpeedResponsePayload>(`/api/analysis/personal/load-speed-response?${params.toString()}`);
  },
  thresholdSpeedResponse: (targetHrBpm = 150, months = 36, day?: string, basis?: ClassificationBasis) => {
    const params = speedResponseParams(targetHrBpm, months, day, basis);
    return getJson<ThresholdSpeedResponsePayload>(
      `/api/analysis/personal/threshold-speed-response?${params.toString()}`,
    );
  },
  vo2SpeedResponse: (targetHrBpm = 150, months = 36, day?: string, basis?: ClassificationBasis) => {
    const params = speedResponseParams(targetHrBpm, months, day, basis);
    return getJson<Vo2SpeedResponsePayload>(`/api/analysis/personal/vo2-speed-response?${params.toString()}`);
  },
  trainingResponseEvidence: (targetHrBpm = 150, months = 36, day?: string, basis?: ClassificationBasis) => {
    const params = speedResponseParams(targetHrBpm, months, day, basis);
    return getJson<TrainingResponseEvidencePayload>(
      `/api/analysis/personal/training-response-evidence?${params.toString()}`,
    );
  },
  thresholdTimeResponse: (targetHrBpm = 150, months = 36, day?: string) => {
    const params = speedResponseParams(targetHrBpm, months, day);
    return getJson<ThresholdTimeResponsePayload>(
      `/api/analysis/personal/threshold-time-response?${params.toString()}`,
    );
  },
  hrvSpeedResponse: (targetHrBpm = 150, months = 12, day?: string) => {
    const params = speedResponseParams(targetHrBpm, months, day);
    return getJson<HrvSpeedResponsePayload>(`/api/analysis/personal/hrv-speed-response?${params.toString()}`);
  },
  sleepSpeedResponse: (targetHrBpm = 150, months = 12, day?: string) => {
    const params = speedResponseParams(targetHrBpm, months, day);
    return getJson<SleepSpeedResponsePayload>(`/api/analysis/personal/sleep-speed-response?${params.toString()}`);
  },
  restingHrSpeedResponse: (targetHrBpm = 150, months = 12, day?: string) => {
    const params = speedResponseParams(targetHrBpm, months, day);
    return getJson<RestingHrSpeedResponsePayload>(`/api/analysis/personal/resting-hr-speed-response?${params.toString()}`);
  },
  qualitySessionSpacing: (targetHrBpm = 150, months = 36, day?: string, basis?: ClassificationBasis) => {
    const params = speedResponseParams(targetHrBpm, months, day, basis);
    return getJson<QualitySessionSpacingPayload>(`/api/analysis/personal/quality-session-spacing?${params.toString()}`);
  },
  recoveryAnalysisCoverage: (targetHrBpm = 150, day?: string, basis?: ClassificationBasis) => {
    const params = new URLSearchParams({ target_hr_bpm: String(targetHrBpm) });
    if (day) params.set("day", day);
    if (basis?.useFitIntervalFallback) params.set("use_fit_interval_fallback", "true");
    if (basis?.useManualSessionReviews) params.set("use_manual_session_reviews", "true");
    return getJson<RecoveryAnalysisCoveragePayload>(
      `/api/analysis/personal/recovery-analysis-coverage?${params.toString()}`,
    );
  },
  easyVolumeSpeedResponse: (targetHrBpm = 150, months = 36, day?: string, basis?: ClassificationBasis) => {
    const params = speedResponseParams(targetHrBpm, months, day, basis);
    return getJson<EasyVolumeSpeedResponsePayload>(
      `/api/analysis/personal/easy-volume-speed-response?${params.toString()}`,
    );
  },
  sessionClassificationQuality: (months = 36, day?: string) => {
    const params = new URLSearchParams({ months: String(months) });
    if (day) params.set("day", day);
    return getJson<SessionClassificationQualityPayload>(
      `/api/analysis/personal/session-classification-quality?${params.toString()}`,
    );
  },
  personalGoals: () => getJson<PersonalGoalsPayload>(`/api/analysis/personal/goals`),
  personalAdvice: () => getJson<PersonalAdvicePayload>(`/api/analysis/personal/advice`),
  dependencyCheck: (x: string, y: string, advanced = false) =>
    getJson<{
      x: string;
      y: string;
      relationship_kind: string;
      relationship_type: string;
      suppress_default: boolean;
      warning?: string | null;
      allow_advanced?: boolean;
    }>(
      `/api/analysis/dependency-check?x=${encodeURIComponent(x)}&y=${encodeURIComponent(y)}&advanced=${advanced ? "true" : "false"}`
    ),
};
