import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { HrvSpeedResponsePayload } from "@/types/analysis";
import HrvSpeedResponse from "./HrvSpeedResponse";

const calls: Array<{ hr: number; months: number; enabled: boolean }> = [];
let queryState: {
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  data: HrvSpeedResponsePayload | undefined;
  refetch: jest.Mock;
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useHrvSpeedResponse: (hr: number, months: number, _day: string | undefined, enabled = false) => {
    calls.push({ hr, months, enabled });
    return queryState;
  },
}));

function payload(): HrvSpeedResponsePayload {
  return {
    status: "INSUFFICIENT_DATA",
    target_hr_bpm: 150,
    analysis_period: { as_of_date: "2026-12-21", months: 12, start: "2025-12-21", end: "2026-12-20" },
    coverage: {
      eligible_activity_count: 20,
      matched_hrv_count: 0,
      valid_baseline_count: 0,
      valid_observation_count: 0,
      hrv_coverage_pct: 0,
      baseline_coverage_pct: null,
      excluded_activity_count: 20,
      exclusion_counts: { MISSING_HRV: 20 },
      first_observation_date: null,
      last_observation_date: null,
    },
    baseline_method: {
      description: "Median av foregående 28 dager.",
      window_days: 28,
      minimum_valid_nights: 21,
      excludes_current_night: true,
      uses_garmin_baseline: false,
    },
    correlation: {
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_OBSERVATIONS"],
      minimum_observations: 30,
      minimum_span_days: 60,
      minimum_deviation_iqr_pct: 5,
    },
    hrv_groups: [
      { group: "BELOW_BASELINE", activity_count: 0, median_hrv_ms: null, median_baseline_hrv_ms: null, median_hrv_deviation_pct: null, median_speed_kmh: null, median_pace_seconds_per_km: null, q1_speed_kmh: null, q3_speed_kmh: null, median_actual_hr: null, median_temperature_c: null, median_sleep_hours: null, quality: "INSUFFICIENT_DATA" },
      { group: "NEAR_BASELINE", activity_count: 0, median_hrv_ms: null, median_baseline_hrv_ms: null, median_hrv_deviation_pct: null, median_speed_kmh: null, median_pace_seconds_per_km: null, q1_speed_kmh: null, q3_speed_kmh: null, median_actual_hr: null, median_temperature_c: null, median_sleep_hours: null, quality: "INSUFFICIENT_DATA" },
      { group: "ABOVE_BASELINE", activity_count: 0, median_hrv_ms: null, median_baseline_hrv_ms: null, median_hrv_deviation_pct: null, median_speed_kmh: null, median_pace_seconds_per_km: null, q1_speed_kmh: null, q3_speed_kmh: null, median_actual_hr: null, median_temperature_c: null, median_sleep_hours: null, quality: "INSUFFICIENT_DATA" },
    ],
    quality_reasons: ["INSUFFICIENT_OBSERVATIONS"],
    limitations: "Korrelasjon er ikke årsakseffekt.",
    parameters: {},
    calculation_seconds: 0.01,
  };
}

beforeEach(() => {
  calls.length = 0;
  queryState = { isLoading: false, isError: false, error: null, data: payload(), refetch: jest.fn() };
});

it("henter ikke HRV-analysen før aktivering", () => {
  render(<HrvSpeedResponse targetHrBpm={150} />);
  expect(screen.getByRole("heading", { name: "HRV og løpsprestasjon" })).toBeInTheDocument();
  expect(calls.every((call) => call.enabled === false)).toBe(true);
  expect(screen.queryByText("Kvalifiserte løpeturer: 20")).not.toBeInTheDocument();
});

it("viser manglende HRV-grunnlag med faktisk antall og minimumskrav", () => {
  render(<HrvSpeedResponse targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn HRV og løpsprestasjon" }));
  expect(calls.some((call) => call.enabled && call.months === 12)).toBe(true);
  expect(screen.getByText("Normalnivået beregnes fra medianen av dine HRV-målinger de foregående 28 dagene.")).toBeInTheDocument();
  expect(screen.getByText("Kvalifiserte løpeturer: 20")).toBeInTheDocument();
  expect(screen.getByText("Gyldige HRV-koblinger: 0")).toBeInTheDocument();
  expect(screen.getByText("Det finnes foreløpig for få løpeturer med pålitelige HRV-målinger og tilstrekkelig historikk til å vurdere sammenhengen.")).toBeInTheDocument();
  expect(screen.getByText("Under personlig normalnivå")).toBeInTheDocument();
  expect(screen.getByText("Rundt personlig normalnivå")).toBeInTheDocument();
  expect(screen.getByText("Over personlig normalnivå")).toBeInTheDocument();
});
