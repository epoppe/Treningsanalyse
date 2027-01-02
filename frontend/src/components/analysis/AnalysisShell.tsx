"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import type {
  AnalysisPeriod,
  AnalysisSession,
  AnalysisSport,
  AnalysisTab,
} from "@/types/analysis";
import { cn } from "@/lib/utils";
import { isValidIsoDate, normalizeRange } from "@/lib/analysisRange";

const PERIODS: AnalysisPeriod[] = ["28d", "90d", "6m", "1y", "2y", "all"];
const SPORTS: AnalysisSport[] = ["running", "cycling", "all"];
const SESSIONS: AnalysisSession[] = ["all", "easy", "long", "threshold", "vo2", "race"];
const PERIOD_LABELS: Record<AnalysisPeriod, string> = {
  "28d": "28 dager",
  "90d": "90 dager",
  "6m": "6 måneder",
  "1y": "1 år",
  "2y": "2 år",
  all: "Hele historikken",
};
const SPORT_LABELS: Record<AnalysisSport, string> = {
  running: "Løping",
  cycling: "Sykling",
  all: "Alle",
};
const SESSION_LABELS: Record<AnalysisSession, string> = {
  all: "Alle økter",
  easy: "Rolig",
  long: "Langtur",
  threshold: "Terskel",
  vo2: "VO₂",
  race: "Konkurranse",
};
const TABS: Array<{ id: AnalysisTab; label: string }> = [
  { id: "utvikling", label: "Utvikling" },
  { id: "sammenhenger", label: "Sammenhenger" },
  { id: "historikk", label: "Historikk" },
  { id: "coaching", label: "Coaching" },
  { id: "personlig", label: "Personlig" },
  { id: "datakvalitet", label: "Datakvalitet" },
];

function parseTab(v: string | null): AnalysisTab {
  if (v === "sammenhenger" || v === "historikk" || v === "utvikling" || v === "coaching" || v === "personlig" || v === "datakvalitet") return v;
  return "utvikling";
}

function parsePeriod(v: string | null): AnalysisPeriod {
  return (PERIODS.includes(v as AnalysisPeriod) ? v : "90d") as AnalysisPeriod;
}

function parseSport(v: string | null): AnalysisSport {
  return (SPORTS.includes(v as AnalysisSport) ? v : "running") as AnalysisSport;
}

function parseSession(v: string | null): AnalysisSession {
  return (SESSIONS.includes(v as AnalysisSession) ? v : "all") as AnalysisSession;
}

export function useAnalysisUrlState() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const state = useMemo(
    () => ({
      tab: parseTab(searchParams.get("tab")),
      period: parsePeriod(searchParams.get("period")),
      sport: parseSport(searchParams.get("sport")),
      session: parseSession(searchParams.get("session")),
      metricsExplicit: Boolean(searchParams.get("metrics")),
      metrics: (searchParams.get("metrics") || "fitness.ctl,cardio.hrv_7d")
        .split(",")
        .map((m) => m.trim())
        .filter(Boolean)
        .slice(0, 4),
      outcome: searchParams.get("outcome") || "fitness.ef_30d",
      preset: searchParams.get("preset") || "",
      backtrace: searchParams.get("backtrace") || "fitness.ef_30d",
      week: searchParams.get("week") || "",
      from: isValidIsoDate(searchParams.get("from")) ? searchParams.get("from")! : "",
      to: isValidIsoDate(searchParams.get("to")) ? searchParams.get("to")! : "",
    }),
    [searchParams]
  );

  const setParams = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(searchParams.toString());
      Object.entries(patch).forEach(([k, v]) => {
        if (v == null || v === "") next.delete(k);
        else next.set(k, v);
      });
      router.replace(`${pathname}?${next.toString()}`, { scroll: false });
    },
    [pathname, router, searchParams]
  );

  return { state, setParams };
}

function Chip({
  active,
  children,
  onClick,
}: {
  active: boolean;
  children: React.ReactNode;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "rounded-md px-2 py-1 text-[11px] font-medium",
        active ? "bg-slate-900 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200"
      )}
    >
      {children}
    </button>
  );
}

export function AnalysisFiltersBar() {
  const { state, setParams } = useAnalysisUrlState();
  const customRange = Boolean(state.from && state.to);
  const [fromDraft, setFromDraft] = useState(state.from);
  const [toDraft, setToDraft] = useState(state.to);

  useEffect(() => {
    setFromDraft(state.from);
    setToDraft(state.to);
  }, [state.from, state.to]);

  const applyDraftRange = (nextFrom: string, nextTo: string) => {
    setFromDraft(nextFrom);
    setToDraft(nextTo);
    const range = normalizeRange(nextFrom, nextTo);
    if (range) setParams({ from: range.from, to: range.to });
  };

  return (
    <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/80 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
          Periode
        </span>
        {PERIODS.map((p) => (
          <Chip
            key={p}
            active={!customRange && state.period === p}
            onClick={() => setParams({ period: p, from: null, to: null })}
          >
            {PERIOD_LABELS[p]}
          </Chip>
        ))}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-[11px] text-slate-600">
          Fra
          <input
            type="date"
            className="mt-1 block min-h-11 rounded-md border border-slate-300 bg-white px-2 text-sm text-slate-800"
            value={fromDraft}
            onChange={(event) => applyDraftRange(event.target.value, toDraft)}
          />
        </label>
        <label className="text-[11px] text-slate-600">
          Til
          <input
            type="date"
            className="mt-1 block min-h-11 rounded-md border border-slate-300 bg-white px-2 text-sm text-slate-800"
            value={toDraft}
            onChange={(event) => applyDraftRange(fromDraft, event.target.value)}
          />
        </label>
        {customRange ? (
          <button
            type="button"
            className="min-h-11 rounded-md border border-slate-300 bg-white px-3 text-sm font-medium text-slate-800"
            onClick={() => setParams({ from: null, to: null })}
          >
            Bruk fast periode
          </button>
        ) : null}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
          Sport
        </span>
        {SPORTS.map((s) => (
          <Chip key={s} active={state.sport === s} onClick={() => setParams({ sport: s })}>
            {SPORT_LABELS[s]}
          </Chip>
        ))}
        <span className="ml-2 text-[10px] font-semibold uppercase tracking-wide text-slate-500">
          Kontekst
        </span>
        {SESSIONS.map((s) => (
          <Chip key={s} active={state.session === s} onClick={() => setParams({ session: s })}>
            {SESSION_LABELS[s]}
          </Chip>
        ))}
      </div>
      <p className="text-[11px] text-slate-500">
        Filter lagres i URL. Velg datoer fritt, eller dra i tidslinjebørsten for å kryssfiltrere paneler uten reload.{" "}
        <Link href="/analyse/sammenhenger?visning=faktorer" className="underline">
          Faktorsammenligning
        </Link>
        . Vist periode er det du ser nå. Enkelte modeller bruker lengre historikk enn den valgte perioden.
      </p>
    </div>
  );
}

export function AnalysisTabs() {
  const { state, setParams } = useAnalysisUrlState();
  return (
    <nav className="flex max-w-full gap-1 overflow-x-auto border-b border-slate-200" aria-label="Analysefaner">
      {TABS.map((t) => (
        <button
          key={t.id}
          type="button"
          onClick={() => setParams({ tab: t.id })}
          className={cn(
            "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
            state.tab === t.id
              ? "border-slate-900 text-slate-900"
              : "border-transparent text-slate-500 hover:text-slate-800"
          )}
          aria-current={state.tab === t.id ? "page" : undefined}
        >
          {t.label}
        </button>
      ))}
    </nav>
  );
}
