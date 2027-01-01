"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useAnalysisUrlState } from "@/components/analysis/AnalysisShell";
import { AnalysisPresets } from "@/components/analysis/AnalysisPresets";
import { MetricPicker } from "@/components/analysis/MetricPicker";
import { TrendSummaryCard } from "@/components/analysis/TrendSummaryCard";
import {
  AnalysisEmpty,
  AnalysisError,
  AnalysisSkeleton,
} from "@/components/analysis/ui";
import {
  useAnalysisCatalog,
  useBestPeriodBacktrace,
  useDevelopment,
  useDurationCurveHistory,
  useHistory,
  useHistoryAnnotations,
  useHistoryPerformanceRecovery,
  useHistoryYoy,
  useIntensityDistribution,
  usePeriodComparison,
  useRelationshipMatrix,
  useRelationships,
  useTimeseries,
  useTrainingResponse,
  useWeekExplorer,
} from "@/hooks/useAnalysisWorkspace";
import { analysisApi } from "@/analysis/analysisApi";
import { normalizeRange, rangeToPeriod } from "@/lib/analysisRange";
import { AnalyseHub } from "@/components/analysis/AnalyseHub";
import type { AnalysisPreset } from "@/types/analysis";

const DevelopmentTimeline = dynamic(
  () => import("@/components/analysis/DevelopmentTimeline").then((m) => m.DevelopmentTimeline),
  { loading: () => <AnalysisSkeleton className="h-72" /> },
);
const PeriodInspector = dynamic(() => import("@/components/analysis/PeriodInspector").then((m) => m.PeriodInspector));
const PeriodComparison = dynamic(() => import("@/components/analysis/PeriodComparison").then((m) => m.PeriodComparison));
const IntensityDistributionPanel = dynamic(() => import("@/components/analysis/DurationCurvePanel").then((m) => m.IntensityDistributionPanel));
const DurationCurvePanel = dynamic(() => import("@/components/analysis/DurationCurvePanel").then((m) => m.DurationCurvePanel));
const BestPeriodBacktracePanel = dynamic(() => import("@/components/analysis/BestPeriodBacktracePanel").then((m) => m.BestPeriodBacktracePanel));
const RelationshipMatrixView = dynamic(() => import("@/components/analysis/RelationshipMatrixView").then((m) => m.RelationshipMatrixView));
const RelationshipCard = dynamic(() => import("@/components/analysis/RelationshipCard").then((m) => m.RelationshipCard));
const TrainingResponsePanel = dynamic(() => import("@/components/analysis/TrainingResponsePanel").then((m) => m.TrainingResponsePanel));
const HistoryTimeline = dynamic(() => import("@/components/analysis/HistoryTimeline").then((m) => m.HistoryTimeline));
const HistoryAnnotationsPanel = dynamic(() => import("@/components/analysis/HistoryAnnotationsPanel").then((m) => m.HistoryAnnotationsPanel));
const PerformanceRecoveryHistoryPanel = dynamic(() => import("@/components/analysis/PerformanceRecoveryHistoryPanel").then((m) => m.PerformanceRecoveryHistoryPanel));
const YoYComparisonPanel = dynamic(() => import("@/components/analysis/YoYComparisonPanel").then((m) => m.YoYComparisonPanel));
const WeekExplorer = dynamic(() => import("@/components/analysis/WeekExplorer").then((m) => m.WeekExplorer));

const DEFAULT_METRICS = ["fitness.ctl", "cardio.hrv_7d", "fitness.ef_30d", "running.durability_score"];

function historyHref(week: string, from?: string, to?: string) {
  const params = new URLSearchParams();
  params.set("visning", "historikk");
  if (week) params.set("week", week);
  if (from) params.set("from", from);
  if (to) params.set("to", to);
  return `/analyse/belastning?${params.toString()}`;
}

