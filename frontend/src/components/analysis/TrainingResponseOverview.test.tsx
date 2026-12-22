import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import type {
  EasyVolumeSpeedResponsePayload,
  LoadSpeedResponsePayload,
  SpeedResponseAssociation,
  SpeedResponseCorrelation,
  ThresholdSpeedResponsePayload,
  Vo2SpeedResponsePayload,
} from "@/types/analysis";
import TrainingResponseOverview, { formatRho, normalizeTrainingResponses } from "./TrainingResponseOverview";

jest.mock("recharts", () => ({
  ...jest.requireActual("recharts"),
  ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
    React.cloneElement(children, { width: 680, height: 280 }),
}));

const calls: Array<{
  hook: string;
  hr: number;
  months: number;
  enabled: boolean;
  fit: boolean;
  manual: boolean;
}> = [];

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

function association(overrides: Partial<SpeedResponseAssociation> = {}): SpeedResponseAssociation {
  return {
    status: "VALID",
    spearman_rho: 0.2,
    quality_reasons: [],
    confounding_risk: false,
    association_risk: false,
    high_load_confounding_risk: false,
    ...overrides,
  };
}

function basePayload(overrides: Partial<LoadSpeedResponsePayload> = {}): LoadSpeedResponsePayload {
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
    ...overrides,
  };
}

function loadPayload(overrides: Partial<LoadSpeedResponsePayload> = {}): LoadSpeedResponsePayload {
  return basePayload(overrides);
}

function thresholdPayload(overrides: Partial<ThresholdSpeedResponsePayload> = {}): ThresholdSpeedResponsePayload {
  const { dose_response: _doseResponse, ...base } = basePayload();
  return {
    ...base,
    status: "VALID",
    correlation: correlation({ spearman_rho: 0.68 }),
    load_confounding: association({ high_load_confounding_risk: false, spearman_rho: 0.2 }),
    ...overrides,
  };
}

function vo2Payload(overrides: Partial<Vo2SpeedResponsePayload> = {}): Vo2SpeedResponsePayload {
  const { dose_response: _doseResponse, ...base } = basePayload();
  return {
    ...base,
    status: "VALID",
    correlation: correlation({ spearman_rho: -0.34 }),
    load_confounding: association(),
    threshold_confounding: association(),
    ...overrides,
  };
}

function vo2Dose(labelChange: number, thresholdCount: number): Vo2SpeedResponsePayload["dose_response"] {
  return {
    status: "DESCRIPTIVE_ONLY",
    method: "test",
    exposure_unit: "vo2_sessions_per_28_days",
    valid_block_count: 3,
    minimum_comparison_group_size: 3,
    populated_group_count: 1,
    comparable_group_count: 1,
    groups: [{
      group_id: "ONE_TO_TWO",
      min_session_count: 1,
      max_session_count: 2,
      block_count: 3,
      median_vo2_session_count: 2,
      median_vo2_sessions_per_week: 0.5,
      median_threshold_session_count: thresholdCount,
      median_weekly_tss: 240,
      median_speed_change_pct: labelChange,
      mean_speed_change_pct: labelChange,
      q1_speed_change_pct: labelChange,
      q3_speed_change_pct: labelChange,
      min_speed_change_pct: labelChange,
      max_speed_change_pct: labelChange,
      improved_block_count: 2,
      unchanged_block_count: 1,
      declined_block_count: 0,
      improvement_rate_pct: 66.7,
      median_classification_coverage_pct: 100,
      fully_classified_block_count: 3,
      partially_classified_block_count: 0,
      unknown_running_activity_count: 0,
      block_ids: ["a", "b", "c"],
      data_quality: "LIMITED",
      quality_flags: ["LIMITED"],
      leave_one_out_median_min_pct: labelChange,
      leave_one_out_median_max_pct: labelChange,
      median_direction_stable: true,
    }],
    comparisons: [],
    quality_flags: ["LIMITED"],
    quality_reasons: ["NO_COMPARABLE_ADJACENT_GROUPS"],
    limitations: "test",
  };
}

function easyPayload(overrides: Partial<EasyVolumeSpeedResponsePayload> = {}): EasyVolumeSpeedResponsePayload {
  return {
    ...basePayload(),
    status: "VALID",
    correlation: correlation({ spearman_rho: 0.21 }),
    long_aerobic_correlation: correlation({ spearman_rho: 0 }),
    associations: {
      average_weekly_tss: association(),
      total_running_minutes: association(),
      threshold_session_count: association(),
      vo2_session_count: association(),
    },
    ...overrides,
  };
}

const queries = {
  load: { isLoading: false, isError: false, error: null as Error | null, data: loadPayload() as LoadSpeedResponsePayload | undefined, refetch: jest.fn() },
  threshold: { isLoading: false, isError: false, error: null as Error | null, data: thresholdPayload() as ThresholdSpeedResponsePayload | undefined, refetch: jest.fn() },
  vo2: { isLoading: false, isError: false, error: null as Error | null, data: vo2Payload() as Vo2SpeedResponsePayload | undefined, refetch: jest.fn() },
  easy: { isLoading: false, isError: false, error: null as Error | null, data: easyPayload() as EasyVolumeSpeedResponsePayload | undefined, refetch: jest.fn() },
  thresholdTime: { isLoading: false, isError: false, error: null as Error | null, data: undefined as undefined, refetch: jest.fn() },
};

