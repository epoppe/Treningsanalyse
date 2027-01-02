"use client";

import { useEffect } from "react";
import Link from "next/link";
import { AthleteStateCard } from "@/components/cockpit/AthleteStateCard";
import { DataQualityCard } from "@/components/cockpit/DataQualityCard";
import { AnalysisBasisPanel } from "@/components/quality/AnalysisBasisPanel";
import { DevelopmentStrip, WeeklyPlanStrip } from "@/components/cockpit/WeeklyPlanStrip";
import { DayCheckForm } from "@/components/cockpit/DayCheckForm";
import { NextWorkoutCard } from "@/components/cockpit/NextWorkoutCard";
import { WhyThisWorkout } from "@/components/cockpit/WhyThisWorkout";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { formatNorwegianDate, phaseLabel, warningLabel } from "@/components/cockpit/cockpitUtils";
import { SinceLastUpdate } from "@/components/cockpit/SinceLastUpdate";
import { useCockpitSync } from "@/components/cockpit/CockpitSyncProvider";
import { InsightFeed } from "@/components/cockpit/InsightFeed";
import { ConnectionStatus } from "@/components/cockpit/ConnectionStatus";
import { useWhatChanged } from "@/hooks/useDashboard";
import { useHighlights } from "@/hooks/useAnalysisWorkspace";
import { todayKeys, useTodayDashboard, useTodayDataQuality, useTodayStatus, useTodayWeek } from "@/hooks/useTodayDashboard";
import { useMorningHealthSync } from "@/hooks/useMorningHealthSync";
import { todayApi } from "@/dashboard/todayApi";
import { useQueryClient } from "@tanstack/react-query";
import { RecentAchievements } from "@/components/records/RecentAchievements";
import { MetricCard, MetricGrid } from "@/components/ui/PagePrimitives";
import { SectionErrorBoundary } from "@/components/ui/SectionErrorBoundary";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { useLatestActivity } from "@/hooks/useActivityQueries";
import { activityDisplayName } from "@/utils/activityType";
import { formatDateNb, formatDistance, formatDuration, formatHeartRate, formatPaceFromElapsed } from "@/utils/displayFormat";
import type { TodayDashboardPayload } from "@/types/today";

function LastActivityCard() {
  const query = useLatestActivity();
  const activity = query.data;
  if (query.isLoading) return <p className="text-sm text-slate-600" role="status">Laster siste aktivitet…</p>;
  if (query.isError) {
    return (
      <AnalysisError
        title="Kunne ikke hente siste aktivitet."
        onRetry={() => query.refetch()}
      />
    );
  }
  if (!activity) return <p className="text-sm text-slate-600">Ingen aktivitet er registrert ennå.</p>;
  const treadmill = (activity.activityType?.typeKey || "").includes("treadmill");
  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-900">
          Siste aktivitet
          <InfoTooltip metric="last_activity" />
        </h2>
        <Link href={`/activities/${activity.activityId}`} className="text-sm underline">Åpne aktivitet</Link>
      </div>
      <p className="mt-1 text-sm text-slate-600">
        {formatDateNb(activity.startTimeLocal)} · {activityDisplayName(activity.activityName, activity.activityType?.typeKey)}
      </p>
      <MetricGrid>
        <MetricCard label="Distanse" value={formatDistance(activity.distance)} hint={<InfoTooltip metric="activity_distance" />} />
        <MetricCard label="Varighet" value={formatDuration(activity.duration)} hint={<InfoTooltip metric="activity_duration" />} />
        <MetricCard
          label="Tempo"
          value={treadmill ? "Usikkert" : formatPaceFromElapsed(activity.duration, activity.distance)}
          hint={<InfoTooltip metric="activity_pace" />}
        />
        <MetricCard label="Puls" value={formatHeartRate(activity.averageHR)} hint={<InfoTooltip metric="activity_hr" />} />
      </MetricGrid>
      {treadmill ? (
        <p className="mt-2 text-xs text-slate-600">
          Mølledistanse kan være usikker. Varighet og puls beholdes. Lagret varighet for siste mølleøkt er den totale tiden, ikke nødvendigvis bevegelsestid.
        </p>
      ) : null}
    </section>
  );
}

function coachingMessage(data?: TodayDashboardPayload) {
  const status = data?.coaching_status;
  if (status === "REFRESHING" || status === "MISSING" || status === "pending") {
    return "Treningsanbefalingen oppdateres.";
  }
  if (status === "STALE") {
    return "Viser siste beregning mens anbefalingen oppdateres.";
  }
  if (status === "FAILED") {
    return "Kunne ikke hente dagens anbefaling. De øvrige treningsdataene er tilgjengelige.";
  }
  if (status === "TIMEOUT") {
    return "Anbefalingen ble avbrutt etter tidsavbrudd. De øvrige treningsdataene er tilgjengelige.";
  }
  if (status === "QUEUED") {
    return "Treningsanbefalingen står i kø.";
  }
  return null;
}

