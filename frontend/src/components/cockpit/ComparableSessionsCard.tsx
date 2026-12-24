"use client";

import { useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import type { ComparableSessionsPayload } from "@/types/dashboard";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { useComparableSessions } from "@/hooks/useDashboard";
import type { AsyncLoadState } from "@/utils/metricState";
import type { FitRecord } from "@/utils/activityComparison";
import { workoutTypeLabel } from "./cockpitUtils";

const ActivityComparison = dynamic(
  () => import("./ActivityComparison").then((module) => module.ActivityComparison),
  {
    ssr: false,
    loading: () => <p className="mt-3 text-sm text-slate-600" role="status">Laster sammenligning…</p>,
  },
);

export function ComparableSessionsCard({
  data,
  isLoading,
  isError,
  onRetry,
  comparisonActivityId,
  onCompare,
}: {
  data?: ComparableSessionsPayload;
  isLoading?: boolean;
  isError?: boolean;
  onRetry?: () => void;
  comparisonActivityId?: string | null;
  onCompare?: (activityId: string) => void;
}) {
  if (isLoading) return <AnalysisSkeleton className="h-28" />;
  if (isError) {
    return (
      <AnalysisError title="Kunne ikke hente sammenlignbare økter" onRetry={onRetry} />
    );
  }
  if (!data || data.status !== "ok") return null;

  const percentile = data.percentile_vs_comparable;
  const quality = data.current_quality as { quality_score?: number; session_type?: string } | undefined;

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
        Sammenlignbar økt
      </p>
      <h2 className="mt-1 text-lg font-semibold text-slate-900">
        Vs. dine lignende økter
        <InfoTooltip metric="comparable_sessions" label="Sammenlignbare økter" />
      </h2>
      <p className="mt-1 text-sm text-slate-600">
        {workoutTypeLabel(quality?.session_type)} · kvalitet{" "}
        {quality?.quality_score != null ? quality.quality_score : "—"}
        {data.comparable_count ? ` · ${data.comparable_count} sammenlignbare` : ""}
      </p>
      {percentile != null ? (
        <p className="mt-2 text-sm text-slate-700">
          Percentil vs. sammenlignbare: {percentile}% (høyere er bedre)
        </p>
      ) : (
        <p className="mt-2 text-sm text-slate-600">For få sammenlignbare økter til percentil.</p>
      )}
      {data.uncertainty ? (
        <p className="mt-1 text-xs text-slate-500">
          Usikkerhet: {data.uncertainty}
          {data.surface ? ` · ${data.surface === "treadmill" ? "mølle" : "utendørs"}` : ""}
        </p>
      ) : null}
      {data.limitations?.length ? (
        <p className="mt-1 text-xs text-amber-700">{data.limitations.join(" · ")}</p>
      ) : null}
      {data.matches?.length ? (
        <ul className="mt-3 space-y-2 text-xs text-slate-600">
          {data.matches.slice(0, 3).map((match) => {
            const selected = Boolean(match.activity_id && match.activity_id === comparisonActivityId);
            return (
              <li
                key={match.activity_id}
                className={`flex flex-wrap items-center justify-between gap-2 rounded-md px-1 py-1 ${
                  selected ? "bg-orange-50 ring-1 ring-orange-300" : ""
                }`}
              >
                <span>
                  {match.activity_name || match.date}
                  {selected ? <span className="ml-2 font-medium text-orange-800">Valgt</span> : null}
                </span>
                <span className="flex items-center gap-2">
                  {onCompare && match.activity_id ? (
                    <button
                      type="button"
                      className="min-h-11 min-w-11 rounded-md border border-slate-300 px-3 text-sm font-medium text-slate-800"
                      aria-pressed={selected}
                      onClick={() => onCompare(match.activity_id!)}
                    >
                      Sammenlign
                    </button>
                  ) : null}
                  {match.activity_id ? (
                    <Link href={`/activities/${match.activity_id}`} className="inline-flex min-h-11 items-center underline">
                      Se
                    </Link>
                  ) : null}
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}

export function ComparableSessionsSection({
  activityId,
  currentDetails = [],
  currentDetailsState = "missing",
}: {
  activityId: string;
  currentDetails?: FitRecord[];
  currentDetailsState?: AsyncLoadState;
}) {
  const query = useComparableSessions(activityId);
  const [comparisonActivityId, setComparisonActivityId] = useState<string | null>(null);

  return (
    <div>
      <ComparableSessionsCard
        data={query.data}
        isLoading={query.isLoading}
        isError={query.isError}
        onRetry={() => query.refetch()}
        comparisonActivityId={comparisonActivityId}
        onCompare={(nextId) => setComparisonActivityId(nextId)}
      />
      {comparisonActivityId ? (
        <ActivityComparison
          currentActivityId={activityId}
          comparisonActivityId={comparisonActivityId}
          currentDetails={currentDetails}
          currentDetailsState={currentDetailsState}
          onClose={() => setComparisonActivityId(null)}
        />
      ) : null}
    </div>
  );
}
