'use client';

import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { format, startOfYear, subMonths } from 'date-fns';
import styled from 'styled-components';
import {
  TrainingFormChart,
  TrainingLoadChart,
  type TrainingStressDailyPoint,
} from '@/components/charts/TrainingStressCharts';
import { LEGACY_SERIES_COLORS } from '@/components/charts/chartTheme';
import {
  formatChartAxisDate,
  formatChartNumber,
  formatDurationMinutes,
} from '@/lib/chartFormatters';
import { InfoTooltip } from '@/components/ui/InfoTooltip';

interface Summary {
  current_ctl: number | null;
  current_atl: number | null;
  current_form: number | null;
  total_tss_period: number | null;
  avg_daily_load: number | null;
  avg_active_day_load: number | null;
  max_daily_tss: number | null;
  days_with_activity: number;
  total_calendar_days: number;
  rest_days: number;
  known_days: number;
  missing_days: number;
  unknown_days: number;
  incomplete_days: number;
  data_coverage_pct: number;
  atl_quality?: LoadQuality;
  ctl_quality?: LoadQuality;
  form_quality?: LoadQuality;
  missing_days_last_7_days?: number;
  quality_reasons?: string[];
  primary_quality_reason?: string | null;
  limiting_metric?: 'ATL' | 'CTL' | 'BOTH' | 'NONE';
  ctl_change_7d?: number | null;
  atl_change_7d?: number | null;
  form_change_7d?: number | null;
  trend_comparison_available?: boolean;
  trend_comparison_reason?: string | null;
  trend_summary?: string | null;
}

type LoadQuality = 'GOOD' | 'MODERATE' | 'LOW' | 'INSUFFICIENT_HISTORY';

const QUALITY_LABELS: Record<LoadQuality, string> = {
  GOOD: 'Godt datagrunnlag',
  MODERATE: 'Noe usikkert datagrunnlag',
  LOW: 'Svakt datagrunnlag',
  INSUFFICIENT_HISTORY: 'For kort historikk',
};

interface Activity {
  activity_id: string;
  activity_name: string | null;
  date: string;
  duration: number | null;
  distance: number | null;
  tss: number | null;
  quality_status: 'original' | 'estimated' | 'missing';
  calculation_method: 'original_tss' | 'intensity_factor' | 'heart_rate_ratio' | 'unavailable';
}

interface TrainingStressData {
  daily_data: TrainingStressDailyPoint[];
  summary: Summary;
  activities: Activity[];
}

const Page = styled.div`
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 1rem;
  color: #0f172a;
  font-size: 0.875rem;

  h1 { font-size: 1.5rem; font-weight: 700; }
  h2 { font-size: 1rem; font-weight: 600; }
  p { color: #475569; line-height: 1.55; }
  [role='alert'] { color: #9f1239; }
`;

const Panel = styled.section`
  display: grid;
  gap: 0.75rem;
  padding: 1rem;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 0.75rem;
  box-shadow: 0 1px 2px rgb(15 23 42 / 0.05);
`;

const Controls = styled.div`
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 0.5rem;

  label { display: grid; gap: 0.25rem; min-width: 0; color: #475569; }
  input, button {
    min-height: 2.5rem;
    border: 1px solid #cbd5e1;
    border-radius: 0.5rem;
    padding: 0.5rem 0.75rem;
    color: #334155;
    background: white;
  }
  input { min-width: 0; font-size: 1rem; }
  button:hover { background: #f1f5f9; }
  button[aria-pressed='true'], button[type='submit'] {
    color: white;
    background: #0f172a;
    border-color: #0f172a;
  }
  button:disabled { opacity: 0.55; }
  @media (max-width: 36rem) {
    label { flex: 1 1 9rem; }
    button { flex: 1 1 7rem; }
  }
`;

const Metrics = styled.dl`
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr));
  gap: 0.75rem;

  > div { padding: 0.75rem; border-radius: 0.5rem; background: #f8fafc; }
  dt { color: #475569; }
  dd { font-size: 1.25rem; font-weight: 600; font-variant-numeric: tabular-nums; }
  small { display: block; margin-top: 0.25rem; color: #64748b; font-size: 0.75rem; font-weight: 500; }
  .change { color: #475569; }
  @media (max-width: 36rem) {
    grid-template-columns: 1fr;
    gap: 0.375rem;
    > div { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; }
    dd { font-size: 1rem; }
  }
`;

const ActivityRow = styled.li`
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.875rem 0;
  border-top: 1px solid #e2e8f0;
  overflow-wrap: anywhere;
  p { font-size: 0.8125rem; }
  > div:last-child { text-align: right; }
  @media (max-width: 36rem) {
    flex-direction: column;
    > div:last-child { text-align: left; }
  }
`;

const presets = {
  '3m': 'Siste 3 mnd.',
  '6m': 'Siste 6 mnd.',
  ytd: 'Hittil i år',
  '12m': 'Siste 12 mnd.',
  '3y': 'Siste 3 år',
  all: 'All historikk',
};
type Preset = keyof typeof presets;

