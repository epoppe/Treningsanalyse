export type YAxisMode = "fit" | "zero" | "custom";

export function finiteNumbers(values: Array<number | null | undefined>): number[] {
  return values.filter((value): value is number => typeof value === "number" && Number.isFinite(value));
}

export function numericValues(
  rows: ReadonlyArray<object>,
  keys: string[],
): number[] {
  const values: number[] = [];
  rows.forEach((row) => {
    const record = row as Record<string, unknown>;
    keys.forEach((key) => {
      const value = record[key];
      if (typeof value === "number" && Number.isFinite(value)) values.push(value);
    });
  });
  return values;
}

export function stackedValues(
  rows: ReadonlyArray<object>,
  keys: string[],
): number[] {
  return rows.map((row) => {
    const record = row as Record<string, unknown>;
    return keys.reduce((sum, key) => {
      const value = record[key];
      return sum + (typeof value === "number" && Number.isFinite(value) ? value : 0);
    }, 0);
  }).filter((value) => Number.isFinite(value));
}

function paddedDomain(min: number, max: number, padRatio = 0.08): [number, number] {
  if (min === max) {
    const pad = Math.max(Math.abs(min) * 0.05, 1);
    return [min - pad, max + pad];
  }
  const pad = (max - min) * padRatio;
  return [min - pad, max + pad];
}

export function fitYDomain(values: number[]): [number, number] {
  const finite = finiteNumbers(values);
  if (finite.length === 0) return [0, 1];
  const [min, max] = paddedDomain(Math.min(...finite), Math.max(...finite));
  if (finite.every((value) => value >= 0)) return [Math.max(0, min), max];
  return [min, max];
}

export function zeroYDomain(values: number[]): [number, number] {
  const finite = finiteNumbers(values);
  if (finite.length === 0) return [0, 1];
  const dataMin = Math.min(...finite);
  const fitted = fitYDomain(finite);
  const min = dataMin < 0 ? fitted[0] : 0;
  const max = Math.max(fitted[1], min + 1);
  return [min, max];
}

export function resolveYDomain(
  values: number[],
  mode: YAxisMode,
  customMin?: number | null,
  customMax?: number | null,
): [number, number] {
  if (
    mode === "custom"
    && customMin != null
    && customMax != null
    && Number.isFinite(customMin)
    && Number.isFinite(customMax)
    && customMin < customMax
  ) {
    return [customMin, customMax];
  }
  if (mode === "zero") return zeroYDomain(values);
  return fitYDomain(values);
}

export function formatYAxisBound(value: number): string {
  const abs = Math.abs(value);
  const digits = abs >= 100 ? 0 : abs >= 10 ? 1 : 2;
  return String(Number(value.toFixed(digits)));
}

export function formatChartAxisTick(value: number | string): string {
  const numeric = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(numeric)) return "";
  return formatYAxisBound(numeric);
}
