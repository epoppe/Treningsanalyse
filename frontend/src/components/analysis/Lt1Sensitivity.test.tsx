import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import Lt1Sensitivity, {
  DIRECTION_REVERSAL_TEXT,
  INSUFFICIENT_LT1_TEXT,
  LT1_SCENARIO_LIMITATION,
  LT1_SENSITIVITY_HEADING,
  SENSITIVE_PATTERN_TEXT,
} from "./Lt1Sensitivity";
import IntensityPatternComparison from "./IntensityPatternComparison";
import ThresholdTimeDoseResponse from "./ThresholdTimeDoseResponse";
import type { Lt1SensitivityResponse, ThresholdTimeResponsePayload } from "@/types/analysis";

function sensitivity(overrides: Partial<Lt1SensitivityResponse> = {}): Lt1SensitivityResponse {
  return {
    status: "STABLE",
    scenarios: [
      { scenario: "LOWER_LT1", lt1_shift_bpm: -3, median_low_intensity_pct: 71, polarized_block_count: 4, pyramidal_block_count: 6, valid_block_count: 10 },
      { scenario: "BASELINE", lt1_shift_bpm: 0, median_low_intensity_pct: 76, polarized_block_count: 5, pyramidal_block_count: 5, valid_block_count: 10 },
      { scenario: "HIGHER_LT1", lt1_shift_bpm: 3, median_low_intensity_pct: 81, polarized_block_count: 7, pyramidal_block_count: 3, valid_block_count: 10 },
    ],
    comparable_block_count: 10,
    excluded_block_count: 1,
    exclusion_counts: {},
    intensity_share_sensitivity: {
      median_low_intensity_pct_lower: 71,
      median_low_intensity_pct_baseline: 76,
      median_low_intensity_pct_higher: 81,
      median_low_intensity_range_pp: 10,
      maximum_low_intensity_range_pp: 12,
    },
    pattern_stability: {
      unchanged_pattern_count: 9,
      changed_pattern_count: 1,
      pattern_stability_pct: 90,
      pattern_transition_counts: {},
      status: "STABLE",
    },
    comparison_sensitivity: {
      comparison_available_all_scenarios: true,
      baseline_difference_pp: 0.8,
      lower_lt1_difference_pp: 0.4,
      higher_lt1_difference_pp: 0.2,
      direction_consistent: true,
      direction_reversal: false,
    },
    quality_reasons: [],
    limitations: "Diagnostisk",
    parameters: { lt1_shift_bpm: 3, heuristic: true },
    ...overrides,
  };
}

function openSection() {
  fireEvent.click(screen.getByText(LT1_SENSITIVITY_HEADING));
}

it("viser tabell og stabil oppsummering", () => {
  render(<Lt1Sensitivity response={sensitivity()} />);
  openSection();
  expect(screen.getByText("LT1 −3 bpm")).toBeInTheDocument();
  expect(screen.getByText("Estimert LT1")).toBeInTheDocument();
  expect(screen.getByText("LT1 +3 bpm")).toBeInTheDocument();
  expect(screen.getByText("71 %")).toBeInTheDocument();
  expect(screen.getByText(/Treningsmønsteret var uendret i 9 av 10 perioder/)).toBeInTheDocument();
  expect(screen.getByText(new RegExp(LT1_SCENARIO_LIMITATION))).toBeInTheDocument();
});

it("viser følsom klassifisering og retningsendring", () => {
  render(
    <Lt1Sensitivity
      response={sensitivity({
        status: "SENSITIVE",
        comparison_sensitivity: {
          comparison_available_all_scenarios: true,
          baseline_difference_pp: 0.8,
          lower_lt1_difference_pp: -0.3,
          higher_lt1_difference_pp: 0.2,
          direction_consistent: false,
          direction_reversal: true,
        },
      })}
    />,
  );
  openSection();
  expect(screen.getByText(SENSITIVE_PATTERN_TEXT)).toBeInTheDocument();
  expect(screen.getByText(DIRECTION_REVERSAL_TEXT)).toBeInTheDocument();
});

it("viser utilstrekkelig grunnlag", () => {
  render(
    <Lt1Sensitivity
      response={sensitivity({
        status: "INSUFFICIENT_DATA",
        comparable_block_count: 7,
      })}
    />,
  );
  openSection();
  expect(screen.getByText(INSUFFICIENT_LT1_TEXT)).toBeInTheDocument();
});

it("tåler manglende sensitivitetsdata", () => {
  render(<IntensityPatternComparison response={null} sensitivity={null} />);
  openSection();
  expect(screen.getByText("Sensitivitetsanalysen er ikke tilgjengelig i denne analyseresponsen.")).toBeInTheDocument();

  const older = {
    dose_response: { status: "INSUFFICIENT_DATA", groups: [], group_count_with_data: 0, limitations: "Beskrivende" },
  } as unknown as ThresholdTimeResponsePayload;
  render(<ThresholdTimeDoseResponse payload={older} />);
  expect(screen.getAllByText(LT1_SENSITIVITY_HEADING).length).toBeGreaterThan(0);
});
