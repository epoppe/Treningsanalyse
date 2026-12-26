"use client";

import { useMemo, useState } from "react";
import type { SegmentEffort } from "@/hooks/useActivitySegments";
import { formatDistance, formatDuration, formatPace } from "./segmentFormat";

interface Sample {
  t: number;
  distanceM?: number | null;
  measuredDistanceM?: number | null;
  heartRate?: number | null;
  cadence?: number | null;
  power?: number | null;
  altitude?: number | null;
  projectionUncertain?: boolean;
}

interface SeriesRow {
  effort: SegmentEffort;
  samples: Sample[];
}

function delta(value?: number | null, reference?: number | null): string {
  if (value == null || reference == null) return "–";
  const diff = value - reference;
  const sign = diff > 0 ? "+" : "";
  return `${sign}${diff.toFixed(1)}`;
}

export function SegmentComparison({ efforts, distanceM }: { efforts: SegmentEffort[]; distanceM: number }) {
  const [selected, setSelected] = useState<string[]>([]);
  const [result, setResult] = useState<{ series: SeriesRow[] } | null>(null);
  const comparable = efforts.filter((effort) => effort.equalLengthSeconds != null);

  const toggle = (effortId: string) => {
    setSelected((current) => {
      if (current.includes(effortId)) return current.filter((id) => id !== effortId);
      if (current.length >= 5) return current;
      return [...current, effortId];
    });
  };

  const compare = async () => {
    const response = await fetch(`/api/segments/compare?effortIds=${selected.join(",")}`);
    if (!response.ok) {
      setResult(null);
      return;
    }
    setResult(await response.json());
  };

  const rows = useMemo(() => result?.series || [], [result]);
  const reference = rows[0]?.effort;

  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold text-slate-900">Sammenlign passeringer</h2>
      <p className="text-sm text-slate-600">
        Sammenligningen bruker nøyaktig {formatDistance(distanceM)}. Bare passeringer som dekker hele lengden kan velges. Flere passeringer fra samme aktivitet kan velges.
      </p>
      <ul className="space-y-1 text-sm">
        {comparable.map((effort) => (
          <li key={effort.effortId}>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={selected.includes(effort.effortId)} onChange={() => toggle(effort.effortId)} />
              {effort.activityId} · passering {effort.passageNumber} · {formatDuration(effort.equalLengthSeconds)} · {formatDistance(distanceM)}
            </label>
          </li>
        ))}
      </ul>
      <button type="button" className="rounded-md border border-slate-300 px-3 py-1 text-sm" onClick={() => void compare()} disabled={selected.length === 0}>
        Sammenlign valgte
      </button>
      {rows.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-slate-600">
                <th className="py-2 pr-3">Passering</th>
                <th className="py-2 pr-3">Tid</th>
                <th className="py-2 pr-3">Tidsdifferanse</th>
                <th className="py-2 pr-3">Tempo</th>
                <th className="py-2 pr-3">Puls</th>
                <th className="py-2 pr-3">Kadens</th>
                <th className="py-2 pr-3">Effekt</th>
                <th className="py-2 pr-3">Høyde</th>
                <th className="py-2">Akkumulert tidsgevinst</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const last = row.samples[row.samples.length - 1];
                const uncertain = row.samples.some((sample) => sample.projectionUncertain);
                const gain = reference?.elapsedSeconds != null && row.effort.elapsedSeconds != null
                  ? reference.elapsedSeconds - row.effort.elapsedSeconds
                  : null;
                return (
                  <tr key={row.effort.effortId} className="border-b border-slate-100">
                    <td className="py-2 pr-3">
                      {row.effort.activityId} #{row.effort.passageNumber}
                      {uncertain ? <span className="ml-2 text-xs text-amber-700">usikker projeksjon</span> : null}
                    </td>
                    <td className="py-2 pr-3">{formatDuration(row.effort.elapsedSeconds)}</td>
                    <td className="py-2 pr-3">{delta(row.effort.elapsedSeconds, reference?.elapsedSeconds)}</td>
                    <td className="py-2 pr-3">{formatPace(row.effort.pace)}</td>
                    <td className="py-2 pr-3">{row.effort.averageHr == null ? "–" : Math.round(row.effort.averageHr)}</td>
                    <td className="py-2 pr-3">{row.effort.cadence == null ? "–" : Math.round(row.effort.cadence)}</td>
                    <td className="py-2 pr-3">{row.effort.power == null ? "–" : Math.round(row.effort.power)}</td>
                    <td className="py-2 pr-3">{last?.altitude == null ? "–" : `${Math.round(last.altitude)} m`}</td>
                    <td className="py-2">{gain == null ? "–" : `${gain > 0 ? "+" : ""}${gain.toFixed(1)} s`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
