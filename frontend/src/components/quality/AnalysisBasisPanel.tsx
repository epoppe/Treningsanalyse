"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { analysisBasisKeys, useAnalysisBasis, type AnalysisBasis } from "@/hooks/useAnalysisBasis";
import { dataQualityKeys } from "@/hooks/useDataQuality";
import { healthKeys } from "@/hooks/useHealthData";
import { api } from "@/utils/api";

const JOB_STORAGE_KEY = "data-repair-job-id";

const STATUS_TEXT: Record<string, string> = {
  available: "Tilgjengelig",
  partial: "Delvis dekning",
  not_synced: "Ikke hentet lokalt",
  reported_empty: "Kilden hadde ingen data",
  unknown: "Ukjent kildetilgjengelighet",
  not_supported: "Ikke lagret i denne appen",
  calculation_missing: "Beregning mangler",
  outdated: "Beregningen er utdatert",
  in_progress: "Pågår",
  failed: "Innhenting eller beregning feilet",
  rejected_quality: "Forkastet på grunn av kvalitet",
  insufficient_sample: "For lite statistisk grunnlag",
};

function statusText(status: string, axis: "source" | "calculation" | "evidence" = "source") {
  if (status === "unknown" && axis !== "source") return "Ukjent";
  return STATUS_TEXT[status] || "Ukjent status";
}

const METRIC_LABELS: Record<string, string> = {
  "health.sleep": "Søvn",
  "health.hrv_night": "HRV",
  "health.heart_rate_day": "Puls",
  "health.stress": "Stress",
  "health.steps": "Skritt",
  "health.respiration": "Respirasjon",
  "health.spo2": "SpO₂",
  "activity.aerobic_te": "Aerob treningseffekt",
};

