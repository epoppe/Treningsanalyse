'use client';

import { useEffect, useMemo, useState } from 'react';
import styled from 'styled-components';
import { useUrlState } from '@/hooks/useUrlState';
import { analysisApi, FactorRelationshipMetricMeta, FactorRelationshipsResponse } from '@/utils/api';
import PlotlyChart from '@/components/PlotlyChart';
import { ChartShell } from '@/components/charts/ChartShell';
import { FACTOR_RELATIONSHIP_METRICS } from '@/content/factorRelationshipMetrics';
import { regressionLinePoints } from '@/lib/linearRegression';
import { chartColor } from '@/components/charts/chartTheme';

const MIN_PERIOD_DAYS = 14;
const MAX_PERIOD_DAYS = 2000;
const PERIOD_DAYS: Record<string, number> = {
  '28d': 28,
  '90d': 90,
  '6m': 180,
  '1y': 365,
  '2y': 730,
  all: 2000,
};

function clampDays(value: number): number {
  if (!Number.isFinite(value) || value <= 0) return 90;
  return Math.min(MAX_PERIOD_DAYS, Math.max(MIN_PERIOD_DAYS, Math.round(value)));
}

function daysFromUrl(period: string | null, days: string | null, from: string | null, to: string | null): number {
  if (days) return clampDays(Number(days));
  if (from && to) {
    const start = Date.parse(`${from}T12:00:00`);
    const end = Date.parse(`${to}T12:00:00`);
    if (Number.isFinite(start) && Number.isFinite(end) && end >= start) {
      return clampDays(Math.round((end - start) / 86400000) + 1);
    }
  }
  if (period && PERIOD_DAYS[period]) return PERIOD_DAYS[period];
  return 90;
}

const CORRELATION_STRENGTH_NB: Record<string, string> = {
  insufficient: 'For få datapunkter',
  strong: 'Sterk',
  moderate: 'Moderat',
  weak: 'Svak',
  'very weak': 'Svært svak',
};

const Container = styled.div`
  max-width: 1200px;
  margin: 0 auto;
  padding: 2rem;
`;
const Title = styled.h2`color:#2c3e50; margin-bottom:0.5rem;`;
const Subtitle = styled.p`color:#666; margin-bottom:1.5rem;`;
const Controls = styled.div`
  display:grid; grid-template-columns: repeat(auto-fit,minmax(220px,1fr)); gap:1rem; margin-bottom:1.5rem;
`;
const Card = styled.div`
  background:white; padding:1rem; border-radius:8px; box-shadow:0 2px 4px rgba(0,0,0,0.08);
`;
const Label = styled.label`display:block; font-size:0.9rem; color:#555; margin-bottom:0.35rem;`;
const Select = styled.select`width:100%; padding:0.6rem; border:1px solid #ddd; border-radius:6px;`;
const Input = styled.input`width:100%; padding:0.6rem; border:1px solid #ddd; border-radius:6px;`;
const Grid = styled.div`
  display:grid; grid-template-columns: repeat(auto-fit,minmax(220px,1fr)); gap:1rem; margin-bottom:1.5rem;
`;
const StatValue = styled.div`font-size:1.6rem; font-weight:700; color:#3498db;`;
const Small = styled.div`color:#666; font-size:0.95rem;`;
const ErrorBox = styled.div`background:#fff3f3; color:#a33; padding:1rem; border-radius:8px; margin-bottom:1rem;`;
const AVAILABILITY_LABELS: Record<string, string> = {
  supported: 'Tilgjengelig',
  computed: 'Beregnet',
  not_ingested: 'Ikke ingestet',
  empty_source: 'Tom kilde',
  unsupported: 'Ikke støttet',
};

const getMetricLabel = (meta: FactorRelationshipMetricMeta) => {
  if (!meta.availability || meta.selectable !== false) {
    return meta.label;
  }
  const availabilityText = AVAILABILITY_LABELS[meta.availability] ?? meta.availability;
  return `${meta.label} (${availabilityText})`;
};

