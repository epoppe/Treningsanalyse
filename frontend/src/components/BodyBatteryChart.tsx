import React from 'react';
import {
  Line,
  LineChart,
  ResponsiveContainer,
} from 'recharts';
import {
  CHART_MARGIN,
  LEGACY_SERIES_COLORS,
} from '@/components/charts/chartTheme';
import {
  ThemedCartesianGrid,
  ThemedLegend,
  ThemedTooltip,
  ThemedXAxis,
  ThemedYAxis,
} from '@/components/charts/ThemedRecharts';
import { LegacyChartFrame } from '@/components/charts/ChartShell';
import { ChartHoverGuide, useChartHover } from '@/components/charts/ChartHoverLabel';
import { format, parseISO } from 'date-fns';
import { nb } from 'date-fns/locale';
import { axisLabelProps, formatChartTooltipDate } from '@/lib/chartFormatters';
import { getMetricDefinition } from '@/lib/metrics';

const bodyBatteryDef = getMetricDefinition('bodyBattery');

interface BodyBatteryData {
  date: string;
  max_body_battery: number | null;
  min_body_battery: number | null;
  body_battery_charged: number | null;
  body_battery_drained: number | null;
  body_battery_charged_start: number | null;
  body_battery_drained_start: number | null;
  net_charge: number | null;
}

interface BodyBatteryChartProps {
  data: BodyBatteryData[];
  title: string;
  movingAverageDays?: number;
  showMovingAverageOnly?: boolean;
  hideDots?: boolean;
}

const CustomAxisTick = ({ x, y, payload }: any) => (
  <g transform={`translate(${x},${y})`}>
    <text x={0} y={0} dy={16} textAnchor="middle" fill="#666" fontSize={12}>
      {format(parseISO(payload.value), 'dd.MM', { locale: nb })}
    </text>
  </g>
);

const CustomTooltip = ({ active, payload, label }: any) => {
  if (active && payload && payload.length) {
    const date = formatChartTooltipDate(label);
    
    return (
      <div style={{
        backgroundColor: 'white',
        border: '1px solid #ccc',
        borderRadius: '4px',
        padding: '10px',
        boxShadow: '0 2px 4px rgba(0,0,0,0.1)'
      }}>
        <p style={{ margin: '0 0 8px 0', fontWeight: 'bold' }}>{date}</p>
        {payload.map((entry: any, index: number) => (
          <p key={index} style={{ 
            margin: '4px 0', 
            color: entry.color,
            fontSize: '14px'
          }}>
            {entry.name}: {entry.value !== null ? `${entry.value} poeng` : 'Ingen data'}
          </p>
        ))}
      </div>
    );
  }
  return null;
};

