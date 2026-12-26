import { economyChartSummary } from "./runningEconomyChartSummary";

describe("economyChartSummary", () => {
  it("finner min, maks og siste trendverdi", () => {
    const summary = economyChartSummary([
      { date: "jan", economy: 6.2, movingAverage: 6.0 },
      { date: "feb", economy: null, movingAverage: 6.1 },
      { date: "mar", economy: 5.4, movingAverage: 5.9 },
      { date: "apr", economy: 7.1, movingAverage: 6.2 },
    ]);

    expect(summary.min).toEqual({ value: 5.4, date: "mar" });
    expect(summary.max).toEqual({ value: 7.1, date: "apr" });
    expect(summary.latestTrend).toEqual({ value: 6.2, date: "apr" });
  });

  it("bruker siste trendpunkt selv om siste periode mangler økonomi", () => {
    const summary = economyChartSummary([
      { date: "mai", economy: 6.0, movingAverage: 6.0 },
      { date: "jun", economy: null, movingAverage: 6.05 },
    ]);

    expect(summary.latestTrend).toEqual({ value: 6.05, date: "jun" });
  });
});
