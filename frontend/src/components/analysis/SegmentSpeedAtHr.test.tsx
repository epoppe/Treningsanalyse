import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { SegmentSpeedAtHrPayload, SegmentSpeedAtHrPoint } from "@/types/analysis";
import SegmentSpeedAtHr, {
  SegmentSpeedAtHrTooltip,
  formatPace,
  paceQuartileBand,
  paceSecondsFromKmh,
} from "./SegmentSpeedAtHr";

jest.mock("recharts", () => ({
  ...jest.requireActual("recharts"),
  ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
    React.cloneElement(children, { width: 680, height: 320 }),
}));

function point(month: string, overrides: Partial<SegmentSpeedAtHrPoint> = {}): SegmentSpeedAtHrPoint {
  return {
    month,
    target_hr_bpm: 150,
    median_speed_kmh: 12,
    pace_seconds_per_km: 300,
    pace_min_per_km: "5:00",
    actual_median_hr: 149.8,
    speed_mad_kmh: 0.2,
    speed_p25_kmh: 11.7,
    speed_p75_kmh: 12.3,
    activity_count: 9,
    segment_count: 21,
    total_duration_seconds: 5220,
    median_grade_pct: 0.2,
    median_temperature: 14,
    quality: "GOOD",
    quality_reasons: [],
    ...overrides,
  };
}

function payload(overrides: Partial<SegmentSpeedAtHrPayload> = {}): SegmentSpeedAtHrPayload {
  const months = ["2026-01", "2026-02", "2026-03"];
  const series = [120, 130, 140, 150, 160, 170].map((hr) => ({
    target_hr_bpm: hr,
    hr_min_bpm: hr - 2,
    hr_max_bpm: hr + 2,
    usable_month_count: hr === 150 ? 2 : 0,
    comparison:
      hr === 150
        ? {
            target_hr_bpm: 150,
            early_months: ["2025-12", "2026-01", "2026-02"],
            late_months: ["2026-03", "2026-04", "2026-05"],
            previous_speed_kmh: 11.4,
            recent_speed_kmh: 12.0,
            delta_speed_kmh: 0.6,
            delta_speed_pct: 5.263,
            previous_pace_seconds_per_km: 315.8,
            recent_pace_seconds_per_km: 300,
            pace_improvement_seconds_per_km: 16,
            previous_actual_hr: 149.6,
            recent_actual_hr: 149.8,
            previous_activity_count: 15,
            recent_activity_count: 15,
            previous_median_grade_pct: 0.2,
            recent_median_grade_pct: 0.1,
            previous_median_temperature: 4,
            recent_median_temperature: 12,
            quality: "GOOD" as const,
            quality_reasons: [],
            comparable: true,
            summary:
              "Ved omtrent 150 i puls løper du nå 0,6 km/t raskere enn i starten av perioden. Dette tilsvarer 16 sekunder raskere per kilometer.",
            caveats: [],
          }
        : {
            target_hr_bpm: hr,
            early_months: ["2025-12", "2026-01", "2026-02"],
            late_months: ["2026-03", "2026-04", "2026-05"],
            previous_speed_kmh: null,
            recent_speed_kmh: null,
            delta_speed_kmh: null,
            delta_speed_pct: null,
            previous_pace_seconds_per_km: null,
            recent_pace_seconds_per_km: null,
            pace_improvement_seconds_per_km: null,
            previous_actual_hr: null,
            recent_actual_hr: null,
            previous_activity_count: 0,
            recent_activity_count: 0,
            quality: "INSUFFICIENT_DATA" as const,
            quality_reasons: ["NO_SEGMENTS_AT_HR"],
            comparable: false,
            summary: null,
            caveats: [],
          },
    points: months.map((month, index) =>
      point(month, {
        target_hr_bpm: hr,
        median_speed_kmh: hr === 150 && index !== 1 ? 12 - index * 0.1 : null,
        pace_min_per_km: hr === 150 && index !== 1 ? "5:00" : null,
        quality: hr === 150 && index !== 1 ? (index === 2 ? "LOW" : "GOOD") : "INSUFFICIENT_DATA",
        activity_count: hr === 150 && index !== 1 ? 9 : 0,
      }),
    ),
  }));
  return {
    reference_day: "2026-06-20",
    months: 12,
    start_date: "2025-06-01",
    end_date: "2026-05-31",
    algorithm_version: "steady-run-v3",
    parameter_hash: "abc",
    available_heart_rates: [120, 130, 140, 150, 160, 170],
    hr_tolerance_bpm: 2,
    suggested_hr_bpm: 150,
    relevant_activity_count: 20,
    activities_with_usable_segments: 16,
    activities_with_stale_results: 0,
    activities_without_calculated_segments: 0,
    status: "VALID",
    series,
    method: "Median per aktivitet.",
    limitations: "Analysen er ikke en direkte måling av VO2max eller løpsøkonomi.",
    ...overrides,
  };
}

