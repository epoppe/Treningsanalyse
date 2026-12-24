"use client";

import dynamic from "next/dynamic";
import { CHART_AXIS, CHART_GRID } from "@/components/charts/chartTheme";
import {
  CURRENT_COLOR,
  PREVIOUS_COLOR,
  formatElapsed,
  type ComparisonSeries,
} from "@/utils/activityComparison";

const Plot = dynamic<any>(() => import("react-plotly.js"), { ssr: false });

export function ActivityComparisonChart({
  title,
  yAxisTitle,
  currentName,
  previousName,
  current,
  previous,
  axisEnd,
}: {
  title: string;
  yAxisTitle: string;
  currentName: string;
  previousName: string;
  current: ComparisonSeries | null;
  previous: ComparisonSeries | null;
  axisEnd: number | null;
}) {
  const traces = [];
  if (current) {
    traces.push({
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
    traces.push({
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

  const tickValues = axisEnd === null ? undefined : buildTicks(axisEnd);

  return (
    <div className="h-72 w-full min-w-0" data-testid={`comparison-chart-${title}`}>
      <Plot
        data={traces}
        layout={{
          title: { text: "" },
          paper_bgcolor: "#ffffff",
          plot_bgcolor: "#ffffff",
          font: { family: "inherit", color: "#475569", size: 11 },
          margin: { l: 48, r: 12, t: 28, b: 72 },
          autosize: true,
          hovermode: "closest",
          legend: {
            orientation: "h",
            y: -0.28,
            x: 0,
            font: { size: 11 },
          },
          xaxis: {
            title: "Forløpt tid",
            gridcolor: CHART_GRID.stroke,
            linecolor: CHART_AXIS.stroke,
            tickfont: { size: 10, color: CHART_AXIS.tick.fill },
            tickvals: tickValues,
            ticktext: tickValues?.map((value) => formatElapsed(value)),
            range: axisEnd === null ? undefined : [0, axisEnd],
            rangemode: "tozero",
          },
          yaxis: {
            title: yAxisTitle,
            gridcolor: CHART_GRID.stroke,
            linecolor: CHART_AXIS.stroke,
            tickfont: { size: 10, color: CHART_AXIS.tick.fill },
          },
        }}
        style={{ width: "100%", height: "100%" }}
        useResizeHandler
        config={{
          displayModeBar: true,
          displaylogo: false,
          responsive: true,
          modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"],
        }}
      />
    </div>
  );
}

function buildTicks(axisEnd: number): number[] {
  const end = Math.max(axisEnd, 0);
  const step = end <= 600 ? 60 : end <= 3600 ? 300 : 600;
  const ticks = [0];
  for (let value = step; value < end; value += step) ticks.push(value);
  if (ticks[ticks.length - 1] !== end) ticks.push(end);
  return ticks;
}
