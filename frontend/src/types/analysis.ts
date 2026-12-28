/** Analysis workspace TypeScript contracts. */

export type AnalysisPeriod = "28d" | "90d" | "6m" | "1y" | "2y" | "all";
export type AnalysisSport = "running" | "cycling" | "all";
export type AnalysisSession =
  | "all"
  | "easy"
  | "long"
  | "threshold"
  | "vo2"
  | "race";
export type AnalysisTab = "utvikling" | "sammenhenger" | "historikk" | "coaching" | "personlig" | "datakvalitet";

export type EvidenceBand = "strong" | "supported" | "emerging" | "insufficient";
export type TrendDirection = "improving" | "stable" | "declining" | "uncertain" | string;

export type RelationshipType =
  | "SAME_TIME_ASSOCIATION"
  | "LAGGED_ASSOCIATION"
  | "TRAINING_RESPONSE"
  | "MATHEMATICAL_DEPENDENCY"
  | "PROSPECTIVE_EVIDENCE";

export interface AnalyticsMetric {
  key: string;
  label: string;
  analytic_role?: string;
  category?: string;
  scope?: string;
  unit?: string;
  direction?: string;
  selectable_x?: boolean;
  selectable_y?: boolean;
  supports_lag?: boolean;
  supports_trend?: boolean;
  supports_period_comparison?: boolean;
  minimum_samples?: number;
  source_type?: string;
  dependencies?: string[];
  recommended_lags_days?: number[];
  group?: string;
  explanation?: string;
  expose_default?: boolean;
  aggregation_days?: number;
  stimulus_kind?: string;
}

export interface AnalysisPreset {
  id: string;
  title: string;
  outcome: string;
  predictors: string[];
  lags?: number[];
  mode?: RelationshipType | string;
}

export interface AnalysisCatalogPayload {
  metrics: AnalyticsMetric[];
  groups: Record<string, string[]>;
  presets: AnalysisPreset[];
  matrix: { predictors: string[]; outcomes: string[] };
  lag_families: Record<string, number[]>;
  relationship_types: string[];
  disclaimer?: string;
}

export interface DevelopmentDomain {
  domain: string;
  metric: string;
  label: string;
  direction?: TrendDirection;
  direction_label?: string;
  relative_change_pct?: number | null;
  absolute_change?: number | null;
  current?: number | null;
  baseline?: number | null;
  sample_count: number;
  confidence?: number | null;
  evidence: EvidenceBand | string;
  change_point_detected?: boolean;
  window?: string;
  horizons?: Record<string, DevelopmentDomain>;
}

export interface DevelopmentPayload {
  date: string;
  period: string;
  period_days: number;
  window: string;
  domains: DevelopmentDomain[];
  available_metrics?: string[];
  disclaimer?: string;
  analysis_status?: string;
  cache_status?: string;
  last_successful_at?: string | null;
  job_id?: string | null;
  error?: { message?: string; retryable?: boolean } | null;
}

export interface TimeseriesPoint {
  date: string;
  value: number;
}

export interface TimeseriesPayload {
  start_date: string;
  end_date: string;
  period: string;
  series: Record<
    string,
    {
      metric: string;
      label?: string;
      points: TimeseriesPoint[];
      sample_count: number;
      missing_days_approx?: number;
      unit_note?: string;
      scope?: string;
      unit?: string;
      canonical_unit?: string;
      temporal_semantics?: string;
      native_cadence_days?: number;
      smoothing_window_days?: number | null;
      show_gaps?: boolean;
      alignment?: string;
      note?: string;
    }
  >;
  note?: string;
}

export interface RelationshipCardData {
  id: string;
  question: string;
  stimulus: string;
  outcome: string;
  section: string;
  status: string;
  association: string;
  strength: string;
  relationship_type?: RelationshipType | string;
  lag_days?: number | null;
  sample_count: number;
  evidence: string;
  effect?: number | null;
  wording: string;
}

export interface RelationshipsPayload {
  date: string;
  period: string;
  cards: RelationshipCardData[];
  sections: string[];
  advanced_scatter?: string;
  disclaimer?: string;
  ranking_eligible_count?: number;
}

export interface MatrixCell {
  predictor: string;
  outcome: string;
  status: string;
  relationship_type?: string;
  association?: string;
  effect?: number | null;
  lag_days?: number | null;
  sample_count?: number;
  evidence?: string;
  warning?: string | null;
  note?: string;
}

export interface RelationshipMatrixPayload {
  date: string;
  period: string;
  predictors: string[];
  outcomes: string[];
  cells: MatrixCell[];
  disclaimer?: string;
}

export interface TrainingResponsePayload {
  date: string;
  period: string;
  outcome: string;
  mode: string;
  suggested_predictors: string[];
  relationships: Array<{
    stimulus?: string;
    outcome?: string;
    association?: string;
    lag_days?: number | null;
    effect_size?: number | null;
    sample_count?: number;
    evidence?: string;
    relationship_type?: string;
    wording?: string;
  }>;
  disclaimer?: string;
  multiple_testing?: Record<string, unknown>;
}

export interface DurationCurvePayload {
  start_date: string;
  end_date: string;
  period: string;
  curves: Array<{
    metric: string;
    duration_label: string;
    current?: number | null;
    previous_year?: number | null;
    rolling_best?: number | null;
    sample_count: number;
    points: TimeseriesPoint[];
  }>;
  disclaimer?: string;
}

export interface BestPeriodBacktracePayload {
  metric: string;
  status: string;
  period?: string;
  best_periods: Array<{
    peak_date: string;
    peak_value: number;
    wording?: string;
    preceding_blocks: Array<{
      weeks: number;
      status: string;
      sample_weeks: number;
      total_duration_seconds?: number;
      total_tss?: number;
      total_distance_meters?: number;
      activity_count?: number;
      avg_weekly_duration_seconds?: number;
    }>;
  }>;
  note?: string;
  disclaimer?: string;
}

export interface IntensityDistributionPayload {
  start_date: string;
  end_date: string;
  period: string;
  requested_windows_days: number[];
  series: TimeseriesPayload["series"];
  note?: string;
}

export interface HistoryMonth {
  month_start?: string | null;
  month_end?: string | null;
  year?: number;
  month?: number;
  total_duration_seconds?: number | null;
  total_distance_meters?: number | null;
  activity_count?: number | null;
  total_tss?: number | null;
}

export interface LoadRegime {
  start: string;
  end: string;
  metric: string;
  level: number;
  months: number;
  shift_from_previous?: number | null;
  kind: "baseline" | "level_shift_up" | "level_shift_down" | string;
  durable: boolean;
  interpretation: string;
}

export interface HistoryPayload {
  start_date: string;
  end_date: string;
  period: string;
  years: Array<{ year: string; months: HistoryMonth[] }>;
  month_count: number;
  regimes?: LoadRegime[];
  range_basis?: string;
  note?: string;
}

export interface PeriodComparisonRow {
  metric: string;
  unit?: string | null;
  period_a: { label: string; end: string; value?: number | null; sample_count: number };
  period_b: { label: string; end: string; value?: number | null; sample_count: number };
  difference?: number | null;
  absolute_delta?: number | null;
  relative_delta?: number | null;
  evidence: string;
  explanation?: string;
}

export interface PeriodComparisonPayload {
  period: string;
  days: number;
  exact_range?: boolean;
  rows: PeriodComparisonRow[];
  disclaimer?: string;
}

export interface RobustBaseline {
  n: number;
  median: number;
  mad: number;
  p25: number;
  p75: number;
}

export interface PersonalBaselinesPayload {
  as_of: string;
  baseline_ends: string;
  metrics: Record<string, RobustBaseline | null>;
  missing_reasons?: Record<string, string>;
  comparable_hr_at_speed?: ComparableHrAtSpeed | null;
}

export type SegmentHrQuality = "GOOD" | "MODERATE" | "LOW" | "INSUFFICIENT_DATA";
export type TemperatureQuality = "GOOD" | "MODERATE" | "LOW" | "MISSING";

