import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RecordsArchive } from "@/components/records/RecordsArchive";
import { DataQualityWorkspace } from "@/components/quality/DataQualityWorkspace";
import ActivityDetailPage from "@/app/activities/[id]/page";
import { metricExplanation } from "@/content/metricExplanations";

const replace = jest.fn();
const push = jest.fn();
let search = "";
let pathname = "/rekorder";
let paramsId = "278014698";

jest.mock("next/navigation", () => ({
  usePathname: () => pathname,
  useRouter: () => ({ replace, push }),
  useSearchParams: () => new URLSearchParams(search),
  useParams: () => ({ id: paramsId }),
}));

jest.mock("next/dynamic", () => () => {
  const Dummy = () => <div>Dynamisk innhold</div>;
  return Dummy;
});

jest.mock("@/components/GarminCoveragePanel", () => ({
  __esModule: true,
  default: () => <div>Garmin-dekning</div>,
}));

jest.mock("@/components/garmin/ActivityWorkoutPanel", () => ({
  ActivityWorkoutPanel: () => null,
}));

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("frontend UX 7B.14", () => {
  beforeEach(() => {
    replace.mockReset();
    push.mockReset();
    search = "";
    pathname = "/rekorder";
    paramsId = "278014698";
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/records/overview")) {
        return { ok: true, json: async () => ({ current_record_count: 4, new_records_this_year: 1, new_records_last_90_days: 1, review_count: 0, favorite_distances_m: [5000] }) } as Response;
      }
      if (url.includes("/records/distances")) {
        return { ok: true, json: async () => ({ rows: [{ record_definition_id: "dist_5000", label: "5 km", distance_m: 5000, personal_record: { activity_id: 11, elapsed_seconds: 1200, date: "2026-01-01", start_distance_m: 100, end_distance_m: 5100, name: "5 km" } }] }) } as Response;
      }
      if (url.includes("/records/index/status")) {
        return { ok: true, json: async () => ({ status: "IDLE" }) } as Response;
      }
      if (url.includes("/records/dist_5000/history")) {
        return { ok: true, json: async () => ({ points: [], progression: [] }) } as Response;
      }
      if (url.includes("/records/matrix")) {
        return { ok: true, json: async () => ({ available: false, reason: "ingen" }) } as Response;
      }
      if (url.includes("/api/activities?activity_ids=")) {
        return { ok: true, json: async () => ([{ activityId: "278014698", activityName: "Morgenløp", startTimeLocal: "2026-12-20T07:00:00", distance: 6420, duration: 2912, averageSpeed: 7.9, averageHR: 145, activityType: { typeKey: "running" } }]) } as Response;
      }
      if (url.includes("/details")) {
        return { ok: true, json: async () => ([{ timestamp: "2026-12-20T07:00:00" }]) } as Response;
      }
      if (url.includes("/data-quality/overview") || url.includes("/api/data-quality/overview")) {
        return { ok: true, json: async () => ({ activity_count: 1, running_count: 1, activity_days: 1, deviation_count: 0, readiness_counts: { ready: 1, limited: 0 }, metrics: [], devices: [] }) } as Response;
      }
      if (url.includes("/data-quality/readiness") || url.includes("/api/data-quality/readiness")) {
        return { ok: true, json: async () => ({ analyses: [] }) } as Response;
      }
      if (url.includes("/api/activities?")) {
        return { ok: true, json: async () => ([{ activityId: "1", activityName: "Testøkt", startTimeLocal: "2026-12-20T07:00:00", distance: 5000, duration: 1500, activityType: { typeKey: "running" } }]) } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    }) as typeof fetch;
  });

  it("rekordoversikt henter bare nødvendige data", async () => {
    renderWithQuery(<RecordsArchive />);
    await waitFor(() => expect(screen.getByText("Mine rekorder")).toBeInTheDocument());
    const urls = (global.fetch as jest.Mock).mock.calls.map((call) => String(call[0]));
    expect(urls.some((url) => url.includes("/records/overview"))).toBe(true);
    expect(urls.some((url) => url.includes("/records/distances"))).toBe(true);
    expect(urls.some((url) => url.includes("/records/durations"))).toBe(false);
    expect(urls.some((url) => url.includes("/history"))).toBe(false);
    expect(urls.some((url) => url.includes("/ranking"))).toBe(false);
  });

  it("henter historikk først når fanen er valgt", async () => {
    pathname = "/rekorder";
    search = "tab=history&distance=5000";
    renderWithQuery(<RecordsArchive />);
    await waitFor(() => {
      const urls = (global.fetch as jest.Mock).mock.calls.map((call) => String(call[0]));
      expect(urls.some((url) => url.includes("/history"))).toBe(true);
    });
  });

  it("sender periodefilter til distanse-API", async () => {
    search = "tab=distances&period=LAST_365_DAYS";
    renderWithQuery(<RecordsArchive />);
    await waitFor(() => {
      const urls = (global.fetch as jest.Mock).mock.calls.map((call) => String(call[0]));
      expect(urls.some((url) => url.includes("/records/distances") && url.includes("period=LAST_365_DAYS"))).toBe(true);
    });
  });

  it("validerer egendefinert periode uten å hente data", async () => {
    search = "tab=distances&period=CUSTOM_PERIOD&dateFrom=2026-02-01";
    renderWithQuery(<RecordsArchive />);
    expect(await screen.findByText(/Velg gyldig start- og sluttdato/)).toBeInTheDocument();
    const urls = (global.fetch as jest.Mock).mock.calls.map((call) => String(call[0]));
    expect(urls.some((url) => url.includes("/records/distances"))).toBe(false);
  });

  it("beholder aktivitets-ID i sammenligningslenke", async () => {
    search = "tab=distances&distance=5000";
    renderWithQuery(<RecordsArchive />);
    const compare = await screen.findByRole("link", { name: "Sammenlign" });
    expect(compare).toHaveAttribute("href", expect.stringContaining("/activities/11?"));
    expect(compare.getAttribute("href")).toContain("tab=compare");
  });

  it("beholder segmentgrenser ved avspilling", async () => {
    search = "tab=distances&distance=5000";
    renderWithQuery(<RecordsArchive />);
    const play = await screen.findByRole("link", { name: "Spill av" });
    expect(play).toHaveAttribute("href", "/avspilling/11?start=100&end=5100");
  });

  it("bruker korrekt tooltip for 90 dager", () => {
    expect(metricExplanation("record_90")?.title).toBe("Nye siste 90 dager");
  });

  it("åpner aktivitetsdetaljer på oversikt uten full tidsserie", async () => {
    pathname = "/activities/278014698";
    renderWithQuery(<ActivityDetailPage />);
    expect(await screen.findByText("Morgenløp")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Oversikt" })).toHaveAttribute("aria-selected", "true");
    const urls = (global.fetch as jest.Mock).mock.calls.map((call) => String(call[0]));
    expect(urls.some((url) => url.includes("/details"))).toBe(false);
  });

  it("åpner datakvalitet uten manuell ID og viser JSON bare under tekniske detaljer", async () => {
    renderWithQuery(<DataQualityWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: "Aktiviteter" }));
    expect(await screen.findByLabelText("Søk etter aktivitet")).toBeInTheDocument();
    expect(screen.queryByText(/"series_available"/)).not.toBeInTheDocument();
  });
});
