import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { RecoveryAnalysisCoveragePayload } from "@/types/analysis";
import RecoveryAnalysisCoverage from "./RecoveryAnalysisCoverage";

const calls: Array<{ hr: number; day?: string; enabled: boolean; fit: boolean; manual: boolean }> = [];
let queryState: {
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  data: RecoveryAnalysisCoveragePayload | undefined;
  refetch: jest.Mock;
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useRecoveryAnalysisCoverage: (
    hr: number,
    day: string | undefined,
    enabled = false,
    basis?: { useFitIntervalFallback?: boolean; useManualSessionReviews?: boolean },
  ) => {
    calls.push({
      hr,
      day,
      enabled,
      fit: Boolean(basis?.useFitIntervalFallback),
      manual: Boolean(basis?.useManualSessionReviews),
    });
    return queryState;
  },
}));

function row(overrides: Partial<RecoveryAnalysisCoveragePayload["analyses"][number]> = {}): RecoveryAnalysisCoveragePayload["analyses"][number] {
  return {
    analysis_id: "SLEEP_DURATION",
    status: "INSUFFICIENT_DATA",
    observation_unit: "runs",
    analysis_period: { as_of_date: "2026-12-21", months: 12, start: "2025-12-21", end: "2026-12-20" },
    valid_observation_count: 0,
    source_coverage: {
      name: "matched_sleep_share_pct",
      numerator: 0,
      denominator: 20,
      denominator_unit: "eligible_activities",
      percentage: 0,
    },
    coverage_metrics: [
      {
        name: "sleep_coverage_pct",
        numerator: 0,
        denominator: 20,
        denominator_unit: "eligible_activities",
        percentage: 0,
      },
    ],
    coverage: {},
    correlation_status: "INSUFFICIENT_DATA",
    spearman_rho: null,
    correlation_quality_reasons: ["INSUFFICIENT_OBSERVATIONS"],
    quality_reasons: ["INSUFFICIENT_OBSERVATIONS", "MISSING_TEMPERATURE"],
    limitations: "Korrelasjon er ikke årsakseffekt.",
    exclusion_counts: { MISSING_SLEEP_DATA: 20 },
    bottlenecks: [{ reason: "MISSING_SLEEP_DATA", count: 20, stage: "SOURCE" }],
    minimum_requirements: { minimum_observations: 30 },
    group_counts: {},
    first_observation_date: null,
    last_observation_date: null,
    primary_reason: "INSUFFICIENT_OBSERVATIONS",
    error_message: null,
    ...overrides,
  };
}

function payload(): RecoveryAnalysisCoveragePayload {
  return {
    status: "INSUFFICIENT_DATA",
    as_of_date: "2026-12-21",
    target_hr_bpm: 150,
    classification_basis: { use_fit_interval_fallback: false, use_manual_session_reviews: false },
    analysis_count: 5,
    analyses: [
      row(),
      row({
        analysis_id: "CUMULATIVE_SLEEP_DEVIATION",
        observation_unit: "runs",
      }),
      row({
        analysis_id: "NIGHTLY_HRV",
        observation_unit: "nights",
        source_coverage: {
          name: "hrv_coverage_pct",
          numerator: 0,
          denominator: 20,
          denominator_unit: "eligible_activities",
          percentage: 0,
        },
      }),
      row({
        analysis_id: "RESTING_HR_DEVIATION",
        observation_unit: "run_days",
        valid_observation_count: 0,
      }),
      row({
        analysis_id: "QUALITY_SESSION_SPACING",
        observation_unit: "session_pairs",
        analysis_period: { as_of_date: "2026-12-21", months: 36, start: "2023-12-21", end: "2026-12-20" },
        source_coverage: {
          name: "pair_coverage_pct",
          numerator: 0,
          denominator: 0,
          denominator_unit: "candidate_pairs",
          percentage: null,
        },
      }),
    ],
    status_counts: { VALID: 0, INSUFFICIENT_DATA: 5, UNAVAILABLE: 0, ERROR: 0 },
    segment_load_count: 2,
    sleep_calculation_count: 1,
    limitations: "Ulike analyseperioder er ikke direkte sammenlignbare.",
    calculation_seconds: 0.02,
  };
}

beforeEach(() => {
  calls.length = 0;
  queryState = { isLoading: false, isError: false, error: null, data: payload(), refetch: jest.fn() };
});

it("kontrollerer ikke datagrunnlaget før aktivering", () => {
  render(<RecoveryAnalysisCoverage targetHrBpm={150} />);
  expect(screen.getByRole("heading", { name: "Datagrunnlag for restitusjonsanalyser" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Kontroller datagrunnlaget" })).toBeInTheDocument();
  expect(calls.every((call) => call.enabled === false)).toBe(true);
  expect(screen.queryByText("Søvnvarighet")).not.toBeInTheDocument();
});

it("viser fem analyser med periode, dekning og status etter aktivering", () => {
  render(<RecoveryAnalysisCoverage targetHrBpm={150} basis={{ useManualSessionReviews: true }} />);
  fireEvent.click(screen.getByRole("button", { name: "Kontroller datagrunnlaget" }));
  expect(calls.some((call) => call.enabled && call.manual)).toBe(true);
  expect(screen.getByText("Søvnvarighet")).toBeInTheDocument();
  expect(screen.getByText("Samlet søvnavvik")).toBeInTheDocument();
  expect(screen.getByText("Nattlig HRV")).toBeInTheDocument();
  expect(screen.getByText("Hvilepulsavvik")).toBeInTheDocument();
  expect(screen.getByText("Tid mellom kvalitetsøkter")).toBeInTheDocument();
  expect(screen.getByText("2023-12-21–2026-12-20 · 36 måneder")).toBeInTheDocument();
  expect(screen.getAllByText("0 løpeturer").length).toBeGreaterThan(0);
  expect(screen.getByText("0 løpedager")).toBeInTheDocument();
  expect(screen.getByText("0 netter")).toBeInTheDocument();
  expect(screen.getByText("0 øktpar")).toBeInTheDocument();
  expect(screen.getAllByText("0 av 20 kvalifiserte løpeturer (0 %)").length).toBeGreaterThan(0);
  expect(screen.getByText("0 av 0 kandidatpar (ikke beregnet)")).toBeInTheDocument();
  expect(screen.getAllByText("Utilstrekkelig datagrunnlag").length).toBe(5);
  expect(screen.queryByText(/anbefal/i)).not.toBeInTheDocument();
});

it("åpner detaljer og skiller beregningsfeil fra manglende data", () => {
  queryState.data = {
    ...payload(),
    status: "PARTIAL",
    analyses: payload().analyses.map((item) => (
      item.analysis_id === "NIGHTLY_HRV"
        ? { ...item, status: "ERROR", primary_reason: "CALCULATION_ERROR", error_message: "Analysen kunne ikke beregnes." }
        : item
    )),
  };
  render(<RecoveryAnalysisCoverage targetHrBpm={150} />);
  fireEvent.click(screen.getByRole("button", { name: "Kontroller datagrunnlaget" }));
  expect(screen.getByText("Beregningsfeil")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Nattlig HRV" }));
  expect(screen.getByText("Analysen kunne ikke beregnes.")).toBeInTheDocument();
  expect(screen.queryByText("secret stack")).not.toBeInTheDocument();
});
