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
const adjustmentCalls: string[] = [];
const historyQuery = {
  isLoading: false,
  isError: false,
  refetch: jest.fn(),
  data: payload(),
};
const adjustedQuery = {
  isLoading: false,
  isError: false,
  refetch: jest.fn(),
  data: payload(),
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useSegmentHrHistory: (months: number, adjustmentMode = "none") => {
    historyCalls.push(months);
    adjustmentCalls.push(adjustmentMode);
    return adjustmentMode === "none" ? historyQuery : adjustedQuery;
  },
}));

beforeEach(() => {
  historyCalls.length = 0;
  adjustmentCalls.length = 0;
  historyQuery.isLoading = false;
  historyQuery.isError = false;
  historyQuery.data = payload();
  adjustedQuery.data = payload();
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
  const pressed = screen.getAllByRole("button").filter((button) => (
    button.getAttribute("aria-pressed") === "true" && /km\/t/.test(button.textContent || "")
  ));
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
              temperature_source_counts: { EXTERNAL_WEATHER: 8 },
              temperature_quality_reasons: [],
            }),
          ],
        },
      ]}
    />,
  );
  expect(screen.getByText("Median temperatur: 0 °C")).toBeInTheDocument();
  expect(screen.getByText("Temperaturdekning: 8 av 8 løpeturer")).toBeInTheDocument();
  expect(screen.getByText("Kilde: Lufttemperatur fra Frost/MET")).toBeInTheDocument();
  expect(screen.queryByText("Registrert temperatur kan avvike fra lufttemperaturen.")).not.toBeInTheDocument();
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

