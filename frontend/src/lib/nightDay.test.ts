import { formatMaybe, nearestSample, nightDayHref, splitOnGaps } from "./nightDay";

describe("natt og døgn", () => {
  it("bygger direkte lenke med dato og modus", () => {
    expect(nightDayHref("night", "2026-11-29")).toBe("/analyse/restitusjon?visning=natt&date=2026-11-29");
    expect(nightDayHref("day", "2026-11-30", { spor: "steps" })).toBe("/analyse/restitusjon?visning=dogn&date=2026-11-30&spor=steps");
  });

  it("viser gyldig null som null og manglende verdi som manglende", () => {
    expect(formatMaybe(0)).toBe("0");
    expect(formatMaybe(null)).toBe("Mangler");
  });

  it("bruker faktisk måletid og utelater måling som ligger for langt unna", () => {
    const points = [{ t: 1_000, v: 60 }, { t: 20_000, v: 62 }];
    expect(nearestSample(points, 1_200, 500)).toEqual({ t: 1_000, v: 60 });
    expect(nearestSample(points, 10_000, 500)).toBeNull();
  });

  it("deler serien ved lange hull", () => {
    const segments = splitOnGaps([{ t: 0, v: 1 }, { t: 1_000, v: 2 }, { t: 20_000, v: 3 }], 5_000);
    expect(segments).toHaveLength(2);
    expect(segments[1][0].v).toBe(3);
  });
});
