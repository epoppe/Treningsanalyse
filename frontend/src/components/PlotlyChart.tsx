"use client";

import dynamic from "next/dynamic";
import { buildPlotlyLayout, buildPlotlyTraces } from "@/components/charts/plotlyTheme";

const Plot = dynamic<any>(() => import("react-plotly.js"), {
  ssr: false,
});

interface PlotlyChartProps {
  data: Record<string, unknown>[];
  xKey: string;
  yKeys: string[];
  title: string;
  yAxisTitle: string;
  xAxisTitle?: string;
  traceMode?: "lines+markers" | "markers" | "lines";
  textKey?: string;
  highlight?: { start: string; end: string } | null;
  lineKeys?: string[];
  showLegend?: boolean;
  hideTitle?: boolean;
  traceNames?: Record<string, string>;
  extraTraces?: Record<string, unknown>[];
}

const PlotlyChart = ({
  data,
  xKey,
  yKeys,
  title,
  yAxisTitle,
  xAxisTitle = "Dato",
  traceMode = "lines+markers",
  textKey,
  highlight,
  lineKeys,
  showLegend = false,
  hideTitle = true,
  traceNames,
  extraTraces = [],
}: PlotlyChartProps) => {
  if (!data || data.length === 0) {
    return (
      <p className="flex h-full items-center justify-center text-sm text-slate-500">
        Ingen data tilgjengelig for å vise grafen.
      </p>
    );
  }

  const traces = buildPlotlyTraces({
    data,
    xKey,
    yKeys,
    traceMode,
    textKey,
    xAxisTitle,
    yAxisTitle,
    lineKeys,
    traceNames,
  });

  const xIsDate = data.some((row) => {
    const value = row[xKey];
    return typeof value === "string" && /\d{4}-\d{2}-\d{2}/.test(value);
  });

  const layout = {
    ...buildPlotlyLayout({ title, xAxisTitle, yAxisTitle, showLegend, hideTitle, xIsDate }),
    shapes: highlight
      ? [
          {
            type: "rect",
            xref: "x",
            yref: "paper",
            x0: highlight.start,
            x1: highlight.end,
            y0: 0,
            y1: 1,
            fillcolor: "rgba(15, 118, 110, 0.12)",
            line: { width: 0 },
          },
        ]
      : [],
  };

  return (
    <div className="h-full w-full min-h-0">
      <Plot
        data={[...traces, ...extraTraces]}
        layout={layout}
        style={{ width: "100%", height: "100%" }}
        useResizeHandler
        config={{ displayModeBar: false, responsive: true, locale: "nb" }}
      />
    </div>
  );
};

export default PlotlyChart;
