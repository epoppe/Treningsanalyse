import { fireEvent, render, screen } from "@testing-library/react";
import type { SegmentHrTrendPayload } from "@/types/analysis";
import SegmentHrTrend from "./SegmentHrTrend";

const baseSpeed = {
  target_speed_kmh: 12,
  pace_min_per_km: "5:00",
  previous_median_hr: 152.4,
  recent_median_hr: 148.2,
  delta_hr_bpm: -4.2,
  previous_hr_mad: 2,
  recent_hr_mad: 2,
  previous_activity_count: 8,
  recent_activity_count: 9,
  previous_segment_count: 10,
  recent_segment_count: 12,
  previous_duration_seconds: 1800,
  recent_duration_seconds: 2000,
  previous_actual_speed_kmh: 12.0,
  recent_actual_speed_kmh: 12.1,
  previous_median_grade_pct: 0.2,
  recent_median_grade_pct: 0.1,
  quality: "GOOD" as const,
  quality_reasons: [] as string[],
  comparable: true,
  status: "VALID",
  interpretation:
    "Ved omtrent 12 km/t er medianpulsen 4 slag lavere enn i foregående periode. Dette er forenlig med forbedret aerob effektivitet.",
};

function validPayload(): SegmentHrTrendPayload {
  return {
    reference_day: "2026-06-20",
    window_days: 42,
    recent_period: { start: "2026-05-09", end: "2026-06-19" },
    previous_period: { start: "2026-03-28", end: "2026-05-08" },
    algorithm_version: "steady-run-v3",
    parameter_hash: "abc",
    relevant_activity_count: 17,
    activities_with_usable_segments: 17,
    activities_with_stale_results: 0,
    activities_without_calculated_segments: 0,
    status: "VALID",
    speeds: [{ ...baseSpeed }],
    method: "Median per aktivitet.",
    limitations: "Temperatur, vind, dagsform og treningsbelastning kan påvirke pulsen.",
  };
}

const trendQuery = {
  isLoading: false,
  isError: false,
  refetch: jest.fn(),
  data: validPayload(),
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useSegmentHrTrend: () => trendQuery,
}));

beforeEach(() => {
  trendQuery.data = validPayload();
});

it("viser puls ved samme løpsfart med tempo uten desimaler", () => {
  render(<SegmentHrTrend />);
  expect(screen.getByText("Puls ved samme løpsfart")).toBeInTheDocument();
  expect(screen.getByText(/tilnærmet flatt terreng/)).toBeInTheDocument();
  expect(screen.getAllByText("5:00").length).toBeGreaterThan(0);
  expect(screen.queryByText(/5:00\./)).not.toBeInTheDocument();
  expect(screen.getAllByText("−4 bpm").length).toBeGreaterThan(0);
  expect(screen.getAllByText("8 / 9").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Godt").length).toBeGreaterThan(0);
  expect(screen.getByText(/2026-03-28/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "28 dager" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "180 dager" })).toBeInTheDocument();
  expect(screen.queryByText(/VO2max/)).not.toBeInTheDocument();
});

it("viser tomtilstand når historiske segmenter mangler", () => {
  trendQuery.data = {
    ...validPayload(),
    status: "NO_HISTORICAL_SEGMENTS",
    speeds: [],
  };
  render(<SegmentHrTrend />);
  expect(screen.getByText(/ennå ikke beregnet/)).toBeInTheDocument();
});

it("viser manglende og usikkert temperaturgrunnlag", () => {
  trendQuery.data = {
    ...validPayload(),
    speeds: [
      {
        ...baseSpeed,
        previous_median_temperature_c: 0,
        recent_median_temperature_c: null,
        previous_temperature_activity_count: 8,
        recent_temperature_activity_count: 0,
        previous_temperature_quality: "GOOD",
        recent_temperature_quality: "MISSING",
        previous_temperature_source_counts: { FIT_RECORDED: 8 },
        recent_temperature_source_counts: { MISSING: 9 },
        quality_reasons: ["INSUFFICIENT_TEMPERATURE_DATA", "TEMPERATURE_SOURCE_UNCERTAIN"],
      },
    ],
  };
  render(<SegmentHrTrend />);
  fireEvent.click(screen.getAllByText("Detaljer")[0]);
  expect(screen.getAllByText("Median temperatur: 0 °C").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Temperaturdekning: 8 av 8 løpeturer").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Temperaturdekning: 0 av 9 løpeturer").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Kilde: Registrert FIT-temperatur").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Temperaturgrunnlag: Mangler").length).toBeGreaterThan(0);
  expect(screen.getAllByText(/For få temperaturmålinger/).length).toBeGreaterThan(0);
  expect(screen.getAllByText(/kan avvike fra lufttemperaturen/).length).toBeGreaterThan(0);
  expect(screen.queryByText(/utetemperatur/i)).not.toBeInTheDocument();
});

it("gir ingen sikker konklusjon ved begrenset datagrunnlag", () => {
  trendQuery.data = {
    ...validPayload(),
    speeds: [
      {
        ...baseSpeed,
        quality: "LOW",
        delta_hr_bpm: -4,
        interpretation: null,
        quality_reasons: [],
      },
    ],
  };
  render(<SegmentHrTrend />);
  fireEvent.click(screen.getAllByText("Detaljer")[0]);
  expect(screen.getAllByText(/ingen sikker konklusjon/).length).toBeGreaterThan(0);
  expect(screen.queryByText(/forenlig med forbedret aerob effektivitet/)).not.toBeInTheDocument();
});