const selectedQueries = {
  threshold: { isLoading: false, isError: false, error: null as Error | null, data: thresholdPayload() as ThresholdSpeedResponsePayload | undefined, refetch: jest.fn(), isFetching: false },
  vo2: { isLoading: false, isError: false, error: null as Error | null, data: vo2Payload() as Vo2SpeedResponsePayload | undefined, refetch: jest.fn(), isFetching: false },
  easy: { isLoading: false, isError: false, error: null as Error | null, data: easyPayload() as EasyVolumeSpeedResponsePayload | undefined, refetch: jest.fn(), isFetching: false },
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useLoadSpeedResponse: (hr: number, months: number) => {
    calls.push({ hook: "load", hr, months, enabled: true, fit: false, manual: false });
    return queries.load;
  },
  useThresholdSpeedResponse: (
    hr: number,
    months: number,
    _day: string | undefined,
    enabled = true,
    basis?: { useFitIntervalFallback?: boolean; useManualSessionReviews?: boolean },
  ) => {
    calls.push({
      hook: "threshold",
      hr,
      months,
      enabled,
      fit: Boolean(basis?.useFitIntervalFallback),
      manual: Boolean(basis?.useManualSessionReviews),
    });
    return basis?.useFitIntervalFallback || basis?.useManualSessionReviews ? selectedQueries.threshold : queries.threshold;
  },
  useVo2SpeedResponse: (
    hr: number,
    months: number,
    _day: string | undefined,
    enabled = true,
    basis?: { useFitIntervalFallback?: boolean; useManualSessionReviews?: boolean },
  ) => {
    calls.push({
      hook: "vo2",
      hr,
      months,
      enabled,
      fit: Boolean(basis?.useFitIntervalFallback),
      manual: Boolean(basis?.useManualSessionReviews),
    });
    return basis?.useFitIntervalFallback || basis?.useManualSessionReviews ? selectedQueries.vo2 : queries.vo2;
  },
  useThresholdTimeResponse: (hr: number, months: number, _day: string | undefined, enabled = false) => {
    calls.push({ hook: "thresholdTime", hr, months, enabled, fit: false, manual: false });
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
  useSleepSpeedResponse: (hr: number, months: number, _day: string | undefined, enabled = false) => {
    calls.push({ hook: "sleep", hr, months, enabled, fit: false, manual: false });
    return { isLoading: false, isError: false, error: null, data: undefined, refetch: jest.fn(), isFetching: false };
  },
  useRecoveryAnalysisCoverage: (
    hr: number,
    _day: string | undefined,
    enabled = false,
    basis?: { useFitIntervalFallback?: boolean; useManualSessionReviews?: boolean },
  ) => {
    calls.push({
      hook: "coverage",
      hr,
      months: 36,
      enabled,
      fit: Boolean(basis?.useFitIntervalFallback),
      manual: Boolean(basis?.useManualSessionReviews),
    });
    return {
      isLoading: false,
      isError: false,
      error: null,
      data: undefined,
      refetch: jest.fn(),
      isFetching: false,
    };
  },
  useTrainingResponseEvidence: (
    hr: number,
    months: number,
    _day: string | undefined,
    enabled = false,
    basis?: { useFitIntervalFallback?: boolean; useManualSessionReviews?: boolean },
  ) => {
    calls.push({
      hook: "evidence",
      hr,
      months,
      enabled,
      fit: Boolean(basis?.useFitIntervalFallback),
      manual: Boolean(basis?.useManualSessionReviews),
    });
    return {
      isLoading: false,
      isError: false,
      error: null,
      data: undefined,
      refetch: jest.fn(),
      isFetching: false,
    };
  },
  useEasyVolumeSpeedResponse: (
    hr: number,
    months: number,
    _day: string | undefined,
    enabled = true,
    basis?: { useFitIntervalFallback?: boolean; useManualSessionReviews?: boolean },
  ) => {
    calls.push({
      hook: "easy",
      hr,
      months,
      enabled,
      fit: Boolean(basis?.useFitIntervalFallback),
      manual: Boolean(basis?.useManualSessionReviews),
    });
    return basis?.useFitIntervalFallback || basis?.useManualSessionReviews ? selectedQueries.easy : queries.easy;
  },
}));

beforeEach(() => {
  calls.length = 0;
  queries.load = { isLoading: false, isError: false, error: null, data: loadPayload(), refetch: jest.fn() };
  queries.threshold = { isLoading: false, isError: false, error: null, data: thresholdPayload(), refetch: jest.fn() };
  queries.vo2 = { isLoading: false, isError: false, error: null, data: vo2Payload(), refetch: jest.fn() };
  queries.easy = { isLoading: false, isError: false, error: null, data: easyPayload(), refetch: jest.fn() };
  queries.thresholdTime = { isLoading: false, isError: false, error: null, data: undefined, refetch: jest.fn() };
  selectedQueries.threshold = { isLoading: false, isError: false, error: null, data: thresholdPayload(), refetch: jest.fn(), isFetching: false };
  selectedQueries.vo2 = { isLoading: false, isError: false, error: null, data: vo2Payload(), refetch: jest.fn(), isFetching: false };
  selectedQueries.easy = { isLoading: false, isError: false, error: null, data: easyPayload(), refetch: jest.fn(), isFetching: false };
});

it("viser alle fem treningsvariabler i fast rekkefølge", () => {
  render(<TrainingResponseOverview />);
  const titles = ["Samlet treningsbelastning", "Terskeltrening", "Tid nær terskelpuls", "VO2-intervaller", "Rolig løpsvolum", "Langturer"];
  const nodes = titles.map((title) => screen.getByText(title));
  for (let index = 0; index < nodes.length - 1; index += 1) {
    expect(nodes[index].compareDocumentPosition(nodes[index + 1]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  }
  expect(screen.getByText("Hva henger sammen med din løpsfremgang?")).toBeInTheDocument();
  expect(calls.filter((call) => call.enabled && call.hr === 150 && call.months === 36 && !call.fit && !call.manual)).toHaveLength(4);
});

it("lager fem resultater fra fire API-responser", () => {
  const rows = normalizeTrainingResponses({
    load: loadPayload(),
    threshold: thresholdPayload(),
    vo2: vo2Payload(),
    easy: easyPayload(),
  });
  expect(rows).toHaveLength(5);
  expect(rows.map((row) => row.id)).toEqual(["load", "threshold", "vo2", "easy", "long"]);
});

it("plasserer positive og negative korrelasjoner riktig", () => {
  render(<TrainingResponseOverview />);
  expect(screen.getByText("+0,68")).toBeInTheDocument();
  expect(screen.getByText("−0,34")).toBeInTheDocument();
  expect(document.querySelector('[data-rho-side="positive"]')).toBeTruthy();
  expect(document.querySelector('[data-rho-side="negative"]')).toBeTruthy();
  expect(document.querySelector('[data-bar="positive"]')).toBeTruthy();
  expect(document.querySelector('[data-bar="negative"]')).toBeTruthy();
});

it("viser gyldig korrelasjon lik null", () => {
  render(<TrainingResponseOverview />);
  expect(screen.getByText("0,00")).toBeInTheDocument();
  expect(document.querySelector('[data-rho-side="zero"]')).toBeTruthy();
});

it("viser manglende korrelasjon uten å bruke null", () => {
  queries.load.data = loadPayload({
    quality: "INSUFFICIENT_DATA",
    valid_block_count: 5,
    correlation: correlation({
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      direction_stable: null,
      leave_one_out_min_rho: null,
      leave_one_out_max_rho: null,
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
    }),
  });
  render(<TrainingResponseOverview />);
  expect(screen.getByText("5 av 8 nødvendige analyseperioder")).toBeInTheDocument();
  expect(screen.getByText("Samlet treningsbelastning").closest("li")?.textContent).not.toContain("0,00");
});

it("viser korrelasjon lik +1 og -1", () => {
  queries.threshold.data = thresholdPayload({ correlation: correlation({ spearman_rho: 1 }) });
  queries.vo2.data = vo2Payload({ correlation: correlation({ spearman_rho: -1 }) });
  render(<TrainingResponseOverview />);
  expect(screen.getByText("+1,00")).toBeInTheDocument();
  expect(screen.getByText("−1,00")).toBeInTheDocument();
});

it("viser stabil og ustabil retning", () => {
  queries.vo2.data = vo2Payload({
    correlation: correlation({ spearman_rho: -0.34, direction_stable: false }),
  });
  render(<TrainingResponseOverview />);
  expect(screen.getAllByText(/Stabil retning/).length).toBeGreaterThan(0);
  expect(screen.getByText(/Ustabil retning/)).toBeInTheDocument();
});

it("viser manglende sensitivitetsanalyse", () => {
  queries.load.data = loadPayload({
    correlation: correlation({
      direction_stable: null,
      leave_one_out_min_rho: null,
      leave_one_out_max_rho: null,
    }),
  });
  render(<TrainingResponseOverview />);
  expect(screen.getByText(/Ikke vurdert/)).toBeInTheDocument();
});

it("beholder gyldig rolig volum når langtursanalysen er ugyldig", () => {
  queries.easy.data = easyPayload({
    long_aerobic_correlation: correlation({
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_LONG_AEROBIC_LEVELS"],
      direction_stable: null,
    }),
  });
  render(<TrainingResponseOverview />);
  expect(screen.getByText("+0,21")).toBeInTheDocument();
  expect(screen.getByText("For lite datagrunnlag")).toBeInTheDocument();
  expect(screen.getByText("For liten variasjon i langturer")).toBeInTheDocument();
});

it("beholder gyldig langtursanalyse når hovedanalysen er ugyldig", () => {
  queries.easy.data = easyPayload({
    status: "INSUFFICIENT_DATA",
    correlation: correlation({
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_EASY_VOLUME_LEVELS"],
      direction_stable: null,
    }),
    long_aerobic_correlation: correlation({ spearman_rho: 0.55, status: "VALID" }),
  });
  render(<TrainingResponseOverview />);
  expect(screen.getByText("+0,55")).toBeInTheDocument();
  expect(screen.getByText("For liten variasjon i rolig løpsvolum")).toBeInTheDocument();
});

it("viser sterk positiv og negativ samvariasjon med TSS", () => {
  queries.threshold.data = thresholdPayload({
    load_confounding: association({ spearman_rho: 0.81, high_load_confounding_risk: true }),
  });
  const { rerender } = render(<TrainingResponseOverview />);
  expect(
    screen.getByText("Perioder med flere terskeløkter hadde også høyere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse."),
  ).toBeInTheDocument();

  queries.threshold.data = thresholdPayload({
    load_confounding: association({ spearman_rho: -0.84, high_load_confounding_risk: true }),
  });
  rerender(<TrainingResponseOverview />);
  expect(
    screen.getByText("Perioder med flere terskeløkter hadde også lavere samlet treningsbelastning. Det er vanskelig å skille betydningen av disse."),
  ).toBeInTheDocument();
  expect(screen.queryByText(/hadde også høyere samlet treningsbelastning/)).not.toBeInTheDocument();
});

it("viser ulike antall godkjente analyseblokker", () => {
  queries.load.data = loadPayload({ valid_block_count: 11, possible_block_count: 14 });
  queries.threshold.data = thresholdPayload({
    valid_block_count: 9,
    possible_block_count: 14,
    correlation: correlation({ spearman_rho: 0.68, valid_block_count: 9 }),
  });
  render(<TrainingResponseOverview />);
  expect(screen.getByText("Samlet treningsbelastning").closest("li")?.textContent).toContain(
    "11 gyldige analyseperioder av 14 mulige",
  );
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain(
    "9 gyldige analyseperioder av 14 mulige",
  );
});

it("lar øvrige analyser fungere når én API-forespørsel feiler", () => {
  queries.vo2.isError = true;
  queries.vo2.error = new Error("HTTP 500");
  queries.vo2.data = undefined;
  render(<TrainingResponseOverview />);
  expect(screen.getByText("Kunne ikke hente vo2-intervaller")).toBeInTheDocument();
  expect(screen.getByText("+0,68")).toBeInTheDocument();
  expect(screen.getByText("Langturer")).toBeInTheDocument();
});

it("endrer målpuls og historikk", () => {
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "140 bpm" }));
  expect(calls.some((call) => call.hr === 140)).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "24 mnd" }));
  expect(calls.some((call) => call.months === 24)).toBe(true);
  expect(screen.queryByRole("button", { name: "12 mnd" })).not.toBeInTheDocument();
});

