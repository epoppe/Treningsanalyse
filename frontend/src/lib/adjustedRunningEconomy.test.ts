import {
  gradeAndTemperatureAdjustedEconomy,
  heatAdjustedSpeedMps,
  observedRunningEconomy,
} from "./adjustedRunningEconomy";
import type { Activity } from "@/types";

const base: Activity = {
  activityId: "1",
  startTimeLocal: "2026-06-01T08:00:00",
  averageSpeed: 3,
  averageHR: 150,
  avgGradeAdjustedSpeed: 3.2,
  temperature: 12,
};

describe("adjustedRunningEconomy", () => {
  it("beholder stigningsjustert fart ved og under 18 grader", () => {
    expect(heatAdjustedSpeedMps(3.2, 18)).toBe(3.2);
    expect(heatAdjustedSpeedMps(3.2, 4)).toBe(3.2);
  });

  it("legger tilbake varmetap over 18 grader", () => {
    expect(heatAdjustedSpeedMps(3, 28)).toBeCloseTo(3 / 0.9, 6);
    expect(heatAdjustedSpeedMps(3, 40)).toBeCloseTo(3 / 0.85, 6);
  });

  it("bruker stigningsjustert fart og temperatur, ikke rå fart", () => {
    const observed = observedRunningEconomy(base);
    const adjusted = gradeAndTemperatureAdjustedEconomy(base);
    expect(observed).toBeCloseTo((3 * 3.6 / 150) * 100, 6);
    expect(adjusted).toBeCloseTo((3.2 * 3.6 / 150) * 100, 6);
  });

  it("utelater økter uten stigningsjustert fart eller temperatur", () => {
    expect(gradeAndTemperatureAdjustedEconomy({ ...base, avgGradeAdjustedSpeed: null })).toBeNull();
    expect(gradeAndTemperatureAdjustedEconomy({ ...base, temperature: null })).toBeNull();
  });

  it("utelater urimelig avvik mellom stigningsjustert og registrert fart", () => {
    expect(gradeAndTemperatureAdjustedEconomy({ ...base, avgGradeAdjustedSpeed: 12 })).toBeNull();
    expect(gradeAndTemperatureAdjustedEconomy({ ...base, avgGradeAdjustedSpeed: 1.2 })).toBeNull();
  });
});
