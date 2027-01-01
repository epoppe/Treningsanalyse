import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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

const todayState = {
  data: { as_of: "2026-12-25", coaching_status: "REFRESHING" } as Record<string, unknown>,
};

jest.mock("@/dashboard/todayApi", () => ({
  todayApi: { retry: jest.fn().mockResolvedValue({}), saveCheck: jest.fn().mockResolvedValue({}) },
}));

jest.mock("@/hooks/useTodayDashboard", () => ({
  todayKeys: {
    dashboard: () => ["today", "dashboard"],
    status: () => ["today", "status"],
  },
  useTodayDashboard: () => ({
    data: todayState.data,
    isLoading: false,
    isError: false,
    refetch: jest.fn(),
  }),
  useTodayStatus: () => ({
    data: { coaching_status: todayState.data.coaching_status },
    isLoading: false,
    isError: false,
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
  useDecisionHistoricalSupport: () => ({ data: null }),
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

jest.mock("@/components/quality/AnalysisBasisPanel", () => ({
  AnalysisBasisPanel: () => null,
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
    expect(screen.getByText("Dagsjekk")).toBeInTheDocument();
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

  it("viser lagret anbefaling og eksplisitt retry ved feil", () => {
    todayState.data = {
      as_of: "2026-12-25",
      coaching_status: "FAILED",
      last_successful_at: "2026-12-25T08:00:00Z",
      recommendation: { workout_type: "easy_run" },
      athlete_state: { status: "ok" },
    };
    renderPage();
    expect(screen.getByText(/øvrige treningsdataene er tilgjengelige/)).toBeInTheDocument();
    expect(screen.getByText("Prøv igjen")).toBeInTheDocument();
    expect(screen.getByText(/Viser tidligere anbefaling/)).toBeInTheDocument();
    expect(screen.getByText(/ikke en ny anbefaling for dagens situasjon/)).toBeInTheDocument();
    expect(screen.getByText("Siste aktivitet")).toBeInTheDocument();
    expect(screen.getByText("Ukeplan")).toBeInTheDocument();
    todayState.data = { as_of: "2026-12-25", coaching_status: "REFRESHING" };
  });

  it("starter statuspolling på nytt etter eksplisitt retry", async () => {
    todayState.data = {
      as_of: "2026-12-25",
      coaching_status: "FAILED",
      last_successful_at: "2026-12-25T08:00:00Z",
      recommendation: { workout_type: "easy_run" },
      athlete_state: { status: "ok" },
    };
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidate = jest.spyOn(client, "invalidateQueries");
    render(
      <QueryClientProvider client={client}>
        <TodayCockpitPage />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByText("Prøv igjen"));
    await waitFor(() => {
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["today", "status"] });
    });
    todayState.data = { as_of: "2026-12-25", coaching_status: "REFRESHING" };
  });
});
