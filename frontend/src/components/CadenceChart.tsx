'use client';

import {
  LineChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
} from 'recharts';
import {
  LEGACY_SERIES_COLORS,
} from '@/components/charts/chartTheme';
import {
  ThemedCartesianGrid,
  ThemedLegend,
  ThemedTooltip,
  ThemedXAxis,
  ThemedYAxis,
} from '@/components/charts/ThemedRecharts';
import { LegacyChartFrame, LegacyChartToggle } from '@/components/charts/ChartShell';
import { Activity } from '../types';
import { getISOWeek, startOfISOWeek, format, getYear, getMonth, startOfMonth, differenceInYears, parseISO, eachWeekOfInterval, eachMonthOfInterval } from 'date-fns';
import { useState } from 'react';
import { axisLabelProps, formatWithUnit } from '@/lib/chartFormatters';
import { getMetricDefinition, SERIES_LABELS } from '@/lib/metrics';
import { ChartHoverLabel, useChartHover } from '@/components/charts/ChartHoverLabel';

const cadenceDef = getMetricDefinition('cadence');

interface CadenceChartProps {
  activities: Activity[];
  title: string;
  timeFilter?: string;
}

const CustomAxisTick = ({ x, y, payload, data }: any) => {
  const item = data[payload.index];
  if (!item || !data || data.length === 0) return null;

  const dateLabel = item.date;
  // Viser ca. 8-10 ticks for å unngå at aksen blir for rotete
  const tickInterval = Math.max(1, Math.floor(data.length / 9));
  
  if (payload.index % tickInterval !== 0) return null;

  return (
    <g transform={`translate(${x},${y})`}>
      <text x={0} y={0} dy={16} textAnchor="middle" fill="#666" fontSize={12}>
        {dateLabel}
      </text>
    </g>
  );
};

const calculateMovingAverage = (data: any[], period: number) => {
  const result = [];
  for (let i = 0; i < data.length; i++) {
    const start = Math.max(0, i - period + 1);
    const subset = data.slice(start, i + 1).map(d => d.cadence).filter(v => v !== null);
    if (subset.length > 0) {
      const avg = subset.reduce((acc, val) => acc + val, 0) / subset.length;
      result.push({ ...data[i], movingAverage: avg });
    } else {
      result.push({ ...data[i], movingAverage: null });
    }
  }
  return result;
};

