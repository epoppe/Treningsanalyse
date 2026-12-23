'use client';

import React, { useState, useEffect } from 'react';
import styled from 'styled-components';
import { useAppDispatch, useAppSelector } from '@/store/hooks';
import { fetchActivities } from '@/store/slices/activitiesSlice';
import { api } from '@/utils/api';
import { jobTypeLabel, syncStatusLabel } from '@/utils/syncJobLabels';
import type { SyncJobStatusResponse } from '@/types/syncJob';

const SYNC_POLL_MS = 2000;

const SyncPanelContainer = styled.div`
  background-color: #333;
  padding: 10px;
  border-radius: 8px;
  color: white;
  margin-bottom: 5px;
`;

const InputGroup = styled.div`
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 5px;
  flex-wrap: wrap;
`;

const Label = styled.label`
  min-width: 70px;
`;

const Input = styled.input`
  padding: 6px 10px;
  border-radius: 4px;
  border: 1px solid #555;
  background-color: #444;
  color: white;
  font-size: 11px;
  min-width: 120px;
`;

const SyncButton = styled.button`
  background-color: #6c757d;
  color: white;
  border: none;
  padding: 6px 10px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 11px;
  white-space: nowrap;

  &:hover {
    background-color: #5a6268;
  }

  &:disabled {
    background-color: #555;
    cursor: not-allowed;
  }
`;

const SyncButton30Days = styled.button`
  background-color: #6c757d;
  color: white;
  border: none;
  padding: 6px 10px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 11px;
  white-space: nowrap;

  &:hover {
    background-color: #5a6268;
  }

  &:disabled {
    background-color: #555;
    cursor: not-allowed;
  }
`;

const TimeFilterButton = styled.button<{ $active: boolean }>`
  background-color: ${props => props.$active ? '#007bff' : '#007bff'};
  color: white;
  border: none;
  padding: 8px 12px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 11px;
  margin-left: 10px;

  &:hover {
    background-color: ${props => props.$active ? '#0056b3' : '#0056b3'};
  }

  &:disabled {
    background-color: #555;
    cursor: not-allowed;
  }
`;

const RefreshActivitiesButton = styled.button`
  background-color: #007bff;
  color: white;
  border: none;
  padding: 8px 12px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 11px;
  margin-left: 10px;

  &:hover {
    background-color: #0056b3;
  }

  &:disabled {
    background-color: #555;
    cursor: not-allowed;
  }
`;

const StatusMessage = styled.p`
  margin-top: 15px;
  color: #aaa;
`;

interface DataSyncPanelProps {
  onTimeFilterChange?: (filter: 'all' | '12months' | '3months') => void;
  currentTimeFilter?: 'all' | '12months' | '3months';
  onRefreshActivities?: () => void;
  isRefreshing?: boolean;
  activityCount?: string; // Ny prop for aktivitets-telleren
}

