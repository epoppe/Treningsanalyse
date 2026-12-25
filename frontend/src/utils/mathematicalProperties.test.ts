import { buildDistanceTrack, timeAtDistance, type DistanceTrackPoint } from "./activityComparisonDeltas";
import { buildSegments, segmentGainSum } from "./activityComparisonSegments";
import { comparisonTimeGain, referenceTimeLead } from "./comparisonTime";
import { distanceAtTime, prepareSamples, timeAtDistance as replayTimeAtDistance } from "./replay/replayInterpolation";
import { timeLead } from "./replay/replayGap";
import { ReplayEngine, type ReplayClock } from "./replay/replayEngine";
import { constantPacerSamples, targetFromTime } from "./replay/virtualPacer";
import type { PreparedPoint } from "./activityComparison";
import type { ReplaySample } from "@/types/replay";

function track(speeds: number[], stepM = 100): DistanceTrackPoint[] {
  const points: DistanceTrackPoint[] = [];
  let elapsed = 0;
  let distance = 0;
  points.push({ distanceM: 0, elapsed: 0, heartRate: 150, speedMps: speeds[0], altitudeM: 10, breakBefore: false });
  speeds.forEach((speed, index) => {
    const length = stepM;
    elapsed += length / speed;
    distance += length;
    points.push({
      distanceM: distance,
      elapsed,
      heartRate: 150 + index,
      speedMps: speed,
      altitudeM: 10,
      breakBefore: false,
    });
  });
  return points;
}

class FakeClock implements ReplayClock {
  current = 0;
  now() {
    return this.current;
  }
}

describe("mathematical comparison and replay properties", () => {
  it("gives zero gain for identical activities", () => {
    const reference = track([3, 3.2, 3.1, 3.4]);
    const comparison = track([3, 3.2, 3.1, 3.4]);
    const end = reference[reference.length - 1];
    expect(comparisonTimeGain(timeAtDistance(reference, end.distanceM), timeAtDistance(comparison, end.distanceM))).toBeCloseTo(0, 6);
    const segments = buildSegments(reference, comparison, end.distanceM, 100, 0);
    expect(segmentGainSum(segments)).toBeCloseTo(0, 6);
  });

  it("inverts absolute time differences when the reference is swapped", () => {
    const slow = track([3, 3, 3, 3]);
    const fast = track([4, 4, 4, 4]);
    const distance = 400;
    const gain = comparisonTimeGain(timeAtDistance(slow, distance), timeAtDistance(fast, distance));
    const swapped = comparisonTimeGain(timeAtDistance(fast, distance), timeAtDistance(slow, distance));
    expect(gain).not.toBeNull();
    expect(swapped).toBeCloseTo(-(gain as number), 6);
    expect(referenceTimeLead(timeAtDistance(fast, distance), timeAtDistance(slow, distance))).toBeCloseTo(
      -(comparisonTimeGain(timeAtDistance(fast, distance), timeAtDistance(slow, distance)) as number),
      6,
    );
    expect(timeLead(10, 16)).toBe(referenceTimeLead(10, 16));
  });

  it("sums segment gains to the total time gain", () => {
    const reference = track([3.1, 3.4, 3.0, 3.6, 3.2]);
    const comparison = track([3.3, 3.1, 3.5, 3.2, 3.4]);
    const end = Math.min(reference[reference.length - 1].distanceM, comparison[comparison.length - 1].distanceM);
    const segments = buildSegments(reference, comparison, end, 100, 0);
    const total = comparisonTimeGain(timeAtDistance(reference, end), timeAtDistance(comparison, end));
    expect(segmentGainSum(segments)).toBeCloseTo(total as number, 5);
  });

  it("keeps accumulated replay time and GPS-normalized distance monotonic", () => {
    const points: PreparedPoint[] = [
      { elapsed: 0, distanceM: 0, heartRate: 140, speedKmh: 10, altitudeM: 10 },
      { elapsed: 10, distanceM: 30, heartRate: 141, speedKmh: 10, altitudeM: 10 },
      { elapsed: 20, distanceM: 28, heartRate: 142, speedKmh: 10, altitudeM: 10 },
      { elapsed: 30, distanceM: 70, heartRate: 143, speedKmh: 10, altitudeM: 10 },
      { elapsed: 40, distanceM: 110, heartRate: 144, speedKmh: 10, altitudeM: 10 },
    ];
    const normalized = buildDistanceTrack(points);
    for (let index = 1; index < normalized.length; index += 1) {
      expect(normalized[index].elapsed).toBeGreaterThanOrEqual(normalized[index - 1].elapsed);
      expect(normalized[index].distanceM).toBeGreaterThanOrEqual(normalized[index - 1].distanceM);
    }
  });

  it("finishes a virtual competitor at the exact target time", () => {
    const target = targetFromTime(600, 126)!;
    const samples = constantPacerSamples(target, 7);
    expect(samples[samples.length - 1].elapsedSeconds).toBe(126);
    expect(samples[samples.length - 1].distanceMeters).toBeCloseTo(600, 6);
    expect(replayTimeAtDistance(samples, 600)).toBeCloseTo(126, 6);
  });

  it("does not change underlying performance when playback speed changes", () => {
    const samples: ReplaySample[] = prepareSamples([
      sample(0, 0),
      sample(100, 400),
    ]);
    const clock = new FakeClock();
    const engine = new ReplayEngine(clock);
    engine.load(100, 1);
    engine.seek(40);
    const before = distanceAtTime(samples, engine.playbackTime);
    engine.setSpeed(10);
    expect(engine.playbackTime).toBe(40);
    expect(distanceAtTime(samples, engine.playbackTime)).toBeCloseTo(before as number, 6);
  });

  it("does not shift time while playback is paused", () => {
    const clock = new FakeClock();
    const engine = new ReplayEngine(clock);
    engine.load(200, 5);
    engine.play();
    clock.current = 2000;
    engine.tick();
    engine.pause();
    const paused = engine.playbackTime;
    clock.current = 20_000;
    engine.tick();
    expect(engine.playbackTime).toBeCloseTo(paused, 6);
  });

  it("matches continuous playback when seeking to a future time", () => {
    const clock = new FakeClock();
    const played = new ReplayEngine(clock);
    played.load(80, 1);
    played.play();
    clock.current = 25_000;
    played.tick();

    const seeked = new ReplayEngine(new FakeClock());
    seeked.load(80, 1);
    seeked.seek(25);
    expect(seeked.playbackTime).toBeCloseTo(played.playbackTime, 6);
  });

  it("keeps 7B.4 and 7B.8 conclusions after converting perspective", () => {
    const referenceTime = 310;
    const comparisonTime = 295;
    const gain = comparisonTimeGain(referenceTime, comparisonTime);
    const lead = referenceTimeLead(referenceTime, comparisonTime);
    expect(gain).toBe(15);
    expect(lead).toBe(-15);
    expect(lead).toBe(-(gain as number));
  });
});

function sample(elapsed: number, distance: number): ReplaySample {
  return {
    elapsedSeconds: elapsed,
    movingSeconds: elapsed,
    distanceMeters: distance,
    latitude: 60,
    longitude: 10,
    elevation: 10,
    speedMps: elapsed > 0 ? distance / elapsed : 0,
    heartRate: 150,
    cadence: 170,
    power: null,
    qualityFlags: [],
  };
}
