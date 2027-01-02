import { fireEvent, render, screen } from "@testing-library/react";
import { AnalysisFiltersBar } from "./AnalysisShell";

const replace = jest.fn();
let search = "tab=utvikling&period=90d";

jest.mock("next/navigation", () => ({
  usePathname: () => "/analyse",
  useRouter: () => ({ replace }),
  useSearchParams: () => new URLSearchParams(search),
}));

describe("AnalysisFiltersBar", () => {
  beforeEach(() => {
    replace.mockReset();
    search = "tab=utvikling&period=90d";
  });

  it("lagrer fritt valgte datoer i URL", () => {
    render(<AnalysisFiltersBar />);
    fireEvent.change(screen.getByLabelText("Fra"), { target: { value: "2026-03-01" } });
    fireEvent.change(screen.getByLabelText("Til"), { target: { value: "2026-04-15" } });
    expect(replace).toHaveBeenCalled();
    const last = String(replace.mock.calls.at(-1)?.[0] || "");
    expect(last).toContain("from=2026-03-01");
    expect(last).toContain("to=2026-04-15");
  });

  it("fjerner fritt datointervall når en fast periode velges", () => {
    search = "tab=utvikling&period=90d&from=2026-03-01&to=2026-04-15";
    render(<AnalysisFiltersBar />);
    fireEvent.click(screen.getByRole("button", { name: "28 dager" }));
    const last = String(replace.mock.calls.at(-1)?.[0] || "");
    expect(last).toContain("period=28d");
    expect(last).not.toContain("from=");
    expect(last).not.toContain("to=");
  });
});