function localPeriod(preset: Preset) {
  const now = new Date();
  const starts = {
    '3m': subMonths(now, 3),
    '6m': subMonths(now, 6),
    ytd: startOfYear(now),
    '12m': subMonths(now, 12),
    '3y': subMonths(now, 36),
    all: new Date(2008, 0, 1),
  };
  return { start: format(starts[preset], 'yyyy-MM-dd'), end: format(now, 'yyyy-MM-dd') };
}

async function fetchLoad(start: string, end: string, signal: AbortSignal): Promise<TrainingStressData> {
  const response = await fetch(
    `/api/training-stress/metrics?start_date=${start}&end_date=${end}`,
    { signal },
  );
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(typeof error?.detail === 'string' ? error.detail : 'Kunne ikke hente treningsbelastningen.');
  }
  const { data } = await response.json();
  if (!data) throw new Error('Ingen data tilgjengelig for perioden.');
  return data;
}

function metric(value: number | null) {
  return value == null ? '—' : formatChartNumber(value, 2);
}

function qualityLabel(quality?: LoadQuality) {
  return quality ? QUALITY_LABELS[quality] : null;
}

function qualityExplanation(summary: Summary) {
  return summary.primary_quality_reason ?? null;
}

function changeLabel(value: number | null | undefined, present: boolean) {
  if (!present) return null;
  if (value == null) return 'Endring siste 7 dager kan ikke beregnes';
  if (value > 0) return `↑ ${formatChartNumber(value, 1)} siste 7 dager`;
  if (value < 0) return `↓ ${formatChartNumber(Math.abs(value), 1)} siste 7 dager`;
  return '→ 0 siste 7 dager';
}

function MetricValue({
  value, change, quality, color,
}: {
  value: number | null;
  change: number | null | undefined;
  quality?: LoadQuality;
  color: string;
}) {
  const changeText = changeLabel(change, change !== undefined);
  return (
    <dd style={{ color }}>
      {metric(value)}
      {changeText && <small className="change">{changeText}</small>}
      {qualityLabel(quality) && <small>{qualityLabel(quality)}</small>}
    </dd>
  );
}

function LoadSummary({ summary, end }: { summary: Summary; end: string }) {
  return (
    <Panel aria-label="Belastning og datadekning">
      <h2>Belastning {formatChartAxisDate(end, 'dayMonthYear')}</h2>
      <Metrics>
        <div>
          <dt>Langsiktig (CTL) <InfoTooltip metric="ctl" /></dt>
          <MetricValue
            value={summary.current_ctl}
            change={summary.ctl_change_7d}
            quality={summary.ctl_quality}
            color={LEGACY_SERIES_COLORS.ctl}
          />
        </div>
        <div>
          <dt>Kortsiktig (ATL) <InfoTooltip metric="atl" /></dt>
          <MetricValue
            value={summary.current_atl}
            change={summary.atl_change_7d}
            quality={summary.atl_quality}
            color={LEGACY_SERIES_COLORS.atl}
          />
        </div>
        <div>
          <dt>Balanse (CTL − ATL) <InfoTooltip metric="tsb" /></dt>
          <MetricValue
            value={summary.current_form}
            change={summary.form_change_7d}
            quality={summary.form_quality}
            color={LEGACY_SERIES_COLORS.form}
          />
        </div>
      </Metrics>
      {qualityExplanation(summary) && <p>{qualityExplanation(summary)}</p>}
      {summary.trend_summary && <p>{summary.trend_summary}</p>}
      {!summary.trend_summary && summary.trend_comparison_reason && <p>{summary.trend_comparison_reason}</p>}
      {summary.current_ctl == null && <p>Det mangler data for den siste dagen i perioden.</p>}
      <h2>Hele perioden i TSS <InfoTooltip metric="tss" /></h2>
      <Metrics>
        <div><dt>Sum for kjente dager</dt><dd>{metric(summary.total_tss_period)}</dd></div>
        <div><dt>Snitt per kjent kalenderdag</dt><dd>{metric(summary.avg_daily_load)}</dd></div>
        <div><dt>Snitt per aktiv dag</dt><dd>{metric(summary.avg_active_day_load)}</dd></div>
        <div><dt>Høyeste dagsbelastning</dt><dd>{metric(summary.max_daily_tss)}</dd></div>
      </Metrics>
      <p>
        <strong>Datadekning: {summary.known_days} av {summary.total_calendar_days} dager
          {' '}({metric(summary.data_coverage_pct)} %).</strong>
        {' '}Dager med aktivitet: {summary.days_with_activity}. Bekreftede hviledager: {summary.rest_days}.
        {' '}Hviledager teller som 0 i kalendersnittet, men er ikke med i snittet for aktive dager.
      </p>
      {summary.missing_days > 0 && (
        <p>
          <strong>Dager med manglende data: {summary.missing_days}.</strong>
          {' '}Uten mottatte data: {summary.unknown_days}. Med økter som mangler TSS: {summary.incomplete_days}.
          {' '}Disse dagene regnes ikke som hvile. De utelates fra begge snittene og vises som hull i grafene.
        </p>
      )}
    </Panel>
  );
}

