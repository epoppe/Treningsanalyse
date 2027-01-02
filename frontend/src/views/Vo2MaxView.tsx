'use client';

import { useMemo } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { analysisKeys } from '@/hooks/useAnalysis';
import { useDisplayPeriod } from '@/hooks/useDisplayPeriod';
import styled from 'styled-components';
import { Line, LineChart, ResponsiveContainer } from 'recharts';
import { CHART_MARGIN, LEGACY_SERIES_COLORS } from '@/components/charts/chartTheme';
import {
  ThemedCartesianGrid,
  ThemedLegend,
  ThemedTooltip,
  ThemedXAxis,
  ThemedYAxis,
} from '@/components/charts/ThemedRecharts';
import { axisLabelProps, formatWithUnit } from '@/lib/chartFormatters';
import { getMetricDefinition } from '@/lib/metrics';
import { LegacyChartFrame } from '@/components/charts/ChartShell';
import { analysisApi } from '@/utils/api';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { ChartHoverGuide, useChartHover } from '@/components/charts/ChartHoverLabel';
import { format, subDays, subMonths, startOfDay } from 'date-fns';
import { nb } from 'date-fns/locale';

const PageContainer = styled.div`
  padding: 0;
  max-width: none;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 1rem;
`;

const Title = styled.h2`
  color: #0f172a;
  margin-bottom: 1rem;
  text-align: left;
  font-size: 1.5rem;
  font-weight: 600;
`;

const FilterContainer = styled.div`
  background: white;
  padding: 1.5rem;
  border-radius: 0.75rem;
  border: 1px solid #e2e8f0;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  margin-bottom: 2rem;
  display: flex;
  gap: 1rem;
  flex-wrap: wrap;
  align-items: center;
`;

const FilterGroup = styled.div`
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
`;

const Label = styled.label`
  font-weight: 500;
  color: #374151;
  font-size: 0.9rem;
`;

const Input = styled.input`
  padding: 0.5rem;
  border: 1px solid #d1d5db;
  border-radius: 4px;
  font-size: 0.9rem;
  
  &:focus {
    outline: none;
    border-color: #3b82f6;
    box-shadow: 0 0 0 1px #3b82f6;
  }
`;

const Button = styled.button`
  background-color: #0f172a;
  color: white;
  padding: 0.5rem 1rem;
  border: none;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.9rem;
  height: fit-content;
  margin-top: 1.5rem;
  
  &:hover {
    background-color: #1e293b;
  }
  
  &:disabled {
    background-color: #9ca3af;
    cursor: not-allowed;
  }
`;

const QuickFilterButton = styled.button<{ $active?: boolean }>`
  background-color: ${props => props.$active ? '#0f172a' : '#f8fafc'};
  color: ${props => props.$active ? 'white' : '#334155'};
  padding: 0.5rem 1rem;
  border: 1px solid #d1d5db;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.9rem;
  transition: all 0.2s;
  
  &:hover {
    background-color: ${props => props.$active ? '#1e293b' : '#f1f5f9'};
  }
`;

const StatsContainer = styled.div`
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 1rem;
  margin-bottom: 2rem;
`;

const StatCard = styled.div`
  background: white;
  border-radius: 8px;
  padding: 1rem;
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
  text-align: center;
`;

const StatValue = styled.div`
  font-size: 1.5rem;
  font-weight: bold;
  color: #3b82f6;
  margin-bottom: 0.5rem;
`;

const StatLabel = styled.div`
  color: #666;
  font-size: 0.9rem;
`;

const LoadingContainer = styled.div`
  display: flex;
  justify-content: center;
  align-items: center;
  height: 200px;
  font-size: 1.2rem;
  color: #666;
`;

const ErrorContainer = styled.div`
  background: #fee2e2;
  color: #dc2626;
  padding: 1rem;
  border-radius: 8px;
  margin-bottom: 2rem;
  text-align: center;
`;

interface VO2MaxData {
  date: string;
  datetime: string;
  vo2max: number;
  activity_id: string;
  activity_name: string;
  distance?: number;
  duration?: number;
  average_pace?: number;
  average_heart_rate?: number;
}

