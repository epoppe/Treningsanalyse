import { render, screen } from "@testing-library/react";
import { WeeklyPlanStrip } from "./WeeklyPlanStrip";

describe("WeeklyPlanStrip", () => {
  it("places a midweek plan on the calendar weekdays", () => {
    render(
      <WeeklyPlanStrip
        data={{
          as_of: "2026-12-26",
          weekly_plan: {
            week_start: "2026-12-25",
            sessions: [
              { day_offset: 0, date: "2026-12-25", weekday: 4, type: "easy_run" },
              { day_offset: 1, date: "2026-12-26", weekday: 5, type: "long_run" },
              { day_offset: 2, date: "2026-12-27", weekday: 6, type: "rest" },
            ],
          },
        }}
      />,
    );

    expect(screen.getByText("Fre").parentElement).toHaveTextContent("Rolig");
    expect(screen.getByText("Lør").parentElement).toHaveTextContent("Langtur");
    expect(screen.getByText("Man").parentElement).toHaveTextContent("—");
    expect(screen.getByText("Søn").parentElement).toHaveTextContent("Hvile");
  });
});
