import { render, screen } from "@testing-library/react";
import PersonalBaselines from "./PersonalBaselines";

const baselineQuery = {
  isLoading: false,
  isError: false,
  refetch: jest.fn(),
  data: {
    baseline_ends: "2026-06-19",
    metrics: {
      hr_at_standardized_speed: { n: 8, median: 148, mad: 3, p25: 145, p75: 151 },
    },
    comparable_hr_at_speed: {
      pair_count: 8,
      quality: "MODERATE" as const,
      median_hr_previous: 148,
      median_hr_recent: 144,
      median_speed_previous_kmh: 10.5,
      median_speed_recent_kmh: 10.5,
      comparable_speed_kmh: 10.5,
      comparable_pace_min_per_km: "5:43",
      median_hr_delta: -4,
      conclude: true,
      explanation: "Pulsen er lavere ved sammenlignbar løpsfart. Dette er forenlig med forbedret aerob effektivitet.",
    },
  },
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  usePersonalBaselines: () => baselineQuery,
}));

it("viser puls ved sammenlignbar løpsfart uten å påstå målt løpsøkonomi", () => {
  render(<PersonalBaselines />);
  expect(screen.getByText("Puls ved sammenlignbar løpsfart")).toBeInTheDocument();
  expect(screen.getByText("−4 bpm")).toBeInTheDocument();
  expect(screen.getByText("Tidligere periode: 148 bpm")).toBeInTheDocument();
  expect(screen.getByText("Siste periode: 144 bpm")).toBeInTheDocument();
  expect(screen.getByText("Sammenlignbar fart: 10,5 km/t (5:43 min/km)")).toBeInTheDocument();
  expect(screen.getByText("8 sammenlignbare øktpar")).toBeInTheDocument();
  expect(screen.getByText("Moderat datagrunnlag")).toBeInTheDocument();
  expect(screen.getByText(/forenlig med forbedret aerob effektivitet/)).toBeInTheDocument();
  expect(screen.queryByText(/VO2max|løpsøkonomi målt/i)).not.toBeInTheDocument();
});
