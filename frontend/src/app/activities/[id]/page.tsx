"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { useParams } from "next/navigation";
import ActivityAnalytics from "@/components/ActivityAnalytics";
import ActivityDetailsCharts from "@/components/ActivityDetailsCharts";
import dynamic from "next/dynamic";
import { ComparableSessionsSection } from "@/components/cockpit/ComparableSessionsCard";
import { ActivityAdjustmentNote } from "@/components/adjustments/EnvironmentAdjustments";
import { ActivityAchievements } from "@/components/records/ActivityAchievements";
import { ActivityQualityPanel } from "@/components/quality/ActivityQualityPanel";

const RouteMatchesCard = dynamic(
  () => import("@/components/routes/RouteMatchesCard").then((module) => module.RouteMatchesCard),
  {
    ssr: false,
    loading: () => <p className="text-sm text-slate-600" role="status">Laster løperute…</p>,
  },
);
const ActivitySegmentsCard = dynamic(
  () => import("@/components/segments/ActivitySegmentsCard").then((module) => module.ActivitySegmentsCard),
  {
    ssr: false,
    loading: () => <p className="text-sm text-slate-600" role="status">Laster segmenter…</p>,
  },
);
import { SessionClassificationReview } from "@/components/cockpit/SessionClassificationReview";
import { ThresholdTimeSection } from "@/components/cockpit/ThresholdTimeSection";
import { SessionFeelFeedback } from "@/components/cockpit/SessionFeelFeedback";
import type { AsyncLoadState } from "@/utils/metricState";

function InterpretationBlock({
  title,
  eyebrow,
  children,
}: {
  title: string;
  eyebrow: string;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
        {eyebrow}
      </p>
      <h2 className="mt-1 text-lg font-semibold text-slate-900">{title}</h2>
      <div className="mt-2 text-sm text-slate-700">{children}</div>
    </section>
  );
}

const ActivityDetailPage = () => {
  const params = useParams();
  const id = Number(params.id);
  const [detailsState, setDetailsState] = useState<AsyncLoadState>("loading");
  const [detailsData, setDetailsData] = useState<Record<string, unknown>[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [routeComparisonIds, setRouteComparisonIds] = useState<string[]>([]);
  const [segmentHighlight, setSegmentHighlight] = useState<{ start: string; end: string } | null>(null);

  useEffect(() => {
    if (!id || Number.isNaN(id)) return;

    const controller = new AbortController();

    const fetchDetails = async () => {
      setDetailsState("loading");
      setError(null);

      try {
        const response = await fetch(`/api/activities/${id}/details`, {
          signal: controller.signal,
        });

        if (response.status === 404) {
          setDetailsData([]);
          setDetailsState("missing");
          return;
        }

        if (!response.ok) {
          throw new Error(`API-feil (${response.status}): ${response.statusText}`);
        }

        const data = await response.json();
        if (!Array.isArray(data) || data.length === 0) {
          setDetailsData([]);
          setDetailsState("missing");
          return;
        }

        setDetailsData(data);
        setDetailsState("ready");
      } catch (err) {
        if (controller.signal.aborted) return;
        setDetailsState("error");
        if (err instanceof Error) setError(err.message);
        else setError("En ukjent feil oppstod ved henting av aktivitetsdetaljer");
      }
    };

    void fetchDetails();
    return () => controller.abort();
  }, [id, reloadToken]);

  if (Number.isNaN(id)) {
    return <p className="p-4 text-sm text-slate-600">Ugyldig aktivitets-ID.</p>;
  }

  return (
    <main className="mx-auto max-w-7xl space-y-4 p-4 md:p-10">
      <header>
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
          Øktdetalj
        </p>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
          Aktivitet {id}
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Tolkning først — tekniske grafer til slutt.
        </p>
        <Link href={`/avspilling/${id}`} className="mt-2 inline-flex rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white">
          Spill av løpetur
        </Link>
        <ActivityAdjustmentNote activityId={String(id)} />
        <div className="mt-3">
          <ActivityAchievements activityId={String(id)} />
        </div>
      </header>

      <InterpretationBlock eyebrow="Hva var denne økten?" title="Øktklassifisering">
        <SessionClassificationReview activityId={String(id)} />
        <ThresholdTimeSection activityId={String(id)} />
      </InterpretationBlock>

      <InterpretationBlock eyebrow="Hvordan føltes økten?" title="Subjektiv feedback">
        <SessionFeelFeedback activityId={String(id)} />
      </InterpretationBlock>

      <InterpretationBlock eyebrow="How well did it go?" title="Session quality & execution">
        <ActivityAnalytics activityId={id} />
      </InterpretationBlock>

      <InterpretationBlock eyebrow="Segmenter" title="Segmenter på denne løpeturen">
        <ActivitySegmentsCard activityId={String(id)} onHover={setSegmentHighlight} />
      </InterpretationBlock>

      <ActivityQualityPanel activityId={String(id)} />

      <InterpretationBlock eyebrow="Samme løperute" title="Samme løperute">
        <RouteMatchesCard
          activityId={String(id)}
          onCompare={(activityIds) => setRouteComparisonIds(activityIds)}
        />
      </InterpretationBlock>

      <InterpretationBlock eyebrow="How did it compare?" title="Comparable sessions">
        <ComparableSessionsSection
          activityId={String(id)}
          currentDetails={detailsData}
          currentDetailsState={detailsState}
          requestedComparisonIds={routeComparisonIds}
        />
      </InterpretationBlock>

      <InterpretationBlock eyebrow="What did it cost?" title="Recovery cost">
        <p>
          Restitusjonskostnad vurderes via HRV/belastning.{" "}
          <Link
            href="/analyse?tab=utvikling&metrics=cardio.hrv_7d,fitness.atl"
            className="underline"
          >
            Åpne restitusjon i analyse
          </Link>
        </p>
      </InterpretationBlock>

      <InterpretationBlock eyebrow="What does it mean?" title="Plan / recommendation impact">
        <p>
          Se «Since last update» på I dag etter sync.{" "}
          <Link href="/" className="underline">
            Tilbake til I dag
          </Link>
        </p>
      </InterpretationBlock>

      {detailsState === "loading" ? (
        <p className="p-1 text-sm text-slate-600" role="status">Laster FIT-detaljer…</p>
      ) : null}

      {detailsState === "error" ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800" role="alert">
          <p>Kunne ikke hente aktivitetsdetaljene akkurat nå.</p>
          {error ? <p className="mt-1 text-xs">{error}</p> : null}
          <button
            type="button"
            className="mt-2 text-xs font-medium underline"
            onClick={() => setReloadToken((value) => value + 1)}
          >
            Prøv igjen
          </button>
        </div>
      ) : null}

      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-slate-900">
          Tekniske grafer
          <InfoTooltip metric="fit_data" />
        </h2>
        <ActivityDetailsCharts detailsState={detailsState} detailsData={detailsData} highlight={segmentHighlight} />
      </section>
    </main>
  );
};

export default ActivityDetailPage;
