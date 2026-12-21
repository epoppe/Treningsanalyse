"use client";

import { useState } from "react";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { useHrvSpeedResponse } from "@/hooks/useAnalysisWorkspace";
import type { HrvSpeedGroup, HrvSpeedResponsePayload } from "@/types/analysis";

const GROUP_LABELS: Record<string, string> = {
  BELOW_BASELINE: "Under personlig normalnivå",
  NEAR_BASELINE: "Rundt personlig normalnivå",
  ABOVE_BASELINE: "Over personlig normalnivå",
};

function formatNumber(value: number | null, digits = 1) {
  if (value == null) return "ikke beregnet";
  return new Intl.NumberFormat("nb-NO", { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(value);
}

function formatCoverage(value: number | null) {
  if (value == null) return "ikke beregnet";
  return `${new Intl.NumberFormat("nb-NO", { maximumFractionDigits: 1 }).format(value)} %`;
}

function formatPace(seconds: number | null) {
  if (seconds == null) return "ikke beregnet";
  const whole = Math.round(seconds);
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function associationText(payload: HrvSpeedResponsePayload) {
  const rho = payload.correlation.spearman_rho;
  if (rho == null) {
    return "Det finnes foreløpig for få løpeturer med pålitelige HRV-målinger og tilstrekkelig historikk til å vurdere sammenhengen.";
  }
  if (rho > 0) {
    return "Når HRV har ligget høyere enn ditt personlige normalnivå, har du historisk hatt høyere løpsfart ved samme puls. Andre forhold kan også ha påvirket resultatet.";
  }
  if (rho < 0) {
    return "Når HRV har ligget høyere enn ditt personlige normalnivå, har du historisk hatt lavere løpsfart ved samme puls. Andre forhold kan også ha påvirket resultatet.";
  }
  return "HRV-avvik og løpsfart ved samme puls har ikke vist en tydelig historisk sammenheng. Andre forhold kan også ha påvirket resultatet.";
}

function groupLabel(group: HrvSpeedGroup) {
  return GROUP_LABELS[group.group] || group.group;
}

export default function HrvSpeedResponse({ targetHrBpm }: { targetHrBpm: number }) {
  const [activated, setActivated] = useState(false);
  const query = useHrvSpeedResponse(targetHrBpm, 12, undefined, activated);
  const payload = query.data;

  return (
    <section className="mt-4 rounded-lg border border-slate-200 p-3" data-testid="hrv-speed-response">
      <h3 className="text-sm font-semibold text-slate-900">HRV og løpsprestasjon</h3>
      <p className="mt-1 text-xs text-slate-500">
        Historisk sammenheng mellom nattlig HRV relativt til personlig normalnivå og observert løpsfart ved {targetHrBpm} slag.
      </p>
      <p className="mt-1 text-xs text-slate-500">Normalnivået beregnes fra medianen av dine HRV-målinger de foregående 28 dagene.</p>
      {!activated ? (
        <button
          type="button"
          className="mt-2 rounded-md bg-slate-900 px-2 py-1 text-xs font-medium text-white"
          onClick={() => setActivated(true)}
        >
          Beregn HRV og løpsprestasjon
        </button>
      ) : null}
      {activated && query.isLoading ? <AnalysisSkeleton className="mt-3 h-24" /> : null}
      {activated && query.isError ? (
        <div className="mt-3">
          <AnalysisError
            title="Kunne ikke hente HRV og løpsprestasjon"
            description={query.error instanceof Error ? query.error.message : undefined}
            onRetry={() => query.refetch()}
          />
        </div>
      ) : null}
      {activated && payload ? (
        <div className="mt-3 space-y-2 text-xs text-slate-700">
          <p>Kvalifiserte løpeturer: {payload.coverage.eligible_activity_count}</p>
          <p>Gyldige HRV-koblinger: {payload.coverage.matched_hrv_count}</p>
          <p>Datadekning: {formatCoverage(payload.coverage.hrv_coverage_pct)}</p>
          <p>
            Sammenheng med fart ved {payload.target_hr_bpm} bpm:{" "}
            {payload.correlation.spearman_rho == null
              ? "ikke beregnet"
              : new Intl.NumberFormat("nb-NO", { maximumFractionDigits: 2, minimumFractionDigits: 2 }).format(payload.correlation.spearman_rho)}
          </p>
          <p>{associationText(payload)}</p>
          {payload.correlation.spearman_rho == null ? (
            <p>
              Gyldige observasjoner: {payload.coverage.valid_observation_count}. Minimumskrav: {payload.correlation.minimum_observations} observasjoner,{" "}
              {payload.correlation.minimum_span_days} dager og minst 5 prosentpoeng variasjon i HRV-avvik.
            </p>
          ) : null}
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[32rem] text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">HRV relativt til normalt</th>
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">Antall løpeturer</th>
                  <th className="whitespace-nowrap py-1 pr-3 font-medium">Median km/t</th>
                  <th className="whitespace-nowrap py-1 font-medium">Median min/km</th>
                </tr>
              </thead>
              <tbody>
                {payload.hrv_groups.map((group) => (
                  <tr key={group.group} className="border-b border-slate-100">
                    <td className="whitespace-nowrap py-1 pr-3">{groupLabel(group)}</td>
                    <td className="whitespace-nowrap py-1 pr-3">{group.activity_count}</td>
                    <td className="whitespace-nowrap py-1 pr-3">{formatNumber(group.median_speed_kmh)}</td>
                    <td className="whitespace-nowrap py-1">{formatPace(group.median_pace_seconds_per_km)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-slate-500">Gruppene er operative analysegrenser. De rangeres ikke, og høyere HRV antas ikke å være bedre.</p>
          <p className="text-slate-500">{payload.limitations}</p>
        </div>
      ) : null}
    </section>
  );
}
