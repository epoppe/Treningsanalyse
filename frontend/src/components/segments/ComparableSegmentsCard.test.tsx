import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ComparableSegmentsCard } from "./ComparableSegmentsCard";

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ComparableSegmentsCard activityId="102199" />
    </QueryClientProvider>,
  );
}

describe("ComparableSegmentsCard", () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it("viser bare passeringer med samme faste lengde", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        status: "ok",
        activityId: "102199",
        segmentCount: 1,
        segments: [
          {
            segmentId: "seg-1",
            name: "Samme strekning",
            distanceM: 500,
            currentEffortId: "current",
            currentEqualLengthSeconds: 80,
            passageCount: 2,
            passages: [
              {
                effortId: "faster",
                activityId: "201",
                activityName: "Tidligere økt",
                date: "2026-06-01",
                passageNumber: 1,
                equalLengthSeconds: 70,
                distanceM: 500,
                pace: 140,
                current: false,
              },
              {
                effortId: "current",
                activityId: "102199",
                activityName: "Dagens økt",
                date: "2026-06-02",
                passageNumber: 1,
                equalLengthSeconds: 80,
                distanceM: 500,
                pace: 160,
                current: true,
              },
            ],
          },
        ],
      }),
    }) as unknown as typeof fetch;

    renderCard();
    expect(await screen.findByRole("heading", { name: "Eksakt like segmenter" })).toBeInTheDocument();
    expect(screen.getByText("Samme strekning")).toBeInTheDocument();
    expect(screen.getAllByText(/500 m/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Denne økten/)).toBeInTheDocument();
    expect(screen.getByText(/Tidligere økt/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Åpne segment" })).toHaveAttribute("href", "/segmenter/seg-1");
  });

  it("venter mens nøyaktig lengde beregnes", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ status: "computing", activityId: "102199", segmentCount: 0, segments: [] }),
    }) as unknown as typeof fetch;

    renderCard();
    expect(await screen.findByText("Beregner passeringer med nøyaktig samme lengde…")).toBeInTheDocument();
    expect(screen.queryByText("Ingen andre økter har passert de samme segmentene med nøyaktig samme lengde.")).not.toBeInTheDocument();
  });

  it("sier fra når ingen andre økter har samme segmentlengde", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ status: "ok", activityId: "102199", segmentCount: 0, segments: [] }),
    }) as unknown as typeof fetch;

    renderCard();
    expect(await screen.findByText("Ingen andre økter har passert de samme segmentene med nøyaktig samme lengde.")).toBeInTheDocument();
  });
});
