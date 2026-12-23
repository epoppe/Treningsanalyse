/** Delte norske etiketter for bakgrunns-synkjobber (backend job_type / status). */
import type { ImportStatus } from '@/types/syncJob';

export const JOB_TYPE_LABELS: Record<string, string> = {
  activities_sync: 'Aktiviteter (+ FIT)',
  new_activities_sync: 'Nye og endrede aktiviteter',
  metrics_retry: 'Nytt beregningsforsøk',
  full_sync: 'Full synkronisering',
  health_sync: 'Helsedata',
  fit_download: 'FIT-nedlasting',
  training_effect_sync: 'Training Effect',
  hrv_sync: 'HRV til database',
  body_battery_sync: 'Body Battery',
  stress_detail_backfill: 'Detaljerte stressdata',
  garmin_history_backfill: 'Garmin-data og historisk dekning',
  calculations: 'Beregninger / cache',
};

export function jobTypeLabel(jobType?: string): string {
  if (!jobType) return 'Synk-jobb';
  return JOB_TYPE_LABELS[jobType] ?? jobType;
}

export function syncStatusLabel(status: string, outcome?: ImportStatus): string {
  if (outcome === 'PARTIAL_SUCCESS') {
    return status === 'failed' ? 'Delvis lagret – import avbrutt' : 'Fullført med mangler';
  }
  if (status === 'completed' && outcome === 'SUCCESS_EMPTY') return 'Ingen økter i perioden';
  switch (status) {
    case 'completed':
      return 'Fullført';
    case 'failed':
      return 'Feilet';
    case 'processing':
      return 'Behandler';
    case 'queued':
      return 'I kø';
    case 'not_found':
      return 'Ikke funnet';
    default:
      return status || 'Ukjent';
  }
}
