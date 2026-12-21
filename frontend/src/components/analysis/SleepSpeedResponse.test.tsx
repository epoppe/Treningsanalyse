import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { SleepSpeedResponsePayload } from "@/types/analysis";
import SleepSpeedResponse from "./SleepSpeedResponse";

const calls: Array<{ hr: number; months: number; enabled: boolean }> = [];
let queryState: {
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  data: SleepSpeedResponsePayload | undefined;
  refetch: jest.Mock;
} = {
  isLoading: false,
  isError: false,
  error: null,
  data: undefined,
  refetch: jest.fn(),
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useSleepSpeedResponse: (hr: number, months: number, _day: string | undefined, enabled = false) => {
    calls.push({ hr, months, enabled });
    return queryState;
  },
}));

function payload(overrides: Partial<SleepSpeedResponsePayload> = {}): SleepSpeedResponsePayload {
  return {
    status: "INSUFFICIENT_DATA",
    target_hr_bpm: 150,
    analysis_period: { as_of_date: "2026-12-21", months: 12, start: "2025-12-21", end: "2026-12-20" },
    coverage: {
      eligible_activity_count: 12,
      matched_sleep_count: 0,
      valid_observation_count: 0,
      sleep_coverage_pct: 0,
      excluded_activity_count: 12,
      exclusion_counts: { MISSING_SLEEP_DATA: 12 },
      first_observation_date: null,
      last_observation_date: null,
      median_sleep_hours: null,
      sleep_iqr_hours: null,
      coverage_denominator: "eligible_activity_count",
      coverage_definition: "Gyldige observasjoner delt på kvalifiserte løpeturer.",
    },
    correlation: {
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_OBSERVATIONS"],
      minimum_observations: 30,
      minimum_span_days: 60,
      minimum_sleep_iqr_hours: 0.5,
    },
    sleep_groups: [
      {
        group: "SHORT",
        activity_count: 0,
        median_sleep_hours: null,
        median_speed_kmh: null,
        median_pace_seconds_per_km: null,
        q1_speed_kmh: null,
        q3_speed_kmh: null,
        median_actual_hr: null,
        median_temperature_c: null,
        temperature_coverage_pct: null,
        quality: "INSUFFICIENT_DATA",
      },
      {
        group: "INTERMEDIATE",
        activity_count: 0,
        median_sleep_hours: null,
        median_speed_kmh: null,
        median_pace_seconds_per_km: null,
        q1_speed_kmh: null,
        q3_speed_kmh: null,
        median_actual_hr: null,
        median_temperature_c: null,
        temperature_coverage_pct: null,
        quality: "INSUFFICIENT_DATA",
      },
      {
        group: "LONG",
        activity_count: 0,
        median_sleep_hours: null,
        median_speed_kmh: null,
        median_pace_seconds_per_km: null,
        q1_speed_kmh: null,
        q3_speed_kmh: null,
        median_actual_hr: null,
        median_temperature_c: null,
        temperature_coverage_pct: null,
        quality: "INSUFFICIENT_DATA",
      },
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
  queryState = {
    isLoading: false,
    isError: false,
    error: null,
    data: payload(),
    refetch: jest.fn(),
  };
});

it("henter ikke søvnanalysen før aktivering", () => {
  render(<SleepSpeedResponse targetHrBpm={150} />);
  expect(screen.getByRole("heading", { name: "Søvn og løpsprestasjon" })).toBeInTheDocument();
  expect(calls.every((call) => call.enabled === false)).toBe(true);
  expect(screen.queryByText("Kvalifiserte løpeturer: 12")).not.toBeInTheDocument();
});

it("viser manglende søvngrunnlag med faktisk antall og minimumskrav", () => {
  render(<SleepSpeedResponse targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn søvn og løpsprestasjon" }));
  expect(calls.some((call) => call.enabled && call.months === 12 && call.hr === 150)).toBe(true);
  expect(screen.getByText("Kvalifiserte løpeturer: 12")).toBeInTheDocument();
  expect(screen.getByText("Løpeturer med gyldige søvndata: 0")).toBeInTheDocument();
  expect(screen.getByText("Det finnes foreløpig for få sammenlignbare løpeturer med registrert søvn til å vurdere sammenhengen.")).toBeInTheDocument();
  expect(screen.getByText(/Gyldige observasjoner: 0. Minimumskrav: 30 observasjoner/)).toBeInTheDocument();
  expect(screen.getByText("Under 6,5 timer")).toBeInTheDocument();
  expect(screen.getByText("6,5 til under 7,5 timer")).toBeInTheDocument();
  expect(screen.getByText("7,5 timer eller mer")).toBeInTheDocument();
});

it("viser forsiktig formulering ved positiv historisk sammenheng", () => {
  queryState.data = payload({
    status: "VALID",
    coverage: {
      ...payload().coverage,
      valid_observation_count: 32,
      sleep_coverage_pct: 80,
      median_sleep_hours: 7.2,
    },
    correlation: {
      ...payload().correlation,
      status: "VALID",
      spearman_rho: 0.41,
      quality_reasons: [],
    },
  });
  render(<SleepSpeedResponse targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn søvn og løpsprestasjon" }));
  expect(screen.getByText("Etter netter med lengre søvn har du historisk hatt høyere løpsfart ved samme puls. Andre forhold kan også ha påvirket resultatet.")).toBeInTheDocument();
  expect(screen.queryByText("Søvn de siste tre nettene")).not.toBeInTheDocument();
});

it("viser sammenleggbar trenetersanalyse uten nytt kall", () => {
  queryState.data = payload({
    cumulative_sleep_response: {
      status: "INSUFFICIENT_DATA",
      coverage: {
        eligible_activity_count: 12,
        matched_last_night_count: 0,
        complete_three_night_count: 0,
        valid_baseline_count: 0,
        valid_observation_count: 0,
        three_night_coverage_pct: 0,
        analysis_coverage_pct: 0,
        excluded_activity_count: 12,
        exclusion_counts: { MISSING_LAST_NIGHT_SLEEP: 12 },
        first_observation_date: null,
        last_observation_date: null,
        deviation_iqr_hours: null,
        median_baseline_valid_nights: null,
        three_night_coverage_denominator: "eligible_activity_count",
        analysis_coverage_denominator: "eligible_activity_count",
        coverage_definition: "Gyldige observasjoner delt på kvalifiserte løpeturer.",
      },
      baseline_method: {
        description: "Median av gyldige søvnnetter før trenettersvinduet.",
        window_days: 28,
        start_offset_days: 30,
        end_offset_days: 3,
        minimum_valid_nights: 21,
        excludes_current_three_nights: true,
        uses_future_nights: false,
      },
      correlation: {
        status: "INSUFFICIENT_DATA",
        spearman_rho: null,
        quality_reasons: ["INSUFFICIENT_OBSERVATIONS"],
        minimum_observations: 30,
        minimum_span_days: 60,
        minimum_deviation_iqr_hours: 1,
        overlapping_windows: true,
      },
      sleep_groups: [
        {
          group: "BELOW_USUAL",
          activity_count: 0,
          median_sleep_deviation_3d_hours: null,
          median_actual_sleep_3d_hours: null,
          median_last_night_sleep_hours: null,
          median_baseline_sleep_hours: null,
          median_speed_kmh: null,
          median_pace_seconds_per_km: null,
          q1_speed_kmh: null,
          q3_speed_kmh: null,
          median_actual_hr: null,
          median_temperature_c: null,
          quality: "INSUFFICIENT_DATA",
        },
        {
          group: "NEAR_USUAL",
          activity_count: 0,
          median_sleep_deviation_3d_hours: null,
          median_actual_sleep_3d_hours: null,
          median_last_night_sleep_hours: null,
          median_baseline_sleep_hours: null,
          median_speed_kmh: null,
          median_pace_seconds_per_km: null,
          q1_speed_kmh: null,
          q3_speed_kmh: null,
          median_actual_hr: null,
          median_temperature_c: null,
          quality: "INSUFFICIENT_DATA",
        },
        {
          group: "ABOVE_USUAL",
          activity_count: 0,
          median_sleep_deviation_3d_hours: null,
          median_actual_sleep_3d_hours: null,
          median_last_night_sleep_hours: null,
          median_baseline_sleep_hours: null,
          median_speed_kmh: null,
          median_pace_seconds_per_km: null,
          q1_speed_kmh: null,
          q3_speed_kmh: null,
          median_actual_hr: null,
          median_temperature_c: null,
          quality: "INSUFFICIENT_DATA",
        },
      ],
      quality_reasons: ["INSUFFICIENT_OBSERVATIONS", "LAST_NIGHT_SLEEP_DIFFERENCE"],
      limitations: "Personlig normalnivå er ikke dokumentert fysiologisk søvnbehov.",
      parameters: {},
    },
  });
  render(<SleepSpeedResponse targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn søvn og løpsprestasjon" }));
  expect(calls.filter((call) => call.enabled).length).toBe(1);
  fireEvent.click(screen.getByText("Søvn de siste tre nettene"));
  expect(screen.getByText("Personlig normalnivå er historisk søvnmengde, ikke dokumentert fysiologisk søvnbehov.")).toBeInTheDocument();
  expect(screen.getByText("Det finnes foreløpig for få løpeturer med komplett søvn de siste tre nettene og tilstrekkelig historikk til å vurdere sammenhengen.")).toBeInTheDocument();
  expect(screen.getByText("Under vanlig søvn")).toBeInTheDocument();
  expect(screen.getByText("Nær vanlig søvn")).toBeInTheDocument();
  expect(screen.getByText("Over vanlig søvn")).toBeInTheDocument();
  expect(screen.getByText("Median søvn siste natt")).toBeInTheDocument();
  expect(screen.getByText("Gruppene har ulik søvn siste natt.")).toBeInTheDocument();
  expect(screen.getByText("Målet inkluderer søvnen siste natt og kan derfor ikke alene vise effekten av de to tidligere nettene.")).toBeInTheDocument();
});

it("beskriver høyere søvnavvik uten å anta søvn over medianen", () => {
  const base = payload();
  queryState.data = payload({
    cumulative_sleep_response: {
      status: "VALID",
      coverage: {
        eligible_activity_count: 32,
        matched_last_night_count: 32,
        complete_three_night_count: 32,
        valid_baseline_count: 32,
        valid_observation_count: 32,
        three_night_coverage_pct: 100,
        analysis_coverage_pct: 100,
        excluded_activity_count: 0,
        exclusion_counts: {},
        first_observation_date: "2026-03-01",
        last_observation_date: "2026-06-01",
        deviation_iqr_hours: 1.4,
        median_baseline_valid_nights: 28,
        three_night_coverage_denominator: "eligible_activity_count",
        analysis_coverage_denominator: "eligible_activity_count",
        coverage_definition: "Gyldige observasjoner delt på kvalifiserte løpeturer.",
      },
      baseline_method: {
        description: "Median av gyldige søvnnetter før trenettersvinduet.",
        window_days: 28,
        start_offset_days: 30,
        end_offset_days: 3,
        minimum_valid_nights: 21,
        excludes_current_three_nights: true,
        uses_future_nights: false,
      },
      correlation: {
        status: "VALID",
        spearman_rho: 0.36,
        quality_reasons: [],
        minimum_observations: 30,
        minimum_span_days: 60,
        minimum_deviation_iqr_hours: 1,
        overlapping_windows: true,
      },
      sleep_groups: base.sleep_groups.map((group) => ({
        group: group.group,
        activity_count: 0,
        median_sleep_deviation_3d_hours: null,
        median_actual_sleep_3d_hours: null,
        median_last_night_sleep_hours: null,
        median_baseline_sleep_hours: null,
        median_speed_kmh: null,
        median_pace_seconds_per_km: null,
        q1_speed_kmh: null,
        q3_speed_kmh: null,
        median_actual_hr: null,
        median_temperature_c: null,
        quality: "INSUFFICIENT_DATA",
      })),
      quality_reasons: [],
      limitations: "Korrelasjon er ikke årsakseffekt.",
      parameters: {},
    },
  });
  render(<SleepSpeedResponse targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn søvn og løpsprestasjon" }));
  fireEvent.click(screen.getByText("Søvn de siste tre nettene"));
  expect(screen.getByText("Når det samlede søvnavviket de siste tre nettene har vært høyere, har du historisk hatt høyere løpsfart ved samme puls. Andre forhold kan også ha påvirket resultatet.")).toBeInTheDocument();
  expect(screen.queryByText(/har ligget høyere enn din historiske søvnmedian/)).not.toBeInTheDocument();
});
