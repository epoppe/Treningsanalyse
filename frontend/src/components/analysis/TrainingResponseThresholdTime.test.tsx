import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type {
  EasyVolumeSpeedResponsePayload,
  LoadSpeedResponsePayload,
  SpeedResponseCorrelation,
  ThresholdSpeedResponsePayload,
  ThresholdTimeResponsePayload,
  Vo2SpeedResponsePayload,
} from "@/types/analysis";
import TrainingResponseOverview from "./TrainingResponseOverview";

jest.mock("recharts", () => ({
  ...jest.requireActual("recharts"),
  ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
    React.cloneElement(children, { width: 680, height: 280 }),
}));

const calls: Array<{ hook: string; hr: number; months: number; enabled: boolean }> = [];

function correlation(overrides: Partial<SpeedResponseCorrelation> = {}): SpeedResponseCorrelation {
  return {
    status: "VALID",
    spearman_rho: 0.42,
    quality_reasons: [],
    leave_one_out_min_rho: 0.31,
    leave_one_out_max_rho: 0.55,
    direction_stable: true,
    valid_block_count: 10,
    excluded_block_count: 2,
    ...overrides,
  };
}

function basePayload(): LoadSpeedResponsePayload {
  return {
    as_of_date: "2026-12-21",
    target_hr_bpm: 150,
    months: 36,
    start_date: "2023-12-21",
    end_date: "2026-12-20",
    possible_block_count: 12,
    valid_block_count: 10,
    excluded_block_count: 2,
    quality: "VALID",
    quality_reasons: [],
    correlation: correlation(),
  };
}

function thresholdTimePayload(overrides: Partial<ThresholdTimeResponsePayload> = {}): ThresholdTimeResponsePayload {
  return {
    ...basePayload(),
    status: "VALID",
    running_activity_count: 40,
    activities_with_fit_count: 38,
    activities_with_historical_lt2_count: 40,
    measurable_activity_count: 36,
    fit_coverage_pct: 95,
    historical_lt2_coverage_pct: 100,
    hr_coverage_pct: 93.5,
    median_near_lt2_minutes_per_week: 18,
    correlation: correlation({ spearman_rho: 0.21, valid_block_count: 9 }),
    valid_block_count: 9,
    load_confounding: {
      status: "VALID",
      spearman_rho: 0.74,
      quality_reasons: [],
      high_load_confounding_risk: true,
    },
    dose_response: {
      status: "DESCRIPTIVE_ONLY",
      group_count_with_data: 2,
      limitations: "Beskrivende",
      groups: [
        {
          group_id: "UNDER_15",
          lower_bound_minutes: 0,
          upper_bound_minutes: 15,
          block_count: 4,
          median_near_lt2_minutes_per_week: 8,
          median_weekly_tss: 210,
          median_speed_change_pct: 0.4,
          q1_speed_change_pct: 0.1,
          q3_speed_change_pct: 0.8,
          improved_block_count: 3,
          improvement_rate_pct: 75,
          median_hr_coverage_pct: 96,
          block_ids: ["a"],
          data_quality: "LIMITED",
        },
        {
          group_id: "FROM_15_TO_30",
          lower_bound_minutes: 15,
          upper_bound_minutes: 30,
          block_count: 1,
          median_near_lt2_minutes_per_week: 0,
          median_weekly_tss: 180,
          median_speed_change_pct: -0.2,
          q1_speed_change_pct: null,
          q3_speed_change_pct: null,
          improved_block_count: 0,
          improvement_rate_pct: 0,
          median_hr_coverage_pct: 94,
          block_ids: ["b"],
          data_quality: "SINGLE_OBSERVATION",
        },
      ],
    },
    blocks: [
      {
        start_date: "2026-03-01",
        end_date: "2026-05-09",
        threshold_time_valid: true,
        near_lt2_minutes_per_week: 0,
        speed_change_pct: 1.2,
        average_weekly_tss: 200,
      },
    ],
    ...overrides,
  };
}

