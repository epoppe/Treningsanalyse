import { METRIC_EXPLANATIONS } from "@/content/metricExplanations";

export const SOURCE_STATUS_LABELS: Record<string, string> = {
  DATA_AVAILABLE: "Data tilgjengelig",
  PARTIAL_DATA: "Delvis tilgjengelig",
  NOT_VERIFIED: "Ikke verifisert",
  NO_DATA: "Ingen registrerte data",
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
  UNSUPPORTED: "Støttes ikke av datakilden",
  RATE_LIMITED: "Midlertidig begrensning hos Garmin",
  TEMPORARY_ERROR: "Midlertidig feil",
};

export const SOURCE_STATUS_TOOLTIP: Record<string, string> = {
  DATA_AVAILABLE: "status_data_available",
  PARTIAL_DATA: "status_partial_data",
  NOT_VERIFIED: "status_not_verified",
  NO_DATA: "status_no_data",
  INSUFFICIENT_DATA: "status_insufficient_data",
  UNSUPPORTED: "status_unsupported",
  RATE_LIMITED: "status_rate_limited",
  TEMPORARY_ERROR: "status_temporary_error",
};

export function sourceStatusLabel(status?: string | null): string {
  if (!status) return SOURCE_STATUS_LABELS.NOT_VERIFIED;
  return SOURCE_STATUS_LABELS[status] || "Ukjent status";
}

export function sourceStatusTone(status?: string | null): "ok" | "partial" | "unknown" | "error" {
  if (status === "DATA_AVAILABLE") return "ok";
  if (status === "PARTIAL_DATA") return "partial";
  if (status === "RATE_LIMITED" || status === "TEMPORARY_ERROR") return "error";
  return "unknown";
}

export function sourceStatusExplanationId(status?: string | null): string {
  if (!status) return "status_not_verified";
  return SOURCE_STATUS_TOOLTIP[status] || "coverage_source_status";
}

export function knownStatusExplanation(status?: string | null) {
  return METRIC_EXPLANATIONS[sourceStatusExplanationId(status)];
}
