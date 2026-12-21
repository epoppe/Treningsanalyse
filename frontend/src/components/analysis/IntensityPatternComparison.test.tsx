import React from "react";
import { render, screen } from "@testing-library/react";
import IntensityPatternComparison, {
  INSUFFICIENT_PATTERN_TEXT,
  PATTERN_HEADING,
} from "./IntensityPatternComparison";
import ThresholdTimeDoseResponse from "./ThresholdTimeDoseResponse";
import type { IntensityPatternResponse, ThresholdTimeResponsePayload } from "@/types/analysis";

function group(pattern: string, count: number, speed: number | null, minutes: number | null) {
  return {
    pattern,
    block_count: count,
    median_low_intensity_pct: 80,
    median_moderate_intensity_pct: 10,
    median_high_intensity_pct: 10,
    median_speed_change_pct: speed,
    q1_speed_change_pct: null,
    q3_speed_change_pct: null,
    median_running_minutes_per_week: minutes,
    data_quality: "LIMITED",
  };
}

function response(overrides: Partial<IntensityPatternResponse> = {}): IntensityPatternResponse {
  return {
    status: "VALID",
    valid_block_count: 8,
    excluded_block_count: 1,
    groups: [
      group("POLARIZED_LIKE", 4, 1.8, 180),
      group("PYRAMIDAL_LIKE", 4, 1.0, 170),
    ],
    primary_comparison: {
      status: "VALID",
      polarized_block_count: 4,
      pyramidal_block_count: 4,
      minimum_valid_blocks: 8,
      minimum_blocks_per_pattern: 4,
      median_difference_percentage_points: 0.8,
      quality_reasons: [],
    },
    quality_reasons: [],
    limitations: "Deskriptiv",
    classification_parameters: {},
    ...overrides,
  };
}

it("viser sammenligning uten å rangere et mønster som optimalt", () => {
  render(<IntensityPatternComparison response={response()} />);
  expect(screen.getByRole("heading", { name: PATTERN_HEADING })).toBeInTheDocument();
  expect(screen.getByText("Polarisert mønster")).toBeInTheDocument();
  expect(screen.getByText("Pyramidalt mønster")).toBeInTheDocument();
  expect(screen.getByText(/0,8 prosentpoeng større median fartsfremgang/)).toBeInTheDocument();
  expect(screen.getByText(/dokumenterer ikke årsakssammenheng/)).toBeInTheDocument();
  expect(screen.queryByText(/optimal/i)).not.toBeInTheDocument();
});

it("viser utilstrekkelig grunnlag med faktisk antall og minimumskrav", () => {
  render(
    <IntensityPatternComparison
      response={response({
        status: "INSUFFICIENT_DATA",
        groups: [group("POLARIZED_LIKE", 3, 1.2, 160), group("PYRAMIDAL_LIKE", 5, 0.4, 150)],
        primary_comparison: {
          status: "INSUFFICIENT_DATA",
          polarized_block_count: 3,
          pyramidal_block_count: 5,
          minimum_valid_blocks: 8,
          minimum_blocks_per_pattern: 4,
          median_difference_percentage_points: null,
          quality_reasons: ["INSUFFICIENT_POLARIZED_BLOCKS"],
        },
        quality_reasons: ["INSUFFICIENT_POLARIZED_BLOCKS"],
      })}
    />,
  );
  expect(screen.getByText(INSUFFICIENT_PATTERN_TEXT)).toBeInTheDocument();
  expect(screen.getByText(/Polarisert mønster: 3 perioder/)).toBeInTheDocument();
  expect(screen.getByText(/minst 4 perioder i hver av de to mønstrene/)).toBeInTheDocument();
});

it("tåler eldre API-respons uten intensitetsmønster", () => {
  const older = {
    dose_response: { status: "INSUFFICIENT_DATA", groups: [], group_count_with_data: 0, limitations: "Beskrivende" },
  } as unknown as ThresholdTimeResponsePayload;
  render(<ThresholdTimeDoseResponse payload={older} />);
  expect(screen.getByText("Sammenligningen av treningsfordelinger er ikke tilgjengelig i denne analyseresponsen.")).toBeInTheDocument();
});
