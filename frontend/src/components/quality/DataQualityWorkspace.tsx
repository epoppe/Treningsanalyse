"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import GarminCoveragePanel from "@/components/GarminCoveragePanel";
import { DataRepairPanel } from "@/components/quality/DataRepairPanel";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { ErrorState, LoadingState } from "@/components/ui/PagePrimitives";
import { useActivitySearch } from "@/hooks/useActivityQueries";
import {
  useDataQualityActivity,
  useDataQualityDeviations,
  useDataQualityHealth,
  useDataQualityMatrix,
  useDataQualityOverview,
  useDataQualityReadiness,
} from "@/hooks/useDataQuality";
import { formatDateNb, formatDistance, formatDuration } from "@/utils/displayFormat";
import { reasonLabel, statusLabel } from "@/utils/statusLabels";

const TABS = [
  { id: "oversikt", label: "Oversikt" },
  { id: "historikk", label: "Historisk dekning" },
  { id: "aktiviteter", label: "Aktiviteter" },
  { id: "sensorer", label: "Sensorer" },
  { id: "helse", label: "Helse og søvn" },
  { id: "grunnlag", label: "Analysegrunnlag" },
  { id: "avvik", label: "Avvik" },
  { id: "tiltak", label: "Anbefalte tiltak" },
] as const;

type InnerTab = (typeof TABS)[number]["id"];

function pct(value: number | null | undefined) {
  if (value === null || value === undefined) return "ikke relevant";
  return `${value.toFixed(1)} %`;
}

function heatColor(value: number | null | undefined, eligible: number, unknown: number) {
  if (unknown > 0 && eligible <= 0) return "bg-violet-200 text-slate-800";
  if (eligible <= 0 || value === null || value === undefined) return "bg-slate-200 text-slate-600";
  if (value >= 90) return "bg-emerald-600 text-white";
  if (value >= 70) return "bg-emerald-300 text-slate-900";
  if (value >= 40) return "bg-amber-300 text-slate-900";
  return "bg-rose-400 text-slate-900";
}