export interface SegmentHrTrendSpeed {
  target_speed_kmh: number;
  pace_min_per_km?: string | null;
  previous_median_hr?: number | null;
  recent_median_hr?: number | null;
  delta_hr_bpm?: number | null;
  previous_hr_mad?: number | null;
  recent_hr_mad?: number | null;
  previous_activity_count: number;
  recent_activity_count: number;
  previous_segment_count: number;
  recent_segment_count: number;
  previous_duration_seconds: number;
  recent_duration_seconds: number;
  previous_actual_speed_kmh?: number | null;
  recent_actual_speed_kmh?: number | null;
  previous_median_grade_pct?: number | null;
  recent_median_grade_pct?: number | null;
  previous_temperature_activity_count?: number;
  recent_temperature_activity_count?: number;
  previous_temperature_coverage_pct?: number | null;
  recent_temperature_coverage_pct?: number | null;
  previous_median_temperature_c?: number | null;
  recent_median_temperature_c?: number | null;
  previous_temperature_mad_c?: number | null;
  recent_temperature_mad_c?: number | null;
  previous_temperature_source_counts?: Record<string, number>;
  recent_temperature_source_counts?: Record<string, number>;
  previous_temperature_quality?: TemperatureQuality;
  recent_temperature_quality?: TemperatureQuality;
  previous_temperature_quality_reasons?: string[];
  recent_temperature_quality_reasons?: string[];
  temperature_delta_c?: number | null;
  quality: SegmentHrQuality;
  quality_reasons: string[];
  comparable: boolean;
  status: string;
  interpretation?: string | null;
}

export interface SegmentHrHistoryPoint {
  month: string;
  target_speed_kmh: number;
  actual_median_speed_kmh?: number | null;
  median_hr?: number | null;
  hr_mad?: number | null;
  hr_p25?: number | null;
  hr_p75?: number | null;
  activity_count: number;
  segment_count: number;
  total_duration_seconds: number;
  median_grade_pct?: number | null;
  median_temperature?: number | null;
  temperature_activity_count?: number;
  temperature_coverage_pct?: number | null;
  temperature_quality?: TemperatureQuality;
  temperature_source_counts?: Record<string, number>;
  temperature_quality_reasons?: string[];
  quality: SegmentHrQuality;
  quality_reasons: string[];
  observed_median_hr?: number | null;
  matched_observed_median_hr?: number | null;
  adjusted_median_hr?: number | null;
  adjusted_hr_p25?: number | null;
  adjusted_hr_p75?: number | null;
  adjustment_eligible_activity_count?: number;
  adjustment_applied_activity_count?: number;
  adjustment_coverage_pct?: number | null;
  median_adjustment_bpm?: number | null;
  reference_temperature_c?: number | null;
  model_coefficient_bpm_per_c?: number | null;
  model_quality?: string | null;
  model_temperature_source?: string | null;
  adjustment_status?: string | null;
  adjustment_quality_reasons?: string[];
  adjustment_exclusion_counts?: Record<string, number>;
  adjustment_message?: string | null;
  temperature_adjusted_median_hr?: number | null;
  grade_adjusted_median_hr?: number | null;
  combined_adjusted_median_hr?: number | null;
  median_temperature_effect_bpm?: number | null;
  median_grade_effect_bpm?: number | null;
  median_combined_effect_bpm?: number | null;
  eligible_activity_count?: number;
  adjusted_activity_count?: number;
  eligible_segment_count?: number;
  adjusted_segment_count?: number;
  segment_coverage_pct?: number | null;
}

export interface SegmentHrHistorySummary {
  early_months: string[];
  late_months: string[];
  early_activity_count: number;
  late_activity_count: number;
  early_median_hr?: number | null;
  late_median_hr?: number | null;
  delta_hr_bpm?: number | null;
  quality: SegmentHrQuality;
  quality_reasons: string[];
  comparable: boolean;
  summary?: string | null;
  caveats: string[];
}

export interface SegmentHrHistorySeries {
  target_speed_kmh: number;
  pace_min_per_km?: string | null;
  points: SegmentHrHistoryPoint[];
  usable_month_count: number;
  summary?: SegmentHrHistorySummary | null;
  temperature_adjustment?: {
    qualified: boolean;
    status: string;
    message: string;
    model_pair_count?: number | null;
    bootstrap_lower?: number | null;
    bootstrap_upper?: number | null;
    coefficient_bpm_per_c?: number | null;
    quality?: string | null;
    temperature_source?: string | null;
    validation?: {
      status: string;
      validation_pair_count: number;
      median_abs_hr_delta_before?: number | null;
      median_abs_hr_delta_after?: number | null;
    };
  } | null;
  combined_adjustment?: {
    qualified: boolean;
    status: string;
    message: string;
    temperature_coefficient_bpm_per_c?: number | null;
    grade_coefficient_bpm_per_grade_pct?: number | null;
    temperature_quality?: string | null;
    grade_quality?: string | null;
    combined_validation?: {
      validation_status: string;
      validation_pair_count: number;
      median_absolute_error_observed?: number | null;
      median_absolute_error_temperature?: number | null;
      median_absolute_error_grade?: number | null;
      median_absolute_error_combined?: number | null;
    };
  } | null;
}

export interface SegmentHrHistoryPayload {
  reference_day: string;
  months: number;
  start_date: string;
  end_date: string;
  algorithm_version: string;
  parameter_hash: string;
  available_speeds: number[];
  suggested_speed_kmh?: number | null;
  relevant_activity_count: number;
  activities_with_usable_segments: number;
  activities_with_stale_results: number;
  activities_without_calculated_segments: number;
  status: string;
  series: SegmentHrHistorySeries[];
  method: string;
  limitations: string;
  adjustment_mode?: "none" | "temperature" | "combined";
  temperature_adjustment?: {
    enabled: boolean;
    retrospective: boolean;
    reference_temperature_c: number;
    max_abs_adjustment_bpm: number;
    model_version: string;
    model_months: number;
    start_date: string;
    end_date: string;
    method: string;
    limitations: string;
  };
  combined_adjustment?: {
    enabled: boolean;
    retrospective: boolean;
    reference_temperature_c: number;
    reference_grade_pct: number;
    method: string;
    limitations: string;
  };
}

export interface SegmentSpeedAtHrPoint {
  month: string;
  target_hr_bpm: number;
  median_speed_kmh?: number | null;
  pace_seconds_per_km?: number | null;
  pace_min_per_km?: string | null;
  actual_median_hr?: number | null;
  speed_mad_kmh?: number | null;
  speed_p25_kmh?: number | null;
  speed_p75_kmh?: number | null;
  activity_count: number;
  segment_count: number;
  total_duration_seconds: number;
  median_grade_pct?: number | null;
  median_temperature?: number | null;
  median_session_position_seconds?: number | null;
  median_heart_rate_drift_bpm?: number | null;
  temperature_activity_count?: number;
  temperature_coverage_pct?: number | null;
  temperature_quality?: TemperatureQuality;
  quality: SegmentHrQuality;
  quality_reasons: string[];
}

export interface SegmentSpeedAtHrComparison {
  target_hr_bpm: number;
  early_months: string[];
  late_months: string[];
  previous_speed_kmh?: number | null;
  recent_speed_kmh?: number | null;
  delta_speed_kmh?: number | null;
  delta_speed_pct?: number | null;
  previous_pace_seconds_per_km?: number | null;
  recent_pace_seconds_per_km?: number | null;
  pace_improvement_seconds_per_km?: number | null;
  previous_actual_hr?: number | null;
  recent_actual_hr?: number | null;
  previous_activity_count: number;
  recent_activity_count: number;
  previous_median_grade_pct?: number | null;
  recent_median_grade_pct?: number | null;
  previous_median_temperature?: number | null;
  recent_median_temperature?: number | null;
  quality: SegmentHrQuality;
  quality_reasons: string[];
  comparable: boolean;
  summary?: string | null;
  caveats: string[];
}

export interface SegmentSpeedAtHrSeries {
  target_hr_bpm: number;
  hr_min_bpm: number;
  hr_max_bpm: number;
  points: SegmentSpeedAtHrPoint[];
  usable_month_count: number;
  comparison?: SegmentSpeedAtHrComparison | null;
}

export type SegmentSpeedAdjustmentMode = "observed" | "temperature" | "combined";

