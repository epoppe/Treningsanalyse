import { fireEvent, render, screen } from "@testing-library/react";
import { RecommendationHistoryPanel } from "@/components/cockpit/RecommendationHistoryPanel";

const mockUseRecommendationHistory = jest.fn();

jest.mock("@/hooks/useDashboard", () => ({
  useRecommendationHistory: (...args: unknown[]) => mockUseRecommendationHistory(...args),
}));

jest.mock("next/link", () => {
  function MockLink({ children, href }: { children: React.ReactNode; href: string }) {
    return <a href={href}>{children}</a>;
  }
  MockLink.displayName = "MockLink";
  return MockLink;
});

describe("RecommendationHistoryPanel", () => {
  beforeEach(() => {
    mockUseRecommendationHistory.mockReturnValue({
      data: {
        items: [
          {
            id: 1,
            as_of_date: "2026-08-22",
            recommended: "threshold",
            actual_type: "threshold",
            activity_id: "99",
            execution_status: "followed",
            execution_quality: 0.9,
          },
        ],
        count: 1,
        disclaimer: "Observational only",
      },
      isLoading: false,
    });
  });

  it("renders richer columns and filters", () => {
    render(<RecommendationHistoryPanel />);
    expect(screen.getByText("Anbefalingshistorikk")).toBeInTheDocument();
    expect(screen.getByText("Anbefalt")).toBeInTheDocument();
    expect(screen.getByText("Faktisk")).toBeInTheDocument();
    expect(screen.getByText("Gjennomføring")).toBeInTheDocument();
    expect(screen.getAllByText("Fulgt").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("90%")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Justert" }));
    expect(mockUseRecommendationHistory).toHaveBeenCalledWith(40, "modified");
  });

  it("labels a pending recommendation as waiting, not skipped", () => {
    mockUseRecommendationHistory.mockReturnValue({
      data: {
        items: [
          {
            id: 2,
            as_of_date: "2026-09-25",
            recommended: "easy_run",
            execution_status: "pending",
            observation_status: "pending",
          },
        ],
        count: 1,
        disclaimer: "pending means the window is still open",
      },
      isLoading: false,
    });
    render(<RecommendationHistoryPanel />);
    expect(screen.getByRole("button", { name: "Venter" })).toBeInTheDocument();
    const row = screen.getByText("2026-09-25").closest("tr");
    expect(row).toHaveTextContent("Venter");
    expect(row).not.toHaveTextContent("Hoppet over");
  });

  it("shows an unknown activity type in Norwegian", () => {
    mockUseRecommendationHistory.mockReturnValue({
      data: {
        items: [
          {
            id: 3,
            as_of_date: "2026-12-25",
            recommended: "easy_run",
            actual_type: "unknown",
            activity_id: "99",
            execution_status: "replaced",
          },
        ],
        count: 1,
      },
      isLoading: false,
    });
    render(<RecommendationHistoryPanel />);
    expect(screen.getByRole("link", { name: "Ukjent" })).toBeInTheDocument();
    expect(screen.queryByText("unknown")).not.toBeInTheDocument();
  });
});