function sourceLabel(activity: Activity) {
  if (activity.tss == null || activity.quality_status === 'missing') return 'Mangler grunnlag for TSS';
  if (activity.quality_status === 'original') return 'Importert fra økten';
  if (activity.calculation_method === 'heart_rate_ratio') return 'Estimert fra varighet, snittpuls og terskelpuls';
  return 'Estimert fra varighet og intensitetsfaktor';
}

function ActivityList({ activities }: { activities: Activity[] }) {
  const [count, setCount] = useState(30);
  return (
    <Panel>
      <h2>Økter i perioden ({activities.length})</h2>
      {!activities.length && <p>Ingen registrerte økter i perioden.</p>}
      <ul>
        {activities.slice(-count).reverse().map((activity) => (
          <ActivityRow key={activity.activity_id}>
            <div>
              <strong>{activity.activity_name || 'Økt uten navn'}</strong>
              <p>
                {formatChartAxisDate(activity.date, 'dayMonthYear')}
                {activity.distance != null && ` · ${formatChartNumber(activity.distance / 1000)} km`}
                {activity.duration != null && ` · ${formatDurationMinutes(activity.duration)}`}
              </p>
            </div>
            <div>
              <strong>{activity.tss == null ? '—' : `${metric(activity.tss)} TSS`}</strong>
              <p>{sourceLabel(activity)}</p>
            </div>
          </ActivityRow>
        ))}
      </ul>
      {activities.length > count && (
        <Controls>
          <button type="button" onClick={() => setCount((previous) => previous + 30)}>Vis flere økter</button>
        </Controls>
      )}
    </Panel>
  );
}

export default function TrainingStressPage() {
  const [preset, setPreset] = useState<Preset | null>('6m');
  const [period, setPeriod] = useState<{ start: string; end: string } | null>(null);
  // Bruk nettleserens kalenderdag også når Next-serveren står i en annen tidssone.
  useEffect(() => { setPeriod(localPeriod('6m')); }, []);
  const { start, end } = period ?? { start: '', end: '' };
  const today = format(new Date(), 'yyyy-MM-dd');
  const valid = Boolean(start && end && start <= end && end <= today);
  const { data, error, isFetching, refetch } = useQuery({
    queryKey: ['analysis', 'training-stress', start, end],
    queryFn: ({ signal }) => fetchLoad(start, end, signal),
    enabled: valid,
    retry: false,
  });

  return (
    <Page>
      <header>
        <h1>Treningsbelastning</h1>
        <p>
          TSS er poeng for hvor lenge og hvor hardt du trener. Vi bruker importert TSS når det finnes,
          ellers et estimat når vi har nok data. EPOC og Garmins treningsbelastning har egne skalaer og inngår ikke.
        </p>
      </header>
      {period && (
        <Panel aria-label="Velg periode">
          <Controls>
            {(Object.keys(presets) as Preset[]).map((key) => (
              <button
                key={key}
                type="button"
                aria-pressed={preset === key}
                onClick={() => { setPreset(key); setPeriod(localPeriod(key)); }}
              >
                {presets[key]}
              </button>
            ))}
          </Controls>
          <form onSubmit={(event) => { event.preventDefault(); if (valid) refetch(); }}>
            <Controls>
              <label>
                Fra
                <input
                  type="date"
                  value={start}
                  max={end || today}
                  onChange={(event) => { setPreset(null); setPeriod({ start: event.target.value, end }); }}
                />
              </label>
              <label>
                Til
                <input
                  type="date"
                  value={end}
                  min={start}
                  max={today}
                  onChange={(event) => { setPreset(null); setPeriod({ start, end: event.target.value }); }}
                />
              </label>
              <button type="submit" disabled={!valid || isFetching}>Oppdater</button>
            </Controls>
          </form>
          {!valid && <p role="alert">Velg en gyldig periode fra og med startdato til senest i dag.</p>}
        </Panel>
      )}
      {(!period || isFetching) && <p role="status">Henter treningsbelastning …</p>}
      {error && <p role="alert">{error.message} Prøv å oppdatere eller velg en annen periode.</p>}
      {valid && data && (
        <>
          <LoadSummary summary={data.summary} end={end} />
          {data.summary.known_days > 0 ? (
            <>
              <TrainingLoadChart data={data.daily_data} />
              <TrainingFormChart data={data.daily_data} />
            </>
          ) : <p>Det er ikke nok data til å vise grafer for perioden.</p>}
          <ActivityList key={`${start}-${end}`} activities={data.activities} />
        </>
      )}
    </Page>
  );
}
