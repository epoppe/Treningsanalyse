import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ComparableSessionsSection } from "@/components/cockpit/ComparableSessionsCard";
import { useComparableSessions } from "@/hooks/useDashboard";

jest.mock("@/hooks/useDashboard", () => ({
  useComparableSessions: jest.fn(),
}));

jest.mock("@/components/cockpit/ActivityComparisonChart", () => ({
  ActivityComparisonChart: ({
    title,
    markerX,
    highlightRange,
    onMarker,
  }: {
    title: string;
    markerX: number | null;
    highlightRange?: [number, number] | null;
    onMarker: (value: number | null, pinned: boolean) => void;
  }) => (
    <div>
      <div>{title}</div>
      <div>{`${title}-marker:${markerX ?? "none"}`}</div>
      <div>{`${title}-highlight:${highlightRange ? highlightRange.join("-") : "none"}`}</div>
      <button type="button" onClick={() => onMarker(0.4, true)}>{`Marker ${title}`}</button>
    </div>
  ),
}));

const mockedComparable = useComparableSessions as jest.Mock;

function details(start: string, speed: number, heartRate: number, seconds: number) {
  return Array.from({ length: seconds + 1 }, (_, index) => ({
    timestamp: new Date(Date.parse(`${start}Z`) + index * 1000).toISOString(),
    heart_rate: heartRate,
    speed,
    distance: speed * index,
    altitude: 40,
  }));
}

function activity(id: string, name: string, start: string, duration: number) {
  return {
    activityId: id,
    activityName: name,
    startTimeLocal: start,
    distance: 1500,
    duration,
    averageHR: 148,
    averageSpeed: 3,
    averagePace: 333,
    totalAscent: 20,
    temperature: 8,
    activityType: { typeKey: "running" },
  };
}

describe("comparison deltas view", () => {
  const fetchMock = jest.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    global.fetch = fetchMock as unknown as typeof fetch;
    mockedComparable.mockReturnValue({
      data: {
        status: "ok",
        comparable_count: 1,
        matches: [{ activity_id: "201", activity_name: "Morgenløp", date: "2024-01-01" }],
      },
      isLoading: false,
      isError: false,
      refetch: jest.fn(),
    });
    fetchMock.mockImplementation(async (url: string) => {
      const href = String(url);
      if (href.includes("activity_ids=")) {
        return {
          ok: true,
          status: 200,
          json: async () => [
            activity("100", "Dagens økt", "2024-01-02T08:00:00", 500),
            activity("201", "Morgenløp", "2024-01-01T07:00:00", 480),
          ],
        };
      }
      if (href.includes("/api/activities/201/details")) {
        return { ok: true, status: 200, json: async () => details("2024-01-01T07:00:00", 3.125, 145, 480) };
      }
      throw new Error(`unexpected fetch ${url}`);
    });
  });

  it("opens delta view, syncs marker, selects a segment and changes reference without new requests", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ComparableSessionsSection
          activityId="100"
          currentDetails={details("2024-01-02T08:00:00", 3, 150, 500)}
          currentDetailsState="ready"
        />
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Sammenlign" }));
    expect(await screen.findByText("Dagens økt")).toBeInTheDocument();
    const callsBeforeDelta = fetchMock.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Differanser" }));
    expect(await screen.findByTestId("comparison-delta-view")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Akkumulert tidsgevinst/ })).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(callsBeforeDelta);

    fireEvent.click(screen.getByRole("button", { name: "Marker Akkumulert tidsgevinst" }));
    expect(screen.getByText("Pulsforskjell-marker:0.4")).toBeInTheDocument();
    expect(screen.getByText("Tempoforskjell-marker:0.4")).toBeInTheDocument();
    expect(screen.getByTestId("comparison-delta-readout")).toHaveTextContent("0,40 km");

    fireEvent.click(screen.getByRole("button", { name: "500 m" }));
    const segment = await screen.findByRole("button", { name: /0,00–0,50 km/ });
    fireEvent.click(segment);
    expect(screen.getByText("Akkumulert tidsgevinst-highlight:0-0.5")).toBeInTheDocument();
    expect(screen.getByText("Pulsforskjell-highlight:0-0.5")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Distanse for differansemarkør"), { target: { value: "1.1" } });
    expect(screen.getByRole("button", { name: /1,00–1,50 km/ })).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(screen.getByRole("button", { name: "Bruk som referanse" }));
    await waitFor(() => {
      expect(screen.getByLabelText("Velg referanseaktivitet")).toHaveValue("201");
    });
    expect(screen.getByText("Tidligere økt · Referanse")).toBeInTheDocument();
    expect(screen.getByText(/Sammenligningsøkten var 00:20 langsommere/)).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(callsBeforeDelta);
  });
});