interface VO2MaxResponse {
  vo2max_history: VO2MaxData[];
  total_records: number;
}

const vo2Def = getMetricDefinition('vo2max');

export default function VO2MaxPage() {
  const { hoverKey, clearHover, onMouseMove } = useChartHover();
  const { period: activeFilter, startDate, endDate, setPeriod, setRange } = useDisplayPeriod({
    vocabulary: 'month',
    defaultPeriod: '12m',
  });
  const vo2Query = useQuery({
    queryKey: analysisKeys.vo2maxHistory(startDate, endDate),
    queryFn: ({ signal }) => analysisApi.getVo2MaxHistory(startDate, endDate, signal) as Promise<VO2MaxResponse>,
    enabled: Boolean(startDate && endDate),
    staleTime: 10 * 60 * 1000,
    placeholderData: keepPreviousData,
  });
  const data = useMemo(() => vo2Query.data?.vo2max_history || [], [vo2Query.data]);
  const loading = vo2Query.isLoading;
  const error = vo2Query.error instanceof Error ? vo2Query.error.message : vo2Query.error ? 'Feil ved henting av VO2Max-data' : null;
  const fetchVO2MaxData = () => {
    void vo2Query.refetch();
  };

  const handleQuickFilter = (_months: number, filterName: string) => {
    setPeriod(filterName);
  };

  const chartData = useMemo(() => {
    return data.map((item, index) => {
      return {
        hoverKey: `${item.date}-${index}`,
        date: format(new Date(item.date), 'dd.MM.yyyy'),
        fullDate: item.date,
        vo2max: item.vo2max,
        activity_name: item.activity_name
      };
    });
  }, [data]);

  const statistics = useMemo(() => {
    if (data.length === 0) return null;
    
    const values = data.map(d => d.vo2max).filter(v => v !== null && v !== undefined);
    if (values.length === 0) return null;
    
    const sorted = [...values].sort((a, b) => a - b);
    const avg = values.reduce((a, b) => a + b, 0) / values.length;
    const min = sorted[0];
    const max = sorted[sorted.length - 1];
    
    // Beregn endring (første vs siste)
    const first = data[0]?.vo2max;
    const last = data[data.length - 1]?.vo2max;
    const change = first && last ? last - first : null;
    const changePercent = first && last ? ((change! / first) * 100) : null;
    
    return {
      total_records: data.length,
      average: avg,
      min,
      max,
      change,
      changePercent
    };
  }, [data]);

  return (
    <PageContainer>
      <Title>VO₂max <InfoTooltip metric="vo2max" /></Title>

      <FilterContainer>
        <FilterGroup>
          <Label>Fra dato:</Label>
          <Input
            type="date"
            value={startDate}
            onChange={(e) => setRange(e.target.value, endDate)}
          />
        </FilterGroup>

        <FilterGroup>
          <Label>Til dato:</Label>
          <Input
            type="date"
            value={endDate}
            onChange={(e) => setRange(startDate, e.target.value)}
          />
        </FilterGroup>

        <Button onClick={fetchVO2MaxData} disabled={loading || !startDate || !endDate}>
          {loading ? 'Laster...' : 'Hent data'}
        </Button>

        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginTop: '1rem', width: '100%' }}>
          <QuickFilterButton
            $active={activeFilter === '3m'}
            onClick={() => handleQuickFilter(3, '3m')}
          >
            3 mnd
          </QuickFilterButton>
          <QuickFilterButton
            $active={activeFilter === '6m'}
            onClick={() => handleQuickFilter(6, '6m')}
          >
            6 mnd
          </QuickFilterButton>
          <QuickFilterButton
            $active={activeFilter === '12m'}
            onClick={() => handleQuickFilter(12, '12m')}
          >
            12 mnd
          </QuickFilterButton>
          <QuickFilterButton
            $active={activeFilter === '24m'}
            onClick={() => handleQuickFilter(24, '24m')}
          >
            24 mnd
          </QuickFilterButton>
          <QuickFilterButton
            $active={activeFilter === 'all'}
            onClick={() => setPeriod('all')}
          >
            All historikk
          </QuickFilterButton>
        </div>
      </FilterContainer>

      {error && (
        <ErrorContainer>
          {error}
        </ErrorContainer>
      )}

      {statistics && (
        <StatsContainer>
          <StatCard>
            <StatValue>{statistics.total_records}</StatValue>
            <StatLabel>Totalt antall målinger</StatLabel>
          </StatCard>
          <StatCard>
            <StatValue>{statistics.average.toFixed(1)}</StatValue>
            <StatLabel>Gjennomsnittlig VO2Max</StatLabel>
          </StatCard>
          <StatCard>
            <StatValue>{statistics.max.toFixed(1)}</StatValue>
            <StatLabel>Høyeste VO2Max</StatLabel>
          </StatCard>
          <StatCard>
            <StatValue>{statistics.min.toFixed(1)}</StatValue>
            <StatLabel>Laveste VO2Max</StatLabel>
          </StatCard>
          {statistics.change !== null && (
            <StatCard>
              <StatValue style={{ color: statistics.change! >= 0 ? '#10b981' : '#ef4444' }}>
                {statistics.change! >= 0 ? '+' : ''}{statistics.change!.toFixed(1)}
                {statistics.changePercent !== null && ` (${statistics.changePercent!.toFixed(1)}%)`}
              </StatValue>
              <StatLabel>Endring (første → siste)</StatLabel>
            </StatCard>
          )}
        </StatsContainer>
      )}

      {loading ? (
        <LoadingContainer>
          Laster VO2Max-data...
        </LoadingContainer>
      ) : data.length > 0 ? (
        <>
          <LegacyChartFrame title="VO₂max over tid">
            <div className="h-[400px]" onMouseLeave={clearHover}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={CHART_MARGIN.legacy} onMouseMove={onMouseMove}>
                <ThemedCartesianGrid />
                <ThemedXAxis
                  dataKey="hoverKey"
                  angle={-45}
                  textAnchor="end"
                  height={80}
                  interval="preserveStartEnd"
                  tickFormatter={(value) => chartData.find((row) => row.hoverKey === value)?.date || String(value)}
                />
                <ThemedYAxis
                  label={axisLabelProps(vo2Def.axisLabel)}
                  domain={['dataMin - 2', 'dataMax + 2']}
                  tickFormatter={(tick) => String(Number(tick).toFixed(1))}
                />
                <ThemedTooltip
                  cursor={{ stroke: '#0f172a', strokeWidth: 1 }}
                  formatter={(value: any) => [
                    formatWithUnit(Number(value), vo2Def.unit, 1),
                    vo2Def.displayName,
                  ]}
                  labelFormatter={(_label, payload) => {
                    const row = payload && payload.length > 0 ? payload[0].payload : null;
                    return row ? `Dato: ${row.date}` : '';
                  }}
                />
                <ThemedLegend />
                <Line
                  type="monotone"
                  dataKey="vo2max"
                  stroke={LEGACY_SERIES_COLORS.vo2}
                  strokeWidth={2}
                  dot={false}
                  name="VO₂max"
                  activeDot={{ r: 4 }}
                />
                <ChartHoverGuide
                  hoverKey={hoverKey}
                  plotLeft={CHART_MARGIN.legacy.left + 48}
                  lines={(() => {
                    const row = chartData.find((item) => item.hoverKey === hoverKey);
                    if (!row) return [];
                    return [
                      { text: row.activity_name ? `${row.date}: ${row.activity_name}` : row.date, color: '#0f172a' },
                      { text: `${vo2Def.displayName}: ${formatWithUnit(Number(row.vo2max), vo2Def.unit, 1)}`, color: LEGACY_SERIES_COLORS.vo2 },
                    ];
                  })()}
                />
              </LineChart>
            </ResponsiveContainer>
            </div>
          </LegacyChartFrame>
        </>
      ) : (
        <ErrorContainer>
          Ingen VO2Max-data funnet for valgt periode.
        </ErrorContainer>
      )}
    </PageContainer>
  );
}

