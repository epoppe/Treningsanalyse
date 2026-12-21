export const SESSION_TYPE_LABELS: Record<string, string> = {
  recovery_run: "Restitusjonsløping",
  easy_aerobic: "Rolig løping",
  long_aerobic: "Langtur",
  steady: "Moderat løping",
  tempo: "Tempoløping",
  threshold: "Terskeltrening",
  vo2_intervals: "VO2-intervaller",
  anaerobic: "Anaerob trening",
  race: "Konkurranse",
  mixed: "Blandet økt",
};

export const SESSION_SOURCE_LABELS: Record<string, string> = {
  ACTIVITY_LAPS: "Rundedata",
  FIT_TIMESERIES: "FIT-tidsserie",
  NONE: "Ingen intervallkilde",
};

export interface IntervalWorkBout {
  work_bout_index: number;
  duration_seconds: number | null;
  average_hr_bpm: number | null;
  average_speed_mps: number | null;
  hr_relative_to_lt2_pct: number | null;
  hr_data_coverage_pct: number | null;
}

export interface IntervalWorkSummary {
  detected_work_repeats: number | null;
  valid_work_bout_count: number;
  valid_hr_work_bout_count: number;
  work_duration_seconds: number | null;
  partial_work_duration_seconds: number | null;
  work_duration_complete: boolean;
  work_duration_quality: string;
  work_duration_flags: string[];
  mean_work_bout_duration_seconds: number | null;
  shortest_work_bout_seconds: number | null;
  longest_work_bout_seconds: number | null;
  high_intensity_work_duration_seconds: number | null;
  valid_hr_work_duration_seconds: number | null;
  work_hr_coverage_pct: number | null;
  weighted_mean_work_hr_bpm: number | null;
  median_work_hr_bpm: number | null;
  median_work_hr_relative_to_lt2_pct: number | null;
  work_bouts_above_lt2: number | null;
  work_bouts_above_lt2_pct: number | null;
  interval_intensity_class: string | null;
  interval_intensity_quality: string | null;
  interval_intensity_flags: string[];
  interval_structure_quality: string | null;
  interval_structure_source: string | null;
  work_bouts: IntervalWorkBout[];
}

export interface SessionClassificationPayload {
  activity_id: string;
  automatic_session_type: string;
  automatic_confidence: number | null;
  classification_evidence: string[] | null;
  interval_structure_source: string | null;
  interval_structure_quality: string | null;
  interval_intensity_class: string | null;
  detected_work_repeats: number | null;
  classifier_version: string;
  historical_thresholds_available: boolean;
  interval_work_summary?: IntervalWorkSummary | null;
  manual_session_type: string | null;
  review_status: "UNREVIEWED" | "CONFIRMED" | "CORRECTED";
  reviewed_at: string | null;
  predicted_session_type_at_review: string | null;
  predicted_confidence_at_review: number | null;
  classifier_version_at_review: string | null;
  classification_source_at_review: string | null;
  effective_session_type: string | null;
  session_types: string[];
}