export function UtviklingPanel({ defaultMetrics }: { defaultMetrics?: string[] } = {}) {
  const { state, setParams } = useAnalysisUrlState();
  const router = useRouter();
  const activeMetrics = useMemo(
    () => (defaultMetrics && !state.metricsExplicit ? defaultMetrics : state.metrics),
    [defaultMetrics, state.metrics, state.metricsExplicit],
  );
  const catalog = useAnalysisCatalog();
  const brushRange = normalizeRange(state.from, state.to);
  const selectedRange = brushRange
    ? { startDate: brushRange.from, endDate: brushRange.to }
    : undefined;
  const panelPeriod = brushRange
    ? rangeToPeriod(brushRange.from, brushRange.to)
    : state.period;
  const [showComparison, setShowComparison] = useState(Boolean(brushRange));
  const [showIntensity, setShowIntensity] = useState(false);
  const [showDuration, setShowDuration] = useState(false);
  const [showBacktrace, setShowBacktrace] = useState(false);

  const timeseries = useTimeseries(panelPeriod, activeMetrics, selectedRange);
  const development = useDevelopment(panelPeriod, !brushRange, selectedRange, true);
  const comparison = usePeriodComparison(panelPeriod, showComparison || Boolean(brushRange), selectedRange);
  const intensity = useIntensityDistribution(panelPeriod, showIntensity, selectedRange);
  const durationCurve = useDurationCurveHistory(panelPeriod, showDuration, selectedRange);
  const backtrace = useBestPeriodBacktrace(
    state.period === "28d" ? "2y" : state.period,
    state.backtrace,
    showBacktrace,
  );

  const toggleMetric = useCallback((metric: string) => {
    const set = new Set(activeMetrics);
    if (set.has(metric)) {
      if (set.size <= 1) return;
      set.delete(metric);
    } else if (set.size < 4) {
      set.add(metric);
    }
    setParams({ metrics: Array.from(set).join(",") });
  }, [activeMetrics, setParams]);
  const selectDate = useCallback((isoDate: string) => {
    router.push(historyHref(isoDate.slice(0, 10), state.from, state.to));
  }, [router, state.from, state.to]);
  const selectRange = useCallback((from: string, to: string) => {
    setParams({ from, to });
  }, [setParams]);
  const clearRange = useCallback(() => {
    setParams({ from: null, to: null });
  }, [setParams]);

  const metrics = catalog.data?.metrics || [];

  return (
    <div className="space-y-4">
      <section>
        <h2 className="text-sm font-semibold text-slate-900">Utviklingssammendrag</h2>
        <p className="mt-0.5 text-xs text-slate-500">
          Hvordan nøkkelområdene utvikler seg i valgt periode.
          {brushRange ? ` Filtrert til ${brushRange.from} – ${brushRange.to}.` : ""}
        </p>
        {development.isLoading ? (
          <div className="mt-2 grid grid-cols-2 gap-2 md:grid-cols-3 lg:grid-cols-4">
            {Array.from({ length: 7 }).map((_, i) => (
              <AnalysisSkeleton key={i} className="h-24" />
            ))}
          </div>
        ) : null}
        {development.isError ? (
          <div className="mt-2">
            <AnalysisError
              title="Kunne ikke hente utvikling"
              description={
                development.error instanceof Error ? development.error.message : undefined
              }
              onRetry={() => development.refetch()}
            />
          </div>
        ) : null}
        {development.data?.analysis_status === "REFRESHING" || development.data?.analysis_status === "QUEUED" || development.data?.analysis_status === "STALE" ? (
          <p className="mt-2 text-xs text-slate-500" role="status">
            Utviklingsanalysen oppdateres.
            {development.data.last_successful_at ? ` Sist beregnet: ${development.data.last_successful_at}.` : ""}
          </p>
        ) : null}
        {development.data?.analysis_status === "FAILED" || development.data?.analysis_status === "TIMEOUT" ? (
          <div className="mt-2">
            <AnalysisError
              title="Kunne ikke oppdatere utviklingen"
              description={development.data.error?.message || "Øvrige analysedata er fortsatt tilgjengelige."}
              onRetry={async () => {
                await analysisApi.retryDevelopment(panelPeriod, !brushRange, selectedRange);
                await development.refetch();
              }}
            />
          </div>
        ) : null}
        {development.data?.domains?.length ? (
          <div className="mt-2 grid grid-cols-2 gap-2 md:grid-cols-3 lg:grid-cols-4">
            {development.data.domains.map((d) => (
              <TrendSummaryCard key={d.domain} domain={d} />
            ))}
          </div>
        ) : null}
        {development.data?.disclaimer ? (
          <p className="mt-2 text-[11px] text-slate-500">{development.data.disclaimer}</p>
        ) : null}
      </section>

      <div className="grid gap-3 lg:grid-cols-[240px_1fr]">
        <MetricPicker metrics={metrics} selected={activeMetrics} onToggle={toggleMetric} />
        <DevelopmentTimeline
          data={timeseries.data}
          selected={activeMetrics}
          onToggleMetric={toggleMetric}
          available={
            activeMetrics.length
              ? activeMetrics
              : development.data?.available_metrics?.slice(0, 8) || DEFAULT_METRICS
          }
          onSelectDate={selectDate}
          rangeFrom={brushRange?.from}
          rangeTo={brushRange?.to}
          onRangeSelect={selectRange}
          onClearRange={clearRange}
        />
      </div>

      {brushRange ? (
        <PeriodInspector
          from={brushRange.from}
          to={brushRange.to}
          development={development.data}
          comparison={comparison.data}
          isLoading={development.isLoading || comparison.isLoading}
          onViewWeeks={() =>
            router.push(historyHref(brushRange.from, brushRange.from, brushRange.to))
          }
          onViewActivities={() => {
            window.location.assign(
              `/aktiviteter?from=${encodeURIComponent(brushRange.from)}&to=${encodeURIComponent(brushRange.to)}`,
            );
          }}
          onComparePrevious={() => {
            setShowComparison(true);
            const el = document.getElementById("period-comparison");
            el?.scrollIntoView({ behavior: "smooth", block: "start" });
          }}
        />
      ) : null}

      {timeseries.isError ? (
        <AnalysisError title="Tidsserie feilet" onRetry={() => timeseries.refetch()} />
      ) : null}

      <div className="flex flex-wrap gap-2">
        <button type="button" className="rounded-md border border-slate-200 px-2 py-1 text-xs" onClick={() => setShowComparison((v) => !v)}>
          {showComparison ? "Skjul periodesammenligning" : "Vis periodesammenligning"}
        </button>
        <button type="button" className="rounded-md border border-slate-200 px-2 py-1 text-xs" onClick={() => setShowIntensity((v) => !v)}>
          {showIntensity ? "Skjul intensitetsfordeling" : "Vis intensitetsfordeling"}
        </button>
        <button type="button" className="rounded-md border border-slate-200 px-2 py-1 text-xs" onClick={() => setShowDuration((v) => !v)}>
          {showDuration ? "Skjul varighetskurver" : "Vis varighetskurver"}
        </button>
        <button type="button" className="rounded-md border border-slate-200 px-2 py-1 text-xs" onClick={() => setShowBacktrace((v) => !v)}>
          {showBacktrace ? "Skjul beste historiske periode" : "Vis beste historiske periode"}
        </button>
      </div>

      {showIntensity ? <IntensityDistributionPanel data={intensity.data} /> : null}
      {showDuration ? <DurationCurvePanel data={durationCurve.data} /> : null}
      {showBacktrace ? (
        <BestPeriodBacktracePanel
          data={backtrace.data}
          metric={state.backtrace}
          onMetricChange={(m) => setParams({ backtrace: m })}
          onSelectRange={(from, to) => setParams({ from, to })}
        />
      ) : null}

      {showComparison || brushRange ? (
        <div id="period-comparison">
          {comparison.isLoading ? <AnalysisSkeleton className="h-40" /> : null}
          {comparison.data ? (
            <PeriodComparison
              rows={comparison.data.rows}
              disclaimer={comparison.data.disclaimer}
              days={comparison.data.days}
              exactRange={comparison.data.exact_range}
            />
          ) : null}
        </div>
      ) : null}

      <p className="text-xs text-slate-500">
        Flere analyser:{" "}
        <Link
          href="/analyse/form?visning=utvikling&metrics=running.critical_speed,fitness.ef_30d"
          className="underline"
        >
          terskel / EF
        </Link>
        {" · "}
        <Link href="/analyse/belastning" className="underline">
          belastning
        </Link>
        {" · "}
        <Link href="/analyse/belastning?visning=avansert" className="underline">
          avansert løpeanalyse
        </Link>
      </p>
    </div>
  );
}

