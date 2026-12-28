"use client";

import { AnalysisEmpty, AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { usePersonalBaselines } from "@/hooks/useAnalysisWorkspace";
import type { ComparableHrAtSpeed } from "@/types/analysis";

const LABELS: Record<string, string> = {
  hrv_rmssd: "HRV (RMSSD)",
  resting_heart_rate: "Hvilepuls",
  sleep_hours: "Søvn (timer)",
  body_battery_max: "Body Battery",
  hr_at_standardized_speed: "Puls ved jevn fart",
  running_economy: "Løpsøkonomi",
  aerobic_decoupling: "Aerob dekobling",
  recovery_after_hard_h: "Restitusjon etter hard økt (t)",
};

const QUALITY_LABELS: Record<ComparableHrAtSpeed["quality"], string> = {
  GOOD: "Godt datagrunnlag",
  MODERATE: "Moderat datagrunnlag",
  LOW: "Begrenset datagrunnlag",
  INSUFFICIENT_DATA: "Utilstrekkelig datagrunnlag",
};

function formatNumber(value: number, digits = 1) {
  return new Intl.NumberFormat("nb-NO", { maximumFractionDigits: digits }).format(value);
}

function formatHrDelta(value: number) {
  const rounded = Math.round(value);
  if (rounded > 0) return `+${rounded} bpm`;
  if (rounded < 0) return `−${Math.abs(rounded)} bpm`;
  return "0 bpm";
}

function ComparableHrSection({ comparison }: { comparison: ComparableHrAtSpeed }) {
  const delta = comparison.median_hr_delta;
  return (
    <section className="mt-4 rounded-lg bg-slate-50 px-3 py-3">
      <h3 className="text-sm font-semibold text-slate-900">
        Puls ved sammenlignbar løpsfart
        <InfoTooltip metric="hr_at_standardized_speed" />
      </h3>
      {delta != null && comparison.conclude ? (
        <p className="mt-1 text-lg font-semibold text-slate-900">{formatHrDelta(delta)}</p>
      ) : (
        <p className="mt-1 text-sm text-slate-600">Ingen konklusjon om utvikling</p>
      )}
      {comparison.median_hr_previous != null && (
        <p className="mt-2 text-sm text-slate-700">Tidligere periode: {formatNumber(comparison.median_hr_previous, 0)} bpm</p>
      )}
      {comparison.median_hr_recent != null && (
        <p className="text-sm text-slate-700">Siste periode: {formatNumber(comparison.median_hr_recent, 0)} bpm</p>
      )}
      {comparison.median_speed_previous_kmh != null && (
        <p className="mt-2 text-sm text-slate-700">
          Tidligere medianfart: {formatNumber(comparison.median_speed_previous_kmh)} km/t
        </p>
      )}
      {comparison.median_speed_recent_kmh != null && (
        <p className="text-sm text-slate-700">
          Siste medianfart: {formatNumber(comparison.median_speed_recent_kmh)} km/t
        </p>
      )}
      {comparison.comparable_speed_kmh != null && comparison.comparable_pace_min_per_km && (
        <p className="text-sm text-slate-700">
          Sammenlignbar fart: {formatNumber(comparison.comparable_speed_kmh)} km/t
          {` (${comparison.comparable_pace_min_per_km} min/km)`}
        </p>
      )}
      <p className="mt-2 text-sm text-slate-700">{comparison.pair_count} sammenlignbare øktpar</p>
      <p className="text-sm text-slate-700">{QUALITY_LABELS[comparison.quality]}</p>
      {comparison.explanation && <p className="mt-2 text-xs text-slate-500">{comparison.explanation}</p>}
    </section>
  );
}

export default function PersonalBaselines() {
  const query = usePersonalBaselines();
  if (query.isLoading) return <AnalysisSkeleton className="h-40" />;
  if (query.isError) {
    return <AnalysisError title="Kunne ikke hente personlige normalverdier" onRetry={() => query.refetch()} />;
  }
  const metrics = query.data?.metrics || {};
  const missingReasons = query.data?.missing_reasons || {};
  const comparison = query.data?.comparable_hr_at_speed;
  const entries = Object.entries(LABELS);
  const hasAny = entries.some(([key]) => metrics[key]) || Boolean(comparison);
  if (!hasAny) {
    return (
      <AnalysisEmpty
        title="Ingen personlige normalverdier ennå"
        description="Baselines krever målinger før dagens dato. Manglende verdier fylles ikke inn."
      />
    );
  }
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">Personlige normalverdier</h2>
      <p className="mt-1 text-xs text-slate-500">
        Median og MAD for 28 dager, beregnet til og med {query.data?.baseline_ends}. Dagens måling inngår ikke.
        <InfoTooltip metric="median" />
        <InfoTooltip metric="mad" />
      </p>
      <dl className="mt-3 grid gap-2 md:grid-cols-2">
        {entries.map(([key, label]) => {
          const row = metrics[key];
          return (
            <div key={key} className="rounded-lg bg-slate-50 px-3 py-2">
              <dt className="text-xs text-slate-500">
                {label}
                {key === "hrv_rmssd" ? <InfoTooltip metric="hrv" /> : null}
                {key === "resting_heart_rate" ? <InfoTooltip metric="resting_heart_rate" /> : null}
                {key === "body_battery_max" ? <InfoTooltip metric="body_battery" /> : null}
                {key === "hr_at_standardized_speed" ? <InfoTooltip metric="hr_at_standardized_speed" /> : null}
                {key === "running_economy" ? <InfoTooltip metric="running_economy" /> : null}
                {key === "aerobic_decoupling" ? <InfoTooltip metric="hr_drift" /> : null}
              </dt>
              <dd className="text-sm font-medium text-slate-900">
                {row ? `${row.median} · MAD ${row.mad} · n=${row.n}` : "Mangler"}
              </dd>
              {!row && missingReasons[key] ? (
                <p className="mt-1 text-xs text-slate-500">{missingReasons[key]}</p>
              ) : null}
            </div>
          );
        })}
      </dl>
      {comparison && <ComparableHrSection comparison={comparison} />}
    </section>
  );
}
