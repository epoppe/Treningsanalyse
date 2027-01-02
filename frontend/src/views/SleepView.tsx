'use client';

import { useMemo } from 'react';
import { format } from 'date-fns';
import { useDisplayPeriod } from '@/hooks/useDisplayPeriod';
import { nb } from 'date-fns/locale';
import Link from 'next/link';
import { useSleepData } from '@/hooks/useHealthData';
import { AnalysisBasisPanel } from '@/components/quality/AnalysisBasisPanel';
import { ChartHoverGuide, useChartHover } from '@/components/charts/ChartHoverLabel';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import SleepScoreChart from '@/components/SleepScoreChart';
import {
  Bar,
  BarChart,
  Line,
  LineChart,
  ResponsiveContainer,
} from 'recharts';
import { CHART_MARGIN } from '@/components/charts/chartTheme';
import {
  ThemedCartesianGrid,
  ThemedLegend,
  ThemedTooltip,
  ThemedXAxis,
  ThemedYAxis,
} from '@/components/charts/ThemedRecharts';
import { LegacyChartFrame } from '@/components/charts/ChartShell';
import {
  MetricAlert,
  MetricDateField,
  MetricFilterCard,
  MetricLoading,
  MetricPageLayout,
  MetricPeriodChip,
  MetricPrimaryButton,
} from '@/components/layout/MetricPageLayout';

type SleepDay = {
  date: string;
  sleep_time?: number | null;   // minutter
  sleep_goal?: number | null;   // minutter
  sleep_score?: number | null;  // score
  overall_score?: number | null;  // overall score fra sleep_scores
  deep_sleep?: number | null;   // minutter
  light_sleep?: number | null;  // minutter
  rem_sleep?: number | null;    // minutter
  awake_time?: number | null;   // minutter
  total_sleep?: number | null;  // minutter
};

const PERIODS = [
  { id: '3m', label: '3 mnd' },
  { id: '6m', label: '6 mnd' },
  { id: 'ytd', label: 'År til dato' },
  { id: '12m', label: '12 mnd' },
  { id: '3y', label: '3 år' },
  { id: 'all', label: 'Alt' },
] as const;

const formatDateShort = (iso: string) => format(new Date(iso), 'dd.MM', { locale: nb });

