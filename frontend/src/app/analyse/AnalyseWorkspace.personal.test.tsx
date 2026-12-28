import { render, screen } from "@testing-library/react";
import { AnalysisAreaPage } from "@/components/analysis/AnalysisAreaPage";

let pathname = "/analyse/form";
let search = "";
const qualityMounts: string[] = [];
const responseMounts: string[] = [];

jest.mock("next/navigation", () => ({
  usePathname: () => pathname,
  useRouter: () => ({ replace: jest.fn() }),
  useSearchParams: () => new URLSearchParams(search),
}));

jest.mock("@/components/analysis/AnalysisShell", () => ({
  useAnalysisUrlState: () => ({
    state: {
      tab: "utvikling",
      period: "90d",
      sport: "running",
      session: "all",
      metrics: [],
      metricsExplicit: false,
      outcome: "",
      preset: "",
      backtrace: "",
      week: "",
      from: "",
      to: "",
    },
    setParams: jest.fn(),
  }),
  AnalysisFiltersBar: () => null,
}));

jest.mock("@/components/adjustments/EnvironmentAdjustments", () => ({
  EnvironmentAdjustments: () => <div>Temperatur og terreng</div>,
}));
jest.mock("@/components/analysis/PersonalBaselines", () => ({
  __esModule: true,
  default: () => <div>Personlige normalverdier</div>,
}));
jest.mock("@/components/analysis/SegmentHrTrend", () => ({
  __esModule: true,
  default: () => <div>Puls ved samme løpsfart</div>,
}));
jest.mock("@/components/analysis/SegmentHrHistory", () => ({
  __esModule: true,
  default: () => <div>Puls historikk</div>,
}));
jest.mock("@/components/analysis/SegmentSpeedAtHr", () => ({
  __esModule: true,
  default: () => <div>Fart ved samme puls</div>,
}));
jest.mock("@/components/analysis/TrainingResponseOverview", () => ({
  __esModule: true,
  default: () => {
    responseMounts.push(pathname);
    return <div>Hva henger sammen med din løpsfremgang?</div>;
  },
}));
jest.mock("@/views/FormDevelopmentView", () => ({ __esModule: true, default: () => <div>Formutvikling</div> }));
jest.mock("@/views/Vo2MaxView", () => ({ __esModule: true, default: () => <div>VO2</div> }));
jest.mock("@/views/RunningEconomyView", () => ({ __esModule: true, default: () => <div>Økonomi</div> }));
jest.mock("@/views/RecordsView", () => ({ __esModule: true, default: () => <div>Rekorder</div> }));
jest.mock("@/views/TrainingStressView", () => ({ __esModule: true, default: () => <div>Stressmål</div> }));
jest.mock("@/views/StatisticsView", () => ({ __esModule: true, default: () => <div>Statistikk</div> }));
jest.mock("@/views/AdvancedRunningView", () => ({ __esModule: true, default: () => <div>Avansert</div> }));
jest.mock("@/views/TrainingStatusView", () => ({ __esModule: true, default: () => <div>Status</div> }));
jest.mock("@/views/HrvView", () => ({ __esModule: true, default: () => <div>HRV</div> }));
jest.mock("@/views/SleepView", () => ({ __esModule: true, default: () => <div>Søvn</div> }));
jest.mock("@/views/BodyBatteryView", () => ({ __esModule: true, default: () => <div>Body</div> }));
jest.mock("@/views/StressView", () => ({ __esModule: true, default: () => <div>Stress</div> }));
jest.mock("@/views/ReadinessView", () => ({ __esModule: true, default: () => <div>Dagsform</div> }));
jest.mock("@/views/FactorRelationshipsView", () => ({ __esModule: true, default: () => <div>Faktorer</div> }));
jest.mock("@/components/analysis/AnalyseWorkspacePanels", () => ({
  UtviklingPanel: () => <div>Utvikling</div>,
  SammenhengerPanel: () => <div>Sammenhenger</div>,
  HistorikkPanel: () => <div>Historikk</div>,
}));
jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useIntensityDistribution: () => ({ data: null, isLoading: false }),
  useHistoryPerformanceRecovery: () => ({ data: null, isLoading: false }),
}));

beforeEach(() => {
  qualityMounts.length = 0;
  responseMounts.length = 0;
  pathname = "/analyse/form";
  search = "";
});

it("henter ikke treningsrespons på formoversikten", async () => {
  render(<AnalysisAreaPage areaId="form" />);
  expect(await screen.findByText("Personlige normalverdier")).toBeInTheDocument();
  expect(responseMounts).toEqual([]);
  expect(screen.queryByText("Hva henger sammen med din løpsfremgang?")).not.toBeInTheDocument();
});

it("åpner fart ved puls uten å montere treningsrespons", async () => {
  search = "visning=fart-puls";
  render(<AnalysisAreaPage areaId="form" />);
  expect(await screen.findByText("Fart ved samme puls")).toBeInTheDocument();
  expect(responseMounts).toEqual([]);
});

it("monterer treningsrespons først i sammenhenger-fordypningen", async () => {
  pathname = "/analyse/sammenhenger";
  const { rerender } = render(<AnalysisAreaPage areaId="sammenhenger" />);
  expect(screen.getAllByText("Sammenhenger").length).toBeGreaterThan(0);
  expect(responseMounts).toEqual([]);

  search = "visning=treningsrespons";
  rerender(<AnalysisAreaPage areaId="sammenhenger" />);
  expect(await screen.findByText("Hva henger sammen med din løpsfremgang?")).toBeInTheDocument();
  expect(responseMounts.length).toBeGreaterThan(0);
});