it("åpner og lukker detaljer uten nye kall", () => {
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Terskeltrening" }));
  expect(screen.getByText("Hva som måles: Antall terskeløkter i belastningsperioden.")).toBeInTheDocument();
  expect(screen.getByText(/Korrelasjonen varierte fra \+0,31 til \+0,55/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Skjul detaljer for Terskeltrening" }));
  expect(screen.queryByText("Hva som måles: Antall terskeløkter i belastningsperioden.")).not.toBeInTheDocument();
  expect(calls.filter((call) => call.hook !== "sleep").every((call) => call.hr === 150 && call.months === 36)).toBe(true);
  expect(calls.filter((call) => call.hook === "sleep").every((call) => call.months === 12 && call.enabled === false)).toBe(true);
});

function block(start: string, end: string, flags: Partial<{ valid: boolean; threshold_valid: boolean; vo2_valid: boolean; easy_volume_valid: boolean }>) {
  return { start_date: start, end_date: end, load_start: start, load_end: end, ...flags };
}

function enableManual() {
  fireEvent.click(screen.getByLabelText(/Bruk mine vurderinger av økttype/));
}

it("bevarer standardvisningen og sender ikke klassifiseringsparametere", () => {
  render(<TrainingResponseOverview />);
  expect(screen.getByText("Automatisk klassifisering")).toBeInTheDocument();
  expect(screen.getByLabelText(/Sammenlign med standardanalysen/)).toBeDisabled();
  expect(calls.filter((call) => call.enabled).every((call) => !call.fit && !call.manual)).toBe(true);
  expect(screen.queryByText("Standard")).not.toBeInTheDocument();
});

it("aktiverer manuelle vurderinger, FIT-reservekilde og begge", () => {
  render(<TrainingResponseOverview />);
  enableManual();
  expect(screen.getByText("Automatisk klassifisering med dine vurderinger")).toBeInTheDocument();
  expect(calls.some((call) => call.enabled && call.manual && !call.fit && call.hook === "threshold")).toBe(true);

  fireEvent.click(screen.getByLabelText(/Bruk FIT-data ved manglende intervallinformasjon/));
  expect(screen.getByText("Dine vurderinger og FIT-reservekilde er aktivert")).toBeInTheDocument();
  expect(calls.some((call) => call.enabled && call.manual && call.fit && call.hook === "vo2")).toBe(true);

  fireEvent.click(screen.getByLabelText(/Bruk mine vurderinger av økttype/));
  expect(screen.getByText("Automatisk klassifisering med FIT-reservekilde")).toBeInTheDocument();
});

it("tilbakestiller til standard og henter ikke TSS på nytt grunnlag", () => {
  render(<TrainingResponseOverview />);
  const loadCallsBefore = calls.filter((call) => call.hook === "load").length;
  enableManual();
  fireEvent.click(screen.getByLabelText(/Bruk mine vurderinger av økttype/));
  expect(screen.getByText("Automatisk klassifisering")).toBeInTheDocument();
  expect(calls.filter((call) => call.hook === "load").every((call) => !call.fit && !call.manual)).toBe(true);
  expect(calls.filter((call) => call.hook === "load").length).toBeGreaterThan(loadCallsBefore);
  expect(calls.filter((call) => call.enabled && call.hook !== "load" && !call.fit && !call.manual).length).toBeGreaterThan(0);
});

it("bruker ett easy-volume-kall for rolig volum og langturer", () => {
  render(<TrainingResponseOverview />);
  const enabledEasy = calls.filter((call) => call.enabled && call.hook === "easy");
  expect(enabledEasy).toHaveLength(1);
  expect(screen.getByText("Rolig løpsvolum")).toBeInTheDocument();
  expect(screen.getByText("Langturer")).toBeInTheDocument();
});

it("henter bare nødvendige analyser og gjenbruker standard ved sammenligning", () => {
  render(<TrainingResponseOverview />);
  calls.length = 0;
  enableManual();
  const afterManual = calls.slice();
  expect(afterManual.filter((call) => call.enabled && call.hook === "threshold" && call.manual)).toHaveLength(1);
  expect(afterManual.filter((call) => call.enabled && call.hook === "threshold" && !call.manual && !call.fit)).toHaveLength(0);
  expect(afterManual.filter((call) => call.enabled && call.hook === "easy")).toHaveLength(1);
  expect(afterManual.filter((call) => call.hook === "load").every((call) => !call.fit && !call.manual)).toBe(true);

  calls.length = 0;
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  expect(calls.filter((call) => call.enabled && call.hook === "threshold" && !call.manual)).toHaveLength(1);
  expect(calls.filter((call) => call.enabled && call.hook === "threshold" && call.manual)).toHaveLength(1);
  expect(calls.filter((call) => call.enabled && call.hook !== "load")).toHaveLength(6);
  expect(calls.filter((call) => call.hook === "load")).toHaveLength(1);
});

it("viser sammenligning med positiv og negativ endring", () => {
  selectedQueries.threshold.data = thresholdPayload({ correlation: correlation({ spearman_rho: 0.61 }) });
  selectedQueries.vo2.data = vo2Payload({ correlation: correlation({ spearman_rho: -0.5, direction_stable: false }) });
  queries.threshold.data = thresholdPayload({ correlation: correlation({ spearman_rho: 0.38 }) });
  queries.vo2.data = vo2Payload({ correlation: correlation({ spearman_rho: 0.2 }) });
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain("Standard");
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain("+0,38");
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain("+0,61");
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain("Endring i ρ: +0,23");
  expect(screen.getByText("VO2-intervaller").closest("li")?.textContent).toContain("Endring i ρ: −0,70");
  expect(screen.getByText("VO2-intervaller").closest("li")?.textContent).toContain("Sammenhengen skifter retning.");
});

it("viser gyldig null og lar være å beregne endring når korrelasjon mangler", () => {
  queries.easy.data = easyPayload({
    correlation: correlation({ spearman_rho: 0 }),
    long_aerobic_correlation: correlation({
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
    }),
  });
  selectedQueries.easy.data = easyPayload({
    correlation: correlation({ spearman_rho: 0.1 }),
    long_aerobic_correlation: correlation({ spearman_rho: 0.4 }),
  });
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  expect(screen.getByText("Rolig løpsvolum").closest("li")?.textContent).toContain("0,00");
  expect(screen.getByText("Rolig løpsvolum").closest("li")?.textContent).toContain("Endring i ρ: +0,10");
  expect(screen.getByText("Langturer").closest("li")?.textContent).toContain("Endring i ρ vises bare når begge analysene har gyldig korrelasjon.");
  expect(screen.getByText("Langturer").closest("li")?.textContent).toContain("+0,40");
});

it("skiller identiske og forskjellige blokkutvalg", () => {
  const shared = [
    block("2024-01-01", "2024-03-10", { threshold_valid: true }),
    block("2024-03-11", "2024-05-19", { threshold_valid: true }),
  ];
  queries.threshold.data = thresholdPayload({ blocks: shared, valid_block_count: 2 });
  selectedQueries.threshold.data = thresholdPayload({
    blocks: shared,
    valid_block_count: 2,
    correlation: correlation({ spearman_rho: 0.7 }),
  });
  const { rerender } = render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain(
    "Periodene som inngår er de samme.",
  );

  selectedQueries.threshold.data = thresholdPayload({
    blocks: [
      block("2024-01-01", "2024-03-10", { threshold_valid: true }),
      block("2024-05-20", "2024-07-28", { threshold_valid: true }),
    ],
    valid_block_count: 2,
    correlation: correlation({ spearman_rho: 0.7 }),
  });
  rerender(<TrainingResponseOverview />);
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain(
    "Analysene bygger på delvis forskjellige perioder.",
  );
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain("Felles gyldige blokker: 1");
});

it("viser ulikt antall gyldige blokker og endret stabilitet", () => {
  queries.threshold.data = thresholdPayload({
    valid_block_count: 9,
    correlation: correlation({ spearman_rho: 0.4, direction_stable: true }),
  });
  selectedQueries.threshold.data = thresholdPayload({
    valid_block_count: 8,
    correlation: correlation({ spearman_rho: 0.42, direction_stable: false }),
  });
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  const text = screen.getByText("Terskeltrening").closest("li")?.textContent || "";
  expect(text).toContain("9 gyldige analyseperioder");
  expect(text).toContain("8 gyldige analyseperioder");
  expect(text).toContain("Resultatet er mer følsomt for enkeltperioder med det valgte datagrunnlaget.");
});

it("viser diagnostikk uten å dobbelttelle like oppsummeringer", () => {
  const manual = {
    reviewed_activity_count: 4,
    confirmed_activity_count: 3,
    corrected_activity_count: 1,
    classification_changed_count: 0,
    manual_review_coverage_pct: 20,
    manual_classified_without_thresholds_count: 0,
  };
  const fit = {
    evaluated_activity_count: 30,
    fit_fallback_attempted_count: 2,
    fit_fallback_used_count: 0,
    fit_unavailable_count: 2,
    fit_quality_rejected_count: 0,
    fit_processing_error_count: 0,
  };
  selectedQueries.threshold.data = thresholdPayload({
    manual_session_review_summary: manual,
    interval_source_summary: fit,
  });
  selectedQueries.vo2.data = vo2Payload({
    manual_session_review_summary: manual,
    interval_source_summary: fit,
  });
  selectedQueries.easy.data = easyPayload({
    manual_session_review_summary: manual,
    interval_source_summary: fit,
  });
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Bruk FIT-data ved manglende intervallinformasjon/));
  expect(screen.getByText("Dine vurderinger er aktivert, men ingen aktiviteter fikk endret klassifisering.")).toBeInTheDocument();
  expect(screen.getByText(/FIT-reservekilden er aktivert, men ingen aktiviteter hadde tilstrekkelig FIT-grunnlag/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Hva ble endret i datagrunnlaget?" }));
  expect(screen.getAllByText("Vurderte aktiviteter: 4")).toHaveLength(1);
  expect(screen.getAllByText("Evaluerte aktiviteter: 30")).toHaveLength(1);
  expect(screen.getByText(/Manuelle vurderinger · Terskeltrening, VO2-intervaller, Rolig løpsvolum og langturer/)).toBeInTheDocument();
});

it("viser separate diagnostikkoppsummeringer når grunnlaget er ulikt", () => {
  selectedQueries.threshold.data = thresholdPayload({
    manual_session_review_summary: {
      reviewed_activity_count: 4,
      confirmed_activity_count: 3,
      corrected_activity_count: 1,
      classification_changed_count: 1,
      manual_review_coverage_pct: 20,
      manual_classified_without_thresholds_count: 0,
    },
  });
  selectedQueries.vo2.data = vo2Payload({
    manual_session_review_summary: {
      reviewed_activity_count: 2,
      confirmed_activity_count: 2,
      corrected_activity_count: 0,
      classification_changed_count: 0,
      manual_review_coverage_pct: 10,
      manual_classified_without_thresholds_count: 0,
    },
  });
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByRole("button", { name: "Hva ble endret i datagrunnlaget?" }));
  expect(screen.getByText("Vurderte aktiviteter: 4")).toBeInTheDocument();
  expect(screen.getByText("Vurderte aktiviteter: 2")).toBeInTheDocument();
});

it("viser standardresultat når bare standardanalysen er gyldig", () => {
  selectedQueries.threshold.data = thresholdPayload({
    correlation: correlation({
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_THRESHOLD_LEVELS"],
    }),
    valid_block_count: 4,
  });
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  const text = screen.getByText("Terskeltrening").closest("li")?.textContent || "";
  expect(text).toContain("+0,68");
  expect(text).toContain("Den valgte analysen mangler tilstrekkelig grunnlag.");
  expect(text).toContain("For liten variasjon i antall terskeløkter");
  expect(text).toContain("Endring i ρ vises bare når begge analysene har gyldig korrelasjon.");
});

it("viser kvalitetsårsaker når begge analysene mangler gyldig resultat", () => {
  queries.threshold.data = thresholdPayload({
    correlation: correlation({
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
    }),
    valid_block_count: 5,
  });
  selectedQueries.threshold.data = thresholdPayload({
    correlation: correlation({
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_CLASSIFICATION_COVERAGE"],
    }),
    valid_block_count: 3,
  });
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  const text = screen.getByText("Terskeltrening").closest("li")?.textContent || "";
  expect(text).toContain("For få godkjente analyseblokker");
  expect(text).toContain("Utilstrekkelig klassifiseringsdekning");
  expect(text).toContain("Endring i ρ vises bare når begge analysene har gyldig korrelasjon.");
  expect(text).not.toContain("Endring i ρ:");
});

it("viser valgt resultat når bare den alternative analysen er gyldig", () => {
  queries.threshold.data = thresholdPayload({
    correlation: correlation({
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
    }),
    valid_block_count: 5,
  });
  selectedQueries.threshold.data = thresholdPayload({ correlation: correlation({ spearman_rho: 0.5 }) });
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  const text = screen.getByText("Terskeltrening").closest("li")?.textContent || "";
  expect(text).toContain("+0,50");
  expect(text).toContain("Standardanalysen mangler tilstrekkelig grunnlag.");
  expect(text).toContain("Endring i ρ vises bare når begge analysene har gyldig korrelasjon.");
});

it("bevarer standardresultat når den valgte forespørselen feiler", () => {
  selectedQueries.vo2.isError = true;
  selectedQueries.vo2.error = new Error("HTTP 500");
  selectedQueries.vo2.data = undefined;
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  expect(screen.getByText("Kunne ikke hente vo2-intervaller")).toBeInTheDocument();
  expect(screen.getByText("VO2-intervaller").closest("li")?.textContent).toContain("−0,34");
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain("+0,68");
});

it("viser ikke forrige resultat mens nytt grunnlag lastes", () => {
  const { rerender } = render(<TrainingResponseOverview />);
  expect(screen.getByText("+0,68")).toBeInTheDocument();
  selectedQueries.threshold = {
    isLoading: true,
    isError: false,
    error: null,
    data: undefined,
    refetch: jest.fn(),
    isFetching: true,
  };
  enableManual();
  rerender(<TrainingResponseOverview />);
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain("Laster…");
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).not.toContain("+0,68");
  expect(screen.getByText("Beregner valgt analysegrunnlag…")).toBeInTheDocument();
});

