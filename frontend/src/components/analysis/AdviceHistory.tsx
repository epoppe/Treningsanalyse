"use client";

import { AnalysisEmpty, AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { usePersonalAdvice } from "@/hooks/useAnalysisWorkspace";

export default function AdviceHistory() {
  const query = usePersonalAdvice();
  if (query.isLoading) return <AnalysisSkeleton className="h-32" />;
  if (query.isError) {
    return <AnalysisError title="Kunne ikke hente evaluering av råd" onRetry={() => query.refetch()} />;
  }
  const data = query.data;
  if (!data || data.count === 0) {
    return (
      <AnalysisEmpty
        title="Ingen lagrede råd å evaluere"
        description="Historikken bruker bare anbefalinger som faktisk ble registrert."
      />
    );
  }
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">Evaluering av treningsråd</h2>
      <p className="mt-1 text-xs text-slate-500">{data.note}</p>
      <p className="mt-2 text-sm text-slate-700">
        {data.count} registrerte råd
        {data.adherence_rate != null ? ` · fulgt i ${Math.round(data.adherence_rate * 100)} %` : ""}
      </p>
      <ul className="mt-3 space-y-1 text-xs text-slate-600">
        {(data.evaluations || []).slice(0, 8).map((item, index) => (
          <li key={`${item.recommendation_date}-${index}`}>
            {item.recommendation_date}: anbefalt {item.recommended || "—"}, faktisk {item.actual || "—"}, utfall{" "}
            {item.outcome || "—"}
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-amber-800">{data.adaptive_model?.reason}</p>
    </section>
  );
}
