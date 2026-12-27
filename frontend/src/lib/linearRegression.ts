export interface RegressionFit {
  slope: number;
  intercept: number;
}

export function linearRegression(
  points: Array<{ x: number; y: number }>,
): RegressionFit | null {
  const clean = points.filter(
    (point) => Number.isFinite(point.x) && Number.isFinite(point.y),
  );
  if (clean.length < 2) return null;

  const count = clean.length;
  const meanX = clean.reduce((sum, point) => sum + point.x, 0) / count;
  const meanY = clean.reduce((sum, point) => sum + point.y, 0) / count;

  let numerator = 0;
  let denominator = 0;
  clean.forEach((point) => {
    const dx = point.x - meanX;
    numerator += dx * (point.y - meanY);
    denominator += dx * dx;
  });

  if (denominator === 0) return null;
  const slope = numerator / denominator;
  return { slope, intercept: meanY - slope * meanX };
}

export function regressionLinePoints(
  points: Array<{ x: number; y: number }>,
): Array<{ x: number; y: number }> | null {
  const fit = linearRegression(points);
  if (!fit) return null;

  const xs = points.map((point) => point.x).filter((value) => Number.isFinite(value));
  if (xs.length < 2) return null;
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  if (minX === maxX) return null;

  return [
    { x: minX, y: fit.intercept + fit.slope * minX },
    { x: maxX, y: fit.intercept + fit.slope * maxX },
  ];
}