export interface SegmentSpeedStandardizedPoint {
  month: string;
  target_hr_bpm: number;
  observed_median_speed_kmh?: number | null;
  eligible_observed_median_speed_kmh?: number | null;
  standardized_median_speed_kmh?: number | null;
  standardized_pace_seconds_per_km?: number | null;
  standardized_pace_min_per_km?: string | null;
  standardized_speed_mad?: number | null;
  standardized_speed_p25?: number | null;
  standardized_speed_p75?: number | null;
  observed_median_hr?: number | null;
  standardized_median_hr?: number | null;
  observed_activity_count: number;
  eligible_activity_count: number;
  standardized_activity_count: number;
  eligible_segment_count: number;
  standardized_segment_count: number;
  adjustment_coverage_pct?: number | null;
  segment_coverage_pct?: number | null;
  relevant_activity_count?: number;
  relevant_segment_count?: number;
  segments_entering_hr_bucket: number;
  segments_leaving_hr_bucket: number;
  activities_entering_hr_bucket?: number;
  activities_leaving_hr_bucket?: number;
  adjustment_status: string;
  quality: SegmentHrQuality;
  quality_reasons: string[];
}

export interface SegmentSpeedStandardizedComparison {
  previous_standardized_speed_kmh?: number | null;
  recent_standardized_speed_kmh?: number | null;
  delta_speed_kmh?: number | null;
  delta_speed_pct?: number | null;
  pace_improvement_seconds_per_km?: number | null;
  previous_activity_count: number;
  recent_activity_count: number;
  previous_standardized_hr?: number | null;
  recent_standardized_hr?: number | null;
  previous_coverage_pct?: number | null;
  recent_coverage_pct?: number | null;
  previous_activity_coverage_pct?: number | null;
  recent_activity_coverage_pct?: number | null;
  previous_segment_coverage_pct?: number | null;
  recent_segment_coverage_pct?: number | null;
  quality: SegmentHrQuality;
  quality_reasons: string[];
  comparable: boolean;
  summary?: string | null;
}

export interface SegmentSpeedStandardizedSeries {
  target_hr_bpm: number;
  hr_min_bpm: number;
  hr_max_bpm: number;
  points: SegmentSpeedStandardizedPoint[];
  usable_month_count: number;
  standardized_comparison?: SegmentSpeedStandardizedComparison | null;
}

export interface SegmentSpeedStandardization {
  enabled: boolean;
  retrospective: boolean;
  adjustment_mode: SegmentSpeedAdjustmentMode;
  reference_temperature_c: number;
  reference_grade_pct?: number | null;
  model_months: number;
  start_date: string;
  end_date: string;
  temperature_model_version?: string | null;
  grade_model_version?: string | null;
  coverage: {
    relevant_activity_count: number;
    relevant_segment_count: number;
    eligible_activity_count: number;
    eligible_segment_count: number;
    activity_coverage_pct?: number | null;
    segment_coverage_pct?: number | null;
  };
  selection: {
    relevant_median_speed_kmh?: number | null;
    eligible_median_speed_kmh?: number | null;
    median_speed_difference_kmh?: number | null;
    selection_bias: boolean;
    threshold_kmh: number;
  };
  exclusion_counts: Record<string, number>;
  standardized_segment_count: number;
  relevant_segment_count: number;
  speed_models: Array<{
    target_speed_kmh: number;
    qualified: boolean;
    status: string;
    temperature_coefficient_bpm_per_c?: number | null;
    temperature_pair_count?: number | null;
    temperature_quality?: string | null;
    grade_coefficient_bpm_per_grade_pct?: number | null;
    grade_pair_count?: number | null;
  }>;
  method: string;
  limitations: string;
}

export interface SegmentSpeedAtHrPayload {
  reference_day: string;
  months: number;
  start_date: string;
  end_date: string;
  algorithm_version: string;
  parameter_hash: string;
  available_heart_rates: number[];
  hr_tolerance_bpm: number;
  suggested_hr_bpm?: number | null;
  relevant_activity_count: number;
  activities_with_usable_segments: number;
  activities_with_stale_results: number;
  activities_without_calculated_segments: number;
  status: string;
  series: SegmentSpeedAtHrSeries[];
  method: string;
  limitations: string;
  adjustment_mode?: SegmentSpeedAdjustmentMode;
  standardized_series?: SegmentSpeedStandardizedSeries[];
  standardization?: SegmentSpeedStandardization;
}

export interface SegmentHrTrendPayload {
  reference_day: string;
  window_days: number;
  recent_period: { start: string; end: string };
  previous_period: { start: string; end: string };
  algorithm_version: string;
  parameter_hash: string;
  relevant_activity_count: number;
  activities_with_usable_segments: number;
  activities_with_stale_results: number;
  activities_without_calculated_segments: number;
  status: string;
  speeds: SegmentHrTrendSpeed[];
  method: string;
  limitations: string;
}

export interface ComparableHrAtSpeed {
  pair_count: number;
  quality: "GOOD" | "MODERATE" | "LOW" | "INSUFFICIENT_DATA";
  median_hr_previous?: number | null;
  median_hr_recent?: number | null;
  median_speed_previous_kmh?: number | null;
  median_speed_recent_kmh?: number | null;
  comparable_speed_kmh?: number | null;
  comparable_pace_min_per_km?: string | null;
  median_hr_delta?: number | null;
  hr_delta_mad?: number | null;
  share_lower_hr?: number | null;
  conclude?: boolean;
  explanation?: string;
}

export interface PersonalGoalDistance {
  distance: string;
  estimate_sec?: number | null;
  model: string;
  sample_count: number;
  uncertainty_sec?: { low_sec: number; high_sec: number } | null;
  history?: Array<{ days: number; change_sec?: number | null }>;
}

export interface PersonalGoalsPayload {
  distances: PersonalGoalDistance[];
}

export interface PersonalAdvicePayload {
  count: number;
  adherence_rate?: number | null;
  note?: string;
  adaptive_model?: { reason?: string };
  evaluations?: Array<{
    recommendation_date?: string;
    recommended?: string | null;
    actual?: string | null;
    outcome?: string | null;
  }>;
}

export interface AnalysisFilters {
  tab: AnalysisTab;
  period: AnalysisPeriod;
  sport: AnalysisSport;
  session: AnalysisSession;
  metrics: string[];
  outcome?: string;
  preset?: string;
  backtrace?: string;
  week?: string;
  from?: string;
  to?: string;
}

export interface WeekExplorerPayload {
  week_start: string;
  week_end: string;
  summary?: {
    total_duration?: number | null;
    total_distance?: number | null;
    activity_count?: number | null;
    avg_heart_rate?: number | null;
  } | null;
  sessions: Array<{
    activity_id?: string;
    name?: string;
    type?: string;
    date?: string;
    distance_m?: number;
    duration_s?: number;
  }>;
  compare_links?: {
    previous_week?: string;
    following_week?: string;
    following_4_weeks_start?: string;
    following_4_weeks_end?: string;
  };
}

export interface HighlightsPayload {
  date: string;
  period: string;
  analysis_status?: string;
  last_successful_at?: string | null;
  highlights: Array<{
    type?: string;
    metric?: string;
    direction?: string;
    relative_change_pct?: number | null;
    evidence?: string;
    summary?: string;
  }>;
  disclaimer?: string;
}

export interface RelationshipLagPayload {
  date: string;
  period: string;
  stimulus: string;
  outcome: string;
  profile: Array<{
    lag_days: number;
    effect_size?: number | null;
    relationship?: string;
    sample_count?: number;
    evidence?: string;
  }>;
  best_lag_days?: number | null;
  disclaimer?: string;
}

export interface YoYRow {
  year: number;
  month: number;
  month_label: string;
  current?: {
    activities?: number;
    distance_m?: number;
    duration_s?: number;
    tss?: number;
  } | null;
  previous_year?: {
    activities?: number;
    distance_m?: number;
    duration_s?: number;
    tss?: number;
  } | null;
  deltas?: {
    distance_pct?: number;
    duration_pct?: number;
    activities_pct?: number;
  } | null;
}

export interface YoYPayload {
  end_date: string;
  months: number;
  rows: YoYRow[];
  disclaimer?: string;
}

export interface PerformanceRecoveryMonth {
  month: string;
  month_start?: string;
  month_end?: string;
  partial?: boolean;
  volume_hours?: number | null;
  activity_count?: number | null;
  tss?: number | null;
  ctl?: number | null;
  ctl_end?: number | null;
  ctl_mean?: number | null;
  hrv_delta_pct?: number | null;
  hrv_median?: number | null;
  hrv_coverage?: number | null;
  rhr_median?: number | null;
  easy_minutes?: number | null;
  quality_sessions?: number | null;
}

