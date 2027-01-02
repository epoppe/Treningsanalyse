'use client';

import HrvChart from '@/components/HrvChart';
import { AnalysisBasisPanel } from '@/components/quality/AnalysisBasisPanel';
import { useHrvData } from '@/hooks/useHealthData';
import { useDisplayPeriod } from '@/hooks/useDisplayPeriod';
import Link from 'next/link';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import {
  MetricAlert,
  MetricDateField,
  MetricFilterCard,
  MetricLoading,
  MetricPageLayout,
  MetricPeriodChip,
  MetricPrimaryButton,
} from '@/components/layout/MetricPageLayout';

const PERIODS = [
  { id: '3m', label: 'Siste 3 mnd' },
  { id: '6m', label: 'Siste 6 mnd' },
  { id: 'ytd', label: 'År til dato' },
  { id: '12m', label: 'Siste 12 mnd' },
  { id: '3y', label: 'Siste 3 år' },
  { id: 'all', label: 'All historikk' },
] as const;

export default function HrvPage() {
  const { period: activePeriod, startDate, endDate, setPeriod, setRange } = useDisplayPeriod({
    vocabulary: 'month',
    defaultPeriod: '6m',
    minDate: '2023-01-01',
  });

  const { data, isLoading: loading, error: queryError } = useHrvData(
    startDate,
    endDate,
    Boolean(startDate && endDate),
  );
  const error = queryError ? String(queryError) : null;
  const hrvData = data ? (data as { hrv_data?: unknown[] }).hrv_data || [] : [];

  const handlePeriodChange = (period: string) => {
    setPeriod(period);
  };

  if (loading && !hrvData.length) {
    return (
      <MetricPageLayout title="HRV" subtitle="Heart rate variability over tid">
        <MetricLoading>Laster HRV-data...</MetricLoading>
      </MetricPageLayout>
    );
  }

  return (
      <MetricPageLayout
      title="HRV"
      subtitle="Nattlig HRV, 7-dagers snitt og normalområde"
    >
      <p className="text-sm text-slate-600">
        Nattlig HRV
        <InfoTooltip metric="hrv" />
      </p>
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
              id="hrv-start"
              label="Fra dato"
              value={startDate}
              min="2023-01-01"
              onChange={(v) => {
                setRange(v, endDate);
              }}
            />
            <MetricDateField
              id="hrv-end"
              label="Til dato"
              value={endDate}
              min="2023-01-01"
              onChange={(v) => {
                setRange(startDate, v);
              }}
            />
            <MetricPrimaryButton
              onClick={() => {
                if (startDate && endDate) setRange(startDate, endDate);
              }}
              disabled={!startDate || !endDate}
            >
              Oppdater
            </MetricPrimaryButton>
          </div>
        </div>
      </MetricFilterCard>

      {error ? <MetricAlert>{error}</MetricAlert> : null}
      {startDate && endDate ? <AnalysisBasisPanel analysis="hrv" startDate={startDate} endDate={endDate} /> : null}
      {endDate ? (
        <p className="text-sm">
          <Link className="underline" href={`/analyse/restitusjon?visning=natt&date=${endDate}`}>Se natt for {endDate}</Link>
        </p>
      ) : null}

      {!loading && !error && hrvData.length > 0 ? (
        <HrvChart
          data={hrvData as Parameters<typeof HrvChart>[0]['data']}
          title="HRV over tid"
          subtitle={`${hrvData.length} målinger i valgt periode`}
        />
      ) : null}

      {!loading && !error && hrvData.length === 0 ? (
        <MetricAlert tone="empty">
          Ingen HRV-data funnet for valgt periode. HRV er typisk tilgjengelig fra 2023 og fremover.
        </MetricAlert>
      ) : null}
    </MetricPageLayout>
  );
}
