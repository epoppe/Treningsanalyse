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
    getDataRepairSummary: jest.fn().mockResolvedValue({
      last_checked_at: "2026-12-25T10:00:00",
      coverage: {
        coverage_pct: 80,
        missing_values: 2,
        missing_raw: 2,
        missing_calculations: 0,
        outdated_calculations: 0,
        repairable: 1,
        unavailable_values: 1,
        metrics: [],
      },
    }),
    getDataRepairHistory: jest.fn().mockResolvedValue({ items: [] }),
    previewDataRepair: jest.fn(),
    startDataRepair: jest.fn(),
    getDataRepairStatus: jest.fn(),
    cancelDataRepair: jest.fn(),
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
  expect(await screen.findByText("Oppdater og reparer data")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Reparer automatisk" })).toBeInTheDocument();
});

test("viser delvis fullføring uten å kalle reparasjonen ferdig", async () => {
  const { api } = jest.requireMock("@/utils/api") as { api: { getDataRepairStatus: jest.Mock; startDataRepair: jest.Mock } };
  api.startDataRepair.mockResolvedValue({ job_id: "job-1" });
  api.getDataRepairStatus.mockResolvedValue({
    status: "stopped",
    outcome: "PARTIAL_SUCCESS",
    progress: { phase: "validate", locally_recovered: 3, actual_garmin_requests: 0, remaining_missing: 2 },
    result: { coverage_before: 80, coverage_after: 88 },
  });
  renderWorkspace();
  const button = await screen.findByRole("button", { name: "Reparer automatisk" });
  button.click();
  expect(await screen.findByText("Jobbstatus: stopped · PARTIAL_SUCCESS")).toBeInTheDocument();
});
