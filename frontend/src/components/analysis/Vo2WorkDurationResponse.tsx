"use client";

import { useState } from "react";
import { formatNbNumber, formatSignedPercent } from "@/components/analysis/trainingResponseScatterUtils";
import type {
  SpeedResponseCorrelation,
  Vo2WorkDurationDoseGroupId,
  Vo2WorkDurationResponse as Vo2WorkDurationResponsePayload,
} from "@/types/analysis";

const GROUP_LABELS: Record<Vo2WorkDurationDoseGroupId, string> = {
  ZERO: "0 minutter",
  OVER_0_TO_UNDER_10: "Over 0 til under 10 minutter",
  FROM_10_TO_UNDER_20: "10 til under 20 minutter",
  FROM_20_TO_UNDER_30: "20 til under 30 minutter",
  FROM_30: "30 minutter eller mer",
};

function formatRho(correlation: SpeedResponseCorrelation | undefined) {
  if (!correlation || correlation.status !== "VALID" || correlation.spearman_rho == null) return "Ikke beregnet";
  const value = correlation.spearman_rho;
  const formatted = new Intl.NumberFormat("nb-NO", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Math.abs(value));
  if (value > 0) return `+${formatted}`;
  if (value < 0) return `−${formatted}`;
  return formatted;
}

function formatMinutes(value: number | null) {
  if (value == null) return "—";
  return formatNbNumber(value, 1);
}

interface Vo2WorkDurationResponseProps {
  payload?: Vo2WorkDurationResponsePayload | null;
  showDoseResponse?: boolean;
}

export default function Vo2WorkDurationResponse({
  payload,
  showDoseResponse = false,
}: Vo2WorkDurationResponseProps) {
  const [comparisonOpen, setComparisonOpen] = useState(false);
  if (!payload) return null;
  const coverage = payload.work_duration_coverage;
  const comparison = payload.matched_block_comparison;
  const strongAssociation = payload.quality_flags.includes("HIGH_FREQUENCY_WORK_TIME_ASSOCIATION");
  const limited = coverage.vo2_session_count > coverage.vo2_sessions_with_complete_work_duration;

  return (
    <div className="mt-3 space-y-3 text-xs text-slate-700" data-testid="vo2-work-duration">
      <div className="space-y-1">
        <p>
          Arbeidstid kunne beregnes for {coverage.vo2_sessions_with_complete_work_duration} av{" "}
          {coverage.vo2_session_count} identifiserte VO2-økter.
        </p>
        <p>Identifiserte VO2-økter: {coverage.vo2_session_count}</p>
        <p>Økter med dokumentert arbeidstid: {coverage.vo2_sessions_with_complete_work_duration}</p>
        <p>Økter med ufullstendig arbeidstid: {coverage.vo2_sessions_with_partial_work_duration}</p>
        <p>Gyldige analyseperioder for arbeidstid: {payload.valid_block_count}</p>
        <p>
          Perioder ekskludert på grunn av manglende arbeidstid:{" "}
          {coverage.blocks_excluded_for_missing_work_duration}
        </p>
        {limited ? (
          <p>
            Enkelte intervalløkter mangler tilstrekkelig informasjon om arbeidsdragene. Perioder med
            ufullstendig arbeidstid er utelatt.
          </p>
        ) : null}
        <p>
          Registrert arbeidstid er hele varigheten av identifiserte arbeidsdrag i en samlet høyintensiv
          intervallstruktur. Det er ikke det samme som fysiologisk tid ved VO2max.
        </p>
      </div>

      {showDoseResponse ? (
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-xs">
            <caption className="mb-1 text-left font-medium text-slate-800">
              Høyintensiv arbeidstid per uke
            </caption>
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-1 pr-3 font-medium">Arbeidstid</th>
                <th className="py-1 pr-3 font-medium">Perioder</th>
                <th className="py-1 pr-3 font-medium">Median min/uke</th>
                <th className="py-1 pr-3 font-medium">Median VO2-økter</th>
                <th className="py-1 pr-3 font-medium">Median fartsendring</th>
                <th className="py-1 font-medium">Andel med fremgang</th>
              </tr>
            </thead>
            <tbody>
              {payload.dose_response.groups.map((group) => (
                <tr key={group.group_id} className="border-b border-slate-100">
                  <td className="py-1 pr-3">{GROUP_LABELS[group.group_id]}</td>
                  <td className="py-1 pr-3">{group.block_count}</td>
                  <td className="py-1 pr-3">{formatMinutes(group.median_work_minutes_per_week)}</td>
                  <td className="py-1 pr-3">{formatMinutes(group.median_vo2_session_count)}</td>
                  <td className="py-1 pr-3">
                    {group.median_speed_change_pct == null ? "—" : formatSignedPercent(group.median_speed_change_pct)}
                  </td>
                  <td className="py-1">
                    {group.improvement_rate_pct == null ? "—" : `${formatNbNumber(group.improvement_rate_pct, 0)} %`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-slate-500">
            Gruppegrensene er beskrivende kategorier. De er ikke anbefalte treningsdoser.
          </p>
        </div>
      ) : null}

      <div>
        <button
          type="button"
          className="text-left text-xs font-medium text-slate-800 underline"
          aria-expanded={comparisonOpen}
          onClick={() => setComparisonOpen((open) => !open)}
        >
          Antall økter eller samlet arbeidstid?
        </button>
        {comparisonOpen ? (
          <div className="mt-2 space-y-1" data-testid="vo2-matched-comparison">
            <p>Samme {comparison.common_block_count} analyseperioder:</p>
            <p>Antall VO2-økter: ρ = {formatRho(comparison.frequency_speed_correlation)}</p>
            <p>Samlet høyintensiv arbeidstid: ρ = {formatRho(comparison.work_time_speed_correlation)}</p>
            <p>Innbyrdes sammenheng:</p>
            <p>Antall økter og arbeidstid: ρ = {formatRho(comparison.frequency_work_time_correlation)}</p>
            <p>Begge sammenhengene er beregnet på de samme analyseperiodene.</p>
            <p>
              Forskjellen i korrelasjon kan skyldes tilfeldig variasjon eller andre forskjeller mellom
              treningsperiodene.
            </p>
            {strongAssociation ? (
              <p>
                Antall intervalløkter og samlet arbeidstid varierer i stor grad sammen. Det er vanskelig å
                skille betydningen av dem.
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
