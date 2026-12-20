"use client";

import { AnalysisEmpty, AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { usePersonalBaselines } from "@/hooks/useAnalysisWorkspace";

const LABELS: Record<string, string> = {
  hrv_rmssd: "HRV (RMSSD)",
  resting_heart_rate: "Hvilepuls",
  sleep_hours: "Søvn (timer)",
  body_battery_max: "Body Battery",
  hr_at_standardized_speed: "Puls ved jevn fart",
  running_economy: "Løpsøkonomi",
  aerobic_decoupling: "Aerob dekobling",
  recovery_after_hard_h: "Restitusjon etter hard økt (t)",
};

export default function PersonalBaselines() {
  const query = usePersonalBaselines();
  if (query.isLoading) return <AnalysisSkeleton className="h-40" />;
  if (query.isError) {
    return <AnalysisError title="Kunne ikke hente personlige normalverdier" onRetry={() => query.refetch()} />;
  }
  const metrics = query.data?.metrics || {};
  const entries = Object.entries(LABELS);
  const hasAny = entries.some(([key]) => metrics[key]);
  if (!hasAny) {
    return (
      <AnalysisEmpty
        title="Ingen personlige normalverdier ennå"
        description="Baselines krever målinger før dagens dato. Manglende verdier fylles ikke inn."
      />
    );
  }
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">Personlige normalverdier</h2>
      <p className="mt-1 text-xs text-slate-500">
        Median og MAD for 28 dager, beregnet til og med {query.data?.baseline_ends}. Dagens måling inngår ikke.
      </p>
      <dl className="mt-3 grid gap-2 md:grid-cols-2">
        {entries.map(([key, label]) => {
          const row = metrics[key];
          return (
            <div key={key} className="rounded-lg bg-slate-50 px-3 py-2">
              <dt className="text-xs text-slate-500">{label}</dt>
              <dd className="text-sm font-medium text-slate-900">
                {row ? `${row.median} · MAD ${row.mad} · n=${row.n}` : "Mangler"}
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}
