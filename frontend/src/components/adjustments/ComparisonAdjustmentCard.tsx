"use client";

import { useEffect, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";

interface AdjustmentPayload {
  activity_id: string;
  observed_value: number | null;
  adjusted_value: number | null;
  exclusion_reasons: string[];
  observed_pace_s_per_km: number | null;
  coverage: number;
  confidence: string;
}

export function ComparisonAdjustmentCard({ activityIds }: { activityIds: string[] }) {
  const [mode, setMode] = useState("observed");
  const [rows, setRows] = useState<AdjustmentPayload[]>([]);
  const idKey = activityIds.join(",");

  useEffect(() => {
    let cancelled = false;
    const ids = idKey.split(",").filter(Boolean);
    Promise.all(ids.map((id) => fetch(`/api/activities/${id}/adjustments`).then((response) => response.json())))
      .then((payloads) => {
        if (!cancelled) setRows(payloads);
      })
      .catch(() => {
        if (!cancelled) setRows([]);
      });
    return () => {
      cancelled = true;
    };
  }, [idKey]);

  const adjustedMissing = mode !== "observed" && rows.some((row) => row.adjusted_value == null);

  return (
    <section className="rounded-lg border border-slate-200 p-3 text-sm">
      <div className="flex flex-wrap gap-2">
        {[
          ["observed", "Observerte verdier"],
          ["temperature", "Temperaturjustert"],
          ["grade", "Terrengjustert"],
          ["combined", "Kombinert justert"],
        ].map(([id, label]) => (
          <button key={id} type="button" className={`rounded px-2 py-1 ${mode === id ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setMode(id)}>
            {label}
          </button>
        ))}
      </div>
      <p className="mt-2 text-slate-600">
        {mode === "observed" ? "Observerte verdier." : "Justerte verdier vises bare når alle valgte aktiviteter har gyldig korreksjon."}
        {" "}
        <InfoTooltip metric="adjustment_combined_hr" />
      </p>
      {adjustedMissing ? <p className="mt-1 text-amber-900">Minst én aktivitet mangler gyldig justering. Observerte verdier vises fortsatt.</p> : null}
      <table className="mt-2 min-w-full text-left text-sm">
        <thead>
          <tr className="border-b text-slate-600">
            <th className="py-1 pr-3">Aktivitet</th>
            <th className="py-1 pr-3">Observert puls</th>
            <th className="py-1 pr-3">Justert puls</th>
            <th className="py-1 pr-3">Observert tempo</th>
            <th className="py-1">Konfidens</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.activity_id} className="border-b border-slate-100">
              <td className="py-1 pr-3">{row.activity_id}</td>
              <td className="py-1 pr-3">{row.observed_value ?? "—"}</td>
              <td className="py-1 pr-3">{mode === "observed" || row.adjusted_value == null ? "Utilgjengelig" : row.adjusted_value}</td>
              <td className="py-1 pr-3">{row.observed_pace_s_per_km == null ? "—" : `${Math.round(row.observed_pace_s_per_km)} s/km`}</td>
              <td className="py-1">{row.confidence || "INSUFFICIENT"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
