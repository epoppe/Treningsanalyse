import { fireEvent, render, screen } from "@testing-library/react";
import { ChartShell } from "./ChartShell";

describe("ChartShell", () => {
  it("utvider grafen og beholder innholdet", () => {
    render(
      <ChartShell title="Puls over tid">
        <p>Grafdata 90d</p>
      </ChartShell>,
    );
    expect(screen.getByText("Grafdata 90d")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Utvid graf" }));
    expect(screen.getByRole("button", { name: "Lukk utvidet graf" })).toBeInTheDocument();
    expect(screen.getByText("Grafdata 90d")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("button", { name: "Utvid graf" })).toBeInTheDocument();
  });
});
