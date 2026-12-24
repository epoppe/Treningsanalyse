"use client";

import { InfoTooltip } from "@/components/ui/InfoTooltip";

const LABELS: Record<string, string> = {
  hoy: "Høy",
  middels: "Middels",
  lav: "Lav",
  mangler: "Mangler",
};

export function RouteQualityBadge({ quality }: { quality?: string | null }) {
  const label = quality ? LABELS[quality] || quality : "—";
  return (
    <span className="inline-flex items-center text-sm text-slate-700">
      GPS-kvalitet: {label}
      <InfoTooltip metric="route_gps_quality" label="GPS-kvalitet" />
    </span>
  );
}
