import React from "react";
import { render, screen } from "@testing-library/react";
import IntensityDistributionResponseView, {
  INSUFFICIENT_INTENSITY_TEXT,
  LT1_LIMITATION,
} from "./IntensityDistributionResponse";
import ThresholdTimeDoseResponse from "./ThresholdTimeDoseResponse";
import type { IntensityDistributionResponse, ThresholdTimeResponsePayload } from "@/types/analysis";

function response(overrides: Partial<IntensityDistributionResponse> = {}): IntensityDistributionResponse {
  return {
    status: "VALID",
    valid_block_count: 8,
    excluded_block_count: 2,
    exclusion_counts: {},
    median_low_intensity_pct: 62.4,
    median_moderate_intensity_pct: 28.1,
    median_high_intensity_pct: 8.2,
    correlation: {
      status: "VALID",
      spearman_rho: 0.42,
      quality_reasons: [],
      leave_one_out_min_rho: 0.31,
      leave_one_out_max_rho: 0.5,
      direction_stable: true,
    },
    quality_reasons: ["ESTIMATED_LT1"],
    limitations: "Deskriptiv",
    ...overrides,
  };
}

it("viser medianer, gyldige perioder, samvariasjon og stabilitet", () => {
  render(<IntensityDistributionResponseView response={response()} />);
  expect(screen.getByRole("heading", { name: "Intensitetsfordeling og løpsfremgang" })).toBeInTheDocument();
  expect(screen.getByText("62,4 %")).toBeInTheDocument();
  expect(screen.getByText("28,1 %")).toBeInTheDocument();
  expect(screen.getByText("8,2 %")).toBeInTheDocument();
  expect(screen.getByText("8")).toBeInTheDocument();
  expect(screen.getByText(/historisk samvariasjon og dokumenterer ikke/)).toBeInTheDocument();
  expect(screen.getByText(/Retningen i sammenhengen var den samme/)).toBeInTheDocument();
  expect(screen.getByText(LT1_LIMITATION)).toBeInTheDocument();
  expect(screen.getByText(/summerer ikke nødvendigvis til 100 %/)).toBeInTheDocument();
});

it("viser utilstrekkelig grunnlag uten å tolke manglende svar som null", () => {
  render(
    <IntensityDistributionResponseView
      response={response({
        status: "INSUFFICIENT_DATA",
        valid_block_count: 3,
        median_low_intensity_pct: null,
        median_moderate_intensity_pct: null,
        median_high_intensity_pct: null,
        correlation: {
          status: "INSUFFICIENT_DATA",
          spearman_rho: null,
          quality_reasons: ["INSUFFICIENT_BLOCKS"],
          leave_one_out_min_rho: null,
          leave_one_out_max_rho: null,
          direction_stable: null,
        },
      })}
    />,
  );
  expect(screen.getByText(new RegExp(INSUFFICIENT_INTENSITY_TEXT))).toBeInTheDocument();
  expect(screen.getAllByText("—")).toHaveLength(3);
  expect(screen.getByText(LT1_LIMITATION)).toBeInTheDocument();
});

it("tåler eldre API-respons uten intensitetsfordeling", () => {
  const older = {
    dose_response: { status: "INSUFFICIENT_DATA", groups: [], group_count_with_data: 0, limitations: "Beskrivende" },
  } as unknown as ThresholdTimeResponsePayload;
  render(<ThresholdTimeDoseResponse payload={older} />);
  expect(screen.getByText("Intensitetsfordelingen er ikke tilgjengelig i denne analyseresponsen.")).toBeInTheDocument();
  expect(screen.getByText(LT1_LIMITATION)).toBeInTheDocument();
});
