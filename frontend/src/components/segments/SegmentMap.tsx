"use client";

import { useMemo } from "react";

function project(points: number[][], width: number, height: number, basis = points) {
  if (points.length === 0 || basis.length === 0) return [];
  const pad = 16;
  const midLat = basis.reduce((sum, point) => sum + point[0], 0) / basis.length;
  const midLon = basis.reduce((sum, point) => sum + point[1], 0) / basis.length;
  const metersPerDegLat = 111_320;
  const metersPerDegLon = 111_320 * Math.cos((midLat * Math.PI) / 180);
  const toXY = ([lat, lon]: number[]) => [(lon - midLon) * metersPerDegLon, (midLat - lat) * metersPerDegLat] as const;
  const xy = points.map(toXY);
  const bounds = basis.map(toXY);
  const xs = bounds.map((point) => point[0]);
  const ys = bounds.map((point) => point[1]);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const spanX = Math.max(maxX - minX, 1);
  const spanY = Math.max(maxY - minY, 1);
  const scale = Math.min((width - pad * 2) / spanX, (height - pad * 2) / spanY);
  const offsetX = (width - spanX * scale) / 2;
  const offsetY = (height - spanY * scale) / 2;
  return xy.map(([x, y]) => [offsetX + (x - minX) * scale, offsetY + (y - minY) * scale] as const);
}

export function SegmentMap({
  points,
  highlight = false,
  track = [],
}: {
  points: number[][];
  highlight?: boolean;
  track?: number[][];
}) {
  const width = 320;
  const height = 220;
  const basis = track.length > 1 ? track : points;
  const projected = useMemo(() => project(points, width, height, basis), [points, basis]);
  const projectedTrack = useMemo(() => project(track, width, height, basis), [track, basis]);
  const pathOf = (items: Array<readonly [number, number]>) =>
    items.map((point, index) => `${index === 0 ? "M" : "L"}${point[0].toFixed(1)},${point[1].toFixed(1)}`).join(" ");
  if (points.length < 2 && track.length < 2) {
    return <p className="text-sm text-slate-600">Ingen kartgeometri.</p>;
  }
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-56 w-full rounded-lg border border-slate-200 bg-slate-50" role="img" aria-label="Segmentkart">
      {projectedTrack.length > 1 ? <path d={pathOf(projectedTrack)} fill="none" stroke="#94a3b8" strokeWidth={3} /> : null}
      {projected.length > 1 ? (
        <>
          <path d={pathOf(projected)} fill="none" stroke={highlight ? "#0f766e" : "#334155"} strokeWidth={highlight ? 5 : 3} />
          <circle cx={projected[0][0]} cy={projected[0][1]} r={5} fill="#15803d" />
          <circle cx={projected[projected.length - 1][0]} cy={projected[projected.length - 1][1]} r={5} fill="#b91c1c" />
        </>
      ) : null}
    </svg>
  );
}
