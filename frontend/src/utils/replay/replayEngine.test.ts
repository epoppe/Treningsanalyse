import { distanceAtTime, pointAtTime, prepareSamples, timeAtDistance } from "./replayInterpolation";
import { distanceLead, timeLead } from "./replayGap";
import { ReplayEngine, type ReplayClock } from "./replayEngine";
import { constantPacerSamples, targetFromTime } from "./virtualPacer";
import { historicalPacingSamples, splitStrategySamples } from "./pacingStrategies";
import { HALF_MARATHON_METERS, type ReplaySample } from "@/types/replay";
import { customSplitSamples } from "./pacingStrategies";
import { recordedParticipant, samplesForBasis } from "./replayParticipants";
import { requiredPace } from "./replayGap";

function constantRunner(distance: number, duration: number): ReplaySample[] {
  return prepareSamples([
    sample(0, 0, 59.9, 10.7),
    sample(duration, distance, 59.91, 10.71),
  ]);
}

function sample(elapsed: number, distance: number, lat: number | null, lon: number | null, hr: number | null = 150): ReplaySample {
  return {
    elapsedSeconds: elapsed,
    movingSeconds: elapsed,
    distanceMeters: distance,
    latitude: lat,
    longitude: lon,
    elevation: 10,
    speedMps: elapsed > 0 ? distance / elapsed : 0,
    heartRate: hr,
    cadence: 170,
    power: null,
    qualityFlags: [],
  };
}

class FakeClock implements ReplayClock {
  current = 0;
  now() {
    return this.current;
  }
}

describe("replay math", () => {
  it("does not mark a sample without coordinates as a known GPS position", () => {
    const samples = prepareSamples([
      sample(0, 0, null, null),
      sample(60, 100, null, null),
    ]);
    expect(pointAtTime(samples, 0)?.gpsKnown).toBe(false);
    expect(pointAtTime(samples, 30)?.gpsKnown).toBe(false);
  });

  it("matches test A for distance and time gaps", () => {
    const a = constantRunner(10000, 3000);
    const b = constantRunner(10000, 2880);
    expect(distanceAtTime(a, 1440)).toBeCloseTo(4800, 6);
    expect(distanceAtTime(b, 1440)).toBeCloseTo(5000, 6);
    expect(distanceLead(distanceAtTime(b, 1440), distanceAtTime(a, 1440))).toBeCloseTo(200, 6);
    expect(timeAtDistance(a, 5000)).toBeCloseTo(1500, 6);
    expect(timeAtDistance(b, 5000)).toBeCloseTo(1440, 6);
    expect(timeLead(timeAtDistance(b, 5000), timeAtDistance(a, 5000))).toBeCloseTo(60, 6);
    expect(timeLead(2880, 3000)).toBe(120);
  });

  it("matches 600 m and half marathon pacers", () => {
    const six = targetFromTime(600, 120)!;
    const samples = constantPacerSamples(six);
    expect(distanceAtTime(samples, 60)).toBeCloseTo(300, 6);
    expect(distanceAtTime(samples, 100)).toBeCloseTo(500, 6);
    const half = targetFromTime(HALF_MARATHON_METERS, 6300)!;
    const halfSamples = constantPacerSamples(half, 15);
    expect(distanceAtTime(halfSamples, 3150)).toBeCloseTo(10548.75, 4);
    expect(distanceAtTime(halfSamples, 6300)).toBeCloseTo(21097.5, 4);
    expect(halfSamples[halfSamples.length - 1].elapsedSeconds).toBe(6300);
  });

  it("keeps a stopped runner still and uses first passage", () => {
    const samples = prepareSamples([
      sample(0, 0, 60, 10),
      sample(10, 100, 60.001, 10),
      sample(40, 100, 60.001, 10),
      sample(50, 200, 60.002, 10),
    ]);
    expect(distanceAtTime(samples, 25)).toBeCloseTo(100, 6);
    expect(pointAtTime(samples, 25)?.latitude).toBeCloseTo(60.001, 6);
    expect(timeAtDistance(samples, 100)).toBeCloseTo(10, 6);
    const compressed = samples.map((item, index) => ({ ...item, movingSeconds: index < 2 ? item.elapsedSeconds : item.elapsedSeconds - 30 }));
    const moving = samplesForBasis(compressed, "moving");
    expect(moving[moving.length - 1].elapsedSeconds).toBeCloseTo(20, 6);
    expect(requiredPace(-1, 100)).toBeNull();
    expect(requiredPace(10, 0)).toBeNull();
  });

  it("does not invent heart rate across a long gap or for virtual runners", () => {
    const samples = prepareSamples([
      sample(0, 0, 60, 10, 140),
      sample(20, 80, 60.001, 10, 150),
    ]);
    expect(pointAtTime(samples, 10)?.heartRate).toBe(140);
    expect(pointAtTime(samples, 10)?.qualityFlags).toContain("GPS_GAP");
    const virtual = constantPacerSamples(targetFromTime(600, 126)!);
    expect(virtual.every((item) => item.heartRate === null && item.cadence === null && item.power === null)).toBe(true);
  });

  it("builds negative split halves and scaled historical pacing", () => {
    const negative = splitStrategySamples(21097.5, 6300, "NEGATIVE_SPLIT", 120)!;
    expect(negative[1].elapsedSeconds).toBeCloseTo(3210, 6);
    expect(negative[2].elapsedSeconds).toBeCloseTo(6300, 6);
    const positive = splitStrategySamples(1000, 240, "POSITIVE_SPLIT", 20)!;
    expect(positive[1].elapsedSeconds).toBeCloseTo(110, 6);
    const scaled = historicalPacingSamples(constantRunner(1000, 300), 270)!;
    expect(scaled[scaled.length - 1].elapsedSeconds).toBeCloseTo(270, 6);
    expect(scaled[0].heartRate).toBeNull();
  });
});

