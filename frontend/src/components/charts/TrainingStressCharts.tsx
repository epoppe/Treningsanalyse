"use client";

import { memo } from "react";
import { ChartHoverGuide, useChartHover } from "@/components/charts/ChartHoverLabel";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip } from "recharts";
import {
  CHART_GRID,
  CHART_LEGEND,
  CHART_MARGIN,
  LEGACY_SERIES_COLORS,
} from "@/components/charts/chartTheme";
import { ThemedXAxis, ThemedYAxis } from "@/components/charts/ThemedRecharts";
import { ChartShell } from "@/components/charts/ChartShell";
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

function DailyChart({ data, metrics, showZeroLine = false }: ChartProps & { metrics: Metric[]; showZeroLine?: boolean }) {
  const { hoverKey, clearHover, onMouseMove } = useChartHover();
  const hoverDay = hoverKey ? data.find((day) => day.date === hoverKey) : undefined;
  // Enkeltstående dager mellom to hull er usynlige med bare linjer.
  const isolated = data.some((day, index) => day.tss != null
    && data[index - 1]?.tss == null && data[index + 1]?.tss == null);
  const dot = data.length <= 45 || isolated ? { r: data.length > 365 ? 1 : 2 } : false;
  return (
    <div className="h-full" onMouseLeave={clearHover}>
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={CHART_MARGIN.compact} accessibilityLayer onMouseMove={onMouseMove}>
        <CartesianGrid {...CHART_GRID} vertical={false} />
        <ThemedXAxis
          dataKey="date"
          minTickGap={24}
          tickFormatter={(date) => formatChartAxisDate(date, data.length > 365 ? "monthYear" : "dayMonth")}
        />
        <ThemedYAxis width={36} />
        {showZeroLine ? <ReferenceLine y={0} stroke="#334155" strokeDasharray="4 3" /> : null}
        <Tooltip
          filterNull={false}
          content={({ payload }) => <DayTooltip day={payload?.[0]?.payload} metrics={metrics} />}
        />
        <Legend {...CHART_LEGEND} />
        {metrics.map((metric) => {
          if (metric === "tss") {
            const tssColor = LEGACY_SERIES_COLORS.tss;
            return (
              <Line
                key={metric}
                dataKey={metric}
                name={labels[metric]}
                stroke="none"
                strokeWidth={0}
                dot={{ r: data.length > 365 ? 2 : 2.5, fill: tssColor, strokeWidth: 0 }}
                activeDot={{ r: 4, fill: tssColor }}
                legendType="circle"
                connectNulls={false}
                isAnimationActive={false}
              />
            );
          }
          return (
            <Line
              key={metric}
              dataKey={metric}
              name={labels[metric]}
              stroke={LEGACY_SERIES_COLORS[metric]}
              strokeWidth={2}
              dot={dot}
              connectNulls={false}
              isAnimationActive={false}
            />
          );
        })}
        <ChartHoverGuide
          hoverKey={hoverKey}
          plotLeft={CHART_MARGIN.compact.left + 36}
          lines={hoverDay ? [
            { text: formatChartAxisDate(hoverDay.date, "dayMonth"), color: "#0f172a" },
            ...metrics.flatMap((metric) => {
              const value = hoverDay[metric];
              if (value == null) return [];
              return [{
                text: `${labels[metric]}: ${formatChartNumber(value, metric === "tss" ? 0 : 1)}`,
                color: LEGACY_SERIES_COLORS[metric],
              }];
            }),
          ] : []}
        />
      </LineChart>
    </ResponsiveContainer>
    </div>
  );
}

export const TrainingLoadChart = memo(function TrainingLoadChart({ data }: ChartProps) {
  return (
    <ChartShell
      title="Treningsbelastning over tid"
      subtitle="CTL og ATL er vektede snitt av daglig TSS over henholdsvis 42 og 7 dager. De nyeste dagene teller mest."
      heightClassName="h-[360px]"
    >
      <DailyChart data={data} metrics={["tss", "ctl", "atl"]} />
    </ChartShell>
  );
});

export const TrainingFormChart = memo(function TrainingFormChart({ data }: ChartProps) {
  return (
    <ChartShell
      title="Belastningsbalanse over tid"
      subtitle="Når balansen er negativ, er den kortsiktige belastningen høyere enn den langsiktige."
      heightClassName="h-[320px]"
    >
      <DailyChart data={data} metrics={["form"]} showZeroLine />
    </ChartShell>
  );
});
