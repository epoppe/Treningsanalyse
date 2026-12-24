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
    xRange,
    onMarker,
    onRange,
  }: {
    title: string;
    markerX: number | null;
    xRange: [number, number] | null;
    onMarker: (value: number | null, pinned: boolean) => void;
    onRange: (range: [number, number] | null) => void;
  }) => (
    <div>
      <div>{title}</div>
      <div>{`${title}-marker:${markerX ?? "none"}`}</div>
      <div>{`${title}-range:${xRange ? xRange.join("-") : "full"}`}</div>
      <button type="button" onClick={() => onMarker(1, true)}>{`Marker ${title}`}</button>
      <button type="button" onClick={() => onRange([1, 2])}>{`Zoom ${title}`}</button>
    </div>
  ),
}));

const mockedComparable = useComparableSessions as jest.Mock;

const currentDetails = [
  { timestamp: "2024-01-02T08:00:00Z", heart_rate: 150, speed: 3.2 },
  { timestamp: "2024-01-02T08:00:01Z", heart_rate: 152, speed: 3.3 },
];

function activity(id: string, name: string, start: string, extra: Record<string, unknown> = {}) {
  return {
    activityId: id,
    activityName: name,
    startTimeLocal: start,
    distance: 10000,
    duration: 3000,
    averageHR: 148,
    maxHR: 170,
    averageSpeed: 3.2,
    averagePace: 312,
    averageRunningCadenceInStepsPerMinute: 170,
    totalAscent: 40,
    totalTrainingEffect: 3.1,
    totalAnaerobicTrainingEffect: 1.2,
    temperature: 8,
    ...extra,
  };
}

function renderSection(details = currentDetails, state: "ready" | "missing" = "ready") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ComparableSessionsSection
        activityId="100"
        currentDetails={details}
        currentDetailsState={state}
      />
    </QueryClientProvider>,
  );
}