const DataSyncPanel: React.FC<DataSyncPanelProps> = ({ 
  onTimeFilterChange, 
  currentTimeFilter = 'all',
  onRefreshActivities,
  isRefreshing = false,
  activityCount
}) => {
  const dispatch = useAppDispatch();
  const [statusMessage, setStatusMessage] = useState<string>('');
  const [jobId, setJobId] = useState<string | null>(null);

  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [stressCoverage, setStressCoverage] = useState<{
    days_with_stress_summary: number;
    days_with_detailed_stress: number;
    days_missing_detailed_stress: number;
    detailed_day_coverage_pct: number;
  } | null>(null);
  const [stressBackfill, setStressBackfill] = useState<{
    start_date?: string;
    end_date?: string;
    examined_days?: number;
    updated_days?: number;
    unavailable_days?: number;
    error_days?: number;
    remaining_days?: number;
  } | null>(null);

  const loadStressCoverage = async () => {
    try {
      const coverage = await api.getStressDetailCoverage() as {
        days_with_stress_summary: number;
        days_with_detailed_stress: number;
        days_missing_detailed_stress: number;
        detailed_day_coverage_pct: number;
      };
      setStressCoverage(coverage);
    } catch {
      setStressCoverage(null);
    }
  };

  useEffect(() => {
    loadStressCoverage();
  }, []);

  useEffect(() => {
    if (!jobId) return;

    const interval = setInterval(async () => {
      try {
        const statusData: SyncJobStatusResponse = await api.getSyncStatus(jobId);
        const summaryParts = [
          statusData.job_type ? jobTypeLabel(statusData.job_type) : null,
          syncStatusLabel(statusData.status, statusData.result?.sync_status),
          typeof statusData.message === 'string' && statusData.message ? statusData.message : null,
        ].filter(Boolean);
        setStatusMessage(summaryParts.length ? summaryParts.join(' · ') : `Status: ${syncStatusLabel(statusData.status)}`);

        if (statusData.job_type === 'stress_detail_backfill' && statusData.result) {
          setStressBackfill(statusData.result as typeof stressBackfill);
        }

        if (statusData.status === 'completed' || statusData.status === 'failed') {
          clearInterval(interval);
          setJobId(null);
          if (statusData.job_type === 'stress_detail_backfill') {
            loadStressCoverage();
          }
          if (statusData.status === 'completed') {
            // Vis metrics-beregning hvis tilgjengelig
            let message = 'Synkronisering fullført! Henter nye data...';
            if (statusData.result?.summary?.metrics_calculated) {
              const metrics = statusData.result.summary.metrics_calculated;
              const fromSync = metrics.from_sync || {};
              const fromFitData = metrics.from_fit_data || {};
              
              const totalNegativeSplit = (fromSync.negative_split || 0) + (fromFitData.negative_split || 0);
              const totalDecoupling = (fromSync.decoupling || 0) + (fromFitData.decoupling || 0);
              const totalHrv = (fromSync.hrv_available || 0) + (fromFitData.hrv_available || 0);
              
              if (totalNegativeSplit > 0 || totalDecoupling > 0 || totalHrv > 0) {
                message += ` Metrics beregnet: Negativ split=${totalNegativeSplit}, Decoupling=${totalDecoupling}, HRV=${totalHrv}`;
              }
            }
            
            // Vis HRV-synkroniseringsstatus hvis tilgjengelig
            if (statusData.result?.summary?.hrv_synced !== undefined) {
              const hrvStatus = statusData.result.summary.hrv_synced ? 'HRV synkronisert' : 'HRV ikke synkronisert';
              message += ` | ${hrvStatus}`;
            }
            
            // Vis Aerob/Anaerob effekt synkroniseringsstatus hvis tilgjengelig
            if (statusData.result?.summary?.te_synced !== undefined) {
              const teStatus = statusData.result.summary.te_synced ? 'Aerob/Anaerob effekt synkronisert' : 'Aerob/Anaerob effekt sjekket (ingen oppdateringer nødvendig)';
              message += ` | ${teStatus}`;
            }
            
            // Vis sammendrag oppdateringsstatus hvis tilgjengelig
            if (statusData.result?.summary?.summaries_updated !== undefined) {
              const summaryStatus = statusData.result.summary.summaries_updated ? 'Sammendrag oppdatert' : 'Sammendrag ikke oppdatert';
              message += ` | ${summaryStatus}`;
            }
            
            // Vis detaljert sammendrag informasjon hvis tilgjengelig
            if (statusData.result?.summary_result?.message) {
              const summaryMessage = statusData.result.summary_result.message;
              if (summaryMessage.includes('månedlige sammendrag')) {
                message += ` | ${summaryMessage}`;
              }
            }
            setStatusMessage(statusData.result?.message || message);
            // Hent nye aktiviteter og trigger oppdatering av statistikk
            dispatch(fetchActivities({}));
            setTimeout(() => setStatusMessage(''), 8000); // Fjerner melding etter 8 sek
          } else {
            if (statusData.result?.synced_activity_ids?.length) dispatch(fetchActivities({}));
            setStatusMessage(statusData.error || 'Synkroniseringen ble avbrutt. Prøv igjen.');
          }
        }
      } catch (error) {
        clearInterval(interval);
        setJobId(null);
        setStatusMessage('Kunne ikke hente synkroniseringsstatus.');
      }
    }, SYNC_POLL_MS);

    return () => clearInterval(interval);
  }, [jobId, dispatch]);

  const handleSync = async () => {
    if (!startDate || !endDate) {
      alert('Vennligst velg både start- og sluttdato.');
      return;
    }
    try {
      setStatusMessage('Starter synkronisering...');
      const response = await api.syncActivitiesForPeriod(startDate, endDate) as any;
      setJobId(response.job_id);
    } catch (err: any) {
      console.error('Synkroniseringsfeil:', err);
      setStatusMessage('Kunne ikke starte synkronisering.');
    }
  };

  const handleSync30Days = async () => {
    try {
      setStatusMessage('Starter synkronisering for siste 30 dager...');
      const end = new Date();
      const start = new Date();
      start.setDate(end.getDate() - 30);
      const startStr = start.toISOString().split('T')[0];
      const endStr = end.toISOString().split('T')[0];
      const response = await api.syncActivitiesForPeriod(startStr, endStr) as any;
      setJobId(response.job_id);
    } catch (err: any) {
      console.error('Feil ved synkronisering av siste 30 dager:', err);
      setStatusMessage('Kunne ikke starte synkronisering for 30 dager.');
    }
  };
  
  const handleStressDetailBackfill = async () => {
    try {
      setStatusMessage('Starter henting av manglende stressdetaljer...');
      const response = await api.backfillStressDetails(startDate || undefined, endDate || undefined) as { job_id: string };
      setJobId(response.job_id);
    } catch (err: any) {
      console.error('Feil ved etterfylling av stressdetaljer:', err);
      setStatusMessage('Kunne ikke starte henting av stressdetaljer.');
    }
  };

  const formatCount = (value: number) => value.toLocaleString('nb-NO');

  const isLoading = !!jobId;

  return (
    <SyncPanelContainer>
      <InputGroup>
        <Label>Fra dato:</Label>
        <Input type="date" value={startDate} onChange={e => setStartDate(e.target.value)} disabled={isLoading} />
        <Label>Til dato:</Label>
        <Input type="date" value={endDate} onChange={e => setEndDate(e.target.value)} disabled={isLoading} />
        
        <SyncButton onClick={handleSync} disabled={isLoading || !startDate || !endDate}>
          {isLoading ? 'Opptatt...' : 'Synk valgt periode'}
        </SyncButton>
        
        <SyncButton30Days onClick={handleSync30Days} disabled={isLoading}>
          {isLoading ? 'Opptatt...' : 'Synk siste 30 dager'}
        </SyncButton30Days>
        
        {onTimeFilterChange && (
          <>
            <TimeFilterButton 
              $active={currentTimeFilter === '12months'}
              onClick={() => onTimeFilterChange('12months')}
              disabled={isLoading}
            >
              Se 12m
            </TimeFilterButton>
            <TimeFilterButton 
              $active={currentTimeFilter === '3months'}
              onClick={() => onTimeFilterChange('3months')}
              disabled={isLoading}
            >
              Se 3m
            </TimeFilterButton>
          </>
        )}
        
        {onRefreshActivities && (
          <RefreshActivitiesButton 
            onClick={onRefreshActivities}
            disabled={isLoading || isRefreshing}
          >
            {isRefreshing ? 'Laster...' : 'Se alle'}
          </RefreshActivitiesButton>
        )}
        
        {activityCount && (
          <div style={{ 
            marginLeft: 'auto', 
            color: '#aaa', 
            fontSize: '11px', 
            whiteSpace: 'nowrap',
            alignSelf: 'center'
          }}>
            {activityCount}
          </div>
        )}
      </InputGroup>
      
      {statusMessage && <StatusMessage>{statusMessage}</StatusMessage>}

      <div style={{ marginTop: 12, fontSize: 11, color: '#ddd' }}>
        <div style={{ fontWeight: 600, marginBottom: 6 }}>Detaljerte stressdata</div>
        {stressCoverage ? (
          <>
            <div>Dager med stressdata: {formatCount(stressCoverage.days_with_stress_summary)}</div>
            <div>Dager med detaljdata: {formatCount(stressCoverage.days_with_detailed_stress)}</div>
            <div>Dager uten detaljdata: {formatCount(stressCoverage.days_missing_detailed_stress)}</div>
            <div>Dekning på dagsnivå: {stressCoverage.detailed_day_coverage_pct.toLocaleString('nb-NO')} %</div>
          </>
        ) : (
          <div>Ingen detaljert stressdekning tilgjengelig ennå.</div>
        )}
        <div style={{ marginTop: 8 }}>
          <SyncButton onClick={handleStressDetailBackfill} disabled={isLoading}>
            {isLoading ? 'Opptatt...' : 'Hent manglende stressdetaljer'}
          </SyncButton>
        </div>
        {stressBackfill && (
          <div style={{ marginTop: 8 }}>
            <div>Valgt datoperiode: {stressBackfill.start_date || 'start'} – {stressBackfill.end_date || 'slutt'}</div>
            <div>Undersøkte dager: {formatCount(stressBackfill.examined_days || 0)}</div>
            <div>Oppdaterte dager: {formatCount(stressBackfill.updated_days || 0)}</div>
            <div>Dager uten tilgjengelige data: {formatCount(stressBackfill.unavailable_days || 0)}</div>
            <div>Feil: {formatCount(stressBackfill.error_days || 0)}</div>
            <div>Gjenstående dager: {formatCount(stressBackfill.remaining_days || 0)}</div>
          </div>
        )}
      </div>
    </SyncPanelContainer>
  );
};

export default DataSyncPanel; 