export function AnalysisBasisPanel({
  analysis,
  startDate,
  endDate,
  date,
  compact = false,
}: {
  analysis: string;
  startDate?: string;
  endDate?: string;
  date?: string;
  compact?: boolean;
}) {
  const queryClient = useQueryClient();
  const basisQuery = useAnalysisBasis(analysis, { startDate, endDate, date });
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [frozen, setFrozen] = useState<Record<string, unknown> | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    const stored = window.sessionStorage.getItem(JOB_STORAGE_KEY);
    if (stored) setJobId(stored);
  }, []);

  useEffect(() => {
    if (basisQuery.data?.active_job_id) setJobId(basisQuery.data.active_job_id);
  }, [basisQuery.data?.active_job_id]);

  const statusQuery = useQuery({
    queryKey: dataQualityKeys.repairStatus(jobId || "none"),
    queryFn: () => api.getDataRepairStatus(jobId as string),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const status = (query.state.data as { status?: string } | undefined)?.status;
      return status === "queued" || status === "processing" ? 2000 : false;
    },
  });

  useEffect(() => {
    const status = (statusQuery.data as { status?: string } | undefined)?.status;
    if (!status || status === "queued" || status === "processing") return;
    const current = basisQuery.data as AnalysisBasis | undefined;
    queryClient.invalidateQueries({ queryKey: analysisBasisKeys.one(analysis, startDate || "", endDate || "", date || "") });
    if (analysis === "night" || analysis === "day") {
      queryClient.invalidateQueries({ queryKey: ["health", "timeline"] });
    }
    if (analysis === "hrv" && startDate && endDate) {
      queryClient.invalidateQueries({ queryKey: healthKeys.hrv(startDate, endDate) });
    }
    if (analysis === "sleep" && startDate && endDate) {
      queryClient.invalidateQueries({ queryKey: healthKeys.sleep(startDate, endDate) });
    }
    if (analysis === "load" && startDate && endDate) {
      queryClient.invalidateQueries({ queryKey: ["analysis", "training-stress", startDate, endDate] });
    }
    if (analysis === "today" || analysis === "plan") {
      queryClient.invalidateQueries({ queryKey: ["today"] });
      if (current?.period.start && current.period.end) {
        queryClient.invalidateQueries({ queryKey: healthKeys.hrv(current.period.start, current.period.end) });
        queryClient.invalidateQueries({ queryKey: healthKeys.sleep(current.period.start, current.period.end) });
      }
    }
    queryClient.invalidateQueries({ queryKey: dataQualityKeys.repairSummary });
  }, [analysis, basisQuery.data, date, endDate, queryClient, startDate, statusQuery.data]);

  const basis = basisQuery.data as AnalysisBasis | undefined;
  const job = statusQuery.data as { status?: string; summary?: { text?: string; fully_covered?: boolean } } | undefined;
  const quiet = Boolean(basis && basis.source_status === "available" && basis.calculation_status === "available" && basis.evidence_status === "available");

  async function openPreview() {
    if (!basis?.action?.repair) return;
    setMessage(null);
    const body = { ...basis.action.repair };
    setFrozen(body);
    const result = (await api.previewDataRepair(body)) as Record<string, unknown>;
    setPreview(result);
  }

  async function confirmRepair() {
    if (!frozen || !preview?.preview_fingerprint || starting) return;
    setMessage(null);
    setStarting(true);
    try {
      const started = (await api.startDataRepair({
        ...frozen,
        preview_fingerprint: preview.preview_fingerprint,
      })) as { job_id?: string };
      if (started.job_id) {
        setJobId(started.job_id);
        window.sessionStorage.setItem(JOB_STORAGE_KEY, started.job_id);
        setPreview(null);
      }
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setMessage(typeof detail === "string" ? detail : "Reparasjonen startet ikke. Kontroller forhåndsvisningen på nytt.");
      setPreview(null);
    } finally {
      setStarting(false);
    }
  }

  if (basisQuery.isLoading) return <p className="text-sm text-slate-600" role="status">Leser datagrunnlag…</p>;
  if (basisQuery.isError || !basis) return <p className="text-sm text-slate-600">Kunne ikke lese datagrunnlaget.</p>;
  if (quiet && compact) return null;
  if (quiet && basis) {
    return (
      <p className="text-sm text-slate-600">
        Datagrunnlaget er tilgjengelig for {basis.period.start === basis.period.end ? basis.period.start : `${basis.period.start}–${basis.period.end}`}.
      </p>
    );
  }

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-800" aria-label="Datagrunnlag">
      <h2 className="font-medium text-slate-900">Datagrunnlag</h2>
      <p className="mt-1">{basis.headline}</p>
      <p className="mt-1 text-slate-600">{basis.meaning}</p>
      <p className="mt-1 text-slate-600">
        Periode {basis.period.start}–{basis.period.end}. Kilde: {statusText(basis.source_status, "source")}. Beregning: {statusText(basis.calculation_status, "calculation")}. Faglig grunnlag: {statusText(basis.evidence_status, "evidence")}.
      </p>
      <p className="text-xs text-slate-500">Sist kontrollert {new Date(basis.checked_at).toLocaleString("nb-NO", { timeZone: "Europe/Oslo" })} (Europe/Oslo).</p>
      <div className="mt-2 flex flex-wrap items-center gap-3">
      {basis.action?.repair ? (
        <button type="button" className="rounded border border-slate-300 px-3 py-1.5" onClick={openPreview}>
          {basis.action.label}
        </button>
      ) : null}
      {basis.action?.kind === "explain" ? (
        <button type="button" className="underline" onClick={() => setDetailsOpen(true)}>
          {basis.action.label}
        </button>
      ) : null}
      <button type="button" className="underline" aria-expanded={detailsOpen} onClick={() => setDetailsOpen((open) => !open)}>
        Se datagrunnlag
      </button>
      </div>
      {preview && frozen ? (
        <div className="mt-3 rounded border border-slate-200 p-2" role="dialog" aria-label="Forhåndsvisning av reparasjon">
          <p>Bekreftet periode: {String(frozen.start_date)}–{String(frozen.end_date)}.</p>
          <p>Datatyper: {Array.isArray(frozen.metric_ids) && frozen.metric_ids.length ? frozen.metric_ids.map((id) => METRIC_LABELS[String(id)] || String(id)).join(", ") : "beregning uten nye datatyper"}.</p>
          <p>Mangler i denne reparasjonen: {String(preview.missing_values ?? 0)}.</p>
          <p>Kan gjenopprettes lokalt: {String(preview.locally_repairable ?? 0)}.</p>
          <p>Krever Garmin-kall: {frozen.allow_garmin ? `estimert ${String(preview.estimated_garmin_calls ?? 0)}` : "nei"}.</p>
          {frozen.allow_garmin && Number(preview.estimated_garmin_calls || 0) > Number(frozen.max_garmin_calls || 40) ? (
            <p>Denne kjøringen henter høyst {String(frozen.max_garmin_calls || 40)} kall. Resten kan prøves etterpå.</p>
          ) : null}
          <p>Beregning etterpå: {frozen.recalculate ? `${String(preview.recalculations_needed ?? 0)} ${Number(preview.recalculations_needed || 0) === 1 ? "beregning" : "beregninger"}` : "nei"}.</p>
          <p className="text-xs text-slate-500">Lokale kilder undersøkes først. Full historikk lastes ikke ned. Omfanget følger denne forhåndsvisningen, også om filtrene endres.</p>
          <div className="mt-2 flex gap-2">
            <button type="button" className="rounded bg-slate-900 px-3 py-1.5 text-white" disabled={starting} onClick={confirmRepair}>Start reparasjon</button>
            <button type="button" className="rounded border px-3 py-1.5" onClick={() => setPreview(null)}>Avbryt</button>
          </div>
        </div>
      ) : null}
      {job?.status === "queued" || job?.status === "processing" ? <p role="status">Reparasjonen pågår. Tilgjengelige resultater beholdes.</p> : null}
      {job?.summary?.text ? <p className="mt-2" role="status">{job.summary.text}</p> : null}
      {message ? <p className="mt-2" role="alert">{message}</p> : null}
      {detailsOpen ? (
        <div className="mt-2 space-y-1">
          <p className="text-xs text-slate-500">{basis.denominator_rule}</p>
          <ul className="list-disc pl-5">
            {basis.items.map((item) => (
              <li key={item.id}>
                {item.label}: {statusText(item.status)}
                {item.available != null && item.expected != null ? ` (${item.available} av ${item.expected})` : ""}. {item.detail}
              </li>
            ))}
          </ul>
          <Link className="underline" href={basis.details_href}>Åpne detaljert datakvalitet</Link>
          {basis.links?.map((link) => (
            <Link key={link.href} className="ml-3 underline" href={link.href}>{link.label}</Link>
          ))}
        </div>
      ) : null}
    </section>
  );
}