describe("activity comparison", () => {
  const fetchMock = jest.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    global.fetch = fetchMock as unknown as typeof fetch;
    mockedComparable.mockReturnValue({
      data: {
        status: "ok",
        comparable_count: 2,
        percentile_vs_comparable: 60,
        current_quality: { session_type: "easy", quality_score: 70 },
        matches: [
          { activity_id: "201", activity_name: "Morgenløp", date: "2024-01-01" },
          { activity_id: "202", activity_name: "Kveldsløp", date: "2023-12-20" },
        ],
      },
      isLoading: false,
      isError: false,
      refetch: jest.fn(),
    });
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).includes("activity_ids=100,201")) {
        return jsonResponse([
          activity("100", "Dagens økt", "2024-01-02T08:00:00"),
          activity("201", "Morgenløp", "2024-01-01T07:00:00", { averageHR: 152, averagePace: 315, duration: 2400 }),
        ]);
      }
      if (String(url).includes("activity_ids=100,202")) {
        return jsonResponse([
          activity("100", "Dagens økt", "2024-01-02T08:00:00"),
          activity("202", "Kveldsløp", "2023-12-20T18:00:00", { averageHR: null, averageSpeed: null, averagePace: null }),
        ]);
      }
      if (String(url).includes("/api/activities/201/details")) {
        return jsonResponse([
          { timestamp: "2024-01-01T07:00:00Z", heart_rate: 146, speed: 3 },
          { timestamp: "2024-01-01T07:00:01Z", heart_rate: 147, speed: 3.1 },
        ]);
      }
      if (String(url).includes("/api/activities/202/details")) {
        return { ok: false, status: 404, json: async () => ({ detail: "missing" }) };
      }
      throw new Error(`unexpected fetch ${url}`);
    });
  });

  it("does not fetch comparison data before the user activates comparison", async () => {
    renderSection();
    expect(await screen.findAllByRole("button", { name: "Sammenlign" })).toHaveLength(2);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getAllByRole("link", { name: "Se" })).toHaveLength(2);
  });

  it("opens, switches and ends comparison on the same page", async () => {
    renderSection();
    fireEvent.click(screen.getAllByRole("button", { name: "Sammenlign" })[0]);
    expect(await screen.findByRole("heading", { name: "Sammenlign løpeturer" })).toBeInTheDocument();
    expect(await screen.findByText("Dagens økt")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tid" })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByText("Distansebasert sammenligning krever registrerte distansemålinger fra begge økter.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Distanse" })).toBeDisabled();
    expect(screen.getByText("Valgt")).toBeInTheDocument();
    expect(screen.getByText("−4 bpm")).toBeInTheDocument();
    expect(screen.getAllByText("Puls over tid").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Fart over tid").length).toBeGreaterThan(0);

    const detailsCallsAfterFirst = fetchMock.mock.calls.filter((call) => String(call[0]).includes("/details")).length;
    expect(detailsCallsAfterFirst).toBe(1);
    expect(String(fetchMock.mock.calls.find((call) => String(call[0]).includes("/details"))?.[0])).toContain("/201/details");

    fireEvent.click(screen.getAllByRole("button", { name: "Sammenlign" })[1]);
    expect(await screen.findByText("Kveldsløp")).toBeInTheDocument();
    expect(await screen.findByText(/FIT-data mangler for den tidligere økten/)).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /Distanse/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Avslutt sammenligning" }));
    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: "Sammenlign løpeturer" })).not.toBeInTheDocument();
    });
  });

  it("reuses cached comparison data when the same activity is selected again", async () => {
    renderSection();
    fireEvent.click(screen.getAllByRole("button", { name: "Sammenlign" })[0]);
    expect(await screen.findByText("Dagens økt")).toBeInTheDocument();
    const callsAfterFirst = fetchMock.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Avslutt sammenligning" }));
    fireEvent.click(screen.getAllByRole("button", { name: "Sammenlign" })[0]);
    expect(await screen.findByText("Dagens økt")).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(callsAfterFirst);
  });

  it("keeps the latest selection when comparison requests resolve out of order", async () => {
    let releaseFirst: (value: unknown) => void = () => undefined;
    fetchMock.mockImplementation((url: string) => {
      if (String(url).includes("activity_ids=100,201")) {
        return new Promise((resolve) => {
          releaseFirst = () => resolve(jsonResponse([
            activity("100", "Dagens økt", "2024-01-02T08:00:00"),
            activity("201", "Morgenløp", "2024-01-01T07:00:00"),
          ]));
        });
      }
      if (String(url).includes("/api/activities/201/details")) {
        return new Promise((resolve) => {
          resolve(jsonResponse([{ timestamp: "2024-01-01T07:00:00Z", heart_rate: 140, speed: 3 }]));
        });
      }
      if (String(url).includes("activity_ids=100,202")) {
        return Promise.resolve(jsonResponse([
          activity("100", "Dagens økt", "2024-01-02T08:00:00"),
          activity("202", "Kveldsløp", "2023-12-20T18:00:00"),
        ]));
      }
      if (String(url).includes("/api/activities/202/details")) {
        return Promise.resolve(jsonResponse([{ timestamp: "2023-12-20T18:00:00Z", heart_rate: 141, speed: 3 }]));
      }
      return Promise.reject(new Error(String(url)));
    });

    renderSection();
    fireEvent.click(screen.getAllByRole("button", { name: "Sammenlign" })[0]);
    fireEvent.click(screen.getAllByRole("button", { name: "Sammenlign" })[1]);
    expect(await screen.findAllByText("Kveldsløp")).not.toHaveLength(0);
    releaseFirst(undefined);
    await waitFor(() => {
      const comparison = screen.getByRole("region", { name: "Sammenlign løpeturer" });
      expect(comparison).toHaveTextContent("Kveldsløp");
      expect(comparison).not.toHaveTextContent("Morgenløp");
    });
  });

  it("shows the comparison table when current FIT data is missing", async () => {
    renderSection([], "missing");
    fireEvent.click(screen.getAllByRole("button", { name: "Sammenlign" })[0]);
    expect(await screen.findByText(/FIT-data mangler for den aktuelle økten/)).toBeInTheDocument();
    expect(await screen.findAllByText("10,00 km")).not.toHaveLength(0);
  });

  it("switches axis without new API calls and syncs marker and zoom", async () => {
    const distanceDetails = [
      { timestamp: "2024-01-02T08:00:00Z", heart_rate: 150, speed: 3.2, distance: 0 },
      { timestamp: "2024-01-02T08:00:01Z", heart_rate: 152, speed: 3.3, distance: 40 },
      { timestamp: "2024-01-02T08:00:02Z", heart_rate: 153, speed: 3.3, distance: 80 },
    ];
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).includes("activity_ids=100,201")) {
        return jsonResponse([
          activity("100", "Dagens økt", "2024-01-02T08:00:00"),
          activity("201", "Morgenløp", "2024-01-01T07:00:00"),
        ]);
      }
      if (String(url).includes("/api/activities/201/details")) {
        return jsonResponse([
          { timestamp: "2024-01-01T07:00:00Z", heart_rate: 146, speed: 3, distance: 0 },
          { timestamp: "2024-01-01T07:00:01Z", heart_rate: 147, speed: 3.1, distance: 30 },
          { timestamp: "2024-01-01T07:00:02Z", heart_rate: 148, speed: 3.1, distance: 60 },
        ]);
      }
      throw new Error(`unexpected fetch ${url}`);
    });

    renderSection(distanceDetails);
    fireEvent.click(screen.getAllByRole("button", { name: "Sammenlign" })[0]);
    expect(await screen.findByRole("button", { name: "Tid" })).toHaveAttribute("aria-pressed", "true");
    const distanceButton = await screen.findByRole("button", { name: "Distanse" });
    await waitFor(() => expect(distanceButton).toBeEnabled());
    const callsBeforeAxis = fetchMock.mock.calls.length;
    fireEvent.click(distanceButton);
    expect(await screen.findByRole("heading", { name: /Puls etter distanse/ })).toBeInTheDocument();
    expect(screen.getByText(/Samme tilbakelagte distanse betyr ikke/)).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(callsBeforeAxis);

    fireEvent.click(screen.getByRole("button", { name: "Marker Puls over tid" }));
    expect(screen.getByText("Puls over tid-marker:1")).toBeInTheDocument();
    expect(screen.getByText("Fart over tid-marker:1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Marker Fart over tid" }));
    expect(screen.getByText("Puls over tid-marker:1")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Zoom Puls over tid" }));
    expect(screen.getByText("Puls over tid-range:1-2")).toBeInTheDocument();
    expect(screen.getByText("Fart over tid-range:1-2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Zoom Fart over tid" }));
    expect(screen.getByText("Puls over tid-range:1-2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Nullstill zoom" }));
    expect(screen.getByText("Puls over tid-range:full")).toBeInTheDocument();
    expect(screen.getByText("Fart over tid-range:full")).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(callsBeforeAxis);

    fireEvent.click(screen.getByRole("button", { name: "Tid" }));
    expect(await screen.findByRole("heading", { name: /Puls over tid/ })).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(callsBeforeAxis);
  });

  it("opens the difference tooltip from the keyboard", async () => {
    renderSection();
    fireEvent.click(screen.getAllByRole("button", { name: "Sammenlign" })[0]);
    const tooltip = await screen.findByRole("button", { name: "Forklaring: Forskjell" });
    fireEvent.focus(tooltip);
    expect(await screen.findByRole("tooltip")).toHaveTextContent(
      "Verdien for den aktuelle økten minus verdien for den tidligere økten.",
    );
  });
});

function jsonResponse(body: unknown) {
  return {
    ok: true,
    status: 200,
    json: async () => body,
  };
}
