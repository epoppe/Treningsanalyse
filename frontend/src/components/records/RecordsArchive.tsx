"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import {
  EmptyState,
  ErrorState,
  FilterBar,
  LoadingState,
  PageHeader,
  ResponsiveTable,
  TabNavigation,
} from "@/components/ui/PagePrimitives";
import { parseEnum, useUrlState } from "@/hooks/useUrlState";
import {
  useRecordAge,
  useRecordCategory,
  useRecordDistances,
  useRecordHistory,
  useRecordIndexStatus,
  useRecordMatrix,
  useRecordMilestones,
  useRecordOverride,
  useRecordRanking,
  useRecordReview,
  useRebuildRecords,
  useRecordsOverview,
} from "@/hooks/useRecords";
import { formatDateNb, formatDistance, formatDuration, formatHeartRate, formatPaceFromElapsed, isValidCustomPeriod } from "@/utils/displayFormat";
import { statusLabel } from "@/utils/statusLabels";
import { RecordQualityBadge } from "./RecordQualityBadge";
import { ChangeExplanation, type ChangeExplanationPayload } from "@/components/changes/ChangeExplanation";
import { api } from "@/utils/api";

const TABS = [
  ["overview", "Oversikt"],
  ["distances", "Distanser"],
  ["durations", "Tidsperioder"],
  ["heart", "Puls"],
  ["durability", "Utholdenhet"],
  ["segments", "Ruter og segmenter"],
  ["hills", "Motbakker"],
  ["age", "Alder"],
  ["milestones", "Milepæler"],
  ["history", "Historikk"],
  ["review", "Til kontroll"],
] as const;

const PERIODS = [
  ["ALL_TIME", "Personlig rekord"],
  ["CALENDAR_YEAR", "Årsbeste"],
  ["PREVIOUS_CALENDAR_YEAR", "Forrige år"],
  ["LAST_30_DAYS", "Siste 30 dager"],
  ["LAST_90_DAYS", "Siste 90 dager"],
  ["LAST_180_DAYS", "Siste 180 dager"],
  ["LAST_365_DAYS", "Siste 365 dager"],
  ["LAST_2_YEARS", "Siste 2 år"],
  ["LAST_5_YEARS", "Siste 5 år"],
  ["CUSTOM_PERIOD", "Egendefinert"],
] as const;

const RANKING_MODES = [
  ["BEST_PER_ACTIVITY", "Beste per aktivitet"],
  ["BEST_PER_DAY", "Beste per dag"],
  ["DISTINCT_EFFORTS", "Ulike gjennomføringer"],
] as const;

const TAB_IDS = TABS.map(([id]) => id);
const PERIOD_IDS = PERIODS.map(([id]) => id);

function replayHref(activityId: string | number, start?: number | null, end?: number | null) {
  if (start == null || end == null || !(end > start)) return `/avspilling/${activityId}`;
  return `/avspilling/${activityId}?start=${start}&end=${end}`;
}

function compareHref(activityId: string | number, distanceM?: number | null) {
  const params = new URLSearchParams({ tab: "compare", referenceId: String(activityId) });
  if (distanceM != null) params.set("distance", String(Math.round(distanceM)));
  return `/activities/${activityId}?${params.toString()}`;
}

