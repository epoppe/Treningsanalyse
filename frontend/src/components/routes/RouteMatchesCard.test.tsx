import { render, screen } from "@testing-library/react";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouteMatchesCard } from "./RouteMatchesCard";

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <RouteMatchesCard activityId="102199" onCompare={() => undefined} />
    </QueryClientProvider>,
  );
}

describe("RouteMatchesCard", () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  beforeEach(() => {
    global.fetch = jest.fn() as unknown as typeof fetch;
  });

  it("viser melding når GPS mangler", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        status: "missing_gps",
        activityId: "102199",
        message: "Denne aktiviteten mangler tilstrekkelige GPS-data for rutegjenkjenning.",
      }),
    }) as unknown as typeof fetch;

    renderCard();
    expect(await screen.findByText("Denne aktiviteten mangler tilstrekkelige GPS-data for rutegjenkjenning.")).toBeInTheDocument();
  });

  it("viser indekseringsmelding uten å blokkere", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ status: "indexing", activityId: "102199" }),
    }) as unknown as typeof fetch;

    renderCard();
    expect(await screen.findByText("Historiske løperuter analyseres.")).toBeInTheDocument();
  });
});
