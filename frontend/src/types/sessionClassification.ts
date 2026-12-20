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