export function SammenhengerPanel() {
  const { state, setParams } = useAnalysisUrlState();
  const catalog = useAnalysisCatalog();
  const brushRange = normalizeRange(state.from, state.to);
  const selectedRange = brushRange
    ? { startDate: brushRange.from, endDate: brushRange.to }
    : undefined;
  const panelPeriod = brushRange
    ? rangeToPeriod(brushRange.from, brushRange.to)
    : state.period;
  const query = useRelationships(panelPeriod, selectedRange);
  const [advanced, setAdvanced] = useState(false);
  const [showMatrix, setShowMatrix] = useState(false);
  const matrix = useRelationshipMatrix(panelPeriod, advanced, showMatrix, selectedRange);
  const training = useTrainingResponse(panelPeriod, state.outcome, true, selectedRange);

  const presets = catalog.data?.presets || [];

  const onSelectPreset = (preset: AnalysisPreset) => {
    const metrics = [preset.outcome, ...(preset.predictors || [])]
      .filter((k) => !k.startsWith("stimulus."))
      .slice(0, 4);
    setParams({
      preset: preset.id,
      outcome: preset.outcome,
      metrics: metrics.join(",") || null,
    });
  };

  const bySection = useMemo(() => {
    if (!query.data?.cards?.length) return [];
    return query.data.sections.map((section) => ({
      section,
      cards: query.data!.cards.filter((c) => c.section === section),
    }));
  }, [query.data]);

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-slate-200 bg-amber-50/60 px-3 py-2 text-xs text-slate-700">
        Sammenhengene er observasjonelle (assosiert med / fulgt av) — ikke årsaksforklaringer.
        Matematisk avhengige par undertrykkes som standard.
        {query.data?.disclaimer ? ` ${query.data.disclaimer}` : ""}
      </div>

      <AnalysisPresets presets={presets} onSelect={onSelectPreset} />

      <TrainingResponsePanel
        outcome={state.outcome}
        onOutcomeChange={(key) => setParams({ outcome: key })}
        data={training.data}
        isLoading={training.isLoading || training.isFetching || training.isPlaceholderData}
        isError={training.isError}
        onRetry={() => training.refetch()}
      />

      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-900">Matrise</h2>
        <button type="button" className="text-xs underline" onClick={() => setShowMatrix((v) => !v)}>
          {showMatrix ? "Skjul matrise" : "Vis matrise"}
        </button>
      </div>
      {showMatrix ? (
        <>
          <label className="flex items-center gap-1.5 text-[11px] text-slate-600">
            <input
              type="checkbox"
              checked={advanced}
              onChange={(e) => setAdvanced(e.target.checked)}
            />
            Avansert (vis advarsler for delte komponenter)
          </label>
          {matrix.isLoading || matrix.isFetching ? <AnalysisSkeleton className="h-40" /> : null}
          {matrix.isError ? (
            <AnalysisError title="Kunne ikke hente matrisen" onRetry={() => matrix.refetch()} />
          ) : null}
          {matrix.data ? (
            <RelationshipMatrixView
              predictors={matrix.data.predictors}
              outcomes={matrix.data.outcomes}
              cells={matrix.data.cells}
              disclaimer={matrix.data.disclaimer}
            />
          ) : null}
        </>
      ) : null}

      {query.isLoading ? (
        <div className="grid gap-2 md:grid-cols-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <AnalysisSkeleton key={i} className="h-32" />
          ))}
        </div>
      ) : null}
      {query.isError ? (
        <AnalysisError title="Kunne ikke hente sammenhenger" onRetry={() => query.refetch()} />
      ) : null}
      {!query.isLoading && !query.isError && !query.data?.cards?.length ? (
        <AnalysisEmpty title="Ingen sammenhenger" description="Backend returnerte ingen kort." />
      ) : null}

      {bySection.map((group) => (
        <section key={group.section} className="space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            {group.section}
          </h2>
          <div className="grid gap-2 md:grid-cols-2">
            {group.cards.map((card) => (
              <RelationshipCard key={card.id} card={card} period={panelPeriod} />
            ))}
          </div>
        </section>
      ))}
      <p className="text-xs text-slate-500">
        Avansert manuell X/Y:{" "}
        <Link href="/analyse/form?visning=formutvikling" className="underline">
          Formutvikling
        </Link>
        {" · "}
        <Link href="/analyse/form?visning=rekorder" className="underline">
          Mine rekorder
        </Link>
        {" · "}
        <Link href="/analyse/sammenhenger?visning=faktorer" className="underline">
          Faktorsammenligning
        </Link>
      </p>
    </div>
  );
}

