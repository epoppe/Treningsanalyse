"use client";

import { AnalysisEmpty, AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { usePersonalGoals } from "@/hooks/useAnalysisWorkspace";

function formatTime(seconds?: number | null) {
  if (seconds == null) return "Mangler";
  const total = Math.round(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export default function GoalHistory() {
  const query = usePersonalGoals();
  if (query.isLoading) return <AnalysisSkeleton className="h-40" />;
  if (query.isError) {
    return <AnalysisError title="Kunne ikke hente prestasjonsutvikling" onRetry={() => query.refetch()} />;
  }
  const distances = query.data?.distances || [];
  if (!distances.length) {
    return <AnalysisEmpty title="Ingen distanseestimat" />;
  }
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">Prestasjonsutvikling</h2>
      <p className="mt-1 text-xs text-slate-500">
        600 m og 1 km bruker bare observerte nær-distanser. 5 km, 10 km og halvmaraton har egne modeller.
      </p>
      <ul className="mt-3 space-y-2">
        {distances.map((item) => (
          <li key={item.distance} className="rounded-lg bg-slate-50 px-3 py-2 text-sm">
            <div className="flex justify-between gap-3">
              <span className="font-medium text-slate-900">{item.distance}</span>
              <span>{formatTime(item.estimate_sec)}</span>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Modell {item.model} · n={item.sample_count}
              {item.uncertainty_sec
                ? ` · intervall ${formatTime(item.uncertainty_sec.low_sec)}–${formatTime(item.uncertainty_sec.high_sec)}`
                : ""}
            </p>
            <p className="text-xs text-slate-500">
              {(item.history || [])
                .map((point) => `${point.days} d: ${point.change_sec == null ? "—" : `${point.change_sec} s`}`)
                .join(" · ")}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
