'use client';

import { useEffect, useMemo, useCallback } from 'react';
import { useSelector, useDispatch } from 'react-redux';
import styled from 'styled-components';
import { fetchActivitiesByDateRange, selectAllActivities, selectActivitiesStatus } from '@/store/slices/activitiesSlice';
import { AppDispatch, RootState } from '@/store';
import RunningEconomyTable from '@/components/RunningEconomyTable';
import { LegacyChartToggle } from '@/components/charts/ChartShell';
import { useSyncListener } from '@/hooks/useSyncListener';
import { useUrlState } from '@/hooks/useUrlState';
import { translatePeriod } from '@/lib/displayPeriod';

import RunningEconomyChart from '@/components/RunningEconomyChart';
import PowerPerHeartRateChart from '@/components/PowerPerHeartRateChart';
import CadenceChart from '@/components/CadenceChart';
import StrideLengthChart from '@/components/StrideLengthChart';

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
  margin-bottom: 0.25rem;
  font-size: 1.5rem;
  font-weight: 600;
`;

const ButtonContainer = styled.div`
  margin-bottom: 0.5rem;
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  padding: 1rem 1.25rem;
  background: white;
  border: 1px solid #e2e8f0;
  border-radius: 0.75rem;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
`;

const TIME_FILTERS: Array<{ id: string; label: string }> = [
  { id: '3m', label: 'Siste 3 mnd' },
  { id: '6m', label: 'Siste 6 mnd' },
  { id: 'ytd', label: 'År til dato' },
  { id: '12m', label: 'Siste 12 mnd' },
  { id: '24m', label: 'Siste 24 mnd' },
  { id: 'year', label: 'Kalenderår' },
  { id: 'custom', label: 'Egendefinert' },
  { id: 'all', label: 'All historikk' },
];

export default function RunningEconomyPage() {
  const dispatch = useDispatch<AppDispatch>();
  const activities = useSelector(selectAllActivities);
  const status = useSelector(selectActivitiesStatus);
  const { get, pushParams, replaceParams } = useUrlState();
  const from = get('from');
  const to = get('to');
  const translated = translatePeriod(get('period'), 'month');
  const timeFilter = from && to ? 'custom' : (translated === '12m' || !translated ? (get('period') || '12m') : translated);
  const customFrom = from || '';
  const customTo = to || '';
  const setTimeFilter = (value: string) => {
    if (value === 'custom') replaceParams({ period: null });
    else pushParams({ period: value === 'year' ? 'ytd' : value, from: null, to: null });
  };
  const setCustomFrom = (value: string) => replaceParams({ from: value, to: customTo || value, period: null });
  const setCustomTo = (value: string) => replaceParams({ from: customFrom || value, to: value, period: null });

  // Callback for å oppdatere data når synkronisering er fullført
  const handleSyncComplete = useCallback(() => {
    const end = new Date();
    const start = new Date();
    start.setFullYear(end.getFullYear() - 1);
    dispatch(fetchActivitiesByDateRange({
      startDate: timeFilter === 'all' ? '2010-01-01' : start.toISOString().split('T')[0],
      endDate: end.toISOString().split('T')[0],
      forceRefresh: true,
    }));
  }, [dispatch, timeFilter]);

  useSyncListener(handleSyncComplete);

  useEffect(() => {
    const end = new Date();
    const start = new Date();
    if (timeFilter === '3m') start.setMonth(end.getMonth() - 3);
    else if (timeFilter === '6m') start.setMonth(end.getMonth() - 6);
    else if (timeFilter === '24m' || timeFilter === '3y') start.setFullYear(end.getFullYear() - (timeFilter === '24m' ? 2 : 3));
    else if (timeFilter === 'ytd' || timeFilter === 'year') start.setMonth(0, 1);
    else if (timeFilter === 'all') start.setFullYear(2010, 0, 1);
    else if (timeFilter === 'custom' && customFrom && customTo) {
      dispatch(fetchActivitiesByDateRange({
        startDate: customFrom,
        endDate: customTo,
        forceRefresh: false,
      }));
      return;
    } else start.setFullYear(end.getFullYear() - 1);

    dispatch(fetchActivitiesByDateRange({
      startDate: start.toISOString().split('T')[0],
      endDate: end.toISOString().split('T')[0],
      forceRefresh: false,
    }));
  }, [dispatch, timeFilter, customFrom, customTo]);

  const filteredActivities = useMemo(() => {
    const now = new Date();
    let startDate = new Date();

    switch (timeFilter) {
      case '3m':
        startDate.setMonth(now.getMonth() - 3);
        break;
      case '6m':
        startDate.setMonth(now.getMonth() - 6);
        break;
      case 'ytd':
        startDate = new Date(now.getFullYear(), 0, 1);
        break;
      case '12m':
        startDate.setFullYear(now.getFullYear() - 1);
        break;
      case '24m':
        startDate.setFullYear(now.getFullYear() - 2);
        break;
      case '3y':
        startDate.setFullYear(now.getFullYear() - 3);
        break;
      case 'year':
        startDate = new Date(now.getFullYear(), 0, 1);
        break;
      case 'custom':
        startDate = customFrom ? new Date(customFrom) : startDate;
        break;
      case 'all':
        startDate = new Date(0); // Epoch
        break;
      default:
        startDate.setFullYear(now.getFullYear() - 1);
    }
    
    return activities.filter(a => new Date(a.startTimeLocal) >= startDate && a.activityType?.typeKey?.includes('running'));
  }, [activities, timeFilter, customFrom]);

  if (status === 'loading') {
    return <PageContainer>Laster inn data...</PageContainer>;
  }

  if (status === 'failed') {
    return <PageContainer>Klarte ikke hente data.</PageContainer>;
  }

  const runningActivities = filteredActivities.filter(
          a => a.activityType?.typeKey && a.activityType.typeKey.includes('running') && !a.activityType.typeKey.includes('treadmill')
  );

  return (
    <PageContainer>
      <Title>Løpsøkonomi</Title>
      
      <ButtonContainer>
        {TIME_FILTERS.map((filter) => (
          <LegacyChartToggle
            key={filter.id}
            active={timeFilter === filter.id}
            onClick={() => setTimeFilter(filter.id)}
          >
            {filter.label}
          </LegacyChartToggle>
        ))}
        {timeFilter === 'custom' ? (
          <>
            <input type="date" value={customFrom} onChange={(event) => setCustomFrom(event.target.value)} aria-label="Fra dato" />
            <input type="date" value={customTo} onChange={(event) => setCustomTo(event.target.value)} aria-label="Til dato" />
          </>
        ) : null}
      </ButtonContainer>

      {runningActivities.length === 0 ? (
        <p>Ingen løpedata tilgjengelig for valgt periode.</p>
      ) : (
        <>
          <RunningEconomyChart
            activities={runningActivities}
            title="Løpsøkonomi"
            timeFilter={timeFilter}
          />
          <RunningEconomyChart
            activities={runningActivities}
            title="Løpsøkonomi justert for stigning og temperatur"
            timeFilter={timeFilter}
            adjustment="grade-temperature"
          />
          <PowerPerHeartRateChart
            activities={runningActivities}
            title="Kraft per hjertefrekvens"
            timeFilter={timeFilter}
          />
          <CadenceChart
            activities={runningActivities}
            title="Løpskadens"
            timeFilter={timeFilter}
          />
          <StrideLengthChart
            activities={runningActivities}
            title="Skrittlengde"
            timeFilter={timeFilter}
          />
          <RunningEconomyTable activities={runningActivities} />
        </>
      )}
    </PageContainer>
  );
} 