it("lar være å sammenligne perioder når blokkidentitet mangler", () => {
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain(
    "Blokkidentitet mangler i minst én av responsene",
  );
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).not.toContain(
    "Periodene som inngår er de samme.",
  );
});

it("åpner diagram uten nye analyseforespørsler og nullstiller valgt periode ved ny målpuls", () => {
  queries.threshold.data = thresholdPayload({
    blocks: [{
      start_date: "2026-03-01",
      end_date: "2026-05-09",
      load_start: "2026-03-22",
      load_end: "2026-04-18",
      threshold_valid: true,
      threshold_session_count: 0,
      speed_change_pct: 0,
      speed_before_kmh: 12,
      speed_after_kmh: 12,
    }, {
      start_date: "2026-05-10",
      end_date: "2026-07-18",
      load_start: "2026-05-31",
      load_end: "2026-06-27",
      threshold_valid: true,
      threshold_session_count: 2,
      speed_change_pct: 1.5,
      speed_before_kmh: 12,
      speed_after_kmh: 12.18,
    }],
    valid_block_count: 2,
  });
  render(<TrainingResponseOverview />);
  const signature = (call: (typeof calls)[number]) => `${call.hook}:${call.hr}:${call.months}:${call.enabled}:${call.fit}:${call.manual}`;
  const before = new Set(calls.map(signature));
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Terskeltrening" }));
  expect(screen.getByTestId("scatter-threshold")).toBeInTheDocument();
  expect(calls.map(signature).every((item) => before.has(item))).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Vis analyseperioder som tabell" }));
  fireEvent.click(screen.getByRole("button", { name: "1. mars – 9. mai 2026" }));
  expect(screen.getByText("Valgt analyseperiode")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "140 bpm" }));
  expect(screen.queryByText("Valgt analyseperiode")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis analyseperioder som tabell" }));
  fireEvent.click(screen.getByRole("button", { name: "1. mars – 9. mai 2026" }));
  fireEvent.click(screen.getByRole("button", { name: "24 mnd" }));
  expect(screen.queryByText("Valgt analyseperiode")).not.toBeInTheDocument();
});

