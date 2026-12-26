import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import TodayCockpitPage from "./page";

jest.mock("next/link", () => ({
  __esModule: true,
  default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>,
}));

const latest = {
  activityId: "1",
  activityName: "Morgenløp",
  activityType: { typeKey: "running" },
  startTimeLocal: "2026-12-25T07:00:00",
  distance: 10000,
  duration: 3000,
  averageHR: 148,
};

jest.mock("@/hooks/useActivityQueries", () => ({
  useLatestActivity: () => ({ data: latest, isLoading: false, isError: false, refetch: jest.fn() }),
}));

jest.mock("@/hooks/useTodayDashboard", () => ({
  useTodayDashboard: () => ({
    data: { as_of: "2026-12-25", coaching_status: "REFRESHING" },
    isLoading: false,
    isError: false,
    refetch: jest.fn(),
  }),
  useTodayWeek: () => ({
    data: { week_objective: "Rolig uke", sessions: [{ day_offset: 0, type: "easy_run", duration_min: 40 }] },
    isLoading: false,
    isError: false,
    refetch: jest.fn(),
  }),
  useTodayDataQuality: () => ({
    data: { latest_sync: { status: "ok" }, derived: { status: "fresh" }, activity: { unverified_dates: [] }, calculations: [] },
    isLoading: false,
    isError: false,
    refetch: jest.fn(),
  }),
}));

jest.mock("@/hooks/useDashboard", () => ({
  useWhatChanged: () => ({ data: null }),
}));

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useHighlights: () => ({ data: null }),
}));

jest.mock("@/components/cockpit/CockpitSyncProvider", () => ({
  useCockpitSync: () => ({ lastWhatChanged: null, postSyncSummary: null }),
}));

jest.mock("@/components/records/RecentAchievements", () => ({
  RecentAchievements: () => <div>Nye prestasjoner</div>,
}));

jest.mock("@/components/cockpit/DataQualityCard", () => ({
  DataQualityCard: () => <div>Datakvalitet</div>,
}));

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TodayCockpitPage />
    </QueryClientProvider>,
  );
}

describe("I dag uten coachingblokkering", () => {
  it("viser siste aktivitet mens coaching venter", () => {
    renderPage();
    expect(screen.getByText("Siste aktivitet")).toBeInTheDocument();
    expect(screen.getByText(/Morgenløp/)).toBeInTheDocument();
  });

  it("viser ukeplan mens coaching venter", () => {
    renderPage();
    expect(screen.getByText("Ukeplan")).toBeInTheDocument();
    expect(screen.getByText("Rolig uke")).toBeInTheDocument();
  });

  it("viser norsk ventetekst for anbefaling", () => {
    renderPage();
    expect(screen.getAllByText(/Treningsanbefalingen oppdateres/).length).toBeGreaterThan(0);
  });

  it("lar navigasjon og datakvalitet være tilgjengelig under coaching", () => {
    renderPage();
    expect(screen.getByText("Åpne analyse")).toBeInTheDocument();
    expect(screen.getByText("Se aktiviteter")).toBeInTheDocument();
  });
});
