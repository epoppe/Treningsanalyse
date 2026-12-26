export interface EconomyChartPoint {
  date: string;
  economy: number | null;
  movingAverage: number | null;
}

export interface EconomyChartExtreme {
  value: number;
  date: string;
}

export interface EconomyChartSummary {
  min: EconomyChartExtreme | null;
  max: EconomyChartExtreme | null;
  latestTrend: EconomyChartExtreme | null;
}

function finitePoint(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function economyChartSummary(points: EconomyChartPoint[]): EconomyChartSummary {
  let min: EconomyChartExtreme | null = null;
  let max: EconomyChartExtreme | null = null;
  let latestTrend: EconomyChartExtreme | null = null;

  for (const point of points) {
    if (finitePoint(point.economy)) {
      if (!min || point.economy < min.value) {
        min = { value: point.economy, date: point.date };
      }
      if (!max || point.economy > max.value) {
        max = { value: point.economy, date: point.date };
      }
    }
    if (finitePoint(point.movingAverage)) {
      latestTrend = { value: point.movingAverage, date: point.date };
    }
  }

  return { min, max, latestTrend };
}