it("bevarer sammenligningsvisningen når diagrammet åpnes", () => {
  render(<TrainingResponseOverview />);
  enableManual();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain("Endring i ρ:");
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Terskeltrening" }));
  expect(screen.getByRole("button", { name: "Valgt analyse" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("Terskeltrening").closest("li")?.textContent).toContain("Standard");
});

it("viser belastningsgrupper under spredningsdiagrammet uten nye kall", () => {
  queries.load.data = loadPayload({
    valid_block_count: 9,
    blocks: [{
      start_date: "2026-03-01",
      end_date: "2026-05-09",
      load_start: "2026-03-22",
      load_end: "2026-04-18",
      valid: true,
      average_weekly_tss: 180,
      speed_change_pct: 0.6,
      speed_before_kmh: 12,
      speed_after_kmh: 12.07,
    }],
    dose_response: {
      status: "VALID",
      method: "test",
      valid_block_count: 9,
      minimum_block_count: 9,
      minimum_group_size: 3,
      groups: [
        {
          group_id: "LOWER_LOAD",
          block_count: 3,
          min_weekly_tss: 180,
          max_weekly_tss: 210,
          median_weekly_tss: 190,
          median_speed_change_pct: 0.6,
          mean_speed_change_pct: 0.5,
          q1_speed_change_pct: 0.2,
          q3_speed_change_pct: 0.8,
          min_speed_change_pct: 0.1,
          max_speed_change_pct: 0.9,
          improved_block_count: 2,
          unchanged_block_count: 1,
          declined_block_count: 0,
          improvement_rate_pct: 66.6,
          block_ids: ["a", "b", "c"],
          leave_one_out_median_min_pct: 0.4,
          leave_one_out_median_max_pct: 0.7,
          median_direction_stable: true,
        },
        {
          group_id: "MIDDLE_LOAD",
          block_count: 3,
          min_weekly_tss: 220,
          max_weekly_tss: 260,
          median_weekly_tss: 240,
          median_speed_change_pct: 1.2,
          mean_speed_change_pct: 1.1,
          q1_speed_change_pct: 0.8,
          q3_speed_change_pct: 1.4,
          min_speed_change_pct: 0.7,
          max_speed_change_pct: 1.5,
          improved_block_count: 3,
          unchanged_block_count: 0,
          declined_block_count: 0,
          improvement_rate_pct: 100,
          block_ids: ["d", "e", "f"],
          leave_one_out_median_min_pct: 1,
          leave_one_out_median_max_pct: 1.3,
          median_direction_stable: true,
        },
        {
          group_id: "HIGHER_LOAD",
          block_count: 3,
          min_weekly_tss: 280,
          max_weekly_tss: 320,
          median_weekly_tss: 300,
          median_speed_change_pct: 0.4,
          mean_speed_change_pct: 0.3,
          q1_speed_change_pct: 0.1,
          q3_speed_change_pct: 0.6,
          min_speed_change_pct: -0.2,
          max_speed_change_pct: 0.8,
          improved_block_count: 2,
          unchanged_block_count: 0,
          declined_block_count: 1,
          improvement_rate_pct: 66.6,
          block_ids: ["g", "h", "i"],
          leave_one_out_median_min_pct: 0.2,
          leave_one_out_median_max_pct: 0.5,
          median_direction_stable: true,
        },
      ],
      comparisons: {
        middle_minus_lower_pp: 0.6,
        higher_minus_middle_pp: -0.8,
        higher_minus_lower_pp: -0.2,
      },
      quality_reasons: [],
      quality_flags: ["SMALL_GROUP_SIZE"],
      limitations: "test",
      marginal_response: {
        status: "VALID",
        lower_to_middle_tss_delta: 50,
        middle_to_higher_tss_delta: 60,
        lower_to_middle_pp_per_100_tss: 1.2,
        middle_to_higher_pp_per_100_tss: -1.3,
        slope_change_pp_per_100_tss: -2.5,
        observed_pattern: "POSSIBLE_REVERSAL",
        pattern_stability: "STABLE",
        interpretation_available: true,
        sensitivity: {
          leave_one_out_total_count: 9,
          leave_one_out_valid_count: 9,
          leave_one_out_invalid_count: 0,
          same_pattern_count: 8,
          same_pattern_pct: 88.9,
          lower_slope_min: 1,
          lower_slope_max: 1.4,
          higher_slope_min: -1.5,
          higher_slope_max: -1.1,
          pattern_stability: "STABLE",
        },
        quality_flags: ["SMALL_GROUP_SIZE"],
        quality_reasons: [],
        limitations: "test",
      },
    },
  });
  render(<TrainingResponseOverview />);
  const signature = (call: (typeof calls)[number]) => `${call.hook}:${call.hr}:${call.months}:${call.enabled}:${call.fit}:${call.manual}`;
  const before = new Set(calls.map(signature));
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Samlet treningsbelastning" }));
  expect(screen.getByTestId("scatter-load")).toBeInTheDocument();
  expect(screen.getByText("Fremgang ved ulike belastningsnivåer")).toBeInTheDocument();
  expect(screen.getByText("+0,60 %")).toBeInTheDocument();
  expect(screen.getByText("Utbytte ved økende treningsbelastning")).toBeInTheDocument();
  expect(screen.getByText("Periodene med høyest belastning hadde lavere median fremgang enn periodene med middels belastning.")).toBeInTheDocument();
  expect(calls.map(signature).every((item) => before.has(item))).toBe(true);
});

it("beholder spredningsdiagram når dose-respons mangler eller er utilstrekkelig", () => {
  queries.load.data = loadPayload({
    valid_block_count: 8,
    correlation: correlation({ spearman_rho: 0.42 }),
    blocks: [{
      start_date: "2026-03-01",
      end_date: "2026-05-09",
      load_start: "2026-03-22",
      load_end: "2026-04-18",
      valid: true,
      average_weekly_tss: 200,
      speed_change_pct: 1,
      speed_before_kmh: 12,
      speed_after_kmh: 12.12,
    }],
  });
  const { rerender } = render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Samlet treningsbelastning" }));
  expect(screen.getByTestId("scatter-load")).toBeInTheDocument();
  expect(screen.getByText(/finnes ikke i denne analyseresponsen/)).toBeInTheDocument();
  expect(screen.getByText("+0,42")).toBeInTheDocument();

  queries.load.data = loadPayload({
    valid_block_count: 8,
    blocks: queries.load.data.blocks,
    dose_response: {
      status: "INSUFFICIENT_DATA",
      method: "test",
      valid_block_count: 8,
      minimum_block_count: 9,
      minimum_group_size: 3,
      groups: [],
      comparisons: {
        middle_minus_lower_pp: null,
        higher_minus_middle_pp: null,
        higher_minus_lower_pp: null,
      },
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
      quality_flags: [],
      limitations: "test",
    },
  });
  rerender(<TrainingResponseOverview />);
  expect(screen.getByTestId("scatter-load")).toBeInTheDocument();
  expect(screen.getByText("Godkjente analyseperioder: 8")).toBeInTheDocument();
  expect(screen.getByText("+0,42")).toBeInTheDocument();
});

it("viser oppdatert belastningsgruppe når målpuls eller historikk endrer responsen", () => {
  queries.load.data = loadPayload({
    dose_response: {
      status: "INSUFFICIENT_DATA",
      method: "test",
      valid_block_count: 5,
      minimum_block_count: 9,
      minimum_group_size: 3,
      groups: [],
      comparisons: {
        middle_minus_lower_pp: null,
        higher_minus_middle_pp: null,
        higher_minus_lower_pp: null,
      },
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
      quality_flags: [],
      limitations: "test",
    },
  });
  const { rerender } = render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Samlet treningsbelastning" }));
  expect(screen.getByText("Godkjente analyseperioder: 5")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "140 bpm" }));
  queries.load.data = loadPayload({
    target_hr_bpm: 140,
    dose_response: {
      status: "INSUFFICIENT_DATA",
      method: "test",
      valid_block_count: 7,
      minimum_block_count: 9,
      minimum_group_size: 3,
      groups: [],
      comparisons: {
        middle_minus_lower_pp: null,
        higher_minus_middle_pp: null,
        higher_minus_lower_pp: null,
      },
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
      quality_flags: [],
      limitations: "test",
    },
  });
  rerender(<TrainingResponseOverview />);
  expect(screen.getByText("Godkjente analyseperioder: 7")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "24 mnd" }));
  queries.load.data = loadPayload({
    months: 24,
    dose_response: {
      status: "INSUFFICIENT_DATA",
      method: "test",
      valid_block_count: 3,
      minimum_block_count: 9,
      minimum_group_size: 3,
      groups: [],
      comparisons: {
        middle_minus_lower_pp: null,
        higher_minus_middle_pp: null,
        higher_minus_lower_pp: null,
      },
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
      quality_flags: [],
      limitations: "test",
    },
  });
  rerender(<TrainingResponseOverview />);
  expect(screen.getByText("Godkjente analyseperioder: 3")).toBeInTheDocument();
});