export function DataQualityWorkspace() {
  const [tab, setTab] = useState<InnerTab>("oversikt");
  const [grain, setGrain] = useState("year");
  const [valueMode, setValueMode] = useState("coverage");
  const [severity, setSeverity] = useState("");
  const [action, setAction] = useState("");
  const [sortKey, setSortKey] = useState("severity");
  const [selectedCell, setSelectedCell] = useState<string | null>(null);
  const [selectedAnalysis, setSelectedAnalysis] = useState<string | null>(null);
  const [activityId, setActivityId] = useState("");
  const [activityQuery, setActivityQuery] = useState("");
  const [manualId, setManualId] = useState("");
  const activitySearch = useActivitySearch(activityQuery, tab === "aktiviteter");
  const selectedActivityId = activityId || (/^\d+$/.test(manualId) ? manualId : "");
  const activityQualityQuery = useDataQualityActivity(selectedActivityId, tab === "aktiviteter" && Boolean(selectedActivityId));
  const activityQuality = (activityQualityQuery.data || null) as Record<string, unknown> | null;
  const overview = useDataQualityOverview(tab === "oversikt" || tab === "aktiviteter" || tab === "sensorer" || tab === "tiltak");
  const matrix = useDataQualityMatrix(tab === "historikk", grain, valueMode);
  const health = useDataQualityHealth(tab === "helse");
  const readiness = useDataQualityReadiness(tab === "grunnlag" || tab === "oversikt");
  const deviations = useDataQualityDeviations(tab === "avvik" || tab === "tiltak", severity, action);

  const metrics = (overview.data as { metrics?: Array<Record<string, unknown>> } | undefined)?.metrics || [];
  const selected = useMemo(() => {
    if (!selectedCell || !matrix.data) return null;
    const [period, metricId] = selectedCell.split("|");
    return ((matrix.data as { cells?: Array<Record<string, unknown>> }).cells || []).find(
      (cell) => cell.period === period && cell.metric_id === metricId,
    );
  }, [matrix.data, selectedCell]);
  const analyses = ((readiness.data as { analyses?: Array<Record<string, unknown>> } | undefined)?.analyses || []);
  const selectedReady = analyses.find((row) => row.analysis_id === selectedAnalysis) || null;
  const deviationItems = useMemo(() => {
    const items = [...(((deviations.data as { items?: Array<Record<string, unknown>> } | undefined)?.items) || [])];
    items.sort((left, right) => String(left[sortKey] || "").localeCompare(String(right[sortKey] || "")));
    return items;
  }, [deviations.data, sortKey]);

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">
        Lokal oversikt over datadekning, gyldighet og analysegrunnlag. Vanlig visning starter ingen Garmin-nedlasting.
      </p>
      <DataRepairPanel />
      <nav className="flex max-w-full gap-1 overflow-x-auto border-b border-slate-200" aria-label="Datakvalitetsfaner">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === item.id ? "border-slate-900 text-slate-900" : "border-transparent text-slate-500"}`}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {tab === "oversikt" ? (
        <section className="space-y-3">
          {overview.isLoading ? <p>Laster oversikt…</p> : null}
          {overview.isError ? <p>Kunne ikke laste datakvalitet.</p> : null}
          {overview.data ? (
            <>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <Stat label="Analyserte aktiviteter" value={(overview.data as { activity_count: number }).activity_count} />
                <Stat label="Relevante løpeaktiviteter" value={(overview.data as { running_count: number }).running_count} />
                <Stat label="Aktivitetsdager" value={(overview.data as { activity_days: number }).activity_days} />
                <Stat label="Vesentlige avvik" value={(overview.data as { deviation_count: number }).deviation_count} />
                <Stat label="Analyser med godt grunnlag" value={(overview.data as { readiness_counts: { ready: number } }).readiness_counts.ready} />
                <Stat label="Analyser med begrensninger" value={(overview.data as { readiness_counts: { limited: number } }).readiness_counts.limited} />
              </div>
              <p className="text-xs text-slate-500">
                Sist oppdatert {(overview.data as { updated_at?: string }).updated_at}. Dekning og gyldighet vises separat.
                <InfoTooltip metric="data_coverage" />
                <InfoTooltip metric="data_validity" />
              </p>
              <MetricTable metrics={metrics} />
              <GarminCoveragePanel
                onStartJob={async (starter) => {
                  await starter();
                }}
              />
            </>
          ) : null}
        </section>
      ) : null}

      {tab === "historikk" ? (
        <section className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {["year", "quarter", "month"].map((item) => (
              <button key={item} type="button" className="rounded border px-2 py-1 text-sm" onClick={() => setGrain(item)}>
                {item === "year" ? "År" : item === "quarter" ? "Kvartal" : "Måned"}
              </button>
            ))}
            {["coverage", "validity", "count"].map((item) => (
              <button key={item} type="button" className="rounded border px-2 py-1 text-sm" onClick={() => setValueMode(item)}>
                {item === "coverage" ? "Datadekning" : item === "validity" ? "Gyldighet" : "Antall observasjoner"}
              </button>
            ))}
          </div>
          {matrix.data ? (
            <Heatmap
              data={matrix.data as { periods: string[]; metrics: string[]; cells: Array<Record<string, unknown>> }}
              onSelect={setSelectedCell}
            />
          ) : (
            <p>Laster historisk dekning…</p>
          )}
          {selected ? (
            <div className="rounded border border-slate-200 p-3 text-sm">
              <p>{String(selected.metric_id)} · {String(selected.period)}</p>
              <p>Relevante: {String(selected.eligible_count)}</p>
              <p>Tilgjengelige: {String(selected.available_count)}</p>
              <p>Gyldige: {String(selected.valid_count)}</p>
              <p>Manglende: {String(selected.missing_count)}</p>
              <p>Dekning: {pct(selected.coverage_pct as number | null)}</p>
              <p>Årsak: {reasonLabel(String(selected.reason || ""))}</p>
              <button
                type="button"
                className="mt-2 underline"
                onClick={() => setTab("avvik")}
              >
                Åpne avvikslisten
              </button>
            </div>
          ) : null}
        </section>
      ) : null}

      {tab === "aktiviteter" ? (
        <section className="space-y-3">
          <MetricTable metrics={metrics.filter((row) => row.dataset === "activities" || row.dataset === "load")} />
          <div className="space-y-2">
            <label className="block text-sm">
              Søk etter aktivitet
              <input
                value={activityQuery}
                onChange={(event) => setActivityQuery(event.target.value)}
                placeholder="Navn eller del av navn"
                className="mt-1 w-full rounded border px-2 py-1 text-sm"
              />
            </label>
            {activitySearch.isLoading ? <LoadingState label="Søker etter aktiviteter…" /> : null}
            {activitySearch.isError ? <ErrorState title="Kunne ikke søke etter aktiviteter." onRetry={() => activitySearch.refetch()} /> : null}
            <ul className="space-y-1 text-sm">
              {(activitySearch.data || []).map((activity) => (
                <li key={activity.activityId}>
                  <button
                    type="button"
                    className={`w-full rounded border px-2 py-2 text-left ${selectedActivityId === activity.activityId ? "border-slate-900" : "border-slate-200"}`}
                    onClick={() => { setActivityId(activity.activityId); setManualId(""); }}
                  >
                    {formatDateNb(activity.startTimeLocal)} · {activity.activityName || "Uten navn"} · {activity.activityType?.typeKey || "aktivitet"} · {formatDistance(activity.distance)} · {formatDuration(activity.duration)}
                  </button>
                </li>
              ))}
            </ul>
            <label className="block text-sm">
              Eller oppgi aktivitets-ID
              <input
                value={manualId}
                onChange={(event) => { setManualId(event.target.value); setActivityId(""); }}
                placeholder="Aktivitets-ID"
                className="mt-1 w-full rounded border px-2 py-1 text-sm"
              />
            </label>
            {manualId && !/^\d+$/.test(manualId) ? <p className="text-sm text-rose-700">Aktivitets-ID må være et tall.</p> : null}
          </div>
          {activityQualityQuery.isLoading ? <LoadingState label="Henter aktivitetsdiagnostikk…" /> : null}
          {activityQualityQuery.isError ? <ErrorState title="Kunne ikke hente aktivitetsdiagnostikk." onRetry={() => activityQualityQuery.refetch()} /> : null}
          {selectedActivityId && !activityQualityQuery.isLoading && !activityQualityQuery.isError && !activityQuality ? (
            <p className="text-sm text-slate-600">Ingen kvalitetsdata for denne aktiviteten.</p>
          ) : null}
          {activityQuality ? <ActivityQualitySummary payload={activityQuality} /> : null}
        </section>
      ) : null}

      {tab === "sensorer" ? (
        <section className="space-y-2">
          {((overview.data as { devices?: Array<Record<string, unknown>> } | undefined)?.devices || []).map((device) => (
            <article key={String(device.device_name)} className="rounded border border-slate-200 p-3 text-sm">
              <h3 className="font-medium">{String(device.device_name)}</h3>
              <p>Første bruk: {String(device.first_date || "ukjent")}</p>
              <p>Siste bruk: {String(device.last_date || "ukjent")}</p>
              <p>Aktiviteter: {String(device.activity_count)}</p>
              <p>Pulsdekning: {pct(device.hr_coverage_pct as number)}</p>
              <p>Tilordning: {String((device.classification as { evidence?: string } | undefined)?.evidence || "UNKNOWN")}</p>
            </article>
          ))}
          <p className="text-sm text-slate-600">
            Sensortilhørighet vises som UNKNOWN når `device_name` mangler. Tidligere registrerte belter antas ikke brukt senere.
          </p>
        </section>
      ) : null}

      {tab === "helse" ? (
        <section className="space-y-2 text-sm">
          {health.data ? (
            <>
              <p>Netter med søvn: {String((health.data as { sleep_detail: { nights: number } }).sleep_detail.nights)}</p>
              <p>Netter med søvnscore: {String((health.data as { sleep_detail: { nights_with_score: number } }).sleep_detail.nights_with_score)}</p>
              <p>Netter med søvnstadier: {String((health.data as { sleep_detail: { nights_with_stages: number } }).sleep_detail.nights_with_stages)}</p>
              <p>Netter med tidspunkt: {String((health.data as { sleep_detail: { nights_with_times: number } }).sleep_detail.nights_with_times)}</p>
              <p>Netter med HRV: {String((health.data as { hrv_detail: { nights_with_hrv: number } }).hrv_detail.nights_with_hrv)}</p>
              <p>Netter med detaljert HRV: {String((health.data as { hrv_detail: { nights_with_detailed_hrv: number } }).hrv_detail.nights_with_detailed_hrv)}</p>
              <p>Hvilepulsdager: {String((health.data as { resting_heart_rate_days: number }).resting_heart_rate_days)}</p>
              <p>Stressdager: {String((health.data as { stress_detail: { days: number } }).stress_detail.days)}</p>
              <p>Manglende stress konverteres ikke til 0. <InfoTooltip metric="source_limitation" /></p>
            </>
          ) : (
            <p>Laster helsegrunnlag…</p>
          )}
        </section>
      ) : null}

      {tab === "grunnlag" ? (
        <section className="space-y-3 overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead>
              <tr>
                <th className="p-2">Analyse</th>
                <th className="p-2">Observasjoner</th>
                <th className="p-2">Aktiviteter</th>
                <th className="p-2">Historisk spenn</th>
                <th className="p-2">Modellstatus</th>
                <th className="p-2">Anvendelighet <InfoTooltip metric="analysis_readiness" /></th>
                <th className="p-2">Begrensninger</th>
              </tr>
            </thead>
            <tbody>
              {analyses.map((row) => (
                <tr key={String(row.analysis_id)} className="border-t">
                  <td className="p-2">
                    <button type="button" className="underline" onClick={() => setSelectedAnalysis(String(row.analysis_id))}>
                      {String(row.label)}
                    </button>
                  </td>
                  <td className="p-2">{String(row.qualified_count)} / {String(row.available_count)}</td>
                  <td className="p-2">{String(row.independent_activities)}</td>
                  <td className="p-2">{String(row.period_start || "–")} – {String(row.period_end || "–")}</td>
                  <td className="p-2">{String(row.model_status)}</td>
                  <td className="p-2">{String(row.status)}</td>
                  <td className="p-2">{((row.limitations as string[]) || []).join(", ") || "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {selectedReady ? (
            <div className="rounded border border-slate-200 p-3 text-sm">
              <p>Datakrav: {((selectedReady.required_data as string[]) || []).join(", ")}</p>
              <p>Kvalifiserte observasjoner: {String(selectedReady.qualified_count)}</p>
              <p>Uavhengige dager: {String(selectedReady.independent_days)}</p>
              <p>Modellstatus: {String(selectedReady.model_status)}</p>
              <p>Valideringsstatus: {String(selectedReady.validation_status)}</p>
              <p>Utelatt: {Number(selectedReady.available_count) - Number(selectedReady.qualified_count)}</p>
              <p>Forbedring: {((selectedReady.improvements as string[]) || []).join(", ") || "ingen særskilt"}</p>
            </div>
          ) : null}
        </section>
      ) : null}

      {tab === "avvik" || tab === "tiltak" ? (
        <section className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <select value={severity} onChange={(event) => setSeverity(event.target.value)} className="rounded border px-2 py-1 text-sm">
              <option value="">Alle alvorlighetsgrader</option>
              <option value="critical">Kritiske</option>
              <option value="major">Vesentlige</option>
              <option value="minor">Mindre</option>
              <option value="review">Til manuell vurdering</option>
              <option value="info">Kildebegrensninger</option>
            </select>
            <select value={action} onChange={(event) => setAction(event.target.value)} className="rounded border px-2 py-1 text-sm">
              <option value="">Alle tiltak</option>
              <option value="LOCAL_RECOVERY">Mulig lokal etterfylling</option>
              <option value="GARMIN_BACKFILL">Garmin-etterfylling</option>
              <option value="MANUAL_REVIEW">Manuell vurdering</option>
              <option value="SOURCE_LIMITATION">Kildebegrensning</option>
            </select>
            <select value={sortKey} onChange={(event) => setSortKey(event.target.value)} className="rounded border px-2 py-1 text-sm">
              <option value="date">Sorter på dato</option>
              <option value="severity">Sorter på alvorlighet</option>
              <option value="dataset">Sorter på datatype</option>
              <option value="action">Sorter på tiltak</option>
            </select>
          </div>
          <table className="min-w-full text-left text-sm">
            <thead>
              <tr>
                <th className="p-2">Dato</th>
                <th className="p-2">Aktivitet</th>
                <th className="p-2">Datatype</th>
                <th className="p-2">Avvik</th>
                <th className="p-2">Alvorlighet</th>
                <th className="p-2">Tiltak</th>
              </tr>
            </thead>
            <tbody>
              {deviationItems.map((row, index) => (
                <tr key={`${row.activity_id}-${index}`} className="border-t">
                  <td className="p-2">{String(row.date || "–")}</td>
                  <td className="p-2">
                    {row.activity_id ? (
                      <Link className="underline" href={`/activities/${row.activity_id}?tab=datakvalitet`}>
                        {String(row.activity_name || row.activity_id)}
                      </Link>
                    ) : String(row.activity_name || "–")}
                  </td>
                  <td className="p-2">{String(row.dataset)}</td>
                  <td className="p-2">{reasonLabel(String(row.issue || ""))}</td>
                  <td className="p-2">{statusLabel(String(row.severity || ""))}</td>
                  <td className="p-2">{statusLabel(String(row.action || ""))}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {tab === "tiltak" ? (
            <p className="text-sm text-slate-600">
              Lokal etterfylling bruker eksisterende synkroniseringspanel. Datakvalitetsrapporten starter aldri en stor historisk nedlasting.
            </p>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

function ActivityQualitySummary({ payload }: { payload: Record<string, unknown> }) {
  const heartRate = (payload.heart_rate || {}) as Record<string, unknown>;
  const gps = (payload.gps || {}) as Record<string, unknown>;
  return (
    <div className="space-y-2 rounded border border-slate-200 p-3 text-sm">
      <p>Serie tilgjengelig: {payload.series_available ? "Ja" : "Nei"}</p>
      <p>Pulsstatus: {statusLabel(String(heartRate.status || ""))}</p>
      <p>GPS-status: {statusLabel(String(gps.status || ""))}</p>
      <p>Årsak: {reasonLabel(String(heartRate.reason || gps.reason || ""))}</p>
      <details>
        <summary className="cursor-pointer text-xs text-slate-500">Tekniske detaljer</summary>
        <pre className="mt-2 overflow-x-auto text-xs">{JSON.stringify({
          series_available: payload.series_available,
          heart_rate: payload.heart_rate,
          gps: payload.gps,
          elevation: payload.elevation,
        }, null, 2)}</pre>
      </details>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded border border-slate-200 p-3">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="text-xl font-semibold">{value}</p>
    </div>
  );
}

function MetricTable({ metrics }: { metrics: Array<Record<string, unknown>> }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-left text-sm">
        <thead>
          <tr>
            <th className="p-2">Datatype</th>
            <th className="p-2">Tilgjengelig <InfoTooltip metric="data_coverage" /></th>
            <th className="p-2">Dekning</th>
            <th className="p-2">Gyldighet <InfoTooltip metric="data_validity" /></th>
            <th className="p-2">Status</th>
          </tr>
        </thead>
        <tbody>
          {metrics.map((metric) => (
            <tr key={String(metric.metric_id)} className="border-t">
              <td className="p-2">{String(metric.label || metric.metric_id)}</td>
              <td className="p-2">{String(metric.available_count)} av {String(metric.eligible_count)}</td>
              <td className="p-2">{pct(metric.coverage_pct as number | null)}</td>
              <td className="p-2">{pct(metric.validity_pct as number | null)}</td>
              <td className="p-2">{statusLabel(String(metric.quality_status || ""))}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Heatmap({
  data,
  onSelect,
}: {
  data: { periods: string[]; metrics: string[]; cells: Array<Record<string, unknown>> };
  onSelect: (key: string) => void;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-xs">
        <thead>
          <tr>
            <th className="p-1 text-left">Datatype</th>
            {data.periods.map((period) => (
              <th key={period} className="p-1">{period}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.metrics.map((metric) => (
            <tr key={metric}>
              <td className="p-1">{metric}</td>
              {data.periods.map((period) => {
                const cell = data.cells.find((item) => item.period === period && item.metric_id === metric);
                const value = (cell?.value as number | null) ?? null;
                const eligible = Number(cell?.eligible_count || 0);
                const unknown = Number(cell?.unknown_count || 0);
                const title = [
                  `${metric} ${period}`,
                  `relevante ${eligible}`,
                  `tilgjengelige ${String(cell?.available_count ?? 0)}`,
                  `gyldige ${String(cell?.valid_count ?? 0)}`,
                  `manglende ${String(cell?.missing_count ?? 0)}`,
                  `dekning ${pct(cell?.coverage_pct as number | null)}`,
                  `årsak ${String(cell?.reason || "ingen særskilt")}`,
                ].join(" · ");
                return (
                  <td key={`${metric}-${period}`} className="p-1">
                    <button
                      type="button"
                      title={title}
                      className={`h-8 w-full rounded ${heatColor(value, eligible, unknown)}`}
                      onClick={() => onSelect(`${period}|${metric}`)}
                    >
                      {unknown > 0 && eligible <= 0 ? "?" : eligible <= 0 ? "–" : value ?? "?"}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