describe("replay participants and validation", () => {
  it("keeps identical activities level and rejects inconsistent splits", () => {
    const records = [
      { timestamp: "2024-01-01T10:00:00Z", distance: 0, latitude: 60, longitude: 10, heart_rate: 140, speed: 3 },
      { timestamp: "2024-01-01T10:00:10Z", distance: 40, latitude: 60.0001, longitude: 10, heart_rate: 142, speed: 4 },
    ];
    const a = recordedParticipant("1", "A", records, { reference: true });
    const b = recordedParticipant("2", "B", records);
    expect(distanceLead(distanceAtTime(a.samples, 5), distanceAtTime(b.samples, 5))).toBeCloseTo(0, 6);
    expect(customSplitSamples([{ distanceMeters: 300, timeSeconds: 60 }], 600, 120).error).toBeTruthy();
    expect(timeAtDistance(a.samples, 80)).toBeNull();
  });

  it("seeks five long series quickly", () => {
    const series = Array.from({ length: 5 }, (_, runner) => prepareSamples(
      Array.from({ length: 20000 }, (__, index) => sample(index, index * (3 + runner * 0.01), 60 + index * 1e-6, 10)),
    ));
    const probes = series.map((samples) => distanceAtTime(samples, 5000));
    expect(probes.every((value) => value !== null && Number.isFinite(value))).toBe(true);
    for (let index = 0; index < 200; index += 1) {
      series.forEach((samples) => distanceAtTime(samples, index * 50));
    }
    expect(distanceAtTime(series[0], 5000)).toBeCloseTo(probes[0] as number, 6);
  });
});

describe("replay engine clock", () => {
  it("plays 3000 s at 50x in 60 s and keeps position when speed changes", () => {
    const clock = new FakeClock();
    const engine = new ReplayEngine(clock);
    engine.load(3000, 50);
    engine.play();
    clock.current = 60_000;
    expect(engine.tick()).toBeCloseTo(3000, 6);
    expect(engine.state).toBe("FINISHED");

    const second = new ReplayEngine(clock);
    clock.current = 0;
    second.load(3000, 10);
    second.play();
    clock.current = 10_000;
    second.tick();
    const before = second.playbackTime;
    second.setSpeed(50);
    expect(second.playbackTime).toBeCloseTo(before, 6);
    clock.current = 11_000;
    second.tick();
    expect(second.playbackTime).toBeCloseTo(before + 50, 6);
  });

  it("seeks, loops and pauses without jumping from a hidden gap", () => {
    const clock = new FakeClock();
    const engine = new ReplayEngine(clock);
    engine.load(100, 1);
    engine.play();
    clock.current = 5000;
    engine.tick();
    engine.pause();
    const paused = engine.playbackTime;
    clock.current = 50_000;
    engine.tick();
    expect(engine.playbackTime).toBeCloseTo(paused, 6);
    engine.seek(20);
    expect(engine.playbackTime).toBe(20);
    engine.setLoop(10, 30);
    engine.play();
    clock.current = 61_000;
    engine.tick();
    expect(engine.playbackTime).toBeGreaterThanOrEqual(10);
    expect(engine.playbackTime).toBeLessThan(30);
  });
});
