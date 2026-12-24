import {
  DISTANCE_LOOKUP_TOLERANCE_METERS,
  TIME_LOOKUP_TOLERANCE_SECONDS,
  buildComparisonSeries,
  buildDistanceSeries,
  distanceLookupPoints,
  lookupKeyedPoint,
  lookupPreparedPoint,
  prepareComparisonPoints,
  sameAxisRange,
} from "./activityComparison";

const start = "2024-01-01T08:00:00";

function record(offsetSeconds: number, values: Record<string, unknown>) {
  const timestamp = new Date(Date.parse(`${start}Z`) + offsetSeconds * 1000).toISOString();
  return { timestamp, ...values };
}

describe("distance comparison", () => {
  it("converts stored cumulative meters to kilometers and keeps a valid zero", () => {
    const points = prepareComparisonPoints(
      [
        record(0, { distance: 0, heart_rate: 140, speed: 3 }),
        record(1, { distance: 1000, heart_rate: 150, speed: 3 }),
      ],
      start,
    );
    const built = buildDistanceSeries(points, "heart_rate");
    expect(built.series?.x).toEqual([0, 1]);
    expect(built.usable).toBe(true);
  });

  it("does not invent distance when the field is missing or invalid", () => {
    const points = prepareComparisonPoints(
      [
        record(0, { heart_rate: 140, speed: 3 }),
        record(1, { distance: Number.NaN, heart_rate: 141 }),
        record(2, { distance: Number.POSITIVE_INFINITY, heart_rate: 142 }),
        record(3, { distance: -4, heart_rate: 143 }),
      ],
      start,
    );
    expect(points.every((point) => point.distanceM === null)).toBe(true);
    expect(buildDistanceSeries(points, "heart_rate").usable).toBe(false);
  });

  it("keeps the first sample when distance repeats during a stop", () => {
    const points = prepareComparisonPoints(
      [
        record(0, { distance: 0, heart_rate: 140, speed: 3 }),
        record(1, { distance: 500, heart_rate: 150, speed: 3 }),
        record(2, { distance: 500, heart_rate: 130, speed: 0 }),
        record(3, { distance: 500, heart_rate: 120, speed: 0 }),
        record(4, { distance: 800, heart_rate: 148, speed: 3 }),
      ],
      start,
    );
    const built = buildDistanceSeries(points, "heart_rate");
    expect(built.series?.x.filter((value, index, all) => all.indexOf(value) === index)).toEqual([0, 0.5, 0.8]);
    const atStop = built.series?.x.indexOf(0.5) ?? -1;
    expect(built.series?.y[atStop]).toBe(150);
    expect(lookupPreparedPoint(points, "distance", 500)?.heartRate).toBe(150);
  });

  it("clamps a small regression and stops the series after a large reset", () => {
    const small = prepareComparisonPoints(
      [
        record(0, { distance: 0, heart_rate: 140, speed: 3 }),
        record(1, { distance: 100, heart_rate: 141, speed: 3 }),
        record(2, { distance: 97, heart_rate: 142, speed: 3 }),
        record(3, { distance: 140, heart_rate: 143, speed: 3 }),
      ],
      start,
    );
    const smallSeries = buildDistanceSeries(small, "heart_rate");
    expect(smallSeries.series?.x.at(-1)).toBeCloseTo(0.14);
    expect(smallSeries.truncated).toBe(false);

    const reset = prepareComparisonPoints(
      [
        record(0, { distance: 0, heart_rate: 140, speed: 3 }),
        record(1, { distance: 400, heart_rate: 145, speed: 3 }),
        record(2, { distance: 20, heart_rate: 146, speed: 3 }),
        record(3, { distance: 80, heart_rate: 147, speed: 3 }),
      ],
      start,
    );
    const resetSeries = buildDistanceSeries(reset, "heart_rate");
    expect(resetSeries.truncated).toBe(true);
    expect(resetSeries.series?.x.at(-1)).toBeCloseTo(0.4);
  });

  it("breaks distance lines across time gaps over five seconds and missing points", () => {
    const points = prepareComparisonPoints(
      [
        record(0, { distance: 0, heart_rate: 140, speed: 3 }),
        record(2, { distance: 10, heart_rate: 141, speed: 3 }),
        record(12, { distance: 40, heart_rate: 142, speed: 3 }),
        record(13, { heart_rate: 143, speed: 3 }),
        record(14, { distance: 50, heart_rate: 144, speed: 3 }),
      ],
      start,
    );
    const built = buildDistanceSeries(points, "heart_rate");
    expect(built.series?.y).toContain(null);
  });

  it("keeps chronological time order and does not sort the time series by distance", () => {
    const built = buildComparisonSeries(
      [
        record(2, { distance: 5, heart_rate: 142 }),
        record(0, { distance: 20, heart_rate: 140 }),
      ],
      start,
      "heart_rate",
    );
    expect(built.series?.x).toEqual([0, 2]);
  });

  it("finds the nearest point within tolerance and returns nothing outside it", () => {
    const points = prepareComparisonPoints(
      [
        record(0, { distance: 0, heart_rate: 140, speed: 0 }),
        record(10, { distance: 1000, heart_rate: 150, speed: 3 }),
      ],
      start,
    );
    expect(lookupPreparedPoint(points, "time", 1)?.heartRate).toBe(140);
    expect(lookupPreparedPoint(points, "time", TIME_LOOKUP_TOLERANCE_SECONDS + 3)).toBeNull();
    expect(lookupPreparedPoint(points, "distance", 1000 + DISTANCE_LOOKUP_TOLERANCE_METERS)?.heartRate).toBe(150);
    expect(lookupPreparedPoint(points, "distance", 1000 + DISTANCE_LOOKUP_TOLERANCE_METERS + 1)).toBeNull();
  });

  it("looks up a long series with binary search on a prepared key", () => {
    const records = Array.from({ length: 10000 }, (_, index) => record(index, {
      distance: index * 2,
      heart_rate: 140,
      speed: 3,
    }));
    const points = prepareComparisonPoints(records, start);
    const keyed = distanceLookupPoints(points);
    const started = Date.now();
    let hits = 0;
    for (let index = 0; index < 1000; index += 1) {
      if (lookupKeyedPoint(keyed, "distance", 12000)?.distanceM === 12000) hits += 1;
    }
    expect(hits).toBe(1000);
    expect(Date.now() - started).toBeLessThan(50);
    expect(buildDistanceSeries(points, "speed").series?.y).toHaveLength(10000);
  });

  it("keeps zero speed and omits pace-relevant gaps when heart rate is missing", () => {
    const points = prepareComparisonPoints(
      [
        record(0, { distance: 0, heart_rate: null, speed: 0 }),
        record(1, { distance: 20, heart_rate: null, speed: 3 }),
      ],
      start,
    );
    const speed = buildDistanceSeries(points, "speed");
    expect(speed.series?.y[0]).toBe(0);
    expect(buildDistanceSeries(points, "heart_rate").series).toBeNull();
  });

  it("prepares and looks up five long series without a linear scan", () => {
    const started = Date.now();
    const series = Array.from({ length: 5 }, (_, seriesIndex) => {
      const records = Array.from({ length: 10000 }, (_, index) => record(index, {
        distance: index * 2,
        heart_rate: 140 + seriesIndex,
        speed: 3,
      }));
      const points = prepareComparisonPoints(records, start);
      return { points, keyed: distanceLookupPoints(points) };
    });
    let hits = 0;
    for (const item of series) {
      for (let index = 0; index < 200; index += 1) {
        if (lookupKeyedPoint(item.keyed, "distance", 12000)?.distanceM === 12000) hits += 1;
      }
      expect(buildDistanceSeries(item.points, "heart_rate").series?.x).toHaveLength(10000);
    }
    expect(hits).toBe(1000);
    expect(Date.now() - started).toBeLessThan(10000);

    const lookupStarted = Date.now();
    let lookupHits = 0;
    for (const item of series) {
      for (let index = 0; index < 200; index += 1) {
        if (lookupKeyedPoint(item.keyed, "distance", 12000)?.distanceM === 12000) lookupHits += 1;
      }
    }
    expect(lookupHits).toBe(1000);
    expect(Date.now() - lookupStarted).toBeLessThan(250);
  });

  it("treats identical zoom ranges as the same interval", () => {
    expect(sameAxisRange([1, 2], [1, 2])).toBe(true);
    expect(sameAxisRange([1, 2], [1, 3])).toBe(false);
    expect(sameAxisRange(null, null)).toBe(true);
  });
});
