"use client";

import { useMemo, useState } from "react";
import type { AnalyticsMetric } from "@/types/analysis";
import { cn } from "@/lib/utils";
import { InfoTooltip } from "@/components/ui/InfoTooltip";

const GROUP_ORDER = [
  "Training",
  "Load",
  "Recovery",
  "Fitness",
  "Performance",
  "Advanced",
  "Other",
];

export function MetricPicker({
  metrics,
  selected,
  onToggle,
  max = 4,
}: {
  metrics: AnalyticsMetric[];
  selected: string[];
  onToggle: (key: string) => void;
  max?: number;
}) {
  const [q, setQ] = useState("");
  const [group, setGroup] = useState<string>("All");

  const groups = useMemo(() => {
    const set = new Set(metrics.map((m) => m.group || "Other"));
    return ["All", ...GROUP_ORDER.filter((g) => set.has(g)), ...Array.from(set).filter((g) => !GROUP_ORDER.includes(g))];
  }, [metrics]);

  const filtered = useMemo(() => {
    const query = q.trim().toLowerCase();
    return metrics.filter((m) => {
      if (!m.supports_trend && !m.selectable_y) return false;
      if (m.key.startsWith("stimulus.")) return false; // stimuli for relationships
      if (group !== "All" && (m.group || "Other") !== group) return false;
      if (!query) return true;
      return (
        m.key.toLowerCase().includes(query) ||
        (m.label || "").toLowerCase().includes(query) ||
        (m.explanation || "").toLowerCase().includes(query)
      );
    });
  }, [metrics, q, group]);

  const selectedMeta = metrics.filter((m) => selected.includes(m.key));

  return (
    <details className="rounded-lg border border-slate-200 bg-white px-3 py-2 shadow-sm">
      <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 text-sm font-semibold text-slate-900">
        <span>
          Metrikker
          <InfoTooltip metric="sample_count" />
        </span>
        <span className="text-[11px] font-normal text-slate-500">
          {selected.length}/{max} valgt
        </span>
      </summary>
      <div className="mt-2 space-y-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Søk metrikker…"
          className="w-full rounded-md border border-slate-200 px-2 py-1.5 text-xs"
          aria-label="Søk metrikker"
        />
        <div className="flex flex-wrap gap-1">
          {groups.map((g) => (
            <button
              key={g}
              type="button"
              onClick={() => setGroup(g)}
              className={cn(
                "rounded-md px-2 py-0.5 text-[10px] font-medium",
                group === g ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"
              )}
            >
              {g}
            </button>
          ))}
        </div>
        <ul className="grid gap-1 sm:grid-cols-2 lg:grid-cols-3">
          {filtered.map((m) => {
            const on = selected.includes(m.key);
            return (
              <li key={m.key}>
                <button
                  type="button"
                  onClick={() => {
                    if (!on && selected.length >= max) return;
                    onToggle(m.key);
                  }}
                  className={cn(
                    "flex w-full flex-col rounded-md px-2 py-1.5 text-left text-xs",
                    on ? "bg-slate-900 text-white" : "hover:bg-slate-50 text-slate-800"
                  )}
                >
                  <span className="font-medium">{m.label || m.key}</span>
                  <span className={cn("text-[10px]", on ? "text-slate-300" : "text-slate-500")}>
                    {m.key}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        {selectedMeta[0]?.explanation ? (
          <p className="border-t border-slate-100 pt-2 text-[11px] text-slate-600">
            <span className="font-medium">{selectedMeta[0].label}: </span>
            {selectedMeta[0].explanation}
          </p>
        ) : null}
      </div>
    </details>
  );
}
