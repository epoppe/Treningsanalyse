import { renderHook, waitFor } from "@testing-library/react";
import { activitiesApi } from "@/utils/api";
import { useActivityHrv } from "./useActivityHrv";
import type { Activity } from "@/types";

jest.mock("@/utils/api", () => ({
  activitiesApi: {
    getHrvForMultipleActivities: jest.fn(),
  },
}));

const activity = (activityId: string): Activity => ({
  activityId,
  activityName: "Testøkt",
  startTimeLocal: "2026-05-20T08:00:00",
  activityType: { typeKey: "running" },
});

it("cacher ikke midlertidig HRV-feil som manglende data", async () => {
  const activities = [activity("hrv-retry-1")];
  jest.mocked(activitiesApi.getHrvForMultipleActivities)
    .mockRejectedValueOnce(new Error("nettverk"))
    .mockResolvedValueOnce({
      hrv_data: { "hrv-retry-1": { last_night_avg: 48 } },
    });

  const first = renderHook(() => useActivityHrv(activities));
  await waitFor(() => expect(first.result.current.isLoadingHrv).toBe(false));
  expect(activitiesApi.getHrvForMultipleActivities).toHaveBeenCalledTimes(1);
  first.unmount();

  const second = renderHook(() => useActivityHrv(activities));
  await waitFor(() => expect(second.result.current.hrvData["hrv-retry-1"]).toBe(48));
  expect(activitiesApi.getHrvForMultipleActivities).toHaveBeenCalledTimes(2);
});

it("gjenbruker vellykket HRV-svar uten nytt kall", async () => {
  const activities = [activity("hrv-cache-1")];
  jest.mocked(activitiesApi.getHrvForMultipleActivities).mockResolvedValue({
    hrv_data: { "hrv-cache-1": { last_night_avg: 51 } },
  });

  const first = renderHook(() => useActivityHrv(activities));
  await waitFor(() => expect(first.result.current.hrvData["hrv-cache-1"]).toBe(51));
  first.unmount();

  const callsAfterSuccess = jest.mocked(activitiesApi.getHrvForMultipleActivities).mock.calls.length;
  const second = renderHook(() => useActivityHrv(activities));
  await waitFor(() => expect(second.result.current.hrvData["hrv-cache-1"]).toBe(51));
  expect(activitiesApi.getHrvForMultipleActivities).toHaveBeenCalledTimes(callsAfterSuccess);
});