export interface PerformanceRecoveryPayload {
  end_date: string;
  months: PerformanceRecoveryMonth[];
  disclaimer?: string;
}

export interface HistoryAnnotation {
  date?: string;
  type?: string;
  title?: string;
  detail?: string;
}

export interface HistoryAnnotationsPayload {
  end_date: string;
  items: HistoryAnnotation[];
  disclaimer?: string;
}

export type SessionClassificationDataVolume =
  | "NO_DATA"
  | "VERY_LIMITED"
  | "LIMITED"
  | "MODERATE"
  | "EXTENSIVE";

export interface SessionClassificationTypeQuality {
  session_type: string;
  actual_count: number;
  predicted_count: number;
  true_positive: number;
  false_positive: number;
  false_negative: number;
  precision: number | null;
  recall: number | null;
  f1_score: number | null;
}

export interface SessionClassificationConfusion {
  manual_session_type: string;
  predicted_session_type: string;
  count: number;
  percentage_of_manual_type: number | null;
}

export interface SessionClassificationConfidenceBin {
  lower_bound: number;
  upper_bound: number;
  upper_bound_inclusive: boolean;
  activity_count: number;
  mean_confidence: number | null;
  matched_count: number;
  observed_agreement_pct: number | null;
}

export interface SessionClassificationVersionQuality {
  classifier_version: string;
  activity_count: number;
  comparable_count: number;
  agreement_pct: number | null;
}

export interface SessionClassificationQualityPayload {
  as_of_date: string;
  months: number;
  start_date: string;
  end_date: string;
  total_running_activity_count: number;
  reviewed_activity_count: number;
  unreviewed_activity_count: number;
  invalid_review_count: number;
  review_coverage_pct: number | null;
  confirmed_count: number;
  corrected_count: number;
  known_prediction_count: number;
  unknown_prediction_count: number;
  missing_prediction_count: number;
  matched_count: number;
  mismatched_count: number;
  agreement_pct: number | null;
  end_to_end_agreement_pct: number | null;
  agreement_label?: string;
  per_session_type: SessionClassificationTypeQuality[];
  confusion_matrix: {
    manual_session_types: string[];
    predicted_session_types: string[];
    counts: Record<string, Record<string, number>>;
  };
  common_confusions: SessionClassificationConfusion[];
  unknown_predictions: SessionClassificationConfusion[];
  confidence_bins: SessionClassificationConfidenceBin[];
  missing_confidence_count?: number;
  invalid_confidence_count?: number;
  classifier_versions: SessionClassificationVersionQuality[];
  missing_classifier_version_count?: number;
  missing_classifier_version_comparable_count?: number;
  missing_classifier_version_agreement_pct?: number | null;
  comparable_review_count: number;
  data_volume: SessionClassificationDataVolume;
  quality_flags: string[];
  method?: string;
  limitations?: string;
}

export type SpeedResponseStatus = "VALID" | "INSUFFICIENT_DATA" | string;

export interface SpeedResponseCorrelation {
  status: SpeedResponseStatus;
  spearman_rho: number | null;
  quality_reasons: string[];
  leave_one_out_min_rho: number | null;
  leave_one_out_max_rho: number | null;
  direction_stable: boolean | null;
  minimum_blocks?: number;
  valid_block_count?: number;
  excluded_block_count?: number;
}

export interface SpeedResponseAssociation {
  status: SpeedResponseStatus;
  spearman_rho: number | null;
  quality_reasons: string[];
  high_load_confounding_risk?: boolean;
  confounding_risk?: boolean;
  association_risk?: boolean;
  flag?: string;
  heuristic_threshold?: number;
  note?: string;
}

export interface SpeedResponseBlock {
  block_index?: number;
  start_date: string;
  end_date: string;
  reference_start?: string;
  reference_end?: string;
  load_start?: string;
  load_end?: string;
  follow_start?: string;
  follow_end?: string;
  average_weekly_tss?: number | null;
  threshold_session_count?: number | null;
  vo2_session_count?: number | null;
  easy_session_minutes_per_week?: number | null;
  long_aerobic_minutes?: number | null;
  near_lt2_minutes_per_week?: number | null;
  high_intensity_work_minutes_per_week?: number | null;
  high_intensity_work_valid?: boolean;
  hr_coverage_pct?: number | null;
  threshold_time_valid?: boolean;
  threshold_time_exclusion_reasons?: string[];
  speed_before_kmh?: number | null;
  speed_after_kmh?: number | null;
  speed_change_kmh?: number | null;
  speed_change_pct?: number | null;
  pace_before_seconds_per_km?: number | null;
  pace_after_seconds_per_km?: number | null;
  pace_change_seconds_per_km?: number | null;
  quality?: string | null;
  quality_reasons?: string[];
  exclusion_reasons?: string[];
  threshold_exclusion_reasons?: string[];
  vo2_exclusion_reasons?: string[];
  easy_volume_exclusion_reasons?: string[];
  valid?: boolean;
  threshold_valid?: boolean;
  vo2_valid?: boolean;
  easy_volume_valid?: boolean;
}

export interface ManualSessionReviewSummary {
  use_manual_session_reviews?: boolean;
  reviewed_activity_count: number;
  confirmed_activity_count: number;
  corrected_activity_count: number;
  classification_changed_count: number;
  manual_review_coverage_pct: number | null;
  manual_classified_without_thresholds_count: number;
  classification_transitions?: Record<string, number>;
  transition_note?: string;
}

export interface IntervalSourceSummary {
  evaluated_activity_count: number;
  lap_structure_selected_count?: number;
  fit_fallback_attempted_count: number;
  fit_fallback_used_count: number;
  fit_unavailable_count: number;
  fit_quality_rejected_count: number;
  fit_processing_error_count: number;
  no_usable_structure_count?: number;
}

export type LoadDoseGroupId = "LOWER_LOAD" | "MIDDLE_LOAD" | "HIGHER_LOAD";

export interface LoadDoseResponseGroup {
  group_id: LoadDoseGroupId;
  block_count: number;
  min_weekly_tss: number;
  max_weekly_tss: number;
  median_weekly_tss: number;
  median_speed_change_pct: number;
  mean_speed_change_pct: number;
  q1_speed_change_pct: number;
  q3_speed_change_pct: number;
  min_speed_change_pct: number;
  max_speed_change_pct: number;
  improved_block_count: number;
  unchanged_block_count: number;
  declined_block_count: number;
  improvement_rate_pct: number;
  block_ids: string[];
  leave_one_out_median_min_pct: number | null;
  leave_one_out_median_max_pct: number | null;
  median_direction_stable: boolean | null;
}

export type LoadMarginalPattern =
  | "CONTINUED_POSITIVE_ASSOCIATION"
  | "POSSIBLE_DIMINISHING_RETURNS"
  | "POSSIBLE_PLATEAU"
  | "POSSIBLE_REVERSAL"
  | "NO_CLEAR_PATTERN"
  | "INSUFFICIENT_DATA";

export type LoadMarginalStability = "STABLE" | "MODERATE" | "UNSTABLE" | "INSUFFICIENT_DATA";

export interface LoadMarginalSensitivity {
  leave_one_out_total_count: number;
  leave_one_out_valid_count: number;
  leave_one_out_invalid_count: number;
  same_pattern_count: number;
  same_pattern_pct: number | null;
  lower_slope_min: number | null;
  lower_slope_max: number | null;
  higher_slope_min: number | null;
  higher_slope_max: number | null;
  pattern_stability: LoadMarginalStability;
}

export interface LoadMarginalResponsePayload {
  status: SpeedResponseStatus;
  lower_to_middle_tss_delta: number | null;
  middle_to_higher_tss_delta: number | null;
  lower_to_middle_pp_per_100_tss: number | null;
  middle_to_higher_pp_per_100_tss: number | null;
  slope_change_pp_per_100_tss: number | null;
  observed_pattern: LoadMarginalPattern;
  pattern_stability: LoadMarginalStability;
  interpretation_available: boolean;
  sensitivity: LoadMarginalSensitivity;
  quality_flags: string[];
  quality_reasons: string[];
  limitations: string;
}