export default function SovnPage() {
  const durationHover = useChartHover();
  const stagesHover = useChartHover();
  const { period: activePeriod, startDate, endDate, setPeriod, setRange } = useDisplayPeriod({
    vocabulary: 'month',
    defaultPeriod: '3m',
  });

  // Bruk React Query for data fetching med automatisk caching
  const { data: sleepData, isLoading: loading, error: queryError } = useSleepData(
    startDate,
    endDate,
    !!startDate && !!endDate
  );

  const error = queryError ? String(queryError) : null;
  const days: SleepDay[] = useMemo(() => (
    sleepData
      ? [...(sleepData as any[])].sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0))
      : []
  ), [sleepData]);

  const coverage = useMemo(() => {
    if (!startDate || !endDate) return null;
    const stored = new Set(days.map((d) => d.date));
    const missing: string[] = [];
    const cursor = new Date(`${startDate}T12:00:00`);
    const end = new Date(`${endDate}T12:00:00`);
    const today = format(new Date(), "yyyy-MM-dd");
    while (cursor <= end) {
      const iso = format(cursor, "yyyy-MM-dd");
      if (iso === today && !stored.has(iso)) {
        cursor.setDate(cursor.getDate() + 1);
        continue;
      }
      if (!stored.has(iso)) missing.push(iso);
      cursor.setDate(cursor.getDate() + 1);
    }
    return { missingCount: missing.length, storedCount: days.length };
  }, [days, startDate, endDate]);

  const handlePeriodChange = (period: string) => {
    setPeriod(period);
  };

  const handleFilterSubmit = () => {
    if (startDate && endDate) setRange(startDate, endDate);
  };

  // Mapp for grafer: konverter minutter til timer for faser og søvntid
  const chartData = useMemo(() => {
    return days.map(d => {
      const sleep_hours_raw = d.sleep_time != null ? d.sleep_time / 60 : null;
      const total_sleep_hours_raw = d.total_sleep != null ? d.total_sleep / 60 : null;

      // Rå verdier for faser (i timer). 0 timer regnes som "mangler" for linjegrafen.
      const deep_val = d.deep_sleep != null ? d.deep_sleep / 60 : null;
      const light_val = d.light_sleep != null ? d.light_sleep / 60 : null;
      const rem_val = d.rem_sleep != null ? d.rem_sleep / 60 : null;

      const phase_sum_raw = (deep_val || 0) + (light_val || 0) + (rem_val || 0);

      // Gyldige verdier for linjegrafen: > 0
      const sleep_hours_valid = sleep_hours_raw && sleep_hours_raw > 0 ? sleep_hours_raw : null;
      const total_sleep_hours_valid = total_sleep_hours_raw && total_sleep_hours_raw > 0 ? total_sleep_hours_raw : null;
      const phase_sum_valid = phase_sum_raw > 0 ? phase_sum_raw : null;

      const merged = (sleep_hours_valid ?? total_sleep_hours_valid ?? phase_sum_valid) ?? null;

      // Bar-grafene: behold 0 for å vise "ingen data" eksplisitt i stacken,
      // men dette påvirker ikke linjen (som bruker merged)
      const deep_hours = deep_val ?? 0;
      const light_hours = light_val ?? 0;
      const rem_hours = rem_val ?? 0;

      return {
        date: d.date,
        sleep_hours: sleep_hours_raw,
        sleep_goal_hours: d.sleep_goal != null ? d.sleep_goal / 60 : null,
        total_sleep_hours: total_sleep_hours_raw,
        sleep_hours_merged: merged,
        deep_hours,
        light_hours,
        rem_hours,
        awake_hours: d.awake_time != null ? d.awake_time / 60 : 0,
        score: d.sleep_score ?? null,
      };
    });
  }, [days]);

  return (
    <MetricPageLayout
      title="Søvn"
      subtitle="Søvntid, faser og søvnscore over tid"
    >
      <MetricFilterCard>
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-wrap gap-2">
            {PERIODS.map((p) => (
              <MetricPeriodChip
                key={p.id}
                active={activePeriod === p.id}
                onClick={() => handlePeriodChange(p.id)}
              >
                {p.label}
              </MetricPeriodChip>
            ))}
          </div>
          <div className="ml-auto flex flex-wrap items-end gap-3">
            <MetricDateField
              id="sovn-start"
              label="Fra dato"
              value={startDate}
              onChange={(v) => {
                setRange(v, endDate);
              }}
            />
            <MetricDateField
              id="sovn-end"
              label="Til dato"
              value={endDate}
              onChange={(v) => {
                setRange(startDate, v);
              }}
            />
            <MetricPrimaryButton
              onClick={handleFilterSubmit}
              disabled={!startDate || !endDate || loading}
            >
              {loading ? 'Laster...' : 'Filtrer periode'}
            </MetricPrimaryButton>
          </div>
        </div>
      </MetricFilterCard>

      {error ? <MetricAlert>{error}</MetricAlert> : null}
      {startDate && endDate ? <AnalysisBasisPanel analysis="sleep" startDate={startDate} endDate={endDate} /> : null}
      {endDate ? (
        <p className="text-sm">
          <Link className="underline" href={`/analyse/restitusjon?visning=natt&date=${endDate}`}>Se natt for {endDate}</Link>
        </p>
      ) : null}

      {coverage && coverage.missingCount > 0 ? (
        <MetricAlert>
          {coverage.missingCount} {coverage.missingCount === 1 ? "dag mangler" : "dager mangler"} lagret søvn i perioden.
          Tilgjengelige netter vises likevel. Manglende søvnscore betyr ikke at natten mangler.
          {" "}
          <Link href="/synkronisering" className="underline">Etterfyll via synkronisering</Link>
          {" · "}
          <Link href={`/analyse/restitusjon?visning=natt&date=${endDate || ""}`} className="underline">Se natt</Link>
          {" "}eller reparasjon.
        </MetricAlert>
      ) : null}

      {loading && days.length === 0 ? (
        <MetricLoading>Laster søvndata...</MetricLoading>
      ) : (
        <>
          {/* Overall Score graf */}
          <SleepScoreChart
            data={days.map(d => ({
              date: d.date,
              overall_score: d.overall_score ?? null,
              rolling_avg_7d: null
            }))}
            title="Søvnscore"
          />
          <p className="text-xs text-slate-500">
            Søvnscore <InfoTooltip metric="sleep_score" />
            {" · "}Søvnvarighet <InfoTooltip metric="sleep_duration" />
            {" · "}Dyp søvn <InfoTooltip metric="sleep_deep" />
            {" · "}Lett søvn <InfoTooltip metric="sleep_light" />
            {" · "}REM <InfoTooltip metric="sleep_rem" />
            {" · "}Våken tid <InfoTooltip metric="sleep_awake" />
          </p>

          {/* Søvntid vs mål */}
          <LegacyChartFrame title="Søvntid (timer) og søvnmål" height="400px">
            <div className="h-[400px]" onMouseLeave={durationHover.clearHover}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={chartData}
                  margin={CHART_MARGIN.default}
                  onMouseMove={durationHover.onMouseMove}
                  onClick={(state) => {
                    const day = state?.activePayload?.[0]?.payload?.date || state?.activeLabel;
                    if (typeof day === "string") window.location.assign(`/analyse/restitusjon?visning=natt&date=${day.slice(0, 10)}`);
                  }}
                >
                  <ThemedCartesianGrid />
                  <ThemedXAxis dataKey="date" tickFormatter={formatDateShort} />
                  <ThemedYAxis yAxisId="left" label={{ value: 'Timer', angle: -90, position: 'insideLeft' }} />
                  <ThemedTooltip formatter={(v: any, n: any) => [n?.toLowerCase().includes('score') ? v : `${v?.toFixed ? v.toFixed(1) : v} t`, n]} labelFormatter={(l) => format(new Date(l), 'EEEE, dd. MMMM yyyy', { locale: nb })} />
                  <ThemedLegend />
                  <Line yAxisId="left" type="monotone" dataKey="sleep_hours_merged" name="Søvntid" stroke="#3498db" dot={false} strokeWidth={2} connectNulls />
                  <Line yAxisId="left" type="monotone" dataKey="sleep_goal_hours" name="Mål" stroke="#95a5a6" dot={false} strokeDasharray="5 5" />
                  <ChartHoverGuide
                    hoverKey={durationHover.hoverKey}
                    yAxisId="left"
                    plotLeft={48}
                    lines={(() => {
                      const row = chartData.find((item) => item.date === durationHover.hoverKey);
                      if (!row) return [];
                      const lines = [{ text: format(new Date(row.date), 'dd.MM.yyyy'), color: '#0f172a' }];
                      if (row.sleep_hours_merged != null) lines.push({ text: `Søvntid: ${Number(row.sleep_hours_merged).toFixed(1)} t`, color: '#3498db' });
                      if (row.sleep_goal_hours != null) lines.push({ text: `Mål: ${Number(row.sleep_goal_hours).toFixed(1)} t`, color: '#95a5a6' });
                      return lines;
                    })()}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </LegacyChartFrame>

          {/* Søvnfaser */}
          <LegacyChartFrame title="Søvnfaser per dag (timer)" height="400px">
            <div className="h-[400px]" onMouseLeave={stagesHover.clearHover}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={CHART_MARGIN.default} onMouseMove={stagesHover.onMouseMove}>
                  <ThemedCartesianGrid />
                  <ThemedXAxis dataKey="date" tickFormatter={formatDateShort} />
                  <ThemedYAxis label={{ value: 'Timer', angle: -90, position: 'insideLeft' }} />
                  <ThemedTooltip formatter={(v: any, n: any) => [`${v?.toFixed ? v.toFixed(1) : v} t`, n]} labelFormatter={(l) => format(new Date(l), 'EEEE, dd. MMMM yyyy', { locale: nb })} />
                  <ThemedLegend />
                  <Bar stackId="sleep" dataKey="deep_hours" name="Dyp" fill="#2ecc71" />
                  <Bar stackId="sleep" dataKey="light_hours" name="Lett" fill="#3498db" />
                  <Bar stackId="sleep" dataKey="rem_hours" name="REM" fill="#9b59b6" />
                  <Bar stackId="sleep" dataKey="awake_hours" name="Våken" fill="#e74c3c" />
                  <ChartHoverGuide
                    hoverKey={stagesHover.hoverKey}
                    plotLeft={48}
                    lines={(() => {
                      const row = chartData.find((item) => item.date === stagesHover.hoverKey);
                      if (!row) return [];
                      return [
                        { text: format(new Date(row.date), 'dd.MM.yyyy'), color: '#0f172a' },
                        { text: `Dyp: ${Number(row.deep_hours).toFixed(1)} t`, color: '#2ecc71' },
                        { text: `Lett: ${Number(row.light_hours).toFixed(1)} t`, color: '#3498db' },
                        { text: `REM: ${Number(row.rem_hours).toFixed(1)} t`, color: '#9b59b6' },
                        { text: `Våken: ${Number(row.awake_hours).toFixed(1)} t`, color: '#e74c3c' },
                      ];
                    })()}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </LegacyChartFrame>
        </>
      )}
    </MetricPageLayout>
  );
}
