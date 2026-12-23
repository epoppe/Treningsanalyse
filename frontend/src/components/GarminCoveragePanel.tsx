'use client';

import { useEffect, useMemo, useState } from 'react';
import styled from 'styled-components';
import { api } from '@/utils/api';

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

const ACTIVITY_KEYS = [
  'aerobic_te',
  'anaerobic_te',
  'garmin_training_load',
  'explicit_epoc',
] as const;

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

const Table = styled.table`
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
  margin-bottom: 1rem;

  th, td {
    text-align: left;
    padding: 0.4rem 0.5rem;
    border-bottom: 1px solid #e2e8f0;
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
  cursor: pointer;
`;

const Hint = styled.p`
  color: #475569;
  font-size: 0.9rem;
  line-height: 1.45;
`;

function formatPct(value: number): string {
  return `${value.toLocaleString('nb-NO')} %`;
}

export default function GarminCoveragePanel({
  onStartJob,
}: {
  onStartJob: (starter: () => Promise<any>) => void;
}) {
  const [report, setReport] = useState<CoverageReport | null>(null);
  const [selected, setSelected] = useState<string[]>([...DAILY_KEYS, ...ACTIVITY_KEYS]);
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [fullHistory, setFullHistory] = useState(false);
  const [missingOnly, setMissingOnly] = useState(true);
  const [localFirst, setLocalFirst] = useState(true);
  const [localOnly, setLocalOnly] = useState(false);
  const [estimate, setEstimate] = useState<number | null>(null);
  const [message, setMessage] = useState('');

  const loadReport = async () => {
    try {
      const data = await api.getGarminCoverage() as CoverageReport;
      setReport(data);
    } catch {
      setReport(null);
    }
  };

  useEffect(() => {
    loadReport();
  }, []);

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
      await loadReport();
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
        Historisk nedlasting starter bare når du ber om det.
      </Hint>

      <h3>Daglige helse- og aktivitetsdata</h3>
      <Table>
        <thead>
          <tr>
            <th>Datatype</th>
            <th>Dekning</th>
            <th>Mangler</th>
            <th>Første</th>
            <th>Siste</th>
            <th>Kilde</th>
          </tr>
        </thead>
        <tbody>
          {(report?.daily || []).map((row) => (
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
                </label>
              </td>
              <td>{formatPct(row.day_coverage_pct)}</td>
              <td>{row.missing_count}</td>
              <td>{row.first_date || '—'}</td>
              <td>{row.last_date || '—'}</td>
              <td>{row.source_status}</td>
            </tr>
          ))}
        </tbody>
      </Table>

      <h3>Aktivitetsdata</h3>
      <Table>
        <thead>
          <tr>
            <th>Datatype</th>
            <th>Dekning</th>
            <th>Mangler</th>
            <th>Gyldig 0</th>
            <th>Kilde</th>
          </tr>
        </thead>
        <tbody>
          {(report?.activity || []).map((row) => (
            <tr key={row.key}>
              <td>
                {row.key === 'legacy_epoc' ? (
                  row.label
                ) : (
                  <label>
                    <input
                      type="checkbox"
                      checked={selected.includes(row.key)}
                      onChange={() => toggle(row.key)}
                    />
                    {' '}
                    {row.label}
                  </label>
                )}
              </td>
              <td>{formatPct(row.coverage_pct)}</td>
              <td>{row.missing_count}</td>
              <td>{row.zero_count}</td>
              <td>{row.source_status}</td>
            </tr>
          ))}
        </tbody>
      </Table>
      {report?.training_effect?.epoc_status?.reason && (
        <Hint>
          {report.training_effect.epoc_status.reason}
          {' '}
          Garmin Training Load uten EPOC: {report.training_effect.epoc_status.garmin_training_load_available_without_epoc ?? 0}.
          Legacy EPOC med ukjent kilde: {report.training_effect.epoc_status.legacy_epoc_unknown_origin ?? 0}.
        </Hint>
      )}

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
    </Wrap>
  );
}
