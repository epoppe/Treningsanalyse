import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { RestingHrSpeedResponsePayload } from "@/types/analysis";
import RestingHrSpeedResponse from "./RestingHrSpeedResponse";

const calls: Array<{ hr: number; months: number; enabled: boolean }> = [];
let queryState: {
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  data: RestingHrSpeedResponsePayload | undefined;
  refetch: jest.Mock;
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useRestingHrSpeedResponse: (hr: number, months: number, _day: string | undefined, enabled = false) => {
    calls.push({ hr, months, enabled });
    return queryState;
  },
}));

function payload(overrides: Partial<RestingHrSpeedResponsePayload> = {}): RestingHrSpeedResponsePayload {
  return {
    status: "INSUFFICIENT_DATA",
    target_hr_bpm: 150,
    analysis_period: { as_of_date: "2026-12-21", months: 12, start: "2025-12-21", end: "2026-12-20" },
    coverage: {
      eligible_activity_count: 20,
      eligible_day_count: 20,
      matched_resting_hr_count: 0,
      valid_baseline_count: 0,
      valid_observation_count: 0,
      resting_hr_coverage_pct: 0,
      analysis_coverage_pct: 0,
      excluded_activity_count: 20,
      exclusion_counts: { MISSING_RESTING_HR: 20 },
      first_observation_date: null,
      last_observation_date: null,
    },
    baseline_method: {
      description: "Median av de 28 foregående dagene.",
      window_days: 28,
      minimum_valid_days: 21,
      excludes_exposure_day: true,
      uses_seven_day_average: false,
    },
    correlation: {
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_OBSERVATIONS"],
      minimum_observations: 30,
      minimum_span_days: 60,
      minimum_deviation_iqr_bpm: 2,
    },
    resting_hr_groups: [
      { group: "BELOW_BASELINE", activity_count: 0, median_resting_hr_bpm: null, median_baseline_hr_bpm: null, median_deviation_bpm: null, median_speed_kmh: null, median_pace_seconds_per_km: null, q1_speed_kmh: null, q3_speed_kmh: null, median_actual_hr: null, median_temperature_c: null, temperature_coverage_pct: null, quality: "INSUFFICIENT_DATA" },
      { group: "NEAR_BASELINE", activity_count: 0, median_resting_hr_bpm: null, median_baseline_hr_bpm: null, median_deviation_bpm: null, median_speed_kmh: null, median_pace_seconds_per_km: null, q1_speed_kmh: null, q3_speed_kmh: null, median_actual_hr: null, median_temperature_c: null, temperature_coverage_pct: null, quality: "INSUFFICIENT_DATA" },
      { group: "ABOVE_BASELINE", activity_count: 0, median_resting_hr_bpm: null, median_baseline_hr_bpm: null, median_deviation_bpm: null, median_speed_kmh: null, median_pace_seconds_per_km: null, q1_speed_kmh: null, q3_speed_kmh: null, median_actual_hr: null, median_temperature_c: null, temperature_coverage_pct: null, quality: "INSUFFICIENT_DATA" },
    ],
    quality_reasons: ["INSUFFICIENT_OBSERVATIONS"],
    limitations: "Korrelasjon er ikke årsakseffekt.",
    parameters: {},
    calculation_seconds: 0.01,
    ...overrides,
  };
}

beforeEach(() => {
  calls.length = 0;
  queryState = { isLoading: false, isError: false, error: null, data: payload(), refetch: jest.fn() };
});

it("henter ikke hvilepulsanalysen før aktivering", () => {
  render(<RestingHrSpeedResponse targetHrBpm={150} />);
  expect(screen.getByRole("heading", { name: "Hvilepuls og løpsprestasjon" })).toBeInTheDocument();
  expect(calls.every((call) => call.enabled === false)).toBe(true);
  expect(screen.queryByText("Kvalifiserte løpedager: 20")).not.toBeInTheDocument();
});

it("viser manglende hvilepulsgrunnlag med faktisk antall", () => {
  render(<RestingHrSpeedResponse targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn hvilepuls og løpsprestasjon" }));
  expect(calls.some((call) => call.enabled && call.months === 12)).toBe(true);
  expect(screen.getByText("Hvilepulsen dagen før løpeturen sammenlignes med medianen for de 28 foregående dagene.")).toBeInTheDocument();
  expect(screen.getByText("Kvalifiserte løpedager: 20")).toBeInTheDocument();
  expect(screen.getByText("Gyldige observasjoner: 0")).toBeInTheDocument();
  expect(screen.getByText("For få løpeturer med registrert hvilepuls og tilstrekkelig historikk til å vurdere sammenhengen.")).toBeInTheDocument();
  expect(screen.getByText("Under personlig normalnivå")).toBeInTheDocument();
  expect(screen.getByText("Rundt personlig normalnivå")).toBeInTheDocument();
  expect(screen.getByText("Over personlig normalnivå")).toBeInTheDocument();
});

it("beskriver negativ sammenheng uten å rangere gruppene", () => {
  queryState = {
    ...queryState,
    data: payload({
      status: "VALID",
      correlation: {
        status: "VALID",
        spearman_rho: -0.42,
        quality_reasons: [],
        minimum_observations: 30,
        minimum_span_days: 60,
        minimum_deviation_iqr_bpm: 2,
      },
      quality_reasons: [],
      coverage: {
        eligible_activity_count: 40,
        eligible_day_count: 36,
        matched_resting_hr_count: 34,
        valid_baseline_count: 32,
        valid_observation_count: 32,
        resting_hr_coverage_pct: 85,
        analysis_coverage_pct: 88.9,
        excluded_activity_count: 8,
        exclusion_counts: {},
        first_observation_date: "2026-01-02",
        last_observation_date: "2026-06-01",
      },
    }),
  };
  render(<RestingHrSpeedResponse targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn hvilepuls og løpsprestasjon" }));
  expect(screen.getByText("Når hvilepulsen har ligget over ditt vanlige nivå, har du historisk hatt lavere løpsfart ved samme puls.")).toBeInTheDocument();
  expect(screen.getByText("Gruppene er operative analysegrenser. De rangeres ikke, og lavere hvilepulsavvik antas ikke alltid å være gunstig.")).toBeInTheDocument();
});