export default function SammenhengerPage() {
  const [data, setData] = useState<FactorRelationshipsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const { get, replaceParams } = useUrlState();
  const xMetric = get('x') || 'sleep_score';
  const yMetric = get('y') || 'training_stress_score';
  const days = daysFromUrl(get('period'), get('days'), get('from'), get('to'));
  const activityType = get('activity') || '';
  const minDistanceKm = Number(get('minDistance') || 3) || 0;
  const setXMetric = (value: string) => replaceParams({ x: value });
  const setYMetric = (value: string) => replaceParams({ y: value });
  const writeMetric = replaceParams;
  const setDays = (value: number) => replaceParams({ days: String(clampDays(value)), period: null, from: null, to: null });
  const setActivityType = (value: string) => replaceParams({ activity: value || null });
  const setMinDistanceKm = (value: number) => replaceParams({ minDistance: String(value) });

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    analysisApi.getFactorRelationships({ xMetric, yMetric, days, activityType, minDistanceKm })
      .then((result) => { if (active) setData(result); })
      .catch((err) => { if (active) setError(err?.message || 'Kunne ikke hente sammenhenger'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [xMetric, yMetric, days, activityType, minDistanceKm]);

  const metricOptions = useMemo(() => {
    const fromApi = data?.available_metrics;
    if (fromApi && Object.keys(fromApi).length > 0) {
      return Object.entries(fromApi);
    }
    return Object.entries(FACTOR_RELATIONSHIP_METRICS);
  }, [data]);

  const selectableMetricOptions = useMemo(
    () => metricOptions.filter(([, meta]) => meta.selectable !== false),
    [metricOptions],
  );

  const metricLookup = useMemo(() => new Map(metricOptions), [metricOptions]);

  useEffect(() => {
    if (metricOptions.length === 0 || selectableMetricOptions.length === 0) {
      return;
    }

    const currentX = metricLookup.get(xMetric);
    if (currentX?.selectable === false) {
      const fallback = selectableMetricOptions.find(([key]) => key !== yMetric)?.[0] ?? selectableMetricOptions[0][0];
      if (fallback && fallback !== xMetric) {
        writeMetric({ x: fallback });
      }
    }

    const currentY = metricLookup.get(yMetric);
    if (currentY?.selectable === false) {
      const fallback = selectableMetricOptions.find(([key]) => key !== xMetric)?.[0] ?? selectableMetricOptions[0][0];
      if (fallback && fallback !== yMetric) {
        writeMetric({ y: fallback });
      }
    }
  }, [metricLookup, metricOptions, selectableMetricOptions, writeMetric, xMetric, yMetric]);

  const scatterData = useMemo(() => {
    if (!data?.points?.length) return [];
    return data.points.map((p) => ({
      date: p.date,
      x: p.x,
      y: p.y,
      hover_label: p.activity_name
        ? `${p.activity_name}${p.date ? ` · ${p.date}` : ''}`
        : (p.date ?? ''),
    }));
  }, [data]);

  const xAxisTitle = useMemo(() => {
    if (!data?.x_meta) return 'Dato';
    const { label, unit } = data.x_meta;
    return unit ? `${label} (${unit})` : label;
  }, [data]);

  const yAxisTitle = useMemo(() => {
    if (!data?.y_meta) return '';
    const { label, unit } = data.y_meta;
    return unit ? `${label} (${unit})` : label;
  }, [data]);

  const xMetricMeta = metricLookup.get(xMetric);
  const yMetricMeta = metricLookup.get(yMetric);
  const regressionTrace = useMemo(() => {
    const line = regressionLinePoints(
      scatterData.map((point) => ({ x: Number(point.x), y: Number(point.y) })),
    );
    if (!line) return null;
    return {
      x: line.map((point) => point.x),
      y: line.map((point) => point.y),
      name: 'Regresjonslinje',
      type: 'scatter',
      mode: 'lines',
      line: { color: chartColor(1), width: 2.5 },
      hovertemplate: `${xAxisTitle}: %{x}<br>${yAxisTitle}: %{y}<extra>Regresjonslinje</extra>`,
    };
  }, [scatterData, xAxisTitle, yAxisTitle]);

  return (
    <Container>
      <Title>Sammenhenger mellom faktorer</Title>
      <Subtitle>
        Helsemetrikker (søvn, HRV, hvilepuls, respirasjon, SpO2, body battery, stress) hentes fra dagen før aktivitetens startdato
        (typisk natten før økta). Treningsmålinger (fart, TSS, distanse, puls, vær, …) kommer fra selve aktiviteten.
      </Subtitle>

      <Controls>
        <Card>
          <Label>X-akse</Label>
          <Select value={xMetric} onChange={(e) => setXMetric(e.target.value)}>
            {metricOptions.map(([key, meta]) => (
              <option key={key} value={key} disabled={meta.selectable === false}>
                {getMetricLabel(meta)}
              </option>
            ))}
          </Select>
          {xMetricMeta?.selectable === false && xMetricMeta.availability_reason && (
            <Small style={{ marginTop: '0.5rem' }}>{xMetricMeta.availability_reason}</Small>
          )}
        </Card>
        <Card>
          <Label>Y-akse</Label>
          <Select value={yMetric} onChange={(e) => setYMetric(e.target.value)}>
            {metricOptions.map(([key, meta]) => (
              <option key={key} value={key} disabled={meta.selectable === false}>
                {getMetricLabel(meta)}
              </option>
            ))}
          </Select>
          {yMetricMeta?.selectable === false && yMetricMeta.availability_reason && (
            <Small style={{ marginTop: '0.5rem' }}>{yMetricMeta.availability_reason}</Small>
          )}
        </Card>
        <Card>
          <Label>Periode (dager)</Label>
          <Input
            type="number"
            value={days}
            min={MIN_PERIOD_DAYS}
            max={MAX_PERIOD_DAYS}
            onChange={(e) => {
              const parsed = Number(e.target.value);
              if (!Number.isFinite(parsed) || parsed <= 0) {
                setDays(90);
                return;
              }
              setDays(Math.min(MAX_PERIOD_DAYS, parsed));
            }}
          />
          <Small style={{ marginTop: '0.5rem' }}>Fra 14 til 2000 dager.</Small>
        </Card>
        <Card>
          <Label>Aktivitetstype</Label>
          <Select value={activityType} onChange={(e) => setActivityType(e.target.value)}>
            <option value="">Alle aktivitetstyper</option>
            <option value="running">Løping</option>
            <option value="cycling">Sykling</option>
            <option value="walking">Gåing</option>
            <option value="trail_running">Terrengløp</option>
          </Select>
        </Card>
        <Card>
          <Label>Min. distanse (km)</Label>
          <Input type="number" value={minDistanceKm} min={0} step={0.5} onChange={(e) => setMinDistanceKm(Number(e.target.value) || 0)} />
        </Card>
      </Controls>

      {error && <ErrorBox>{error}</ErrorBox>}

      <Grid>
        <Card><Small>Datapunkter</Small><StatValue>{loading ? '…' : (data?.point_count ?? 0)}</StatValue></Card>
        <Card>
          <Small>Korrelasjon (Pearson)</Small>
          <StatValue>
            {loading ? '…' : (typeof data?.correlation === 'number' ? data.correlation.toFixed(4) : '–')}
          </StatValue>
        </Card>
        <Card>
          <Small>Styrke</Small>
          <StatValue>
            {loading ? '…' : (
              data?.correlation_strength
                ? (CORRELATION_STRENGTH_NB[data.correlation_strength] ?? data.correlation_strength)
                : '–'
            )}
          </StatValue>
        </Card>
        <Card><Small>Gj.snitt X / Y</Small><StatValue style={{fontSize:'1.1rem'}}>{loading ? '…' : `${data?.summary.avg_x ?? '–'} / ${data?.summary.avg_y ?? '–'}`}</StatValue></Card>
      </Grid>

      <ChartShell
        title={loading ? 'Laster analyse…' : `${data?.x_meta.label ?? 'X'} vs ${data?.y_meta.label ?? 'Y'}`}
        heightClassName="h-[420px]"
        isEmpty={!loading && scatterData.length === 0}
        emptyMessage="Ingen datapunkter med både X og Y for valgte filtre. Prøv flere dager, lavere min. distanse eller en annen aktivitetstype."
      >
        {loading ? (
          <p className="text-sm text-slate-500">Laster analyse…</p>
        ) : scatterData.length > 0 ? (
          <div className="h-full min-h-[360px]">
            <PlotlyChart
              data={scatterData}
              xKey="x"
              yKeys={['y']}
              title={`${data?.x_meta.label} vs ${data?.y_meta.label}`}
              yAxisTitle={yAxisTitle}
              xAxisTitle={xAxisTitle}
              traceMode="markers"
              textKey="hover_label"
              traceNames={{ y: yAxisTitle }}
              showLegend
              extraTraces={regressionTrace ? [regressionTrace] : []}
            />
          </div>
        ) : null}
      </ChartShell>
    </Container>
  );
}
