import { render, screen } from "@testing-library/react";
import { AnalysisAreaPage } from "./AnalysisAreaPage";

let search = "";

jest.mock("next/navigation", () => ({
  usePathname: () => "/analyse/form",
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  useSearchParams: () => new URLSearchParams(search),
}));

jest.mock("next/dynamic", () => () => {
  const Dummy = ({ children }: { children?: React.ReactNode }) => <div>Lastet visning{children}</div>;
  return Dummy;
});

jest.mock("@/components/analysis/AnalyseWorkspacePanels", () => ({
  UtviklingPanel: () => <div>Utviklingspanel</div>,
  SammenhengerPanel: () => <div>Sammenhengspanel</div>,
  HistorikkPanel: () => <div>Historikkpanel</div>,
}));

jest.mock("@/components/analysis/AnalysisShell", () => ({
  AnalysisFiltersBar: () => <div>Filter</div>,
  useAnalysisUrlState: () => ({ state: { period: "90d", metrics: [], metricsExplicit: false, from: "", to: "" }, setParams: jest.fn() }),
}));

const intensity = jest.fn((..._args: unknown[]) => ({ data: null, isLoading: false, isError: false }));

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useIntensityDistribution: (...args: unknown[]) => intensity(...args),
  useHistoryPerformanceRecovery: () => ({ data: null, isLoading: false, isError: false }),
}));

describe("analyseområder", () => {
  beforeEach(() => {
    search = "";
    intensity.mockClear();
  });

  it("viser formoversikt uten å åpne tunge fordypninger", () => {
    render(<AnalysisAreaPage areaId="form" />);
    expect(screen.getByRole("heading", { name: "Blir jeg bedre?" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Form" })).toHaveAttribute("aria-current", "page");
    expect(screen.getAllByText("Fart ved gitt puls").length).toBeGreaterThan(0);
    expect(screen.getByText("Lastet visning")).toBeInTheDocument();
  });

  it("åpner valgt visning og faller tilbake ved ugyldig parameter", () => {
    search = "visning=vo2max";
    const { rerender } = render(<AnalysisAreaPage areaId="form" />);
    expect(screen.getAllByText("Lastet visning").length).toBeGreaterThan(0);

    search = "visning=ukjent";
    rerender(<AnalysisAreaPage areaId="form" />);
    expect(screen.getByRole("link", { name: "Oversikt" })).toHaveAttribute("aria-current", "page");
  });

  it("starter ikke intensitetsfordeling på belastningsoversikten", () => {
    render(<AnalysisAreaPage areaId="belastning" />);
    expect(intensity).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Belastning" })).toHaveAttribute("aria-current", "page");
  });

  it("starter intensitetsfordeling når den visningen åpnes", () => {
    search = "visning=intensitet&period=6m";
    render(<AnalysisAreaPage areaId="belastning" />);
    expect(intensity).toHaveBeenCalledWith("90d", true, undefined);
    expect(screen.getByRole("link", { name: "Intensitetsfordeling" })).toHaveAttribute("aria-current", "page");
  });
});

