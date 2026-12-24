"use client";

import { InfoTooltip } from "@/components/ui/InfoTooltip";

const LABELS: Record<string, string> = {
  HIGH: "Høy",
  MEDIUM: "Middels",
  LOW: "Lav",
  INSUFFICIENT: "Utilstrekkelig",
};

export function SegmentQualityBadge({ quality }: { quality?: string | null }) {
  const label = quality ? LABELS[quality] || quality : "Ukjent";
  return (
    <span className="inline-flex items-center gap-1 text-sm text-slate-800">
      {label}
      <InfoTooltip metric="segment_timing" />
    </span>
  );
}