export function HistorikkPanel() {
  const { state, setParams } = useAnalysisUrlState();
  const historyPeriod =
    state.period === "28d" || state.period === "90d" ? "2y" : state.period;
  const query = useHistory(historyPeriod);
  const weekQuery = useWeekExplorer(state.week || undefined);
  const [historyMonths, setHistoryMonths] = useState(12);
  const yoy = useHistoryYoy(12);
  const performance = useHistoryPerformanceRecovery(historyMonths);
  const annotations = useHistoryAnnotations(20);

  return (
    <div className="space-y-3">
      <header>
        <h2 className="text-sm font-semibold text-slate-900">Treningshistorikk</h2>
        <p className="text-xs text-slate-500">
          År → måned → uke. Bruk børsten i Utvikling eller klikk en dato for ukeutforsker.
        </p>
      </header>
      {query.isLoading ? <AnalysisSkeleton className="h-64" /> : null}
      {query.isError ? (
        <AnalysisError title="Kunne ikke hente historikk" onRetry={() => query.refetch()} />
      ) : null}
      {!query.isLoading && !query.isError && !query.data ? (
        <AnalysisEmpty title="Ingen historikk" />
      ) : null}
      {state.week ? (
        <WeekExplorer
          data={weekQuery.data}
          isLoading={weekQuery.isLoading}
          onPreviousWeek={(weekStart) => setParams({ week: weekStart })}
          onFollowingRange={(from, to) =>
            setParams({ from, to, week: from })
          }
        />
      ) : null}

      <YoYComparisonPanel data={yoy.data} isLoading={yoy.isLoading} />
      <PerformanceRecoveryHistoryPanel
        data={performance.data}
        isLoading={performance.isLoading}
        months={historyMonths}
        onMonthsChange={setHistoryMonths}
      />
      <HistoryAnnotationsPanel data={annotations.data} isLoading={annotations.isLoading} />

      {query.data ? <HistoryTimeline data={query.data} /> : null}
      <p className="text-xs text-slate-500">
        Full volumstatistikk:{" "}
        <Link href="/analyse/belastning?visning=statistikk" className="underline">
          Statistikk
        </Link>
      </p>
    </div>
  );
}

export default function AnalyseWorkspace() {
  return <AnalyseHub />;
}
