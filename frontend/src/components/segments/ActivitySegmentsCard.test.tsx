import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ActivitySegmentsCard } from "./ActivitySegmentsCard";

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ActivitySegmentsCard activityId="102199" />
    </QueryClientProvider>,
  );
}

describe("ActivitySegmentsCard", () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it("viser melding når GPS mangler", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ status: "missing_gps", activityId: "102199", segments: [] }),
    }) as unknown as typeof fetch;
    renderCard();
    expect(await screen.findByText("Denne aktiviteten mangler GPS-data for segmenter.")).toBeInTheDocument();
  });
});