it("viser temperaturjustert kurve bare når modellen er kvalifisert", () => {
  const data = payload({
    temperature_adjustment: {
      enabled: true,
      retrospective: true,
      reference_temperature_c: 10,
      max_abs_adjustment_bpm: 8,
      model_version: "temperature-hr-v2",
      model_months: 24,
      start_date: "2024-06-20",
      end_date: "2026-06-19",
      method: "Justering per aktivitet.",
      limitations: "Justert puls er en modellberegning.",
    },
  });
  data.series = data.series.map((item) =>
    item.target_speed_kmh === 12
      ? {
          ...item,
          temperature_adjustment: {
            qualified: true,
            status: "ADJUSTED",
            message: "Temperaturjustert til 10 °C basert på din individuelle temperaturmodell.",
            model_pair_count: 18,
            quality: "MODERATE",
            temperature_source: "EXTERNAL_WEATHER",
          },
          points: item.points.map((entry, index) => ({
            ...entry,
            observed_median_hr: entry.median_hr,
            matched_observed_median_hr: index === 1 ? null : entry.median_hr,
            adjusted_median_hr: index === 1 || entry.median_hr == null ? null : entry.median_hr - 4,
            reference_temperature_c: 10,
            model_coefficient_bpm_per_c: 0.4,
            model_quality: "MODERATE",
            adjustment_applied_activity_count: 7,
            adjustment_eligible_activity_count: 8,
            adjustment_status: index === 1 ? "INSUFFICIENT_MONTH_COVERAGE" : "ADJUSTED",
            adjustment_message: index === 1 ? "For få løpeturer i måneden kan temperaturjusteres til å vise et justert månedspunkt." : "Temperaturjustert til 10 °C basert på din individuelle temperaturmodell.",
          })),
        }
      : item,
  );
  adjustedQuery.data = data;
  const { container } = render(<SegmentHrHistory />);
  expect(screen.queryByText(/Temperaturjustert til 10 °C/)).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Pulsvisning"), { target: { value: "temperature" } });
  expect(adjustmentCalls.at(-1)).toBe("temperature");
  expect(screen.getByText(/Temperaturjustert til 10 °C basert på/)).toBeInTheDocument();
  expect(screen.getByText(/Stiplet linje er temperaturjustert puls/)).toBeInTheDocument();
  expect(screen.getAllByText("Observert puls").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Temperaturjustert puls").length).toBeGreaterThan(0);
  const dashed = Array.from(container.querySelectorAll("path.recharts-line-curve")).filter((path) =>
    (path.getAttribute("stroke-dasharray") || "").includes("6"),
  );
  expect(dashed.length).toBeGreaterThan(0);
  expect(dashed[0].getAttribute("d")?.match(/M/g)?.length).toBeGreaterThan(1);
  expect(container.querySelectorAll("circle.recharts-line-dot, circle").length).toBeGreaterThan(2);
});

it("viser markør når bare én måned har temperaturjustert puls", () => {
  const data = payload({
    temperature_adjustment: {
      enabled: true,
      retrospective: true,
      reference_temperature_c: 10,
      max_abs_adjustment_bpm: 8,
      model_version: "temperature-hr-v2",
      model_months: 24,
      start_date: "2024-06-20",
      end_date: "2026-06-19",
      method: "Justering per aktivitet.",
      limitations: "Justert puls er en modellberegning.",
    },
  });
  data.series = data.series.map((item) =>
    item.target_speed_kmh === 12
      ? {
          ...item,
          temperature_adjustment: {
            qualified: true,
            status: "ADJUSTED",
            message: "Temperaturjustert til 10 °C basert på din individuelle temperaturmodell.",
            model_pair_count: 18,
            quality: "MODERATE",
            temperature_source: "EXTERNAL_WEATHER",
          },
          points: item.points.map((entry, index) => ({
            ...entry,
            quality: index === 2 ? "GOOD" : entry.quality,
            observed_median_hr: entry.median_hr,
            matched_observed_median_hr: index === 2 ? entry.median_hr : null,
            adjusted_median_hr: index === 2 ? 144 : null,
            reference_temperature_c: 10,
            model_coefficient_bpm_per_c: 0.4,
            model_quality: "MODERATE",
            adjustment_status: index === 2 ? "ADJUSTED" : "INSUFFICIENT_MONTH_COVERAGE",
          })),
        }
      : item,
  );
  adjustedQuery.data = data;
  const { container } = render(<SegmentHrHistory />);
  fireEvent.change(screen.getByLabelText("Pulsvisning"), { target: { value: "temperature" } });
  const dashed = Array.from(container.querySelectorAll("path.recharts-line-curve")).find((path) =>
    (path.getAttribute("stroke-dasharray") || "").includes("6"),
  );
  expect(dashed?.getAttribute("d")).toMatch(/M/);
  const adjustedDots = Array.from(container.querySelectorAll("circle")).filter(
    (circle) => circle.getAttribute("stroke") === dashed?.getAttribute("stroke") && circle.getAttribute("fill") === "#fff",
  );
  expect(adjustedDots.length).toBe(1);
});

it("viser justert puls som modellberegning i tooltip", () => {
  render(
    <SegmentHrHistoryTooltip
      active
      label="2026-07"
      showAdjustment
      series={[
        {
          target_speed_kmh: 12,
          pace_min_per_km: "5:00",
          usable_month_count: 1,
          temperature_adjustment: {
            qualified: true,
            status: "ADJUSTED",
            message: "Temperaturjustert til 10 °C basert på din individuelle temperaturmodell.",
            model_pair_count: 18,
          },
          points: [
            point("2026-07", {
              median_hr: 152,
              median_temperature: 25,
              adjusted_median_hr: 146,
              matched_observed_median_hr: 152,
              reference_temperature_c: 10,
              model_coefficient_bpm_per_c: 0.4,
              model_quality: "MODERATE",
              adjustment_applied_activity_count: 7,
              adjustment_eligible_activity_count: 8,
            }),
          ],
        },
      ]}
    />,
  );
  expect(screen.getByText("Observert puls: 152 bpm")).toBeInTheDocument();
  expect(screen.getByText("Temperaturjustert puls: 146 bpm")).toBeInTheDocument();
  expect(screen.getByText("Beregnet forskjell: −6 bpm")).toBeInTheDocument();
  expect(screen.getByText("Referansetemperatur: 10 °C")).toBeInTheDocument();
  expect(screen.getByText("Median temperatur: 25 °C")).toBeInTheDocument();
  expect(screen.getByText("Temperaturkoeffisient: 0,40 bpm/°C")).toBeInTheDocument();
  expect(screen.getByText("Justerte løpeturer: 7 av 8")).toBeInTheDocument();
  expect(screen.getByText("Modellgrunnlag: 18 aktivitetspar")).toBeInTheDocument();
  expect(screen.getByText("Datakvalitet: Moderat")).toBeInTheDocument();
  expect(screen.getByText("Justert puls er en modellberegning.")).toBeInTheDocument();
});

it("viser forklaring når temperaturmodellen ikke er kvalifisert", () => {
  const data = payload();
  data.series = data.series.map((item) =>
    item.target_speed_kmh === 12
      ? {
          ...item,
          temperature_adjustment: {
            qualified: false,
            status: "UNDOCUMENTED_TEMPERATURE_SOURCE",
            message: "Temperaturmålingene har ikke tilstrekkelig dokumentert kilde.",
          },
        }
      : item,
  );
  adjustedQuery.data = data;
  render(<SegmentHrHistory />);
  fireEvent.change(screen.getByLabelText("Pulsvisning"), { target: { value: "temperature" } });
  expect(screen.getByText("Temperaturmålingene har ikke tilstrekkelig dokumentert kilde.")).toBeInTheDocument();
  expect(screen.queryByText(/Temperaturjustert til 10 °C basert på/)).not.toBeInTheDocument();
});

it("viser kombinert justering med samme sammenlignbare utvalg", () => {
  const data = payload({
    combined_adjustment: {
      enabled: true,
      retrospective: true,
      reference_temperature_c: 10,
      reference_grade_pct: 0,
      method: "Kombinert justering.",
      limitations: "Justert puls er et retrospektivt modellestimat.",
    },
  });
  data.series = data.series.map((item) =>
    item.target_speed_kmh === 12
      ? {
          ...item,
          combined_adjustment: {
            qualified: true,
            status: "ADJUSTED",
            message: "Standardisert til 10 °C og 0 % stigning basert på dine egne treningsdata.",
            grade_quality: "MODERATE",
          },
          points: item.points.map((entry, index) => ({
            ...entry,
            matched_observed_median_hr: index === 1 ? null : 154,
            combined_adjusted_median_hr: index === 1 ? null : 145,
            median_temperature_effect_bpm: 6,
            median_grade_effect_bpm: 3,
            median_temperature: 25,
            median_grade_pct: 0.6,
            adjusted_activity_count: 7,
            eligible_activity_count: 9,
            adjusted_segment_count: 15,
            eligible_segment_count: 19,
            model_quality: "MODERATE",
          })),
        }
      : item,
  );
  adjustedQuery.data = data;
  const { container } = render(<SegmentHrHistory />);
  fireEvent.change(screen.getByLabelText("Pulsvisning"), { target: { value: "combined" } });
  expect(adjustmentCalls.at(-1)).toBe("combined");
  expect(screen.getByText(/Standardisert til 10 °C og 0 % stigning/)).toBeInTheDocument();
  expect(screen.getAllByText("Temperatur- og stigningsjustert puls").length).toBeGreaterThan(0);
  const dashed = Array.from(container.querySelectorAll("path.recharts-line-curve")).filter((path) =>
    (path.getAttribute("stroke-dasharray") || "").includes("6"),
  );
  expect(dashed.length).toBeGreaterThan(0);
});

it("beholder observert historikk og forklaring når kombinert modell mangler", () => {
  const data = payload();
  data.series = data.series.map((item) =>
    item.target_speed_kmh === 12
      ? {
          ...item,
          combined_adjustment: {
            qualified: false,
            status: "SINGLE_MODEL_PREFERRED",
            message: "Temperaturjustering alene ga bedre resultater på uavhengige treningsøkter.",
          },
        }
      : item,
  );
  adjustedQuery.data = data;
  const { container } = render(<SegmentHrHistory />);
  fireEvent.change(screen.getByLabelText("Pulsvisning"), { target: { value: "combined" } });
  expect(screen.getByText("Temperaturjustering alene ga bedre resultater på uavhengige treningsøkter.")).toBeInTheDocument();
  expect(container.querySelector("path.recharts-line-curve")).not.toBeNull();
  expect(screen.queryByText(/Standardisert til 10 °C og 0 % stigning/)).not.toBeInTheDocument();
});

it("viser markør når bare én måned har kombinert justert puls", () => {
  const data = payload({
    combined_adjustment: {
      enabled: true,
      retrospective: true,
      reference_temperature_c: 10,
      reference_grade_pct: 0,
      method: "Kombinert justering.",
      limitations: "Justert puls er et retrospektivt modellestimat.",
    },
  });
  data.series = data.series.map((item) =>
    item.target_speed_kmh === 12
      ? {
          ...item,
          combined_adjustment: {
            qualified: true,
            status: "ADJUSTED",
            message: "Standardisert til 10 °C og 0 % stigning basert på dine egne treningsdata.",
          },
          points: item.points.map((entry, index) => ({
            ...entry,
            quality: index === 2 ? "GOOD" : entry.quality,
            median_hr: index === 2 ? 148 : entry.median_hr,
            matched_observed_median_hr: index === 2 ? 154 : null,
            combined_adjusted_median_hr: index === 2 ? 145 : null,
          })),
        }
      : item,
  );
  adjustedQuery.data = data;
  const { container } = render(<SegmentHrHistory />);
  fireEvent.change(screen.getByLabelText("Pulsvisning"), { target: { value: "combined" } });
  const dashed = Array.from(container.querySelectorAll("path.recharts-line-curve")).find((path) =>
    (path.getAttribute("stroke-dasharray") || "").includes("6"),
  );
  expect(dashed?.getAttribute("d")).toMatch(/M/);
  const adjustedDots = Array.from(container.querySelectorAll("circle")).filter(
    (circle) => circle.getAttribute("stroke") === dashed?.getAttribute("stroke") && circle.getAttribute("fill") === "#fff",
  );
  expect(adjustedDots.length).toBe(1);
});

it("viser kombinert tooltip og forklaring når modellen mangler", () => {
  render(
    <SegmentHrHistoryTooltip
      active
      label="2026-07"
      showCombined
      series={[
        {
          target_speed_kmh: 12,
          pace_min_per_km: "5:00",
          usable_month_count: 1,
          points: [
            point("2026-07", {
              median_hr: 154,
              matched_observed_median_hr: 154,
              combined_adjusted_median_hr: 145,
              median_temperature_effect_bpm: 6,
              median_grade_effect_bpm: 3,
              median_temperature: 25,
              median_grade_pct: 0.6,
              adjusted_activity_count: 7,
              eligible_activity_count: 9,
              adjusted_segment_count: 15,
              eligible_segment_count: 19,
              model_quality: "MODERATE",
            }),
          ],
        },
      ]}
    />,
  );
  expect(screen.getByText("Observert puls: 154 bpm")).toBeInTheDocument();
  expect(screen.getByText("Justert puls: 145 bpm")).toBeInTheDocument();
  expect(screen.getByText("Temperaturbidrag: +6 bpm")).toBeInTheDocument();
  expect(screen.getByText("Stigningsbidrag: +3 bpm")).toBeInTheDocument();
  expect(screen.getByText("Median temperatur: 25 °C")).toBeInTheDocument();
  expect(screen.getByText("Median stigning: +0,6 %")).toBeInTheDocument();
  expect(screen.getByText("Kvalifiserte aktiviteter: 7 av 9")).toBeInTheDocument();
  expect(screen.getByText("Kvalifiserte segmenter: 15 av 19")).toBeInTheDocument();
  expect(screen.getByText("Modellkvalitet: Moderat")).toBeInTheDocument();
  expect(screen.getByText(/summeres ikke nødvendigvis/)).toBeInTheDocument();
});

it("viser tomtilstand og feil", () => {
  historyQuery.data = payload({ status: "NO_HISTORICAL_SEGMENTS", series: [] });
  const { rerender } = render(<SegmentHrHistory />);
  expect(screen.getByText(/ennå ikke beregnet/)).toBeInTheDocument();
  historyQuery.isError = true;
  rerender(<SegmentHrHistory />);
  expect(screen.getByText("Kunne ikke hente aerob utvikling over tid")).toBeInTheDocument();
});
