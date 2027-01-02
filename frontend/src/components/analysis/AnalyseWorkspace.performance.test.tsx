import { render, screen } from "@testing-library/react";
import { AnalyseHub } from "@/components/analysis/AnalyseHub";
import { AnalysisAreaPage } from "@/components/analysis/AnalysisAreaPage";

const development = jest.fn((..._args: unknown[]) => ({ data: { domains: [] }, isLoading: false, isError: false, isFetching: false, refetch: jest.fn() }));
const comparison = jest.fn((..._args: unknown[]) => ({ data: null, isLoading: false }));
const intensity = jest.fn((..._args: unknown[]) => ({ data: null }));
const duration = jest.fn((..._args: unknown[]) => ({ data: null }));
const backtrace = jest.fn((..._args: unknown[]) => ({ data: null }));
let search = "";

jest.mock("next/dynamic", () => () => {
  const Dummy = () => <div>Dynamisk panel</div>;
  return Dummy;
});

jest.mock("next/navigation", () => ({
  usePathname: () => "/analyse/form",
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  useSearchParams: () => new URLSearchParams(search),
}));

jest.mock("@/components/analysis/AnalysisShell", () => ({
  AnalysisFiltersBar: () => <div>Filter</div>,
  useAnalysisUrlState: () => ({
    state: { tab: "utvikling", period: "90d", metrics: ["fitness.ctl"], metricsExplicit: true, from: null, to: null, backtrace: "fitness.ctl", week: null, outcome: "fitness.ctl" },
    setParams: jest.fn(),
  }),
}));

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useAnalysisCatalog: () => ({ data: { metrics: [] } }),
  useTimeseries: () => ({ data: null, isError: false, refetch: jest.fn() }),
  useDevelopment: (...args: unknown[]) => development(...args),
  usePeriodComparison: (...args: unknown[]) => comparison(...args),
  useIntensityDistribution: (...args: unknown[]) => intensity(...args),
  useDurationCurveHistory: (...args: unknown[]) => duration(...args),
  useBestPeriodBacktrace: (...args: unknown[]) => backtrace(...args),
  useRelationships: () => ({ data: null, isLoading: false, isError: false, refetch: jest.fn() }),
  useRelationshipMatrix: () => ({ data: null, isLoading: false }),
  useTrainingResponse: () => ({ data: null, isLoading: false }),
  useHistory: () => ({ data: null, isLoading: false, isError: false, refetch: jest.fn() }),
  useWeekExplorer: () => ({ data: null, isLoading: false }),
  useHistoryYoy: () => ({ data: null, isLoading: false }),
  useHistoryPerformanceRecovery: () => ({ data: null, isLoading: false }),
  useHistoryAnnotations: () => ({ data: null, isLoading: false }),
}));

describe("Analyse ytelse", () => {
  beforeEach(() => {
    search = "";
    development.mockClear();
    comparison.mockClear();
    intensity.mockClear();
    duration.mockClear();
    backtrace.mockClear();
  });

  it("viser forståelig ingress uten MCP-katalogtekst", () => {
    render(<AnalyseHub />);
    expect(screen.getByText(/Velg spørsmålet du vil undersøke/)).toBeInTheDocument();
    expect(screen.queryByText(/MCP-katalogen/)).not.toBeInTheDocument();
    expect(screen.getByText("Blir jeg bedre?")).toBeInTheDocument();
  });

  it("starter ikke avanserte kall før panelene åpnes", () => {
    search = "visning=utvikling";
    render(<AnalysisAreaPage areaId="form" />);
    expect(comparison).toHaveBeenCalledWith(expect.anything(), false, undefined);
    expect(intensity).toHaveBeenCalledWith(expect.anything(), false, undefined);
    expect(duration).toHaveBeenCalledWith(expect.anything(), false, undefined);
    expect(backtrace.mock.calls[0]?.[2]).toBe(false);
  });
});