export function RecordsArchive() {
  const { get, replaceParams, pushParams } = useUrlState();
  const tab = parseEnum(get("tab"), TAB_IDS, "overview");
  const period = parseEnum(get("period"), PERIOD_IDS, "ALL_TIME");
  const dateFrom = get("dateFrom") || "";
  const dateTo = get("dateTo") || "";
  const quality = get("quality") || "";
  const rankingMode = parseEnum(get("sort"), RANKING_MODES.map(([id]) => id), "BEST_PER_ACTIVITY");
  const selected = get("distance") ? `dist_${get("distance")}` : get("record") || null;
  const matrixBy = get("matrix") === "age" ? "age" : "year";
  const matrixView = get("view") === "pct" ? "pct" : "absolute";
  const customReady = period !== "CUSTOM_PERIOD" || isValidCustomPeriod(dateFrom, dateTo);
  const showQuality = tab === "distances" || tab === "overview";
  const showRanking = Boolean(selected) && (tab === "distances" || tab === "history" || tab === "overview");

  const overview = useRecordsOverview(tab === "overview");
  const distances = useRecordDistances(period, dateFrom, dateTo, quality, tab === "overview" || tab === "distances" || tab === "history");
  const durations = useRecordCategory("/records/durations", period, dateFrom, dateTo, tab === "durations");
  const heart = useRecordCategory("/records/heart-rate", period, dateFrom, dateTo, tab === "heart");
  const durability = useRecordCategory("/records/durability", period, dateFrom, dateTo, tab === "durability");
  const segments = useRecordCategory("/records/segments", period, dateFrom, dateTo, tab === "segments" || tab === "hills");
  const age = useRecordAge(tab === "age");
  const milestones = useRecordMilestones(tab === "milestones");
  const review = useRecordReview(tab === "review");
  const history = useRecordHistory(selected, tab === "history" && Boolean(selected));
  const ranking = useRecordRanking(selected, rankingMode, period, dateFrom, dateTo, showRanking);
  const matrix = useRecordMatrix(matrixBy, tab === "history");
  const index = useRecordIndexStatus(true);
  const rebuild = useRebuildRecords();
  const override = useRecordOverride();
  const [recordChange, setRecordChange] = useState<ChangeExplanationPayload | null>(null);
  useEffect(() => {
    api.getRecentChanges({ result_type: "record" }).then((payload) => {
      setRecordChange((payload.rows || [])[0] || null);
    }).catch(() => setRecordChange(null));
  }, []);

  const favoriteRows = useMemo(() => {
    const favorites = new Set((overview.data?.favorite_distances_m || []).map((value: number) => Number(value)));
    return (distances.data?.rows || []).filter((row: any) => favorites.has(Number(row.distance_m)));
  }, [distances.data, overview.data]);

  const selectedRow = (distances.data?.rows || []).find((row: any) => row.record_definition_id === selected);
  const selectedRecord = selectedRow?.personal_record;
  const selectedDistance = selected?.startsWith("dist_") ? selected.replace("dist_", "") : "";

  const setTab = (next: string) => pushParams({ tab: next === "overview" ? null : next });

  return (
    <div className="mx-auto max-w-6xl space-y-4 px-0 py-1">
      <PageHeader
        eyebrow="Mer"
        title="Mine rekorder"
        description="Observerte prestasjoner med sporbar aktivitet og tidsintervall. Modelljusterte verdier holdes separat."
      />
      <ChangeExplanation change={recordChange} />

      <FilterBar>
        {PERIODS.map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={`rounded px-2 py-1 text-sm ${period === id ? "bg-slate-900 text-white" : "bg-slate-100"}`}
            onClick={() => replaceParams({ period: id === "ALL_TIME" ? null : id })}
          >
            {label}
          </button>
        ))}
        {showQuality ? (
          <select
            className="rounded border px-2 py-1 text-sm"
            value={quality}
            aria-label="Kvalitetsfilter"
            onChange={(event) => replaceParams({ quality: event.target.value || null })}
          >
            <option value="">Alle godkjente</option>
            <option value="AUTO_ACCEPTED">{statusLabel("AUTO_ACCEPTED")}</option>
            <option value="VERIFIED">{statusLabel("VERIFIED")}</option>
          </select>
        ) : null}
        {showRanking ? (
          <select
            className="rounded border px-2 py-1 text-sm"
            value={rankingMode}
            aria-label="Rangeringsmodus"
            onChange={(event) => replaceParams({ sort: event.target.value })}
          >
            {RANKING_MODES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        ) : null}
        <button type="button" className="rounded border px-2 py-1 text-sm" onClick={() => rebuild.mutate()} disabled={rebuild.isPending}>
          Analyser historikk
        </button>
        <span className="text-xs text-slate-500">
          Indeks: {statusLabel(index.data?.status) || "ukjent"}
          {index.data?.remaining != null ? ` · gjenstår ${index.data.remaining}` : ""}
        </span>
      </FilterBar>
      {period === "CUSTOM_PERIOD" ? (
        <div className="flex flex-wrap gap-2 text-sm">
          <label>
            Fra
            <input type="date" className="ml-2 rounded border px-2 py-1" value={dateFrom} onChange={(event) => replaceParams({ dateFrom: event.target.value || null })} />
          </label>
          <label>
            Til
            <input type="date" className="ml-2 rounded border px-2 py-1" value={dateTo} onChange={(event) => replaceParams({ dateTo: event.target.value || null })} />
          </label>
          {!customReady ? <p className="w-full text-xs text-amber-800">Velg gyldig start- og sluttdato i riktig rekkefølge.</p> : null}
        </div>
      ) : null}
      <p className="text-xs text-slate-500">
        {period === "ALL_TIME"
          ? "Viser personlig rekord gjennom hele historikken."
          : "Viser beste resultat i valgt periode. Rangering følger samme periode når en distanse er valgt."}
      </p>

      <TabNavigation tabs={TABS.map(([id, label]) => ({ id, label }))} value={tab} onChange={setTab} label="Rekordfaner" />

      {tab === "overview" ? (
        overview.isLoading || distances.isLoading ? <LoadingState label="Laster rekordoversikt…" /> : null
      ) : null}
      {tab === "overview" && (overview.isError || distances.isError) ? (
        <ErrorState title="Kunne ikke laste rekordoversikten." onRetry={() => { void overview.refetch(); void distances.refetch(); }} />
      ) : null}

      {tab === "overview" && overview.data ? (
        <section className="grid gap-2 sm:grid-cols-3">
          <Stat label="Gjeldende distanserekorder" value={overview.data?.current_record_count} metric="record_personal" loading={overview.isLoading} />
          <Stat label="Nye rekorder i år" value={overview.data?.new_records_this_year} metric="record_year" loading={overview.isLoading} />
          <Stat label="Nye siste 90 dager" value={overview.data?.new_records_last_90_days} metric="record_90" loading={overview.isLoading} />
          <Stat label="Til kontroll" value={overview.data?.review_count} metric="record_review" loading={overview.isLoading} />
          <div className="rounded border p-3 text-sm sm:col-span-2">
            <div className="font-medium">Siste personlige rekord</div>
            <div>{overview.data?.last_record ? `${overview.data.last_record.record_definition_id} · ${formatDateNb(overview.data.last_record.date)}` : "Ingen rekord indeksert ennå."}</div>
            <p className="mt-2 text-xs text-slate-500">{overview.data?.adjusted_records?.reason} <InfoTooltip metric="record_adjusted" /></p>
            {overview.data?.next_milestone ? (
              <p className="mt-1 text-xs text-slate-500">
                Nærmeste åpne milepæl: {overview.data.next_milestone.distance_m} m {overview.data.next_milestone.comparison === "UNDER" ? "under" : "under eller lik"} {formatDuration(overview.data.next_milestone.threshold_seconds)}
              </p>
            ) : null}
          </div>
        </section>
      ) : null}

      {(tab === "distances" || tab === "overview") && distances.data ? (
        <DistanceTable
          rows={tab === "overview" ? favoriteRows : distances.data?.rows || []}
          onSelect={(id, distanceM) => replaceParams({ record: id, distance: String(Math.round(distanceM)) })}
        />
      ) : null}
      {tab === "distances" && distances.isLoading ? <LoadingState label="Laster distanserekorder…" /> : null}
      {tab === "distances" && distances.isError ? <ErrorState title="Kunne ikke laste distanserekorder." onRetry={() => distances.refetch()} /> : null}
      {tab === "distances" && distances.data && !(distances.data.rows || []).length ? <EmptyState title="Ingen rekorder i valgt periode." /> : null}

      {selectedRecord && (tab === "distances" || tab === "overview" || tab === "history") ? (
        <RecordDetail record={selectedRecord} ranking={ranking.data?.rows || []} rankingLoading={ranking.isLoading} period={period} />
      ) : null}

      {tab === "durations" ? <CategoryBlock query={durations} valueKey="distance" /> : null}
      {tab === "heart" ? (
        <div className="space-y-3">
          <p className="text-sm text-slate-600">Pulsbegrensede rekorder bruker tidsvektet snittpuls. <InfoTooltip metric="record_hr_cap" /></p>
          {heart.isLoading ? <LoadingState /> : null}
          {heart.isError ? <ErrorState title="Kunne ikke laste pulsrekorder." onRetry={() => heart.refetch()} /> : null}
          {heart.data ? (
            <>
              <SimpleTable rows={heart.data?.heart_rate_cap?.rows || []} />
              <SimpleTable rows={heart.data?.lowest_hr?.rows || []} />
            </>
          ) : null}
        </div>
      ) : null}
      {tab === "durability" ? (
        <div className="space-y-3">
          <p className="text-sm text-slate-600">Utholdenhetsrekorder krever tidligere belastning i samme økt. <InfoTooltip metric="record_durability" /></p>
          {durability.isLoading ? <LoadingState /> : null}
          {durability.isError ? <ErrorState title="Kunne ikke laste utholdenhetsrekorder." onRetry={() => durability.refetch()} /> : null}
          {durability.data ? (
            <>
              <SimpleTable rows={durability.data?.durability?.rows || []} />
              <SimpleTable rows={durability.data?.closing?.rows || []} />
            </>
          ) : null}
        </div>
      ) : null}
      {tab === "segments" ? (
        <div className="space-y-3">
          {segments.isLoading ? <LoadingState /> : null}
          {segments.isError ? <ErrorState title="Kunne ikke laste segmentrekorder." onRetry={() => segments.refetch()} /> : null}
          {segments.data ? (
            <>
              <SimpleTable rows={segments.data?.segments?.rows || []} />
              <SimpleTable rows={segments.data?.routes?.rows || []} />
            </>
          ) : null}
        </div>
      ) : null}
      {tab === "hills" ? <CategoryBlock query={segments} rows={segments.data?.hills?.rows || []} /> : null}
      {tab === "age" ? (
        <section className="space-y-2 text-sm">
          <p>Aldersbestemt rekord <InfoTooltip metric="record_age" /></p>
          {age.isLoading ? <LoadingState label="Laster aldersdata…" /> : null}
          {age.isError ? <ErrorState title="Kunne ikke laste aldersrekorder." onRetry={() => age.refetch()} /> : null}
          {age.data && !age.data.available ? <p>{age.data.reason === "birth_date_missing" ? "Fødselsdato mangler." : (age.data.reason || "Aldersdata er ikke tilgjengelig.")}</p> : null}
          {age.data?.available ? (
            <ul className="space-y-1">
              {(age.data.by_age || []).slice(0, 30).map((row: any) => (
                <li key={`${row.distance_m}-${row.age}`}>{row.distance_m} m som {row.age}-åring: {formatDuration(row.best?.elapsed_seconds)}</li>
              ))}
            </ul>
          ) : null}
          <p className="text-xs text-slate-500">{age.data?.age_grading?.reason}</p>
          <BirthDateForm />
        </section>
      ) : null}
      {tab === "milestones" ? (
        milestones.isLoading ? <LoadingState /> : (
          <ul className="space-y-1 text-sm">
            {(milestones.data?.rows || []).map((row: any) => (
              <li key={row.milestone_id}>
                {row.distance_m} m {row.comparison === "UNDER" ? "under" : "under eller lik"} {formatDuration(row.threshold_seconds)}:
                {row.achieved ? ` ${formatDateNb(row.date)}` : " ikke nådd"}
                {row.uncertain ? " · usikker presisjon" : ""}
              </li>
            ))}
          </ul>
        )
      ) : null}
      {tab === "history" ? (
        <section className="space-y-2">
          <p className="text-sm">Rekordprogresjon <InfoTooltip metric="record_progression" /></p>
          <select
            className="rounded border px-2 py-1 text-sm"
            value={selected || ""}
            onChange={(event) => {
              const id = event.target.value;
              const distance = id.startsWith("dist_") ? id.replace("dist_", "") : null;
              replaceParams({ record: id || null, distance });
            }}
          >
            <option value="">Velg rekord</option>
            {(distances.data?.rows || []).map((row: any) => (
              <option key={row.record_definition_id} value={row.record_definition_id}>{row.label}</option>
            ))}
          </select>
          {!selected ? <EmptyState title="Velg en distanse for å se historikk." description="Historikk og matrise lastes først når en rekord er valgt." /> : null}
          {selected && history.isLoading ? <LoadingState label="Laster historikk…" /> : null}
          {history.data ? (
            <>
              <HistoryChart points={history.data?.points || []} progression={history.data?.progression || []} />
              <ol className="space-y-1 text-sm">
                {(history.data?.progression || []).map((step: any) => (
                  <li key={step.candidate_id}>
                    {formatDateNb(step.date)}: {formatDuration(step.value)}
                    {step.improvement ? ` · forbedring ${step.improvement.toFixed(1).replace(".", ",")} s` : " · første kvalifiserte resultat"}
                    {step.activity_id ? (
                      <>
                        {" · "}
                        <Link className="underline" href={`/activities/${step.activity_id}`}>Åpne aktivitet</Link>
                      </>
                    ) : null}
                  </li>
                ))}
              </ol>
            </>
          ) : null}
          <div className="flex gap-2 text-sm">
            <button type="button" className={`rounded px-2 py-1 ${matrixBy === "year" ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => replaceParams({ matrix: "year" })}>År</button>
            <button type="button" className={`rounded px-2 py-1 ${matrixBy === "age" ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => replaceParams({ matrix: "age" })}>Alder</button>
            <button type="button" className={`rounded px-2 py-1 ${matrixView === "absolute" ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => replaceParams({ view: "absolute" })}>Tider</button>
            <button type="button" className={`rounded px-2 py-1 ${matrixView === "pct" ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => replaceParams({ view: "pct" })}>Prosent av rekord</button>
          </div>
          {matrix.isLoading ? <LoadingState label="Laster matrise…" /> : <MatrixTable data={matrix.data} view={matrixView} />}
        </section>
      ) : null}
      {tab === "review" ? (
        review.isLoading ? <LoadingState /> : (
          <ul className="space-y-2 text-sm">
            {(review.data?.rows || []).map((row: any) => (
              <li key={row.candidate_id} className="rounded border p-2">
                <div>{row.name} · {formatDuration(row.elapsed_seconds)} · {formatDateNb(row.date)}</div>
                <div className="text-xs text-slate-500">{(row.quality_flags || []).map((flag: string) => statusLabel(flag)).join(", ")}</div>
                <div className="mt-1 flex flex-wrap gap-2">
                  <button type="button" className="rounded border px-2 py-0.5" onClick={() => override.mutate({ candidateId: row.candidate_id, action: "approve" })}>Godkjenn</button>
                  <button type="button" className="rounded border px-2 py-0.5" onClick={() => override.mutate({ candidateId: row.candidate_id, action: "reject" })}>Avvis</button>
                  <button type="button" className="rounded border px-2 py-0.5" onClick={() => override.mutate({ candidateId: row.candidate_id, action: "document_test" })}>Dokumentert test</button>
                  <button type="button" className="rounded border px-2 py-0.5" onClick={() => override.mutate({ candidateId: row.candidate_id, action: "reset" })}>Tilbakestill</button>
                  <Link className="underline" href={`/activities/${row.activity_id}`}>Åpne aktivitet</Link>
                </div>
              </li>
            ))}
          </ul>
        )
      ) : null}
      {selectedDistance && tab === "history" ? <p className="sr-only">Valgt distanse {selectedDistance} meter</p> : null}
    </div>
  );
}

function CategoryBlock({ query, valueKey, rows }: { query: { isLoading: boolean; isError: boolean; data?: any; refetch: () => void }; valueKey?: string; rows?: any[] }) {
  if (query.isLoading) return <LoadingState />;
  if (query.isError) return <ErrorState title="Kunne ikke laste rekorder." onRetry={() => query.refetch()} />;
  return <SimpleTable rows={rows || query.data?.rows || []} valueKey={valueKey} />;
}

function Stat({ label, value, metric, loading }: { label: string; value?: number; metric: string; loading?: boolean }) {
  return (
    <div className="rounded border p-3">
      <div className="text-xs text-slate-500">{label} <InfoTooltip metric={metric} /></div>
      <div className="text-xl font-semibold">{loading ? "–" : (value ?? "–")}</div>
    </div>
  );
}

function DistanceTable({ rows, onSelect }: { rows: any[]; onSelect: (id: string, distanceM: number) => void }) {
  return (
    <ResponsiveTable>
      <table className="min-w-full text-left text-sm">
        <thead>
          <tr className="border-b text-xs text-slate-500">
            <th className="sticky left-0 bg-white py-2 pr-3">Distanse</th>
            <th className="py-2 pr-3">Personlig rekord <InfoTooltip metric="record_personal" /></th>
            <th className="py-2 pr-3">Dato</th>
            <th className="py-2 pr-3">Årsbeste <InfoTooltip metric="record_year" /></th>
            <th className="py-2 pr-3">Beste 90 dager</th>
            <th className="py-2 pr-3">Forskjell</th>
            <th className="py-2 pr-3">Tempo</th>
            <th className="py-2 pr-3">Puls</th>
            <th className="py-2 pr-3">Kvalitet</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.record_definition_id} className="border-b">
              <td className="sticky left-0 bg-white py-2 pr-3">
                <button type="button" className="underline" onClick={() => onSelect(row.record_definition_id, row.distance_m)}>{row.label}</button>
              </td>
              <td className="py-2 pr-3">{formatDuration(row.personal_record?.elapsed_seconds)}</td>
              <td className="py-2 pr-3">{formatDateNb(row.personal_record?.date)}</td>
              <td className="py-2 pr-3">{formatDuration(row.year_best?.elapsed_seconds)}</td>
              <td className="py-2 pr-3">{formatDuration(row.best_90_days?.elapsed_seconds)}</td>
              <td className="py-2 pr-3">{row.gap_to_record_seconds == null ? "–" : `${row.gap_to_record_seconds.toFixed(1).replace(".", ",")} s`}</td>
              <td className="py-2 pr-3">{formatPaceFromElapsed(row.personal_record?.elapsed_seconds, row.distance_m)}</td>
              <td className="py-2 pr-3">{formatHeartRate(row.personal_record?.average_hr)}</td>
              <td className="py-2 pr-3"><RecordQualityBadge status={row.personal_record?.quality_status} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </ResponsiveTable>
  );
}

