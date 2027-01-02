'use client';

import {
  LineChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
} from 'recharts';
import {
  chartColor,
  LEGACY_SERIES_COLORS,
} from '@/components/charts/chartTheme';
import {
  ThemedCartesianGrid,
  ThemedLegend,
  ThemedTooltip,
  ThemedXAxis,
  ThemedYAxis,
} from '@/components/charts/ThemedRecharts';
import { LegacyChartFrame, LegacyChartToggle, LegacyInfoPanel } from '@/components/charts/ChartShell';
import { Activity } from '../types';
import { getISOWeek, startOfISOWeek, format, getYear, getMonth, startOfMonth, differenceInYears, parseISO, eachWeekOfInterval, eachMonthOfInterval } from 'date-fns';
import { useState } from 'react';
import { axisLabelProps } from '@/lib/chartFormatters';
import { economyChartSummary } from '@/lib/runningEconomyChartSummary';
import { getMetricDefinition, SERIES_LABELS } from '@/lib/metrics';
import { ChartHoverLabel, useChartHover } from '@/components/charts/ChartHoverLabel';
import {
  gradeAndTemperatureAdjustedEconomy,
  observedRunningEconomy,
} from '@/lib/adjustedRunningEconomy';

const economyDef = getMetricDefinition('runningEconomy');
const ECONOMY_Y_AXIS_WIDTH = 56;
const ECONOMY_MARGIN = { top: 8, right: 16, left: 8, bottom: 8 };

function formatEconomyValue(value: number | null | undefined) {
  if (value == null || !isFinite(value)) return 'mangler';
  return new Intl.NumberFormat('nb-NO', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
}

interface RunningEconomyChartProps {
  activities: Activity[];
  title: string;
  timeFilter: string;
  adjustment?: 'observed' | 'grade-temperature';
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
    const subset = data.slice(start, i + 1).map(d => d.economy).filter(v => v !== null);
    if (subset.length > 0) {
      const avg = subset.reduce((acc, val) => acc + val, 0) / subset.length;
      result.push({ ...data[i], movingAverage: avg });
    } else {
      result.push({ ...data[i], movingAverage: null });
    }
  }
  return result;
};