export interface LoadDoseResponsePayload {
  status: SpeedResponseStatus;
  method: string;
  valid_block_count: number;
  minimum_block_count: number;
  minimum_group_size: number;
  groups: LoadDoseResponseGroup[];
  comparisons: {
    middle_minus_lower_pp: number | null;
    higher_minus_middle_pp: number | null;
    higher_minus_lower_pp: number | null;
  };
  quality_reasons: string[];
  quality_flags: string[];
  limitations: string;
  marginal_response?: LoadMarginalResponsePayload | null;
}

export type IndividualLoadRangeStatus =
  | "REPEATED_POSITIVE_HISTORY"
  | "NO_CLEAR_REPEATED_POSITIVE_HISTORY"
  | "INSUFFICIENT_DATA";

export interface IndividualLoadRangeHalfSummary {
  block_count: number;
  first_load_date: string | null;
  last_load_date: string | null;
  median_speed_change_pct: number | null;
  improved_block_count: number;
  unchanged_block_count: number;
  declined_block_count: number;
}

export interface IndividualLoadRangeGroup {
  group_id: LoadDoseGroupId;
  status: IndividualLoadRangeStatus;
  block_count: number;
  min_weekly_tss: number | null;
  max_weekly_tss: number | null;
  median_weekly_tss: number | null;
  median_speed_change_pct: number | null;
  improved_block_count: number;
  leave_one_out_median_min_pct: number | null;
  early_period_summary: IndividualLoadRangeHalfSummary;
  late_period_summary: IndividualLoadRangeHalfSummary;
  quality_reasons: string[];
  block_ids?: string[];
}

export interface IndividualLoadRangesPayload {
  status: SpeedResponseStatus;
  valid_block_count: number;
  analysis_period: {
    start: string;
    end: string;
  };
  split_date: string;
  qualified_range_count: number;
  groups: IndividualLoadRangeGroup[];
  qualified_range_ids: string[];
  quality_reasons: string[];
  quality_flags: string[];
  method: string;
  limitations: string;
  parameters?: Record<string, unknown>;
}

export interface LoadSpeedResponsePayload {
  as_of_date: string;
  target_hr_bpm: number;
  months: number;
  start_date: string;
  end_date: string;
  possible_block_count: number;
  valid_block_count: number;
  excluded_block_count: number;
  exclusion_counts?: Record<string, number>;
  quality: SpeedResponseStatus;
  quality_reasons: string[];
  correlation: SpeedResponseCorrelation;
  dose_response?: LoadDoseResponsePayload | null;
  individual_load_ranges?: IndividualLoadRangesPayload | null;
  blocks?: SpeedResponseBlock[];
  method?: string;
  limitations?: string;
}

export interface ClassifiedSpeedResponsePayload extends Omit<LoadSpeedResponsePayload, "dose_response"> {
  status: SpeedResponseStatus;
  manual_session_review_summary?: ManualSessionReviewSummary;
  interval_source_summary?: IntervalSourceSummary;
}

export type ThresholdDoseGroupId =
  | "ZERO"
  | "ONE_TO_TWO"
  | "THREE_TO_FOUR"
  | "FIVE_TO_SIX"
  | "SEVEN_TO_EIGHT"
  | "NINE_OR_MORE";

export type ThresholdDoseStatus = "INSUFFICIENT_DATA" | "DESCRIPTIVE_ONLY" | "COMPARABLE_GROUPS";

export type ThresholdDoseDataQuality =
  | "NO_DATA"
  | "SINGLE_OBSERVATION"
  | "VERY_LIMITED"
  | "LIMITED"
  | "MORE_OBSERVATIONS";

export interface ThresholdDoseResponseGroup {
  group_id: ThresholdDoseGroupId;
  min_session_count: number;
  max_session_count: number | null;
  block_count: number;
  median_threshold_session_count: number | null;
  median_threshold_sessions_per_week: number | null;
  median_weekly_tss: number | null;
  median_speed_change_pct: number | null;
  mean_speed_change_pct: number | null;
  q1_speed_change_pct: number | null;
  q3_speed_change_pct: number | null;
  min_speed_change_pct: number | null;
  max_speed_change_pct: number | null;
  improved_block_count: number;
  unchanged_block_count: number;
  declined_block_count: number;
  improvement_rate_pct: number | null;
  median_classification_coverage_pct: number | null;
  fully_classified_block_count: number;
  partially_classified_block_count: number;
  unknown_running_activity_count: number;
  block_ids: string[];
  data_quality: ThresholdDoseDataQuality;
  quality_flags: string[];
  leave_one_out_median_min_pct: number | null;
  leave_one_out_median_max_pct: number | null;
  median_direction_stable: boolean | null;
}

export interface ThresholdDoseComparison {
  from_group: ThresholdDoseGroupId;
  to_group: ThresholdDoseGroupId;
  median_session_count_difference: number | null;
  median_speed_change_difference_pp: number | null;
  median_weekly_tss_difference: number | null;
  comparison_available: boolean;
  quality_flags: string[];
}

export interface ThresholdDoseResponsePayload {
  status: ThresholdDoseStatus;
  method: string;
  exposure_unit: string;
  valid_block_count: number;
  minimum_comparison_group_size: number;
  populated_group_count: number;
  comparable_group_count: number;
  groups: ThresholdDoseResponseGroup[];
  comparisons: ThresholdDoseComparison[];
  quality_flags: string[];
  quality_reasons: string[];
  limitations: string;
}

export type IndividualFrequencyGroupStatus =
  | "REPEATED_POSITIVE_HISTORY"
  | "NO_CLEAR_REPEATED_POSITIVE_HISTORY"
  | "INSUFFICIENT_DATA";

export interface IndividualFrequencyHalfSummary {
  block_count: number;
  observed_min_session_count: number | null;
  observed_max_session_count: number | null;
  median_session_count: number | null;
  median_weekly_tss: number | null;
  median_speed_change_pct: number | null;
  improved_block_count: number;
  unchanged_block_count: number;
  declined_block_count: number;
  first_load_date: string | null;
  last_load_date: string | null;
  median_threshold_session_count?: number | null;
}

export interface IndividualFrequencyGroup {
  group_id: string;
  status: IndividualFrequencyGroupStatus;
  original_block_count: number;
  qualified_input_block_count: number;
  observed_min_session_count: number | null;
  observed_max_session_count: number | null;
  median_session_count: number | null;
  median_sessions_per_week: number | null;
  median_weekly_tss: number | null;
  median_speed_change_pct: number | null;
  leave_one_out_median_min_pct: number | null;
  early_period_summary: IndividualFrequencyHalfSummary;
  late_period_summary: IndividualFrequencyHalfSummary;
  quality_reasons: string[];
  quality_flags: string[];
  median_threshold_session_count?: number | null;
  block_ids?: string[];
}

export interface IndividualFrequencyRangesPayload {
  status: SpeedResponseStatus;
  exposure_unit: string;
  analysis_period: {
    start: string;
    end: string;
  };
  split_date: string;
  valid_block_count: number;
  fully_classified_block_count: number;
  excluded_block_count: number;
  exclusion_counts: Record<string, number>;
  groups: IndividualFrequencyGroup[];
  qualified_range_ids: string[];
  qualified_range_count: number;
  quality_reasons: string[];
  quality_flags: string[];
  method: string;
  limitations: string;
  parameters?: Record<string, unknown>;
}

export interface ThresholdSpeedResponsePayload extends ClassifiedSpeedResponsePayload {
  load_confounding: SpeedResponseAssociation;
  dose_response?: ThresholdDoseResponsePayload | null;
  individual_frequency_ranges?: IndividualFrequencyRangesPayload | null;
}

export type Vo2DoseGroupId = "ZERO" | "ONE_TO_TWO" | "THREE_TO_FOUR" | "FIVE_OR_MORE";