function RecordDetail({ record, ranking, rankingLoading, period }: { record: any; ranking: any[]; rankingLoading: boolean; period: string }) {
  return (
    <section className="space-y-2 rounded border p-3 text-sm">
      <h2 className="font-medium">{record.name}</h2>
      <p>
        {formatDuration(record.elapsed_seconds)} · {formatDateNb(record.date)} · intervall {record.start_distance_m == null || record.end_distance_m == null ? "ikke registrert" : `${Math.round(record.start_distance_m)}–${Math.round(record.end_distance_m)} m`}
      </p>
      <p className="text-xs text-slate-500">
        Kilde {record.source_type} · tidsgrunnlag {record.time_basis} · algoritme {record.algorithm_version}
      </p>
      <div className="flex flex-wrap gap-3">
        <Link className="underline" href={`/activities/${record.activity_id}`}>Åpne aktivitet</Link>
        <Link className="underline" href={compareHref(record.activity_id, record.distance_m)}>Sammenlign</Link>
        <Link className="underline" href={replayHref(record.activity_id, record.start_distance_m, record.end_distance_m)}>Spill av</Link>
      </div>
      <p className="text-xs text-slate-500">{period === "ALL_TIME" ? "Rangering gjennom hele historikken." : "Rangering innenfor valgt periode."}</p>
      {rankingLoading ? <LoadingState label="Laster rangering…" /> : (
        <ol className="space-y-1">
          {ranking.slice(0, 10).map((row) => (
            <li key={row.candidate_id}>
              #{row.rank} {formatDuration(row.elapsed_seconds)} · {formatDateNb(row.date)}
              {row.activity_id ? <> · <Link className="underline" href={`/activities/${row.activity_id}`}>Åpne</Link></> : null}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function SimpleTable({ rows, valueKey }: { rows: any[]; valueKey?: string }) {
  return (
    <ResponsiveTable>
      <table className="min-w-full text-left text-sm">
        <thead>
          <tr className="border-b text-xs text-slate-500">
            <th className="sticky left-0 bg-white py-2 pr-3">Kategori</th>
            <th className="py-2 pr-3">Beste</th>
            <th className="py-2 pr-3">Dato</th>
            <th className="py-2 pr-3">Antall</th>
          </tr>
        </thead>
        <tbody>
          {rows.filter((row) => row.best).map((row) => (
            <tr key={row.record_definition_id} className="border-b">
              <td className="sticky left-0 bg-white py-2 pr-3">{row.name}</td>
              <td className="py-2 pr-3">{valueKey === "distance" ? formatDistance(row.best.distance_m) : formatDuration(row.best.elapsed_seconds)}</td>
              <td className="py-2 pr-3">{formatDateNb(row.best.date)}</td>
              <td className="py-2 pr-3">{row.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </ResponsiveTable>
  );
}

function HistoryChart({ points, progression }: { points: any[]; progression: any[] }) {
  if (!points.length) return <p className="text-sm text-slate-600">Ingen kvalifiserte prestasjoner.</p>;
  const values = points.map((point) => point.metric_value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(1, max - min);
  const dates = points.map((point) => Date.parse(point.date));
  const minDate = Math.min(...dates);
  const maxDate = Math.max(...dates);
  const dateSpan = Math.max(1, maxDate - minDate);
  const xOf = (iso: string) => 20 + ((Date.parse(iso) - minDate) / dateSpan) * 600;
  const yOf = (value: number) => 20 + ((max - value) / span) * 140;
  return (
    <svg viewBox="0 0 640 180" className="h-44 w-full rounded border bg-white" role="img" aria-label="Rekordhistorikk">
      {points.map((point) => (
        <circle key={point.candidate_id} cx={xOf(point.date)} cy={yOf(point.metric_value)} r="3" fill="#0f172a">
          <title>{`${formatDateNb(point.date)} · ${formatDuration(point.elapsed_seconds)} · ${statusLabel(point.quality_status)}`}</title>
        </circle>
      ))}
      {progression.map((step) => (
        <circle key={step.candidate_id} cx={xOf(step.date)} cy={yOf(step.value)} r="5" fill="#0369a1">
          <title>{`${formatDateNb(step.date)} · ${formatDuration(step.value)}`}</title>
        </circle>
      ))}
    </svg>
  );
}

function MatrixTable({ data, view }: { data: any; view: string }) {
  if (!data?.available) return <p className="text-sm">{data?.reason || "Matrise utilgjengelig."}</p>;
  return (
    <ResponsiveTable>
      <table className="min-w-full text-left text-xs">
        <thead>
          <tr>
            <th className="sticky left-0 bg-white py-1 pr-2">Distanse</th>
            {(data.columns || []).map((column: any) => <th key={column} className="py-1 pr-2">{column}</th>)}
          </tr>
        </thead>
        <tbody>
          {(data.rows || []).map((row: any) => (
            <tr key={row.distance_m}>
              <td className="sticky left-0 bg-white py-1 pr-2">{row.label}</td>
              {row.cells.map((cell: any) => {
                const pct = cell.pct_of_record;
                const shade = cell.value == null ? "#f1f5f9" : `rgba(3,105,161,${Math.max(0.12, Math.min(0.7, 2 - (pct || 100) / 50))})`;
                return (
                  <td key={cell.column} className="py-1 pr-2" style={{ background: shade }} title={`${cell.count} kvalifiserte`}>
                    {cell.value == null ? "–" : view === "pct" ? `${pct?.toFixed(1).replace(".", ",")} %` : formatDuration(cell.value)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </ResponsiveTable>
  );
}

function BirthDateForm() {
  return (
    <form
      className="flex gap-2"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = event.currentTarget;
        const value = String(new FormData(form).get("birth_date") || "");
        await fetch("/api/records/profile", {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ birth_date: value }),
        });
      }}
    >
      <input name="birth_date" type="date" className="rounded border px-2 py-1" />
      <button type="submit" className="rounded border px-2 py-1">Lagre fødselsdato</button>
    </form>
  );
}