const historyCalls: number[] = [];
const speedQuery = {
  isLoading: false,
  isError: false,
  refetch: jest.fn(),
  data: payload(),
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useSegmentSpeedAtHr: (months: number) => {
    historyCalls.push(months);
    return speedQuery;
  },
}));

beforeEach(() => {
  historyCalls.length = 0;
  speedQuery.isLoading = false;
  speedQuery.isError = false;
  speedQuery.data = payload();
});

it("viser standard 12 måneder og 150 bpm", () => {
  render(<SegmentSpeedAtHr />);
  expect(screen.getByText("Fart ved samme puls")).toBeInTheDocument();
  expect(screen.getByText("Hvor raskt løper du ved samme puls over tid?")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "12 mnd" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "150 bpm" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText(/0,6 km\/t raskere/)).toBeInTheDocument();
  expect(screen.queryByText(/VO2max målt/)).not.toBeInTheDocument();
  expect(historyCalls[0]).toBe(12);
});

it("bytter pulsnivå uten nytt API-kall", () => {
  render(<SegmentSpeedAtHr />);
  fireEvent.click(screen.getByRole("button", { name: /140 bpm/ }));
  expect(screen.getByRole("button", { name: /140 bpm/ })).toHaveAttribute("aria-pressed", "true");
  expect(historyCalls.every((months) => months === 12)).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "6 mnd" }));
  expect(historyCalls[historyCalls.length - 1]).toBe(6);
});

it("viser tooltip med fart, tempo og datagrunnlag", () => {
  render(
    <SegmentSpeedAtHrTooltip
      active
      label="2026-01"
      series={[
        {
          target_hr_bpm: 150,
          hr_min_bpm: 148,
          hr_max_bpm: 152,
          usable_month_count: 1,
          points: [point("2026-01")],
        },
      ]}
    />,
  );
  expect(screen.getByText("januar 2026")).toBeInTheDocument();
  expect(screen.getByText("Medianfart: 12,0 km/t")).toBeInTheDocument();
  expect(screen.getByText("Tempo: 5:00 min/km")).toBeInTheDocument();
  expect(screen.getByText("Faktisk medianpuls: 149,8 bpm")).toBeInTheDocument();
  expect(screen.getByText("Datagrunnlag: Godt")).toBeInTheDocument();
  expect(screen.queryByText("Medianfart: 0,0 km/t")).not.toBeInTheDocument();
});

it("konverterer tempo og snur kvartilrekkefølgen", () => {
  expect(paceSecondsFromKmh(12)).toBe(300);
  expect(formatPace(300)).toBe("5:00");
  expect(formatPace(paceSecondsFromKmh(10))).toBe("6:00");
  expect(paceQuartileBand(11.7, 12.3)[0]).toBeCloseTo(paceSecondsFromKmh(12.3));
  expect(paceQuartileBand(11.7, 12.3)[1]).toBeCloseTo(paceSecondsFromKmh(11.7));
  expect(paceQuartileBand(11.7, 12.3)[0]).toBeLessThan(paceQuartileBand(11.7, 12.3)[1]);
});

it("snur tempoaksen slik at raskere løping vises høyere", () => {
  const { container } = render(<SegmentSpeedAtHr />);
  fireEvent.click(screen.getByRole("button", { name: "min/km" }));
  expect(screen.getByText(/raskere løping vises høyere/)).toBeInTheDocument();
  const ticks = Array.from(container.querySelectorAll(".recharts-yAxis .recharts-cartesian-axis-tick-value")).map(
    (node) => node.textContent || "",
  );
  const paceTicks = ticks.filter((tick) => tick.includes(":"));
  expect(paceTicks.length).toBeGreaterThan(1);
  const seconds = paceTicks.map((tick) => {
    const [minutes, rest] = tick.split(":");
    return Number(minutes) * 60 + Number(rest);
  });
  expect(seconds[0]).toBeLessThan(seconds[seconds.length - 1]);
});

it("viser manglende sammenligning uten å bruke null som fart", () => {
  render(<SegmentSpeedAtHr />);
  expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  expect(screen.getByText("Tidligere fart")).toBeInTheDocument();
});

it("lar isolerte månedspunkter stå uten interpolasjon", () => {
  const { container } = render(<SegmentSpeedAtHr />);
  expect(container.querySelectorAll("circle").length).toBeGreaterThan(0);
});