export interface Vo2DoseResponseGroup {
  group_id: Vo2DoseGroupId;
  min_session_count: number;
  max_session_count: number | null;
  block_count: number;
  median_vo2_session_count: number | null;
  median_vo2_sessions_per_week: number | null;
  median_threshold_session_count: number | null;
  median_weekly_tss: number | null;
  median_speed_change_pct: number | null;
  mean_speed_change_pct: number | null;
  q1_speed_change_pct: number | null;
  q3_speed_change_pct: number | null;
  min_speed_change_pct: number | null;
  max_speed_change_pct: number | null;
  improved_block_count: number;
  unchanged_block_count: number;
  declined_block_count: number;
  improvement_rate_pct: number | null;
  median_classification_coverage_pct: number | null;
  fully_classified_block_count: number;
  partially_classified_block_count: number;
  unknown_running_activity_count: number;
  block_ids: string[];
  data_quality: ThresholdDoseDataQuality;
  quality_flags: string[];
  leave_one_out_median_min_pct: number | null;
  leave_one_out_median_max_pct: number | null;
  median_direction_stable: boolean | null;
}

export interface Vo2DoseComparison {
  from_group: Vo2DoseGroupId;
  to_group: Vo2DoseGroupId;
  median_vo2_session_count_difference: number | null;
  median_threshold_session_count_difference: number | null;
  median_speed_change_difference_pp: number | null;
  median_weekly_tss_difference: number | null;
  comparison_available: boolean;
  quality_flags: string[];
}

export interface Vo2DoseResponsePayload {
  status: ThresholdDoseStatus;
  method: string;
  exposure_unit: string;
  valid_block_count: number;
  minimum_comparison_group_size: number;
  populated_group_count: number;
  comparable_group_count: number;
  groups: Vo2DoseResponseGroup[];
  comparisons: Vo2DoseComparison[];
  quality_flags: string[];
  quality_reasons: string[];
  limitations: string;
}

export type Vo2WorkDurationDoseGroupId =
  | "ZERO"
  | "OVER_0_TO_UNDER_10"
  | "FROM_10_TO_UNDER_20"
  | "FROM_20_TO_UNDER_30"
  | "FROM_30";

export interface Vo2WorkDurationDoseGroup {
  group_id: Vo2WorkDurationDoseGroupId;
  block_count: number;
  median_work_minutes_per_week: number | null;
  median_vo2_session_count: number | null;
  median_threshold_session_count: number | null;
  median_weekly_tss: number | null;
  median_speed_change_pct: number | null;
  q1_speed_change_pct: number | null;
  q3_speed_change_pct: number | null;
  improved_block_count: number;
  improvement_rate_pct: number | null;
  data_quality: ThresholdDoseDataQuality;
  block_ids: string[];
}

export interface Vo2WorkDurationDoseResponse {
  status: "INSUFFICIENT_DATA" | "DESCRIPTIVE_ONLY";
  groups: Vo2WorkDurationDoseGroup[];
  group_count_with_data: number;
  limitations: string;
}

export interface Vo2WorkDurationCoverage {
  vo2_session_count: number;
  vo2_sessions_with_complete_work_duration: number;
  vo2_sessions_with_partial_work_duration: number;
  vo2_sessions_without_work_duration: number;
  vo2_sessions_without_intensity_evidence: number;
  work_duration_session_coverage_pct: number | null;
  blocks_excluded_for_missing_work_duration: number;
}

export interface Vo2MatchedBlockComparison {
  common_block_count: number;
  common_block_ids: string[];
  frequency_speed_correlation: SpeedResponseCorrelation;
  work_time_speed_correlation: SpeedResponseCorrelation;
  frequency_work_time_correlation: SpeedResponseCorrelation;
  note?: string;
}

export interface Vo2WorkDurationResponse {
  status: SpeedResponseStatus;
  valid_block_count: number;
  excluded_block_count: number;
  work_duration_coverage: Vo2WorkDurationCoverage;
  correlation: SpeedResponseCorrelation;
  matched_block_comparison: Vo2MatchedBlockComparison;
  load_confounding: SpeedResponseAssociation;
  threshold_confounding: SpeedResponseAssociation;
  dose_response: Vo2WorkDurationDoseResponse;
  quality_flags: string[];
  exclusion_counts: Record<string, number>;
  limitations: string;
}

export interface Vo2SpeedResponsePayload extends ClassifiedSpeedResponsePayload {
  load_confounding: SpeedResponseAssociation;
  threshold_confounding: SpeedResponseAssociation;
  dose_response?: Vo2DoseResponsePayload | null;
  individual_frequency_ranges?: IndividualFrequencyRangesPayload | null;
  work_duration_response?: Vo2WorkDurationResponse | null;
}

export type ThresholdTimeDoseGroupId =
  | "UNDER_15"
  | "FROM_15_TO_30"
  | "FROM_30_TO_45"
  | "FROM_45_TO_60"
  | "FROM_60";

export interface ThresholdTimeDoseResponseGroup {
  group_id: ThresholdTimeDoseGroupId;
  lower_bound_minutes: number;
  upper_bound_minutes: number | null;
  block_count: number;
  median_near_lt2_minutes_per_week: number | null;
  median_weekly_tss: number | null;
  median_speed_change_pct: number | null;
  q1_speed_change_pct: number | null;
  q3_speed_change_pct: number | null;
  improved_block_count: number;
  improvement_rate_pct: number | null;
  median_hr_coverage_pct: number | null;
  block_ids: string[];
  data_quality: ThresholdDoseDataQuality;
}

export interface ThresholdTimeDoseResponsePayload {
  status: "INSUFFICIENT_DATA" | "DESCRIPTIVE_ONLY";
  groups: ThresholdTimeDoseResponseGroup[];
  group_count_with_data: number;
  limitations: string;
}

export interface ThresholdTimeMonthlyCoverage {
  month: string;
  running_activity_count: number;
  fit_available_count: number;
  historical_lt2_available_count: number;
  usable_measurement_count: number;
  fit_coverage_pct: number | null;
  historical_lt2_coverage_pct: number | null;
  usable_measurement_coverage_pct: number | null;
  technical_error_count: number;
  partial_month?: boolean;
  scope?: string;
}

export interface ThresholdTimeCoverageMatrix {
  fit_and_valid_lt2: number;
  fit_without_valid_lt2: number;
  no_fit_with_valid_lt2: number;
  no_fit_without_valid_lt2: number;
  unresolved_fit_status: number;
}

export interface ThresholdTimeBlockDiagnostics {
  possible_block_count: number;
  base_valid_block_count: number;
  threshold_time_valid_block_count: number;
  excluded_by_base_quality_count: number;
  excluded_by_threshold_time_quality_count: number;
  blocks_with_technical_errors_count: number;
  block_exclusion_reason_counts: Record<string, number>;
}

export interface ThresholdTimeCoverageDiagnostics {
  total_running_activity_count: number;
  fit_available_count: number;
  fit_unavailable_count: number;
  fit_processing_error_count: number;
  valid_historical_lt2_count: number;
  missing_historical_lt2_count: number;
  valid_duration_count: number;
  usable_measurement_count: number;
  excluded_measurement_count: number;
  fit_coverage_pct: number | null;
  historical_lt2_coverage_pct: number | null;
  usable_measurement_coverage_pct: number | null;
  exclusion_reason_counts: Record<string, number>;
  technical_error_count: number;
  first_activity_date: string | null;
  last_activity_date: string | null;
  first_fit_activity_date: string | null;
  last_fit_activity_date: string | null;
  first_historical_lt2_date: string | null;
  last_historical_lt2_date: string | null;
  coverage_matrix: ThresholdTimeCoverageMatrix;
  coverage_matrix_total: number;
  monthly_coverage: ThresholdTimeMonthlyCoverage[];
  monthly_coverage_scope?: string;
  block_diagnostics: ThresholdTimeBlockDiagnostics;
  limitations: string[];
}

export interface IntensityDistributionBlock {
  low_intensity_seconds: number | null;
  moderate_intensity_seconds: number | null;
  high_intensity_seconds: number | null;
  valid_hr_seconds: number | null;
  low_intensity_pct: number | null;
  moderate_intensity_pct: number | null;
  high_intensity_pct: number | null;
  measured_activity_count: number;
  activity_coverage_pct: number | null;
  duration_coverage_pct: number | null;
  hr_coverage_pct: number | null;
  quality: string;
  quality_reasons: string[];
  valid: boolean;
  exclusion_reasons: string[];
}

export interface IntensityPatternGroup {
  pattern: string;
  block_count: number;
  median_low_intensity_pct: number | null;
  median_moderate_intensity_pct: number | null;
  median_high_intensity_pct: number | null;
  median_speed_change_pct: number | null;
  q1_speed_change_pct: number | null;
  q3_speed_change_pct: number | null;
  median_running_minutes_per_week: number | null;
  data_quality: string;
}

