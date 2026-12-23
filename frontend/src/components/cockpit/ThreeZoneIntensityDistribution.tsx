"use client";

import { useState } from "react";
import { formatDuration } from "@/components/cockpit/ThresholdTimeSection";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import type { ThreeZoneIntensityDistribution as Distribution } from "@/types/thresholdTime";

function formatPct(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "Ikke beregnet";
  const rounded = Math.round(value * 10) / 10;
  return `${Number.isInteger(rounded) ? rounded.toFixed(0) : rounded.toFixed(1).replace(".", ",")} %`;
}

const ZONES = [
  { key: "low", label: "Lav intensitet", hint: "Til og med LT1", seconds: "low_intensity_seconds", pct: "low_intensity_pct", bound: "low_display_hr", color: "bg-emerald-600" },
  { key: "moderate", label: "Moderat intensitet", hint: "Over LT1 og til og med LT2", seconds: "moderate_intensity_seconds", pct: "moderate_intensity_pct", bound: "moderate_display_hr", color: "bg-amber-500" },
  { key: "high", label: "Høy intensitet", hint: "Over LT2", seconds: "high_intensity_seconds", pct: "high_intensity_pct", bound: "high_display_hr", color: "bg-rose-600" },
] as const;

export function ThreeZoneIntensityDistribution({ distribution }: { distribution?: Distribution | null }) {
  const [open, setOpen] = useState(false);
  if (!distribution) return null;

  const info = distribution.threshold_information;
  const missingThreshold = distribution.quality_flags.includes("MISSING_LT2") || distribution.quality_flags.includes("MISSING_HISTORICAL_LT2");
  const missingSeries = distribution.quality_flags.includes("MISSING_HR_TIMESERIES");
  const showZones = distribution.status === "OK" && distribution.valid_hr_seconds !== null;
  const lowCoverage = distribution.quality === "LOW" || distribution.quality_flags.includes("INSUFFICIENT_HR_COVERAGE");

  return (
    <section
      aria-labelledby="three-zone-heading"
      className="mt-4 rounded-lg border border-slate-200 bg-white px-3 py-3 dark:border-slate-700 dark:bg-slate-900"
      data-testid="three-zone-intensity"
    >
      <h3 id="three-zone-heading" className="text-sm font-semibold text-slate-900 dark:text-slate-100">
        Intensitetsfordeling
        <InfoTooltip metric="intensity_distribution" />
        <InfoTooltip metric="lt1" />
        <InfoTooltip metric="lt2" />
      </h3>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
        Fordeling av registrert pulstid basert på din historiske terskelpuls.
      </p>

      {missingThreshold ? (
        <p className="mt-2 text-sm text-slate-700 dark:text-slate-200">
          Intensitetsfordelingen kan ikke beregnes fordi historisk terskelpuls mangler for aktivitetsdatoen.
        </p>
      ) : null}
      {missingSeries && !missingThreshold ? (
        <p className="mt-2 text-sm text-slate-700 dark:text-slate-200">
          Intensitetsfordelingen kan ikke beregnes fordi detaljerte pulsmålinger mangler.
        </p>
      ) : null}
      {!missingThreshold && !missingSeries && distribution.status !== "OK" ? (
        <p className="mt-2 text-sm text-slate-700 dark:text-slate-200">
          Det er ikke tilstrekkelig gyldig pulstid til å beregne intensitetsfordelingen.
        </p>
      ) : null}

      {showZones ? (
        <div className="mt-3 space-y-3">
          <div
            className="flex h-3 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
            role="img"
            aria-label="Stablet fordeling av gyldig registrert pulstid"
          >
            {ZONES.map((zone) => {
              const pct = distribution[zone.pct];
              if (pct === null || pct <= 0) return null;
              return <div key={zone.key} className={zone.color} style={{ width: `${pct}%` }} />;
            })}
          </div>
          <ul className="space-y-2">
            {ZONES.map((zone) => (
              <li key={zone.key} className="text-sm text-slate-800 dark:text-slate-100">
                <p className="font-medium">{zone.label}</p>
                <p className="text-slate-600 dark:text-slate-300">{zone.hint}</p>
                <p>{info[zone.bound] || "Pulsgrense ikke tilgjengelig"}</p>
                <p>{formatDuration(distribution[zone.seconds])}</p>
                <p>{formatPct(distribution[zone.pct])}</p>
              </li>
            ))}
          </ul>
          <p className="text-sm text-slate-700 dark:text-slate-200">
            Pulsdekning: {distribution.hr_coverage_pct === null ? "Ikke tilgjengelig" : `${Math.round(distribution.hr_coverage_pct)} %`}
          </p>
          {distribution.unknown_hr_seconds !== null && distribution.unknown_hr_seconds > 0 ? (
            <p className="text-sm text-slate-700 dark:text-slate-200">
              Tid uten gyldig puls: {formatDuration(distribution.unknown_hr_seconds)}. Denne tiden er ikke lavintensiv trening.
            </p>
          ) : null}
          {lowCoverage ? (
            <p className="text-sm text-slate-700 dark:text-slate-200">
              Begrenset pulsdekning. Manglende puls er vist separat og er ikke regnet som lav intensitet.
            </p>
          ) : null}
        </div>
      ) : null}

      <button
        type="button"
        className="mt-3 text-xs font-medium text-slate-700 underline dark:text-slate-200"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        Slik er intensiteten beregnet
      </button>
      {open ? (
        <div className="mt-2 space-y-1 text-xs text-slate-600 dark:text-slate-300">
          {info.lt2_hr_bpm !== null ? <p>Historisk LT2: {Math.round(info.lt2_hr_bpm)} bpm</p> : <p>Historisk LT2: mangler</p>}
          {info.lt1_is_estimated && info.lt1_hr_bpm !== null ? (
            <p>Estimert LT1: {Math.round(info.lt1_hr_bpm)} bpm</p>
          ) : (
            <p>LT1: {info.lt1_hr_bpm === null ? "mangler" : `${Math.round(info.lt1_hr_bpm)} bpm`}</p>
          )}
          <p>
            Pulsdekning: {distribution.hr_coverage_pct === null ? "Ikke tilgjengelig" : `${Math.round(distribution.hr_coverage_pct)} %`}
          </p>
          {info.lt2_source && info.lt2_source !== "MISSING" ? <p>Kilde for LT2: {info.lt2_source}</p> : null}
          {info.lt1_is_estimated ? (
            <p>
              LT1 er estimert til 85 prosent av din historiske terskelpuls. Fordelingen mellom lav og moderat
              intensitet er derfor usikker.
            </p>
          ) : null}
          <p>Dette er en tredelt intensitetsmodell. Grensene kan avvike fra Garmins pulssoner.</p>
          <p>Registrert puls påvirkes blant annet av pulsforsinkelse og pulsdrift.</p>
        </div>
      ) : null}
    </section>
  );
}
