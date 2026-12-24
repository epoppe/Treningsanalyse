"use client";

import { memo, useEffect, useMemo, useRef } from "react";
import dynamic from "next/dynamic";
import { CHART_AXIS, CHART_GRID } from "@/components/charts/chartTheme";
import {
  CURRENT_COLOR,
  PREVIOUS_COLOR,
  formatAxisValue,
  formatDecimal,
  sameAxisRange,
  type ComparisonAxisMode,
  type ComparisonSeries,
} from "@/utils/activityComparison";

const Plot = dynamic<any>(() => import("react-plotly.js"), { ssr: false });

function markerShapes(markerX: number | null) {
  if (markerX === null) return [];
  return [{
    type: "line",
    x0: markerX,
    x1: markerX,
    y0: 0,
    y1: 1,
    yref: "paper",
    line: { color: "#334155", width: 1, dash: "dot" },
  }];
}

function ActivityComparisonChartView({
  title,
  yAxisTitle,
  axisMode,
  currentName,
  previousName,
  current,
  previous,
  axisEnd,
  xRange,
  markerX,
  revision,
  onMarker,
  onRange,
}: {
  title: string;
  yAxisTitle: string;
  axisMode: ComparisonAxisMode;
  currentName: string;
  previousName: string;
  current: ComparisonSeries | null;
  previous: ComparisonSeries | null;
  axisEnd: number | null;
  xRange: [number, number] | null;
  markerX: number | null;
  revision: string;
  onMarker: (value: number | null, pinned: boolean) => void;
  onRange: (range: [number, number] | null) => void;
}) {
  const graphDiv = useRef<HTMLElement | null>(null);
  const rangeRef = useRef(xRange);
  const axisEndRef = useRef(axisEnd);
  rangeRef.current = xRange;
  axisEndRef.current = axisEnd;

  const traces = useMemo(() => {
    const next = [];
    if (current) {
      next.push({
        type: "scatter",
        mode: "lines",
        name: currentName,
        x: current.x,
        y: current.y,
        text: current.hover,
        hovertemplate: `%{text}<extra>${currentName}</extra>`,
        line: { color: CURRENT_COLOR, width: 2 },
        connectgaps: false,
      });
    }
    if (previous) {
      next.push({
        type: "scatter",
        mode: "lines",
        name: previousName,
        x: previous.x,
        y: previous.y,
        text: previous.hover,
        hovertemplate: `%{text}<extra>${previousName}</extra>`,
        line: { color: PREVIOUS_COLOR, width: 2, dash: "dash" },
        connectgaps: false,
      });
    }
    return next;
  }, [current, previous, currentName, previousName]);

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
    hovermode: "closest",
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
      gridcolor: CHART_GRID.stroke,
      linecolor: CHART_AXIS.stroke,
      tickfont: { size: 10, color: CHART_AXIS.tick.fill },
      tickvals: tickValues,
      ticktext: tickValues?.map((value) => (
        axisMode === "time" ? formatAxisValue("time", value) : formatDecimal(value, 2)
      )),
      range: visibleRange,
      rangemode: "tozero",
    },
    yaxis: {
      title: yAxisTitle,
      gridcolor: CHART_GRID.stroke,
      linecolor: CHART_AXIS.stroke,
      tickfont: { size: 10, color: CHART_AXIS.tick.fill },
    },
  }), [axisMode, revision, tickValues, visibleRange, yAxisTitle]);

  useEffect(() => {
    const node = graphDiv.current;
    if (!node) return;
    let cancelled = false;
    import("plotly.js").then((module) => {
      if (cancelled || !graphDiv.current) return;
      const plotly = module.default ?? module;
      plotly.relayout(graphDiv.current, { shapes: markerShapes(markerX) });
    }).catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [markerX, revision, visibleRange]);

  return (
    <div className="h-72 w-full min-w-0 touch-pan-y" data-testid={`comparison-chart-${title}`}>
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