function thresholdDose(labelChange: number) {
  return {
    status: "DESCRIPTIVE_ONLY" as const,
    method: "test",
    exposure_unit: "threshold_sessions_per_28_days",
    valid_block_count: 3,
    minimum_comparison_group_size: 3,
    populated_group_count: 1,
    comparable_group_count: 1,
    groups: [{
      group_id: "THREE_TO_FOUR" as const,
      min_session_count: 3,
      max_session_count: 4,
      block_count: 3,
      median_threshold_session_count: 3,
      median_threshold_sessions_per_week: 0.75,
      median_weekly_tss: 240,
      median_speed_change_pct: labelChange,
      mean_speed_change_pct: labelChange,
      q1_speed_change_pct: labelChange,
      q3_speed_change_pct: labelChange,
      min_speed_change_pct: labelChange,
      max_speed_change_pct: labelChange,
      improved_block_count: 2,
      unchanged_block_count: 1,
      declined_block_count: 0,
      improvement_rate_pct: 66.7,
      median_classification_coverage_pct: 100,
      fully_classified_block_count: 3,
      partially_classified_block_count: 0,
      unknown_running_activity_count: 0,
      block_ids: ["a", "b", "c"],
      data_quality: "LIMITED" as const,
      quality_flags: ["LIMITED"],
      leave_one_out_median_min_pct: labelChange,
      leave_one_out_median_max_pct: labelChange,
      median_direction_stable: true,
    }],
    comparisons: [],
    quality_flags: ["LIMITED"],
    quality_reasons: ["NO_COMPARABLE_ADJACENT_GROUPS"],
    limitations: "test",
  };
}

