import { prepareComparisonPoints, type PreparedPoint } from "./activityComparison";
import {
  buildDistanceTrack,
  buildPairDeltas,
  commonDistanceMeters,
  sharedCommonDistanceMeters,
  timeAtDistance,
} from "./activityComparisonDeltas";
import { buildSegments, segmentGainSum } from "./activityComparisonSegments";
import { buildQualityReport, classifyComparison, summarizePair } from "./activityComparisonSummary";

function samples(
  distanceM: number,
  durationS: number,
  heartRate: number | null,
  options?: { stepS?: number; gapAtM?: number; missingHrFromM?: number; altitude?: number },
): PreparedPoint[] {
  const stepS = options?.stepS ?? 1;
  const speed = distanceM / durationS;
  const count = Math.round(durationS / stepS);
  const points: PreparedPoint[] = [];
  for (let index = 0; index <= count; index += 1) {
    const elapsed = index * stepS;
    const distance = Math.min(distanceM, speed * elapsed);
    if (options?.gapAtM !== undefined && distance > options.gapAtM && distance < options.gapAtM + speed * 12) {
      continue;
    }
    points.push({
      elapsed,
      distanceM: distance,
      heartRate: options?.missingHrFromM !== undefined && distance >= options.missingHrFromM ? null : heartRate,
      speedKmh: speed * 3.6,
      altitudeM: options?.altitude ?? 40,
    });
  }
  return points;
}

