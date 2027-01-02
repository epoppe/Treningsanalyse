import { PLOTLY_TRACE_LABELS } from "@/lib/metrics";
import { formatPaceFromSecondsPerKm } from "@/utils/displayFormat";
import { CHART_AXIS, CHART_GRID, plotlyTraceColor, SERIES_COLORS } from "./chartTheme";

function humanizeTraceName(yKey: string): string {
  if (PLOTLY_TRACE_LABELS[yKey]) return PLOTLY_TRACE_LABELS[yKey];
  return yKey.replace(/_/g, " ").replace(/\b\w/g, (l) => l.toUpperCase());
}

function hoverTemplateFor(yKey: string, yAxisTitle: string, xAxisTitle: string, textKey?: string): string {
  if (textKey) {
    return `%{text}<br>${xAxisTitle}: %{x}<br>${yAxisTitle}: %{y}<extra></extra>`;
  }
  if (yKey === "heart_rate") {
    return `${xAxisTitle}: %{x}<br>Puls: %{y:.0f} bpm<extra></extra>`;
  }
  if (yKey === "speed") {
    return `${xAxisTitle}: %{x}<br>Fart: %{y:.1f} km/t<extra></extra>`;
  }
  if (yKey === "altitude") {
    return `${xAxisTitle}: %{x}<br>Høyde: %{y:.0f} m<extra></extra>`;
  }
  return `${xAxisTitle}: %{x}<br>${yAxisTitle}: %{y}<extra></extra>`;
}

export function buildPlotlyLayout({
  title,
  xAxisTitle = "Dato",
  yAxisTitle,
  height,
  showLegend = false,
  hideTitle = true,
  xIsDate = true,
}: {
  title: string;
  xAxisTitle?: string;
  yAxisTitle: string;
  height?: number;
  showLegend?: boolean;
  hideTitle?: boolean;
  xIsDate?: boolean;
}) {
  return {
    title: hideTitle
      ? undefined
      : {
          text: title,
          font: { size: 14, color: "#0f172a" },
        },
    paper_bgcolor: "#ffffff",
    plot_bgcolor: "#ffffff",
    font: { family: "inherit", color: "#475569", size: 12 },
    hoverlabel: { bgcolor: "#ffffff", bordercolor: "#e2e8f0", font: { size: 12, color: "#0f172a" } },
    ...(showLegend
      ? {
          showlegend: true,
          legend: { orientation: "h" as const, y: -0.22, x: 0, font: { size: 11 } },
        }
      : { showlegend: false }),
    xaxis: {
      title: { text: xAxisTitle, font: { size: 12, color: "#475569" } },
      showgrid: false,
      zeroline: false,
      linecolor: CHART_AXIS.stroke,
      tickfont: { size: 11, color: CHART_AXIS.tick.fill },
      automargin: true,
      nticks: 6,
      ...(xIsDate
        ? {
            tickformat: "%d.%m\n%H:%M",
            hoverformat: "%d.%m.%Y %H:%M",
          }
        : {}),
    },
    yaxis: {
      title: { text: yAxisTitle, font: { size: 12, color: "#475569" } },
      showgrid: true,
      gridcolor: CHART_GRID.stroke,
      zeroline: false,
      linecolor: CHART_AXIS.stroke,
      tickfont: { size: 11, color: CHART_AXIS.tick.fill },
      automargin: true,
      nticks: 5,
    },
    autosize: true,
    margin: { l: 52, r: 12, b: showLegend ? 72 : 44, t: hideTitle ? 12 : 36, pad: 2 },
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
  const lineOnly = new Set(lineKeys);

  return yKeys.map((yKey, index) => {
    const isTrend = lineOnly.has(yKey);
    const color = yKey === "altitude" ? SERIES_COLORS.elevation : plotlyTraceColor(yKey, index);
    const isElevation = yKey === "altitude";
    return {
      x: data.map((item) => item[xKey]),
      y: data.map((item) => {
        const value = item[yKey];
        return value == null || value === "" ? null : value;
      }),
      name: traceNames[yKey] || humanizeTraceName(yKey),
      type: "scatter" as const,
      mode: isElevation || isTrend ? "lines" : traceMode,
      connectgaps: false,
      fill: isElevation ? "tozeroy" : undefined,
      fillcolor: isElevation ? SERIES_COLORS.elevationFill : undefined,
      line: {
        color,
        width: isTrend ? 2.5 : 2,
      },
      marker: { color, size: 5 },
      hovertemplate: hoverTemplateFor(yKey, yAxisTitle, xAxisTitle, textKey),
      ...(textKey && !isTrend
        ? {
            text: data.map((item) => String(item[textKey] ?? "")),
          }
        : {}),
    };
  });
}

export function formatPlotlyPaceHover(secondsPerKm: number): string {
  return formatPaceFromSecondsPerKm(secondsPerKm);
}