it("viser terskelfrekvens fra samme analysegrunnlag som diagrammet uten nye kall", () => {
  queries.threshold.data = thresholdPayload({
    dose_response: thresholdDose(0.4),
    blocks: [{
      start_date: "2026-03-01",
      end_date: "2026-05-09",
      load_start: "2026-03-22",
      load_end: "2026-04-18",
      threshold_valid: true,
      threshold_session_count: 3,
      speed_change_pct: 0.4,
      speed_before_kmh: 12,
      speed_after_kmh: 12.05,
    }],
  });
  selectedQueries.threshold.data = thresholdPayload({
    dose_response: thresholdDose(1.6),
    blocks: [{
      start_date: "2026-03-01",
      end_date: "2026-05-09",
      load_start: "2026-03-22",
      load_end: "2026-04-18",
      threshold_valid: true,
      threshold_session_count: 4,
      speed_change_pct: 1.6,
      speed_before_kmh: 12,
      speed_after_kmh: 12.19,
    }],
  });
  render(<TrainingResponseOverview />);
  const signature = (call: (typeof calls)[number]) => `${call.hook}:${call.hr}:${call.months}:${call.enabled}:${call.fit}:${call.manual}`;
  const before = new Set(calls.map(signature));
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Terskeltrening" }));
  expect(screen.getByTestId("threshold-dose-response")).toHaveAttribute("data-analysis-basis", "Automatisk klassifisering");
  expect(screen.getByText("+0,40 %")).toBeInTheDocument();
  expect(calls.map(signature).every((item) => before.has(item))).toBe(true);
  fireEvent.click(screen.getByLabelText(/Bruk mine vurderinger av økttype/));
  expect(screen.getByTestId("threshold-dose-response")).toHaveAttribute(
    "data-analysis-basis",
    "Automatisk klassifisering med dine vurderinger",
  );
  expect(screen.getByText("+1,60 %")).toBeInTheDocument();
  expect(screen.queryByText("+0,40 %")).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  fireEvent.click(screen.getByRole("button", { name: "Standardanalyse" }));
  expect(screen.getByTestId("threshold-dose-response")).toHaveAttribute("data-analysis-basis", "Automatisk klassifisering");
  expect(screen.getByText("+0,40 %")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Valgt analyse" }));
  expect(screen.getByText("+1,60 %")).toBeInTheDocument();
  expect(screen.getByTestId("scatter-threshold")).toBeInTheDocument();
});

it("viser VO2-frekvens fra samme analysegrunnlag som diagrammet uten nye kall", () => {
  queries.vo2.data = vo2Payload({
    dose_response: vo2Dose(0.5, 4),
    blocks: [{
      start_date: "2026-03-01",
      end_date: "2026-05-09",
      load_start: "2026-03-22",
      load_end: "2026-04-18",
      vo2_valid: true,
      vo2_session_count: 2,
      threshold_session_count: 4,
      speed_change_pct: 0.5,
      speed_before_kmh: 12,
      speed_after_kmh: 12.06,
    }],
  });
  selectedQueries.vo2.data = vo2Payload({
    dose_response: vo2Dose(1.8, 2),
    blocks: [{
      start_date: "2026-03-01",
      end_date: "2026-05-09",
      load_start: "2026-03-22",
      load_end: "2026-04-18",
      vo2_valid: true,
      vo2_session_count: 3,
      threshold_session_count: 2,
      speed_change_pct: 1.8,
      speed_before_kmh: 12,
      speed_after_kmh: 12.22,
    }],
  });
  queries.threshold.data = thresholdPayload({ dose_response: thresholdDose(0.4) });
  selectedQueries.threshold.data = thresholdPayload({ dose_response: thresholdDose(1.6) });
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for VO2-intervaller" }));
  expect(screen.getByTestId("vo2-dose-response")).toHaveAttribute("data-analysis-basis", "Automatisk klassifisering");
  expect(screen.getByText("+0,50 %")).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "4" })).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText(/Bruk mine vurderinger av økttype/));
  expect(screen.getByTestId("vo2-dose-response")).toHaveAttribute(
    "data-analysis-basis",
    "Automatisk klassifisering med dine vurderinger",
  );
  expect(screen.getByText("+1,80 %")).toBeInTheDocument();
  expect(screen.queryByText("+0,50 %")).not.toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "2" })).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText(/Bruk FIT-data ved manglende intervallinformasjon/));
  expect(screen.getByTestId("vo2-dose-response")).toHaveAttribute(
    "data-analysis-basis",
    "Dine vurderinger og FIT-reservekilde er aktivert",
  );
  fireEvent.click(screen.getByLabelText(/Sammenlign med standardanalysen/));
  const signature = (call: (typeof calls)[number]) => `${call.hook}:${call.hr}:${call.months}:${call.enabled}:${call.fit}:${call.manual}`;
  const before = new Set(calls.map(signature));
  const vo2Section = screen.getByTestId("vo2-dose-response").closest("li") as HTMLElement;
  fireEvent.click(within(vo2Section).getByRole("button", { name: "Standardanalyse" }));
  expect(screen.getByTestId("vo2-dose-response")).toHaveAttribute("data-analysis-basis", "Automatisk klassifisering");
  expect(screen.getByText("+0,50 %")).toBeInTheDocument();
  fireEvent.click(within(vo2Section).getByRole("button", { name: "Valgt analyse" }));
  expect(screen.getByText("+1,80 %")).toBeInTheDocument();
  expect(screen.getByTestId("scatter-vo2")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Terskeltrening" }));
  expect(screen.getByTestId("threshold-dose-response")).toHaveAttribute(
    "data-analysis-basis",
    "Dine vurderinger og FIT-reservekilde er aktivert",
  );
  expect(screen.getByText("+1,60 %")).toBeInTheDocument();
  const thresholdSection = screen.getByTestId("threshold-dose-response").closest("li") as HTMLElement;
  fireEvent.click(within(thresholdSection).getByRole("button", { name: "Standardanalyse" }));
  expect(screen.getByText("+0,40 %")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for VO2-intervaller" }));
  expect(screen.getByTestId("vo2-dose-response")).toHaveAttribute(
    "data-analysis-basis",
    "Dine vurderinger og FIT-reservekilde er aktivert",
  );
  expect(screen.getByText("+1,80 %")).toBeInTheDocument();
  expect(screen.queryByText("+0,40 %")).not.toBeInTheDocument();
  expect(calls.map(signature).every((item) => before.has(item))).toBe(true);
});

