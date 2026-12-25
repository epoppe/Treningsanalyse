import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { DataQualityWorkspace } from "./DataQualityWorkspace";

jest.mock("@/utils/api", () => ({
  api: {
    getDataQualityOverview: jest.fn().mockResolvedValue({
      activity_count: 3,
      running_count: 2,
      activity_days: 2,
      deviation_count: 1,
      readiness_counts: { ready: 1, limited: 2 },
      updated_at: "2026-12-25T10:00:00",
      metrics: [
        {
          metric_id: "gps",
          label: "GPS",
          dataset: "activities",
          available_count: 2,
          eligible_count: 2,
          coverage_pct: 100,
          validity_pct: 100,
          quality_status: "AVAILABLE_VALID",
        },
      ],
      devices: [],
    }),
    getDataQualityReadiness: jest.fn().mockResolvedValue({ analyses: [] }),
    getGarminCoverage: jest.fn(),
    getDataQualityActivity: jest.fn().mockResolvedValue({ series_available: false }),
  },
}));

jest.mock("@/components/GarminCoveragePanel", () => ({
  __esModule: true,
  default: () => <div>Garmin-dekning</div>,
}));

function renderWorkspace() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DataQualityWorkspace />
    </QueryClientProvider>,
  );
}

test("viser separate dekningsdimensjoner uten samlet kvalitetstall", async () => {
  renderWorkspace();
  expect(await screen.findByText("Analyserte aktiviteter")).toBeInTheDocument();
  expect(screen.getByText("Dekning og gyldighet vises separat.", { exact: false })).toBeInTheDocument();
  expect(screen.getByText("2 av 2")).toBeInTheDocument();
});
