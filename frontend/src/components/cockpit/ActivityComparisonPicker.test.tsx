import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ActivityComparisonPicker } from "./ActivityComparisonPicker";

describe("activity comparison picker", () => {
  const fetchMock = jest.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    global.fetch = fetchMock as unknown as typeof fetch;
    fetchMock.mockImplementation(async (url: string) => {
      const href = String(url);
      if (href.includes("activity_ids=100")) {
        return jsonResponse([{ activityId: "100", activityName: "Dagens økt", startTimeLocal: "2024-01-02", distance: 10000 }]);
      }
      if (href.includes("/details")) {
        throw new Error("FIT details must not be fetched while searching");
      }
      return jsonResponse([
        {
          activityId: "301",
          activityName: "Rolig løp",
          startTimeLocal: "2024-01-01T07:00:00",
          distance: 9800,
          duration: 3000,
          averageSpeed: 3.2,
          averageHR: 145,
        },
      ]);
    });
  });

  it("searches running activities without FIT calls and applies the distance shortcut", async () => {
    render(
      <ActivityComparisonPicker
        referenceId="100"
        disabled={false}
        selectedIds={[]}
        onSelect={jest.fn()}
        onClose={jest.fn()}
      />,
    );
    expect(await screen.findByText("Rolig løp")).toBeInTheDocument();
    const firstSearch = fetchMock.mock.calls.map((call) => String(call[0])).find((url) => url.includes("running=true"));
    expect(firstSearch).toContain("limit=25");
    expect(firstSearch).toContain("exclude_activity_id=100");
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes("/details"))).toBe(false);

    fireEvent.change(screen.getByLabelText("Søk i aktivitetsnavn"), { target: { value: "Rolig" } });
    await waitFor(() => {
      expect(fetchMock.mock.calls.some((call) => String(call[0]).includes("q=Rolig"))).toBe(true);
    }, { timeout: 1000 });

    fireEvent.change(screen.getByLabelText("Fra dato"), { target: { value: "2023-12-01" } });
    fireEvent.change(screen.getByLabelText("Til dato"), { target: { value: "2024-01-02" } });
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map((call) => String(call[0]));
      expect(urls.some((url) => url.includes("since=2023-12-01") && url.includes("until=2024-01-02"))).toBe(true);
    });

    fireEvent.click(screen.getByRole("button", { name: "Omtrent samme distanse" }));
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map((call) => String(call[0]));
      expect(urls.some((url) => url.includes("min_distance=9000") && url.includes("max_distance=11000"))).toBe(true);
    });
    fireEvent.click(screen.getByRole("button", { name: "Fjern distansefilter" }));
    expect(screen.getByRole("button", { name: "Omtrent samme distanse" })).toHaveAttribute("aria-pressed", "false");
  });

  it("pages filtered results and ignores a slower earlier search", async () => {
    let releaseSlow: ((value: unknown) => void) | undefined;
    fetchMock.mockImplementation((url: string) => {
      const href = String(url);
      if (href.includes("activity_ids=100")) {
        return Promise.resolve(jsonResponse([{ activityId: "100", distance: 10000 }]));
      }
      if (href.includes("/details")) {
        throw new Error("FIT details must not be fetched while searching");
      }
      if (href.includes("q=treg")) {
        return new Promise((resolve) => {
          releaseSlow = resolve;
        });
      }
      if (href.includes("q=rask")) {
        return Promise.resolve(jsonResponse([{
          activityId: "402",
          activityName: "Raskt treff",
          startTimeLocal: "2024-01-03T07:00:00",
          distance: 10000,
          duration: 2800,
          averageSpeed: 3.4,
          averageHR: 150,
        }]));
      }
      if (href.includes("offset=25")) {
        return Promise.resolve(jsonResponse([{
          activityId: "302",
          activityName: "Side to",
          startTimeLocal: "2023-12-01T07:00:00",
          distance: 9000,
          duration: 2700,
          averageSpeed: 3,
          averageHR: 140,
        }]));
      }
      return Promise.resolve(jsonResponse(Array.from({ length: 25 }, (_, index) => ({
        activityId: String(500 + index),
        activityName: `Løp ${index}`,
        startTimeLocal: "2024-01-01T07:00:00",
        distance: 10000,
        duration: 3000,
        averageSpeed: 3.2,
        averageHR: 145,
      }))));
    });

    render(
      <ActivityComparisonPicker
        referenceId="100"
        disabled={false}
        selectedIds={[]}
        onSelect={jest.fn()}
        onClose={jest.fn()}
      />,
    );
    expect(await screen.findByText("Løp 0")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Vis flere" }));
    expect(await screen.findByText("Side to")).toBeInTheDocument();
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes("offset=25") && String(call[0]).includes("limit=25"))).toBe(true);

    fireEvent.change(screen.getByLabelText("Søk i aktivitetsnavn"), { target: { value: "treg" } });
    await waitFor(() => expect(releaseSlow).toBeDefined(), { timeout: 1000 });
    fireEvent.change(screen.getByLabelText("Søk i aktivitetsnavn"), { target: { value: "rask" } });
    expect(await screen.findByText("Raskt treff")).toBeInTheDocument();
    releaseSlow?.(jsonResponse([{
      activityId: "401",
      activityName: "Tregt treff",
      startTimeLocal: "2024-01-02T07:00:00",
      distance: 10000,
    }]));
    await waitFor(() => {
      expect(screen.queryByText("Tregt treff")).not.toBeInTheDocument();
      expect(screen.getByText("Raskt treff")).toBeInTheDocument();
    });
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes("/details"))).toBe(false);
  });

  it("does not skip a page when Vis flere is clicked during loading or after a failed page", async () => {
    let releasePage: ((value: unknown) => void) | undefined;
    let failNextPage = false;
    fetchMock.mockImplementation((url: string) => {
      const href = String(url);
      if (href.includes("activity_ids=100")) {
        return Promise.resolve(jsonResponse([{ activityId: "100", distance: 10000 }]));
      }
      if (href.includes("/details")) {
        throw new Error("FIT details must not be fetched while searching");
      }
      if (href.includes("offset=75")) {
        throw new Error("page 75 should not be requested before page 50 succeeds");
      }
      if (href.includes("offset=50")) {
        if (failNextPage) {
          failNextPage = false;
          return Promise.resolve({ ok: false, status: 500, json: async () => ({}) });
        }
        return Promise.resolve(jsonResponse([{
          activityId: "303",
          activityName: "Side tre",
          startTimeLocal: "2023-11-01T07:00:00",
          distance: 9000,
        }]));
      }
      if (href.includes("offset=25")) {
        return new Promise((resolve) => {
          releasePage = resolve;
        });
      }
      return Promise.resolve(jsonResponse(Array.from({ length: 25 }, (_, index) => ({
        activityId: String(500 + index),
        activityName: `Løp ${index}`,
        startTimeLocal: "2024-01-01T07:00:00",
        distance: 10000,
        duration: 3000,
        averageSpeed: 3.2,
        averageHR: 145,
      }))));
    });

    render(
      <ActivityComparisonPicker
        referenceId="100"
        disabled={false}
        selectedIds={[]}
        onSelect={jest.fn()}
        onClose={jest.fn()}
      />,
    );
    expect(await screen.findByText("Løp 0")).toBeInTheDocument();
    const more = screen.getByRole("button", { name: "Vis flere" });
    fireEvent.click(more);
    fireEvent.click(more);
    expect(more).toBeDisabled();
    expect(fetchMock.mock.calls.filter((call) => String(call[0]).includes("offset=25")).length).toBe(1);
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes("offset=50"))).toBe(false);

    releasePage?.(jsonResponse(Array.from({ length: 25 }, (_, index) => ({
      activityId: String(700 + index),
      activityName: index === 0 ? "Side to" : `Side to ${index}`,
      startTimeLocal: "2023-12-01T07:00:00",
      distance: 9000,
      duration: 2700,
      averageSpeed: 3,
      averageHR: 140,
    }))));
    expect(await screen.findByText("Side to")).toBeInTheDocument();
    expect(screen.getByText("Løp 0")).toBeInTheDocument();

    failNextPage = true;
    fireEvent.click(screen.getByRole("button", { name: "Vis flere" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Kunne ikke søke etter løpeturer");
    expect(screen.getByText("Side to")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Prøv igjen" }));
    expect(await screen.findByText("Side tre")).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter((call) => String(call[0]).includes("offset=50")).length).toBe(2);
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes("offset=75"))).toBe(false);
  });
});

function jsonResponse(body: unknown) {
  return {
    ok: true,
    status: 200,
    json: async () => body,
  };
}
