import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { api } from "@/utils/api";
import { SyncNowBar } from "./SyncNowBar";

jest.mock("@/utils/api", () => ({
  api: {
    getLastSync: jest.fn(),
    getSyncLock: jest.fn(),
    syncNewActivities: jest.fn(),
    getSyncStatus: jest.fn(),
  },
}));

function renderBar() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SyncNowBar />
    </QueryClientProvider>,
  );
}

describe("SyncNowBar", () => {
  beforeEach(() => {
    jest.mocked(api.getLastSync).mockResolvedValue({
      last_successful_at: "2027-01-01T17:13:00+00:00",
      has_synced: true,
      timezone: "Europe/Oslo",
    });
    jest.mocked(api.getSyncLock).mockResolvedValue({
      lock_name: "garmin_sync",
      locked: false,
      owner: null,
    });
    jest.mocked(api.syncNewActivities).mockReset();
    jest.mocked(api.getSyncStatus).mockReset();
  });

  it("viser siste synkronisering i Oslo-tid", async () => {
    renderBar();
    expect(await screen.findByText("Sist synkronisert: fredag 1. januar 2027 kl. 18:13")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Synkroniser nå" })).toBeEnabled();
  });

  it("sier fra når ingen synkronisering er registrert", async () => {
    jest.mocked(api.getLastSync).mockResolvedValue({
      last_successful_at: null,
      has_synced: false,
      timezone: "Europe/Oslo",
    });
    renderBar();
    expect(await screen.findByText("Ingen synkronisering er registrert ennå.")).toBeInTheDocument();
  });

  it("starter synk, hindrer dobbeltklikk og oppdaterer tidspunktet", async () => {
    jest.mocked(api.syncNewActivities).mockResolvedValue({ job_id: "job-1" });
    jest.mocked(api.getSyncStatus).mockResolvedValue({
      job_id: "job-1",
      status: "completed",
      is_active: false,
    });
    jest.mocked(api.getLastSync)
      .mockResolvedValueOnce({
        last_successful_at: "2027-01-01T17:13:00+00:00",
        has_synced: true,
        timezone: "Europe/Oslo",
      })
      .mockResolvedValue({
        last_successful_at: "2027-01-01T18:00:00+00:00",
        has_synced: true,
        timezone: "Europe/Oslo",
      });

    renderBar();
    const button = await screen.findByRole("button", { name: "Synkroniser nå" });
    fireEvent.click(button);
    fireEvent.click(button);

    expect(await screen.findByText(/Synkroniseringen er fullført/)).toBeInTheDocument();
    expect(api.syncNewActivities).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("Sist synkronisert: fredag 1. januar 2027 kl. 19:00")).toBeInTheDocument();
  });

  it("venter på en synk som allerede kjører før ny henting", async () => {
    jest.mocked(api.getSyncLock)
      .mockResolvedValueOnce({ lock_name: "garmin_sync", locked: true, owner: "health-1" })
      .mockResolvedValue({ lock_name: "garmin_sync", locked: false, owner: null });
    jest.mocked(api.getSyncStatus)
      .mockResolvedValueOnce({ job_id: "health-1", status: "completed", is_active: false })
      .mockResolvedValue({ job_id: "job-3", status: "completed", is_active: false });
    jest.mocked(api.syncNewActivities).mockResolvedValue({ job_id: "job-3" });
    renderBar();
    fireEvent.click(await screen.findByRole("button", { name: "Synkroniser nå" }));
    expect(await screen.findByText(/Synkroniseringen er fullført/)).toBeInTheDocument();
    expect(api.syncNewActivities).toHaveBeenCalledTimes(1);
  });

  it("viser norsk feil når synk ikke kan startes", async () => {
    jest.mocked(api.syncNewActivities).mockRejectedValue({
      response: { status: 503, data: { detail: "Kunne ikke starte synkronisering (database/lås-feil). Start appen på nytt og prøv igjen." } },
    });
    renderBar();
    fireEvent.click(await screen.findByRole("button", { name: "Synkroniser nå" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Kunne ikke starte synkronisering");
  });

  it("viser feil når Garmin er rate-limited", async () => {
    jest.mocked(api.syncNewActivities).mockResolvedValue({ job_id: "job-2" });
    jest.mocked(api.getSyncStatus).mockResolvedValue({
      job_id: "job-2",
      status: "failed",
      is_active: false,
      result: { sync_status: "RATE_LIMITED", error_category: "RATE_LIMITED" },
    });
    renderBar();
    fireEvent.click(await screen.findByRole("button", { name: "Synkroniser nå" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Garmin ber oss vente");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Synkroniser nå" })).toBeEnabled();
    });
  });
});
