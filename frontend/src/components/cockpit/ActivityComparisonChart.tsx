"use client";

import { memo, useEffect, useMemo, useRef } from "react";
import dynamic from "next/dynamic";
import { CHART_AXIS, CHART_GRID } from "@/components/charts/chartTheme";
import {
  formatAxisValue,
  formatDecimal,
  sameAxisRange,
  type ComparisonAxisMode,
  type ComparisonSeries,
} from "@/utils/activityComparison";

const Plot = dynamic<any>(() => import("react-plotly.js"), { ssr: false });

function markerShapes(
  markerX: number | null,
  highlightRange: [number, number] | null,
  zeroLine: boolean,
  showDeltaBands: boolean,
  yExtent: [number, number] | null,
) {
  const shapes: Array<Record<string, unknown>> = [];
  if (showDeltaBands && yExtent) {
    shapes.push({
      type: "rect",
      xref: "paper",
      x0: 0,
      x1: 1,
      y0: 0,
      y1: Math.max(yExtent[1], 0),
      fillcolor: "rgba(22, 163, 74, 0.08)",
      line: { width: 0 },
      layer: "below",
    });
    shapes.push({
      type: "rect",
      xref: "paper",
      x0: 0,
      x1: 1,
      y0: Math.min(yExtent[0], 0),
      y1: 0,
      fillcolor: "rgba(220, 38, 38, 0.08)",
      line: { width: 0 },
      layer: "below",
    });
  }
  if (zeroLine) {
    shapes.push({
      type: "line",
      xref: "paper",
      x0: 0,
      x1: 1,
      y0: 0,
      y1: 0,
      line: { color: "#334155", width: 1 },
    });
  }
  if (highlightRange) {
    shapes.push({
      type: "rect",
      x0: highlightRange[0],
      x1: highlightRange[1],
      y0: 0,
      y1: 1,
      yref: "paper",
      fillcolor: "rgba(37, 99, 235, 0.08)",
      line: { width: 0 },
      layer: "below",
    });
  }
  if (markerX !== null) {
    shapes.push({
      type: "line",
      x0: markerX,
      x1: markerX,
      y0: 0,
      y1: 1,
      yref: "paper",
      line: { color: "#334155", width: 1, dash: "dot" },
    });
  }
  return shapes;
}

