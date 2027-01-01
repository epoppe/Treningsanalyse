"use client";

import { useState } from "react";
import { ReferenceLine } from "recharts";

export type ChartHoverLine = {
  text: string;
  color: string;
};

export function ChartHoverLabel({
  viewBox,
  lines,
  plotLeft,
}: {
  viewBox?: { x?: number; y?: number; height?: number };
  lines: ChartHoverLine[];
  plotLeft: number;
}) {
  if (viewBox?.x == null || lines.length === 0) return null;
  const y = (viewBox.y ?? 0) + 12;
  const width = Math.max(...lines.map((line) => line.text.length)) * 6.3 + 8;
  const height = lines.length * 13 + 6;
  const gap = 10;
  // Prefer left of the vertical line so the newest points on the right stay visible.
  const placeLeft = viewBox.x - gap - width >= plotLeft;
  const textX = placeLeft ? viewBox.x - gap : viewBox.x + gap;
  const rectX = placeLeft ? textX - width + 4 : textX - 4;
  return (
    <g>
      <rect
        x={rectX}
        y={y - 11}
        width={width}
        height={height}
        rx={3}
        fill="#ffffff"
        fillOpacity={0.92}
      />
      {lines.map((line, index) => (
        <text
          key={`${line.text}-${index}`}
          x={textX}
          y={y + index * 13}
          fill={line.color}
          fontSize={11}
          fontWeight={600}
          textAnchor={placeLeft ? "end" : "start"}
        >
          {line.text}
        </text>
      ))}
    </g>
  );
}

export function ChartHoverGuide({
  hoverKey,
  lines,
  plotLeft,
  yAxisId,
}: {
  hoverKey: string | number | null;
  lines: ChartHoverLine[];
  plotLeft: number;
  yAxisId?: string | number;
}) {
  if (!hoverKey || lines.length === 0) return null;
  return (
    <ReferenceLine
      yAxisId={yAxisId}
      x={hoverKey}
      stroke="#0f172a"
      strokeWidth={1}
      ifOverflow="extendDomain"
      label={<ChartHoverLabel plotLeft={plotLeft} lines={lines} />}
    />
  );
}

export function useChartHover() {
  const [hoverKey, setHoverKey] = useState<string | null>(null);
  return {
    hoverKey,
    clearHover: () => setHoverKey(null),
    onMouseMove: (state: { activeLabel?: string | number } | null) => {
      const label = state?.activeLabel;
      if (label != null) setHoverKey(String(label));
    },
  };
}
