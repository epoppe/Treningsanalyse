import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { SegmentHrHistoryPayload, SegmentHrHistoryPoint } from "@/types/analysis";
import SegmentHrHistory, { SegmentHrHistoryTooltip } from "./SegmentHrHistory";

jest.mock("recharts", () => ({
  ...jest.requireActual("recharts"),
  ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
    React.cloneElement(children, { width: 680, height: 320 }),
}));

function point(month: string, overrides: Partial<SegmentHrHistoryPoint> = {}): SegmentHrHistoryPoint {
  return {
    month,
    target_speed_kmh: 12,
    actual_median_speed_kmh: 11.98,
    median_hr: 148,
    hr_mad: 2,
    hr_p25: 145,
    hr_p75: 151,
    activity_count: 8,
    segment_count: 19,
    total_duration_seconds: 6120,
    median_grade_pct: 0.2,
    median_temperature: 8,
    quality: "GOOD",
    quality_reasons: [],
    ...overrides,
  };
}

function payload(overrides: Partial<SegmentHrHistoryPayload> = {}): SegmentHrHistoryPayload {
  const months = ["2026-01", "2026-02", "2026-03"];
  const series = [9, 10, 11, 12, 13, 14, 15, 16].map((speed) => ({
    target_speed_kmh: speed,
    pace_min_per_km: speed === 10 ? "6:00" : speed === 11 ? "5:27" : speed === 12 ? "5:00" : speed === 13 ? "4:37" : "5:00",
    usable_month_count: speed === 12 ? 2 : 0,
    summary:
      speed === 12
        ? {
            early_months: ["2025-12", "2026-01", "2026-02"],
            late_months: ["2026-03", "2026-04", "2026-05"],
            early_activity_count: 15,
            late_activity_count: 15,
            early_median_hr: 152,
            late_median_hr: 148,
            delta_hr_bpm: -4,
            quality: "GOOD" as const,
            quality_reasons: [],
            comparable: true,
            summary: "Ved 12 km/t er medianpulsen redusert med 4 bpm sammenlignet med starten av perioden.",
            caveats: [],
          }
        : null,
    points: months.map((month, index) =>
      point(month, {
        target_speed_kmh: speed,
        median_hr: speed === 12 && index !== 1 ? 148 - index : null,
        quality: speed === 12 && index !== 1 ? (index === 2 ? "LOW" : "GOOD") : "INSUFFICIENT_DATA",
        activity_count: speed === 12 && index !== 1 ? 8 : 0,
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
    available_speeds: [9, 10, 11, 12, 13, 14, 15, 16],
    suggested_speed_kmh: 12,
    relevant_activity_count: 20,
    activities_with_usable_segments: 16,
    activities_with_stale_results: 0,
    activities_without_calculated_segments: 0,
    status: "VALID",
    series,
    method: "Median per aktivitet.",
    limitations: "Skyggebåndet viser spredningen mellom aktiviteter, ikke et statistisk konfidensintervall.",
    ...overrides,
  };
}

const historyCalls: number[] = [];
const historyQuery = {
  isLoading: false,
  isError: false,
  refetch: jest.fn(),
  data: payload(),
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useSegmentHrHistory: (months: number) => {
    historyCalls.push(months);
    return historyQuery;
  },
}));

beforeEach(() => {
  historyCalls.length = 0;
  historyQuery.isLoading = false;
  historyQuery.isError = false;
  historyQuery.data = payload();
});

it("viser standard 12 måneder og 12 km/t med tempo", () => {
  render(<SegmentHrHistory />);
  expect(screen.getByText("Aerob utvikling over tid")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "12 mnd" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /12 km\/t – 5:00 min\/km/ })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: /11 km\/t – 5:27 min\/km/ })).toBeInTheDocument();
  expect(screen.getByText(/redusert med 4 bpm/)).toBeInTheDocument();
  expect(screen.queryByText(/VO2max målt/)).not.toBeInTheDocument();
  expect(historyCalls[0]).toBe(12);
});

it("bytter historikklengde og lar hastighetsvalg skje uten nytt historikkall", () => {
  render(<SegmentHrHistory />);
  const before = historyCalls.length;
  fireEvent.click(screen.getByRole("button", { name: /10 km\/t/ }));
  expect(historyCalls.slice(before).every((months) => months === 12)).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "6 mnd" }));
  expect(historyCalls.at(-1)).toBe(6);
});

it("tillater høyst fire hastigheter og markerer manglende data", () => {
  render(<SegmentHrHistory />);
  fireEvent.click(screen.getByRole("button", { name: /9 km\/t/ }));
  fireEvent.click(screen.getByRole("button", { name: /10 km\/t/ }));
  fireEvent.click(screen.getByRole("button", { name: /11 km\/t/ }));
  fireEvent.click(screen.getByRole("button", { name: /13 km\/t/ }));
  const pressed = screen.getAllByRole("button").filter((button) => button.getAttribute("aria-pressed") === "true");
  expect(pressed).toHaveLength(4);
  expect(screen.getByRole("button", { name: /9 km\/t.*mangler data/ })).toBeInTheDocument();
});

it("bryter grafen ved manglende måned og viser skyggebånd for én hastighet", () => {
  const { container } = render(<SegmentHrHistory />);
  const path = container.querySelector("path.recharts-line-curve")?.getAttribute("d") ?? "";
  expect(path.match(/M/g)?.length).toBeGreaterThan(1);
  expect(container.querySelector(".recharts-area")).not.toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /10 km\/t/ }));
  expect(container.querySelector(".recharts-area")).toBeNull();
});

