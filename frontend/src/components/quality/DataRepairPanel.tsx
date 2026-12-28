"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { dataQualityKeys, useDataRepairSummary } from "@/hooks/useDataQuality";
import { todayKeys } from "@/hooks/useTodayDashboard";
import { activityKeys } from "@/hooks/useActivityQueries";
import { api } from "@/utils/api";

const PERIODS = [
  { id: "7", label: "Siste 7 dager", days: 7 },
  { id: "30", label: "Siste 30 dager", days: 30 },
  { id: "90", label: "Siste 90 dager", days: 90 },
  { id: "365", label: "Siste år", days: 365 },
  { id: "all", label: "Hele historikken", days: null },
  { id: "custom", label: "Egendefinert", days: null },
] as const;

const JOB_STORAGE_KEY = "data-repair-job-id";

function isoDaysAgo(days: number | null) {
  if (days == null) return "2008-01-01";
  const stamp = new Date();
  stamp.setDate(stamp.getDate() - (days - 1));
  return stamp.toISOString().slice(0, 10);
}

function todayIso() {
  return new Date().toISOString().slice(0, 10);
}

function formatStamp(value: unknown) {
  if (!value) return "ikke registrert";
  return String(value).replace("T", " ").slice(0, 16);
}

export function DataRepairPanel() {
  const queryClient = useQueryClient();
  const [period, setPeriod] = useState<(typeof PERIODS)[number]["id"]>("30");
  const [customStart, setCustomStart] = useState("2008-01-01");
  const [customEnd, setCustomEnd] = useState(todayIso());
  const [advanced, setAdvanced] = useState(false);
  const [localOnly, setLocalOnly] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const selected = PERIODS.find((item) => item.id === period) || PERIODS[1];
  const startDate = period === "custom" ? customStart : isoDaysAgo(selected.days);
  const endDate = period === "custom" ? customEnd : todayIso();
  const summary = useDataRepairSummary(true, startDate, endDate);
  const payload = useMemo(
    () => ({
      start_date: startDate,
      end_date: endDate,
      missing_only: true,
      local_only: localOnly,
      allow_garmin: !localOnly,
      recalculate: true,
      max_garmin_calls: 40,
    }),
    [endDate, localOnly, startDate],
  );

  useEffect(() => {
    const stored = window.sessionStorage.getItem(JOB_STORAGE_KEY);
    if (stored) setJobId(stored);
    const params = new URLSearchParams(window.location.search);
    const start = params.get("start_date");
    const end = params.get("end_date");
    if (start && end) {
      setPeriod("custom");
      setCustomStart(start);
      setCustomEnd(end);
    }
  }, []);

  const statusQuery = useQuery({
    queryKey: dataQualityKeys.repairStatus(jobId || "none"),
    queryFn: () => api.getDataRepairStatus(jobId as string),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const status = (query.state.data as { status?: string } | undefined)?.status;
      return status === "queued" || status === "processing" ? 2000 : false;
    },
  });

  const historyQuery = useQuery({
    queryKey: dataQualityKeys.repairHistory,
    queryFn: () => api.getDataRepairHistory(),
    enabled: historyOpen,
  });

  useEffect(() => {
    const status = (statusQuery.data as { status?: string } | undefined)?.status;
    if (status && !["queued", "processing"].includes(status)) {
      queryClient.invalidateQueries({ queryKey: dataQualityKeys.repairSummary });
      queryClient.invalidateQueries({ queryKey: dataQualityKeys.overview });
      queryClient.invalidateQueries({ queryKey: activityKeys.all });
      queryClient.invalidateQueries({ queryKey: todayKeys.all });
      queryClient.invalidateQueries({ queryKey: ["analysis"] });
      queryClient.invalidateQueries({ queryKey: ["health", "timeline"] });
      queryClient.invalidateQueries({ queryKey: ["records"] });
    }
  }, [queryClient, statusQuery.data]);

  const summaryData = summary.data as Record<string, unknown> | undefined;
  const coverage = summaryData?.coverage as Record<string, unknown> | undefined;
  const metrics = ((coverage?.metrics as Array<Record<string, unknown>> | undefined) || []);
  const progress = (statusQuery.data as { progress?: Record<string, unknown> } | undefined)?.progress;
  const result = (statusQuery.data as { result?: Record<string, unknown> } | undefined)?.result;
  const jobStatus = (statusQuery.data as { status?: string; outcome?: string } | undefined);
  const historyItems = ((historyQuery.data as { items?: Array<Record<string, unknown>> } | undefined)?.items) || [];

  async function run(mode: "preview" | "automatic" | "garmin" | "calculate" | "recalculate") {
    setMessage(null);
    const body = {
      ...payload,
      local_only: mode === "calculate" || mode === "preview" || mode === "recalculate" ? true : localOnly,
      allow_garmin: mode === "garmin" || (mode === "automatic" && !localOnly),
      recalculate: mode !== "garmin",
      dry_run: mode === "preview",
    };
    if (mode === "preview") {
      const preview = await api.previewDataRepair(body);
      const data = preview as { missing_values?: number; estimated_garmin_calls?: number; locally_repairable?: number };
      setMessage(
        `Kontroll uten Garmin-kall: ${data.missing_values ?? 0} mangler, ${data.locally_repairable ?? 0} kan gjenfinnes lokalt, estimert ${data.estimated_garmin_calls ?? 0} Garmin-kall.`,
      );
      return;
    }
    const started = (await api.startDataRepair(body)) as { job_id?: string };
    if (started.job_id) {
      setJobId(started.job_id);
      window.sessionStorage.setItem(JOB_STORAGE_KEY, started.job_id);
    }
  }

  return (
    <section className="space-y-3 rounded-lg border border-slate-200 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-semibold text-slate-900">Oppdater og reparer data</h2>
        <InfoTooltip metric="data_repair" />
      </div>
      <p className="text-sm text-slate-600">
        Målte verdier kommer fra klokken. Importerte verdier er hentet fra Garmin. Beregnede verdier lages lokalt.
        Estimerte verdier er egne beregninger og erstatter ikke Garmin-målinger. Manglende verdier kan repareres.
        Utilgjengelige verdier finnes ikke hos kilden.
      </p>
      {summary.isLoading ? <p role="status">Laster reparasjonsoversikt…</p> : null}
      {summary.isError ? <p>Kunne ikke hente reparasjonsoversikt.</p> : null}
      {coverage ? (
        <div className="grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <p>Sist kontrollert: {formatStamp(summaryData?.last_checked_at)}</p>
          <p>Sist synkronisert mot Garmin: {formatStamp(summaryData?.last_synced_at)}</p>
          <p>Sist rekalkulert: {formatStamp(summaryData?.last_recalculated_at)}</p>
          <p>Neste planlagte kontroll: {formatStamp(summaryData?.next_maintenance_at)}</p>
          <p>Datadekning: {coverage.coverage_pct == null ? "ukjent" : `${coverage.coverage_pct} %`}</p>
          <p>Manglende rådata: {String(coverage.missing_raw ?? coverage.missing_values ?? 0)}</p>
          <p>Manglende beregninger: {String(coverage.missing_calculations ?? 0)}</p>
          <p>Utdaterte beregninger: {String(coverage.outdated_calculations ?? 0)}</p>
          <p>Kan repareres automatisk: {String(coverage.repairable ?? 0)}</p>
          <p>Utilgjengelige målinger: {String(coverage.unavailable_values ?? 0)}</p>
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {PERIODS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`rounded border px-2 py-1 text-sm ${period === item.id ? "border-slate-900" : "border-slate-300"}`}
            onClick={() => setPeriod(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>
      {period === "custom" ? (
        <div className="flex flex-wrap gap-2 text-sm">
          <label>
            Fra
            <input className="ml-2 rounded border px-2 py-1" type="date" value={customStart} onChange={(event) => setCustomStart(event.target.value)} />
          </label>
          <label>
            Til
            <input className="ml-2 rounded border px-2 py-1" type="date" value={customEnd} onChange={(event) => setCustomEnd(event.target.value)} />
          </label>
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <button type="button" className="rounded bg-slate-900 px-3 py-2 text-sm text-white" onClick={() => run("automatic")}>
          Reparer automatisk
        </button>
        <button type="button" className="rounded border border-slate-300 px-3 py-2 text-sm" onClick={() => run("preview")}>
          Kontroller data
        </button>
        <button type="button" className="rounded border border-slate-300 px-3 py-2 text-sm" onClick={() => run("garmin")}>
          Hent manglende Garmin-data
        </button>
        <button type="button" className="rounded border border-slate-300 px-3 py-2 text-sm" onClick={() => run("calculate")}>
          Beregn manglende verdier
        </button>
        <button type="button" className="rounded border border-slate-300 px-3 py-2 text-sm" onClick={() => run("recalculate")}>
          Rekalkuler valgt periode
        </button>
        <button type="button" className="rounded border border-slate-300 px-3 py-2 text-sm" onClick={() => setHistoryOpen((value) => !value)}>
          Vis historikk
        </button>
      </div>
      <button type="button" className="text-sm underline" onClick={() => setAdvanced((value) => !value)}>
        {advanced ? "Skjul avanserte valg" : "Vis avanserte valg"}
      </button>
      {advanced ? (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={localOnly} onChange={(event) => setLocalOnly(event.target.checked)} />
          Bare lokal gjenfinning, uten Garmin-kall
        </label>
      ) : null}
      {message ? <p className="text-sm text-slate-700">{message}</p> : null}
      {historyOpen ? (
        <ul className="space-y-1 text-sm">
          {historyItems.map((item) => (
            <li key={String(item.job_id)}>
              {String(item.job_id)} · {String(item.status)}
              {item.outcome ? ` · ${String(item.outcome)}` : ""}
            </li>
          ))}
        </ul>
      ) : null}
      {jobStatus ? (
        <div className="space-y-1 text-sm">
          <p>
            Jobbstatus: {jobStatus.status}
            {jobStatus.outcome ? ` · ${jobStatus.outcome}` : ""}
          </p>
          {progress ? (
            <>
              <p>Fase: {String(progress.phase || "")}</p>
              <p>Undersøkte dager: {String(progress.examined_days ?? 0)}</p>
              <p>Undersøkte aktiviteter: {String(progress.examined_activities ?? 0)}</p>
              <p>Lokalt gjenfunnet: {String(progress.locally_recovered ?? 0)}</p>
              <p>Hentet fra Garmin: {String(progress.fetched_from_garmin ?? 0)}</p>
              <p>Faktiske Garmin-kall: {String(progress.actual_garmin_requests ?? 0)}</p>
              <p>Beregnede verdier: {String(progress.calculated_values ?? 0)}</p>
              <p>Lagrede verdier: {String(progress.stored_values ?? 0)}</p>
              <p>Gjenværende mangler: {String(progress.remaining_missing ?? 0)}</p>
              <p>Feil: {String(progress.errors ?? 0)}</p>
            </>
          ) : null}
          {jobId && (jobStatus.status === "queued" || jobStatus.status === "processing") ? (
            <button type="button" className="underline" onClick={() => api.cancelDataRepair(jobId)}>
              Stopp
            </button>
          ) : null}
          {result ? (
            <div>
              <p>
                Dekning før: {String(result.coverage_before ?? "ukjent")} %. Dekning etter: {String(result.coverage_after ?? "ukjent")} %.
              </p>
              <p>Gjenfunnet lokalt: {String((result.progress as Record<string, unknown> | undefined)?.locally_recovered ?? 0)}</p>
              <p>Hentet fra Garmin: {String((result.progress as Record<string, unknown> | undefined)?.fetched_from_garmin ?? 0)}</p>
              <p>Nye beregninger: {String((result.progress as Record<string, unknown> | undefined)?.calculated_values ?? 0)}</p>
            </div>
          ) : null}
        </div>
      ) : null}
      <div className="overflow-x-auto">
        <table className="min-w-full text-left text-sm">
          <thead>
            <tr className="border-b">
              <th className="py-1 pr-3">Måling</th>
              <th className="py-1 pr-3">Forventet</th>
              <th className="py-1 pr-3">Tilgjengelig</th>
              <th className="py-1 pr-3">Mangler</th>
              <th className="py-1 pr-3">Kan repareres</th>
              <th className="py-1 pr-3">Dekning</th>
              <th className="py-1 pr-3">Sist oppdatert</th>
              <th className="py-1 pr-3">Handling</th>
            </tr>
          </thead>
          <tbody>
            {metrics.map((row) => (
              <tr key={String(row.metric_id)} className="border-b border-slate-100">
                <td className="py-1 pr-3">{String(row.label)}</td>
                <td className="py-1 pr-3">{String(row.expected)}</td>
                <td className="py-1 pr-3">{String(row.available)}</td>
                <td className="py-1 pr-3">{String(row.missing)}</td>
                <td className="py-1 pr-3">{String(row.repairable)}</td>
                <td className="py-1 pr-3">{row.coverage_pct == null ? "ikke relevant" : `${row.coverage_pct} %`}</td>
                <td className="py-1 pr-3">{formatStamp(summaryData?.last_checked_at)}</td>
                <td className="py-1 pr-3">{Number(row.repairable) > 0 ? "Kan repareres" : "Ingen handling"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-slate-500">
          Nevneren er forventede observasjoner. Ikke-relevante målinger, for eksempel løpsdynamikk på sykkel, telles ikke.
          Utilgjengelige, men forventede målinger skjules ikke. Perioden styrer hvilke dager og aktiviteter som inngår.
        </p>
      </div>
    </section>
  );
}
