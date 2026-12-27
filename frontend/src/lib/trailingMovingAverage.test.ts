import { trailingTimeMovingAverage } from "./trailingMovingAverage";

describe("trailingTimeMovingAverage", () => {
  it("averages only the sessions inside the trailing window", () => {
    const averages = trailingTimeMovingAverage(
      [
        { date: "2026-01-01T08:00:00", value: 1 },
        { date: "2026-01-10T08:00:00", value: 3 },
        { date: "2026-02-10T08:00:00", value: 5 },
      ],
      28,
    );

    expect(averages[0]).toBe(1);
    expect(averages[1]).toBe(2);
    expect(averages[2]).toBe(5);
  });

  it("skips missing values and returns null when the window is empty", () => {
    const averages = trailingTimeMovingAverage(
      [
        { date: "2026-03-01T08:00:00", value: null },
        { date: "2026-03-02T08:00:00", value: 4 },
      ],
      28,
    );

    expect(averages[0]).toBeNull();
    expect(averages[1]).toBe(4);
  });
});
