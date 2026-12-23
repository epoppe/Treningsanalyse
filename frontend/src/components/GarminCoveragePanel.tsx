'use client';

import { useEffect, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import styled from 'styled-components';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { garminCoverageKeys, useGarminCoverage } from '@/hooks/useGarminCoverage';
import { api } from '@/utils/api';
import { sourceStatusLabel, sourceStatusTone, sourceStatusExplanationId } from '@/utils/sourceStatus';

const DAILY_KEYS = [
  'stress_detail',
  'heart_rate_day',
  'hrv_night',
  'steps',
  'sleep_timeline',
  'intensity_minutes',
  'respiration_day',
  'spo2_day',
] as const;

const DAILY_ROW_TO_METRIC: Record<string, string> = {
  steps_interval: 'steps',
};

const DAILY_TOOLTIP: Record<string, string> = {
  stress_detail: 'stress_detail',
  heart_rate_day: 'heart_rate_day',
  hrv_night: 'hrv_night',
  steps_interval: 'steps',
  sleep_timeline: 'sleep_timeline',
  intensity_minutes: 'intensity_minutes',
  respiration_day: 'respiration_day',
  spo2_day: 'spo2_day',
};

const ACTIVITY_KEYS = [
  'aerobic_te',
  'anaerobic_te',
  'garmin_training_load',
  'explicit_epoc',
] as const;

const ACTIVITY_TOOLTIP: Record<string, string> = {
  aerobic_te: 'aerobic_training_effect',
  anaerobic_te: 'anaerobic_training_effect',
  garmin_training_load: 'garmin_training_load',
  explicit_epoc: 'explicit_epoc',
  legacy_epoc: 'legacy_epoc',
};

type DailyRow = {
  key: string;
  label: string;
  first_date: string | null;
  last_date: string | null;
  days_with_data: number;
  days_partial: number;
  days_without_data: number;
  day_coverage_pct: number;
  missing_count: number;
  source_status: string;
};

type ActivityRow = {
  key: string;
  label: string;
  present_count: number;
  missing_count: number;
  coverage_pct: number;
  source_status: string;
  zero_count: number;
};

type CoverageReport = {
  daily: DailyRow[];
  activity: ActivityRow[];
  training_effect?: {
    epoc_status?: {
      reason?: string;
      garmin_training_load_available_without_epoc?: number;
      legacy_epoc_unknown_origin?: number;
    };
  };
};

const Wrap = styled.section`
  background: white;
  border-radius: 0.75rem;
  padding: 1.5rem;
  border: 1px solid #e2e8f0;
`;

const Title = styled.h2`
  margin: 0 0 1rem;
  font-size: 1.1rem;
`;

const TableWrap = styled.div`
  width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
`;

const Table = styled.table`
  width: 100%;
  min-width: 36rem;
  border-collapse: collapse;
  font-size: 0.9rem;
  margin-bottom: 1rem;

  th, td {
    text-align: left;
    padding: 0.4rem 0.5rem;
    border-bottom: 1px solid #e2e8f0;
    white-space: nowrap;
  }
`;

const Controls = styled.div`
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  margin: 0.75rem 0;
  align-items: center;
`;

const Button = styled.button`
  border: 1px solid #cbd5e1;
  background: #0f172a;
  color: white;
  border-radius: 6px;
  padding: 0.45rem 0.8rem;
  min-height: 2.5rem;
  cursor: pointer;
`;

const SecondaryButton = styled(Button)`
  background: white;
  color: #0f172a;
`;

const Hint = styled.p`
  color: #475569;
  font-size: 0.9rem;
  line-height: 1.45;
`;

const StatusPill = styled.span<{ $tone: 'ok' | 'partial' | 'unknown' | 'error' }>`
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
  border-radius: 999px;
  padding: 0.1rem 0.45rem;
  font-size: 0.8rem;
  background: ${(p) => {
    if (p.$tone === 'ok') return '#ecfdf5';
    if (p.$tone === 'partial') return '#fffbeb';
    if (p.$tone === 'error') return '#fef2f2';
    return '#f1f5f9';
  }};
  color: ${(p) => {
    if (p.$tone === 'ok') return '#065f46';
    if (p.$tone === 'partial') return '#92400e';
    if (p.$tone === 'error') return '#991b1b';
    return '#334155';
  }};
`;

const HeaderLabel = styled.span`
  display: inline-flex;
  align-items: center;
  gap: 0.15rem;
`;

function formatPct(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '—';
  return `${value.toLocaleString('nb-NO')} %`;
}

function formatCount(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '—';
  return value.toLocaleString('nb-NO');
}

function formatUpdatedAt(timestamp?: number): string {
  if (!timestamp) return 'Ikke oppdatert ennå';
  return new Date(timestamp).toLocaleString('nb-NO');
}

export default function GarminCoveragePanel({
  onStartJob,
}: {
  onStartJob: (starter: () => Promise<any>) => void;
}) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<string[]>([...DAILY_KEYS, ...ACTIVITY_KEYS]);
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [fullHistory, setFullHistory] = useState(false);
  const [missingOnly, setMissingOnly] = useState(true);
  const [localFirst, setLocalFirst] = useState(true);
  const [localOnly, setLocalOnly] = useState(false);
  const [estimate, setEstimate] = useState<number | null>(null);
  const [message, setMessage] = useState('');
  const coverage = useGarminCoverage(open);
  const report = (coverage.data || null) as CoverageReport | null;

  useEffect(() => {
    const onSyncCompleted = () => {
      queryClient.invalidateQueries({
        queryKey: garminCoverageKeys.all,
        refetchType: open ? 'active' : 'none',
      });
    };
    window.addEventListener('syncCompleted', onSyncCompleted);
    return () => window.removeEventListener('syncCompleted', onSyncCompleted);
  }, [open, queryClient]);

  const payload = useMemo(() => ({
    metric_types: selected,
    start_date: startDate || undefined,
    end_date: endDate || undefined,
    full_history: fullHistory,
    missing_only: missingOnly,
    complete_existing: !missingOnly,
    local_only: localOnly,
  }), [selected, startDate, endDate, fullHistory, missingOnly, localOnly]);

  const toggle = (key: string) => {
    setSelected((current) => (
      current.includes(key) ? current.filter((item) => item !== key) : [...current, key]
    ));
  };

  const refreshEstimate = async () => {
    const data = await api.estimateGarminHistoryBackfill(payload) as { estimated_garmin_calls: number };
    setEstimate(data.estimated_garmin_calls);
  };

  const startDownload = async (resume: boolean) => {
    if (localFirst || localOnly) {
      await api.recoverGarminLocalSources();
      await queryClient.invalidateQueries({
        queryKey: garminCoverageKeys.all,
        refetchType: open ? 'active' : 'none',
      });
    }
    if (localOnly) {
      setMessage('Lokal etterfylling er ferdig. Ingen Garmin-kall ble brukt.');
      return;
    }
    await refreshEstimate();
    onStartJob(() => api.startGarminHistoryBackfill({ ...payload, resume }));
  };

  return (
    <Wrap>
      <Title>Garmin-data og historisk dekning</Title>
      <Hint>
        Rapporten lages lokalt uten Garmin-kall. Manglende verdier skilles fra data Garmin ikke ser ut til å levere.
        Historisk nedlasting starter bare når du ber om det. Ordinær synkronisering krever ikke denne rapporten.
      </Hint>
      <Controls>
        <Button type="button" onClick={() => setOpen((current) => !current)}>
          {open ? 'Skjul datadekning' : 'Vis datadekning'}
        </Button>
        {open ? (
          <SecondaryButton
            type="button"
            onClick={() => coverage.refetch()}
            disabled={coverage.isFetching}
          >
            Oppdater datadekning
          </SecondaryButton>
        ) : null}
      </Controls>

      {open ? (
        <>
          {coverage.isLoading ? (
            <Hint role="status">Henter datadekning…</Hint>
          ) : null}
          {coverage.isFetching && !coverage.isLoading ? (
            <Hint role="status">Oppdaterer datadekning i bakgrunnen…</Hint>
          ) : null}
          {coverage.isError ? (
            <div role="alert">
              <Hint>Kunne ikke hente datadekningen akkurat nå.</Hint>
              <SecondaryButton type="button" onClick={() => coverage.refetch()}>
                Prøv igjen
              </SecondaryButton>
            </div>
          ) : null}
          {report && !coverage.isError ? (
            <>
              <Hint>Sist oppdatert: {formatUpdatedAt(coverage.dataUpdatedAt)}</Hint>

              <h3>Daglige helse- og aktivitetsdata</h3>
              <TableWrap>
                <Table>
                  <thead>
                    <tr>
                      <th>Datatype</th>
                      <th>
                        <HeaderLabel>
                          Dekning
                          <InfoTooltip metric="coverage_day" />
                        </HeaderLabel>
                      </th>
                      <th>
                        <HeaderLabel>
                          Mangler
                          <InfoTooltip metric="coverage_missing" />
                        </HeaderLabel>
                      </th>
                      <th>
                        <HeaderLabel>
                          Første
                          <InfoTooltip metric="coverage_first_last" />
                        </HeaderLabel>
                      </th>
                      <th>
                        <HeaderLabel>
                          Siste
                          <InfoTooltip metric="coverage_first_last" />
                        </HeaderLabel>
                      </th>
                      <th>
                        <HeaderLabel>
                          Kilde
                          <InfoTooltip metric="coverage_source_status" />
                        </HeaderLabel>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {(report.daily || []).map((row) => (
                      <tr key={row.key}>
                        <td>
                          <label>
                            <input
                              type="checkbox"
                              checked={selected.includes(DAILY_ROW_TO_METRIC[row.key] || row.key)}
                              onChange={() => toggle(DAILY_ROW_TO_METRIC[row.key] || row.key)}
                            />
                            {' '}
                            {row.label}
                            {DAILY_TOOLTIP[row.key] ? <InfoTooltip metric={DAILY_TOOLTIP[row.key]} /> : null}
                          </label>
                        </td>
                        <td>{formatPct(row.day_coverage_pct)}</td>
                        <td>{formatCount(row.missing_count)}</td>
                        <td>{row.first_date || '—'}</td>
                        <td>{row.last_date || '—'}</td>
                        <td>
                          <StatusPill $tone={sourceStatusTone(row.source_status)}>
                            {sourceStatusLabel(row.source_status)}
                            <InfoTooltip metric={sourceStatusExplanationId(row.source_status)} />
                          </StatusPill>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </TableWrap>

              <h3>Aktivitetsdata</h3>
              <TableWrap>
                <Table>
                  <thead>
                    <tr>
                      <th>Datatype</th>
                      <th>
                        <HeaderLabel>
                          Dekning
                          <InfoTooltip metric="coverage_day" />
                        </HeaderLabel>
                      </th>
                      <th>
                        <HeaderLabel>
                          Mangler
                          <InfoTooltip metric="coverage_missing" />
                        </HeaderLabel>
                      </th>
                      <th>
                        <HeaderLabel>
                          Gyldig 0
                          <InfoTooltip metric="coverage_valid_zero" />
                        </HeaderLabel>
                      </th>
                      <th>
                        <HeaderLabel>
                          Kilde
                          <InfoTooltip metric="coverage_source_status" />
                        </HeaderLabel>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {(report.activity || []).map((row) => (
                      <tr key={row.key}>
                        <td>
                          {row.key === 'legacy_epoc' ? (
                            <span>
                              {row.label}
                              <InfoTooltip metric="legacy_epoc" />
                            </span>
                          ) : (
                            <label>
                              <input
                                type="checkbox"
                                checked={selected.includes(row.key)}
                                onChange={() => toggle(row.key)}
                              />
                              {' '}
                              {row.label}
                              {ACTIVITY_TOOLTIP[row.key] ? <InfoTooltip metric={ACTIVITY_TOOLTIP[row.key]} /> : null}
                            </label>
                          )}
                        </td>
                        <td>{formatPct(row.coverage_pct)}</td>
                        <td>{formatCount(row.missing_count)}</td>
                        <td>{formatCount(row.zero_count)}</td>
                        <td>
                          <StatusPill $tone={sourceStatusTone(row.source_status)}>
                            {sourceStatusLabel(row.source_status)}
                            <InfoTooltip metric={sourceStatusExplanationId(row.source_status)} />
                          </StatusPill>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </TableWrap>
              {report.training_effect?.epoc_status?.reason && (
                <Hint>
                  {report.training_effect.epoc_status.reason}
                  {' '}
                  Garmin Training Load uten EPOC: {formatCount(report.training_effect.epoc_status.garmin_training_load_available_without_epoc)}.
                  Legacy EPOC med ukjent kilde: {formatCount(report.training_effect.epoc_status.legacy_epoc_unknown_origin)}.
                </Hint>
              )}
            </>
          ) : null}

          {!coverage.isLoading && !coverage.isError && report && !(report.daily || []).length && !(report.activity || []).length ? (
            <Hint>Ingen registrerte data i dekningsrapporten.</Hint>
          ) : null}

          <Controls>
            <label>
              Fra dato
              <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            </label>
            <label>
              Til dato
              <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
            </label>
            <label>
              <input type="checkbox" checked={fullHistory} onChange={(e) => setFullHistory(e.target.checked)} />
              {' '}Hele historikken
            </label>
            <label>
              <input type="checkbox" checked={missingOnly} onChange={(e) => setMissingOnly(e.target.checked)} />
              {' '}Kun manglende verdier
            </label>
            <label>
              <input type="checkbox" checked={localFirst} onChange={(e) => setLocalFirst(e.target.checked)} />
              {' '}Undersøk lokale data først
            </label>
            <label>
              <input type="checkbox" checked={localOnly} onChange={(e) => setLocalOnly(e.target.checked)} />
              {' '}Kun lokale datakilder
            </label>
          </Controls>
          {estimate != null && (
            <Hint>Estimert antall Garmin-kall før nedlasting: {estimate}.</Hint>
          )}
          {message && <Hint>{message}</Hint>}
          <Controls>
            <Button type="button" onClick={() => startDownload(false)}>Start nedlasting</Button>
            <Button type="button" onClick={() => startDownload(true)}>Fortsett nedlasting</Button>
            <Button
              type="button"
              onClick={async () => {
                await api.stopGarminHistoryBackfill();
                setMessage('Stopp er forespurt. Jobben avsluttes etter gjeldende dag eller aktivitet.');
              }}
            >
              Stopp nedlasting
            </Button>
            <Button type="button" onClick={refreshEstimate}>Estimer Garmin-kall</Button>
          </Controls>
        </>
      ) : null}
    </Wrap>
  );
}
