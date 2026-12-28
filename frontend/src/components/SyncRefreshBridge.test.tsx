import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { SyncRefreshBridge } from "./SyncRefreshBridge";
import { activityKeys } from "@/hooks/useActivityQueries";

const invalidate = jest.fn();
const listeners: Array<(status?: unknown) => void> = [];

jest.mock("@tanstack/react-query", () => {
  const actual = jest.requireActual("@tanstack/react-query");
  return {
    ...actual,
    useQueryClient: () => ({
      invalidateQueries: invalidate,
      setQueryData: jest.fn(),
    }),
  };
});

jest.mock("@/store/hooks", () => ({
  useAppDispatch: () => jest.fn(),
}));

jest.mock("@/hooks/useSyncListener", () => ({
  useSyncListener: (handler: (status?: unknown) => void) => {
    listeners.push(handler);
  },
}));

jest.mock("@/dashboard/todayApi", () => ({
  todayApi: {
    whatChanged: jest.fn().mockResolvedValue({ recommendation_changed: false, summary: "ok" }),
    postSyncSummary: jest.fn(),
  },
}));

jest.mock("@/utils/syncRefresh", () => ({
  refreshActivitiesAfterSync: jest.fn(),
}));

jest.mock("@/components/cockpit/CockpitSyncProvider", () => ({
  useCockpitSync: () => ({
    pushToast: jest.fn(),
    setPostSyncSummary: jest.fn(),
    setLastWhatChanged: jest.fn(),
  }),
}));

describe("SyncRefreshBridge", () => {
  it("invaliderer siste aktivitet uten å vente på coaching", async () => {
    listeners.length = 0;
    invalidate.mockReset();
    const client = new QueryClient();
    render(
      <QueryClientProvider client={client}>
        <SyncRefreshBridge />
      </QueryClientProvider>,
    );
    await listeners[0]({ status: "completed" });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: activityKeys.latest() });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: activityKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["health"] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["data-quality", "analysis-basis"] });
  });
});
