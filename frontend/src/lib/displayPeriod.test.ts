import { dayPeriodRange, monthPeriodRange, translatePeriod } from "./displayPeriod";

describe("visningsperiode", () => {
  it("oversetter analyseperiode til søvnperiode uten å blande ordforråd", () => {
    expect(translatePeriod("90d", "month")).toBe("3m");
    expect(translatePeriod("6m", "month")).toBe("6m");
    expect(translatePeriod("3m", "analysis")).toBe("90d");
  });

  it("regner datogrense fra valgt periode", () => {
    const today = new Date("2026-12-28T12:00:00");
    expect(monthPeriodRange("3m", today).end).toBe("2026-12-28");
    expect(monthPeriodRange("3m", today).start).toBe("2026-09-28");
    expect(dayPeriodRange("30d", today).start).toBe("2026-11-28");
  });
});