export interface IntensityPatternComparison {
  status: SpeedResponseStatus;
  polarized_block_count: number;
  pyramidal_block_count: number;
  minimum_valid_blocks: number;
  minimum_blocks_per_pattern: number;
  median_difference_percentage_points: number | null;
  quality_reasons: string[];
}

export interface IntensityPatternResponse {
  status: SpeedResponseStatus;
  valid_block_count: number;
  excluded_block_count: number;
  groups: IntensityPatternGroup[];
  primary_comparison: IntensityPatternComparison;
  quality_reasons: string[];
  limitations: string;
  classification_parameters: Record<string, number | string | string[]>;
}

export interface IntensityDistributionResponse {
  status: SpeedResponseStatus;
  valid_block_count: number;
  excluded_block_count: number;
  exclusion_counts: Record<string, number>;
  median_low_intensity_pct: number | null;
  median_moderate_intensity_pct: number | null;
  median_high_intensity_pct: number | null;
  correlation: SpeedResponseCorrelation;
  quality_reasons: string[];
  limitations: string;
  method?: string;
}

export interface Lt1SensitivityScenario {
  scenario: string;
  lt1_shift_bpm: number;
  median_low_intensity_pct: number | null;
  polarized_block_count: number;
  pyramidal_block_count: number;
  valid_block_count: number;
}

export interface Lt1SensitivityResponse {
  status: string;
  scenarios: Lt1SensitivityScenario[];
  comparable_block_count: number;
  excluded_block_count: number;
  exclusion_counts: Record<string, number>;
  intensity_share_sensitivity: {
    median_low_intensity_pct_lower: number | null;
    median_low_intensity_pct_baseline: number | null;
    median_low_intensity_pct_higher: number | null;
    median_low_intensity_range_pp: number | null;
    maximum_low_intensity_range_pp: number | null;
  };
  pattern_stability: {
    unchanged_pattern_count: number;
    changed_pattern_count: number;
    pattern_stability_pct: number | null;
    pattern_transition_counts: Record<string, number>;
    status: string;
  };
  comparison_sensitivity: {
    comparison_available_all_scenarios: boolean;
    baseline_difference_pp: number | null;
    lower_lt1_difference_pp: number | null;
    higher_lt1_difference_pp: number | null;
    direction_consistent: boolean | null;
    direction_reversal: boolean | null;
  };
  quality_reasons: string[];
  limitations: string;
  parameters: Record<string, number | boolean>;
}

export interface ThresholdTimeResponsePayload extends Omit<LoadSpeedResponsePayload, "dose_response"> {
  status: SpeedResponseStatus;
  running_activity_count: number;
  activities_with_fit_count: number;
  activities_with_historical_lt2_count: number;
  measurable_activity_count: number;
  fit_coverage_pct: number | null;
  historical_lt2_coverage_pct: number | null;
  hr_coverage_pct: number | null;
  median_near_lt2_minutes_per_week: number | null;
  load_confounding: SpeedResponseAssociation;
  dose_response: ThresholdTimeDoseResponsePayload;
  coverage_diagnostics?: ThresholdTimeCoverageDiagnostics;
  intensity_distribution_response?: IntensityDistributionResponse;
  intensity_pattern_response?: IntensityPatternResponse;
  lt1_sensitivity?: Lt1SensitivityResponse;
  calculation_seconds?: number;
}

export interface SleepSpeedGroup {
  group: "SHORT" | "INTERMEDIATE" | "LONG" | string;
  activity_count: number;
  median_sleep_hours: number | null;
  median_speed_kmh: number | null;
  median_pace_seconds_per_km: number | null;
  q1_speed_kmh: number | null;
  q3_speed_kmh: number | null;
  median_actual_hr: number | null;
  median_temperature_c: number | null;
  temperature_coverage_pct: number | null;
  quality: string;
  temperature_quality?: string;
}

export interface SleepSpeedResponsePayload {
  status: string;
  target_hr_bpm: number;
  analysis_period: {
    as_of_date: string;
    months: number;
    start: string;
    end: string;
  };
  coverage: {
    eligible_activity_count: number;
    matched_sleep_count: number;
    valid_observation_count: number;
    sleep_coverage_pct: number | null;
    excluded_activity_count: number;
    exclusion_counts: Record<string, number>;
    first_observation_date: string | null;
    last_observation_date: string | null;
    median_sleep_hours: number | null;
    sleep_iqr_hours: number | null;
    coverage_denominator: string;
    coverage_definition: string;
  };
  correlation: {
    status: string;
    spearman_rho: number | null;
    quality_reasons: string[];
    minimum_observations: number;
    minimum_span_days: number;
    minimum_sleep_iqr_hours: number;
  };
  sleep_groups: SleepSpeedGroup[];
  quality_reasons: string[];
  limitations: string;
  method?: string;
  parameters: Record<string, number | boolean>;
  cumulative_sleep_response?: CumulativeSleepResponse;
  calculation_seconds: number;
}

export interface CumulativeSleepGroup {
  group: "BELOW_USUAL" | "NEAR_USUAL" | "ABOVE_USUAL" | string;
  activity_count: number;
  median_sleep_deviation_3d_hours: number | null;
  median_actual_sleep_3d_hours: number | null;
  median_last_night_sleep_hours: number | null;
  median_baseline_sleep_hours: number | null;
  median_speed_kmh: number | null;
  median_pace_seconds_per_km: number | null;
  q1_speed_kmh: number | null;
  q3_speed_kmh: number | null;
  median_actual_hr: number | null;
  median_temperature_c: number | null;
  quality: string;
}

export interface CumulativeSleepResponse {
  status: string;
  coverage: {
    eligible_activity_count: number;
    matched_last_night_count: number;
    complete_three_night_count: number;
    valid_baseline_count: number;
    valid_observation_count: number;
    three_night_coverage_pct: number | null;
    analysis_coverage_pct: number | null;
    excluded_activity_count: number;
    exclusion_counts: Record<string, number>;
    first_observation_date: string | null;
    last_observation_date: string | null;
    deviation_iqr_hours: number | null;
    median_baseline_valid_nights: number | null;
    three_night_coverage_denominator: string;
    analysis_coverage_denominator: string;
    coverage_definition: string;
  };
  baseline_method: {
    description: string;
    window_days: number;
    start_offset_days: number;
    end_offset_days: number;
    minimum_valid_nights: number;
    excludes_current_three_nights: boolean;
    uses_future_nights: boolean;
  };
  correlation: {
    status: string;
    spearman_rho: number | null;
    quality_reasons: string[];
    minimum_observations: number;
    minimum_span_days: number;
    minimum_deviation_iqr_hours: number;
    overlapping_windows: boolean;
  };
  sleep_groups: CumulativeSleepGroup[];
  quality_reasons: string[];
  limitations: string;
  method?: string;
  parameters: Record<string, number | boolean>;
}

export interface HrvSpeedGroup {
  group: "BELOW_BASELINE" | "NEAR_BASELINE" | "ABOVE_BASELINE" | string;
  activity_count: number;
  median_hrv_ms: number | null;
  median_baseline_hrv_ms: number | null;
  median_hrv_deviation_pct: number | null;
  median_speed_kmh: number | null;
  median_pace_seconds_per_km: number | null;
  q1_speed_kmh: number | null;
  q3_speed_kmh: number | null;
  median_actual_hr: number | null;
  median_temperature_c: number | null;
  median_sleep_hours: number | null;
  quality: string;
}

export interface HrvSpeedResponsePayload {
  status: string;
  target_hr_bpm: number;
  analysis_period: {
    as_of_date: string;
    months: number;
    start: string;
    end: string;
  };
  coverage: {
    eligible_activity_count: number;
    matched_hrv_count: number;
    valid_baseline_count: number;
    valid_observation_count: number;
    hrv_coverage_pct: number | null;
    baseline_coverage_pct: number | null;
    excluded_activity_count: number;
    exclusion_counts: Record<string, number>;
    first_observation_date: string | null;
    last_observation_date: string | null;
  };
  baseline_method: {
    description: string;
    window_days: number;
    minimum_valid_nights: number;
    excludes_current_night: boolean;
    uses_garmin_baseline: boolean;
  };
  correlation: {
    status: string;
    spearman_rho: number | null;
    quality_reasons: string[];
    minimum_observations: number;
    minimum_span_days: number;
    minimum_deviation_iqr_pct: number;
  };
  hrv_groups: HrvSpeedGroup[];
  quality_reasons: string[];
  limitations: string;
  method?: string;
  parameters: Record<string, number | boolean>;
  calculation_seconds: number;
}