export default function TodayCockpitPage() {
  const query = useTodayDashboard();
  const statusQuery = useTodayStatus();
  const queryClient = useQueryClient();
  const refetchToday = query.refetch;
  const todayStatus = query.data?.coaching_status;
  useEffect(() => {
    const next = statusQuery.data?.coaching_status;
    const nextJob = statusQuery.data?.job_id;
    const nextVersion = statusQuery.data?.data_version;
    if (!next && !nextJob) return;
    if (todayStatus === next && query.data?.job_id === nextJob && query.data?.data_version === nextVersion) return;
    void refetchToday();
  }, [query.data?.data_version, query.data?.job_id, refetchToday, statusQuery.data?.coaching_status, statusQuery.data?.data_version, statusQuery.data?.job_id, todayStatus]);

  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") void refetchToday();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [refetchToday]);
  const weekQuery = useTodayWeek();
  const qualityQuery = useTodayDataQuality();
  const whatChangedQuery = useWhatChanged(false);
  const highlights = useHighlights("1y");
  const { lastWhatChanged, postSyncSummary } = useCockpitSync();
  const data = query.data;
  const whatChanged = lastWhatChanged || whatChangedQuery.data;
  const quality = qualityQuery.data || data?.data_quality_overview;
  const qualityNeedsAttention = Boolean(
    quality && (
      quality.latest_sync?.status === "failed"
      || quality.latest_sync?.sync_status === "PARTIAL_SUCCESS"
      || quality.derived.status === "incomplete"
      || quality.derived.status === "degraded"
      || quality.activity.unverified_dates.length > 0
    ),
  );
  const asOf = data?.as_of || new Date().toISOString().slice(0, 10);
  const pendingText = coachingMessage(data);
  const hasPreviousResult = Boolean(data?.recommendation?.workout_type || data?.athlete_state);
  const updateSucceeded = data?.coaching_status === "READY" || !data?.coaching_status;
  const showingPrevious = Boolean(
    hasPreviousResult
    && (data?.coaching_status === "STALE" || data?.coaching_status === "FAILED" || data?.coaching_status === "TIMEOUT"),
  );
  const healthSync = useMorningHealthSync(data?.health_basis, data?.as_of);
  const waitingForHealth = healthSync.waiting;
  const recommendationReady = Boolean(hasPreviousResult && (updateSucceeded || showingPrevious) && !waitingForHealth);
  const previousBasis = data?.result_as_of || data?.as_of;
  const statusAligned = !statusQuery.data?.job_id || !data?.job_id || statusQuery.data.job_id === data.job_id;

  return (
    <div className="space-y-4">
      <header className="space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
            I dag
          </p>
          <ConnectionStatus online={!weekQuery.isError || Boolean(weekQuery.data) || !query.isError} asOf={asOf} />
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900 capitalize">
          {formatNorwegianDate(asOf)}
        </h1>
        {data?.training_phase?.phase ? (
          <p className="text-sm text-slate-600">
            Fase: {phaseLabel(String(data.training_phase.phase))}
            {data.goal?.target_event ? ` · Mål: ${String(data.goal.target_event)}` : ""}
            <InfoTooltip metric="training_phase" />
          </p>
        ) : null}
      </header>

      <SectionErrorBoundary title="Anbefalingen kunne ikke vises.">
        {query.isError ? (
          <AnalysisError
            title="Kunne ikke hente dagens anbefaling."
            description="De øvrige treningsdataene er tilgjengelige."
            onRetry={() => query.refetch()}
          />
        ) : null}
        {query.isLoading ? <AnalysisSkeleton className="h-64 w-full" /> : null}
        {waitingForHealth ? (
          <p className="text-sm text-slate-600" role="status">
            Henter fersk søvn, HRV og Body Battery før dagsrådet.
          </p>
        ) : null}
        {healthSync.phase === "failed" && data?.health_basis?.needs_sync ? (
          <p className="text-sm text-amber-900" role="status">
            Kunne ikke hente ferske helsedata. Rådet bygger på det som allerede er lagret.
          </p>
        ) : null}
        {pendingText && !query.isError ? (
          <p className="text-sm text-slate-600" role="status">
            {pendingText}
            {data?.last_successful_at ? ` Sist beregnet: ${formatDateNb(data.last_successful_at)}.` : ""}
          </p>
        ) : null}
        {showingPrevious && !query.isError ? (
          <p className="text-sm text-amber-900" role="status">
            Viser tidligere anbefaling
            {previousBasis ? ` for ${formatDateNb(previousBasis)}` : ""}
            {data?.last_successful_at ? `, beregnet ${formatDateNb(data.last_successful_at)}` : ""}.
            {data?.result_data_version || data?.data_version ? ` Datagrunnlag ${data.result_data_version || data.data_version}.` : ""}
            {" "}Dette er ikke en ny anbefaling for dagens situasjon.
            {!statusAligned ? " Status og lagret resultat er ikke samordnet ennå." : ""}
          </p>
        ) : null}
        {(data?.coaching_status === "FAILED" || data?.coaching_status === "TIMEOUT") && !query.isError ? (
          <button
            type="button"
            className="text-sm font-medium text-slate-900 underline"
            onClick={async () => {
              await todayApi.retry();
              await queryClient.invalidateQueries({ queryKey: todayKeys.dashboard() });
              await queryClient.invalidateQueries({ queryKey: todayKeys.status() });
            }}
          >
            Prøv igjen
          </button>
        ) : null}
        {recommendationReady && data ? <NextWorkoutCard data={data} /> : null}
        {recommendationReady && data ? (
          <details className="rounded-xl border border-slate-200 bg-white px-4 py-3">
            <summary className="cursor-pointer text-sm font-semibold text-slate-900">Se hele vurderingen</summary>
            <div className="mt-3">
              <WhyThisWorkout
                explanation={data.decision_explanation}
                fallbackReasons={data.why}
                workoutType={data.recommendation?.workout_type}
                asOfDate={data.as_of}
                data={{
                  ...data,
                  weekly_plan: weekQuery.data
                    ? {
                      week_objective: weekQuery.data.week_objective,
                      sessions: weekQuery.data.sessions,
                    }
                    : data.weekly_plan,
                }}
              />
            </div>
          </details>
        ) : null}
      </SectionErrorBoundary>

      <DayCheckForm
        existing={data?.recommendation?.day_check}
        onSaved={() => {
          void queryClient.invalidateQueries({ queryKey: todayKeys.dashboard() });
          void queryClient.invalidateQueries({ queryKey: todayKeys.status() });
        }}
      />

      <SectionErrorBoundary title="Dagsstatus kunne ikke vises.">
        {query.isLoading ? <AnalysisSkeleton className="h-28 w-full" /> : null}
        {data?.athlete_state ? <AthleteStateCard state={data.athlete_state} /> : null}
        {!query.isLoading && !data?.athlete_state && pendingText ? (
          <p className="text-sm text-slate-600" role="status">{pendingText}</p>
        ) : null}
      </SectionErrorBoundary>

      <SectionErrorBoundary title="Ukeplanen kunne ikke vises.">
        {weekQuery.isLoading ? <AnalysisSkeleton className="h-32 w-full" /> : null}
        {weekQuery.isError ? (
          <AnalysisError title="Kunne ikke hente ukeplanen." onRetry={() => weekQuery.refetch()} />
        ) : null}
        {weekQuery.data ? (
          <WeeklyPlanStrip data={{ as_of: asOf, weekly_plan: weekQuery.data }} />
        ) : null}
      </SectionErrorBoundary>

      <SectionErrorBoundary title="Siste aktivitet kunne ikke vises.">
        <LastActivityCard />
      </SectionErrorBoundary>

      <AnalysisBasisPanel analysis="today" endDate={asOf} compact />
      {qualityQuery.isLoading ? <p className="text-sm text-slate-600" role="status">Laster datakvalitet…</p> : null}
      {(qualityNeedsAttention || (data?.warnings && data.warnings.length > 0)) && quality ? (
        <DataQualityCard overview={quality} forceOpen={qualityNeedsAttention} />
      ) : null}
      {data?.warnings && data.warnings.length > 0 ? (
        <section className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          {[...new Set(data.warnings)].slice(0, 3).map((warning) => (
            <p key={warning}>{warningLabel(warning)}</p>
          ))}
        </section>
      ) : null}

      <SinceLastUpdate whatChanged={whatChanged} postSync={postSyncSummary} />
      <RecentAchievements />

      <InsightFeed data={highlights.data} />
      {data ? <DevelopmentStrip data={data} /> : null}

      {qualityQuery.isError ? (
        <AnalysisError title="Kunne ikke hente datakvalitet." onRetry={() => qualityQuery.refetch()} />
      ) : null}

      <div className="flex flex-wrap gap-3 text-sm">
        <Link href="/analyse" className="font-medium text-slate-900 underline">
          Åpne analyse
        </Link>
        <Link href="/aktiviteter" className="text-slate-600 underline">
          Se aktiviteter
        </Link>
        <Link href="/synkronisering" className="text-slate-600 underline">
          Synkroniser data
        </Link>
      </div>
    </div>
  );
}