export default function RunningEconomyChart({
  activities,
  title,
  timeFilter,
  adjustment = 'observed',
}: RunningEconomyChartProps) {
  const [showTrend, setShowTrend] = useState(true);
  const { hoverKey, clearHover, onMouseMove } = useChartHover();
  const adjusted = adjustment === 'grade-temperature';
  const seriesName = adjusted ? 'Justert løpsøkonomi' : economyDef.displayName;
  const economyFor = (activity: Activity) =>
    adjusted ? gradeAndTemperatureAdjustedEconomy(activity) : observedRunningEconomy(activity);

  if (activities.length === 0) {
    return (
      <LegacyChartFrame title={title}>
        <p className="text-sm text-slate-500">Ingen løpedata tilgjengelig for denne perioden.</p>
      </LegacyChartFrame>
    );
  }

  const runningActivities = activities
    .filter(
      (a) =>
        a.activityType?.typeKey &&
        a.activityType.typeKey.includes("running") &&
        !a.activityType.typeKey.includes("treadmill")
    )
    .filter((a) => a.distance && a.distance > 1 && economyFor(a) !== null)
    .sort(
      (a, b) =>
        new Date(a.startTimeLocal).getTime() - new Date(b.startTimeLocal).getTime()
    );

  if (runningActivities.length === 0) {
    return (
      <LegacyChartFrame title={title}>
        <p className="text-sm text-slate-500">
          {adjusted
            ? 'Ingen løpeøkter med både stigningsjustert fart og temperatur i denne perioden.'
            : 'Ingen relevante løpedata for å kalkulere løpsøkonomi.'}
        </p>
      </LegacyChartFrame>
    );
  }

  let chartData;
  let groupingTitle;

  const processGroup = (activities: Activity[]) => {
    const economyValues = activities
      .map((a) => economyFor(a))
      .filter((e): e is number => e !== null && isFinite(e));

    if (economyValues.length === 0) return null;
    return economyValues.reduce((a, b) => a + b, 0) / economyValues.length;
  };

  if (timeFilter === '3m') {
    groupingTitle = '(per aktivitet)';
    chartData = runningActivities.map((a) => ({
      hoverKey: String(a.activityId),
      date: format(parseISO(a.startTimeLocal), 'dd.MM.yy'),
      economy: economyFor(a),
      name: a.activityName,
    }));
  } else {
    const dates = runningActivities.map((a) => parseISO(a.startTimeLocal));
    const timestamps = dates.map(d => d.getTime());
    const minDate = new Date(Math.min(...timestamps));
    const maxDate = new Date(Math.max(...timestamps));
    const yearSpan = differenceInYears(maxDate, minDate);
    const groupByMonth = yearSpan >= 2;
    groupingTitle = groupByMonth ? '(per måned)' : '(per uke)';
    
    if (groupByMonth) {
      const monthlyDataMap = runningActivities.reduce((acc, activity) => {
        const date = new Date(activity.startTimeLocal);
        const year = getYear(date);
        const month = getMonth(date);
        const monthKey = `${year}-${String(month + 1).padStart(2, "0")}`;

        if (!acc[monthKey]) {
          acc[monthKey] = {
            activities: [],
            date: format(startOfMonth(date), "MMM yy"),
            groupKey: monthKey,
            year: year,
          };
        }
        acc[monthKey].activities.push(activity);
        return acc;
      }, {} as Record<string, any>);
  
      const allMonths = eachMonthOfInterval({
        start: minDate,
        end: maxDate,
      });
  
      chartData = allMonths.map((monthStart) => {
        const year = getYear(monthStart);
        const month = getMonth(monthStart);
        const monthKey = `${year}-${String(month + 1).padStart(2, "0")}`;
        const economy = monthlyDataMap[monthKey]
          ? processGroup(monthlyDataMap[monthKey].activities)
          : null;
  
        return {
          hoverKey: monthKey,
          date: format(monthStart, "MMM yy"),
          groupKey: monthKey,
          year: year,
          economy: economy,
        };
      });
    } else {
      const weeklyDataMap = runningActivities.reduce((acc, activity) => {
        const date = new Date(activity.startTimeLocal);
        const week = getISOWeek(date);
        const year = getYear(date);
        const weekKey = `${year}-W${String(week).padStart(2, "0")}`;
  
        if (!acc[weekKey]) {
          acc[weekKey] = {
            activities: [],
            date: format(startOfISOWeek(date), "dd.MM.yy"),
            groupKey: weekKey,
            year: year,
          };
        }
        acc[weekKey].activities.push(activity);
        return acc;
      }, {} as Record<string, any>);
  
      const allWeeks = eachWeekOfInterval(
        { start: minDate, end: maxDate },
        { weekStartsOn: 1 }
      );
  
      chartData = allWeeks.map((weekStart) => {
        const year = getYear(weekStart);
        const week = getISOWeek(weekStart);
        const weekKey = `${year}-W${String(week).padStart(2, "0")}`;
        const economy = weeklyDataMap[weekKey]
          ? processGroup(weeklyDataMap[weekKey].activities)
          : null;
  
        return {
          hoverKey: weekKey,
          date: format(weekStart, "dd.MM.yy"),
          groupKey: weekKey,
          year: year,
          economy: economy,
        };
      });
    }
  }

  const movingAveragePeriod = timeFilter === '3m' ? 10 : 24;
  const dataWithMovingAverage = calculateMovingAverage(chartData, movingAveragePeriod);
  const summary = economyChartSummary(dataWithMovingAverage);
  const formatSummary = (value: number | null | undefined) =>
    value == null ? '—' : formatEconomyValue(value);
  const hoverRow = hoverKey
    ? dataWithMovingAverage.find((row) => row.hoverKey === hoverKey)
    : undefined;

  const yAxisDomain = () => {
    const allValues = dataWithMovingAverage
      .flatMap(d => [d.economy, d.movingAverage])
      .filter(v => v !== null && isFinite(v));
    
    if (allValues.length === 0) return [0, 1];

    const min = Math.min(...allValues);
    const max = Math.max(...allValues);
    const padding = (max - min) * 0.1;

    return [Math.max(0, min - padding), max + padding];
  };

  return (
    <LegacyChartFrame
      title={`${title} ${groupingTitle}`}
      subtitle={
        adjusted
          ? 'Farten er stigningsjustert. Over 18 °C er varmetapet lagt tilbake med 1 % per grad, maks 15 %. Økter uten stigningsjustert fart eller temperatur, eller med urimelig fartsavvik, er utelatt.'
          : undefined
      }
      height="400px"
      controls={
        <LegacyChartToggle active={showTrend} onClick={() => setShowTrend(!showTrend)}>
          {showTrend ? 'Skjul trendlinje' : 'Vis trendlinje'}
        </LegacyChartToggle>
      }
    >
      <LegacyInfoPanel>
        <div className="flex flex-wrap gap-x-6 gap-y-1">
          <span>
            Min: <strong>{formatSummary(summary.min?.value)}</strong>
            {summary.min ? ` (${summary.min.date})` : ''}
          </span>
          <span>
            Maks: <strong>{formatSummary(summary.max?.value)}</strong>
            {summary.max ? ` (${summary.max.date})` : ''}
          </span>
          <span>
            Siste trend: <strong>{formatSummary(summary.latestTrend?.value)}</strong>
            {summary.latestTrend ? ` (${summary.latestTrend.date})` : ''}
          </span>
        </div>
      </LegacyInfoPanel>
      <div className="h-[320px]" onMouseLeave={clearHover}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart
          data={dataWithMovingAverage}
          margin={ECONOMY_MARGIN}
          onMouseMove={onMouseMove}
        >
          <ThemedCartesianGrid vertical={false} />
          <ThemedXAxis dataKey="hoverKey" interval={0} tick={<CustomAxisTick data={dataWithMovingAverage} />} />
          <ThemedYAxis
            width={ECONOMY_Y_AXIS_WIDTH}
            label={axisLabelProps(economyDef.displayName)}
            domain={yAxisDomain()}
            tickFormatter={(tick) => tick.toFixed(2)}
          />
          <ThemedTooltip
            cursor={{ stroke: '#0f172a', strokeWidth: 1 }}
            formatter={(value: any, name: any) => {
              const isTrend =
                name === 'movingAverage' ||
                name === SERIES_LABELS.trend6m ||
                String(name).includes('Trend');
              const formattedName = isTrend ? SERIES_LABELS.trend6m : seriesName;
              return [
                typeof value === 'number' ? formatEconomyValue(value) : value,
                formattedName,
              ];
            }}
            labelFormatter={(_label, payload) => {
              const row = payload && payload.length > 0 ? payload[0].payload : null;
              if (!row) return '';
              if (timeFilter === '3m' && row.name) {
                return `${row.date}: ${row.name}`;
              }
              return `Dato: ${row.date}`;
            }}
          />
          <ThemedLegend
            formatter={(value) =>
              value === 'movingAverage' || value === SERIES_LABELS.trend6m
                ? SERIES_LABELS.trend6m
                : seriesName
            }
          />
          <Line
            type="monotone"
            dataKey="economy"
            stroke={chartColor(0)}
            name={seriesName}
            connectNulls
            activeDot={{ r: 4 }}
          />
          {showTrend && (
            <Line
              type="monotone"
              dataKey="movingAverage"
              stroke={LEGACY_SERIES_COLORS.movingAverage}
              name={SERIES_LABELS.trend6m}
              strokeWidth={2}
              dot={false}
              connectNulls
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
                  plotLeft={ECONOMY_MARGIN.left + ECONOMY_Y_AXIS_WIDTH}
                  lines={[
                    {
                      text: timeFilter === '3m' && hoverRow.name
                        ? `${hoverRow.date}: ${hoverRow.name}`
                        : String(hoverRow.date),
                      color: '#0f172a',
                    },
                    {
                      text: `${seriesName}: ${formatEconomyValue(hoverRow.economy)}`,
                      color: chartColor(0),
                    },
                    ...(showTrend
                      ? [{
                        text: `${SERIES_LABELS.trend6m}: ${formatEconomyValue(hoverRow.movingAverage)}`,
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