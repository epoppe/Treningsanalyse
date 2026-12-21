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
  intensity_distribution?: ThreeZoneIntensityDistribution | null;
}

export interface ThreeZoneThresholdInformation {
  lt1_hr_bpm: number | null;
  lt2_hr_bpm: number | null;
  lt1_source: string;
  lt2_source: string;
  lt1_is_estimated: boolean;
  lt2_observed_date: string | null;
  lt2_age_days: number | null;
  lt2_is_fallback: boolean;
  low_display_hr: string | null;
  moderate_display_hr: string | null;
  high_display_hr: string | null;
}

export interface ThreeZoneIntensityDistribution {
  status: ThresholdTimeStatus;
  model: string;
  algorithm_version: string;
  threshold_information: ThreeZoneThresholdInformation;
  low_intensity_seconds: number | null;
  moderate_intensity_seconds: number | null;
  high_intensity_seconds: number | null;
  low_intensity_pct: number | null;
  moderate_intensity_pct: number | null;
  high_intensity_pct: number | null;
  valid_hr_seconds: number | null;
  unknown_hr_seconds: number | null;
  data_gap_seconds: number | null;
  hr_coverage_pct: number | null;
  quality: ThresholdTimeQuality;
  quality_flags: string[];
  method: string;
  limitations: string;
}
