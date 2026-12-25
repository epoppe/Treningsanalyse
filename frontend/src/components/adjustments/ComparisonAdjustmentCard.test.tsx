import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ComparisonAdjustmentCard } from "./ComparisonAdjustmentCard";

function renderCard(ids: string[]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ComparisonAdjustmentCard activityIds={ids} />
    </QueryClientProvider>,
  );
}

function batchCalls(fetchMock: jest.Mock) {
  return fetchMock.mock.calls.filter((call) => String(call[0]).includes("/api/analysis/adjustments/activities"));
}

describe("ComparisonAdjustmentCard", () => {
  const fetchMock = jest.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    global.fetch = fetchMock as unknown as typeof fetch;
  });

  it("does not request adjustments for observed values", () => {
    renderCard(["1", "2", "3", "4", "5"]);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByText("Observerte verdier.")).toBeInTheDocument();
  });

  it("uses one batch request for five activities", async () => {
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).includes("/overview")) {
        return { ok: true, json: async () => ({ model_version: "v1", updated_for: "2026-12-24" }) };
      }
      return {
        ok: true,
        json: async () => ({
          adjustment_type: "temperature",
          model_version: "v1",
          results: ["1", "2", "3", "4", "5"].map((id) => ({
            activity_id: id,
            observed_value: 150,
            adjusted_value: 148,
            adjustment_type: "temperature",
            requested_adjustment_type: "temperature",
            exclusion_reasons: [],
            observed_pace_s_per_km: 300,
            coverage: 1,
            confidence: "MODERATE",
          })),
        }),
      };
    });
    renderCard(["1", "2", "3", "4", "5"]);
    fireEvent.click(screen.getByText("Temperaturjustert"));
    await waitFor(() => expect(batchCalls(fetchMock)).toHaveLength(1));
    expect(String(batchCalls(fetchMock)[0][0])).toContain("adjustment_type=temperature");
    fireEvent.click(screen.getByText("Observerte verdier"));
    fireEvent.click(screen.getByText("Temperaturjustert"));
    await waitFor(() => expect(screen.getAllByText("148.0")).toHaveLength(5));
    expect(batchCalls(fetchMock)).toHaveLength(1);
  });

  it("keeps valid rows when one activity fails", async () => {
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).includes("/overview")) {
        return { ok: true, json: async () => ({ model_version: "v1", updated_for: "2026-12-24" }) };
      }
      return {
        ok: true,
        json: async () => ({
          results: [
            {
              activity_id: "1",
              observed_value: 150,
              adjusted_value: 147,
              adjustment_type: "grade",
              requested_adjustment_type: "grade",
              exclusion_reasons: [],
              observed_pace_s_per_km: 300,
              coverage: 1,
              confidence: "MODERATE",
            },
            {
              activity_id: "2",
              error: "Aktiviteten finnes ikke.",
              adjusted_value: null,
              exclusion_reasons: ["NOT_FOUND"],
            },
          ],
        }),
      };
    });
    renderCard(["1", "2"]);
    fireEvent.click(screen.getByText("Terrengjustert"));
    await waitFor(() => expect(screen.getByText("147.0")).toBeInTheDocument());
    expect(screen.getByText("Aktiviteten finnes ikke.")).toBeInTheDocument();
  });
});
