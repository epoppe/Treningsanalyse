const STATUS_LABELS: Record<string, string> = {
  AUTO_ACCEPTED: "Automatisk godkjent",
  VERIFIED: "Verifisert",
  REVIEW_REQUIRED: "Til kontroll",
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
  DIAGNOSTIC_ONLY: "Kun diagnostisk",
  REJECTED: "Avvist",
  AVAILABLE_VALID: "Tilgjengelig og gyldig",
  AVAILABLE_PARTIAL: "Delvis tilgjengelig",
  SOURCE_NOT_EXPOSED: "Kilden eksponerer ikke verdien",
  UNKNOWN: "Ukjent",
  PENDING: "Venter",
  RUNNING: "Pågår",
  COMPLETE: "Fullført",
  COMPLETE_WITH_ERRORS: "Fullført med feil",
  FAILED: "Feilet",
  CANCELLED: "Avbrutt",
  IDLE: "Inaktiv",
  critical: "Kritisk",
  major: "Vesentlig",
  minor: "Mindre",
  review: "Til manuell vurdering",
  info: "Kildebegrensning",
  LOCAL_RECOVERY: "Mulig lokal etterfylling",
  GARMIN_BACKFILL: "Garmin-etterfylling",
  MANUAL_REVIEW: "Manuell vurdering",
  SOURCE_LIMITATION: "Kildebegrensning",
  INSUFFICIENT_EVIDENCE: "Utilstrekkelig evidens",
};

const REASON_LABELS: Record<string, string> = {
  missing_hr: "Pulsdata mangler",
  missing_gps: "GPS-data mangler",
  missing_fit: "FIT-detaljer mangler",
  SOURCE_NOT_EXPOSED: "Kilden eksponerer ikke feltet",
  possible_cadence_lock: "Mulig kadenslåsing på pulssensor",
  birth_date_missing: "Fødselsdato mangler",
};

export function statusLabel(code?: string | null): string {
  if (!code) return "Ukjent";
  return STATUS_LABELS[code] || code.replace(/_/g, " ").toLowerCase();
}

export function reasonLabel(code?: string | null): string {
  if (!code) return "Ingen særskilt årsak";
  return REASON_LABELS[code] || statusLabel(code);
}

export const JOB_ACTIVE_STATUSES = new Set(["PENDING", "RUNNING"]);
export const JOB_TERMINAL_STATUSES = new Set([
  "COMPLETE",
  "COMPLETE_WITH_ERRORS",
  "FAILED",
  "CANCELLED",
  "IDLE",
]);
