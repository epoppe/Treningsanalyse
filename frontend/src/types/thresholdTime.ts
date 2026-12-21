export type ThresholdTimeStatus = "OK" | "INSUFFICIENT_DATA";

export type ThresholdTimeQuality = "GOOD" | "MODERATE" | "LOW" | "MISSING" | "UNCERTAIN";

export type ThresholdTimeCoverageBasis = "ACTIVITY_DURATION" | "TIMESERIES_SPAN" | "UNKNOWN";

export interface ThresholdTimePayload {
  activity_id: string;
  status: ThresholdTimeStatus;
  algorithm_version: string;
  method: string;
  method_text: string;
  limitations: string;
  activity_local_date: string | null;
  lt2_hr_bpm: number | null;
  lt2_observed_date: string | null;
  lt2_age_days: number | null;
  threshold_source: string | null;
  near_lt2_lower_hr_bpm: number | null;
  near_lt2_upper_hr_bpm: number | null;
  display_lower_hr_bpm: number | null;
  display_upper_hr_bpm: number | null;
  near_lt2_min_pct: number;
  near_lt2_max_pct: number;
  below_near_lt2_seconds: number | null;
  near_lt2_time_seconds: number | null;
  above_lt2_time_seconds: number | null;
  unknown_hr_seconds: number | null;
  valid_hr_seconds: number | null;
  near_lt2_share_pct: number | null;
  above_lt2_share_pct: number | null;
  activity_duration_seconds: number | null;
  elapsed_time_seconds: number | null;
  data_gap_seconds: number | null;
  hr_coverage_pct: number | null;
  coverage_basis: ThresholdTimeCoverageBasis;
  quality: ThresholdTimeQuality;
  quality_flags: string[];
}