const BodyBatteryChart: React.FC<BodyBatteryChartProps> = ({ data, title, movingAverageDays, showMovingAverageOnly = false, hideDots = false }) => {
  const { hoverKey, clearHover, onMouseMove } = useChartHover();
  // Filtrer ut dager uten data
  const filteredData = data.filter(item => 
    item.max_body_battery !== null || 
    item.min_body_battery !== null ||
    item.body_battery_charged_start !== null ||
    item.body_battery_drained_start !== null
  );

  // Sorter kronologisk for glidende snitt
  const sortedData = [...filteredData].sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));

  // Beregn glidende snitt pr. felt
  const calcMovingAverage = (days: number) => {
    const keys: (keyof BodyBatteryData)[] = [
      'max_body_battery',
      'min_body_battery',
      'body_battery_charged_start',
      'body_battery_drained_start',
    ];
    const result: BodyBatteryData[] = [] as any;
    for (let i = 0; i < sortedData.length; i += 1) {
      const windowStart = Math.max(0, i - (days - 1));
      const point: any = { date: sortedData[i].date };
      for (const key of keys) {
        let sum = 0;
        let count = 0;
        for (let j = windowStart; j <= i; j += 1) {
          const val = sortedData[j][key];
          if (typeof val === 'number') {
            sum += val;
            count += 1;
          }
        }
        point[key] = count > 0 ? sum / count : null;
      }
      point.net_charge = null;
      result.push(point as BodyBatteryData);
    }
    return result;
  };

  const dataForChart = movingAverageDays && showMovingAverageOnly
    ? calcMovingAverage(movingAverageDays)
    : sortedData;

  if (dataForChart.length === 0) {
    return (
      <LegacyChartFrame title={title}>
        <p className="text-sm text-slate-500">Ingen Body Battery-data tilgjengelig for valgt periode</p>
      </LegacyChartFrame>
    );
  }

  return (
    <LegacyChartFrame title={title} height="480px">
      <div className="h-[400px]" onMouseLeave={clearHover}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart
          data={dataForChart}
          margin={CHART_MARGIN.legacy}
          onMouseMove={onMouseMove}
          onClick={(state) => {
            const day = state?.activePayload?.[0]?.payload?.date || state?.activeLabel;
            if (typeof day === "string") window.location.assign(`/analyse/restitusjon?visning=dogn&date=${day.slice(0, 10)}`);
          }}
        >
          <ThemedCartesianGrid />
          <ThemedXAxis
            dataKey="date"
            tick={<CustomAxisTick />}
            interval="preserveStartEnd"
          />
          <ThemedYAxis
            domain={[0, 100]}
            label={axisLabelProps(bodyBatteryDef.axisLabel)}
            tickFormatter={(value) => `${value}`}
          />
          <ThemedTooltip content={<CustomTooltip />} />
          <ThemedLegend />
          
          <Line
            type="monotone"
            dataKey="max_body_battery"
            stroke={LEGACY_SERIES_COLORS.bodyBatteryHigh}
            strokeWidth={2}
            dot={hideDots ? false : { fill: LEGACY_SERIES_COLORS.bodyBatteryHigh, strokeWidth: 2, r: 4 }}
            activeDot={{ r: 6 }}
            name="Høyeste Body Battery"
            connectNulls={false}
          />
          
          <Line
            type="monotone"
            dataKey="min_body_battery"
            stroke={LEGACY_SERIES_COLORS.bodyBatteryLow}
            strokeWidth={2}
            dot={hideDots ? false : { fill: LEGACY_SERIES_COLORS.bodyBatteryLow, strokeWidth: 2, r: 4 }}
            activeDot={{ r: 6 }}
            name="Laveste Body Battery"
            connectNulls={false}
          />
          
          <Line
            type="monotone"
            dataKey="body_battery_charged_start"
            stroke={LEGACY_SERIES_COLORS.bodyBatteryCharged}
            strokeWidth={2}
            dot={hideDots ? false : { fill: LEGACY_SERIES_COLORS.bodyBatteryCharged, strokeWidth: 2, r: 4 }}
            activeDot={{ r: 6 }}
            name="Start (Oppladet)"
            connectNulls={false}
          />
          
          <Line
            type="monotone"
            dataKey="body_battery_drained_start"
            stroke={LEGACY_SERIES_COLORS.bodyBatteryDrained}
            strokeWidth={2}
            dot={hideDots ? false : { fill: LEGACY_SERIES_COLORS.bodyBatteryDrained, strokeWidth: 2, r: 4 }}
            activeDot={{ r: 6 }}
            name="Start (Utladet)"
            connectNulls={false}
          />
          <ChartHoverGuide
            hoverKey={hoverKey}
            plotLeft={CHART_MARGIN.legacy.left + 48}
            lines={(() => {
              const row = dataForChart.find((item) => item.date === hoverKey);
              if (!row) return [];
              const entries: Array<[string, number | null, string]> = [
                ['Høyeste', row.max_body_battery, LEGACY_SERIES_COLORS.bodyBatteryHigh],
                ['Laveste', row.min_body_battery, LEGACY_SERIES_COLORS.bodyBatteryLow],
                ['Oppladet', row.body_battery_charged_start, LEGACY_SERIES_COLORS.bodyBatteryCharged],
                ['Utladet', row.body_battery_drained_start, LEGACY_SERIES_COLORS.bodyBatteryDrained],
              ];
              return [
                { text: format(parseISO(row.date), 'dd.MM.yyyy'), color: '#0f172a' },
                ...entries
                  .filter((entry) => entry[1] != null)
                  .map(([name, value, color]) => ({ text: `${name}: ${Math.round(Number(value))}`, color })),
              ];
            })()}
          />
        </LineChart>
      </ResponsiveContainer>
      </div>
    </LegacyChartFrame>
  );
};

export default BodyBatteryChart; 