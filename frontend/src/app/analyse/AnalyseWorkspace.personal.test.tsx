import { render, screen } from "@testing-library/react";
import AnalyseWorkspace from "./AnalyseWorkspace";

const tabState = { tab: "utvikling" };
const qualityMounts: string[] = [];
const responseMounts: string[] = [];

jest.mock("next/navigation", () => ({
  usePathname: () => "/analyse",
  useRouter: () => ({ replace: jest.fn() }),
  useSearchParams: () => new URLSearchParams(`tab=${tabState.tab}`),
}));

jest.mock("@/components/analysis/AnalysisShell", () => ({
  useAnalysisUrlState: () => ({
    state: {
      tab: tabState.tab,
      period: "90d",
      sport: "running",
      session: "all",
      metrics: [],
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
  AnalysisTabs: () => null,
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
    responseMounts.push(tabState.tab);
    return <div>Hva henger sammen med din løpsfremgang?</div>;
  },
}));
jest.mock("@/components/analysis/SessionClassificationQuality", () => ({
  __esModule: true,
  default: () => {
    qualityMounts.push(tabState.tab);
    return <div>Hvor godt kjenner appen treningen din?</div>;
  },
}));
jest.mock("@/components/analysis/GoalHistory", () => ({
  __esModule: true,
  default: () => <div>Målhistorikk</div>,
}));
jest.mock("@/components/analysis/AdviceHistory", () => ({
  __esModule: true,
  default: () => <div>Rådshistorikk</div>,
}));
jest.mock("@/components/analysis/CoachingEvidencePanel", () => ({
  CoachingEvidencePanel: () => null,
}));
jest.mock("@/components/analysis/AnalysisPresets", () => ({ AnalysisPresets: () => null }));
jest.mock("@/components/analysis/SavedAnalysisViews", () => ({ SavedAnalysisViews: () => null }));
jest.mock("@/components/analysis/BestPeriodBacktracePanel", () => ({ BestPeriodBacktracePanel: () => null }));
jest.mock("@/components/analysis/DevelopmentTimeline", () => ({ DevelopmentTimeline: () => null }));
jest.mock("@/components/analysis/DurationCurvePanel", () => ({
  DurationCurvePanel: () => null,
  IntensityDistributionPanel: () => null,
}));
jest.mock("@/components/analysis/HistoryTimeline", () => ({ HistoryTimeline: () => null }));
jest.mock("@/components/analysis/HistoryAnnotationsPanel", () => ({ HistoryAnnotationsPanel: () => null }));
jest.mock("@/components/analysis/PerformanceRecoveryHistoryPanel", () => ({
  PerformanceRecoveryHistoryPanel: () => null,
}));
jest.mock("@/components/analysis/YoYComparisonPanel", () => ({ YoYComparisonPanel: () => null }));
jest.mock("@/components/analysis/WeekExplorer", () => ({ WeekExplorer: () => null }));
jest.mock("@/components/analysis/MetricPicker", () => ({ MetricPicker: () => null }));
jest.mock("@/components/analysis/PeriodComparison", () => ({ PeriodComparison: () => null }));
jest.mock("@/components/analysis/PeriodInspector", () => ({ PeriodInspector: () => null }));
jest.mock("@/components/analysis/RelationshipCard", () => ({ RelationshipCard: () => null }));
jest.mock("@/components/analysis/RelationshipMatrixView", () => ({ RelationshipMatrixView: () => null }));
jest.mock("@/components/analysis/TrainingResponsePanel", () => ({ TrainingResponsePanel: () => null }));
jest.mock("@/components/analysis/TrendSummaryCard", () => ({ TrendSummaryCard: () => null }));

jest.mock("@/hooks/useAnalysisWorkspace", () => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false });
  return {
    useAnalysisCatalog: () => ({ data: { metrics: [] }, isLoading: false, isError: false }),
    useDevelopment: stub,
    useTimeseries: stub,
    useRelationships: stub,
    useRelationshipMatrix: stub,
    useTrainingResponse: stub,
    useIntensityDistribution: stub,
    useDurationCurveHistory: stub,
    useBestPeriodBacktrace: stub,
    useHistory: stub,
    usePeriodComparison: stub,
    useWeekExplorer: stub,
    useHighlights: stub,
    useHistoryYoy: stub,
    useHistoryPerformanceRecovery: stub,
    useHistoryAnnotations: stub,
  };
});

beforeEach(() => {
  qualityMounts.length = 0;
  responseMounts.length = 0;
  tabState.tab = "utvikling";
});

it("henter ikke klassifiseringskvalitet på andre analysefaner", () => {
  const { rerender } = render(<AnalyseWorkspace />);
  expect(screen.queryByText("Hvor godt kjenner appen treningen din?")).not.toBeInTheDocument();
  expect(qualityMounts).toEqual([]);
  expect(responseMounts).toEqual([]);

  tabState.tab = "sammenhenger";
  rerender(<AnalyseWorkspace />);
  expect(qualityMounts).toEqual([]);
  expect(responseMounts).toEqual([]);

  tabState.tab = "historikk";
  rerender(<AnalyseWorkspace />);
  expect(qualityMounts).toEqual([]);
  expect(responseMounts).toEqual([]);

  tabState.tab = "coaching";
  rerender(<AnalyseWorkspace />);
  expect(qualityMounts).toEqual([]);
  expect(responseMounts).toEqual([]);
});

it("viser treningsrespons etter fart ved samme puls og før klassifiseringskvalitet", async () => {
  tabState.tab = "personlig";
  render(<AnalyseWorkspace />);
  const speed = await screen.findByText("Fart ved samme puls");
  const response = await screen.findByText("Hva henger sammen med din løpsfremgang?");
  const quality = await screen.findByText("Hvor godt kjenner appen treningen din?");
  const goals = await screen.findByText("Målhistorikk");
  expect(speed.compareDocumentPosition(response) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(response.compareDocumentPosition(quality) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(quality.compareDocumentPosition(goals) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(qualityMounts).toEqual(["personlig"]);
  expect(responseMounts).toEqual(["personlig"]);
});
