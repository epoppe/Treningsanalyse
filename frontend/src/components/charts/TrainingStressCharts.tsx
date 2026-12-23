"use client";

import { memo } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip } from "recharts";
import {
  CHART_GRID,
  CHART_LEGEND,
  CHART_MARGIN,
  LEGACY_SERIES_COLORS,
} from "@/components/charts/chartTheme";
import { ThemedXAxis, ThemedYAxis } from "@/components/charts/ThemedRecharts";
import { ChartShell } from "@/components/charts/ChartShell";
import { useChartYAxis } from "@/components/charts/ChartYAxisControls";
import { numericValues } from "@/lib/chartYAxis";
import {
  formatChartAxisDate,
  formatChartNumber,
  formatChartTooltipDate,
} from "@/lib/chartFormatters";

export interface TrainingStressDailyPoint {
  date: string;
  coverage_status: "activity" | "rest" | "unknown" | "incomplete";
  ctl: number | null;
  atl: number | null;
  tss: number | null;
  form: number | null;
}

const labels = {
  tss: "Dagsbelastning (TSS)",
  ctl: "Langsiktig (CTL)",
  atl: "Kortsiktig (ATL)",
  form: "Balanse (CTL − ATL)",
};

type Metric = keyof typeof labels;
type ChartProps = { data: TrainingStressDailyPoint[] };

function DayTooltip({ day, metrics }: { day?: TrainingStressDailyPoint; metrics: Metric[] }) {
  if (!day) return null;
  return (
    <div className="rounded-lg border bg-white p-3 text-xs text-slate-700 shadow-sm">
      <strong>{formatChartTooltipDate(day.date)}</strong>
      {day.coverage_status === "unknown" && <p>Ingen data mottatt</p>}
      {day.coverage_status === "incomplete" && <p>En eller flere økter mangler TSS</p>}
      {day.coverage_status === "rest" && <p>Bekreftet hviledag</p>}
      {metrics.map((metric) => {
        const value = day[metric];
        return value == null ? null : (
          <p key={metric}>{labels[metric]}: {formatChartNumber(value)}</p>
        );
      })}
    </div>
  );
}

function DailyChart({
  data,
  metrics,
  domain,
  allowDataOverflow,
}: ChartProps & {
  metrics: Metric[];
  domain: [number, number];
  allowDataOverflow: boolean;
}) {
  // Enkeltstående dager mellom to hull er usynlige med bare linjer.
  const isolated = data.some((day, index) => day.tss != null
    && data[index - 1]?.tss == null && data[index + 1]?.tss == null);
  const dot = data.length <= 45 || isolated ? { r: data.length > 365 ? 1 : 2 } : false;
  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={CHART_MARGIN.compact} accessibilityLayer>
        <CartesianGrid {...CHART_GRID} vertical={false} />
        <ThemedXAxis
          dataKey="date"
          minTickGap={24}
          tickFormatter={(date) => formatChartAxisDate(date, data.length > 365 ? "monthYear" : "dayMonth")}
        />
        <ThemedYAxis width={36} domain={domain} allowDataOverflow={allowDataOverflow} />
        <Tooltip
          filterNull={false}
          content={({ payload }) => <DayTooltip day={payload?.[0]?.payload} metrics={metrics} />}
        />
        <Legend {...CHART_LEGEND} />
        {metrics.map((metric) => (
          <Line
            key={metric}
            dataKey={metric}
            name={labels[metric]}
            stroke={LEGACY_SERIES_COLORS[metric]}
            strokeWidth={metric === "tss" ? 1 : 2}
            dot={dot}
            connectNulls={false}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

export const TrainingLoadChart = memo(function TrainingLoadChart({ data }: ChartProps) {
  const yAxis = useChartYAxis(numericValues(data, ["tss", "ctl", "atl"]));
  return (
    <ChartShell
      title="Treningsbelastning over tid"
      subtitle="CTL og ATL er vektede snitt av daglig TSS over henholdsvis 42 og 7 dager. De nyeste dagene teller mest."
      controls={yAxis.controls}
      heightClassName="h-[360px]"
    >
      <DailyChart
        data={data}
        metrics={["tss", "ctl", "atl"]}
        domain={yAxis.domain}
        allowDataOverflow={yAxis.allowDataOverflow}
      />
    </ChartShell>
  );
});

export const TrainingFormChart = memo(function TrainingFormChart({ data }: ChartProps) {
  const yAxis = useChartYAxis(numericValues(data, ["form"]));
  return (
    <ChartShell
      title="Belastningsbalanse over tid"
      subtitle="Når balansen er negativ, er den kortsiktige belastningen høyere enn den langsiktige."
      controls={yAxis.controls}
      heightClassName="h-[320px]"
    >
      <DailyChart
        data={data}
        metrics={["form"]}
        domain={yAxis.domain}
        allowDataOverflow={yAxis.allowDataOverflow}
      />
    </ChartShell>
  );
});
