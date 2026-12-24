"use client";

import { useMemo, useState } from "react";

type ViewMode = "reference" | "overlap" | "deviation";

function project(points: number[][], width: number, height: number, all: number[][]) {
  if (points.length === 0 || all.length === 0) return [];
  const pad = 16;
  const midLat = all.reduce((sum, point) => sum + point[0], 0) / all.length;
  const midLon = all.reduce((sum, point) => sum + point[1], 0) / all.length;
  const metersPerDegLat = 111_320;
  const metersPerDegLon = 111_320 * Math.cos((midLat * Math.PI) / 180);
  const toMeters = ([lat, lon]: number[]) => [
    (lon - midLon) * metersPerDegLon,
    (midLat - lat) * metersPerDegLat,
  ] as const;
  const projectedAll = all.map(toMeters);
  const xs = projectedAll.map((point) => point[0]);
  const ys = projectedAll.map((point) => point[1]);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const spanX = Math.max(maxX - minX, 1);
  const spanY = Math.max(maxY - minY, 1);
  const scale = Math.min((width - pad * 2) / spanX, (height - pad * 2) / spanY);
  const offsetX = (width - spanX * scale) / 2;
  const offsetY = (height - spanY * scale) / 2;
  return points.map((point) => {
    const [x, y] = toMeters(point);
    return [offsetX + (x - minX) * scale, offsetY + (y - minY) * scale] as const;
  });
}

function directionArrow(start: readonly [number, number], next: readonly [number, number]): string {
  const dx = next[0] - start[0];
  const dy = next[1] - start[1];
  const length = Math.hypot(dx, dy) || 1;
  const ux = dx / length;
  const uy = dy / length;
  const tipX = start[0] + ux * 14;
  const tipY = start[1] + uy * 14;
  const leftX = tipX - ux * 8 - uy * 4;
  const leftY = tipY - uy * 8 + ux * 4;
  const rightX = tipX - ux * 8 + uy * 4;
  const rightY = tipY - uy * 8 - ux * 4;
  return `${tipX},${tipY} ${leftX},${leftY} ${rightX},${rightY}`;
}

function deviationColor(meters: number | undefined): string {
  if (meters == null || !Number.isFinite(meters)) return "#94a3b8";
  if (meters < 15) return "#15803d";
  if (meters < 30) return "#ca8a04";
  if (meters < 50) return "#ea580c";
  return "#dc2626";
}

export function RoutePreviewMap({
  reference,
  comparison,
  deviations,
}: {
  reference: number[][];
  comparison?: number[][];
  deviations?: number[];
}) {
  const [mode, setMode] = useState<ViewMode>("overlap");
  const width = 320;
  const height = 220;
  const all = useMemo(() => [...reference, ...(comparison || [])], [reference, comparison]);
  const projectedReference = project(reference, width, height, all);
  const projectedComparison = comparison ? project(comparison, width, height, all) : [];

  const path = (points: ReadonlyArray<readonly [number, number]>) =>
    points.map((point, index) => `${index === 0 ? "M" : "L"}${point[0].toFixed(1)},${point[1].toFixed(1)}`).join(" ");

  return (
    <div>
      <div className="mb-2 flex flex-wrap gap-2">
        {([
          ["reference", "Referanse"],
          ["overlap", "Overlapp"],
          ["deviation", "Avvik"],
        ] as const).map(([value, label]) => (
          <button
            key={value}
            type="button"
            className={`min-h-11 rounded-md border px-3 text-sm ${mode === value ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 text-slate-800"}`}
            onClick={() => setMode(value)}
          >
            {label}
          </button>
        ))}
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Kart over løperuten" className="h-auto w-full rounded-lg border border-slate-200 bg-slate-50">
        {mode !== "deviation" && projectedReference.length > 1 ? (
          <path d={path(projectedReference)} fill="none" stroke="#1d4ed8" strokeWidth="3" />
        ) : null}
        {mode === "overlap" && projectedComparison.length > 1 ? (
          <path d={path(projectedComparison)} fill="none" stroke="#ea580c" strokeWidth="2" strokeDasharray="5 4" />
        ) : null}
        {mode === "deviation" && projectedReference.length > 1 ? (
          <path d={path(projectedReference)} fill="none" stroke="#cbd5e1" strokeWidth="5" />
        ) : null}
        {mode === "deviation" && projectedComparison.length > 1
          ? projectedComparison.slice(1).map((point, index) => {
              const previous = projectedComparison[index];
              const left = deviations?.[index];
              const right = deviations?.[index + 1];
              const meters = left == null || right == null ? left ?? right : Math.max(left, right);
              return (
                <line
                  key={`deviation-${index}`}
                  x1={previous[0]}
                  y1={previous[1]}
                  x2={point[0]}
                  y2={point[1]}
                  stroke={deviationColor(meters)}
                  strokeWidth="3"
                />
              );
            })
          : null}
        {projectedReference.length > 1 ? (
          <>
            <circle cx={projectedReference[0][0]} cy={projectedReference[0][1]} r="4" fill="#1d4ed8" />
            <circle cx={projectedReference[projectedReference.length - 1][0]} cy={projectedReference[projectedReference.length - 1][1]} r="4" fill="#0f172a" />
            {mode !== "deviation" ? (
              <polygon points={directionArrow(projectedReference[0], projectedReference[1])} fill="#1d4ed8" />
            ) : null}
          </>
        ) : null}
      </svg>
      <p className="mt-2 text-xs text-slate-600">
        Blå linje er referanseruten. Oransje stiplet linje er sammenligningsruten. Start er blå, slutt er mørk.
        Avvik: grønn under 15 m, gul 15–30 m, oransje 30–50 m, rød over 50 m, grå når GPS mangler.
      </p>
    </div>
  );
}
