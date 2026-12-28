'use client';

import React, { useState, useEffect, useCallback } from 'react';
import { useDisplayPeriod } from '@/hooks/useDisplayPeriod';
import { api } from '@/utils/api';
import BodyBatteryChart from '@/components/BodyBatteryChart';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import {
  MetricAlert,
  MetricDateField,
  MetricFilterCard,
  MetricLoading,
  MetricPageLayout,
  MetricPeriodChip,
  MetricPrimaryButton,
  MetricStatCard,
  MetricStatGrid,
} from '@/components/layout/MetricPageLayout';

interface BodyBatteryData {
  date: string;
  max_body_battery: number | null;
  min_body_battery: number | null;
  body_battery_charged: number | null;
  body_battery_drained: number | null;
  body_battery_charged_start: number | null;
  body_battery_drained_start: number | null;
  net_charge: number | null;
}

interface BodyBatteryResponse {
  body_battery_data: BodyBatteryData[];
  total_records: number;
}

interface BodyBatteryStatistics {
  total_records: number;
  average_max_body_battery: number | null;
  average_min_body_battery: number | null;
  highest_body_battery_ever: number | null;
  lowest_body_battery_ever: number | null;
}

const BodyBatteryPage: React.FC = () => {
  const [data, setData] = useState<BodyBatteryData[]>([]);
  const [statistics, setStatistics] = useState<BodyBatteryStatistics | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { period: activeFilter, startDate, endDate, setPeriod, setRange } = useDisplayPeriod({
    vocabulary: 'day',
    defaultPeriod: '30d',
  });

  const fetchBodyBatteryData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = (await api.getBodyBatteryData(startDate, endDate)) as BodyBatteryResponse;
      setData(response.body_battery_data || []);
    } catch (err: any) {
      setError(err.message || 'Feil ved henting av Body Battery-data');
    } finally {
      setLoading(false);
    }
  }, [startDate, endDate]);

  const fetchStatistics = useCallback(async () => {
    try {
      const response = (await api.getBodyBatteryStatistics()) as BodyBatteryStatistics;
      setStatistics(response);
    } catch {
      // Statistikk er valgfri
    }
  }, []);

  useEffect(() => {
    if (startDate && endDate) {
      fetchBodyBatteryData();
      fetchStatistics();
    }
  }, [startDate, endDate, fetchBodyBatteryData, fetchStatistics]);

  const handleQuickFilter = (_days: number, filterName: string) => {
    setPeriod(filterName);
  };

  const formatScore = (value: number | null | undefined) =>
    value != null ? value.toFixed(1) : '—';

  return (
    <MetricPageLayout
      title="Body Battery"
      subtitle="Energireserve gjennom dagen (skala 0–100)"
    >
      <p className="text-sm text-slate-600">
        Body Battery
        <InfoTooltip metric="body_battery" />
      </p>
      <MetricFilterCard>
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-wrap gap-2">
            <MetricPeriodChip
              active={activeFilter === '7d'}
              onClick={() => handleQuickFilter(7, '7d')}
            >
              7 dager
            </MetricPeriodChip>
            <MetricPeriodChip
              active={activeFilter === '30d'}
              onClick={() => handleQuickFilter(30, '30d')}
            >
              30 dager
            </MetricPeriodChip>
            <MetricPeriodChip
              active={activeFilter === '90d'}
              onClick={() => handleQuickFilter(90, '90d')}
            >
              90 dager
            </MetricPeriodChip>
            <MetricPeriodChip
              active={activeFilter === 'all'}
              onClick={() => setPeriod('all')}
            >
              12 mnd
            </MetricPeriodChip>
          </div>
          <div className="ml-auto flex flex-wrap items-end gap-3">
            <MetricDateField
              id="bb-start"
              label="Fra dato"
              value={startDate}
              onChange={(v) => {
                setRange(v, endDate);
              }}
            />
            <MetricDateField
              id="bb-end"
              label="Til dato"
              value={endDate}
              onChange={(v) => {
                setRange(startDate, v);
              }}
            />
            <MetricPrimaryButton onClick={fetchBodyBatteryData} disabled={loading}>
              {loading ? 'Laster...' : 'Oppdater'}
            </MetricPrimaryButton>
          </div>
        </div>
      </MetricFilterCard>

      {error ? <MetricAlert>{error}</MetricAlert> : null}
      {endDate ? (
        <p className="text-sm">
          <a className="underline" href={`/analyse/restitusjon?visning=dogn&date=${endDate}`}>Se døgn for {endDate}</a>
        </p>
      ) : null}

      {statistics ? (
        <MetricStatGrid>
          <MetricStatCard label="Dager med data" value={statistics.total_records} />
          <MetricStatCard
            label="Snitt høyeste"
            value={formatScore(statistics.average_max_body_battery)}
          />
          <MetricStatCard
            label="Snitt laveste"
            value={formatScore(statistics.average_min_body_battery)}
          />
          <MetricStatCard
            label="Høyeste noensinne"
            value={
              statistics.highest_body_battery_ever != null
                ? String(statistics.highest_body_battery_ever)
                : '—'
            }
          />
          <MetricStatCard
            label="Laveste noensinne"
            value={
              statistics.lowest_body_battery_ever != null
                ? String(statistics.lowest_body_battery_ever)
                : '—'
            }
          />
        </MetricStatGrid>
      ) : null}

      {loading ? (
        <MetricLoading>Laster Body Battery-data...</MetricLoading>
      ) : (
        <>
          <BodyBatteryChart data={data} title="Body Battery (daglig)" />
          <BodyBatteryChart
            data={data}
            title="Body Battery (7-dagers snitt)"
            movingAverageDays={7}
            showMovingAverageOnly
            hideDots
          />
        </>
      )}
    </MetricPageLayout>
  );
};

export default BodyBatteryPage;