function ActivityComparisonChartView({
  title,
  yAxisTitle,
  axisMode,
  series,
  axisEnd,
  xRange,
  markerX,
  revision,
  highlightRange = null,
  zeroLine = false,
  showDeltaBands = false,
  markers = [],
  hoverMode = "closest",
  onMarker,
  onRange,
}: {
  title: string;
  yAxisTitle: string;
  axisMode: ComparisonAxisMode;
  series: Array<{
    id: string;
    name: string;
    color: string;
    dash: string;
    series: ComparisonSeries | null;
  }>;
  axisEnd: number | null;
  xRange: [number, number] | null;
  markerX: number | null;
  revision: string;
  highlightRange?: [number, number] | null;
  zeroLine?: boolean;
  showDeltaBands?: boolean;
  markers?: Array<{ x: number; y: number; label: string }>;
  hoverMode?: "closest" | "x unified";
  onMarker: (value: number | null, pinned: boolean) => void;
  onRange: (range: [number, number] | null) => void;
}) {
  const graphDiv = useRef<HTMLElement | null>(null);
  const rangeRef = useRef(xRange);
  const axisEndRef = useRef(axisEnd);
  rangeRef.current = xRange;
  axisEndRef.current = axisEnd;

  const traces = useMemo(() => {
    const lines = series.flatMap((item) => {
      if (!item.series) return [];
      return [{
        type: "scatter",
        mode: "lines",
        name: item.name,
        x: item.series.x,
        y: item.series.y,
        text: item.series.hover,
        hovertemplate: item.series.hover.length > 0 ? `%{text}<extra>${item.name}</extra>` : `%{x}<extra>${item.name}</extra>`,
        line: { color: item.color, width: 2, dash: item.dash },
        connectgaps: false,
      }];
    });
    if (markers.length === 0) return lines;
    return [
      ...lines,
      {
        type: "scatter",
        mode: "markers+text",
        name: "Markeringer",
        x: markers.map((item) => item.x),
        y: markers.map((item) => item.y),
        text: markers.map((item) => item.label),
        textposition: "top center",
        hoverinfo: "skip",
        marker: { color: "#0f172a", size: 8, symbol: "diamond" },
        showlegend: false,
      },
    ];
  }, [markers, series]);

  const yExtent = useMemo<[number, number] | null>(() => {
    const values = series.flatMap((item) => item.series?.y.filter((value): value is number => value !== null) ?? []);
    if (values.length === 0) return null;
    return [Math.min(...values, 0), Math.max(...values, 0)];
  }, [series]);

  const visibleRange = useMemo<[number, number] | undefined>(
    () => xRange ?? (axisEnd === null ? undefined : [0, axisEnd]),
    [axisEnd, xRange],
  );
  const tickValues = useMemo(
    () => (visibleRange ? buildTicks(visibleRange[0], visibleRange[1], axisMode) : undefined),
    [axisMode, visibleRange],
  );

  const layout = useMemo(() => ({
    title: { text: "" },
    paper_bgcolor: "#ffffff",
    plot_bgcolor: "#ffffff",
    font: { family: "inherit", color: "#475569", size: 11 },
    margin: { l: 48, r: 12, t: 28, b: 72 },
    autosize: true,
    hovermode: hoverMode,
    dragmode: "zoom",
    uirevision: revision,
    legend: {
      orientation: "h",
      y: -0.28,
      x: 0,
      font: { size: 11 },
    },
    xaxis: {
      title: axisMode === "time" ? "Forløpt tid" : "Distanse (km)",
      showgrid: false,
      gridcolor: CHART_GRID.stroke,
      linecolor: CHART_AXIS.stroke,
      tickfont: { size: 10, color: CHART_AXIS.tick.fill },
      tickvals: tickValues,
      ticktext: tickValues?.map((value) => (
        axisMode === "time" ? formatAxisValue("time", value) : formatDecimal(value, 2)
      )),
      range: visibleRange ? [visibleRange[0], visibleRange[1]] : undefined,
      rangemode: "tozero",
    },
    yaxis: {
      title: yAxisTitle,
      showgrid: true,
      gridcolor: CHART_GRID.stroke,
      linecolor: CHART_AXIS.stroke,
      tickfont: { size: 11, color: CHART_AXIS.tick.fill },
      nticks: 5,
    },
  }), [axisMode, hoverMode, revision, tickValues, visibleRange, yAxisTitle]);

  useEffect(() => {
    const node = graphDiv.current;
    if (!node) return;
    let cancelled = false;
    import("plotly.js").then((module) => {
      if (cancelled || !graphDiv.current) return;
      const plotly = module.default ?? module;
      plotly.relayout(graphDiv.current, { shapes: markerShapes(markerX, highlightRange, zeroLine, showDeltaBands, yExtent) });
    }).catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [highlightRange, markerX, revision, showDeltaBands, visibleRange, yExtent, zeroLine]);

  return (
    <div className="h-[260px] w-full min-w-0 touch-pan-y md:h-[360px]" data-testid={`comparison-chart-${title}`}>
      <Plot
        data={traces}
        layout={layout}
        style={{ width: "100%", height: "100%" }}
        useResizeHandler
        onInitialized={(_figure: unknown, node: HTMLElement) => {
          graphDiv.current = node;
        }}
        onUpdate={(_figure: unknown, node: HTMLElement) => {
          graphDiv.current = node;
        }}
        onHover={(event: { points?: Array<{ x?: number }> }) => {
          const x = event.points?.[0]?.x;
          if (typeof x === "number") onMarker(x, false);
        }}
        onClick={(event: { points?: Array<{ x?: number }> }) => {
          const x = event.points?.[0]?.x;
          if (typeof x === "number") onMarker(x, true);
        }}
        onUnhover={() => onMarker(null, false)}
        onRelayout={(event: Record<string, unknown>) => {
          if (event["xaxis.autorange"] === true) {
            if (rangeRef.current !== null) onRange(null);
            return;
          }
          const start = event["xaxis.range[0]"];
          const end = event["xaxis.range[1]"];
          if (typeof start !== "number" || typeof end !== "number") return;
          const next: [number, number] = [start, end];
          if (sameAxisRange(rangeRef.current, next)) return;
          const full: [number, number] | null = axisEndRef.current === null ? null : [0, axisEndRef.current];
          if (rangeRef.current === null && sameAxisRange(full, next)) return;
          onRange(next);
        }}
        onDoubleClick={() => {
          if (rangeRef.current !== null) onRange(null);
        }}
        config={{
          displayModeBar: true,
          displaylogo: false,
          responsive: true,
          scrollZoom: false,
          doubleClick: "reset",
          modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"],
        }}
      />
    </div>
  );
}

export const ActivityComparisonChart = memo(ActivityComparisonChartView);

function buildTicks(start: number, end: number, mode: ComparisonAxisMode): number[] {
  const span = Math.max(end - start, 0);
  const step = mode === "time"
    ? (span <= 600 ? 60 : span <= 3600 ? 300 : 600)
    : (span <= 2 ? 0.5 : span <= 10 ? 1 : 2);
  const ticks = [start];
  for (let value = start + step; value < end; value += step) ticks.push(Number(value.toFixed(3)));
  if (ticks[ticks.length - 1] !== end) ticks.push(end);
  return ticks;
}
