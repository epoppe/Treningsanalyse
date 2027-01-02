/**
 * @jest-environment jsdom
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { ChangeExplanation } from "@/components/changes/ChangeExplanation";

describe("ChangeExplanation", () => {
  it("shows the documented reason and before/after values", () => {
    render(
      <ChangeExplanation
        change={{
          explanation: "Resultatet er oppdatert etter at pulsdata ble hentet for tre eldre økter.",
          previous_value: 3.4,
          new_value: 3.5,
          unit: "m/s",
          comparable: true,
          cause_status: "confirmed",
          new_algorithm: "analysis-workspace-1",
        }}
      />,
    );
    expect(screen.getByText(/pulsdata ble hentet/i)).toBeTruthy();
    expect(screen.getByText(/3.4 → 3.5/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Se hva som endret seg/i }));
    expect(screen.getByText(/Bekreftet årsak/i)).toBeTruthy();
  });
});