it("viser manglende VO2-dose i eldre API-respons", () => {
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for VO2-intervaller" }));
  expect(screen.getByText(/Grupperingen av VO2-frekvens finnes ikke/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Terskeltrening" }));
  expect(screen.getByText("Fremgang ved ulik terskelfrekvens")).toBeInTheDocument();
});

it("viser manglende terskel-dose i eldre API-respons", () => {
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for Terskeltrening" }));
  expect(screen.getByText(/Grupperingen av terskelfrekvens finnes ikke/)).toBeInTheDocument();
});

function workDurationResponse(overrides: Partial<NonNullable<Vo2SpeedResponsePayload["work_duration_response"]>> = {}) {
  return {
    status: "VALID" as const,
    valid_block_count: 8,
    excluded_block_count: 2,
    work_duration_coverage: {
      vo2_session_count: 24,
      vo2_sessions_with_complete_work_duration: 18,
      vo2_sessions_with_partial_work_duration: 2,
      vo2_sessions_without_work_duration: 4,
      vo2_sessions_without_intensity_evidence: 0,
      work_duration_session_coverage_pct: 75,
      blocks_excluded_for_missing_work_duration: 3,
    },
    correlation: correlation({ spearman_rho: 0.58, valid_block_count: 8 }),
    matched_block_comparison: {
      common_block_count: 10,
      common_block_ids: ["a", "b"],
      frequency_speed_correlation: correlation({ spearman_rho: 0.31 }),
      work_time_speed_correlation: correlation({ spearman_rho: 0.58 }),
      frequency_work_time_correlation: correlation({ spearman_rho: 0.76 }),
    },
    load_confounding: association(),
    threshold_confounding: association(),
    dose_response: {
      status: "DESCRIPTIVE_ONLY" as const,
      group_count_with_data: 2,
      limitations: "test",
      groups: [
        {
          group_id: "ZERO" as const,
          block_count: 1,
          median_work_minutes_per_week: 0,
          median_vo2_session_count: 0,
          median_threshold_session_count: 1,
          median_weekly_tss: 180,
          median_speed_change_pct: 0.2,
          q1_speed_change_pct: null,
          q3_speed_change_pct: null,
          improved_block_count: 1,
          improvement_rate_pct: 100,
          data_quality: "SINGLE_OBSERVATION" as const,
          block_ids: ["z"],
        },
        {
          group_id: "FROM_10_TO_UNDER_20" as const,
          block_count: 2,
          median_work_minutes_per_week: 12,
          median_vo2_session_count: 2,
          median_threshold_session_count: 1,
          median_weekly_tss: 220,
          median_speed_change_pct: 1.4,
          q1_speed_change_pct: 1,
          q3_speed_change_pct: 1.8,
          improved_block_count: 2,
          improvement_rate_pct: 100,
          data_quality: "VERY_LIMITED" as const,
          block_ids: ["a", "b"],
        },
      ],
    },
    quality_flags: ["HIGH_FREQUENCY_WORK_TIME_ASSOCIATION"],
    exclusion_counts: { MISSING_WORK_DURATION: 3 },
    limitations: "test",
    ...overrides,
  };
}

it("viser samlet arbeidstid uten nye API-kall", () => {
  queries.vo2.data = vo2Payload({
    work_duration_response: workDurationResponse(),
    blocks: [{
      start_date: "2026-03-01",
      end_date: "2026-05-09",
      vo2_valid: true,
      vo2_session_count: 2,
      high_intensity_work_valid: true,
      high_intensity_work_minutes_per_week: 8,
      speed_change_pct: 1.2,
      speed_before_kmh: 12,
      speed_after_kmh: 12.14,
    }],
  });
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for VO2-intervaller" }));
  expect(screen.getByLabelText("Antall økter")).toBeChecked();
  expect(screen.getByText(/Vannrett akse: VO2-økter på 28 dager/)).toBeInTheDocument();
  expect(screen.getByText("Arbeidstid kunne beregnes for 18 av 24 identifiserte VO2-økter.")).toBeInTheDocument();
  expect(screen.getByText(/ufullstendig arbeidstid er utelatt/)).toBeInTheDocument();
  const signature = (call: (typeof calls)[number]) => `${call.hook}:${call.hr}:${call.months}:${call.enabled}:${call.fit}:${call.manual}`;
  const before = new Set(calls.map(signature));
  fireEvent.click(screen.getByLabelText("Samlet arbeidstid"));
  expect(screen.getByText(/Vannrett akse: Høyintensiv arbeidstid, minutter per uke/)).toBeInTheDocument();
  expect(screen.getByText(/Loddrett akse: Endring i løpsfart ved 150 bpm/)).toBeInTheDocument();
  expect(screen.getByText("Spearman-korrelasjon: +0,58")).toBeInTheDocument();
  expect(screen.getByText("Høyintensiv arbeidstid per uke")).toBeInTheDocument();
  expect(screen.getByText("0 minutter")).toBeInTheDocument();
  expect(screen.queryByTestId("vo2-dose-response")).not.toBeInTheDocument();
  expect(calls.map(signature).every((item) => before.has(item))).toBe(true);
  expect(queries.vo2.refetch).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Antall økter eller samlet arbeidstid?" }));
  expect(screen.getByText("Samme 10 analyseperioder:")).toBeInTheDocument();
  expect(screen.getByText("Antall VO2-økter: ρ = +0,31")).toBeInTheDocument();
  expect(screen.getByText("Samlet høyintensiv arbeidstid: ρ = +0,58")).toBeInTheDocument();
  expect(screen.getByText("Antall økter og arbeidstid: ρ = +0,76")).toBeInTheDocument();
  expect(screen.getByText("Begge sammenhengene er beregnet på de samme analyseperiodene.")).toBeInTheDocument();
  expect(screen.getByText(/varierer i stor grad sammen/)).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("Antall økter"));
  expect(screen.getByTestId("vo2-dose-response")).toBeInTheDocument();
});

it("beholder frekvensvisning når arbeidstid mangler i eldre svar", () => {
  render(<TrainingResponseOverview />);
  fireEvent.click(screen.getByRole("button", { name: "Vis detaljer for VO2-intervaller" }));
  expect(screen.queryByLabelText("Samlet arbeidstid")).not.toBeInTheDocument();
  expect(screen.queryByTestId("vo2-work-duration")).not.toBeInTheDocument();
});

it("formaterer korrelasjon med norsk desimaltegn", () => {
  expect(formatRho(0.68)).toBe("+0,68");
  expect(formatRho(-0.34)).toBe("−0,34");
  expect(formatRho(0)).toBe("0,00");
});

it("aktiverer samlet evidens først etter eksplisitt valg", () => {
  render(<TrainingResponseOverview />);
  expect(screen.getByText("Samlet historisk evidens for treningsrespons")).toBeInTheDocument();
  expect(screen.getByText(/Derfor teller vi unike blokker/)).toBeInTheDocument();
  expect(screen.getByText(/Restitusjonsdekning: Ikke kontrollert/)).toBeInTheDocument();
  expect(calls.filter((call) => call.hook === "evidence" && call.enabled)).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Vurder samlet evidens" }));
  expect(calls.some((call) => call.hook === "evidence" && call.enabled && call.hr === 150 && call.months === 36 && !call.fit && !call.manual)).toBe(true);
});
