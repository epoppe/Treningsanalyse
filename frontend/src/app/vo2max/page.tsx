'use client';

import { useEffect, useState, useMemo, useCallback } from 'react';
import styled from 'styled-components';
import { Line, LineChart, ReferenceLine, ResponsiveContainer } from 'recharts';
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
import { useChartYAxis } from '@/components/charts/ChartYAxisControls';
import { numericValues } from '@/lib/chartYAxis';
import { analysisApi } from '../../utils/api';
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

const Title = styled.h1`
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
  const [data, setData] = useState<VO2MaxData[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [startDate, setStartDate] = useState<string>('');
  const [endDate, setEndDate] = useState<string>('');
  const [activeFilter, setActiveFilter] = useState<string>('');

  useEffect(() => {
    // Sett standard tidsperiode (siste 12 måneder)
    const end = new Date();
    const start = subMonths(end, 12);
    setStartDate(format(start, 'yyyy-MM-dd'));
    setEndDate(format(end, 'yyyy-MM-dd'));
    setActiveFilter('12m');
  }, []);

  const fetchVO2MaxData = useCallback(async () => {
    setLoading(true);
    setError(null);
    
    try {
      const response: VO2MaxResponse = await analysisApi.getVo2MaxHistory(startDate, endDate) as VO2MaxResponse;
      setData(response.vo2max_history || []);
    } catch (err: any) {
      setError(err.message || 'Feil ved henting av VO2Max-data');
      console.error('Feil ved henting av VO2Max-data:', err);
    } finally {
      setLoading(false);
    }
  }, [startDate, endDate]);

  useEffect(() => {
    if (startDate && endDate) {
      fetchVO2MaxData();
    }
  }, [startDate, endDate, fetchVO2MaxData]);

  const handleQuickFilter = (months: number, filterName: string) => {
    const end = new Date();
    const start = subMonths(end, months);
    setStartDate(format(start, 'yyyy-MM-dd'));
    setEndDate(format(end, 'yyyy-MM-dd'));
    setActiveFilter(filterName);
  };

  const chartData = useMemo(() => {
    return data.map((item) => {
      return {
        date: format(new Date(item.date), 'dd.MM.yyyy'),
        fullDate: item.date,
        vo2max: item.vo2max,
        activity_name: item.activity_name
      };
    });
  }, [data]);

  const yAxis = useChartYAxis(numericValues(chartData, ['vo2max']));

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
      <Title>VO₂max</Title>

      <FilterContainer>
        <FilterGroup>
          <Label>Fra dato:</Label>
          <Input
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
          />
        </FilterGroup>

        <FilterGroup>
          <Label>Til dato:</Label>
          <Input
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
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
            onClick={() => {
              setStartDate('2020-01-01');
              setEndDate(format(new Date(), 'yyyy-MM-dd'));
              setActiveFilter('all');
            }}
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
          <LegacyChartFrame title="VO₂max over tid" controls={yAxis.controls}>
            <div className="h-[400px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={CHART_MARGIN.legacy}>
                <ThemedCartesianGrid />
                <ThemedXAxis
                  dataKey="date"
                  angle={-45}
                  textAnchor="end"
                  height={80}
                  interval="preserveStartEnd"
                />
                <ThemedYAxis
                  label={axisLabelProps(vo2Def.axisLabel)}
                  domain={yAxis.domain}
                  allowDataOverflow={yAxis.allowDataOverflow}
                  tickFormatter={(tick) => String(Number(tick).toFixed(1))}
                />
                <ThemedTooltip
                  formatter={(value: any) => [
                    formatWithUnit(Number(value), vo2Def.unit, 1),
                    vo2Def.displayName,
                  ]}
                  labelFormatter={(label) => `Dato: ${label}`}
                />
                <ThemedLegend />
                <Line
                  type="monotone"
                  dataKey="vo2max"
                  stroke={LEGACY_SERIES_COLORS.vo2}
                  strokeWidth={2}
                  dot={false}
                  name="VO₂max"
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