export interface RestingHrSpeedGroup {
  group: "BELOW_BASELINE" | "NEAR_BASELINE" | "ABOVE_BASELINE" | string;
  activity_count: number;
  median_resting_hr_bpm: number | null;
  median_baseline_hr_bpm: number | null;
  median_deviation_bpm: number | null;
  median_speed_kmh: number | null;
  median_pace_seconds_per_km: number | null;
  q1_speed_kmh: number | null;
  q3_speed_kmh: number | null;
  median_actual_hr: number | null;
  median_temperature_c: number | null;
  temperature_coverage_pct: number | null;
  quality: string;
}

export interface RestingHrSpeedResponsePayload {
  status: string;
  target_hr_bpm: number;
  analysis_period: {
    as_of_date: string;
    months: number;
    start: string;
    end: string;
  };
  coverage: {
    eligible_activity_count: number;
    eligible_day_count: number;
    matched_resting_hr_count: number;
    valid_baseline_count: number;
    valid_observation_count: number;
    resting_hr_coverage_pct: number | null;
    analysis_coverage_pct: number | null;
    excluded_activity_count: number;
    exclusion_counts: Record<string, number>;
    first_observation_date: string | null;
    last_observation_date: string | null;
  };
  baseline_method: {
    description: string;
    window_days: number;
    minimum_valid_days: number;
    excludes_exposure_day: boolean;
    uses_seven_day_average: boolean;
  };
  correlation: {
    status: string;
    spearman_rho: number | null;
    quality_reasons: string[];
    minimum_observations: number;
    minimum_span_days: number;
    minimum_deviation_iqr_bpm: number;
  };
  resting_hr_groups: RestingHrSpeedGroup[];
  quality_reasons: string[];
  limitations: string;
  method?: string;
  parameters: Record<string, number | boolean>;
  calculation_seconds: number;
}

export interface QualitySessionSpacingGroup {
  group: "SHORT" | "AROUND_48H" | "AROUND_72H" | "AROUND_96H" | "LONG" | string;
  session_pair_count: number;
  median_interval_hours: number | null;
  median_speed_kmh: number | null;
  median_pace_seconds_per_km: number | null;
  q1_speed_kmh: number | null;
  q3_speed_kmh: number | null;
  median_actual_hr: number | null;
  median_temperature_c: number | null;
  median_intervening_running_minutes: number | null;
  previous_session_type_counts: Record<string, number>;
  current_session_type_counts: Record<string, number>;
  quality: string;
}

export interface QualitySessionSpacingPayload {
  status: string;
  target_hr_bpm: number;
  analysis_period: {
    as_of_date: string;
    months: number;
    start: string;
    end: string;
    lookback_start?: string;
  };
  coverage: {
    quality_session_count: number;
    candidate_pair_count: number;
    valid_interval_count: number;
    valid_speed_observation_count: number;
    valid_pair_count: number;
    excluded_pair_count: number;
    pair_coverage_pct: number | null;
    exclusion_counts: Record<string, number>;
    first_observation_date: string | null;
    last_observation_date: string | null;
  };
  interval_groups: QualitySessionSpacingGroup[];
  correlation: {
    status: string;
    spearman_rho: number | null;
    quality_reasons: string[];
    minimum_pairs: number;
    minimum_span_days: number;
    minimum_interval_iqr_hours: number;
  };
  quality_reasons: string[];
  limitations: string;
  method?: string;
  parameters: Record<string, number | boolean | string>;
  calculation_seconds: number;
}

export interface RecoveryCoverageMetric {
  name: string;
  numerator: number | null;
  denominator: number | null;
  denominator_unit: string;
  percentage: number | null;
}

export interface RecoveryAnalysisCoverageRow {
  analysis_id: string;
  status: string;
  observation_unit: string;
  analysis_period: {
    as_of_date: string;
    months: number;
    start: string;
    end: string;
  };
  valid_observation_count: number | null;
  source_coverage: RecoveryCoverageMetric | null;
  coverage_metrics: RecoveryCoverageMetric[];
  coverage: Record<string, number | string | null | Record<string, number>>;
  correlation_status: string;
  spearman_rho: number | null;
  correlation_quality_reasons: string[];
  quality_reasons: string[];
  limitations: string | null;
  exclusion_counts: Record<string, number>;
  bottlenecks: Array<{ reason: string; count: number; stage: string }>;
  minimum_requirements: Record<string, number | null>;
  group_counts: Record<string, number>;
  first_observation_date: string | null;
  last_observation_date: string | null;
  primary_reason: string | null;
  error_message: string | null;
}

export interface RecoveryAnalysisCoveragePayload {
  status: string;
  as_of_date: string;
  target_hr_bpm: number;
  classification_basis: {
    use_fit_interval_fallback: boolean;
    use_manual_session_reviews: boolean;
  };
  analysis_count: number;
  analyses: RecoveryAnalysisCoverageRow[];
  status_counts: Record<string, number>;
  segment_load_count: number;
  sleep_calculation_count: number;
  limitations: string;
  calculation_seconds: number;
}

export interface TrainingResponseEvidenceGroup {
  group_id: string | null;
  block_count: number;
  early_block_count?: number | null;
  late_block_count?: number | null;
  early_median_speed_change_pct?: number | null;
  late_median_speed_change_pct?: number | null;
  observed_min_weekly_tss?: number | null;
  observed_max_weekly_tss?: number | null;
  observed_min_session_count?: number | null;
  observed_max_session_count?: number | null;
}

export interface TrainingResponseEvidenceAnalysis {
  analysis_id: string;
  status: string;
  original_status: string | null;
  possible_block_count: number | null;
  valid_block_count: number | null;
  consistency_block_count: number | null;
  qualified_group_count: number | null;
  qualified_groups: TrainingResponseEvidenceGroup[];
  quality_flags: string[];
  quality_reasons: string[];
  limitations: string | null;
  block_ids: string[] | null;
  provenance_complete: boolean;
  exclusion_counts?: Record<string, number>;
}

export interface TrainingResponseEvidenceOverlap {
  known: boolean;
  reason: string | null;
  membership_sum: number | null;
  unique_block_count: number | null;
  unique_counts: Record<string, number | null>;
  pairwise_shared_counts: Record<string, number> | null;
  shared_by_all_three: number | null;
  blocks_in_exactly_one: number | null;
  blocks_in_exactly_two: number | null;
  blocks_in_exactly_three: number | null;
}

export interface TrainingResponseEvidencePayload {
  status: string;
  analysis_context: {
    as_of_date: string;
    target_hr_bpm: number;
    months: number;
    start_date: string | null;
    end_date: string | null;
    reference_days: number;
    load_days: number;
    follow_up_days: number;
    threshold_classification_basis: {
      use_fit_interval_fallback: boolean;
      use_manual_session_reviews: boolean;
    };
    vo2_classification_basis: {
      use_fit_interval_fallback: boolean;
      use_manual_session_reviews: boolean;
    };
  };
  analyses: TrainingResponseEvidenceAnalysis[];
  evidence_overlap: TrainingResponseEvidenceOverlap;
  observed_co_occurrences: Array<{
    block_count: number;
    observed_together: Record<string, string[]>;
  }> | null;
  quality_reasons: string[];
  quality_flags: string[];
  limitations: string;
  recovery_context: {
    status: string;
    note: string;
  };
  calculation_seconds: number;
  load_counts?: {
    segment_load_count: number;
    daily_load_count: number;
    classification_count: number;
    garmin_call_count: number;
  };
}

export interface EasyVolumeSpeedResponsePayload extends ClassifiedSpeedResponsePayload {
  long_aerobic_correlation: SpeedResponseCorrelation;
  associations: {
    average_weekly_tss: SpeedResponseAssociation;
    total_running_minutes: SpeedResponseAssociation;
    threshold_session_count: SpeedResponseAssociation;
    vo2_session_count: SpeedResponseAssociation;
  };
}
