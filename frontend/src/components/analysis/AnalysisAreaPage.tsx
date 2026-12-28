"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { AnalysisAreaShell } from "@/components/analysis/AnalysisAreaShell";
import { AnalysisFiltersBar, useAnalysisUrlState } from "@/components/analysis/AnalysisShell";
import { DeepDive } from "@/components/analysis/DeepDive";
import { AnalysisSkeleton } from "@/components/analysis/ui";
import { areaById, parseAreaView, viewHref, type AnalysisAreaId } from "@/content/analysisAreas";
import {
  HistorikkPanel,
  SammenhengerPanel,
  UtviklingPanel,
} from "@/components/analysis/AnalyseWorkspacePanels";
import { useHistoryPerformanceRecovery, useIntensityDistribution } from "@/hooks/useAnalysisWorkspace";
import { normalizeRange, rangeToPeriod } from "@/lib/analysisRange";
import { useState } from "react";

const FormDevelopmentView = dynamic(() => import("@/views/FormDevelopmentView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const Vo2MaxView = dynamic(() => import("@/views/Vo2MaxView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const RunningEconomyView = dynamic(() => import("@/views/RunningEconomyView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const RecordsView = dynamic(() => import("@/views/RecordsView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const TrainingStressView = dynamic(() => import("@/views/TrainingStressView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const StatisticsView = dynamic(() => import("@/views/StatisticsView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const AdvancedRunningView = dynamic(() => import("@/views/AdvancedRunningView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const TrainingStatusView = dynamic(() => import("@/views/TrainingStatusView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const HrvView = dynamic(() => import("@/views/HrvView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const SleepView = dynamic(() => import("@/views/SleepView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const BodyBatteryView = dynamic(() => import("@/views/BodyBatteryView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const StressView = dynamic(() => import("@/views/StressView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const ReadinessView = dynamic(() => import("@/views/ReadinessView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const NightDayView = dynamic(() => import("@/views/NightDayView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const FactorRelationshipsView = dynamic(() => import("@/views/FactorRelationshipsView"), { loading: () => <AnalysisSkeleton className="h-72" /> });
const PersonalBaselines = dynamic(() => import("@/components/analysis/PersonalBaselines"));
const SegmentSpeedAtHr = dynamic(() => import("@/components/analysis/SegmentSpeedAtHr"));
const SegmentHrTrend = dynamic(() => import("@/components/analysis/SegmentHrTrend"));
const SegmentHrHistory = dynamic(() => import("@/components/analysis/SegmentHrHistory"));
const TrainingResponseOverview = dynamic(() => import("@/components/analysis/TrainingResponseOverview"));
const EnvironmentAdjustments = dynamic(() => import("@/components/adjustments/EnvironmentAdjustments").then((m) => m.EnvironmentAdjustments));
const IntensityDistributionPanel = dynamic(() => import("@/components/analysis/DurationCurvePanel").then((m) => m.IntensityDistributionPanel));
const PerformanceRecoveryHistoryPanel = dynamic(() => import("@/components/analysis/PerformanceRecoveryHistoryPanel").then((m) => m.PerformanceRecoveryHistoryPanel));

function OverviewLinks({ areaId }: { areaId: AnalysisAreaId }) {
  const area = areaById(areaId)!;
  const searchParams = useSearchParams();
  return (
    <ul className="grid gap-2 sm:grid-cols-2">
      {area.views.filter((view) => view.id !== "oversikt").map((view) => (
        <li key={view.id}>
          <Link
            href={viewHref(area.href, view.id, searchParams.toString())}
            className="block rounded-xl border border-slate-200 bg-white px-4 py-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900"
          >
            <span className="text-sm font-medium text-slate-900">{view.label}</span>
            <span className="mt-0.5 block text-xs text-slate-500">{view.description}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function FormBody({ view }: { view: string }) {
  if (view === "formutvikling") return <FormDevelopmentView />;
  if (view === "fart-puls") return <SegmentSpeedAtHr />;
  if (view === "puls-fart") {
    return (
      <div className="space-y-3">
        <SegmentHrTrend />
        <DeepDive title="Pulshistorikk for segmenter">
          <SegmentHrHistory />
        </DeepDive>
      </div>
    );
  }
  if (view === "lopsokonomi") return <RunningEconomyView />;
  if (view === "vo2max") return <Vo2MaxView />;
  if (view === "rekorder") return <RecordsView />;
  if (view === "utvikling") {
    return (
      <>
        <AnalysisFiltersBar />
        <UtviklingPanel />
      </>
    );
  }
  return (
    <div className="space-y-4">
      <PersonalBaselines />
      <OverviewLinks areaId="form" />
      <DeepDive title="Fart ved gitt puls">
        <SegmentSpeedAtHr />
      </DeepDive>
    </div>
  );
}

function LoadBody({ view }: { view: string }) {
  if (view === "training-stress") return <TrainingStressView />;
  if (view === "statistikk") return <StatisticsView />;
  if (view === "avansert") return <AdvancedRunningView />;
  if (view === "treningsstatus") return <TrainingStatusView />;
  if (view === "historikk") {
    return (
      <>
        <AnalysisFiltersBar />
        <HistorikkPanel />
      </>
    );
  }
  if (view === "intensitet") {
    return (
      <>
        <AnalysisFiltersBar />
        <IntensityLoader />
      </>
    );
  }
  return (
    <div className="space-y-4">
      <AnalysisFiltersBar />
      <UtviklingPanel defaultMetrics={["fitness.ctl", "fitness.atl"]} />
      <OverviewLinks areaId="belastning" />
    </div>
  );
}

function IntensityLoader() {
  const { state } = useAnalysisUrlState();
  const brushRange = normalizeRange(state.from, state.to);
  const selectedRange = brushRange
    ? { startDate: brushRange.from, endDate: brushRange.to }
    : undefined;
  const panelPeriod = brushRange
    ? rangeToPeriod(brushRange.from, brushRange.to)
    : state.period;
  const query = useIntensityDistribution(panelPeriod, true, selectedRange);
  if (query.isLoading) return <AnalysisSkeleton className="h-40" />;
  if (query.isError) {
    return <p className="text-sm text-slate-600">Kunne ikke hente intensitetsfordelingen. Oversikten er fortsatt tilgjengelig.</p>;
  }
  if (!query.data) return <p className="text-sm text-slate-600">For lite sammenlignbart datagrunnlag for intensitetsfordeling.</p>;
  return <IntensityDistributionPanel data={query.data} />;
}

function RecoveryBody({ view }: { view: string }) {
  if (view === "sovn") return <SleepView />;
  if (view === "natt") return <NightDayView mode="night" />;
  if (view === "dogn") return <NightDayView mode="day" />;
  if (view === "hrv") return <HrvView />;
  if (view === "stress") return <StressView />;
  if (view === "body-battery") return <BodyBatteryView />;
  if (view === "dagsform") return <ReadinessView />;
  if (view === "hvilepuls") {
    return (
      <>
        <AnalysisFiltersBar />
        <UtviklingPanel defaultMetrics={["cardio.rhr_7d"]} />
      </>
    );
  }
  if (view === "historikk") {
    return <RecoveryHistoryLoader />;
  }
  return (
    <div className="space-y-4">
      <AnalysisFiltersBar />
      <UtviklingPanel defaultMetrics={["cardio.hrv_7d", "cardio.rhr_7d"]} />
      <OverviewLinks areaId="restitusjon" />
    </div>
  );
}

function RecoveryHistoryLoader() {
  const [months, setMonths] = useState(12);
  const query = useHistoryPerformanceRecovery(months);
  if (query.isError) {
    return <p className="text-sm text-slate-600">Kunne ikke hente restitusjonshistorikken.</p>;
  }
  return (
    <PerformanceRecoveryHistoryPanel
      data={query.data}
      isLoading={query.isLoading}
      months={months}
      onMonthsChange={setMonths}
    />
  );
}

function RelationsBody({ view }: { view: string }) {
  if (view === "faktorer") return <FactorRelationshipsView />;
  if (view === "treningsrespons") return <TrainingResponseOverview />;
  if (view === "miljo") return <EnvironmentAdjustments />;
  return (
    <div className="space-y-4">
      <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-slate-700">
        Sammenhengene er observasjonelle. De viser samvariasjon, ikke årsak.
      </p>
      <AnalysisFiltersBar />
      <SammenhengerPanel />
      <OverviewLinks areaId="sammenhenger" />
      <DeepDive title="Personlig treningsrespons">
        <TrainingResponseOverview />
      </DeepDive>
    </div>
  );
}

export function AnalysisAreaPage({ areaId }: { areaId: AnalysisAreaId }) {
  const area = areaById(areaId)!;
  const searchParams = useSearchParams();
  const view = parseAreaView(area, searchParams.get("visning"));

  return (
    <AnalysisAreaShell areaId={areaId}>
      {areaId === "form" ? <FormBody view={view} /> : null}
      {areaId === "belastning" ? <LoadBody view={view} /> : null}
      {areaId === "restitusjon" ? <RecoveryBody view={view} /> : null}
      {areaId === "sammenhenger" ? <RelationsBody view={view} /> : null}
    </AnalysisAreaShell>
  );
}
