import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { QualitySessionSpacingPayload } from "@/types/analysis";
import QualitySessionSpacing from "./QualitySessionSpacing";

const calls: Array<{ hr: number; months: number; enabled: boolean }> = [];
let queryState: {
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  data: QualitySessionSpacingPayload | undefined;
  refetch: jest.Mock;
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useQualitySessionSpacing: (hr: number, months: number, _day: string | undefined, enabled = false) => {
    calls.push({ hr, months, enabled });
    return queryState;
  },
}));

function emptyGroup(group: string) {
  return {
    group,
    session_pair_count: 0,
    median_interval_hours: null,
    median_speed_kmh: null,
    median_pace_seconds_per_km: null,
    q1_speed_kmh: null,
    q3_speed_kmh: null,
    median_actual_hr: null,
    median_temperature_c: null,
    median_intervening_running_minutes: null,
    previous_session_type_counts: {},
    current_session_type_counts: {},
    quality: "INSUFFICIENT_DATA",
  };
}

function payload(): QualitySessionSpacingPayload {
  return {
    status: "INSUFFICIENT_DATA",
    target_hr_bpm: 150,
    analysis_period: { as_of_date: "2026-12-21", months: 36, start: "2023-12-21", end: "2026-12-20" },
    coverage: {
      quality_session_count: 4,
      candidate_pair_count: 3,
      valid_interval_count: 1,
      valid_speed_observation_count: 0,
      valid_pair_count: 0,
      excluded_pair_count: 3,
      pair_coverage_pct: 0,
      exclusion_counts: { MISSING_SPEED_OBSERVATION: 3 },
      first_observation_date: null,
      last_observation_date: null,
    },
    correlation: {
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_PAIRS"],
      minimum_pairs: 30,
      minimum_span_days: 90,
      minimum_interval_iqr_hours: 24,
    },
    interval_groups: ["SHORT", "AROUND_48H", "AROUND_72H", "AROUND_96H", "LONG"].map(emptyGroup),
    quality_reasons: ["INSUFFICIENT_PAIRS"],
    limitations: "Korrelasjon er ikke årsakseffekt.",
    parameters: {},
    calculation_seconds: 0.01,
  };
}

beforeEach(() => {
  calls.length = 0;
  queryState = { isLoading: false, isError: false, error: null, data: payload(), refetch: jest.fn() };
});

it("henter ikke analysen før aktivering", () => {
  render(<QualitySessionSpacing targetHrBpm={150} />);
  expect(screen.getByRole("heading", { name: "Tid mellom kvalitetsøkter" })).toBeInTheDocument();
  expect(calls.every((call) => call.enabled === false)).toBe(true);
  expect(screen.queryByText("Gyldige øktpar: 0")).not.toBeInTheDocument();
});

it("viser manglende grunnlag uten å rangere intervallene", () => {
  render(<QualitySessionSpacing targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn tid mellom kvalitetsøkter" }));
  expect(calls.some((call) => call.enabled && call.months === 36)).toBe(true);
  expect(screen.getByText("Identifiserte kvalitetsøkter: 4")).toBeInTheDocument();
  expect(screen.getByText("Gyldige øktpar: 0")).toBeInTheDocument();
  expect(screen.getByText("Det finnes foreløpig for få sammenlignbare kvalitetsøkter til å vurdere sammenhengen.")).toBeInTheDocument();
  expect(screen.getByText("Tid mellom kvalitetsøkter sier ikke nødvendigvis hvor godt restituert du var.")).toBeInTheDocument();
  expect(screen.getAllByText("12–36 timer").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Omtrent 48 timer").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Omtrent 72 timer").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Omtrent 96 timer").length).toBeGreaterThan(0);
  expect(screen.getAllByText("108–168 timer").length).toBeGreaterThan(0);
  expect(screen.queryByText(/anbefalt/i)).not.toBeInTheDocument();
  expect(screen.queryByTestId("quality-session-spacing-reasons")).not.toBeInTheDocument();
  expect(screen.getByTestId("quality-session-spacing-diagnostics")).toBeInTheDocument();
});

it("viser kvalitetsårsaker når gruppene ikke er sammenlignbare", () => {
  queryState = {
    ...queryState,
    data: {
      ...payload(),
      status: "VALID",
      coverage: {
        ...payload().coverage,
        quality_session_count: 32,
        valid_pair_count: 30,
        pair_coverage_pct: 93.8,
      },
      correlation: {
        ...payload().correlation,
        status: "VALID",
        spearman_rho: 0.42,
        quality_reasons: [],
      },
      interval_groups: payload().interval_groups.map((group, index) => ({
        ...group,
        session_pair_count: index === 0 || index === 4 ? 5 : 0,
        median_actual_hr: index === 0 ? 148 : index === 4 ? 156 : null,
        median_temperature_c: index === 0 ? 4 : index === 4 ? 16 : null,
        median_intervening_running_minutes: index === 0 ? 20 : index === 4 ? null : null,
        current_session_type_counts: (index === 0 ? { threshold: 5 } : index === 4 ? { vo2_intervals: 5 } : {}) as Record<string, number>,
      })),
      quality_reasons: [
        "SYSTEMATIC_HR_DIFFERENCE",
        "TEMPERATURE_DIFFERENCE",
        "SESSION_TYPE_MIX_DIFFERENCE",
        "INTERVENING_LOAD_DIFFERENCE",
        "TEMPORAL_DISTRIBUTION_DIFFERENCE",
        "MISSING_INTERVENING_DURATION",
      ],
    },
  };
  render(<QualitySessionSpacing targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn tid mellom kvalitetsøkter" }));
  expect(screen.getByText("Du har historisk hatt høyere løpsfart ved samme puls når det har gått lengre tid mellom kvalitetsøktene.")).toBeInTheDocument();
  expect(screen.getByText("Gruppene har systematisk ulik faktisk puls.")).toBeInTheDocument();
  expect(screen.getByText("Gruppene har ulik temperatur.")).toBeInTheDocument();
  expect(screen.getByText("Gruppene har ulik fordeling av terskel- og VO2-økter.")).toBeInTheDocument();
  expect(screen.getByText("Gruppene har ulik mengde mellomliggende løping.")).toBeInTheDocument();
  expect(screen.getByText("Gruppene ligger ulikt i tid.")).toBeInTheDocument();
  expect(screen.getByText("Varighet mangler for noen mellomliggende løpeturer.")).toBeInTheDocument();
  expect(screen.getByText("terskel 5")).toBeInTheDocument();
  expect(screen.getByText("VO2-intervaller 5")).toBeInTheDocument();
});
