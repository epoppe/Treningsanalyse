import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import AppShell from "@/components/navigation/AppShell";

let pathname = "/";

jest.mock("next/navigation", () => ({
  usePathname: () => pathname,
}));

jest.mock("@/utils/api", () => ({
  api: {
    getLastSync: async () => ({
      last_successful_at: "2027-01-01T17:13:00+00:00",
      has_synced: true,
      timezone: "Europe/Oslo",
    }),
    getSyncLock: async () => ({ lock_name: "garmin_sync", locked: false, owner: null }),
    syncNewActivities: jest.fn(),
    getSyncStatus: jest.fn(),
  },
}));

function renderShell(children: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AppShell>{children}</AppShell>
    </QueryClientProvider>,
  );
}

describe("AppShell", () => {
  beforeEach(() => {
    pathname = "/";
  });

  it("renders primary navigation with accessible labels", () => {
    renderShell(<p>Innhold</p>);
    expect(screen.getByRole("navigation", { name: "Hovednavigasjon" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Mobilnavigasjon" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "I dag" }).length).toBeGreaterThan(0);
    expect(screen.getByText("Innhold")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Synkroniser nå" })).toBeInTheDocument();
  });

  it("markerer Analyse som aktivt hovedområde på rekordsiden", () => {
    pathname = "/analyse/form";
    renderShell(<p>Rekorder</p>);
    screen.getAllByRole("link", { name: "Analyse" }).forEach((link) => {
      expect(link).toHaveAttribute("aria-current", "page");
    });
    screen.getAllByRole("button", { name: "Mer" }).forEach((button) => {
      expect(button).not.toHaveAttribute("aria-current", "page");
    });
  });

  it("åpner og lukker mobilmenyen og returnerer fokus", () => {
    renderShell(<p>Innhold</p>);
    const more = screen.getAllByRole("button", { name: "Mer" }).find((button) => button.getAttribute("aria-controls") === "mobile-more-menu") as HTMLButtonElement;
    fireEvent.click(more);
    expect(screen.getByRole("dialog", { name: "Mer" })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Mer" })).not.toBeInTheDocument();
    expect(more).toHaveFocus();
  });
});
