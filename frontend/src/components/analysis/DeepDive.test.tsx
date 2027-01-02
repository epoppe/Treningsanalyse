import { fireEvent, render, screen } from "@testing-library/react";
import { DeepDive } from "./DeepDive";

const mounts: string[] = [];

function Heavy() {
  mounts.push("heavy");
  return <div>Tung analyse</div>;
}

describe("DeepDive", () => {
  beforeEach(() => {
    mounts.length = 0;
  });

  it("starter ikke innhold før panelet åpnes, og beholder det etterpå", () => {
    render(
      <DeepDive title="Fordypning">
        <Heavy />
      </DeepDive>,
    );
    expect(screen.queryByText("Tung analyse")).not.toBeInTheDocument();
    expect(mounts).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Åpne Fordypning" }));
    expect(screen.getByText("Tung analyse")).toBeInTheDocument();
    expect(mounts).toEqual(["heavy"]);

    fireEvent.click(screen.getByRole("button", { name: "Skjul Fordypning" }));
    expect(screen.getByText("Tung analyse")).not.toBeVisible();
    expect(mounts).toEqual(["heavy"]);

    fireEvent.click(screen.getByRole("button", { name: "Åpne Fordypning" }));
    expect(screen.getByText("Tung analyse")).toBeVisible();
    expect(mounts).toEqual(["heavy"]);
  });
});
