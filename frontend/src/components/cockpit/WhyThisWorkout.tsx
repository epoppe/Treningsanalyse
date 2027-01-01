"use client";

import { useState } from "react";
import type { DecisionExplanation, DecisionReason } from "@/types/today";
import { EvidenceBadge } from "@/components/analysis/ui";
import { useDecisionHistoricalSupport } from "@/hooks/useDashboard";
import { evidenceBand, reasonTextNb, workoutTypeLabel } from "./cockpitUtils";

const METRICS: Record<string, string> = {
  hrv_baseline: "HRV-grunnlag", lt2: "Terskel", critical_speed: "Kritisk fart",
  last_rhr: "Hvilepuls", last_sleep: "Søvn", last_activity: "Siste økt", vo2max: "VO₂maks",
  body_battery: "Body Battery", last_hrv: "HRV",
};
const STATUS: Record<string, string> = {
  fresh: "oppdatert", stale: "foreldet", aging: "eldre", missing: "mangler",
};

function decisionLabel(type?: string, status?: string | null) {
  if (status === "abstain" || status === "insufficient_data") return "Ingen entydig anbefaling";
  return `${workoutTypeLabel(type)}${status === "weak_preference" ? " (forsiktig forslag)" : ""}`;
}

function SignalGroup({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <h3 className="font-semibold text-slate-900">{title}</h3>
      <ul className="list-disc space-y-1 pl-4">
        {items.map((text) => <li key={text}>{text}</li>)}
      </ul>
    </div>
  );
}

export function WhyThisWorkout({
  explanation,
  fallbackReasons,
  workoutType,
  asOfDate,
}: {
  explanation?: DecisionExplanation;
  fallbackReasons?: DecisionReason[];
  workoutType?: string;
  asOfDate?: string;
}) {
  const [level, setLevel] = useState<1 | 2 | 3>(1);
  const historical = useDecisionHistoricalSupport(
    workoutType,
    asOfDate,
    level === 3 && Boolean(workoutType),
  );
  const advice = explanation?.advice;
  const comparison = advice?.since_yesterday;
  const top = (explanation?.top_reasons || fallbackReasons || []).map(reasonTextNb);
  const limit = level === 1 ? 2 : undefined;

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-slate-900">Hvorfor dette rådet?</h2>
        <div
          className="flex rounded-lg border border-slate-200 p-0.5 text-[11px]"
          role="tablist"
          aria-label="Detaljnivå for begrunnelse"
        >
          {[1, 2, 3].map((n) => (
            <button
              key={n}
              type="button"
              role="tab"
              aria-selected={level === n}
              aria-controls={`why-panel-${n}`}
              id={`why-tab-${n}`}
              onClick={() => setLevel(n as 1 | 2 | 3)}
              className={`rounded-md px-2 py-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900 ${
                level === n ? "bg-slate-900 text-white" : "text-slate-600"
              }`}
            >
              {n === 1 ? "Kort" : n === 2 ? "Mer" : "Evidens"}
            </button>
          ))}
        </div>
      </div>

      {level !== 3 ? (
        <div
          id={`why-panel-${level}`}
          role="tabpanel"
          aria-labelledby={`why-tab-${level}`}
          className="mt-3 space-y-3 text-sm text-slate-700"
        >
          {advice ? (
            <>
              <SignalGroup title="Taler for trening" items={advice.supporting.slice(0, limit)} />
              <SignalGroup title="Taler for lavere belastning" items={advice.cautions.slice(0, limit)} />
              {!advice.supporting.length && !advice.cautions.length ? (
                <p>Ingen tydelige signaler om dagsformen er oppgitt.</p>
              ) : null}
              {advice.limitations.length ? (
                <div className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">
                  <SignalGroup title="Usikkerhet i datagrunnlaget" items={advice.limitations.slice(0, limit)} />
                  <p className="mt-1">Manglende data betyr ikke at du trenger hvile.</p>
                </div>
              ) : null}
              <div className="border-t border-slate-100 pt-2">
                <h3 className="font-semibold text-slate-900">Siden i går</h3>
                {comparison ? (
                  <>
                    <p>{comparison.changed
                      ? `${decisionLabel(comparison.previous_workout, comparison.previous_status)} → ${decisionLabel(workoutType, explanation?.decision_status)}`
                      : "Samme økttype og anbefalingsnivå."}</p>
                    {comparison.changes.length ? (
                      <p className="text-xs">{comparison.changes.join(" ")}</p>
                    ) : comparison.changed ? (
                      <p className="text-xs">Ingen sikker forklaring på endringen i de lagrede dataene.</p>
                    ) : null}
                  </>
                ) : <p>Ingen lagret anbefaling fra i går å sammenligne med.</p>}
              </div>
            </>
          ) : top.length ? (
            <SignalGroup title="Begrunnelse" items={top.slice(0, limit)} />
          ) : <p>Ingen begrunnelse tilgjengelig.</p>}
          {level === 2 ? (
            <div className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
              {Object.entries(explanation?.data_freshness || {}).map(([metric, entry]) => {
                if (!METRICS[metric] || (entry.age_days ?? 0) < 0) return null;
                return (
                  <p key={metric}>
                    {METRICS[metric]}: {STATUS[entry.status || entry.freshness || ""] || "ukjent"}
                    {entry.age_days != null ? ` · ${entry.age_days} ${entry.age_days === 1 ? "dag" : "dager"}` : ""}
                  </p>
                );
              })}
            </div>
          ) : null}
        </div>
      ) : null}

      {level === 3 ? (
        <div
          id="why-panel-3"
          role="tabpanel"
          aria-labelledby="why-tab-3"
          className="mt-3 space-y-3 text-sm"
        >
          {explanation?.evidence_strength != null ? (
            <EvidenceBadge evidence={evidenceBand(explanation?.evidence_strength)} />
          ) : null}
          {historical.isLoading ? (
            <p className="text-xs text-slate-500">Henter historisk støtte…</p>
          ) : null}
          {historical.isError ? (
            <p className="text-xs text-amber-700">Kunne ikke hente historisk støtte.</p>
          ) : null}
          {historical.data?.items?.length ? (
            <ul className="space-y-2">
              {historical.data.items.map((item, index) => (
                <li
                  key={`${item.kind || "item"}-${index}`}
                  className="rounded-lg border border-slate-100 px-3 py-2"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-slate-800">{item.label}</span>
                    {item.evidence ? (
                      <EvidenceBadge evidence={item.evidence} />
                    ) : null}
                  </div>
                  {item.detail ? <p className="mt-1 text-slate-600">{item.detail}</p> : null}
                </li>
              ))}
            </ul>
          ) : null}
          {historical.data?.disclaimer ? (
            <p className="text-[11px] text-slate-500">{historical.data.disclaimer}</p>
          ) : null}
          <a
            href="/analyse/sammenhenger"
            className="inline-block text-xs font-medium text-slate-800 underline"
          >
            Se historiske sammenhenger →
          </a>
        </div>
      ) : null}
    </section>
  );
}
