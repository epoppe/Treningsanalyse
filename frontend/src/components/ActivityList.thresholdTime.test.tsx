import { render, waitFor } from "@testing-library/react";
import ActivityList from "@/components/ActivityList";
import { activitiesApi } from "@/utils/api";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn() }),
}));

jest.mock("@/utils/api", () => ({
  activitiesApi: {
    getHrvForMultipleActivities: jest.fn(),
  },
}));

const hrvApi = activitiesApi as unknown as { getHrvForMultipleActivities: jest.Mock };

describe("ActivityList threshold time", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    hrvApi.getHrvForMultipleActivities.mockResolvedValue({});
    global.fetch = jest.fn();
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it("does not request threshold time for activities in the list", async () => {
    render(
      <ActivityList
        activities={[
          {
            activityId: "42",
            activityName: "Rolig løp",
            startTimeLocal: "2026-05-20T08:00:00",
            activityType: { typeKey: "running" },
          },
        ]}
      />,
    );
    await waitFor(() => {
      expect(hrvApi.getHrvForMultipleActivities).toHaveBeenCalled();
    });
    const calls = (global.fetch as jest.Mock).mock.calls.map((call) => String(call[0]));
    expect(calls.some((url) => url.includes("threshold-time"))).toBe(false);
  });
});
