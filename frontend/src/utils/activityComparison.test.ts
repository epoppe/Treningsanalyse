import {
  buildComparisonSeries,
  difference,
  formatPaceSeconds,
  formatSignedPace,
  paceLabelFromKmh,
  parseUtcMs,
  sharedAxisEnd,
  speedMpsToKmh,
} from "./activityComparison";

const start = "2024-01-01T08:00:00";

function record(offsetSeconds: number, values: Record<string, unknown>) {
  const timestamp = new Date(Date.parse(`${start}Z`) + offsetSeconds * 1000).toISOString();
  return { timestamp, ...values };
}

describe("activityComparison", () => {
  it("converts stored FIT speed from m/s to km/t once", () => {
    expect(speedMpsToKmh(3)).toBeCloseTo(10.8);
    const built = buildComparisonSeries(
      [record(0, { speed: 3, heart_rate: 140 })],
      start,
      "speed",
      { convertSpeedToKmh: true },
    );
    expect(built.series?.y[0]).toBeCloseTo(10.8);
  });

  it("formats pace and leaves zero speed unavailable", () => {
    expect(formatPaceSeconds(300)).toBe("5:00");
    expect(formatPaceSeconds(315)).toBe("5:15");
    expect(paceLabelFromKmh(12)).toBe("5:00 min/km");
    expect(paceLabelFromKmh(0)).toBe("Tempo utilgjengelig");
    expect(paceLabelFromKmh(null)).toBe("Tempo utilgjengelig");
  });

  it("computes pace and heart-rate differences without zero-filling missing values", () => {
    expect(formatSignedPace(difference(300, 315))).toBe("−0:15 min/km");
    expect(difference(148, 152)).toBe(-4);
    expect(difference(null, 152)).toBeNull();
    expect(difference(12, null)).toBeNull();
  });

  it("places series on elapsed time from activity start, not the first heart-rate sample", () => {
    const built = buildComparisonSeries(
      [
        record(30, { heart_rate: 150 }),
        record(0, { heart_rate: null, speed: 3 }),
      ],
      start,
      "heart_rate",
    );
    expect(built.series?.x[0]).toBe(0);
    expect(built.series?.y[0]).toBeNull();
    expect(built.series?.x).toContain(30);
  });

  it("keeps different activity dates on their own relative axis", () => {
    const earlier = buildComparisonSeries(
      [{ timestamp: "2023-06-01T06:00:10Z", heart_rate: 141 }],
      "2023-06-01T06:00:00",
      "heart_rate",
    );
    const later = buildComparisonSeries(
      [{ timestamp: "2024-01-09T18:00:10Z", heart_rate: 149 }],
      "2024-01-09T18:00:00",
      "heart_rate",
    );
    expect(earlier.series?.x).toEqual([10]);
    expect(later.series?.x).toEqual([10]);
  });

  it("sorts unsorted samples, drops duplicate timestamps and invalid values", () => {
    const built = buildComparisonSeries(
      [
        record(10, { heart_rate: 150 }),
        record(0, { heart_rate: 140 }),
        record(10, { heart_rate: 180 }),
        record(20, { heart_rate: Number.NaN }),
        record(30, { heart_rate: Number.POSITIVE_INFINITY }),
        { timestamp: "not-a-time", heart_rate: 160 },
      ],
      start,
      "heart_rate",
    );
    expect(built.missingTimestamps).toBe(true);
    expect(built.series?.x.filter((value, index, all) => all.indexOf(value) === index)).toEqual(
      expect.arrayContaining([0, 10, 20, 30]),
    );
    const atTen = built.series?.x.indexOf(10) ?? -1;
    expect(built.series?.y[atTen]).toBe(150);
    expect(built.series?.y).toContain(null);
  });

  it("breaks the line across large gaps and does not pad a shorter series", () => {
    const shorter = buildComparisonSeries(
      [record(0, { heart_rate: 140 }), record(20, { heart_rate: 145 })],
      start,
      "heart_rate",
    );
    const longer = buildComparisonSeries(
      [record(0, { heart_rate: 138 }), record(40, { heart_rate: 142 })],
      start,
      "heart_rate",
    );
    expect(shorter.series?.y).toContain(null);
    expect(shorter.series?.x.at(-1)).toBe(20);
    expect(longer.series?.x.at(-1)).toBe(40);
    expect(sharedAxisEnd([shorter.series, longer.series])).toBe(40);
    expect(shorter.series?.y).not.toContain(0);
  });

  it("reports missing pulse or speed without inventing zeros", () => {
    const noPulse = buildComparisonSeries(
      [record(0, { speed: 3 }), record(1, { speed: 3.1 })],
      start,
      "heart_rate",
    );
    const noSpeed = buildComparisonSeries(
      [record(0, { heart_rate: 140 })],
      start,
      "speed",
      { convertSpeedToKmh: true },
    );
    expect(noPulse.series).toBeNull();
    expect(noPulse.missingValues).toBe(true);
    expect(noSpeed.series).toBeNull();
  });

  it("treats naive timestamps as UTC", () => {
    expect(parseUtcMs("2024-01-01T08:00:00")).toBe(Date.parse("2024-01-01T08:00:00Z"));
  });
});