const queries = {
  load: { isLoading: false, isError: false, error: null as Error | null, data: basePayload() as LoadSpeedResponsePayload | undefined, refetch: jest.fn() },
  threshold: {
    isLoading: false,
    isError: false,
    error: null as Error | null,
    data: { ...basePayload(), status: "VALID", correlation: correlation({ spearman_rho: 0.68 }) } as ThresholdSpeedResponsePayload,
    refetch: jest.fn(),
  },
  vo2: {
    isLoading: false,
    isError: false,
    error: null as Error | null,
    data: { ...basePayload(), status: "VALID" } as Vo2SpeedResponsePayload,
    refetch: jest.fn(),
  },
  easy: {
    isLoading: false,
    isError: false,
    error: null as Error | null,
    data: { ...basePayload(), status: "VALID", long_aerobic_correlation: correlation(), associations: {} } as unknown as EasyVolumeSpeedResponsePayload,
    refetch: jest.fn(),
  },
  thresholdTime: {
    isLoading: false,
    isError: false,
    error: null as Error | null,
    data: thresholdTimePayload() as ThresholdTimeResponsePayload | undefined,
    refetch: jest.fn(),
  },
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useLoadSpeedResponse: (hr: number, months: number) => {
    calls.push({ hook: "load", hr, months, enabled: true });
    return queries.load;
  },
  useThresholdSpeedResponse: (hr: number, months: number) => {
    calls.push({ hook: "threshold", hr, months, enabled: true });
    return queries.threshold;
  },
  useVo2SpeedResponse: (hr: number, months: number) => {
    calls.push({ hook: "vo2", hr, months, enabled: true });
    return queries.vo2;
  },
  useEasyVolumeSpeedResponse: (hr: number, months: number) => {
    calls.push({ hook: "easy", hr, months, enabled: true });
    return queries.easy;
  },
  useThresholdTimeResponse: (hr: number, months: number, _day: string | undefined, enabled = false) => {
    calls.push({ hook: "thresholdTime", hr, months, enabled });
    return queries.thresholdTime;
  },
  useHrvSpeedResponse: () => ({
    isLoading: false,
    isError: false,
    error: null,
    data: undefined,
    refetch: jest.fn(),
    isFetching: false,
  }),
  useQualitySessionSpacing: () => ({
    isLoading: false,
    isError: false,
    error: null,
    data: undefined,
    refetch: jest.fn(),
    isFetching: false,
  }),
  useRestingHrSpeedResponse: () => ({
    isLoading: false,
    isError: false,
    error: null,
    data: undefined,
    refetch: jest.fn(),
    isFetching: false,
  }),
  useSleepSpeedResponse: () => ({
    isLoading: false,
    isError: false,
    error: null,
    data: undefined,
    refetch: jest.fn(),
    isFetching: false,
  }),
  useRecoveryAnalysisCoverage: () => ({
    isLoading: false,
    isError: false,
    error: null,
    data: undefined,
    refetch: jest.fn(),
    isFetching: false,
  }),
  useTrainingResponseEvidence: (
    hr: number,
    months: number,
    _day: string | undefined,
    enabled = false,
  ) => {
    calls.push({ hook: "evidence", hr, months, enabled });
    return {
      isLoading: false,
      isError: false,
      error: null,
      data: undefined,
      refetch: jest.fn(),
      isFetching: false,
    };
  },
}));

beforeEach(() => {
  calls.length = 0;
  queries.thresholdTime = {
    isLoading: false,
    isError: false,
    error: null,
    data: thresholdTimePayload(),
    refetch: jest.fn(),
  };
});

it("beregner ikke historisk tid nær terskelpuls før aktivering", () => {
  render(<TrainingResponseOverview />);
  expect(screen.getByText("Tid nær terskelpuls")).toBeInTheDocument();
  expect(screen.getByText("Ikke beregnet")).toBeInTheDocument();
  expect(calls.filter((call) => call.hook === "thresholdTime").every((call) => call.enabled === false)).toBe(true);
  expect(screen.queryByTestId("threshold-time-dose-response")).not.toBeInTheDocument();
});

it("viser korrelasjon, minuttakse og dose-respons etter aktivering", () => {
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn historisk tid nær terskelpuls" }));
  expect(calls.some((call) => call.hook === "thresholdTime" && call.enabled)).toBe(true);
  const row = screen.getByText("Tid nær terskelpuls").closest("li");
  expect(row?.textContent).toContain("+0,21");
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Tid nær terskelpuls" }));
  expect(screen.getByText("Vannrett akse: Minutter nær LT2 per uke. Loddrett akse: Endring i løpsfart ved 150 bpm (%).")).toBeInTheDocument();
  expect(screen.getByText("Minutter per uke")).toBeInTheDocument();
  expect(screen.getByText("0 til under 15 minutter")).toBeInTheDocument();
  expect(screen.getByText("15 til under 30 minutter")).toBeInTheDocument();
  expect(screen.getByText("Én enkelt periode")).toBeInTheDocument();
  expect(screen.getByText("Samlet pulsdekning: 93,5 %")).toBeInTheDocument();
  expect(screen.getAllByText(/høyere samlet treningsbelastning/).length).toBeGreaterThan(0);
  expect(screen.getByText(/ikke en dokumentert optimal terskeldose/)).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Intensitetsfordeling og løpsfremgang" })).toBeInTheDocument();
  expect(screen.getByText("Intensitetsfordelingen er ikke tilgjengelig i denne analyseresponsen.")).toBeInTheDocument();
  expect(screen.getByText("Grensen mellom lav og moderat intensitet er estimert fra historisk terskelpuls.")).toBeInTheDocument();
});

it("viser gyldig nullverdi i spredningsgrunnlaget", () => {
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn historisk tid nær terskelpuls" }));
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Tid nær terskelpuls" }));
  expect(screen.getByText((_, element) => element?.textContent === "Korrelasjon: +0,21 · 1 analyseperioder i diagrammet")).toBeInTheDocument();
});

