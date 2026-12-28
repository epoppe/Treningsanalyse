import { fireEvent, render, screen } from "@testing-library/react";
import AppShell from "@/components/navigation/AppShell";

let pathname = "/";

jest.mock("next/navigation", () => ({
  usePathname: () => pathname,
}));

describe("AppShell", () => {
  beforeEach(() => {
    pathname = "/";
  });

  it("renders primary navigation with accessible labels", () => {
    render(
      <AppShell>
        <p>Innhold</p>
      </AppShell>,
    );
    expect(screen.getByRole("navigation", { name: "Hovednavigasjon" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Mobilnavigasjon" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "I dag" }).length).toBeGreaterThan(0);
    expect(screen.getByText("Innhold")).toBeInTheDocument();
  });

  it("markerer Analyse som aktivt hovedområde på rekordsiden", () => {
    pathname = "/analyse/form";
    render(
      <AppShell>
        <p>Rekorder</p>
      </AppShell>,
    );
    screen.getAllByRole("link", { name: "Analyse" }).forEach((link) => {
      expect(link).toHaveAttribute("aria-current", "page");
    });
    screen.getAllByRole("button", { name: "Mer" }).forEach((button) => {
      expect(button).not.toHaveAttribute("aria-current", "page");
    });
  });

  it("åpner og lukker mobilmenyen og returnerer fokus", () => {
    render(
      <AppShell>
        <p>Innhold</p>
      </AppShell>,
    );
    const more = screen.getAllByRole("button", { name: "Mer" }).find((button) => button.getAttribute("aria-controls") === "mobile-more-menu") as HTMLButtonElement;
    fireEvent.click(more);
    expect(screen.getByRole("dialog", { name: "Mer" })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Mer" })).not.toBeInTheDocument();
    expect(more).toHaveFocus();
  });
});
