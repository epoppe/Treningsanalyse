import { PLOTLY_TRACE_LABELS } from "@/lib/metrics";
import { CHART_AXIS, CHART_GRID, CHART_PRIMARY, chartColor } from "./chartTheme";

function humanizeTraceName(yKey: string): string {
  if (PLOTLY_TRACE_LABELS[yKey]) return PLOTLY_TRACE_LABELS[yKey];
  return yKey.replace(/_/g, " ").replace(/\b\w/g, (l) => l.toUpperCase());
}

export function buildPlotlyLayout({
  title,
  xAxisTitle = "Dato",
  yAxisTitle,
  height,
  showLegend = false,
}: {
  title: string;
  xAxisTitle?: string;
  yAxisTitle: string;
  height?: number;
  showLegend?: boolean;
}) {
  return {
    title: {
      text: title,
      font: { size: 14, color: "#0f172a" },
    },
    paper_bgcolor: "#ffffff",
    plot_bgcolor: "#ffffff",
    font: { family: "inherit", color: "#475569", size: 11 },
    ...(showLegend
      ? {
          showlegend: true,
          legend: { orientation: "h" as const, y: -0.22, x: 0, font: { size: 11 } },
        }
      : {}),
    hovermode: "x unified" as const,
    xaxis: {
      title: { text: xAxisTitle, font: { size: 12, color: "#475569" } },
      gridcolor: CHART_GRID.stroke,
      linecolor: CHART_AXIS.stroke,
      tickfont: { size: 10, color: CHART_AXIS.tick.fill },
      automargin: true,
      showspikes: true,
      spikemode: "across" as const,
      spikesnap: "cursor" as const,
      spikethickness: 1,
      spikecolor: "#0f172a",
      spikedash: "solid" as const,
    },
    yaxis: {
      title: { text: yAxisTitle, font: { size: 12, color: "#475569" } },
      gridcolor: CHART_GRID.stroke,
      linecolor: CHART_AXIS.stroke,
      tickfont: { size: 10, color: CHART_AXIS.tick.fill },
      automargin: true,
    },
    autosize: true,
    margin: { l: 68, r: 24, b: showLegend ? 92 : 64, t: 48, pad: 4 },
    ...(height ? { height } : {}),
  };
}

export function buildPlotlyTraces({
  data,
  xKey,
  yKeys,
  traceMode = "lines+markers",
  textKey,
  xAxisTitle = "Dato",
  yAxisTitle,
  lineKeys = [],
  traceNames = {},
}: {
  data: Record<string, unknown>[];
  xKey: string;
  yKeys: string[];
  traceMode?: "lines+markers" | "markers" | "lines";
  textKey?: string;
  xAxisTitle?: string;
  yAxisTitle: string;
  lineKeys?: string[];
  traceNames?: Record<string, string>;
}) {
  const hoverTemplate = textKey
    ? `%{text}<br>${xAxisTitle}: %{x}<br>${yAxisTitle}: %{y}<extra></extra>`
    : undefined;
  const lineOnly = new Set(lineKeys);

  return yKeys.map((yKey, index) => {
    const isTrend = lineOnly.has(yKey);
    return {
      x: data.map((item) => item[xKey]),
      y: data.map((item) => item[yKey]),
      name: traceNames[yKey] || humanizeTraceName(yKey),
      type: "scatter" as const,
      mode: isTrend ? "lines" : traceMode,
      line: {
        color: index === 0 ? CHART_PRIMARY : chartColor(index),
        width: isTrend ? 2.5 : 2,
      },
      marker: { color: index === 0 ? CHART_PRIMARY : chartColor(index), size: 6 },
      ...(textKey && !isTrend
        ? {
            text: data.map((item) => String(item[textKey] ?? "")),
            hovertemplate: hoverTemplate,
          }
        : {}),
    };
  });
}
