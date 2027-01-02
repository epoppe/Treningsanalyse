"use client";

import { Suspense, useMemo, useState } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import {
  ErrorState,
  ExpandableSection,
  LoadingState,
  MetricCard,
  MetricGrid,
  PageHeader,
  TabNavigation,
} from "@/components/ui/PagePrimitives";
import { SectionErrorBoundary } from "@/components/ui/SectionErrorBoundary";
import { parseEnum, useUrlState } from "@/hooks/useUrlState";
import { detailsLoadState, useActivityDetails, useActivitySummary } from "@/hooks/useActivityQueries";
import { useRouteGeometry } from "@/hooks/useRouteMatches";
import { ActivityAchievements } from "@/components/records/ActivityAchievements";
import { SessionClassificationReview } from "@/components/cockpit/SessionClassificationReview";
import { ThresholdTimeSection } from "@/components/cockpit/ThresholdTimeSection";
import { SessionFeelFeedback } from "@/components/cockpit/SessionFeelFeedback";
import { ActivityAdjustmentNote } from "@/components/adjustments/EnvironmentAdjustments";
import { ActivityQualityPanel } from "@/components/quality/ActivityQualityPanel";
import { ActivityWorkoutPanel } from "@/components/garmin/ActivityWorkoutPanel";
import {
  formatDateTimeNb,
  formatDistance,
  formatDuration,
  formatHeartRate,
  formatPaceFromElapsed,
} from "@/utils/displayFormat";

const ActivityDetailsCharts = dynamic(() => import("@/components/ActivityDetailsCharts"), {
  ssr: false,
  loading: () => <LoadingState label="Laster grafer…" />,
});
const ActivityAnalytics = dynamic(() => import("@/components/ActivityAnalytics"), {
  ssr: false,
  loading: () => <LoadingState label="Laster øktanalyse…" />,
});
const RouteMatchesCard = dynamic(
  () => import("@/components/routes/RouteMatchesCard").then((module) => module.RouteMatchesCard),
  { ssr: false, loading: () => <LoadingState label="Laster løperute…" /> },
);
const ActivitySegmentsCard = dynamic(
  () => import("@/components/segments/ActivitySegmentsCard").then((module) => module.ActivitySegmentsCard),
  { ssr: false, loading: () => <LoadingState label="Laster segmenter…" /> },
);
const ComparableSessionsSection = dynamic(
  () => import("@/components/cockpit/ComparableSessionsCard").then((module) => module.ComparableSessionsSection),
  { ssr: false, loading: () => <LoadingState label="Laster sammenligning…" /> },
);
const ComparableSegmentsCard = dynamic(
  () => import("@/components/segments/ComparableSegmentsCard").then((module) => module.ComparableSegmentsCard),
  { ssr: false, loading: () => <LoadingState label="Laster like segmenter…" /> },
);
const RoutePreviewMap = dynamic(
  () => import("@/components/routes/RoutePreviewMap").then((module) => module.RoutePreviewMap),
  { ssr: false, loading: () => <LoadingState label="Laster kart…" /> },
);

const TABS = [
  { id: "oversikt", label: "Oversikt" },
  { id: "grafer", label: "Grafer" },
  { id: "analyse", label: "Analyse" },
  { id: "compare", label: "Sammenlign" },
  { id: "segmenter", label: "Segmenter" },
  { id: "datakvalitet", label: "Datakvalitet" },
] as const;

type ActivityTab = (typeof TABS)[number]["id"];

function isRunningType(typeKey?: string) {
  const key = (typeKey || "").toLowerCase();
  return !key || key.includes("run") || key.includes("løp");
}

