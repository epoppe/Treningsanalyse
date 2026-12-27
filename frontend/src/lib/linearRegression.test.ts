import { linearRegression, regressionLinePoints } from "./linearRegression";

describe("linearRegression", () => {
  it("fits a straight line through the points", () => {
    const fit = linearRegression([
      { x: 1, y: 3 },
      { x: 2, y: 5 },
      { x: 3, y: 7 },
    ]);

    expect(fit?.slope).toBeCloseTo(2);
    expect(fit?.intercept).toBeCloseTo(1);
  });

  it("returns null when x does not vary", () => {
    expect(linearRegression([
      { x: 4, y: 1 },
      { x: 4, y: 8 },
    ])).toBeNull();
  });

  it("draws the regression line between the observed x extremes", () => {
    const line = regressionLinePoints([
      { x: 10, y: 4 },
      { x: 20, y: 8 },
      { x: 30, y: 12 },
    ]);

    expect(line).toEqual([
      { x: 10, y: 4 },
      { x: 30, y: 12 },
    ]);
  });
});