export default function CadenceChart({ activities, title, timeFilter }: CadenceChartProps) {
  const [showTrend, setShowTrend] = useState(true);
  const { hoverKey, clearHover, onMouseMove } = useChartHover();

  if (activities.length === 0) {
    return (
      <LegacyChartFrame title={title}>
        <p className="text-sm text-slate-500">Ingen data å vise for denne perioden.</p>
      </LegacyChartFrame>
    );
  }

  const activitiesWithCadence = activities.filter(a => a.averageRunningCadenceInStepsPerMinute && a.averageRunningCadenceInStepsPerMinute > 0);

  if (activitiesWithCadence.length === 0) {
    return (
      <LegacyChartFrame title={title}>
        <p className="text-sm text-slate-500">Ingen kadensdata tilgjengelig for denne perioden.</p>
      </LegacyChartFrame>
    );
  }

  const dates = activitiesWithCadence.map(a => parseISO(a.startTimeLocal));
  const timestamps = dates.map(d => d.getTime());
  const minDate = new Date(Math.min(...timestamps));
  const maxDate = new Date(Math.max(...timestamps));

  const showPerActivity = timeFilter === '3m';
  const groupByWeek = !showPerActivity; // Alltid ukeverdier når ikke per aktivitet

  let chartData;
  let groupingTitle = showPerActivity ? '(per økt)' : '(per uke)';
  
  const calculateAverage = (data: number[]) => {
    if (data.length === 0) return 0;
    const sum = data.reduce((a, b) => a + b, 0);
    return sum / data.length;
  }

  if (showPerActivity) {
    chartData = activitiesWithCadence
      .map(activity => ({
        hoverKey: String(activity.activityId),
        date: format(parseISO(activity.startTimeLocal), 'dd.MM.yy'),
        cadence: activity.averageRunningCadenceInStepsPerMinute,
        activityId: activity.activityId,
        name: activity.activityName,
      }));
  } else {
    // Alltid ukeverdier
    const weeklyDataMap = activitiesWithCadence.reduce((acc, activity) => {
      const date = parseISO(activity.startTimeLocal);
      const week = getISOWeek(date);
      const year = getYear(date);
      const weekKey = `${year}-W${String(week).padStart(2, '0')}`;
      
      if (!acc[weekKey]) {
        acc[weekKey] = {
          date: format(startOfISOWeek(date), 'dd.MM.yy'),
          groupKey: weekKey,
          year: year,
          values: []
        };
      }
      acc[weekKey].values.push(activity.averageRunningCadenceInStepsPerMinute || 0);
      return acc;
    }, {} as Record<string, any>);

    const allWeeks = eachWeekOfInterval({ start: minDate, end: maxDate }, { weekStartsOn: 1 });
    
    chartData = allWeeks.map(weekStart => {
      const year = getYear(weekStart);
      const week = getISOWeek(weekStart);
      const weekKey = `${year}-W${String(week).padStart(2, '0')}`;

      if (weeklyDataMap[weekKey] && weeklyDataMap[weekKey].values.length > 0) {
        return {
          hoverKey: weekKey,
          date: format(weekStart, 'dd.MM.yy'),
          groupKey: weekKey,
          year: year,
          cadence: calculateAverage(weeklyDataMap[weekKey].values)
        };
      }
      return {
        hoverKey: weekKey,
        date: format(weekStart, 'dd.MM.yy'),
        groupKey: weekKey,
        year: year,
        cadence: null
      };
    });
  }
  
  const dataWithMovingAverage = calculateMovingAverage(chartData, 24);
  const hoverRow = hoverKey
    ? dataWithMovingAverage.find((row) => row.hoverKey === hoverKey)
    : undefined;
  const formatCadence = (value: number | null | undefined) =>
    value == null || !isFinite(value) ? 'mangler' : formatWithUnit(value, cadenceDef.unit, 1);

  const yAxisDomain = () => {
    const allValues = dataWithMovingAverage
      .flatMap(d => [d.cadence, d.movingAverage])
      .filter(v => v !== null && isFinite(v));
    
    if (allValues.length === 0) return [140, 190];

    const min = Math.min(...allValues);
    const max = Math.max(...allValues);
    const padding = (max - min) * 0.1;

    return [Math.max(0, min - padding), max + padding];
  };

  return (
    <LegacyChartFrame
      title={`${title} ${groupingTitle}`}
      height="400px"
      controls={
        <LegacyChartToggle active={showTrend} onClick={() => setShowTrend(!showTrend)}>
          {showTrend ? 'Skjul trendlinje' : 'Vis trendlinje'}
        </LegacyChartToggle>
      }
    >
      <div className="h-[320px]" onMouseLeave={clearHover}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart
          data={dataWithMovingAverage}
          margin={{ top: 8, right: 16, left: 8, bottom: 8 }}
          onMouseMove={onMouseMove}
        >
          <ThemedCartesianGrid vertical={false} />
          <ThemedXAxis dataKey="hoverKey" interval={0} tick={<CustomAxisTick data={dataWithMovingAverage} />} />
          <ThemedYAxis
            width={56}
            label={axisLabelProps(cadenceDef.axisLabel)}
            domain={yAxisDomain()}
            tickFormatter={(tick) => String(Math.round(tick))}
          />
          <ThemedTooltip
            cursor={{ stroke: '#0f172a', strokeWidth: 1 }}
            formatter={(value: any, name: any) => {
              const formattedName =
                name === 'movingAverage' || name === SERIES_LABELS.movingAverage
                  ? SERIES_LABELS.movingAverage
                  : cadenceDef.displayName;
              return [
                typeof value === 'number'
                  ? formatWithUnit(value, cadenceDef.unit, 1)
                  : value,
                formattedName,
              ];
            }}
            labelFormatter={(_label, payload) => {
              const row = payload && payload.length > 0 ? payload[0].payload : null;
              if (!row) return '';
              if (timeFilter === '3m' && row.name) return `${row.date}: ${row.name}`;
              return `Dato: ${row.date}`;
            }}
          />
          <ThemedLegend
            formatter={(value) =>
              value === 'movingAverage' || value === SERIES_LABELS.movingAverage
                ? SERIES_LABELS.movingAverage
                : cadenceDef.displayName
            }
          />
          <Line
            type="monotone"
            dataKey="cadence"
            stroke={LEGACY_SERIES_COLORS.cadence}
            name="Kadens"
            dot={{ r: 4, fill: LEGACY_SERIES_COLORS.cadence }}
            connectNulls
            activeDot={{ r: 5 }}
          />
          {showTrend && (
            <Line
              type="monotone"
              dataKey="movingAverage"
              stroke={LEGACY_SERIES_COLORS.movingAverage}
              strokeWidth={2}
              name={SERIES_LABELS.movingAverage}
              dot={false}
              activeDot={{ r: 4 }}
            />
          )}
          {hoverKey && hoverRow ? (
            <ReferenceLine
              x={hoverKey}
              stroke="#0f172a"
              strokeWidth={1}
              ifOverflow="extendDomain"
              label={
                <ChartHoverLabel
                  plotLeft={64}
                  lines={[
                    {
                      text: timeFilter === '3m' && hoverRow.name
                        ? `${hoverRow.date}: ${hoverRow.name}`
                        : String(hoverRow.date),
                      color: '#0f172a',
                    },
                    {
                      text: `${cadenceDef.displayName}: ${formatCadence(hoverRow.cadence)}`,
                      color: LEGACY_SERIES_COLORS.cadence,
                    },
                    ...(showTrend
                      ? [{
                        text: `${SERIES_LABELS.movingAverage}: ${formatCadence(hoverRow.movingAverage)}`,
                        color: LEGACY_SERIES_COLORS.movingAverage,
                      }]
                      : []),
                  ]}
                />
              }
            />
          ) : null}
        </LineChart>
      </ResponsiveContainer>
      </div>
    </LegacyChartFrame>
  );
} 