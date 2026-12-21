import { fireEvent, render, screen } from "@testing-library/react";
import type {
  EasyVolumeSpeedResponsePayload,
  LoadSpeedResponsePayload,
  SpeedResponseAssociation,
  SpeedResponseCorrelation,
  ThresholdSpeedResponsePayload,
  Vo2SpeedResponsePayload,
} from "@/types/analysis";
import TrainingResponseOverview, { formatRho, normalizeTrainingResponses } from "./TrainingResponseOverview";

const calls: Array<{ hook: string; hr: number; months: number }> = [];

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
  return {
    ...basePayload(),
    status: "VALID",
    correlation: correlation({ spearman_rho: 0.68 }),
    load_confounding: association({ high_load_confounding_risk: false, spearman_rho: 0.2 }),
    ...overrides,
  };
}

function vo2Payload(overrides: Partial<Vo2SpeedResponsePayload> = {}): Vo2SpeedResponsePayload {
  return {
    ...basePayload(),
    status: "VALID",
    correlation: correlation({ spearman_rho: -0.34 }),
    load_confounding: association(),
    threshold_confounding: association(),
    ...overrides,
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
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useLoadSpeedResponse: (hr: number, months: number) => {
    calls.push({ hook: "load", hr, months });
    return queries.load;
  },
  useThresholdSpeedResponse: (hr: number, months: number) => {
    calls.push({ hook: "threshold", hr, months });
    return queries.threshold;
  },
  useVo2SpeedResponse: (hr: number, months: number) => {
    calls.push({ hook: "vo2", hr, months });
    return queries.vo2;
  },
  useEasyVolumeSpeedResponse: (hr: number, months: number) => {
    calls.push({ hook: "easy", hr, months });
    return queries.easy;
  },
}));

beforeEach(() => {
  calls.length = 0;
  queries.load = { isLoading: false, isError: false, error: null, data: loadPayload(), refetch: jest.fn() };
  queries.threshold = { isLoading: false, isError: false, error: null, data: thresholdPayload(), refetch: jest.fn() };
  queries.vo2 = { isLoading: false, isError: false, error: null, data: vo2Payload(), refetch: jest.fn() };
  queries.easy = { isLoading: false, isError: false, error: null, data: easyPayload(), refetch: jest.fn() };
});

it("viser alle fem treningsvariabler i fast rekkefølge", () => {
  render(<TrainingResponseOverview />);
  const titles = ["Samlet treningsbelastning", "Terskeltrening", "VO2-intervaller", "Rolig løpsvolum", "Langturer"];
  const nodes = titles.map((title) => screen.getByText(title));
  for (let index = 0; index < nodes.length - 1; index += 1) {
    expect(nodes[index].compareDocumentPosition(nodes[index + 1]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  }
  expect(screen.getByText("Hva henger sammen med din løpsfremgang?")).toBeInTheDocument();
  expect(calls.filter((call) => call.hr === 150 && call.months === 36)).toHaveLength(4);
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
  expect(calls.every((call) => call.hr === 150 && call.months === 36)).toBe(true);
});

it("formaterer korrelasjon med norsk desimaltegn", () => {
  expect(formatRho(0.68)).toBe("+0,68");
  expect(formatRho(-0.34)).toBe("−0,34");
  expect(formatRho(0)).toBe("0,00");
});