it("viser tooltip uten å gjøre manglende verdier om til null", () => {
  render(
    <SegmentHrHistoryTooltip
      active
      label="2026-03"
      series={[
        {
          target_speed_kmh: 12,
          pace_min_per_km: "5:00",
          usable_month_count: 1,
          points: [
            point("2026-03", {
              median_temperature: null,
              temperature_activity_count: 0,
              temperature_coverage_pct: 0,
              temperature_quality: "MISSING",
              temperature_source_counts: { MISSING: 8 },
              temperature_quality_reasons: ["INSUFFICIENT_TEMPERATURE_DATA"],
            }),
          ],
        },
      ]}
    />,
  );
  expect(screen.getByText("mars 2026")).toBeInTheDocument();
  expect(screen.getByText("Medianpuls: 148 bpm")).toBeInTheDocument();
  expect(screen.getByText("Faktisk medianfart: 11,98 km/t")).toBeInTheDocument();
  expect(screen.getByText("Spredning P25–P75: 145–151 bpm")).toBeInTheDocument();
  expect(screen.getByText("Antall løpeturer: 8")).toBeInTheDocument();
  expect(screen.getByText("Antall segmenter: 19")).toBeInTheDocument();
  expect(screen.getByText("Samlet segmenttid: 1 t 42 min")).toBeInTheDocument();
  expect(screen.getByText("Datagrunnlag: Godt")).toBeInTheDocument();
  expect(screen.queryByText(/Median temperatur/)).not.toBeInTheDocument();
  expect(screen.queryByText(/0 °C/)).not.toBeInTheDocument();
  expect(screen.getByText("Temperaturdekning: 0 av 8 løpeturer")).toBeInTheDocument();
  expect(screen.getByText("Temperaturgrunnlag: Mangler")).toBeInTheDocument();
  expect(screen.getByText("For få temperaturmålinger til å vurdere om temperaturforholdene var sammenlignbare.")).toBeInTheDocument();
});

it("viser temperaturdekning og usikker kilde i tooltip", () => {
  render(
    <SegmentHrHistoryTooltip
      active
      label="2026-03"
      series={[
        {
          target_speed_kmh: 12,
          pace_min_per_km: "5:00",
          usable_month_count: 1,
          points: [
            point("2026-03", {
              median_temperature: 0,
              temperature_activity_count: 8,
              temperature_coverage_pct: 100,
              temperature_quality: "GOOD",
              temperature_source_counts: { FIT_RECORDED: 8 },
              temperature_quality_reasons: ["TEMPERATURE_SOURCE_UNCERTAIN"],
            }),
          ],
        },
      ]}
    />,
  );
  expect(screen.getByText("Median temperatur: 0 °C")).toBeInTheDocument();
  expect(screen.getByText("Temperaturdekning: 8 av 8 løpeturer")).toBeInTheDocument();
  expect(screen.getByText("Kilde: Registrert FIT-temperatur")).toBeInTheDocument();
  expect(screen.getByText("Registrert temperatur kan avvike fra lufttemperaturen.")).toBeInTheDocument();
  expect(screen.queryByText(/utetemperatur/i)).not.toBeInTheDocument();
});

it("foreslår hastigheten med best dekning når 12 km/t mangler data", () => {
  const data = payload({ suggested_speed_kmh: 11 });
  data.series = data.series.map((item) =>
    item.target_speed_kmh === 12
      ? { ...item, usable_month_count: 0, points: item.points.map((point) => ({ ...point, median_hr: null, quality: "INSUFFICIENT_DATA" as const })) }
      : item.target_speed_kmh === 11
        ? { ...item, usable_month_count: 2, points: item.points.map((point, index) => ({ ...point, median_hr: index === 1 ? null : 150, quality: index === 1 ? "INSUFFICIENT_DATA" : "GOOD" })) }
        : item,
  );
  historyQuery.data = data;
  render(<SegmentHrHistory />);
  expect(screen.getByText(/12 km\/t mangler tilstrekkelige data/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis 11 km/t" }));
  const speeds = screen.getByRole("group", { name: "Løpshastighet" });
  expect(speeds.querySelector('button[aria-pressed="true"]')).toHaveTextContent("11 km/t");
  expect(screen.getByRole("button", { name: /12 km\/t – 5:00 min\/km/ })).toHaveAttribute("aria-pressed", "false");
});

it("legger periode- og hastighetsvalg i et ombrekkbart mobiloppsett", () => {
  render(<SegmentHrHistory />);
  expect(screen.getByRole("group", { name: "Historikklengde" }).className).toMatch(/flex-wrap/);
  expect(screen.getByRole("group", { name: "Løpshastighet" }).className).toMatch(/flex-wrap/);
});

it("viser tomtilstand og feil", () => {
  historyQuery.data = payload({ status: "NO_HISTORICAL_SEGMENTS", series: [] });
  const { rerender } = render(<SegmentHrHistory />);
  expect(screen.getByText(/ennå ikke beregnet/)).toBeInTheDocument();
  historyQuery.isError = true;
  rerender(<SegmentHrHistory />);
  expect(screen.getByText("Kunne ikke hente aerob utvikling over tid")).toBeInTheDocument();
});
