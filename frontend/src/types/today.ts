/** Today cockpit API contracts. */

export type DecisionStatus = "recommend" | "abstain" | "insufficient_data" | string;

export interface WorkoutPrescription {
  workout_type?: string;
  title?: string;
  total_duration_min?: number;
  warmup?: { duration_min?: number; intensity?: string };
  main_set?: {
    repetitions?: number;
    work_duration_min?: number;
    recovery_duration_min?: number;
    recovery_type?: string;
    target_hr?: number | number[];
    target_pace?: number | number[];
    target_pace_sec_km?: number[] | null;
    pace_omitted_reason?: string;
    intensity_source?: string;
    target_rpe?: number | number[];
  };
  cooldown_min?: number;
  stimulus?: string;
  structure?: string;
  target_hr?: number | number[];
  target_pace?: number | number[];
  target_rpe?: number | number[];
  intensity_source?: string;
  pace_certainty?: string;
  limitations?: string[];
  intensity?: { source?: string; limitations?: string[] };
}

export interface DecisionReason {
  code?: string;
  impact?: number;
  evidence_strength?: number;
  doc?: string;
  factor?: string;
}

export interface DecisionExplanation {
  advice?: {
    assessment: string;
    supporting: string[];
    cautions: string[];
    limitations: string[];
    confidence_reduced: boolean;
    adjustment: string;
    since_yesterday: {
      previous_workout: string;
      previous_status: DecisionStatus | null;
      changed: boolean;
      changes: string[];
    } | null;
  };
  decision?: string;
  decision_status?: DecisionStatus;
  top_reasons?: DecisionReason[];
  reason_codes?: string[];
  guardrails?: string[];
  guardrails_triggered?: string[] | boolean;
  alternatives?: Array<Record<string, unknown>>;
  data_quality?: number;
  evidence_strength?: number;
  decision_confidence?: number;
  data_freshness?: Record<string, { status?: string; age_days?: number; freshness?: string }>;
  inputs?: Array<Record<string, unknown>>;
  note?: string;
}

export interface QualitySource {
  key: string;
  label: string;
  origin: "measured" | "imported" | "calculated" | "estimated";
  status: string;
  age_days?: number | null;
  last_success_at: string | null;
}

export interface DataQualityOverview {
  start: string;
  end: string;
  window_days: number;
  activity: {
    count: number;
    active_days: number;
    latest: string | null;
    confirmed_empty_days: number;
    unverified_dates: string[];
    with_hr: number;
    with_load: number;
  };
  sources: Array<QualitySource & {
    coverage: Record<7 | 28 | 90, { present: number | null; expected: number }>;
  }>;
  calculations: QualitySource[];
  retry: {
    pending: number;
    quarantined: number;
    missing_data: number;
    next_retry_at: string | null;
    snapshot_status: string | null;
    snapshot_next_retry_at: string | null;
  };
  latest_sync: {
    job_type: string;
    status: string;
    at: string | null;
    sync_status: string | null;
    error_category: string | null;
    message: string | null;
  } | null;
  derived: {
    status: string;
    skipped_count: number;
    timed_out_count: number;
    snapshot_incomplete: boolean;
  };
}

export interface AthleteStateDimension {
  key: string;
  label: string;
  value?: number | null;
  trend?: string | null;
  status?: string | null;
  summary?: Record<string, unknown>;
}

export interface AthleteStatePayload {
  readiness_label?: string;
  dimensions?: AthleteStateDimension[];
  durability?: AthleteStateDimension;
  aerobic_efficiency?: AthleteStateDimension;
  raw?: Record<string, unknown>;
}

export interface PlannedSession {
  day_offset?: number;
  date?: string;
  weekday?: number;
  type?: string;
  duration_min?: number | number[];
  purpose?: string;
}

export interface MorningHealthBasis {
  ready?: boolean;
  needs_sync?: boolean;
  missing?: string[];
  labels?: string[];
  sleep_score?: number | null;
  sleep_duration_hours?: number | null;
  hrv_rmssd?: number | null;
  hrv_baseline_low?: number | null;
  hrv_baseline_high?: number | null;
  body_battery?: number | null;
  body_battery_wake?: number | null;
  body_battery_latest?: number | null;
  body_battery_change?: number | null;
  resting_hr?: number | null;
}

export interface DayCheckPayload {
  check_date?: string | null;
  recorded_at?: string | null;
  surplus?: number | null;
  legs?: string | null;
  pain?: number | null;
  illness?: boolean | null;
  available_minutes?: number | null;
  source?: string;
}

export interface AdviceSignal {
  factor?: string;
  label?: string;
  value?: number | string | null;
  unit?: string | null;
  source?: string | null;
  role?: string | null;
  note?: string | null;
  measured_at?: string | null;
}

export interface TodayDashboardPayload {
  as_of?: string;
  coaching_status?: "READY" | "STALE" | "REFRESHING" | "MISSING" | "FAILED" | "TIMEOUT" | "QUEUED" | string;
  cache_status?: string;
  job_id?: string | null;
  last_successful_at?: string | null;
  data_version?: string;
  result_data_version?: string;
  result_as_of?: string;
  data_quality_overview?: DataQualityOverview;
  health_basis?: MorningHealthBasis;
  generated_at?: string;
  status?: string;
  persisted?: boolean;
  current_recommendation_id?: number | null;
  athlete_state?: AthleteStatePayload;
  recommendation?: {
    decision_status?: DecisionStatus;
    workout_type?: string;
    workout?: {
      type?: string;
      duration_min?: number | number[];
      target_hr?: number | number[];
      target_pace?: number | number[];
      rationale?: string;
    };
    prescription?: WorkoutPrescription | null;
    safe_alternatives?: Array<Record<string, unknown>>;
    confidence?: number;
    evidence_strength?: number;
    data_quality?: number;
    assessment_at?: string | null;
    advice_timing?: "before_training" | "after_training" | string | null;
    trained_today?: { any?: boolean; hard?: boolean } | null;
    day_check?: DayCheckPayload | null;
    signals?: AdviceSignal[];
    conditional_alternative?: { workout_type?: string | null; condition?: string | null } | null;
  };
  decision_explanation?: DecisionExplanation;
  why?: DecisionReason[];
  weekly_plan?: {
    plan_id?: number | null;
    version?: number;
    week_objective?: string;
    sessions?: PlannedSession[];
  };
  goal?: Record<string, unknown>;
  training_phase?: Record<string, unknown>;
  key_trends?: Array<{
    metric?: string;
    label?: string;
    direction?: string;
    relative_change_pct?: number | null;
    current?: number | null;
  }>;
  freshness?: Record<string, { status?: string; freshness?: string; note?: string | null } | unknown>;
  warnings?: string[];
  system_status?: string;
  plan_adaptation?: Record<string, unknown>;
  plan_stability?: string;
  evidence?: Record<string, unknown>;
}
