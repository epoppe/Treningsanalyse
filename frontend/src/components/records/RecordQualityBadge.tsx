"use client";

import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { statusLabel } from "@/utils/statusLabels";

export function RecordQualityBadge({ status }: { status?: string | null }) {
  const label = statusLabel(status);
  return (
    <span className="inline-flex items-center gap-1 text-xs text-slate-700">
      {label}
      {status === "REVIEW_REQUIRED" ? <InfoTooltip metric="record_review" /> : null}
    </span>
  );
}
