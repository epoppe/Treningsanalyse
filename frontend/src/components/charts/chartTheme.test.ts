import { SERIES_COLORS, seriesColor, seriesDash, seriesKind, seriesShade, yearComparisonColors } from "./chartTheme";

describe("semantic chart colors", () => {
  it("keeps heart rate red regardless of series order", () => {
    expect(seriesKind("heart_rate")).toBe("heartRate");
    expect(seriesColor("heart_rate")).toBe(SERIES_COLORS.heartRate);
    expect(seriesColor("cardio.rhr_7d")).toBe(SERIES_COLORS.heartRate);
    expect(seriesColor("Puls")).toBe(SERIES_COLORS.heartRate);
    expect(SERIES_COLORS.heartRate).toBe("#dc2626");
  });

  it("maps training load, HRV, pace and body battery to distinct identities", () => {
    expect(seriesColor("fitness.ctl")).toBe(SERIES_COLORS.ctl);
    expect(seriesColor("fitness.atl")).toBe(SERIES_COLORS.atl);
    expect(seriesColor("tss")).toBe(SERIES_COLORS.tss);
    expect(SERIES_COLORS.tss).toBe("#16a34a");
    expect(seriesColor("fitness.tsb")).toBe(SERIES_COLORS.tsb);
    expect(seriesColor("cardio.hrv_7d")).toBe(SERIES_COLORS.hrv);
    expect(seriesColor("speed")).toBe(SERIES_COLORS.speed);
    expect(seriesColor("body_battery")).toBe(SERIES_COLORS.bodyBattery);
    expect(seriesColor("stress_level")).toBe(SERIES_COLORS.stress);
    expect(seriesColor("altitude")).toBe(SERIES_COLORS.elevation);
    expect(SERIES_COLORS.movingAverage).not.toBe(SERIES_COLORS.cadence);
    expect(SERIES_COLORS.movingAverage).not.toBe(SERIES_COLORS.heartRate);
    expect(SERIES_COLORS.movingAverage).not.toBe(SERIES_COLORS.stress);
  });

  it("uses shades and dash styles when several series share a metric type", () => {
    expect(seriesShade(SERIES_COLORS.heartRate, 1)).not.toBe(SERIES_COLORS.heartRate);
    expect(seriesDash(0)).toBe("");
    expect(seriesDash(1)).toBeTruthy();
  });

  it("gives year comparisons distinct hues and keeps pulse red reserved", () => {
    const twoYears = yearComparisonColors(2);
    expect(twoYears[0]).not.toBe(twoYears[1]);
    expect(new Set(yearComparisonColors(6)).size).toBe(6);
    expect(yearComparisonColors(6)).not.toContain(SERIES_COLORS.heartRate);
  });
});
