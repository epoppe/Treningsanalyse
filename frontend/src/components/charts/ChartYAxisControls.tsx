"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  finiteNumbers,
  fitYDomain,
  formatYAxisBound,
  resolveYDomain,
  type YAxisMode,
} from "@/lib/chartYAxis";

const MODES: Array<{ id: YAxisMode; label: string }> = [
  { id: "fit", label: "Tilpasset" },
  { id: "zero", label: "Fra null" },
  { id: "custom", label: "Egen" },
];

function valuesSignature(values: number[]): string {
  if (values.length === 0) return "empty";
  return `${values.length}:${Math.min(...values)}:${Math.max(...values)}`;
}

export function useChartYAxis(rawValues: Array<number | null | undefined>) {
  const values = useMemo(() => finiteNumbers(rawValues), [rawValues]);
  const signature = valuesSignature(values);
  const [mode, setMode] = useState<YAxisMode>("fit");
  const [customMin, setCustomMin] = useState("");
  const [customMax, setCustomMax] = useState("");

  useEffect(() => {
    setMode("fit");
    setCustomMin("");
    setCustomMax("");
  }, [signature]);

  const parsedMin = customMin === "" ? null : Number(customMin);
  const parsedMax = customMax === "" ? null : Number(customMax);
  const domain = resolveYDomain(values, mode, parsedMin, parsedMax);

  const chooseMode = (next: YAxisMode) => {
    if (next === "custom") {
      const current = resolveYDomain(values, mode === "custom" ? "fit" : mode, parsedMin, parsedMax);
      setCustomMin(formatYAxisBound(current[0]));
      setCustomMax(formatYAxisBound(current[1]));
    }
    setMode(next);
  };

  return {
    domain,
    mode,
    allowDataOverflow: mode === "custom",
    controls: (
      <ChartYAxisControls
        mode={mode}
        customMin={customMin}
        customMax={customMax}
        fitted={fitYDomain(values)}
        onModeChange={chooseMode}
        onCustomMinChange={setCustomMin}
        onCustomMaxChange={setCustomMax}
      />
    ),
  };
}

export function ChartYAxisScope({
  values,
  children,
}: {
  values: Array<number | null | undefined>;
  children: (axis: ReturnType<typeof useChartYAxis>) => ReactNode;
}) {
  const axis = useChartYAxis(values);
  return <>{children(axis)}</>;
}

export function ChartYAxisControls({
  mode,
  customMin,
  customMax,
  fitted,
  onModeChange,
  onCustomMinChange,
  onCustomMaxChange,
}: {
  mode: YAxisMode;
  customMin: string;
  customMax: string;
  fitted: [number, number];
  onModeChange: (mode: YAxisMode) => void;
  onCustomMinChange: (value: string) => void;
  onCustomMaxChange: (value: string) => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Y-akse">
      <span className="text-xs font-medium text-slate-500">Y-akse</span>
      {MODES.map((option) => (
        <button
          key={option.id}
          type="button"
          aria-pressed={mode === option.id}
          onClick={() => onModeChange(option.id)}
          className={
            mode === option.id
              ? "rounded-md bg-slate-900 px-2 py-1 text-xs font-medium text-white"
              : "rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-700 hover:bg-slate-100"
          }
        >
          {option.label}
        </button>
      ))}
      {mode === "custom" ? (
        <>
          <label className="flex items-center gap-1 text-xs text-slate-600">
            Min
            <input
              type="number"
              value={customMin}
              onChange={(event) => onCustomMinChange(event.target.value)}
              className="w-20 rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-800"
              aria-label="Laveste verdi på Y-aksen"
            />
          </label>
          <label className="flex items-center gap-1 text-xs text-slate-600">
            Maks
            <input
              type="number"
              value={customMax}
              onChange={(event) => onCustomMaxChange(event.target.value)}
              className="w-20 rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-800"
              aria-label="Høyeste verdi på Y-aksen"
            />
          </label>
        </>
      ) : (
        <span className="text-xs text-slate-500">
          {formatYAxisBound(fitted[0])}–{formatYAxisBound(fitted[1])}
        </span>
      )}
    </div>
  );
}