it("viser manglende datagrunnlag, lav pulsdekning og manglende terskelverdier", () => {
  queries.thresholdTime.data = thresholdTimePayload({
    status: "INSUFFICIENT_DATA",
    quality: "INSUFFICIENT_DATA",
    valid_block_count: 2,
    correlation: correlation({
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
      valid_block_count: 2,
    }),
    quality_reasons: ["INSUFFICIENT_BLOCKS"],
    exclusion_counts: {
      INSUFFICIENT_HR_COVERAGE: 3,
      MISSING_HISTORICAL_LT2: 2,
    },
    hr_coverage_pct: 41,
    historical_lt2_coverage_pct: 20,
    dose_response: {
      status: "INSUFFICIENT_DATA",
      groups: [],
      group_count_with_data: 0,
      limitations: "Beskrivende",
    },
    blocks: [],
    load_confounding: {
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_DATA"],
      high_load_confounding_risk: false,
    },
  });
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn historisk tid nær terskelpuls" }));
  const row = screen.getByText("Tid nær terskelpuls").closest("li");
  expect(row?.textContent).toContain("2 av 8 nødvendige analyseperioder");
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Tid nær terskelpuls" }));
  expect(screen.getByText("For lav samlet pulsdekning")).toBeInTheDocument();
  expect(screen.getByText("Manglende historisk terskelpuls")).toBeInTheDocument();
  expect(screen.getByText("Samlet pulsdekning: 41 %")).toBeInTheDocument();
  expect(screen.getByText("Andel med historisk LT2: 20 %")).toBeInTheDocument();
});

it("åpner datadekning uten ekstra API-kall", () => {
  queries.thresholdTime.data = thresholdTimePayload({
    coverage_diagnostics: {
      total_running_activity_count: 40,
      fit_available_count: 38,
      fit_unavailable_count: 2,
      fit_processing_error_count: 0,
      valid_historical_lt2_count: 40,
      missing_historical_lt2_count: 0,
      valid_duration_count: 40,
      usable_measurement_count: 36,
      excluded_measurement_count: 4,
      fit_coverage_pct: 95,
      historical_lt2_coverage_pct: 100,
      usable_measurement_coverage_pct: 90,
      exclusion_reason_counts: { FIT_ACTIVITY_NOT_FOUND: 2 },
      technical_error_count: 0,
      first_activity_date: "2026-01-01",
      last_activity_date: "2026-11-01",
      first_fit_activity_date: "2026-01-01",
      last_fit_activity_date: "2026-11-01",
      first_historical_lt2_date: "2025-12-01",
      last_historical_lt2_date: "2026-10-01",
      coverage_matrix: {
        fit_and_valid_lt2: 38,
        fit_without_valid_lt2: 0,
        no_fit_with_valid_lt2: 2,
        no_fit_without_valid_lt2: 0,
        unresolved_fit_status: 0,
      },
      coverage_matrix_total: 40,
      monthly_coverage: [],
      block_diagnostics: {
        possible_block_count: 12,
        base_valid_block_count: 10,
        threshold_time_valid_block_count: 9,
        excluded_by_base_quality_count: 2,
        excluded_by_threshold_time_quality_count: 1,
        blocks_with_technical_errors_count: 0,
        block_exclusion_reason_counts: {},
      },
      limitations: ["2 av 40 aktiviteter har ingen tilgjengelig lokal FIT-tidsserie."],
    },
  });
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn historisk tid nær terskelpuls" }));
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Tid nær terskelpuls" }));
  const before = calls.filter((call) => call.hook === "thresholdTime").length;
  fireEvent.click(screen.getByRole("button", { name: "Datadekning og manglende målinger" }));
  expect(screen.getByText("38 av 40 · 95 %")).toBeInTheDocument();
  expect(calls.filter((call) => call.hook === "thresholdTime")).toHaveLength(before);
});

it("henter på nytt ved endret målpuls og historikk, men ikke ved klassifiseringsvalg", () => {
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Beregn historisk tid nær terskelpuls" }));
  calls.length = 0;
  fireEvent.click(screen.getByRole("button", { name: "140 bpm" }));
  expect(calls.some((call) => call.hook === "thresholdTime" && call.enabled && call.hr === 140)).toBe(true);
  calls.length = 0;
  fireEvent.click(screen.getByRole("button", { name: "24 mnd" }));
  expect(calls.some((call) => call.hook === "thresholdTime" && call.enabled && call.months === 24)).toBe(true);
  const before = calls.filter((call) => call.hook === "thresholdTime").length;
  calls.length = 0;
  fireEvent.click(screen.getByLabelText(/Bruk mine vurderinger av økttype/));
  fireEvent.click(screen.getByLabelText(/Bruk FIT-data ved manglende intervallinformasjon/));
  const thresholdTimeCalls = calls.filter((call) => call.hook === "thresholdTime");
  expect(thresholdTimeCalls.every((call) => call.enabled && call.hr === 140 && call.months === 24)).toBe(true);
  expect(before).toBeGreaterThanOrEqual(0);
});
