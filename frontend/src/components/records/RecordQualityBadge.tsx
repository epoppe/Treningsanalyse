"use client";

import { InfoTooltip } from "@/components/ui/InfoTooltip";

const LABELS: Record<string, string> = {
  VERIFIED: "Verifisert",
  AUTO_ACCEPTED: "Automatisk godkjent",
  REVIEW_REQUIRED: "Til kontroll",
  INSUFFICIENT_DATA: "Utilstrekkelig data",
  REJECTED: "Avvist",
};

export function RecordQualityBadge({ status }: { status?: string | null }) {
  const label = LABELS[status || ""] || "Ukjent";
  return (
    <span className="inline-flex items-center gap-1 text-xs text-slate-700">
      {label}
      {status === "REVIEW_REQUIRED" ? <InfoTooltip metric="record_review" /> : null}
    </span>
  );
}
