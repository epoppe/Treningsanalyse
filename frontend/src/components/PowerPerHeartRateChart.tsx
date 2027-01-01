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
import { LegacyChartFrame, LegacyChartToggle } from '@/components/charts/ChartShell';
import { Activity } from '../types';
import { getISOWeek, startOfISOWeek, format, getYear, getMonth, startOfMonth, differenceInYears, parseISO, eachWeekOfInterval, eachMonthOfInterval } from 'date-fns';
import { useState } from 'react';
import { axisLabelProps, formatWithUnit } from '@/lib/chartFormatters';
import { getMetricDefinition, SERIES_LABELS } from '@/lib/metrics';
import { ChartHoverLabel, useChartHover } from '@/components/charts/ChartHoverLabel';

const powerDef = getMetricDefinition('powerPerHr');

interface PowerPerHeartRateChartProps {
  activities: Activity[];
  title: string;
  timeFilter: string;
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
    const subset = data.slice(start, i + 1).map(d => d.powerPerHR).filter(v => v !== null && isFinite(v));

    if (subset.length > 0) {
      const avg = subset.reduce((acc, val) => acc + val, 0) / subset.length;
      result.push({ ...data[i], movingAverage: avg });
    } else {
      result.push({ ...data[i], movingAverage: null });
    }
  }
  return result;
};

export default function PowerPerHeartRateChart({
  activities,
  title,
  timeFilter,
}: PowerPerHeartRateChartProps) {
  const [showTrend, setShowTrend] = useState(true);
  const { hoverKey, clearHover, onMouseMove } = useChartHover();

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
    .filter((a) => a.averageHR && a.averagePowerWatts && a.averageHR > 0 && a.averagePowerWatts > 0)
    .sort(
      (a, b) =>
        new Date(a.startTimeLocal).getTime() - new Date(b.startTimeLocal).getTime()
    );

  if (runningActivities.length === 0) {
    return (
      <LegacyChartFrame title={title}>
        <p className="text-sm text-slate-500">Ingen relevante løpedata med power og puls for å kalkulere Power/Puls.</p>
      </LegacyChartFrame>
    );
  }

  let chartData;
  let groupingTitle;

  const processGroup = (activities: Activity[]) => {
    const powerPerHRValues = activities
      .map((a) => {
        if (a.averagePowerWatts && a.averageHR && a.averageHR > 0) {
          return a.averagePowerWatts / a.averageHR;
        }
        return null;
      })
      .filter((e): e is number => e !== null && isFinite(e as number));

    if (powerPerHRValues.length === 0) return null;
    return powerPerHRValues.reduce((a, b) => a + b, 0) / powerPerHRValues.length;
  };

  if (timeFilter === '3m') {
    groupingTitle = '(per aktivitet)';
    chartData = runningActivities.map((a) => {
      const powerPerHR = a.averagePowerWatts && a.averageHR ? a.averagePowerWatts / a.averageHR : null;
      return {
        hoverKey: String(a.activityId),
        date: format(parseISO(a.startTimeLocal), 'dd.MM.yy'),
        powerPerHR: powerPerHR,
        name: a.activityName,
      };
    });
  } else {
    // Gruppering per uke eller måned
    const dates = runningActivities.map(a => parseISO(a.startTimeLocal));
    const timestamps = dates.map(d => d.getTime());
    const minDate = new Date(Math.min(...timestamps));
    const maxDate = new Date(Math.max(...timestamps));
    const yearSpan = differenceInYears(maxDate, minDate);
    const groupByMonth = yearSpan >= 2;

    if (groupByMonth) {
      groupingTitle = '(per måned)';
      const allMonths = eachMonthOfInterval({ start: minDate, end: maxDate });
      
      chartData = allMonths.map(monthStart => {
        const year = getYear(monthStart);
        const month = getMonth(monthStart);
        const monthKey = `${year}-${String(month + 1).padStart(2, '0')}`;
        
        const monthActivities = runningActivities.filter(a => {
          const activityDate = parseISO(a.startTimeLocal);
          return getYear(activityDate) === year && getMonth(activityDate) === month;
        });
        
        const powerPerHR = processGroup(monthActivities);
        
        return {
          hoverKey: monthKey,
          date: format(monthStart, "MMM yy"),
          groupKey: monthKey,
          year: year,
          powerPerHR: powerPerHR,
        };
      });
    } else {
      groupingTitle = '(per uke)';
      const allWeeks = eachWeekOfInterval({ start: minDate, end: maxDate }, { weekStartsOn: 1 });
      
      chartData = allWeeks.map(weekStart => {
        const year = getYear(weekStart);
        const week = getISOWeek(weekStart);
        const weekKey = `${year}-W${String(week).padStart(2, '0')}`;
        
        const weekActivities = runningActivities.filter(a => {
          const activityDate = parseISO(a.startTimeLocal);
          const activityWeek = getISOWeek(activityDate);
          const activityYear = getYear(activityDate);
          return activityYear === year && activityWeek === week;
        });
        
        const powerPerHR = processGroup(weekActivities);
        
        return {
          hoverKey: weekKey,
          date: format(weekStart, "dd.MM.yy"),
          groupKey: weekKey,
          year: year,
          powerPerHR: powerPerHR,
        };
      });
    }
  }

  const movingAveragePeriod = timeFilter === '3m' ? 10 : 24;
  const dataWithMovingAverage = calculateMovingAverage(chartData, movingAveragePeriod);
  const hoverRow = hoverKey
    ? dataWithMovingAverage.find((row) => row.hoverKey === hoverKey)
    : undefined;
  const formatPower = (value: number | null | undefined) =>
    value == null || !isFinite(value) ? 'mangler' : formatWithUnit(value, powerDef.unit, 2);

  const yAxisDomain = () => {
    const allValues = dataWithMovingAverage
      .flatMap(d => [d.powerPerHR, d.movingAverage])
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
            label={axisLabelProps(powerDef.axisLabel)}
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
              const formattedName = isTrend ? SERIES_LABELS.trend6m : powerDef.displayName;
              return [
                typeof value === 'number'
                  ? formatWithUnit(value, powerDef.unit, 2)
                  : value,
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
                : powerDef.displayName
            }
          />
          <Line
            type="monotone"
            dataKey="powerPerHR"
            stroke={LEGACY_SERIES_COLORS.vo2}
            name="Power/Puls"
            connectNulls
            activeDot={{ r: 4 }}
          />
          {showTrend && (
            <Line
              type="monotone"
              dataKey="movingAverage"
              stroke={LEGACY_SERIES_COLORS.form}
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
                  plotLeft={64}
                  lines={[
                    {
                      text: timeFilter === '3m' && hoverRow.name
                        ? `${hoverRow.date}: ${hoverRow.name}`
                        : String(hoverRow.date),
                      color: '#0f172a',
                    },
                    {
                      text: `${powerDef.displayName}: ${formatPower(hoverRow.powerPerHR)}`,
                      color: LEGACY_SERIES_COLORS.vo2,
                    },
                    ...(showTrend
                      ? [{
                        text: `${SERIES_LABELS.trend6m}: ${formatPower(hoverRow.movingAverage)}`,
                        color: LEGACY_SERIES_COLORS.form,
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