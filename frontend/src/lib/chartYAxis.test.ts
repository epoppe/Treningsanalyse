import {
  fitYDomain,
  formatChartAxisTick,
  numericValues,
  resolveYDomain,
  stackedValues,
  zeroYDomain,
} from "./chartYAxis";

describe("chartYAxis", () => {
  it("tilpasser aksen til verdiene med litt luft", () => {
    const [min, max] = fitYDomain([10, 20, 30]);
    expect(min).toBeLessThan(10);
    expect(max).toBeGreaterThan(30);
  });

  it("holder aksen på null når alle verdiene er positive eller null", () => {
    const [min, max] = fitYDomain([0, 12, 28]);
    expect(min).toBe(0);
    expect(max).toBeGreaterThan(28);
  });

  it("starter fra null når alle verdiene er positive", () => {
    const [min, max] = zeroYDomain([12, 40]);
    expect(min).toBe(0);
    expect(max).toBeGreaterThan(40);
  });

  it("beholder negative verdier når aksen starter fra null", () => {
    const [min] = zeroYDomain([-8, 4]);
    expect(min).toBeLessThan(-8);
  });

  it("bruker egen min og maks når brukeren har satt dem", () => {
    expect(resolveYDomain([2, 90], "custom", 0, 20)).toEqual([0, 20]);
  });

  it("faller tilbake til tilpasset akse når egen skala er ugyldig", () => {
    const domain = resolveYDomain([4, 8], "custom", 10, 5);
    expect(domain[0]).toBeLessThan(4);
    expect(domain[1]).toBeGreaterThan(8);
  });

  it("runder akseetiketter uten lange desimaler", () => {
    expect(formatChartAxisTick(5.0040000000000004)).toBe("5");
    expect(formatChartAxisTick(31.752)).toBe("31.8");
    expect(formatChartAxisTick(107.6)).toBe("108");
  });

  it("samler tall og stablesummer fra grafdata", () => {
    const rows = [
      { ctl: 4, tss: 10, deep: 1, light: 2 },
      { ctl: null, tss: 0, deep: 1.5, light: 2.5 },
    ];
    expect(numericValues(rows, ["ctl", "tss"])).toEqual([4, 10, 0]);
    expect(stackedValues(rows, ["deep", "light"])).toEqual([3, 4]);
  });
});