describe("comparison deltas", () => {
  it("returns zero deltas for identical activities", () => {
    const points = samples(10000, 3000, 150);
    const track = buildDistanceTrack(points);
    const result = buildPairDeltas("a", "b", track, track, 0);
    expect(result?.endGain).toBeCloseTo(0, 5);
    expect(result?.samples.every((sample) => sample.hrDelta === 0 || sample.hrDelta === null)).toBe(true);
  });

  it("reports +120 seconds when the comparison runs 10 km in 48 minutes", () => {
    const reference = buildDistanceTrack(samples(10000, 3000, 150));
    const comparison = buildDistanceTrack(samples(10000, 2880, 145));
    const result = buildPairDeltas("ref", "cmp", reference, comparison, 0);
    expect(result?.endGain).toBeCloseTo(120, 0);
    const paces = result?.samples.map((sample) => sample.paceDelta).filter((value): value is number => value !== null) ?? [];
    const meanPace = paces.reduce((sum, value) => sum + value, 0) / paces.length;
    expect(meanPace).toBeCloseTo(-12, 0);
    const hrs = result?.samples.map((sample) => sample.hrDelta).filter((value): value is number => value !== null) ?? [];
    expect(hrs.every((value) => value === -5)).toBe(true);
  });

  it("reverses absolute deltas and recomputes percentage against the new reference", () => {
    const slower = buildDistanceTrack(samples(10000, 3000, 150));
    const faster = buildDistanceTrack(samples(10000, 2880, 145));
    const forward = buildPairDeltas("slow", "fast", slower, faster, 100);
    const reverse = buildPairDeltas("fast", "slow", faster, slower, 100);
    expect(forward?.endGain).toBeCloseTo(-(reverse?.endGain ?? 0), 0);
    const forwardPct = forward?.samples.map((sample) => sample.efficiencyDeltaPct).find((value) => value !== null);
    const reversePct = reverse?.samples.map((sample) => sample.efficiencyDeltaPct).find((value) => value !== null);
    expect(forwardPct).not.toBeNull();
    expect(reversePct).not.toBeNull();
    expect(Math.sign(forwardPct as number)).toBe(-Math.sign(reversePct as number));
  });

  it("uses the shorter activity as the common distance", () => {
    const longer = buildDistanceTrack(samples(10000, 3000, 150));
    const shorter = buildDistanceTrack(samples(8400, 2520, 150));
    expect(commonDistanceMeters(longer, shorter)).toBeCloseTo(8400, 0);
    const result = buildPairDeltas("long", "short", longer, shorter, 0);
    expect(result?.commonDistanceM).toBeCloseTo(8400, 0);
  });

  it("does not invent zero heart rate when pulse is missing", () => {
    const reference = buildDistanceTrack(samples(2000, 600, 150));
    const comparison = buildDistanceTrack(samples(2000, 600, 150, { missingHrFromM: 800 }));
    const result = buildPairDeltas("ref", "cmp", reference, comparison, 0);
    const missing = result?.samples.filter((sample) => sample.distanceM >= 900) ?? [];
    expect(missing.length).toBeGreaterThan(0);
    expect(missing.every((sample) => sample.comparisonHr === null && sample.hrDelta === null)).toBe(true);
    expect(result?.hrDeltaSeries.y.some((value) => value === null)).toBe(true);
  });

  it("rejects extreme pace caused by a sudden distance jump", () => {
    const reference = samples(2000, 600, 150);
    const spiked = samples(2000, 600, 150);
    const jump = spiked.find((point) => (point.distanceM ?? 0) >= 1000);
    if (jump) jump.distanceM = (jump.distanceM ?? 0) + 400;
    const result = buildPairDeltas("ref", "cmp", buildDistanceTrack(reference), buildDistanceTrack(spiked), 0);
    const paces = result?.samples.map((sample) => sample.comparisonPace).filter((value): value is number => value !== null) ?? [];
    expect(paces.every((pace) => pace >= 120 && pace <= 1200)).toBe(true);
  });

  it("includes pause time in passage time without inventing distance", () => {
    const steady = samples(1000, 300, 150);
    const paused = samples(1000, 300, 150).flatMap((point) => {
      if (point.distanceM !== 500) return [point];
      return [point, { ...point, elapsed: point.elapsed + 20, speedKmh: 0 }];
    }).map((point, index, all) => (
      point.distanceM !== null && point.distanceM > 500
        ? { ...point, elapsed: point.elapsed + 20 }
        : point
    ));
    const pausedTrack = buildDistanceTrack(paused);
    const steadyTrack = buildDistanceTrack(steady);
    expect(timeAtDistance(pausedTrack, 800)).toBeGreaterThan((timeAtDistance(steadyTrack, 800) ?? 0) + 15);
    expect(pausedTrack[pausedTrack.length - 1].distanceM).toBeCloseTo(1000, 0);
  });

  it("marks an incomplete last segment and keeps segment gains aligned with accumulated gain", () => {
    const reference = buildDistanceTrack(samples(2500, 750, 150));
    const comparison = buildDistanceTrack(samples(2500, 720, 148));
    const result = buildPairDeltas("ref", "cmp", reference, comparison, 0);
    const segments = buildSegments(reference, comparison, result?.commonDistanceM ?? 0, 1000, 0);
    expect(segments.at(-1)?.incomplete).toBe(true);
    expect(segments.at(-1)?.lengthM).toBeCloseTo(500, 0);
    expect(segmentGainSum(segments)).toBeCloseTo(result?.endGain ?? 0, 0);
  });

  it("compares five activities on one shared distance", () => {
    const tracks = [3000, 2940, 2880, 3060, 2910].map((duration, index) => buildDistanceTrack(samples(8000 + index * 200, duration, 150 - index)));
    const shared = sharedCommonDistanceMeters(tracks);
    expect(shared).toBeCloseTo(8000, 0);
    const pairs = tracks.slice(1).map((track, index) => buildPairDeltas("ref", `c${index}`, tracks[0], track, 0, shared));
    expect(pairs).toHaveLength(4);
    expect(pairs.every((pair) => pair?.commonDistanceM === shared)).toBe(true);
  });

  it("keeps long gaps visible instead of interpolating across them", () => {
    const reference = buildDistanceTrack(samples(3000, 900, 150));
    const comparison = buildDistanceTrack(samples(3000, 900, 148, { gapAtM: 1200 }));
    expect(comparison.some((point) => point.breakBefore)).toBe(true);
    const result = buildPairDeltas("ref", "cmp", reference, comparison, 0);
    expect(result?.timeGainSeries.y.includes(null)).toBe(true);
    expect(result?.hrDeltaSeries.y.includes(null)).toBe(true);
  });

  it("treats missing temperature as unknown and avoids NaN", () => {
    const track = buildDistanceTrack(samples(1000, 300, 150));
    const report = buildQualityReport([
      { id: "ref", label: "Referanse", distanceM: 1000, temperatureC: null, ascentM: null, activityType: "running", track, pointsMissingHrShare: null, pauseSeconds: 0 },
      { id: "cmp", label: "Andre", distanceM: 1000, temperatureC: 12, ascentM: 20, activityType: "running", track, pointsMissingHrShare: null, pauseSeconds: 0 },
    ], "ref", 1000);
    expect(report.warnings.some((warning) => warning.includes("ukjent"))).toBe(true);
    expect(report.routeNote).toBe("Rutelikhet er ikke verifisert.");
    const result = buildPairDeltas("ref", "cmp", track, track, 100);
    const summary = summarizePair(result!, buildSegments(track, track, 1000, 1000, 100), track, track);
    expect(Number.isNaN(summary.timeGain ?? 0)).toBe(false);
    expect(classifyComparison(null, null, null)).toBe("insufficient_data");
    expect(classifyComparison(0, 0, 0)).toBe("no_clear_difference");
    expect(classifyComparison(-8, -4, 40)).toBe("faster_lower_hr");
    expect(classifyComparison(-8, 0, 40)).toBe("faster_same_hr");
    expect(classifyComparison(-8, 5, 40)).toBe("faster_higher_hr");
    expect(classifyComparison(0, -4, 0)).toBe("same_pace_lower_hr");
    expect(classifyComparison(0, 5, 0)).toBe("same_pace_higher_hr");
    expect(classifyComparison(8, -4, -40)).toBe("slower_lower_hr");
    expect(classifyComparison(8, 0, -40)).toBe("slower_same_hr");
    expect(classifyComparison(8, 5, -40)).toBe("slower_higher_hr");
  });

  it("prepares altitude from existing FIT records", () => {
    const points = prepareComparisonPoints([
      { timestamp: "2024-01-01T08:00:00Z", distance: 0, heart_rate: 140, speed: 3, altitude: 12 },
      { timestamp: "2024-01-01T08:00:01Z", distance: 10, heart_rate: 141, speed: 3, altitude: 13 },
    ], "2024-01-01T08:00:00Z");
    expect(points[1].altitudeM).toBe(13);
  });
});
