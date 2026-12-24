"use client";

import { useEffect, useState } from "react";
import { ThreeZoneIntensityDistribution } from "@/components/cockpit/ThreeZoneIntensityDistribution";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { fetchThresholdTime } from "@/dashboard/thresholdTimeApi";
import type { ThresholdTimePayload, ThresholdTimeQuality } from "@/types/thresholdTime";

const QUALITY_LABELS: Record<ThresholdTimeQuality, string> = {
  GOOD: "Godt",
  MODERATE: "Middels",
  LOW: "Begrenset",
  MISSING: "Mangler",
  UNCERTAIN: "Usikkert grunnlag",
};

export function formatDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "Ikke beregnet";
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  if (minutes === 0) return `${rest} sek`;
  return `${minutes} min ${rest} sek`;
}

function coverageLabel(payload: ThresholdTimePayload): string {
  if (payload.hr_coverage_pct === null) return "Ikke tilgjengelig";
  return `${Math.round(payload.hr_coverage_pct)} %`;
}

export function ThresholdTimeSection({ activityId }: { activityId: string }) {
  const [payload, setPayload] = useState<ThresholdTimePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    setHidden(false);
    fetchThresholdTime(activityId)
      .then((next) => {
        if (!cancelled) setPayload(next);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const message = err instanceof Error ? err.message : "Kunne ikke hente tid nær terskelpuls.";
        if (message === "activity is not a run") {
          setHidden(true);
          return;
        }
        setError(message);
      });
    return () => {
      cancelled = true;
    };
  }, [activityId]);

  if (hidden) return null;

  const missingLt2 = payload?.quality_flags.includes("MISSING_HISTORICAL_LT2") ?? false;
  const missingSeries = payload?.quality_flags.includes("MISSING_HR_TIMESERIES") ?? false;
  const lowCoverage =
    payload !== null &&
    (payload.quality === "LOW" || payload.quality_flags.includes("INSUFFICIENT_HR_COVERAGE"));
  const showMeasures = payload?.status === "OK" && payload.near_lt2_time_seconds !== null;

  return (
    <>
    <section
      aria-labelledby="threshold-time-heading"
      className="mt-4 rounded-lg border border-slate-200 bg-slate-50 px-3 py-3"
    >
      <h3 id="threshold-time-heading" className="text-sm font-semibold text-slate-900">
        Tid nær terskelpuls
        <InfoTooltip metric="threshold_time" />
      </h3>
      {!payload && !error ? <p className="mt-2 text-sm text-slate-600">Laster tid nær terskelpuls…</p> : null}
      {error ? <p className="mt-2 text-sm text-red-700">{error}</p> : null}
      {payload ? (
        <div className="mt-2 space-y-1 text-sm text-slate-700">
          {missingLt2 ? <p>Vi mangler en historisk terskelpuls for denne aktiviteten.</p> : null}
          {missingSeries && !missingLt2 ? (
            <p>Vi mangler pulsmålinger for denne aktiviteten, så tiden kan ikke beregnes.</p>
          ) : null}
          {payload.status !== "OK" && !missingLt2 && !missingSeries ? (
            <p>Det er ikke tilstrekkelig gyldig pulstid til å beregne tiden nær terskelpuls.</p>
          ) : null}
          {payload.lt2_hr_bpm !== null ? (
            <p>Historisk terskelpuls: {Math.round(payload.lt2_hr_bpm)} bpm</p>
          ) : null}
          {payload.display_lower_hr_bpm !== null && payload.display_upper_hr_bpm !== null ? (
            <p>
              Pulsområde: {payload.display_lower_hr_bpm}–{payload.display_upper_hr_bpm} bpm
            </p>
          ) : null}
          {showMeasures ? (
            <>
              <p>Registrert tid nær terskel: {formatDuration(payload.near_lt2_time_seconds)}</p>
              <p>Registrert tid over terskel: {formatDuration(payload.above_lt2_time_seconds)}</p>
              <p>Pulsdekning: {coverageLabel(payload)}</p>
              <p>Datagrunnlag: {QUALITY_LABELS[payload.quality]}</p>
            </>
          ) : null}
          {lowCoverage ? (
            <p>Begrenset pulsdekning kan ha ført til undervurdering av tiden i pulsområdet.</p>
          ) : null}
          {payload.quality === "UNCERTAIN" ? (
            <p>Dekningsgrunnlaget er ukjent eller avviker fra aktivitetens registrerte varighet.</p>
          ) : null}
          <p className="text-xs text-slate-600">
            Viser registrert tid med puls mellom 92 og 100 prosent av terskelpulsen som var
            tilgjengelig på aktivitetstidspunktet.
          </p>
          <p className="text-xs text-slate-600">
            Puls reagerer med forsinkelse. Målingen kan derfor avvike fra faktisk arbeidstid ved
            terskelintensitet.
          </p>
          <p className="text-xs text-slate-600">
            Tid nær terskelpuls og tid over terskelpuls er registrert pulstid. De kan overlappe med
            arbeidstiden i identifiserte arbeidsdrag og skal ikke summeres med den.
          </p>
        </div>
      ) : null}
    </section>
    {payload ? <ThreeZoneIntensityDistribution distribution={payload.intensity_distribution} /> : null}
    </>
  );
}
