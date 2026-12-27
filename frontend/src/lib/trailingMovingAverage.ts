export const TREND_WINDOW_DAYS = 28;

export function trailingTimeMovingAverage(
  points: Array<{ date: string; value: number | null | undefined }>,
  windowDays: number,
): Array<number | null> {
  const windowMs = windowDays * 24 * 60 * 60 * 1000;
  const times = points.map((point) => new Date(point.date).getTime());

  return points.map((point, index) => {
    const end = times[index];
    if (!Number.isFinite(end)) return null;

    const values: number[] = [];
    for (let cursor = 0; cursor <= index; cursor += 1) {
      const time = times[cursor];
      const value = points[cursor].value;
      if (
        Number.isFinite(time)
        && time >= end - windowMs
        && typeof value === "number"
        && Number.isFinite(value)
      ) {
        values.push(value);
      }
    }

    if (values.length === 0) return null;
    return values.reduce((sum, value) => sum + value, 0) / values.length;
  });
}