function ActivityDetailInner() {
  const params = useParams();
  const rawId = String(params.id || "");
  const id = Number(rawId);
  const { get, pushParams, replaceParams } = useUrlState();
  const tab = parseEnum(get("tab"), TABS.map((item) => item.id), "oversikt") as ActivityTab;
  const comparisonIds = (get("comparisonIds") || "").split(",").map((item) => item.trim()).filter(Boolean);
  const [routeComparisonIds, setRouteComparisonIds] = useState<string[]>(comparisonIds);
  const [segmentHighlight, setSegmentHighlight] = useState<{ start: string; end: string } | null>(null);
  const [visited, setVisited] = useState<Record<string, boolean>>({ oversikt: true });
  const [moreOpen, setMoreOpen] = useState(false);

  const validId = Boolean(rawId) && Number.isFinite(id) && id > 0;
  const summary = useActivitySummary(rawId, validId);
  const needsDetails = tab === "grafer" || tab === "compare" || Boolean(visited.grafer) || Boolean(visited.compare);
  const details = useActivityDetails(rawId, validId && needsDetails);
  const geometry = useRouteGeometry(rawId, null, validId && tab === "oversikt");
  const detailsState = detailsLoadState(needsDetails, details);
  const activity = summary.data;
  const running = isRunningType(activity?.activityType?.typeKey);

  const title = useMemo(() => {
    if (activity?.activityName) return activity.activityName;
    if (activity?.startTimeLocal) return formatDateTimeNb(activity.startTimeLocal);
    return validId ? "Aktivitet" : "Ugyldig aktivitet";
  }, [activity, validId]);

  const openTab = (next: string) => {
    setVisited((current) => ({ ...current, [next]: true }));
    pushParams({ tab: next === "oversikt" ? null : next });
  };

  if (!validId) {
    return <ErrorState title="Ugyldig aktivitets-ID." description="Kontroller lenken og prøv igjen." />;
  }

  if (summary.isLoading) {
    return <LoadingState label="Laster aktivitet…" />;
  }

  if (summary.isError) {
    return <ErrorState title="Kunne ikke hente aktiviteten." description={summary.error instanceof Error ? summary.error.message : undefined} onRetry={() => summary.refetch()} />;
  }

  if (!activity) {
    return <ErrorState title="Aktiviteten ble ikke funnet." />;
  }

  return (
    <div className="space-y-4">
      <PageHeader
        eyebrow="Aktiviteter"
        title={title}
        description={`${formatDateTimeNb(activity.startTimeLocal)} · ${activity.activityType?.typeKey || "Aktivitet"}`}
        actions={(
          <>
            <Link href={`/activities/${rawId}?tab=compare`} className="rounded-md border border-slate-300 px-3 py-1.5 text-sm">Sammenlign</Link>
            {running ? <Link href={`/avspilling/${rawId}`} className="rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white">Spill av</Link> : null}
            <button type="button" className="rounded-md border border-slate-300 px-3 py-1.5 text-sm" aria-expanded={moreOpen} onClick={() => setMoreOpen((open) => !open)}>
              Flere valg
            </button>
          </>
        )}
      />
      {moreOpen ? (
        <div className="rounded-lg border border-slate-200 bg-white p-3 text-sm">
          <p>Aktivitets-ID: {rawId}</p>
          <Link href="/aktiviteter" className="underline">Tilbake til aktivitetslisten</Link>
        </div>
      ) : null}

      <MetricGrid>
        <MetricCard label="Distanse" value={formatDistance(activity.distance)} />
        <MetricCard label="Varighet" value={formatDuration(activity.duration)} />
        <MetricCard label="Tempo" value={formatPaceFromElapsed(activity.duration, activity.distance)} />
        <MetricCard label="Puls" value={formatHeartRate(activity.averageHR)} />
        {activity.totalAscent != null ? <MetricCard label="Stigning" value={`${Math.round(activity.totalAscent)} m`} /> : null}
      </MetricGrid>

      <TabNavigation tabs={[...TABS]} value={tab} onChange={openTab} label="Aktivitetsfaner" />

      {tab === "oversikt" ? (
        <div className="space-y-4">
          <SectionErrorBoundary title="Klassifiseringen kunne ikke vises.">
            <SessionClassificationReview activityId={rawId} />
          </SectionErrorBoundary>
          <SectionErrorBoundary title="Prestasjonene kunne ikke vises.">
            <ActivityAchievements activityId={rawId} />
          </SectionErrorBoundary>
          <SectionErrorBoundary title="Den planlagte økten kunne ikke vises.">
            <ActivityWorkoutPanel activityId={rawId} />
          </SectionErrorBoundary>
          {geometry.data?.points?.length ? (
            <section className="rounded-xl border border-slate-200 bg-white p-3">
              <h2 className="text-sm font-semibold text-slate-900">Kart</h2>
              <RoutePreviewMap reference={geometry.data.points} comparison={[]} deviations={[]} />
            </section>
          ) : null}
          <p className="text-sm text-slate-600">
            Detaljerte grafer lastes under fanen Grafer.
            {" "}
            <button type="button" className="underline" onClick={() => openTab("grafer")}>Åpne grafer</button>
          </p>
        </div>
      ) : null}

      {(tab === "grafer" || visited.grafer) ? (
        <section className={tab === "grafer" ? "space-y-2" : "hidden"} hidden={tab !== "grafer"}>
          <p className="text-xs text-slate-500">
            Tidsserier fra FIT-filen
            <InfoTooltip metric="fit_data" />
          </p>
          {details.isError ? (
            <ErrorState title="Kunne ikke hente aktivitetsdetaljene akkurat nå." onRetry={() => details.refetch()} />
          ) : (
            <ActivityDetailsCharts detailsState={detailsState} detailsData={details.data || []} highlight={segmentHighlight} />
          )}
        </section>
      ) : null}

      {(tab === "analyse" || visited.analyse) ? (
        <div className={tab === "analyse" ? "space-y-4" : "hidden"} hidden={tab !== "analyse"}>
          <SectionErrorBoundary title="Øktklassifiseringen kunne ikke vises.">
            <section className="rounded-xl border border-slate-200 bg-white px-4 py-4">
              <h2 className="text-lg font-semibold">Øktklassifisering</h2>
              <SessionClassificationReview activityId={rawId} />
              <ThresholdTimeSection activityId={rawId} />
            </section>
          </SectionErrorBoundary>
          <SectionErrorBoundary title="Tilbakemeldingen kunne ikke vises.">
            <section className="rounded-xl border border-slate-200 bg-white px-4 py-4">
              <h2 className="text-lg font-semibold">Hvordan gikk økten?</h2>
              <SessionFeelFeedback activityId={rawId} />
            </section>
          </SectionErrorBoundary>
          <SectionErrorBoundary title="Kvalitet og gjennomføring kunne ikke vises.">
            <section className="rounded-xl border border-slate-200 bg-white px-4 py-4">
              <h2 className="text-lg font-semibold">Kvalitet og gjennomføring</h2>
              <ActivityAnalytics activityId={id} />
            </section>
          </SectionErrorBoundary>
          <SectionErrorBoundary title="Miljøjusteringen kunne ikke vises.">
            <ActivityAdjustmentNote activityId={rawId} />
          </SectionErrorBoundary>
          <ExpandableSection title="Hvor belastende var økten?">
            <p className="text-sm text-slate-700">
              Restitusjonsbehov vurderes via HRV og belastning.{" "}
              <Link href="/analyse/restitusjon" className="underline">Åpne restitusjon i analyse</Link>
            </p>
          </ExpandableSection>
          <ExpandableSection title="Betydning for treningsplanen">
            <p className="text-sm text-slate-700">
              Se «Siden sist» på I dag etter synkronisering.{" "}
              <Link href="/" className="underline">Tilbake til I dag</Link>
            </p>
          </ExpandableSection>
        </div>
      ) : null}

      {(tab === "compare" || visited.compare) ? (
        <div className={tab === "compare" ? "space-y-4" : "hidden"} hidden={tab !== "compare"}>
          <SectionErrorBoundary title="Rutetreff kunne ikke vises.">
            <RouteMatchesCard
              activityId={rawId}
              onCompare={(ids) => {
                setRouteComparisonIds(ids);
                replaceParams({ comparisonIds: ids.join(",") || null, tab: "compare" });
              }}
            />
          </SectionErrorBoundary>
          <SectionErrorBoundary title="Sammenlignbare økter kunne ikke vises.">
            <ComparableSessionsSection
              activityId={rawId}
              currentDetails={details.data || []}
              currentDetailsState={detailsState}
              requestedComparisonIds={routeComparisonIds}
            />
          </SectionErrorBoundary>
          <SectionErrorBoundary title="Like segmenter kunne ikke vises.">
            <ComparableSegmentsCard activityId={rawId} />
          </SectionErrorBoundary>
        </div>
      ) : null}

      {(tab === "segmenter" || visited.segmenter) ? (
        <div className={tab === "segmenter" ? "space-y-4" : "hidden"} hidden={tab !== "segmenter"}>
          <SectionErrorBoundary title="Segmentene kunne ikke vises.">
            <ActivitySegmentsCard
              activityId={rawId}
              onHover={setSegmentHighlight}
            />
          </SectionErrorBoundary>
          {segmentHighlight ? (
            <button
              type="button"
              className="rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white"
              onClick={() => openTab("grafer")}
            >
              Vis markert intervall i grafer
            </button>
          ) : null}
        </div>
      ) : null}

      {tab === "datakvalitet" ? (
        <SectionErrorBoundary title="Datakvaliteten kunne ikke vises.">
          <ActivityQualityPanel activityId={rawId} autoLoad />
        </SectionErrorBoundary>
      ) : null}
    </div>
  );
}

export default function ActivityDetailPage() {
  return (
    <Suspense fallback={<LoadingState label="Laster aktivitet…" />}>
      <ActivityDetailInner />
    </Suspense>
  );
}
