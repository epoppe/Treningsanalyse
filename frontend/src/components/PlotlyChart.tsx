"use client";

import dynamic from "next/dynamic";
import { buildPlotlyLayout, buildPlotlyTraces } from "@/components/charts/plotlyTheme";
import { useChartYAxis } from "@/components/charts/ChartYAxisControls";
import { numericValues } from "@/lib/chartYAxis";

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
}: PlotlyChartProps) => {
  const yAxis = useChartYAxis(numericValues(data ?? [], yKeys));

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
  });

  const layout = {
    ...buildPlotlyLayout({ title, xAxisTitle, yAxisTitle }),
    yaxis: {
      ...buildPlotlyLayout({ title, xAxisTitle, yAxisTitle }).yaxis,
      range: yAxis.domain,
      autorange: false,
    },
  };

  return (
    <div className="flex h-full flex-col gap-2">
      {yAxis.controls}
      <div className="min-h-0 flex-1">
        <Plot
          data={traces}
          layout={layout}
          style={{ width: "100%", height: "100%" }}
          useResizeHandler
          config={{ displayModeBar: false, responsive: true }}
        />
      </div>
    </div>
  );
};

export default PlotlyChart;
