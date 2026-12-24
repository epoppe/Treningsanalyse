import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ThresholdTimeSection } from "@/components/cockpit/ThresholdTimeSection";
import { ThreeZoneIntensityDistribution } from "@/components/cockpit/ThreeZoneIntensityDistribution";
import type { ThreeZoneIntensityDistribution as Distribution, ThresholdTimePayload } from "@/types/thresholdTime";

function distribution(overrides: Partial<Distribution> = {}): Distribution {
  return {
    status: "OK",
    model: "three_zone_lt1_lt2",
    algorithm_version: "three-zone-intensity-v1",
    threshold_information: {
      lt1_hr_bpm: 144,
      lt2_hr_bpm: 170,
      lt1_source: "ESTIMATED_FROM_LT2",
      lt2_source: "garmin",
      lt1_is_estimated: true,
      lt2_observed_date: "2026-05-01",
      lt2_age_days: 19,
      lt2_is_fallback: false,
      low_display_hr: "≤144 bpm",
      moderate_display_hr: "145–170 bpm",
      high_display_hr: ">170 bpm",
    },
    low_intensity_seconds: 2520,
    moderate_intensity_seconds: 900,
    high_intensity_seconds: 180,
    low_intensity_pct: 70,
    moderate_intensity_pct: 25,
    high_intensity_pct: 5,
    valid_hr_seconds: 3600,
    unknown_hr_seconds: 0,
    data_gap_seconds: 0,
    hr_coverage_pct: 99,
    quality: "GOOD",
    quality_flags: ["ESTIMATED_LT1"],
    method: "method",
    limitations: "limitations",
    ...overrides,
  };
}

function payload(overrides: Partial<ThresholdTimePayload> = {}): ThresholdTimePayload {
  return {
    activity_id: "42",
    status: "OK",
    algorithm_version: "near-lt2-time-v1",
    method: "forward_hold_until_next_sample",
    method_text: "method",
    limitations: "limitations",
    activity_local_date: "2026-05-20",
    lt2_hr_bpm: 170,
    lt2_observed_date: "2026-05-01",
    lt2_age_days: 19,
    threshold_source: "garmin",
    near_lt2_lower_hr_bpm: 156.4,
    near_lt2_upper_hr_bpm: 170,
    display_lower_hr_bpm: 157,
    display_upper_hr_bpm: 170,
    near_lt2_min_pct: 92,
    near_lt2_max_pct: 100,
    below_near_lt2_seconds: 1200,
    near_lt2_time_seconds: 1458,
    above_lt2_time_seconds: 192,
    unknown_hr_seconds: 10,
    valid_hr_seconds: 2850,
    near_lt2_share_pct: 51.1,
    above_lt2_share_pct: 6.7,
    activity_duration_seconds: 2900,
    elapsed_time_seconds: 2900,
    data_gap_seconds: 0,
    hr_coverage_pct: 98.3,
    coverage_basis: "ACTIVITY_DURATION",
    quality: "GOOD",
    quality_flags: [],
    intensity_distribution: distribution(),
    ...overrides,
  };
}

describe("ThreeZoneIntensityDistribution", () => {
  it("shows zones, bounds, duration and estimated LT1", () => {
    render(<ThreeZoneIntensityDistribution distribution={distribution()} />);
    expect(screen.getByRole("heading", { name: /Intensitetsfordeling/ })).toBeInTheDocument();
    expect(screen.getByText("≤144 bpm")).toBeInTheDocument();
    expect(screen.getByText("145–170 bpm")).toBeInTheDocument();
    expect(screen.getByText(">170 bpm")).toBeInTheDocument();
    expect(screen.getByText("42 min 0 sek")).toBeInTheDocument();
    expect(screen.getByText("15 min 0 sek")).toBeInTheDocument();
    expect(screen.getByText("3 min 0 sek")).toBeInTheDocument();
    expect(screen.getByText("70 %")).toBeInTheDocument();
    expect(screen.getByText("25 %")).toBeInTheDocument();
    expect(screen.getByText("5 %")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Slik er intensiteten beregnet" }));
    expect(screen.getByText("Estimert LT1: 144 bpm")).toBeInTheDocument();
    expect(screen.getByText(/LT1 er estimert til 85 prosent/)).toBeInTheDocument();
    expect(screen.getByText(/tredelt intensitetsmodell/)).toBeInTheDocument();
  });

  it("keeps a zero zone and does not treat missing coverage as low intensity", () => {
    render(
      <ThreeZoneIntensityDistribution
        distribution={distribution({
          low_intensity_seconds: 600,
          moderate_intensity_seconds: 0,
          high_intensity_seconds: 0,
          low_intensity_pct: 100,
          moderate_intensity_pct: 0,
          high_intensity_pct: 0,
          unknown_hr_seconds: 40,
          hr_coverage_pct: 70,
          quality: "LOW",
          quality_flags: ["ESTIMATED_LT1", "INSUFFICIENT_HR_COVERAGE"],
        })}
      />,
    );
    expect(screen.getByText("100 %")).toBeInTheDocument();
    expect(screen.getAllByText("0 %")).toHaveLength(2);
    expect(screen.getAllByText("0 sek")).toHaveLength(2);
    expect(screen.getByText(/ikke lavintensiv trening/)).toBeInTheDocument();
    expect(screen.getByText(/Manglende puls er vist separat/)).toBeInTheDocument();
  });

  it("explains missing thresholds and missing heart rate", () => {
    const { rerender } = render(
      <ThreeZoneIntensityDistribution
        distribution={distribution({
          status: "INSUFFICIENT_DATA",
          low_intensity_seconds: null,
          valid_hr_seconds: null,
          quality_flags: ["MISSING_LT2", "MISSING_HISTORICAL_LT2"],
        })}
      />,
    );
    expect(screen.getByText(/historisk terskelpuls mangler/)).toBeInTheDocument();
    rerender(
      <ThreeZoneIntensityDistribution
        distribution={distribution({
          status: "INSUFFICIENT_DATA",
          low_intensity_seconds: null,
          valid_hr_seconds: null,
          quality_flags: ["MISSING_HR_TIMESERIES"],
        })}
      />,
    );
    expect(screen.getByText(/detaljerte pulsmålinger mangler/)).toBeInTheDocument();
  });

  it("renders on a narrow viewport", () => {
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
    render(<ThreeZoneIntensityDistribution distribution={distribution()} />);
    expect(screen.getByTestId("three-zone-intensity")).toBeInTheDocument();
    expect(screen.getByText("Lav intensitet")).toBeInTheDocument();
  });
});

describe("ThresholdTimeSection intensity integration", () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it("uses the existing threshold-time response and tolerates older payloads", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => payload(),
    });
    const { rerender } = render(<ThresholdTimeSection activityId="42" />);
    expect(await screen.findByRole("heading", { name: /Intensitetsfordeling/ })).toBeInTheDocument();
    expect(global.fetch).toHaveBeenCalledTimes(1);

    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => payload({ intensity_distribution: undefined }),
    });
    rerender(<ThresholdTimeSection activityId="43" />);
    expect(await screen.findByText("Historisk terskelpuls: 170 bpm")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: /Intensitetsfordeling/ })).not.toBeInTheDocument();
    });
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });
});
